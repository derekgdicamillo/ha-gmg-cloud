"""Config flow for GMG Cloud integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import GMGApiError, GMGAuthError, GMGCloudApi
from .const import (
    CONF_CAPTURE_MODE,
    CONF_PREFERRED_MODE,
    CONF_REFRESH_TOKEN,
    DOMAIN,
    GRILL_MODE_GRILL,
    GRILL_MODES,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): str,
    }
)

STEP_REAUTH_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): str,
    }
)


class GMGCloudConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for GMG Cloud."""

    VERSION = 1
    _reauth_entry: ConfigEntry | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            email = user_input[CONF_EMAIL].lower()
            password = user_input[CONF_PASSWORD]

            await self.async_set_unique_id(email)
            self._abort_if_unique_id_configured()

            api = GMGCloudApi(
                self.hass,
                email,
                password=password,
                session=async_get_clientsession(self.hass),
            )
            try:
                await api.async_authenticate()
                grills = await api.async_get_grills()
            except GMGAuthError:
                errors["base"] = "invalid_auth"
            except GMGApiError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected exception during setup")
                errors["base"] = "unknown"
            else:
                if not grills:
                    errors["base"] = "no_grills"
                else:
                    data: dict[str, Any] = {CONF_EMAIL: email}
                    if api.refresh_token:
                        data[CONF_REFRESH_TOKEN] = api.refresh_token
                    else:
                        # Fallback if Cognito did not return a refresh token
                        data[CONF_PASSWORD] = password
                    return self.async_create_entry(
                        title=f"GMG ({email})",
                        data=data,
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication when credentials are invalid."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Prompt for a new password during reauth."""
        errors: dict[str, str] = {}
        entry = self._reauth_entry
        if entry is None:
            return self.async_abort(reason="reauth_successful")

        email = entry.data[CONF_EMAIL]

        if user_input is not None:
            password = user_input[CONF_PASSWORD]
            api = GMGCloudApi(
                self.hass,
                email,
                password=password,
                session=async_get_clientsession(self.hass),
            )
            try:
                await api.async_authenticate()
                await api.async_get_grills()
            except GMGAuthError:
                errors["base"] = "invalid_auth"
            except GMGApiError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected exception during reauth")
                errors["base"] = "unknown"
            else:
                new_data = {CONF_EMAIL: email}
                if api.refresh_token:
                    new_data[CONF_REFRESH_TOKEN] = api.refresh_token
                else:
                    new_data[CONF_PASSWORD] = password
                return self.async_update_reload_and_abort(
                    entry,
                    data=new_data,
                    reason="reauth_successful",
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_DATA_SCHEMA,
            description_placeholders={"email": email},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> GMGCloudOptionsFlow:
        """Create the options flow."""
        return GMGCloudOptionsFlow()


class GMGCloudOptionsFlow(config_entries.OptionsFlow):
    """Handle options for preferred power-on mode and capture mode."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = self.config_entry.options.get(CONF_PREFERRED_MODE, GRILL_MODE_GRILL)
        capture = bool(self.config_entry.options.get(CONF_CAPTURE_MODE, False))
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_PREFERRED_MODE, default=current): vol.In(
                        list(GRILL_MODES)
                    ),
                    vol.Optional(CONF_CAPTURE_MODE, default=capture): bool,
                }
            ),
        )
