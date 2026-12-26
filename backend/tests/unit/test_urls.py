import contextlib

import pytest

from app.policy.references import References, load_references
from app.tools.urls import UrlRejected, inspect_url, parse_url


@pytest.mark.parametrize(
    ("raw", "comparison"),
    [
        ("HTTPS://Example.COM", "https://example.com/"),
        ("https://example.com:443/A/b/?z=1&a=%2F#top", "https://example.com/A/b/?z=1&a=%2F"),
        ("http://example.com:80", "http://example.com/"),
        ("http://example.com:8080/x", "http://example.com:8080/x"),
        ("https://bücher.example/ä", "https://xn--bcher-kva.example/ä"),
        ("https://[2606:4700:0:0::1]/", "https://[2606:4700::1]/"),
        ("https://example.com/a//b/", "https://example.com/a//b/"),
        ("https://example.com?", "https://example.com/?"),
    ],
)
def test_comparison_form(raw, comparison):
    url = parse_url(raw)
    assert url.comparison == comparison
    assert url.original == raw


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("example.com", "missing_scheme"),
        ("javascript:alert(1)", "unsupported_scheme"),
        ("ftp://example.com", "unsupported_scheme"),
        ("data:text/html,x", "unsupported_scheme"),
        ("https:example.com", "ambiguous_url"),
        ("https:/example.com", "ambiguous_url"),
        ("https://", "missing_host"),
        ("https:///path", "missing_host"),
        ("https://:80/", "missing_host"),
        ("https://user:pw@example.com", "embedded_credentials"),
        ("https://google.com@evil.example", "embedded_credentials"),
        ("https://a@b@example.com", "ambiguous_url"),
        ("https://example.com\\@evil.example", "ambiguous_url"),
        ("https://exa%6dple.com", "ambiguous_url"),
        ("https://exam ple.com", "ambiguous_url"),
        ("https://example.com/a\tb", "ambiguous_url"),
        ("https://example.com:0", "invalid_port"),
        ("https://example.com:65536", "invalid_port"),
        ("https://example.com:", "invalid_port"),
        ("https://example.com:8a", "invalid_port"),
        ("https://example.com:٨٠", "invalid_port"),
        ("https://127.1/", "ambiguous_url"),
        ("https://2130706433/", "ambiguous_url"),
        ("https://0x7f.0.0.1/", "ambiguous_url"),
        ("https://0177.0.0.1/", "ambiguous_url"),
        ("https://[::1", "ambiguous_url"),
        ("https://[nope]/", "invalid_host"),
        ("https://a..b.com", "invalid_host"),
        ("https://-bad.com", "invalid_host"),
        ("https://" + "a" * 64 + ".com", "invalid_host"),
        ("https://example.com/" + "a" * 9000, "url_too_long"),
    ],
)
def test_rejections(raw, code):
    with pytest.raises(UrlRejected) as caught:
        parse_url(raw)
    assert caught.value.code == code


@pytest.mark.parametrize(
    "raw", ["https://１２７.0.0.1/", "https://example．com/", "https://evil.c℀.example.com/"]
)
def test_lookalike_delimiters_are_never_silently_changed_into_an_ip(raw):
    with contextlib.suppress(UrlRejected):
        assert not parse_url(raw).is_ip


def test_masking_hides_values_and_keeps_structure():
    url = parse_url(
        "https://example.com/reset/abc/me@example.org/Docs/a1b2c3d4e5f6g7?token=s3cret&x=&me%40x.org#frag"
    )
    assert url.masked == "https://example.com/reset/***/***/Docs/***?token=***&x=&****#***".replace(
        "&****", "&***"
    )


def test_masking_escapes_direction_changing_characters():
    assert "\u202e" not in parse_url("https://example.com/\u202egpj.exe").masked


@pytest.fixture
def inspect(policy, references):
    return lambda raw, refs=references: inspect_url(parse_url(raw), policy, refs)


@pytest.mark.parametrize(
    ("query", "count"),
    [
        ("url=https://a.example/x", 1),
        ("RETURN_URL=http://a.example", 1),
        ("q=https%3A%2F%2Fa.example", 1),
        ("%75rl=https://a.example", 1),
        ("q=https://a.example", 0),  # unknown key and no percent encoding
        ("next=hello%20world", 0),
        ("next=%2Fhome", 0),
        ("url=https%253A%252F%252Fa.example", 0),  # decoded once only
        ("url=caf%C3%A9", 0),
        ("a=1&url=https://a.example&next=https://b.example", 2),
    ],
)
def test_nested_urls(inspect, query, count):
    assert len(inspect(f"https://example.com/?{query}").nested_urls) == count


@pytest.mark.parametrize(
    ("raw", "hits"),
    [
        ("https://example.com/google/login", [("Google", "path")]),
        ("https://example.com/notgoogle", []),
        ("https://example.com/Pay%50al", [("PayPal", "path")]),
        ("https://paypal.example.com/", [("PayPal", "subdomain")]),
        ("https://paypal.github.io/", [("PayPal", "subdomain")]),
        ("https://my-paypal_login.example.com/", [("PayPal", "subdomain")]),
        ("https://accounts.google.com/google", []),
        ("https://google.com.example.org/", [("Google", "subdomain")]),
        ("https://google.com/paypal", [("PayPal", "path")]),
        ("https://192.0.2.1/paypal", [("PayPal", "path")]),
    ],
)
def test_brand_tokens(inspect, raw, hits):
    assert [(h.brand, h.location) for h in inspect(raw).brand_hits] == hits


@pytest.mark.parametrize(
    ("raw", "brands"),
    [
        ("https://paypa1.com/", ["PayPal"]),
        ("https://rnicrosoft.com/", ["Microsoft"]),
        ("https://gооgle.com/", ["Google"]),  # Cyrillic o
        ("https://xn--ggle-55da.com/", ["Google"]),  # the same name in Punycode
        ("https://bücher.example/", []),
        ("https://google.com/", []),
        ("https://google.example/", []),  # identical label is not a lookalike
    ],
)
def test_lookalikes(inspect, raw, brands):
    assert [h.brand for h in inspect(raw).lookalikes] == brands


def test_punycode_alone_does_not_add_hyphens_or_digits(inspect):
    features = inspect("https://xn--bcher-kva.example/")
    assert (features.host_hyphens, features.host_digits) == (0, 0)


def test_registrable_domain_and_depth(inspect):
    features = inspect("https://a.b.c.d.example.co.uk/")
    assert (features.registrable_domain, features.subdomain_labels) == ("example.co.uk", 4)
    ip = inspect("https://192.0.2.1/")
    assert ip.is_ip and ip.registrable_domain is None and ip.subdomain_labels is None


def test_missing_reference_data_is_not_a_clean_result(inspect):
    features = inspect("https://paypal.example.com/", References(None, None))
    assert features.brand_hits is None
    assert features.lookalikes is None
    assert features.subdomain_labels is None


def test_altered_reference_file_is_refused(policy, tmp_path):
    (tmp_path / "public_suffix_list.dat").write_text("com\n")
    assert load_references(policy.references, tmp_path) == References(None, None)
