"""The outbound safety path. FRD EV and PR requirements, scenarios J and Q."""

import gzip
import time
from datetime import UTC, datetime

import dns.exception
import dns.message
import dns.query
import dns.resolver
import pytest
import trustme

from app.contracts.actions import CheckStatus
from app.security.destination import is_allowed_port, is_public_address
from app.security.resolver import LookupFailed, NamedResolver
from app.security.transport import BODY_BYTES, HEADER_BYTES, OutboundError
from app.tools.urls import parse_url
from tests.fake_network import PUBLIC, FakeNetwork, http

HOST = "www.example.com"


@pytest.fixture
def network():
    fake = FakeNetwork()
    fake.names[HOST] = [PUBLIC]
    return fake


def get(network, url, timeout=5, **kwargs):
    return network.client().get(parse_url(url), timeout=timeout, **kwargs)


def refused(network, url, **kwargs) -> OutboundError:
    with pytest.raises(OutboundError) as caught:
        get(network, url, **kwargs)
    assert HOST not in caught.value.reason
    return caught.value


def test_request_carries_the_exact_path_and_nothing_private(network):
    reply = get(network, f"http://{HOST}/A%2fb/../c;x?q=%41&b=é#secret")
    assert reply.status_code == 200 and network.dialled == [(PUBLIC, 80)]
    lines = network.requests[0].decode().split("\r\n")
    assert lines[0] == "GET /A%2fb/../c;x?q=%41&b=%C3%A9 HTTP/1.1"
    names = {line.split(":")[0].lower(): line for line in lines[1:] if line}
    assert set(names) == {
        "host", "user-agent", "accept", "accept-encoding", "connection",
    }  # fmt: skip
    assert names["host"] == f"Host: {HOST}"
    assert names["user-agent"] == "User-Agent: QRShield/1.0"


def test_a_post_sends_its_body_once_and_returns_the_whole_answer(network):
    network.answer = lambda *_: http(200, body=b"answer" * 1000)
    content = b"\xff" * 100_000
    reply = network.client().post(
        parse_url(f"https://{HOST}/v1/ask"), content, timeout=5, headers={"X-Key": "k"}
    )
    head, _, body = network.requests[0].partition(b"\r\n\r\n")
    assert head.startswith(b"POST /v1/ask HTTP/1.1") and b"X-Key: k" in head
    assert (body, reply.body) == (content, b"answer" * 1000)
    assert network.dialled == [(PUBLIC, 443)]


@pytest.mark.parametrize(
    "addresses",
    [
        ["10.0.0.5"],
        [PUBLIC, "10.0.0.5"],  # a mixed set is refused whole
        [PUBLIC, "::1"],
        ["::ffff:169.254.169.254"],
        ["64:ff9b::a9fe:a9fe"],
        ["169.254.169.254"],
        ["168.63.129.16"],
        ["fd00:ec2::254"],
    ],
)
def test_unsafe_answers_are_never_dialled(network, addresses):
    network.names[HOST] = addresses
    error = refused(network, f"https://{HOST}/")
    assert (error.status, error.code) == (CheckStatus.POLICY_BLOCKED, "non_public_address")
    assert network.dialled == [] and not error.transient


@pytest.mark.parametrize(
    "url", ["http://169.254.169.254/latest", "https://[::1]/", "http://10.1.1.1/"]
)
def test_unsafe_literal_addresses_are_never_dialled(network, url):
    assert refused(network, url).code == "non_public_address"
    assert network.dialled == [] and network.lookups == []


@pytest.mark.parametrize(
    "url", [f"http://{HOST}:8080/", f"https://{HOST}:80/", f"http://{HOST}:443/"]
)
def test_other_ports_are_never_dialled(network, url):
    assert refused(network, url).code == "port_not_allowed"
    assert network.dialled == [] and network.lookups == []


def test_every_connection_resolves_again(network):
    network.names[HOST] = [[PUBLIC], ["127.0.0.1"]]
    assert get(network, f"http://{HOST}/").status_code == 200
    assert refused(network, f"http://{HOST}/").code == "non_public_address"
    assert len(network.dialled) == 1


