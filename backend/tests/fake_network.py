"""Real sockets, HTTP and TLS without a network: each dial returns one end of a socket pair."""

import re
import socket
import ssl
import threading
from collections.abc import Callable
from functools import lru_cache

import trustme

from app.security.resolver import LookupFailed
from app.security.transport import SafeClient

PUBLIC = "93.184.215.14"
AUTHORITY = trustme.CA()  # creating one is slow, and tests never change it
_issue = lru_cache(AUTHORITY.issue_cert)


def http(status: int, headers: dict[str, str] | None = None, body: bytes = b"") -> bytes:
    lines = [f"HTTP/1.1 {status} Test"]
    lines += [f"{k}: {v}" for k, v in {"Content-Length": str(len(body))}.items()]
    lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
    return "\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + body


def _complete(request: bytes) -> bool:
    head, found, body = request.partition(b"\r\n\r\n")
    length = re.search(rb"(?i)\r\ncontent-length: (\d+)", head)
    return bool(found) and len(body) >= int(length[1] if length else 0)


class FakeNetwork:
    """`names` maps hosts to addresses, or to a failure code. `answer` gets the raw request."""

    def __init__(self, answer: Callable[[str, bytes], bytes] | None = None) -> None:
        self.names: dict[str, list | str] = {}
        self.answer = answer or (lambda host, request: http(200))
        self.dialled: list[tuple[str, int]] = []
        self.lookups: list[str] = []
        self.requests: list[bytes] = []
        self.peer: str | None = None
        self.authority = AUTHORITY
        self.certificate: Callable[[str], trustme.LeafCert] = _issue
        self._last_host = ""

    # Resolver

    def addresses(self, host: str, timeout: float) -> list[str]:
        self.lookups.append(host)
        self._last_host = host
        found = self.names.get(host, "nxdomain")
        if isinstance(found, str):
            raise LookupFailed(found)
        if found and isinstance(found[0], list):  # one answer per lookup, for rebinding
            return found.pop(0) if len(found) > 1 else found[0]
        return list(found)

    # Dialler

    def dial(self, address: str, port: int, timeout: float) -> tuple[socket.socket, str]:
        self.dialled.append((address, port))
        ours, theirs = socket.socketpair()
        host = self._last_host or address
        threading.Thread(target=self._serve, args=(theirs, host, port), daemon=True).start()
        return ours, self.peer or address

    def _serve(self, connection: socket.socket, host: str, port: int) -> None:
        connection.settimeout(5)
        try:
            if port == 443:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                self.certificate(host).configure_cert(context)
                connection = context.wrap_socket(connection, server_side=True)
            request = b""
            while not _complete(request):
                chunk = connection.recv(65536)
                if not chunk:
                    return
                request += chunk
            self.requests.append(request)
            connection.sendall(self.answer(host, request))
        except OSError:
            pass
        finally:
            connection.close()

    def client(self, **kwargs) -> SafeClient:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # the same checks, one authority
        self.authority.configure_trust(context)
        return SafeClient(self, dial=self.dial, ssl_context=context, **kwargs)
