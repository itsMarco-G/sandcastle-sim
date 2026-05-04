"""Unit tests for ``sandcastle_sim.prod.ha_client`` (REST surface).

We use ``httpx.MockTransport`` to fake HA responses without spinning
up a server. The WS helper is exercised in integration tests, not
here — fake-WS testing is more code than it's worth at this stage.
"""

from __future__ import annotations

import json
from typing import Callable, Dict

import httpx
import pytest

from sandcastle_sim.prod import ha_client as ha


def _transport(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _client(handler, *, token="t", verify_tls=True) -> ha.HAClient:
    return ha.HAClient(
        "http://homeassistant.local:8123",
        token=token,
        verify_tls=verify_tls,
        transport=_transport(handler),
    )


# --------------------------------------------------------------- url helpers


@pytest.mark.parametrize(
    "http,ws",
    [
        ("http://homeassistant.local:8123", "ws://homeassistant.local:8123/api/websocket"),
        ("https://ha.example.com", "wss://ha.example.com/api/websocket"),
        ("http://192.168.1.5:8123/", "ws://192.168.1.5:8123/api/websocket"),
    ],
)
def test_http_to_ws(http, ws):
    assert ha.http_to_ws(http) == ws


def test_http_to_ws_rejects_garbage():
    with pytest.raises(ValueError):
        ha.http_to_ws("not-a-url")


def test_normalise_url_strips_trailing_slash():
    assert ha.normalise_url("http://x/") == "http://x"
    assert ha.normalise_url("http://x") == "http://x"


# --------------------------------------------------------------- ping_unauthenticated


def test_ping_unauthenticated_accepts_401():
    def handler(request):
        assert request.url.path == "/api/"
        assert "authorization" not in {k.lower() for k in request.headers.keys()}
        return httpx.Response(401)
    with _client(handler, token=None) as c:
        c.ping_unauthenticated()


def test_ping_unauthenticated_rejects_200():
    def handler(request):
        return httpx.Response(200, json={"hello": "world"})
    with _client(handler, token=None) as c:
        with pytest.raises(ha.HANotHomeAssistantError):
            c.ping_unauthenticated()


def test_ping_unauthenticated_rejects_404():
    def handler(request):
        return httpx.Response(404)
    with _client(handler, token=None) as c:
        with pytest.raises(ha.HANotHomeAssistantError):
            c.ping_unauthenticated()


def test_ping_unauthenticated_unreachable():
    def handler(request):
        raise httpx.ConnectError("refused")
    with _client(handler, token=None) as c:
        with pytest.raises(ha.HAUnreachableError):
            c.ping_unauthenticated()


def test_ping_unauthenticated_timeout():
    def handler(request):
        raise httpx.TimeoutException("slow")
    with _client(handler, token=None) as c:
        with pytest.raises(ha.HAUnreachableError):
            c.ping_unauthenticated()


# --------------------------------------------------------------- ping_authenticated


def test_ping_authenticated_returns_message_and_version():
    def handler(request):
        if request.url.path == "/api/":
            assert request.headers.get("authorization") == "Bearer t"
            return httpx.Response(200, json={"message": "API running."})
        if request.url.path == "/api/config":
            return httpx.Response(200, json={"version": "2026.4.2", "location_name": "Home"})
        return httpx.Response(404)
    with _client(handler) as c:
        body = c.ping_authenticated()
        assert body["message"] == "API running."
        assert body["version"] == "2026.4.2"


def test_ping_authenticated_401_token_rejected():
    def handler(request):
        return httpx.Response(401)
    with _client(handler) as c:
        with pytest.raises(ha.HAUnauthorizedError):
            c.ping_authenticated()


def test_ping_authenticated_403_forbidden():
    def handler(request):
        return httpx.Response(403)
    with _client(handler) as c:
        with pytest.raises(ha.HAForbiddenError):
            c.ping_authenticated()


def test_ping_authenticated_unexpected_payload():
    def handler(request):
        return httpx.Response(200, json={"some": "thing"})
    with _client(handler) as c:
        with pytest.raises(ha.HANotHomeAssistantError):
            c.ping_authenticated()


def test_ping_authenticated_no_token_raises_pre_wire():
    """Calling without a token should raise before going to the network."""
    def handler(request):
        raise AssertionError("should not have gone to the wire")
    with _client(handler, token=None) as c:
        with pytest.raises(ha.HAUnauthorizedError):
            c.ping_authenticated()


# --------------------------------------------------------------- list_states / get_state


def test_list_states_returns_list():
    states = [
        {"entity_id": "light.kitchen", "state": "off"},
        {"entity_id": "light.living_room", "state": "on"},
    ]
    def handler(request):
        if request.url.path == "/api/states":
            return httpx.Response(200, json=states)
        return httpx.Response(404)
    with _client(handler) as c:
        assert c.list_states() == states


def test_list_states_401():
    def handler(request):
        return httpx.Response(401)
    with _client(handler) as c:
        with pytest.raises(ha.HAUnauthorizedError):
            c.list_states()


def test_list_states_non_list_payload():
    def handler(request):
        return httpx.Response(200, json={"oops": True})
    with _client(handler) as c:
        with pytest.raises(ha.HABadResponseError):
            c.list_states()


def test_get_state_404():
    def handler(request):
        return httpx.Response(404)
    with _client(handler) as c:
        with pytest.raises(ha.HACallFailedError) as exc:
            c.get_state("light.nope")
        assert "not found" in str(exc.value)


def test_get_state_returns_dict():
    def handler(request):
        return httpx.Response(200, json={"entity_id": "light.kitchen", "state": "off"})
    with _client(handler) as c:
        s = c.get_state("light.kitchen")
        assert s["state"] == "off"


# --------------------------------------------------------------- call_service


def test_call_service_payload_includes_entity_id():
    seen: Dict[str, dict] = {}
    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["path"] = request.url.path
        return httpx.Response(200, json=[{"entity_id": "light.kitchen", "state": "on"}])
    with _client(handler) as c:
        out = c.call_service("light", "turn_on", entity_id="light.kitchen")
        assert seen["path"] == "/api/services/light/turn_on"
        assert seen["body"] == {"entity_id": "light.kitchen"}
        assert out[0]["state"] == "on"


def test_call_service_extra_data_merged():
    seen: Dict[str, dict] = {}
    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=[])
    with _client(handler) as c:
        c.call_service("light", "turn_on", entity_id="light.kitchen", data={"brightness": 200})
        assert seen["body"] == {"brightness": 200, "entity_id": "light.kitchen"}


