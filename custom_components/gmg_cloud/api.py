"""GMG Cloud API Client."""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import aiohttp

from .const import (
    API_BASE_URL,
    API_TIMEOUT,
    COGNITO_CLIENT_ID,
    COGNITO_USER_POOL_ID,
    CMD_POWER_OFF,
)
from .util import decode_app_commands, dedupe_grills

if TYPE_CHECKING:
    from .capture import CaptureRecorder

_LOGGER = logging.getLogger(__name__)


class GMGAuthError(Exception):
    """Authentication error."""


class GMGApiError(Exception):
    """API error."""


class GMGGrillNotReadyError(GMGApiError):
    """Command refused: the grill is pending or offline in the GMG cloud.

    Nothing is sent. GMG would otherwise queue the command and run it whenever
    the grill next checks in, possibly unattended.
    """


class GMGCloudApi:
    """GMG Cloud API client.

    Discovered from reverse engineering the GMG Prime Flutter app:
    - Auth: AWS Cognito SRP (us-east-1)
    - State endpoint: GET /grill/{connectionType}|{grillId}/state
    - Command endpoint: PUT /grill/{connectionType}|{grillId}/command
      (Content-Type: application/octet-stream)
    """

    def __init__(
        self,
        hass: Any,
        email: str,
        *,
        password: str | None = None,
        refresh_token: str | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        """Initialize the API client.

        ``hass`` must provide ``async_add_executor_job`` (Home Assistant or a test double).
        """
        self.hass = hass
        self.email = email
        self.password = password
        self._refresh_token = refresh_token
        self._id_token: str | None = None
        self._cognito: Any = None
        self._session = session
        self._grills: list[dict] = []
        self._raw_grills: list[dict] = []
        self._not_ready: dict[str, str] = {}
        self._timeout = aiohttp.ClientTimeout(total=API_TIMEOUT)
        self._capture: CaptureRecorder | None = None

    def set_capture(self, capture: CaptureRecorder | None) -> None:
        """Attach or clear the opt-in capture recorder."""
        self._capture = capture

    def _auth_claims(self) -> dict[str, Any] | None:
        """Return redacted JWT claim metadata for capture (never the token)."""
        if not self._capture or not self._capture.enabled:
            return None
        from .capture import jwt_claims

        return jwt_claims(self._id_token)

    def _maybe_capture_http(
        self,
        *,
        method: str,
        url: str,
        status: int | None,
        request_meta: dict[str, Any] | None = None,
        response_body: Any = None,
    ) -> None:
        """Record a redacted HTTP exchange when capture is enabled."""
        if not self._capture or not self._capture.enabled:
            return
        self._capture.record_http(
            method=method,
            url=url,
            status=status,
            request_meta=request_meta,
            response_body=response_body,
            auth_claims=self._auth_claims(),
        )

    @property
    def refresh_token(self) -> str | None:
        """Return the current Cognito refresh token, if any."""
        if self._cognito and getattr(self._cognito, "refresh_token", None):
            return self._cognito.refresh_token
        return self._refresh_token

    async def async_authenticate(self) -> bool:
        """Authenticate with AWS Cognito using password or refresh token."""
        try:
            self._id_token = await self.hass.async_add_executor_job(
                self._sync_authenticate
            )
            if self._capture and self._capture.enabled:
                self._capture.record(
                    "auth",
                    {
                        "method": "password" if self.password else "refresh_token",
                        "success": self._id_token is not None,
                        "auth_claims": self._auth_claims(),
                    },
                )
            return self._id_token is not None
        except GMGAuthError:
            if self._capture and self._capture.enabled:
                self._capture.record(
                    "auth",
                    {
                        "method": "password" if self.password else "refresh_token",
                        "success": False,
                    },
                )
            raise
        except Exception as err:
            _LOGGER.error("Authentication failed: %s", err)
            raise GMGAuthError(f"Authentication failed: {err}") from err

    def _sync_authenticate(self) -> str | None:
        """Synchronous authentication with Cognito."""
        try:
            from pycognito import Cognito
        except ImportError as err:
            raise GMGAuthError("pycognito package not installed") from err

        cognito = Cognito(
            COGNITO_USER_POOL_ID,
            COGNITO_CLIENT_ID,
            username=self.email,
        )

        if self._refresh_token and not self.password:
            cognito.refresh_token = self._refresh_token
            try:
                cognito.renew_access_token()
            except Exception as err:
                raise GMGAuthError(f"Refresh token invalid: {err}") from err
        elif self.password:
            try:
                cognito.authenticate(password=self.password)
            except Exception as err:
                raise GMGAuthError(f"Invalid credentials: {err}") from err
        else:
            raise GMGAuthError("No credentials available")

        self._cognito = cognito
        self._refresh_token = cognito.refresh_token
        _LOGGER.info("Authenticated with GMG Cloud as %s", self.email)
        return cognito.id_token

    async def _async_refresh_token(self) -> bool:
        """Refresh the authentication token if expired."""
        if not self._cognito and not self._refresh_token and not self.password:
            return False
        try:
            await self.hass.async_add_executor_job(self._sync_refresh_token)
            if self._capture and self._capture.enabled:
                self._capture.record(
                    "auth_refresh",
                    {"success": True, "auth_claims": self._auth_claims()},
                )
            return True
        except Exception as err:
            _LOGGER.warning("Token refresh failed, re-authenticating: %s", err)
            if self._capture and self._capture.enabled:
                self._capture.record(
                    "auth_refresh",
                    {"success": False, "error": str(err)},
                )
            if self.password or self._refresh_token:
                try:
                    return await self.async_authenticate()
                except GMGAuthError:
                    return False
            return False

    def _sync_refresh_token(self) -> None:
        """Synchronous token refresh."""
        if not self._cognito:
            from pycognito import Cognito

            self._cognito = Cognito(
                COGNITO_USER_POOL_ID,
                COGNITO_CLIENT_ID,
                username=self.email,
            )
            if self._refresh_token:
                self._cognito.refresh_token = self._refresh_token
        self._cognito.renew_access_token()
        self._id_token = self._cognito.id_token
        self._refresh_token = self._cognito.refresh_token

    def _get_session(self) -> aiohttp.ClientSession:
        """Return the provided session or Home Assistant's shared session."""
        if self._session is None or self._session.closed:
            from homeassistant.helpers.aiohttp_client import async_get_clientsession

            self._session = async_get_clientsession(self.hass)
        return self._session

    def _headers(self, content_type: str = "application/json") -> dict[str, str]:
        """Get API headers. No Bearer prefix per GMG API."""
        return {
            "Authorization": self._id_token or "",
            # The Prime app sends this on every call (cognito/google/apple/facebook)
            "x-auth-type": "cognito",
            "Content-Type": content_type,
        }

    @staticmethod
    def _grill_path(grill: dict) -> str:
        """Build the grill path segment: {connectionType}|{grillId}."""
        conn_type = grill.get("connectionType", "remote")
        grill_id = grill.get("grillId", "")
        return quote(f"{conn_type}|{grill_id}", safe="")

    async def _request_raw(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        auth_retry: bool = False,
    ) -> tuple[int, bytes]:
        """Perform an HTTP request with a single 401/403 refresh retry.

        Returns (status_code, body_bytes).
        """
        if not self._id_token:
            raise GMGApiError("Not authenticated")

        session = self._get_session()
        req_headers = headers or self._headers()

        try:
            async with session.request(
                method,
                url,
                headers=req_headers,
                data=data,
                timeout=self._timeout,
            ) as response:
                body = await response.read()
                status = response.status
        except TimeoutError as err:
            raise GMGApiError(f"Request timed out: {url}") from err
        except aiohttp.ClientError as err:
            raise GMGApiError(f"Request failed: {err}") from err

        if status in (401, 403):
            if auth_retry:
                raise GMGAuthError("Authentication failed after token refresh")
            _LOGGER.info("Token expired, refreshing...")
            if not await self._async_refresh_token():
                raise GMGAuthError("Unable to refresh authentication token")
            retry_headers = dict(req_headers)
            retry_headers["Authorization"] = self._id_token or ""
            return await self._request_raw(
                method,
                url,
                headers=retry_headers,
                data=data,
                auth_retry=True,
            )

        return status, body

    async def async_get_grills(self) -> list[dict]:
        """Get list of grills for the account."""
        url = f"{API_BASE_URL}/grill"
        status, body = await self._request_raw("GET", url)
        if status == 200:
            raw_grills = json.loads(body.decode())
            self._maybe_capture_http(
                method="GET",
                url=url,
                status=status,
                response_body=raw_grills,
            )
            # Keep the undeduped list: the sibling (local) record can hold a
            # command backlog (see async_get_sibling_records)
            self._raw_grills = [g for g in raw_grills if isinstance(g, dict)]
            # One entry per grillId (GMG lists a grill as both local and remote)
            self._grills = dedupe_grills(raw_grills)
            return self._grills
        self._maybe_capture_http(
            method="GET",
            url=url,
            status=status,
            response_body=body.decode(errors="replace")[:500],
        )
        raise GMGApiError(
            f"Failed to get grills: {status} - {body.decode(errors='replace')[:200]}"
        )

    async def async_get_account_id(self) -> str | None:
        """Read-only GET /account; return the account id, e.g. "cognito.<uuid>".

        A grill in Server Mode reports to the account whose USER ID the app wrote
        to it over Bluetooth during setup/recovery. If the phone app is signed in
        with Google/Apple (id "google."/"apple."), that is a different GMG account
        from this email/password login, and this login's state stays "pending".
        """
        status, body = await self._request_raw("GET", f"{API_BASE_URL}/account")
        if status != 200:
            return None
        try:
            data = json.loads(body.decode())
        except ValueError:
            return None
        value = data.get("id") if isinstance(data, dict) else None
        return value if isinstance(value, str) else None

    async def async_get_grill_state(self, grill: dict) -> dict | None:
        """Get current state of a grill.

        Returns None when the grill is offline (HTTP 404).
        Raises on auth or unexpected API/network errors.
        """
        path = self._grill_path(grill)
        url = f"{API_BASE_URL}/grill/{path}/state"
        status, body = await self._request_raw("GET", url)
        if status == 200:
            state = json.loads(body.decode())
            self._maybe_capture_http(
                method="GET",
                url=url,
                status=status,
                response_body=state,
            )
            return state
        if status == 404:
            _LOGGER.debug("Grill %s not currently online", grill.get("grillId"))
            self._maybe_capture_http(
                method="GET",
                url=url,
                status=status,
                response_body={"offline": True},
            )
            return None
        self._maybe_capture_http(
            method="GET",
            url=url,
            status=status,
            response_body=body.decode(errors="replace")[:500],
        )
        raise GMGApiError(
            f"Failed to get grill state: {status} - {body.decode(errors='replace')[:200]}"
        )

    def set_grill_ready(self, grill_id: str | None, block_reason: str | None) -> None:
        """Record (from the coordinator) whether commands may be sent to a grill."""
        if not grill_id:
            return
        if block_reason:
            self._not_ready[grill_id] = block_reason
        else:
            self._not_ready.pop(grill_id, None)

    async def async_get_sibling_records(self, grill: dict) -> list[dict[str, Any]]:
        """Read-only: inspect the other connectionType records for this grillId.

        GMG lists one grill as both "local" and "remote". Earlier versions sent
        commands to whichever came first (local), leaving a backlog there that
        the remote record, and so HA's state polling, never shows.
        Returns [{"connectionType", "has_state", "queued_commands"}].
        """
        grill_id = grill.get("grillId")
        used = grill.get("connectionType", "remote")
        out: list[dict[str, Any]] = []
        for other in self._raw_grills:
            conn = other.get("connectionType")
            if other.get("grillId") != grill_id or not conn or conn == used:
                continue
            state = await self.async_get_grill_state(other)
            queued = decode_app_commands((state or {}).get("appCommands"))
            out.append(
                {
                    "connectionType": conn,
                    "has_state": state is not None,
                    "has_telemetry": bool(state and "grillTemp" in state),
                    "queued_commands": queued if queued is not None else [],
                }
            )
        return out

    async def async_send_command(self, grill: dict, command_data: bytes) -> bool:
        """Send command to grill as application/octet-stream."""
        reason = self._not_ready.get(grill.get("grillId", ""))
        if reason:
            raise GMGGrillNotReadyError(
                f"Grill {grill.get('grillId')} is {reason} in the GMG cloud; "
                "command not sent (it would be queued and could run unattended "
                "when the grill next checks in)"
            )
        path = self._grill_path(grill)
        url = f"{API_BASE_URL}/grill/{path}/command"
        headers = self._headers("application/octet-stream")
        cmd_text = command_data.decode(errors="replace")
        status, body = await self._request_raw(
            "PUT", url, headers=headers, data=command_data
        )
        self._maybe_capture_http(
            method="PUT",
            url=url,
            status=status,
            request_meta={"command": cmd_text, "content_type": "application/octet-stream"},
            response_body=body.decode(errors="replace")[:500] if body else None,
        )
        if status in (200, 201, 202):
            _LOGGER.info("Command sent successfully to %s", grill.get("grillId"))
            return True
        raise GMGApiError(
            f"Failed to send command: {status} - {body.decode(errors='replace')[:200]}"
        )

    async def async_set_grill_temp(self, grill: dict, temp: int) -> bool:
        """Set grill target temperature (150-550°F). Command: UT{NNN}!"""
        temp = max(150, min(550, temp))
        return await self.async_send_command(grill, f"UT{temp:03d}!".encode())

    async def async_set_food_probe1_temp(self, grill: dict, temp: int) -> bool:
        """Set food probe 1 target temperature (100-250°F). Command: UF{NNN}!"""
        temp = max(100, min(250, temp))
        return await self.async_send_command(grill, f"UF{temp:03d}!".encode())

    async def async_set_food_probe2_temp(self, grill: dict, temp: int) -> bool:
        """Set food probe 2 target temperature (100-250°F). Command: Uf{NNN}!"""
        temp = max(100, min(250, temp))
        return await self.async_send_command(grill, f"Uf{temp:03d}!".encode())

    async def async_power_on_grill(self, grill: dict) -> bool:
        """Power on in grill mode. Command: UK001!"""
        return await self.async_send_command(grill, b"UK001!")

    async def async_power_on_smoke(self, grill: dict) -> bool:
        """Power on in smoke mode. Command: UK002!"""
        return await self.async_send_command(grill, b"UK002!")

    async def async_power_on_pizza(self, grill: dict) -> bool:
        """Power on in pizza mode. Command: UK003!"""
        return await self.async_send_command(grill, b"UK003!")

    async def async_power_on_mode(self, grill: dict, mode: str) -> bool:
        """Power on in the requested mode (grill/smoke/pizza)."""
        if mode == "smoke":
            return await self.async_power_on_smoke(grill)
        if mode == "pizza":
            return await self.async_power_on_pizza(grill)
        return await self.async_power_on_grill(grill)

    async def async_power_off(self, grill: dict) -> bool:
        """Shut the grill down (the grill runs its own cool-down). Command: UK004!

        This is GrillProtocol.powerOff in the GMG Prime app. "UN!" is NOT power
        off: in the app it is getFirmware, which is why 2.3.0 Off did nothing.
        """
        return await self.async_send_command(grill, CMD_POWER_OFF)

    def get_cached_grills(self) -> list[dict]:
        """Get cached list of grills."""
        return self._grills

    def set_cached_grills(self, grills: list[dict]) -> None:
        """Update the cached grill list."""
        self._grills = grills