def test_a_different_peer_gets_no_request(network):
    network.peer = "10.0.0.9"
    error = refused(network, f"http://{HOST}/")
    assert (error.status, error.code) == (CheckStatus.POLICY_BLOCKED, "peer_mismatch")
    time.sleep(0.05)
    assert network.requests == []


@pytest.mark.parametrize(
    ("code", "status", "transient"),
    [
        ("nxdomain", CheckStatus.UNAVAILABLE, False),
        ("no_addresses", CheckStatus.UNAVAILABLE, False),
        ("resolver_timeout", CheckStatus.TIMED_OUT, True),
        ("resolver_failure", CheckStatus.UNAVAILABLE, True),
    ],
)
def test_incomplete_lookups_stop_the_request(network, code, status, transient):
    network.names[HOST] = code
    error = refused(network, f"http://{HOST}/")
    assert (error.code, error.status, error.transient) == (code, status, transient)
    assert network.dialled == []


def test_redirects_are_returned_and_not_followed(network):
    network.answer = lambda *_: http(302, {"Location": "http://10.0.0.1/"})
    reply = get(network, f"http://{HOST}/")
    assert reply.status_code == 302 and reply.header("location") == ["http://10.0.0.1/"]
    assert len(network.dialled) == 1


def test_valid_tls(network):
    reply = get(network, f"https://{HOST}/")
    assert reply.status_code == 200 and reply.certificate_expires
    assert network.dialled == [(PUBLIC, 443)]


def test_invalid_certificates_stop_before_the_request(network):
    past = datetime(2020, 1, 1, tzinfo=UTC)
    cases = {
        "expired": lambda host: network.authority.issue_cert(host, not_after=past),
        "issued for another name": lambda host: network.authority.issue_cert("other.example"),
        "unknown issuer": trustme.CA().issue_cert,
    }
    for failure, certificate in cases.items():
        network.certificate = certificate
        error = refused(network, f"https://{HOST}/")
        assert (error.code, error.certificate_failure) == ("invalid_certificate", failure)
        assert not error.transient and not error.certificate_valid
    assert network.requests == []


def test_oversized_headers(network):
    network.answer = lambda *_: http(200, {"X-Big": "a" * HEADER_BYTES})
    assert refused(network, f"http://{HOST}/").code in {"response_too_large", "unusable_response"}
    network.answer = lambda *_: http(200, {"X-Big": "a" * 60_000}, b"b" * 100_000)
    assert get(network, f"http://{HOST}/").body == b""  # the body is left unread


def test_bodies_are_bounded_packed_and_unpacked(network):
    def body(content, **headers):
        network.answer = lambda *_: http(200, headers, content)
        return lambda: get(network, f"https://{HOST}/", read_body=True).body

    assert body(b"x" * BODY_BYTES)() == b"x" * BODY_BYTES
    assert body(gzip.compress(b"y" * 1000), **{"Content-Encoding": "gzip"})() == b"y" * 1000
    bad = {
        "response_too_large": [
            (b"x" * (BODY_BYTES + 1), {}),
            (gzip.compress(b"y" * (BODY_BYTES + 1)), {"Content-Encoding": "gzip"}),
        ],
        "unusable_response": [
            (gzip.compress(b"y" * 1000)[:-9], {"Content-Encoding": "gzip"}),
            (b"nonsense", {"Content-Encoding": "gzip"}),
            (b"x", {"Content-Encoding": "br"}),
            (gzip.compress(b"x"), {"Content-Encoding": "gzip, gzip"}),
        ],
    }
    for code, cases in bad.items():
        for content, headers in cases:
            with pytest.raises(OutboundError) as caught:
                body(content, **headers)()
            assert caught.value.code == code