def test_call_service_empty_response_is_ok():
    """HA returns [] when the call was a no-op (e.g. already on)."""
    def handler(request):
        return httpx.Response(200, json=[])
    with _client(handler) as c:
        assert c.call_service("light", "turn_on", entity_id="light.kitchen") == []


def test_call_service_500_raises_call_failed():
    def handler(request):
        return httpx.Response(500, text="boom")
    with _client(handler) as c:
        with pytest.raises(ha.HACallFailedError):
            c.call_service("light", "turn_on", entity_id="light.kitchen")


def test_call_service_non_list_response():
    def handler(request):
        return httpx.Response(200, json={"oops": True})
    with _client(handler) as c:
        with pytest.raises(ha.HABadResponseError):
            c.call_service("light", "turn_on", entity_id="light.kitchen")


# --------------------------------------------------------------- ws_url


def test_ws_url_property():
    with _client(lambda r: httpx.Response(401)) as c:
        assert c.ws_url == "ws://homeassistant.local:8123/api/websocket"


# --------------------------------------------------------------- timeout / verify


def test_verify_tls_passed_to_httpx_client():
    """Smoke check: the constructor stores verify_tls and httpx accepts it."""
    c = ha.HAClient("https://x", token="t", verify_tls=False)
    assert c.verify_tls is False
    c.close()
