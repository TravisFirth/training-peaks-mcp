"""HTTP client for TrainingPeaks unofficial API (tpapi.trainingpeaks.com)."""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from training_peaks_mcp.auth import get_cookie, AuthError

BASE_URL = "https://tpapi.trainingpeaks.com"
TOKEN_ENDPOINT = "/users/v3/token"
MIN_REQUEST_INTERVAL = 0.15


@dataclass
class TokenCache:
    access_token: str | None = None
    expires_at: float = 0.0
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    def is_valid(self, buffer_seconds: int = 60) -> bool:
        return bool(self.access_token) and time.time() < (self.expires_at - buffer_seconds)

    def clear(self) -> None:
        self.access_token = None
        self.expires_at = 0.0


class TPAPIError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        self.status_code = status_code
        super().__init__(message)


class TPClient:
    """Async HTTP client for the TrainingPeaks internal API."""

    _token_cache = TokenCache()
    _cached_athlete_id: int | None = None
    _cached_user_data: dict | None = None

    def __init__(self, timeout: float = 30.0):
        self._http: httpx.AsyncClient | None = None
        self._timeout = timeout
        self._last_request: float = 0.0

    async def __aenter__(self) -> "TPClient":
        self._http = httpx.AsyncClient(timeout=self._timeout)
        return self

    async def __aexit__(self, *args: Any) -> None:
        if self._http:
            await self._http.aclose()
            self._http = None

    async def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < MIN_REQUEST_INTERVAL:
            await asyncio.sleep(MIN_REQUEST_INTERVAL - elapsed)
        self._last_request = time.monotonic()

    async def _exchange_token(self) -> None:
        """Exchange cookie for an OAuth access token. Auto-refreshes on expiry."""
        assert self._http
        cookie = get_cookie()  # Handles all credential resolution + auto-refresh
        await self._throttle()

        resp = await self._http.get(
            f"{BASE_URL}{TOKEN_ENDPOINT}",
            headers={
                "Cookie": f"Production_tpAuth={cookie}",
                "Accept": "application/json",
            },
        )
        if resp.status_code == 401:
            raise TPAPIError(
                "Authentication failed. Run: python -m training_peaks_mcp --auth", 401
            )
        if resp.status_code != 200:
            raise TPAPIError(f"Token exchange failed: HTTP {resp.status_code}", resp.status_code)

        data = resp.json()
        if not data.get("success") or "token" not in data:
            raise TPAPIError("Unexpected token response format")

        token = data["token"]
        self._token_cache.access_token = token["access_token"]
        self._token_cache.expires_at = time.time() + token.get("expires_in", 3600)

    async def _ensure_token(self) -> None:
        if self._token_cache.is_valid():
            return
        async with self._token_cache._lock:
            if self._token_cache.is_valid():
                return
            await self._exchange_token()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token_cache.access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def _request(
        self,
        method: str,
        endpoint: str,
        json: Any = None,
        params: dict[str, Any] | None = None,
        *,
        _retry: bool = True,
    ) -> Any:
        assert self._http
        await self._ensure_token()
        await self._throttle()

        resp = await self._http.request(
            method, f"{BASE_URL}{endpoint}", headers=self._headers(), json=json, params=params
        )

        if resp.status_code == 401 and _retry:
            self._token_cache.clear()
            return await self._request(method, endpoint, json=json, params=params, _retry=False)

        if resp.status_code == 404:
            raise TPAPIError("Resource not found", 404)
        if resp.status_code == 429:
            raise TPAPIError("Rate limited. Wait before retrying.", 429)
        if resp.status_code not in (200, 201, 204):
            raise TPAPIError(f"API error: HTTP {resp.status_code}", resp.status_code)

        if resp.status_code == 204:
            return None
        return resp.json()

    async def get(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        return await self._request("GET", endpoint, params=params)

    async def post(self, endpoint: str, json: Any = None) -> Any:
        return await self._request("POST", endpoint, json=json)

    async def put(self, endpoint: str, json: Any = None) -> Any:
        return await self._request("PUT", endpoint, json=json)

    async def delete(self, endpoint: str) -> Any:
        return await self._request("DELETE", endpoint)

    async def get_user_data(self) -> dict:
        """Get and cache user data from /users/v3/user."""
        if TPClient._cached_user_data is not None:
            return TPClient._cached_user_data
        data = await self.get("/users/v3/user")
        user = data.get("user", data)
        TPClient._cached_user_data = user
        return user

    async def get_athlete_id(self) -> int:
        """Resolve and cache the athlete ID."""
        if TPClient._cached_athlete_id is not None:
            return TPClient._cached_athlete_id

        user = await self.get_user_data()
        athlete_id = user.get("personId")
        if not athlete_id:
            athletes = user.get("athletes", [])
            if athletes:
                athlete_id = athletes[0].get("athleteId")
        if not athlete_id:
            raise TPAPIError("Could not resolve athlete ID from user data")

        TPClient._cached_athlete_id = athlete_id
        return athlete_id
