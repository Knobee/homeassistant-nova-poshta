"""The Nova Poshta integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from .const import (
    CONF_SETTLEMENTS,
    DOMAIN,
)
from .coordinator import (
    InvalidAuth,
    NovaPoshtaCoordinator,
    parcels_store,
    statuses_store,
)

PLATFORMS = [Platform.SENSOR]

_LOGGER = logging.getLogger(__name__)


async def update_listener(hass, entry):
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Nova Poshta from a config entry."""

    coordinator = NovaPoshtaCoordinator(
        entry.data,
        hass,
        entry.options.get(CONF_SETTLEMENTS),
    )

    try:
        await coordinator.async_validate_input()
        await coordinator.async_config_entry_first_refresh()

    except InvalidAuth as invalid_auth_error:
        raise ConfigEntryAuthFailed from invalid_auth_error
    except (ConnectionError, ConfigEntryNotReady) as error:
        # Nova Poshta doesn't answer: go on with the last known parcels if there
        # are any, the coordinator keeps trying. Otherwise not ready rather than
        # failed, so HA retries instead of leaving the entry dead until a manual
        # reload.
        if not await coordinator.async_restore():
            raise ConfigEntryNotReady(str(error)) from error

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(update_listener))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Forget the parcels of a removed entry."""
    await statuses_store(hass, entry.entry_id).async_remove()
    await parcels_store(hass, entry.entry_id).async_remove()
