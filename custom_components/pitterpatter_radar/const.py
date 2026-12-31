"""Names and versions; imports nothing, so the config flow loads quickly."""
DOMAIN = "pitterpatter_radar"

# The integration this one adds to, and the oldest release and the interface versions (its api.py) it works with.
PARENT = "pitterpatter"
PARENT_NAME = "PitterPatter"
PARENT_URL = "https://github.com/davidcoulson/pitterpatter"
# The release that carries the radar interface: set it to that release's number before publishing.
MIN_PITTERPATTER = "2026.12.28.2"
INTERFACES = (1,)
# The identifier of the core's own device, which the sensor sits on.
CORE_DEVICE = ("pitterpatter", "pitterpatter_system")
# The sensor keeps the names it has in the core.
ENTITY_ID = "sensor.pitterpatter_untracked_people"
UNIQUE_ID = "pitterpatter_untracked_people"
# hass.data: the timer that ends the rooms' answer kept over a reload.
ROOMS_UNTIL = f"{DOMAIN}_rooms_until"
