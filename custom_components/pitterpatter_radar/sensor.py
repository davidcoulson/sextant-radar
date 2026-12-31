"""The untracked people sensor."""
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers import device_registry as dr

from . import _parent_entries, engine
from .const import CORE_DEVICE, DOMAIN, ENTITY_ID, UNIQUE_ID

PARALLEL_UPDATES = 0  # nothing here is polled


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Make the sensor. entry.runtime_data says how it ended; left alone, it failed (__init__.py)."""
    registry = dr.async_get(hass)
    device = next((found for parent in _parent_entries(hass)
                   if (found := registry.async_get_device_by_identifier(CORE_DEVICE, parent.entry_id))), None)
    if device is None:
        entry.runtime_data = "waiting"   # no failure: Home Assistant runs this again by itself
        raise PlatformNotReady("Waiting for PitterPatter")
    sensor = UntrackedSensor()
    # Not device_info: a device belongs to one config entry, so that would make a second one.
    sensor.device_entry = device
    hass.data[f"{DOMAIN}_sensor"] = sensor   # for a removal after an unload that failed (__init__.py)
    async_add_entities([sensor])
    entry.runtime_data = "ready"


class UntrackedSensor(SensorEntity):
    """How many people the mmWave radars see that no tracked thing accounts for.

    A guest, or someone whose phone is on the charger in another room. The
    rooms they are in are an attribute.
    """

    entity_id = ENTITY_ID
    _attr_unique_id = UNIQUE_ID
    _attr_name = "Untracked People"
    _attr_icon = "mdi:account-question"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_should_poll = False

    @property
    def native_value(self):
        return engine.untracked[0]

    @property
    def extra_state_attributes(self):
        return engine.untracked[1]

    async def async_added_to_hass(self) -> None:
        written = list(engine.untracked)   # Home Assistant writes it once this returns

        def changed() -> None:
            if engine.untracked != written:   # the engine reports every reading
                written[:] = engine.untracked
                self.async_write_ha_state()

        def stop() -> None:
            engine.on_untracked = None

        engine.on_untracked = changed
        self.async_on_remove(stop)
