"""Base entity for the Nova Poshta integration."""

from __future__ import annotations

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import NovaPoshtaCoordinator


class NovaPoshtaEntity(CoordinatorEntity[NovaPoshtaCoordinator]):
    """Defines a base Nova Poshta entity."""

    _attr_has_entity_name = True

    @property
    def available(self) -> bool:
        """Keep showing the last known parcels while Nova Poshta doesn't answer."""
        # shortcut: nothing marks the data as stale, add a last-updated attribute if outages last hours
        return self.coordinator.data is not None
