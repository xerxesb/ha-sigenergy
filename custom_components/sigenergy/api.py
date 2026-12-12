"""Small async client for the SigenCloud API (the endpoints the mySigen app uses)."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Awaitable, Callable

import aiohttp

_LOGGER = logging.getLogger(__name__)

CLIENT_BASIC = "Basic c2lnZW46c2lnZW4="
# Mirrors the mySigen iOS app 4.4.1 (build 5385) request headers.
APP_HEADERS = {
    "lang": "en_US",
    "auth-client-id": "sigen",
    "sg-v": "4.4.1",
    "sg-app-version": "4.4.1",
    "sg-bui": "5385",
    "sg-pkg": "com.sigen.sigenMainApp",
    "sg-platform": "app",
    "sg-source": "app",
    "sg-page": "unknown",
    "version": "RELEASE",
    "sg-env": "1",
    "client-server": "aus",
    "User-Agent": "sigen_app/5385 CFNetwork/3896.200.61 Darwin/27.2.0",
    "Accept-Language": "en-AU,en;q=0.9",
    "Accept": "*/*",
}


def clean_token(token: str) -> str:
    """Accept a token pasted with or without the 'bearer ' prefix, quotes or whitespace."""
    t = (token or "").strip().strip('"').strip("'").strip()
    if t.lower().startswith("bearer "):
        t = t[7:].strip()
    return t
MODE_CODES = {"charge": "0", "discharge": "1", "hold": "2", "self_consume": "3", "stop": ""}
DURATIONS = (30, 60, 90, 120)


class SigenAuthError(Exception):
    """Token rejected and could not be refreshed."""


class SigenApiError(Exception):
    """API answered with an error."""


class SigenApi:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        base: str,
        token: str,
        station_id: str,
        refresh_token: str | None = None,
        verify: bool = True,
        on_tokens: Callable[[str, str | None], Awaitable[None] | None] | None = None,
        sg_session: str | None = None,
    ) -> None:
        self._session = session
        self.base = base.rstrip("/")
        self.token = clean_token(token)
        self.refresh_token = (refresh_token or "").strip() or None
        self.station_id = str(station_id).strip()
        self.sg_session = sg_session or str(uuid.uuid4())
        self._ssl = None if verify else False
        self._on_tokens = on_tokens

    def _headers(self) -> dict[str, str]:
        return {**APP_HEADERS, "Authorization": f"bearer {self.token}",
                "Content-Type": "application/json; charset=utf-8",
                "sg-session": self.sg_session, "sg-log-id": str(uuid.uuid4()),
                "sg-ts": str(int(time.time() * 1_000_000))}

    async def _request(self, method: str, path: str, *, params=None, json=None, retry_auth=True) -> dict[str, Any]:
        async with self._session.request(method, self.base + path, headers=self._headers(), params=params,
                                         json=json, ssl=self._ssl, timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status in (401, 403):
                if retry_auth and await self.refresh():
                    return await self._request(method, path, params=params, json=json, retry_auth=False)
                raise SigenAuthError("token rejected")
            if r.status >= 400:
                text = (await r.text())[:200]
                # 424 + "用户凭证已过期" (user credentials expired) = access token expired
                if r.status == 424 or "过期" in text or "expired" in text.lower():
                    if retry_auth and await self.refresh():
                        return await self._request(method, path, params=params, json=json, retry_auth=False)
                    raise SigenAuthError(f"access token expired ({text})")
                raise SigenApiError(f"{path}: HTTP {r.status} {text}")
            body = await r.json(content_type=None)
        code = body.get("code")
        if code in (401, 403, 11003, 11004) and retry_auth and await self.refresh():
            return await self._request(method, path, params=params, json=json, retry_auth=False)
        if code not in (0, None):
            raise SigenApiError(f"{path}: code={code} msg={body.get('msg')}")
        return body

    async def refresh(self) -> bool:
        if not self.refresh_token:
            return False
        data = {"grant_type": "refresh_token", "scope": "server", "refresh_token": self.refresh_token}
        headers = {**APP_HEADERS, "Authorization": CLIENT_BASIC,
                   "Content-Type": "application/x-www-form-urlencoded"}
        try:
            async with self._session.post(self.base + "/auth/oauth/token", data=data, headers=headers,
                                          ssl=self._ssl, timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status >= 400:
                    _LOGGER.warning("Sigenergy token refresh failed: HTTP %s", r.status)
                    return False
                body = await r.json(content_type=None)
        except aiohttp.ClientError as err:
            _LOGGER.warning("Sigenergy token refresh failed: %s", err)
            return False
        d = body.get("data") or body
        token = d.get("access_token") or d.get("accessToken")
        if not token:
            _LOGGER.warning("Sigenergy token refresh returned no token (code=%s)", body.get("code"))
            return False
        self.token = token
        self.refresh_token = d.get("refresh_token") or d.get("refreshToken") or self.refresh_token
        if self._on_tokens:
            res = self._on_tokens(self.token, self.refresh_token)
            if asyncio.iscoroutine(res):
                await res
        _LOGGER.info("Sigenergy access token refreshed")
        return True

    async def energy_flow(self, attempts: int = 4, delay: float = 0.8) -> dict[str, Any]:
        """Live power flow. The cloud sometimes returns nulls until asked to refresh, so retry."""
        path = "/device/sigen/station/energyflow/async"
        data: dict[str, Any] = {}
        for i in range(attempts + 1):
            body = await self._request("GET", path, params={"id": self.station_id,
                                                              "refreshFlag": "true" if i else "false"})
            data = body.get("data") or {}
            if data.get("batterySoc") is not None:
                return data
            await asyncio.sleep(delay)
        return data

    async def set_mode(self, mode: str, duration: int = 30, power_kw: float | None = None) -> dict[str, Any]:
        if mode not in MODE_CODES:
            raise ValueError(f"unknown mode {mode}")
        if mode != "stop" and int(duration) not in DURATIONS:
            raise ValueError(f"duration must be one of {DURATIONS}")
        power = ""
        if mode in ("charge", "discharge") and power_kw is not None:
            if not 0.5 <= float(power_kw) <= 16:
                raise ValueError("power must be 0.5-16 kW")
            power = str(int(round(float(power_kw))))
        body = {
            "enable": mode != "stop",
            "stationId": int(self.station_id),
            "mode": MODE_CODES[mode],
            "duration": str(int(duration)),
            "powerLimitation": power,
        }
        return await self._request("PUT", "/device/energy-profile/instant/manunal", json=body)