@pytest.mark.parametrize("answer", [b"", b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nshort"])
def test_dropped_connections_can_be_retried(network, answer):
    network.answer = lambda *_: answer
    error = refused(network, f"https://{HOST}/", read_body=True)
    assert error.code == "network_failure" and error.transient and error.certificate_valid


def test_not_http(network):
    network.answer = lambda *_: b"SSH-2.0-OpenSSH_9.6\r\n\r\n"
    assert refused(network, f"http://{HOST}/").code == "unusable_response"


def test_one_deadline_covers_a_slow_drip(network):
    def drip(connection, host, port):
        connection.recv(65536)
        try:
            for byte in b"HTTP/1.1 200 OK\r\n" * 10:
                connection.sendall(bytes([byte]))
                time.sleep(0.03)
        except OSError:
            pass

    network._serve = drip
    started = time.monotonic()
    error = refused(network, f"http://{HOST}/", timeout=0.3)
    assert (error.status, error.transient) == (CheckStatus.TIMED_OUT, True)
    assert time.monotonic() - started < 1


def test_proxy_settings_are_ignored(network, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    get(network, f"http://{HOST}/")
    assert network.dialled == [(PUBLIC, 80)]


def test_ports_and_addresses():
    assert is_allowed_port("http", None) and is_allowed_port("https", 443)
    assert not is_allowed_port("ftp", None)
    assert not is_public_address("64:ff9b::5db8:d70e")  # translation range, refused whole
    assert not is_public_address("fe80::1%eth0")


class Answers:
    def __init__(self, **kinds):
        self.kinds = kinds

    def __call__(self, name, kind, **options):
        assert name == f"{HOST}." and options["search"] is False
        found = self.kinds[kind]
        if isinstance(found, Exception):
            raise found
        rrset = [type("R", (), {"address": a})() for a in found]
        return type("Answer", (), {"rrset": rrset or None})()


def test_named_resolver(monkeypatch):
    resolver = NamedResolver(("192.0.2.53",))
    assert resolver._dns.nameservers == ["192.0.2.53"]

    def ask(**kinds):
        monkeypatch.setattr(resolver._dns, "resolve", Answers(**kinds))
        return resolver.addresses(HOST, 5)

    v6 = "2606:4700::1111"
    assert ask(A=[PUBLIC], AAAA=[v6]) == [PUBLIC, v6]
    assert ask(A=[PUBLIC], AAAA=[]) == [PUBLIC]
    failures = {
        "no_addresses": {"A": [], "AAAA": []},
        "nxdomain": {"A": dns.resolver.NXDOMAIN(), "AAAA": dns.resolver.NXDOMAIN()},
        # One missing answer makes the safety check incomplete, even if the other is fine.
        "resolver_timeout": {"A": [PUBLIC], "AAAA": dns.exception.Timeout()},
        "resolver_failure": {"A": dns.resolver.NoNameservers(), "AAAA": [v6]},
    }
    for code, kinds in failures.items():
        with pytest.raises(LookupFailed) as caught:
            ask(**kinds)
        assert caught.value.code == code


def test_the_resolver_is_asked_for_two_records_of_one_name(monkeypatch):
    """What really leaves: nothing about the page, our network or anyone else."""
    sent = []

    def answer(query, where, **options):
        sent.append((where, options["port"], query))
        return dns.message.make_response(query)

    monkeypatch.setattr(dns.query, "udp", answer)
    with pytest.raises(LookupFailed):
        NamedResolver(("192.0.2.53",)).addresses(HOST, 5)
    assert {(where, port) for where, port, _ in sent} == {("192.0.2.53", 53)}
    questions = [[str(q) for q in query.question] for _, _, query in sent]
    assert sorted(questions) == [[f"{HOST}. IN A"], [f"{HOST}. IN AAAA"]]
    assert not any(query.options or query.additional for _, _, query in sent)


def test_a_server_that_answers_and_leaves_at_once(network):
    """The answer arrives before our side has finished the request."""

    def hasty(connection, host, port):
        connection.sendall(http(204))
        connection.close()

    network._serve = hasty
    codes = set()
    for _ in range(20):
        try:
            codes.add(get(network, f"http://{HOST}/").status_code)
        except OutboundError as error:
            codes.add(error.code)
    assert codes <= {204, "network_failure"}


def test_an_empty_write_after_the_peer_left(network):
    import socket

    from app.security.transport import _Stream

    ours, theirs = socket.socketpair()
    theirs.close()
    stream = _Stream(ours, lambda: 1.0)
    stream.write(b"")
    with pytest.raises(OutboundError):
        stream.write(b"x")
    stream.close()
