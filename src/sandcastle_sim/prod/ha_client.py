"""Prod-profile client for the user's existing Home Assistant.

This module is the **only** place the prod profile speaks to HA. It is
intentionally minimal:

* Sync REST for the routine surface (ping, version, list states, call
  service). Onboarding and most CLI commands are interactive and
  short-lived; sync code is easier to read and test, and httpx gives
  us reasonable timeouts and TLS knobs out of the box.
* A tiny async helper (``subscribe_state_changes``) for the verification
  round-trip during onboarding. The WS connection is short-lived; we do
  not keep a long-lived event stream here. The MCP server's existing
  ``mcp_server.ha_client`` is a separate long-lived client for a
  different lifecycle and is unaffected by this module.

We do **not** speak MQTT in prod — see ``docs/security.md`` §8 for the
rationale. The prod profile has exactly one chokepoint, and this is it.

Error model: every public function raises a typed exception drawn from
``HAClientError`` so callers (especially ``onboard.py``) can produce
specific messages without parsing strings.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, List, Optional
from urllib.parse import urlparse

import httpx


# --------------------------------------------------------------- exceptions


class HAClientError(Exception):
    """Base for all HAClient failures."""


class HAUnreachableError(HAClientError):
    """Connection refused, DNS failure, or timeout."""


class HANotHomeAssistantError(HAClientError):
    """Got a response, but it doesn't look like Home Assistant.

    Typically: wrong port (some other HTTP service is listening) or
    HA returning an unexpected payload shape (corrupted install).
    """


class HAUnauthorizedError(HAClientError):
    """HA returned 401 — token rejected or missing where required."""


class HAForbiddenError(HAClientError):
    """HA returned 403 — token lacks permission for this call.

    Long-Lived Access Tokens are full-scope by default, so this is
    unexpected enough to warrant its own type.
    """


class HABadResponseError(HAClientError):
    """HA returned a non-JSON or unexpectedly-shaped response."""


class HACallFailedError(HAClientError):
    """Service call returned a non-2xx that isn't 401/403."""


# --------------------------------------------------------------- helpers


def http_to_ws(http_url: str) -> str:
    """Map ``http(s)://host:port[/...]`` to ``ws(s)://host:port/api/websocket``."""
    parsed = urlparse(http_url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"invalid HA URL {http_url!r}")
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return f"{scheme}://{parsed.netloc}/api/websocket"


def normalise_url(url: str) -> str:
    """Strip a trailing slash so ``f'{url}/api/...'`` doesn't double-slash.

    httpx tolerates double slashes on most servers, but some reverse
    proxies rewrite or 404 on them. Cheap to be tidy.
    """
    return url.rstrip("/")


# --------------------------------------------------------------- client


