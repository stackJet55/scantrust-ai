"""Strict URL parsing and local inspection. No function here uses the network."""

import ipaddress
import re
import string
import unicodedata
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit

import idna

from app.contracts.evidence import BrandHit, LookalikeHit, NestedUrl, UrlFeatures
from app.policy.loader import Policy
from app.policy.references import References
from app.security.redaction import MASK, mask_name, mask_path, mask_query

DEFAULT_PORTS = {"http": 80, "https": 443}
_LABEL = re.compile(r"[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?")
_NUMERIC_LABEL = re.compile(r"\d+|0x[0-9a-f]*")
_NESTED = re.compile(r"https?://([^/?#\s]+)", re.IGNORECASE)


class UrlRejected(ValueError):
    """The input is not a URL we can analyse. The message is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ParsedUrl:
    original: str
    comparison: str
    masked: str
    scheme: str
    host: str  # ASCII, without a trailing dot
    unicode_host: str
    is_ip: bool
    port: int | None
    path: str
    query: str
    has_query: bool = False

    @property
    def target(self) -> bytes:
        """Path and query exactly as written. Only non-ASCII text is percent-encoded."""
        text = (self.path or "/") + (f"?{self.query}" if self.has_query else "")
        return quote(text, safe=string.printable).encode("ascii")


def parse_url(raw: str, *, max_characters: int = 8192) -> ParsedUrl:
    """Parse an absolute HTTP(S) URL, refusing anything two parsers could read differently."""
    if len(raw) > max_characters:
        raise UrlRejected(
            "url_too_long", f"The address is longer than {max_characters} characters."
        )
    if any(c.isspace() or unicodedata.category(c) in {"Cc", "Cs"} for c in raw):
        raise UrlRejected("ambiguous_url", "The address contains spaces or control characters.")
    if "\\" in raw:
        raise UrlRejected("ambiguous_url", "The address contains a backslash.")

    scheme_match = re.match(r"([a-zA-Z][a-zA-Z0-9+.-]*):", raw)
    if not scheme_match:
        raise UrlRejected(
            "missing_scheme", "Enter a full address starting with http:// or https://."
        )
    scheme = scheme_match[1].lower()
    if scheme not in DEFAULT_PORTS:
        # "example.com:8080" also lands here, so the message covers both cases.
        raise UrlRejected(
            "unsupported_scheme", "Only addresses starting with http:// or https:// are supported."
        )
    rest = raw[scheme_match.end() :]
    if not rest.startswith("//"):
        raise UrlRejected("ambiguous_url", "The address must have // after the scheme.")

    authority, tail = _split_at(rest[2:], "/?#")
    before_fragment, _, fragment = tail.partition("#")
    path, _, query = before_fragment.partition("?")

    if authority.count("@") > 1:
        raise UrlRejected("ambiguous_url", "The address contains more than one @ before the path.")
    if "@" in authority:
        raise UrlRejected(
            "embedded_credentials", "Addresses with a username or password are refused."
        )
    if "%" in authority:
        raise UrlRejected("ambiguous_url", "The host contains percent-encoded characters.")

    host_text, port = _split_port(authority)
    if not host_text:
        raise UrlRejected("missing_host", "The address has no host.")
    host, unicode_host, is_ip, trailing_dot = _normalize_host(host_text)
    _require_agreement(raw, host_text, port)

    effective_port = None if port == DEFAULT_PORTS[scheme] else port
    shown_host = f"[{host}]" if ":" in host else host
    port_text = f":{effective_port}" if effective_port else ""
    has_query = "?" in before_fragment
    comparison = (
        f"{scheme}://{shown_host}{'.' if trailing_dot else ''}{port_text}"
        f"{path or '/'}{'?' + query if has_query else ''}"
    )
    masked = f"{scheme}://{shown_host}{port_text}{_visible(mask_path(path or '/'))}"
    masked += f"?{_visible(mask_query(query))}" if has_query else ""
    masked += f"#{MASK}" if fragment else ""
    return ParsedUrl(
        original=raw,
        comparison=comparison,
        masked=masked,
        scheme=scheme,
        host=host,
        unicode_host=unicode_host,
        is_ip=is_ip,
        port=effective_port,
        path=path,
        query=query,
        has_query=has_query,
    )


def _split_at(text: str, delimiters: str) -> tuple[str, str]:
    end = min((i for i, c in enumerate(text) if c in delimiters), default=len(text))
    return text[:end], text[end:]


def _split_port(authority: str) -> tuple[str, int | None]:
    if authority.startswith("["):
        host, bracket, port_part = authority.partition("]")
        if not bracket or (port_part and not port_part.startswith(":")):
            raise UrlRejected("ambiguous_url", "The network address in brackets is malformed.")
        host += "]"
        has_port, port_text = bool(port_part), port_part[1:]
    else:
        host, colon, port_text = authority.partition(":")
        has_port = bool(colon)
    if not has_port:
        return host, None
    if not re.fullmatch(r"[0-9]{1,5}", port_text) or not 1 <= int(port_text) <= 65535:
        raise UrlRejected("invalid_port", "The port must be a number from 1 to 65535.")
    return host, int(port_text)


def _normalize_host(text: str) -> tuple[str, str, bool, bool]:
    """Return ASCII host, Unicode host, whether it is an IP, and whether it had a final dot."""
    if text.startswith("["):
        try:
            address = str(ipaddress.IPv6Address(text[1:-1]))
        except ValueError:
            raise UrlRejected("invalid_host", "The IPv6 address is not valid.") from None
        return address, address, True, False

    if text.isascii():
        host = text.lower()
    else:
        try:
            host = idna.encode(text, uts46=True).decode("ascii").lower()
        except (idna.IDNAError, UnicodeError):
            raise UrlRejected(
                "invalid_host", "The international host name could not be converted safely."
            ) from None
    trailing_dot = host.endswith(".")
    host = host.removesuffix(".")

    labels = host.split(".")
    if _NUMERIC_LABEL.fullmatch(labels[-1]):
        # Forms such as 127.1, 0x7f.1 or 2130706433 are read differently by different clients.
        try:
            canonical = str(ipaddress.IPv4Address(host))
        except ValueError:
            canonical = ""
        if canonical != text:
            raise UrlRejected("ambiguous_url", "The numeric host is not a standard IPv4 address.")
        return host, host, True, False
    if len(host) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
        raise UrlRejected("invalid_host", "The host name is not valid.")
    return host, ".".join(_decode_label(label) for label in labels), False, trailing_dot


def _decode_label(label: str) -> str:
    if not label.startswith("xn--"):
        return label
    try:
        return label[4:].encode("ascii").decode("punycode")
    except UnicodeError:
        raise UrlRejected("invalid_host", "The host has an invalid international label.") from None


def _require_agreement(raw: str, host_text: str, port: int | None) -> None:
    """Cross-check with the standard library parser."""
    try:
        other = urlsplit(raw)
        agrees = other.hostname == host_text.strip("[]").lower() and other.port == port
    except ValueError:
        agrees = False
    if not agrees:
        raise UrlRejected("ambiguous_url", "The address can be read in more than one way.")


def _visible(text: str) -> str:
    """Escape invisible and direction-changing characters so a label cannot be spoofed."""
    return "".join(quote(c) if unicodedata.category(c).startswith("C") else c for c in text)


def inspect_url(url: ParsedUrl, policy: Policy, references: References) -> UrlFeatures:
    """Collect local facts. The scoring engine decides what they mean."""
    parts = references.suffixes.split(url.host) if references.suffixes and not url.is_ip else None
    registrable = parts.registrable if parts else None
    subdomain = ""
    if parts and registrable:
        count = parts.subdomain.count(".") + 1 if parts.subdomain else 0
        subdomain = ".".join(url.unicode_host.split(".")[:count])
    else:
        count = None

    can_judge_brands = references.suffixes is not None
    return UrlFeatures(
        scheme=url.scheme,
        host=url.host,
        unicode_host=url.unicode_host,
        is_ip=url.is_ip,
        registrable_domain=registrable,
        suffix=parts.suffix if parts else None,
        suffix_data_available=references.suffixes is not None,
        length=len(url.original),
        subdomain_labels=count,
        # Counted on the Unicode form, so Punycode encoding alone cannot trigger R-04.
        host_digits=sum(c.isdigit() for c in url.unicode_host),
        host_hyphens=url.unicode_host.count("-"),
        has_query=bool(url.query),
        nested_urls=find_nested_urls(url.query, policy.lists.nested_url_keys),
        brand_hits=(
            _brand_hits(url.path, subdomain, registrable, policy) if can_judge_brands else None
        ),
        lookalikes=(
            _lookalikes(url, registrable, policy, references)
            if can_judge_brands and references.confusables
            else None
        ),
    )


def find_nested_urls(query: str, known_keys: tuple[str, ...]) -> list[NestedUrl]:
    """R-06: split pairs first, then percent-decode each key and value once."""
    found = []
    for pair in query.split("&"):
        raw_key, _, raw_value = pair.partition("=")
        key, match = unquote(raw_key), _NESTED.match(unquote(raw_value))
        recognized = key.lower() in known_keys
        encoded = bool(re.search(r"%[0-9a-fA-F]{2}", raw_value))
        if match and (recognized or encoded):
            host = match[1].rsplit("@", 1)[-1]
            found.append(
                NestedUrl(
                    parameter=_visible(mask_name(key)),
                    nested_host=_visible(host[:253]),
                    recognized_key=recognized,
                    percent_encoded=encoded,
                )
            )
    return found


def _brand_hits(
    path: str, subdomain: str, registrable: str | None, policy: Policy
) -> list[BrandHit]:
    hits = []
    for brand in policy.lists.brands:
        if registrable in brand.domains:
            continue
        # Bounded by start, end or any non-alphanumeric character, so "notgoogle" is no match.
        token = re.compile(rf"(?<![^\W_]){re.escape(brand.name)}(?![^\W_])", re.IGNORECASE)
        for location, text in (("subdomain", subdomain), ("path", unquote(path))):
            if token.search(text):
                hits.append(BrandHit(brand=brand.name, location=location))
    return hits


def _lookalikes(
    url: ParsedUrl, registrable: str | None, policy: Policy, references: References
) -> list[LookalikeHit]:
    if url.is_ip or references.confusables is None:
        return []
    hits = []
    for brand in policy.lists.brands:
        if registrable in brand.domains:
            continue
        name = brand.name.lower()
        expected = references.confusables.skeleton(name)
        for label in url.unicode_host.split("."):
            if label != name and references.confusables.skeleton(label) == expected:
                hits.append(LookalikeHit(brand=brand.name, label=label))
    return hits
