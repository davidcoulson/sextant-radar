"""The one module that talks to PitterPatter's core, through hass.data["pitterpatter"]["api"], fetched anew each time."""
import contextlib

from .const import DOMAIN, PARENT

# What api.py must have. A core without it keeps doing radar itself and the add-on waits.
NEEDS = ("sections", "layout_version", "tuning", "state", "tap", "register_hook", "register_command", "release_entities",
         "fixes", "room_presence", "add_pin", "room_polygons", "room_at", "floor_frame", "push")
# (api, its layout_version) and the floors made of it: sections() copies, and the radars are read several times a second.
_floors = (None, None, None)
_owners = (None, None, {})


def core(hass):
    """PitterPatter's interface while it is set up, else None."""
    return (hass.data.get(PARENT) or {}).get("api")


def usable(api) -> bool:
    return all(hasattr(api, name) for name in NEEDS)


def floors(hass):
    """Each floor's {"name", "scale", "radars", "rooms"}, or None while no layout is read. Read it, never change it."""
    global _floors
    api = core(hass)
    version = api.layout_version()
    if _floors[0] is not api or _floors[1] != version:
        stored = api.sections("floor").get("floor")
        _floors = api, version, None if stored is None else [
            {"name": f.get("name"), "scale": f.get("scale"), "radars": f.get("radars") or [],
             "rooms": [{"name": z.get("entity_id"), "no_go": bool(z.get("no_go")), "hold_s": z.get("hold_s"),
                        "presence_entity": z.get("presence_entity")} for z in f.get("zones") or [] if isinstance(z, dict)]}
            for f in stored]
    return _floors[2]


def owners(hass):
    """Thing -> the person it belongs to, for the things that have one. Read it, never change it."""
    global _owners
    api = core(hass)
    version = api.layout_version()
    if _owners[0] is not api or _owners[1] != version:
        stored = api.sections("thing_owners").get("thing_owners")
        _owners = api, version, {t: p for t, p in (stored if isinstance(stored, dict) else {}).items() if isinstance(p, str) and p.startswith("person.")}
    return _owners[2]


def room_polygons(hass, floor):
    return core(hass).room_polygons(floor)


def room_at(hass, floor, x, y):
    return core(hass).room_at(floor, x, y)


def tuning(hass, name):
    return core(hass).tuning(name)


def fixes(hass):
    return core(hass).fixes()


def floor_frame(hass, floor):
    """Which plan frame the floor is in: it goes up with every move."""
    return core(hass).floor_frame(floor)[0]


def state(hass, entity_id):
    return core(hass).state(entity_id)


def room_presence(hass, rooms):
    # Also called while unloading, when PitterPatter may have been reloaded into a release without it.
    if (api := core(hass)) is not None and usable(api):
        api.room_presence(DOMAIN, rooms)


def push(hass, tracks):
    # Also called while unloading, as room_presence.
    if (api := core(hass)) is not None and usable(api):
        api.push(radar_targets=tracks)


async def add_pin(hass, entity, floor, x, y, **pin):
    return await core(hass).add_pin(DOMAIN, entity, floor, x, y, **pin)


def tap(hass, kind, name, function, **how):
    """``function`` as the cycle recorder follows it. Fetched for each call, as api.tap asks."""
    return core(hass).tap(kind, name, function, **how)


async def release_entities(hass, entity_ids):
    await core(hass).release_entities(entity_ids)


def register(api, keep, *, adjust_fix, forget, floor_moved, radar_targets, commands, floor_renamed=None) -> None:
    """Give the core what it calls; ``keep`` takes each remover."""
    keep(api.register_hook(DOMAIN, "adjust_fix", lambda entity, floor, _layout: adjust_fix(entity, floor)))
    keep(api.register_hook(DOMAIN, "forget", forget))
    keep(api.register_hook(DOMAIN, "floor_moved", floor_moved))
    keep(api.register_hook(DOMAIN, "payload", lambda _what: {"radar_targets": radar_targets()}))
    if floor_renamed:
        with contextlib.suppress(ValueError):   # a PitterPatter from before floors could be renamed
            keep(api.register_hook(DOMAIN, "floor_renamed", floor_renamed))
    for name, handler in commands.items():
        keep(api.register_command(name, handler))
