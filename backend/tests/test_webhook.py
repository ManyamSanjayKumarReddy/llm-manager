"""The alert webhook is only called at public addresses, and at the address that was checked."""

import httpx
import pytest

from llm_manager.services.webhook import (
    DestinationRefusedError,
    addresses_for,
    check_url,
    is_public,
    post_json,
)

PUBLIC = "93.184.216.34"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.9",
        "192.168.1.5",
        "169.254.169.254",  # the cloud's metadata service
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0",  # noqa: S104
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fd00::1",
        "::ffff:127.0.0.1",  # a private IPv4 in IPv6 clothes
        "::ffff:10.0.0.1",
    ],
)
def test_private_and_special_addresses_are_not_public(address: str) -> None:
    assert not is_public(address)


@pytest.mark.parametrize("address", [PUBLIC, "8.8.8.8", "2606:2800:220:1::1"])
def test_public_addresses_are_public(address: str) -> None:
    assert is_public(address)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]:8000/x",
        "https://10.0.0.5/hook",
        "http://localhost:9000/x",
        "https://wiki.internal/hook",
        "https://printer.local/x",
        "https://user:secret@hooks.example.com/x",  # credentials in the address
        "ftp://hooks.example.com/x",
        "https:///x",
        "https://hooks.example.com:notaport/x",
    ],
)
def test_addresses_that_must_not_be_called_are_refused_when_saved(url: str) -> None:
    with pytest.raises(DestinationRefusedError):
        check_url(url)


def test_a_public_address_is_accepted_and_its_port_is_known() -> None:
    assert check_url("https://hooks.slack.com/services/T/B/x") == ("hooks.slack.com", 443)
    assert check_url("http://hooks.example.com:8080/x") == ("hooks.example.com", 8080)


def test_private_addresses_can_be_allowed_by_the_operator() -> None:
    assert check_url("http://10.0.0.5:8065/hooks/x", allow_private=True) == ("10.0.0.5", 8065)
    assert check_url("http://chat.internal/x", allow_private=True)[0] == "chat.internal"
    with pytest.raises(DestinationRefusedError):  # credentials are never allowed
        check_url("http://u:p@10.0.0.5/x", allow_private=True)


async def test_a_name_that_points_inside_is_refused_even_when_one_answer_is_public() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return [PUBLIC, "10.0.0.7"]  # a rebinding trick: one good answer, one bad one

    with pytest.raises(DestinationRefusedError, match=r"10\.0\.0\.7"):
        await addresses_for("https://hooks.example.com/x", resolver=resolver)
    allowed = await addresses_for(
        "https://hooks.example.com/x", allow_private=True, resolver=resolver
    )
    assert allowed == [PUBLIC, "10.0.0.7"]


async def test_a_name_that_cannot_be_resolved_is_refused() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        raise DestinationRefusedError(f"{host} could not be resolved")

    with pytest.raises(DestinationRefusedError, match="resolved"):
        await addresses_for("https://nowhere.example.com/x", resolver=resolver)


class Recorder:
    """A transport that remembers what was sent and answers as the test says."""

    def __init__(self, *, status: int = 200, refuse_first: int = 0) -> None:
        self.seen: list[httpx.Request] = []
        self._status = status
        self._refuse = refuse_first

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self._refuse > 0:
            self._refuse -= 1
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(self._status, request=request)


async def named(host: str, port: int) -> list[str]:
    return [PUBLIC]


async def test_the_request_goes_to_the_checked_address_with_the_name_kept() -> None:
    sent = Recorder()
    await post_json(
        "https://hooks.example.com/services/x?y=1",
        {"text": "hi"},
        resolver=named,
        transport=httpx.MockTransport(sent),
    )
    (request,) = sent.seen
    assert request.url.host == PUBLIC  # not looked up a second time
    assert request.url.path == "/services/x"
    assert request.url.query == b"y=1"
    assert request.headers["host"] == "hooks.example.com"
    assert request.extensions["sni_hostname"] == "hooks.example.com"  # the TLS check uses the name


async def test_an_ipv6_address_is_sent_in_brackets_and_the_port_kept() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return ["2606:2800:220:1::1"]

    sent = Recorder()
    await post_json(
        "http://hooks.example.com:8080/x",
        {},
        resolver=resolver,
        transport=httpx.MockTransport(sent),
    )
    assert sent.seen[0].url.host == "2606:2800:220:1::1"
    assert sent.seen[0].url.port == 8080
    assert sent.seen[0].headers["host"] == "hooks.example.com:8080"


async def test_the_next_address_is_tried_when_one_does_not_answer() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return [PUBLIC, "8.8.8.8"]

    sent = Recorder(refuse_first=1)
    await post_json(
        "https://hooks.example.com/x", {}, resolver=resolver, transport=httpx.MockTransport(sent)
    )
    assert [r.url.host for r in sent.seen] == [PUBLIC, "8.8.8.8"]


async def test_nothing_is_sent_to_a_private_address() -> None:
    sent = Recorder()

    async def inside(host: str, port: int) -> list[str]:
        return ["169.254.169.254"]

    for url, resolver in (
        ("http://169.254.169.254/latest/meta-data/", None),
        ("https://sneaky.example.com/x", inside),
    ):
        with pytest.raises(DestinationRefusedError):
            await post_json(url, {}, resolver=resolver, transport=httpx.MockTransport(sent))
    assert sent.seen == []


async def test_redirects_are_not_followed_and_errors_are_raised() -> None:
    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/"}, request=request)

    with pytest.raises(httpx.HTTPStatusError):
        await post_json(
            "https://hooks.example.com/x",
            {},
            resolver=named,
            transport=httpx.MockTransport(redirect),
        )
    with pytest.raises(httpx.HTTPStatusError):
        await post_json(
            "https://hooks.example.com/x",
            {},
            resolver=named,
            transport=httpx.MockTransport(Recorder(status=500)),
        )
