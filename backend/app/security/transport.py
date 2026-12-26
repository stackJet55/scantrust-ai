"""The only way out of the backend.

Every request opens its own connection. The host is resolved again, every address is checked,
one of them is dialled directly and the peer that answers is compared with it. Certificates are
validated against the host name. Redirects, proxies, cookies and retries do not exist here.

This drives httpcore, the engine underneath HTTPX, because HTTPX itself offers no public way to
choose the address and rewrites the path before sending it (docs/decisions/0002).
"""

import ipaddress
import socket
import ssl
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field

import httpcore

from app.contracts.actions import CheckStatus
from app.security.destination import all_public, is_allowed_port
from app.security.resolver import LookupFailed, Resolver
from app.tools.urls import ParsedUrl

HEADER_BYTES = 64 * 1024
BODY_BYTES = 1024 * 1024

_LOOKUP_REASONS = {
    "nxdomain": (CheckStatus.UNAVAILABLE, "The host name does not exist.", False),
    "no_addresses": (CheckStatus.UNAVAILABLE, "The host name has no address.", False),
    "resolver_timeout": (CheckStatus.TIMED_OUT, "The DNS resolver did not answer in time.", True),
    "resolver_failure": (CheckStatus.UNAVAILABLE, "The DNS resolver could not answer.", True),
}
_CERTIFICATE_REASONS = {
    9: "not yet valid",
    10: "expired",
    18: "self-signed",
    19: "self-signed",
    20: "unknown issuer",
    21: "unknown issuer",
    23: "revoked",
    62: "issued for another name",
    64: "issued for another address",
}


