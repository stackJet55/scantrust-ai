"""Pinned local reference data. Nothing here touches the network."""

import hashlib
import logging
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import tldextract

from app.policy.loader import REFERENCE_DIR, ReferenceFile, ReferenceFiles, load_policy

log = logging.getLogger(__name__)

# Default-ignorable characters that can survive in a decoded host label (UTS #39 skeleton).
_IGNORABLE = dict.fromkeys([0x00AD, 0x034F, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF])


@dataclass(frozen=True)
class DomainParts:
    subdomain: str
    registrable: str | None
    suffix: str | None


class SuffixList:
    """Registrable domains from the ICANN section of the pinned list.

    Private suffixes such as github.io are not treated as suffixes. This keeps the
    registrable domain aligned with registration data, and keeps a brand name in
    `paypal.github.io` visible as a subdomain for R-10.
    """

    def __init__(self, path: Path) -> None:
        self._extract = tldextract.TLDExtract(
            cache_dir=None,
            suffix_list_urls=[path.resolve().as_uri()],
            fallback_to_snapshot=False,
            include_psl_private_domains=False,
        )
        self._extract("example.com")  # parse now, so a bad file fails at load

    def split(self, host: str) -> DomainParts:
        parts = self._extract(host)
        registrable = parts.top_domain_under_public_suffix or None
        return DomainParts(
            parts.subdomain if registrable else "", registrable, parts.suffix or None
        )


class Confusables:
    """UTS #39 skeletons from the pinned confusables.txt."""

    def __init__(self, path: Path) -> None:
        self._map: dict[int, str] = {}
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            fields = line.split("#", 1)[0].split(";")
            if len(fields) >= 2:
                target = "".join(chr(int(cp, 16)) for cp in fields[1].split())
                self._map[int(fields[0], 16)] = target
        if not self._map:
            raise ValueError("confusables file has no mappings")

    def skeleton(self, text: str) -> str:
        decomposed = unicodedata.normalize("NFD", text).translate(_IGNORABLE)
        return unicodedata.normalize("NFD", decomposed.translate(self._map))


@dataclass(frozen=True)
class References:
    suffixes: SuffixList | None
    confusables: Confusables | None


def _load[T](ref: ReferenceFile, directory: Path, build: type[T]) -> T | None:
    path = directory / ref.file
    try:
        data = path.read_bytes()
    except OSError:
        log.error("reference file %s is unavailable", ref.file)
        return None
    if hashlib.sha256(data).hexdigest() != ref.sha256:
        log.error("reference file %s does not match its pinned hash", ref.file)
        return None
    return build(path)


@lru_cache
def load_references(files: ReferenceFiles, directory: Path = REFERENCE_DIR) -> References:
    """Load each file, or None when it is missing, altered or of another version."""
    return References(
        _load(files.public_suffix_list, directory, SuffixList),
        _load(files.confusables, directory, Confusables),
    )


def default_references() -> References:
    return load_references(load_policy().references)