class HAClient:
    """Sync REST client for the prod profile.

    Use as a context manager so the underlying ``httpx.Client`` is
    closed deterministically::

        with HAClient(url, token, verify_tls=True) as ha:
            ha.ping_authenticated()
            entities = ha.list_states()

    ``token`` may be ``None`` only for ``ping_unauthenticated``; any
    other call without a token raises ``HAUnauthorizedError`` before
    going to the wire.
    """

    def __init__(
        self,
        url: str,
        token: Optional[str] = None,
        *,
        verify_tls: bool = True,
        timeout: float = 5.0,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.url = normalise_url(url)
        self.token = token
        self.verify_tls = verify_tls
        self.timeout = timeout
        self._client = httpx.Client(
            base_url=self.url,
            timeout=timeout,
            verify=verify_tls,
            transport=transport,
        )

    # ----- lifecycle

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "HAClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ----- low-level

    def _headers(self, *, with_token: bool) -> Dict[str, str]:
        h = {"Content-Type": "application/json"}
        if with_token:
            if not self.token:
                raise HAUnauthorizedError("no token configured for this call")
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _request(
        self,
        method: str,
        path: str,
        *,
        with_token: bool,
        json_body: Optional[dict] = None,
    ) -> httpx.Response:
        try:
            return self._client.request(
                method,
                path,
                headers=self._headers(with_token=with_token),
                json=json_body,
            )
        except httpx.TimeoutException as e:
            raise HAUnreachableError(f"timed out talking to {self.url}: {e}") from e
        except httpx.ConnectError as e:
            raise HAUnreachableError(f"could not connect to {self.url}: {e}") from e
        except httpx.RequestError as e:
            raise HAUnreachableError(f"network error talking to {self.url}: {e}") from e

    @staticmethod
    def _parse_json(resp: httpx.Response) -> Any:
        try:
            return resp.json()
        except json.JSONDecodeError as e:
            raise HABadResponseError(
                f"expected JSON from HA, got {resp.text[:200]!r}"
            ) from e

    # ----- public surface

    def ping_unauthenticated(self) -> None:
        """Confirm something HA-shaped is at ``self.url``.

        We expect ``GET /api/`` without a token to return **401** —
        that is HA telling us "I'm here, but you need to authenticate".
        Any other status indicates either a non-HA service on this
        port or a network problem.
        """
        resp = self._request("GET", "/api/", with_token=False)
        if resp.status_code == 401:
            return
        if 200 <= resp.status_code < 300:
            # A real HA never returns 200 unauthenticated on /api/.
            raise HANotHomeAssistantError(
                f"{self.url}/api/ returned 200 unauthenticated; this doesn't "
                "look like Home Assistant. Wrong port?"
            )
        raise HANotHomeAssistantError(
            f"{self.url}/api/ returned {resp.status_code}; expected 401 from a "
            "running HA. Is HA actually listening on this port?"
        )

    def ping_authenticated(self) -> Dict[str, Any]:
        """Validate the token and return ``{message, version}``.

        Raises ``HAUnauthorizedError`` on 401, ``HAForbiddenError`` on
        403, ``HANotHomeAssistantError`` on a 200 that doesn't look
        like HA's payload. The returned dict always contains at least
        a ``version`` key.
        """
        resp = self._request("GET", "/api/", with_token=True)
        if resp.status_code == 401:
            raise HAUnauthorizedError(
                "HA rejected the token. LLATs typically start with 'eyJ' and "
                "are ~180 chars; did the whole thing copy?"
            )
        if resp.status_code == 403:
            raise HAForbiddenError(
                "Token works but lacks permission for /api/. Is this an LLAT, "
                "or an OAuth/scoped token?"
            )
        if not (200 <= resp.status_code < 300):
            raise HACallFailedError(
                f"GET /api/ returned {resp.status_code}: {resp.text[:200]}"
            )
        body = self._parse_json(resp)
        if not isinstance(body, dict) or "message" not in body:
            raise HANotHomeAssistantError(
                f"got 200 from /api/ but payload doesn't look like HA: {body!r}"
            )
        # The version is in a separate header; HA exposes it on /api/config
        # too. We use /api/config because it's authoritative and not in the
        # ping body on older HA. One extra round-trip on onboarding only.
        version = self._fetch_version()
        return {"message": body.get("message"), "version": version}

    def _fetch_version(self) -> str:
        resp = self._request("GET", "/api/config", with_token=True)
        if not (200 <= resp.status_code < 300):
            raise HACallFailedError(
                f"GET /api/config returned {resp.status_code}: {resp.text[:200]}"
            )
        body = self._parse_json(resp)
        version = body.get("version") if isinstance(body, dict) else None
        if not isinstance(version, str) or not version:
            raise HANotHomeAssistantError(
                f"/api/config did not return a version string: {body!r}"
            )
        return version

    def list_states(self) -> List[Dict[str, Any]]:
        """Return all entity states.

        Raises ``HAUnauthorizedError`` / ``HAForbiddenError`` /
        ``HACallFailedError`` on non-2xx, ``HABadResponseError`` on
        unparseable JSON.
        """
        resp = self._request("GET", "/api/states", with_token=True)
        if resp.status_code == 401:
            raise HAUnauthorizedError("token rejected on /api/states")
        if resp.status_code == 403:
            raise HAForbiddenError("token lacks permission for /api/states")
        if not (200 <= resp.status_code < 300):
            raise HACallFailedError(
                f"GET /api/states returned {resp.status_code}: {resp.text[:200]}"
            )
        body = self._parse_json(resp)
        if not isinstance(body, list):
            raise HABadResponseError(f"/api/states returned non-list: {body!r}")
        return body

    def get_state(self, entity_id: str) -> Dict[str, Any]:
        resp = self._request("GET", f"/api/states/{entity_id}", with_token=True)
        if resp.status_code == 404:
            raise HACallFailedError(f"entity {entity_id!r} not found in HA")
        if resp.status_code == 401:
            raise HAUnauthorizedError("token rejected on /api/states/<id>")
        if not (200 <= resp.status_code < 300):
            raise HACallFailedError(
                f"GET /api/states/{entity_id} returned {resp.status_code}"
            )
        body = self._parse_json(resp)
        if not isinstance(body, dict):
            raise HABadResponseError(f"/api/states/{entity_id} not a dict: {body!r}")
        return body

    def call_service(
        self,
        domain: str,
        service: str,
        *,
        entity_id: Optional[str] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Call ``/api/services/<domain>/<service>``.

        HA returns a list of entities whose state changed. Empty list is
        valid (e.g. light already on, ``turn_on`` is a no-op).
        """
        payload: Dict[str, Any] = dict(data or {})
        if entity_id is not None:
            payload["entity_id"] = entity_id
        resp = self._request(
            "POST", f"/api/services/{domain}/{service}",
            with_token=True, json_body=payload,
        )
        if resp.status_code == 401:
            raise HAUnauthorizedError("token rejected on service call")
        if resp.status_code == 403:
            raise HAForbiddenError("token lacks permission for this service call")
        if not (200 <= resp.status_code < 300):
            raise HACallFailedError(
                f"POST /api/services/{domain}/{service} returned "
                f"{resp.status_code}: {resp.text[:200]}"
            )
        body = self._parse_json(resp)
        if not isinstance(body, list):
            raise HABadResponseError(f"service call response not a list: {body!r}")
        return body

    @property
    def ws_url(self) -> str:
        return http_to_ws(self.url)


# --------------------------------------------------------------- WS helper


@asynccontextmanager
async def subscribe_state_changes(
    url: str,
    token: str,
    entity_id: str,
    *,
    verify_tls: bool = True,
) -> AsyncIterator["StateChangeWatcher"]:
    """Open a WS, authenticate, subscribe to ``state_changed`` for one entity.

    Yields a watcher with ``await watcher.wait(timeout)`` returning the
    next matching event. The connection is torn down on context exit.

    Used by onboarding's verification round-trip: we want to know HA
    actually saw the state change after our service call, not just
    that the REST call returned 200.
    """
    import websockets  # local import keeps module-level startup cheap

    ssl_param = None
    if http_to_ws(url).startswith("wss://") and not verify_tls:
        import ssl
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ssl_param = ctx

    ws = await websockets.connect(http_to_ws(url), ssl=ssl_param, max_size=4 * 1024 * 1024)
    try:
        hello = json.loads(await ws.recv())
        if hello.get("type") != "auth_required":
            raise HABadResponseError(f"unexpected first WS msg: {hello!r}")
        await ws.send(json.dumps({"type": "auth", "access_token": token}))
        ack = json.loads(await ws.recv())
        if ack.get("type") != "auth_ok":
            raise HAUnauthorizedError(f"WS auth failed: {ack!r}")

        # Subscribe to state_changed for our one entity.
        await ws.send(json.dumps({
            "id": 1,
            "type": "subscribe_events",
            "event_type": "state_changed",
        }))
        sub_ack = json.loads(await ws.recv())
        if not sub_ack.get("success", False):
            raise HABadResponseError(f"WS subscribe failed: {sub_ack!r}")

        yield StateChangeWatcher(ws, entity_id)
    finally:
        try:
            await ws.close()
        except Exception:
            pass


class StateChangeWatcher:
    """Receive-side helper for ``subscribe_state_changes``."""

    def __init__(self, ws: Any, entity_id: str) -> None:
        self._ws = ws
        self._entity_id = entity_id

    async def wait(self, timeout: float) -> Dict[str, Any]:
        """Return the first state_changed event for our entity within ``timeout``.

        Raises ``asyncio.TimeoutError`` if nothing arrives in time.
        """
        async def _consume() -> Dict[str, Any]:
            while True:
                raw = await self._ws.recv()
                msg = json.loads(raw)
                if msg.get("type") != "event":
                    continue
                event = msg.get("event") or {}
                if event.get("event_type") != "state_changed":
                    continue
                data = event.get("data") or {}
                if data.get("entity_id") == self._entity_id:
                    return event
        return await asyncio.wait_for(_consume(), timeout=timeout)