class OutboundError(Exception):
    """A connection that was refused or failed. The reason never contains the address."""

    def __init__(
        self,
        status: CheckStatus,
        code: str,
        reason: str,
        *,
        transient: bool = False,
        certificate_failure: str | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.reason = reason
        self.transient = transient
        self.certificate_failure = certificate_failure
        self.certificate_valid = False


def _timed_out() -> OutboundError:
    return OutboundError(
        CheckStatus.TIMED_OUT, "timeout", "The site did not answer in time.", transient=True
    )


def _failed() -> OutboundError:
    return OutboundError(
        CheckStatus.UNAVAILABLE, "network_failure", "The connection failed.", transient=True
    )


def _too_large() -> OutboundError:
    return OutboundError(
        CheckStatus.UNAVAILABLE, "response_too_large", "The response was larger than allowed."
    )


def _unreadable() -> OutboundError:
    return OutboundError(
        CheckStatus.UNAVAILABLE, "unusable_response", "The response could not be read."
    )


def lookup(resolver: Resolver, host: str, timeout: float) -> list[str]:
    """Resolve and check every address."""
    try:
        addresses = resolver.addresses(host, timeout)
    except LookupFailed as error:
        status, reason, transient = _LOOKUP_REASONS[error.code]
        raise OutboundError(status, error.code, reason, transient=transient) from None
    if not all_public(addresses):
        raise OutboundError(
            CheckStatus.POLICY_BLOCKED,
            "non_public_address",
            "The host resolves to a non-public address, so it was not contacted.",
        )
    return addresses


def dial(address: str, port: int, timeout: float) -> tuple[socket.socket, str]:
    """Connect to one literal address. Returns the socket and the peer it reports."""
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    connection = socket.socket(family, socket.SOCK_STREAM)
    try:
        connection.settimeout(timeout)
        connection.connect((address, port))
        return connection, connection.getpeername()[0]
    except BaseException:
        connection.close()
        raise


Dial = Callable[[str, int, float], tuple[socket.socket, str]]


@dataclass(frozen=True)
class Reply:
    status_code: int
    headers: list[tuple[str, str]]
    body: bytes = field(default=b"", repr=False)
    certificate_expires: str | None = None

    def header(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key == name]


class _Stream(httpcore.NetworkStream):
    """A socket with one deadline for everything and a cap on what may be read."""

    def __init__(self, connection: socket.socket, remaining: Callable[[], float]) -> None:
        self._socket = connection
        self._remaining = remaining
        self.allowance = HEADER_BYTES
        self.secured = False
        self.ended = False

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if self.allowance <= 0:
            raise _too_large()
        self._socket.settimeout(self._remaining())
        try:
            data = self._socket.recv(min(max_bytes, self.allowance))
        except TimeoutError:
            raise _timed_out() from None
        except OSError:
            raise _failed() from None
        self.allowance -= len(data)
        self.ended = not data
        return data

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        if not buffer:
            return  # httpcore ends a request this way, when a fast server may already be gone
        self._socket.settimeout(self._remaining())
        try:
            self._socket.sendall(buffer)
        except TimeoutError:
            raise _timed_out() from None
        except OSError:
            raise _failed() from None

    def close(self) -> None:
        self._socket.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        self._socket.settimeout(self._remaining())
        try:
            self._socket = ssl_context.wrap_socket(self._socket, server_hostname=server_hostname)
        except ssl.SSLCertVerificationError as error:
            self.close()
            raise OutboundError(
                CheckStatus.UNAVAILABLE,
                "invalid_certificate",
                "The connection stopped because the certificate is not valid.",
                certificate_failure=_CERTIFICATE_REASONS.get(error.verify_code, "not trusted"),
            ) from None
        except TimeoutError:
            self.close()
            raise _timed_out() from None
        except (ssl.SSLEOFError, ConnectionError):
            self.close()
            raise _failed() from None
        except (OSError, ValueError):
            self.close()
            raise OutboundError(
                CheckStatus.UNAVAILABLE,
                "tls_failure",
                "A secure connection could not be agreed with the site.",
            ) from None
        self.secured = True
        return self

    def certificate_expiry(self) -> str | None:
        if not isinstance(self._socket, ssl.SSLSocket):
            return None
        return dict(self._socket.getpeercert() or {}).get("notAfter")  # type: ignore[return-value]


class _Connection(httpcore.NetworkBackend):
    """Opens the single connection of one request."""

    def __init__(self, resolver: Resolver, dial: Dial, ends: float, clock: Callable[[], float]):
        self._resolver = resolver
        self._dial = dial
        self._ends = ends
        self._clock = clock
        self.stream: _Stream | None = None

    def remaining(self) -> float:
        left = self._ends - self._clock()
        if left <= 0:
            raise _timed_out()
        return left

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            ipaddress.ip_address(host)
        except ValueError:
            addresses = lookup(self._resolver, host, self.remaining())
        else:
            addresses = [host]
            if not all_public(addresses):
                raise OutboundError(
                    CheckStatus.POLICY_BLOCKED,
                    "non_public_address",
                    "The destination is a non-public address, so it was not contacted.",
                )
        chosen = addresses[0]
        try:
            connection, peer = self._dial(chosen, port, self.remaining())
        except TimeoutError:
            raise _timed_out() from None
        except OSError:
            raise _failed() from None
        if ipaddress.ip_address(peer) != ipaddress.ip_address(chosen):
            connection.close()
            raise OutboundError(
                CheckStatus.POLICY_BLOCKED,
                "peer_mismatch",
                "The connection reached a different address than the one checked.",
            )
        self.stream = _Stream(connection, self.remaining)
        return self.stream

    def connect_unix_socket(self, *_, **__):
        raise _failed()


def _unpack(encoding: list[str], chunks, limit: int) -> bytes:
    """Read a body, holding both its packed and unpacked size to the limit."""
    names = [e.strip().lower() for e in encoding if e.strip()]
    if names not in ([], ["identity"], ["gzip"]):
        raise _unreadable()
    unzip = zlib.decompressobj(wbits=31) if names == ["gzip"] else None
    packed, body = 0, bytearray()
    try:
        for chunk in chunks:
            packed += len(chunk)
            body += unzip.decompress(chunk, limit + 1 - len(body)) if unzip else chunk
            if packed > limit or len(body) > limit:
                raise _too_large()
    except zlib.error:
        raise _unreadable() from None
    if unzip and not unzip.eof:
        raise _unreadable()
    return bytes(body)


class SafeClient:
    def __init__(
        self,
        resolver: Resolver,
        *,
        user_agent: str = "QRShield/1.0",
        dial: Dial = dial,
        ssl_context: ssl.SSLContext | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._resolver = resolver
        self._user_agent = user_agent
        self._dial = dial
        self._ssl_context = ssl_context or ssl.create_default_context()
        self._clock = clock

    def get(
        self,
        url: ParsedUrl,
        *,
        timeout: float,
        read_body: bool = False,
        headers: dict[str, str] | None = None,
    ) -> Reply:
        """One GET. Without `read_body` the connection closes as soon as the headers arrive.

        `headers` is for providers with a fixed address. Nothing is ever added for a scanned one.
        """
        return self._send("GET", url, timeout, read_body, headers or {})

    def post(
        self, url: ParsedUrl, content: bytes, *, timeout: float, headers: dict[str, str]
    ) -> Reply:
        """One POST with its whole answer. Only for providers with a fixed address."""
        return self._send("POST", url, timeout, True, headers, content)

    def _send(
        self,
        method: str,
        url: ParsedUrl,
        timeout: float,
        read_body: bool,
        headers: dict[str, str],
        content: bytes | None = None,
    ) -> Reply:
        if not is_allowed_port(url.scheme, url.port):
            raise OutboundError(
                CheckStatus.POLICY_BLOCKED,
                "port_not_allowed",
                "The address uses a port other than 80 or 443, so it was not contacted.",
            )
        shown_host = f"[{url.host}]" if ":" in url.host else url.host
        sent = {
            "Host": shown_host,
            "User-Agent": self._user_agent,
            "Accept": "*/*",
            "Accept-Encoding": "gzip" if read_body else "identity",
            "Connection": "close",
        } | headers
        connection = _Connection(self._resolver, self._dial, self._clock() + timeout, self._clock)
        pool = httpcore.ConnectionPool(
            ssl_context=self._ssl_context, network_backend=connection, retries=0, http2=False
        )
        try:
            with (
                pool,
                pool.stream(
                    method,
                    httpcore.URL(
                        scheme=url.scheme.encode(),
                        host=url.host.encode("ascii"),
                        port=url.port,
                        target=url.target,
                    ),
                    headers=[(k.encode(), v.encode()) for k, v in sent.items()],
                    content=content,
                ) as response,
            ):
                stream = connection.stream
                body = b""
                if read_body and stream:
                    stream.allowance = HEADER_BYTES + BODY_BYTES
                    names = [
                        v.decode("latin-1")
                        for k, v in response.headers
                        if k.lower() == b"content-encoding"
                    ]
                    body = _unpack(names, response.iter_stream(), BODY_BYTES)
                return Reply(
                    status_code=response.status,
                    headers=[(k.decode("latin-1").lower(), _text(v)) for k, v in response.headers],
                    body=body,
                    certificate_expires=stream.certificate_expiry() if stream else None,
                )
        except OutboundError as error:
            error.certificate_valid = _secured(connection)
            raise
        except (httpcore.ProtocolError, httpcore.NetworkError, httpcore.TimeoutException):
            ended = connection.stream is not None and connection.stream.ended
            failure = _failed() if ended else _unreadable()
            failure.certificate_valid = _secured(connection)
            raise failure from None


def _secured(connection: _Connection) -> bool:
    return connection.stream is not None and connection.stream.secured


def _text(value: bytes) -> str:
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        return value.decode("latin-1")
