"""The mmWave radars: reading them on their own clock, following what they see, and pairing it with the things.

Moved from PitterPatter's group_radar.py. The core is reached through link.py only."""
import asyncio
import functools
import logging
import math
import time

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from shapely.geometry import Point

from . import link
from . import radars as radars_mod
from .const import ROOMS_UNTIL

_LOGGER = logging.getLogger(__name__)


# --- mmWave radars (radars.py) ---------------------------------------------------
#
# A floor's "radars" are placed on the Edit page: {"radar_id", "device_id",
# "cords", "heading", "flip", "height_m", "room", "mount", "z_ref"}. On its
# own clock (_radar_loop, every mmwave_tick_s), PitterPatter reads every placed
# radar's targets, puts them on the plan, drops the ones in a no-go area,
# merges the ones two radars see of one person, follows them as tracks
# (radars.Tracker: smoothed, verified, held), and pairs them with the
# things whose Bluetooth fix (last cycle's "raw") is nearest. A paired
# thing is placed on its track; an unpaired track is someone PitterPatter has
# no device for. A room with a track in it is occupied (link.room_presence).

RADAR_SPECS_TTL_S = 60.0
RADAR_IDLE_S = 5.0            # between looks for a placed radar when there is none
RADAR_FRESH_S = 30.0          # a thing's last fix older than this cannot claim a target
AUTO_PIN_STILL_S = 60.0       # both still this long before a pin is taken
AUTO_PIN_EVERY_S = 1800.0     # at most one automatic pin per thing per half hour
AUTO_PIN_SOURCE = "mmwave"
_radar_specs_cache = {"at": 0.0, "specs": {}}
# The last reading's tracks and claims: {"t", "targets": [...], "claims": {thing: track}}
_radar_frame = {"t": 0.0, "targets": [], "claims": {}}
_radar_tracker = radars_mod.Tracker()
_radar_pushed = None          # what the subscribers were last sent, to send only changes
# thing -> {"radar", "cords", "since"} while one target and that thing stay still
_radar_still = {}
_radar_last_pin = {}
def _radar_specs(hass, now=None):
    """Every device that reports mmWave target coordinates: {device_id: spec}.

    Found from the registries (no configuration): any device with
    target_N_x / target_N_y entities, cached for a minute.
    """
    now = time.time() if now is None else now
    if now - _radar_specs_cache["at"] < RADAR_SPECS_TTL_S and _radar_specs_cache["specs"]:
        return _radar_specs_cache["specs"]
    specs = link.tap(hass, "reads", "registry.radars", _find_radars, default={})(hass)
    _radar_specs_cache.update(at=now, specs=specs)
    return specs


def _find_radars(hass):
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    by_device = {}
    for entry in ent_reg.entities.values():
        if entry.device_id and not entry.disabled_by:
            by_device.setdefault(entry.device_id, []).append(entry.entity_id)
    specs = {}
    for device_id, ids in by_device.items():
        spec = radars_mod.device_spec(ids)
        if spec is None:
            continue
        dev = dev_reg.async_get(device_id)
        spec["name"] = (dev.name_by_user or dev.name or device_id) if dev else device_id
        spec["model"] = dev.model if dev else None
        spec["area_id"] = dev.area_id if dev else None
        # For the Edit page's Find box: names often carry only the MAC's tail.
        spec["macs"] = sorted(v for kind, v in getattr(dev, "connections", ()) if kind in ("mac", "bluetooth")) if dev else []
        specs[device_id] = spec
    return specs


def _radar_claim(hass, entity, floor_name):
    """The target this thing claimed this cycle, if fusion is on and it is fresh."""
    if not link.tuning(hass, "mmwave_fusion"):
        return None
    t = (_radar_frame.get("claims") or {}).get(entity)
    if not t or t.get("floor") != floor_name or time.time() - _radar_frame.get("t", 0) > RADAR_FRESH_S:
        return None
    return t


# What an mmWave target can be: a person or an animal - the radar sees bodies,
# not objects. So only a thing that goes with one can claim a target: a phone
# or a watch, a person, a pet (and an unclassified thing, which is usually a
# phone nobody classed). An AirPods case or a Tile on the office desk sits a
# metre from whoever is at the desk, and used to be the nearest fix to them:
# it would claim the person, be moved onto them, and could become a pin.
# The core's rooms.PET_CLASSES.
PET_CLASSES = frozenset({"cat", "dog", "paw"})
RADAR_CLAIM_CLASSES = frozenset({"", "phone", "watch", "person", "man", "woman", "child", "paw", "dog", "cat"})

# A sensor this close to a room (it is usually on the wall) is in that room;
# a target this far outside its room still counts, since the walls are drawn
# by hand and the radar's fixes jitter.
RADAR_ROOM_AUTO_M = 0.5
RADAR_ROOM_MARGIN_M = 0.3


def _radar_room(hass, floor, radar):
    """The room a radar's targets are kept to: (name, polygon), or (None, None)
    for no limit.

    The radar's ``room`` is "*" for no limit, a room's name, or unset for the
    room the sensor is in. This radar model sees through drywall: without the
    limit, someone on the couch behind the office wall is a target too.
    """
    want = radar.get("room")
    if want == "*":
        return None, None
    if want == "auto":
        want = None
    scale = floor.get("scale")
    polys = [(name, poly) for name, poly, no_go in link.room_polygons(hass, floor.get("name")) if not no_go]
    if want:
        for name, poly in polys:
            if name == want:
                return name, poly
    if not polys or not isinstance(scale, (int, float)) or scale <= 0:
        return None, None
    at = Point(float(radar["cords"]["x"]), float(radar["cords"]["y"]))
    dist, name, poly = min(((poly.distance(at), name, poly) for name, poly in polys), key=lambda t: t[0])
    return (name, poly) if dist <= RADAR_ROOM_AUTO_M * scale else (None, None)


def _radar_targets(hass, floor, radar, spec):
    """One radar's targets on the plan, each marked ``outside`` when it is
    beyond the radar's room (see _radar_room)."""
    scale = floor["scale"]
    room, poly = _radar_room(hass, floor, radar)
    margin = RADAR_ROOM_MARGIN_M * scale
    out = []
    for index, x, y, speed, z in radars_mod.read_targets(spec, functools.partial(link.state, hass)):
        px, py = radars_mod.to_plan(radar, x, y, scale, z, three_d=bool(spec.get("has_z")))
        outside = poly is not None and poly.distance(Point(px, py)) > margin
        height = radars_mod.target_height_m(radar, z)
        out.append({"index": index, "cords": [round(px, 1), round(py, 1)], "x_m": round(x, 2), "y_m": round(y, 2),
                    "z_m": None if z is None else round(z, 2),
                    "height_m": None if height is None else round(height, 2), "posture": radars_mod.posture(height),
                    "speed": speed, "outside": outside, "limit": room})
    return out


def _radar_names(target):
    """Display names, with stable IDs for unnamed radar members."""
    members = target.get("radars") or [target.get("radar")]
    names = target.get("radar_names") or [target.get("radar_name")]
    return [str(name or (members[i] if i < len(members) else None) or "radar")
            for i, name in enumerate(names)]


def _merge_radar_targets(hass, floors, targets):
    """One target per person: the targets two or more radars on a floor see
    within mmwave_merge_m of each other become one - unless the radars are
    kept to different rooms - at their mean, with every
    radar that saw it in ``radars`` (and ``radar_names``). Its speed is the
    fastest of theirs (still only if all agree), its height their mean."""
    radius_m = link.tuning(hass, "mmwave_merge_m")
    out = []
    for floor in dict.fromkeys(t["floor"] for t in targets):
        scale = next((f.get("scale") for f in floors if f.get("name") == floor), None) or 1.0
        mine = [(i, t["radar"], tuple(t["cords"]), t.get("limit")) for i, t in enumerate(targets) if t["floor"] == floor]
        for keys in radars_mod.merge(mine, radius_m * scale):
            group = [targets[i] for i in keys]
            first = group[0]
            speeds = [t["speed"] for t in group if t["speed"] is not None]
            heights = [t["height_m"] for t in group if t.get("height_m") is not None]
            height = round(sum(heights) / len(heights), 2) if heights else None
            out.append({**first,
                        "cords": [round(sum(t["cords"][0] for t in group) / len(group), 1),
                                  round(sum(t["cords"][1] for t in group) / len(group), 1)],
                        "speed": max(speeds) if speeds else None,
                        "height_m": height, "posture": radars_mod.posture(height),
                        "radars": [t["radar"] for t in group], "radar_names": [_radar_names(t)[0] for t in group]})
    return out


async def _radar_once(hass):
    """One pass of the radar loop."""
    return await _radar_cycle(hass)


async def _radar_loop(hass):
    """Read the radars on their own clock, every mmwave_tick_s: a person
    crossing a room is a different thing to watch than a phone's Bluetooth
    fix, and the 15 s cycle would show every third step. Idles while no
    radar is placed, and while PitterPatter is not set up."""
    tick, placed = RADAR_IDLE_S, False   # while PitterPatter is away, as at the last look
    while True:
        try:
            if link.core(hass) is not None:
                tick = link.tuning(hass, "mmwave_tick_s")
                placed = await link.tap(hass, "tick", "radar", _radar_once)(hass)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - a radar must never stop the loop
            _LOGGER.debug("Radars not read: %s", e)
            placed = True
        await asyncio.sleep(tick if placed else max(tick, RADAR_IDLE_S))


def _radar_push(hass, tracks):
    """Send the subscribers the tracks alone, when they changed since the
    last send: the rows go with the cycle, and a walk is a dozen readings
    between cycles."""
    global _radar_pushed
    shape = tuple((t["id"], t["state"], t["cords"][0], t["cords"][1], t.get("thing"), t.get("room")) for t in tracks)
    if shape == _radar_pushed:
        return
    _radar_pushed = shape
    try:
        link.push(hass, tracks)
    except Exception as e:  # noqa: BLE001 - the picture is never the point
        _LOGGER.debug("Radar tracks not pushed: %s", e)


# The untracked people sensor's [state, attributes], and what tells it of a new one (sensor.py).
untracked = [None, {}]
on_untracked = None
# Whether the rooms hold an answer of ours, to take back when the last radar and sensor go.
_rooms_told = False
_first_reading = None          # when the radars were first read since reset()


def _report_untracked(count, attrs):
    untracked[:] = count, attrs
    if on_untracked is not None:
        on_untracked()


def _tell_rooms(hass, rooms):
    global _rooms_told
    if until := hass.data.pop(ROOMS_UNTIL, None):   # the word kept over a reload is replaced here
        until.cancel()
    _rooms_told = bool(rooms)
    link.room_presence(hass, rooms)


# (floor, room) -> when the room's presence sensor last read on (radars.presence_rooms).
_room_presence_on = {}
# Track id -> the pet tag that claimed it: a held track keeps it, so a cat walking out of
# reach does not leave a person behind for the hold.
_radar_pet_claims = {}
# Track id -> the thing that claimed it last reading: it keeps the track while it stays near (radars.pair).
_radar_held = {}


def _room_holds(floors):
    """(floor, room) -> the room's own Hold, where it has one."""
    return {(f.get("name"), z["name"]): float(z["hold_s"]) for f in floors for z in f["rooms"]
            if not z["no_go"] and isinstance(z["hold_s"], (int, float)) and z["hold_s"] >= 0}


def _presence_sensors(hass, floors):
    """(floor, room) -> is the room's presence sensor on."""
    return {(f.get("name"), z["name"]): getattr(link.state(hass, z["presence_entity"]), "state", None) == "on"
            for f in floors for z in f["rooms"]
            if not z["no_go"] and isinstance(z["presence_entity"], str) and z["presence_entity"]}


async def _radar_cycle(hass, now=None):
    """One reading: every placed radar's targets, followed as tracks and
    paired with things; the untracked count, the rooms and the subscribers
    told; automatic pins taken. True when a radar is placed."""
    global _radar_frame, _first_reading
    now = time.time() if now is None else now
    floors = link.floors(hass)
    if floors is None:
        return False
    placed = [(f, r) for f in floors for r in (f.get("radars") or [])
              if isinstance(r, dict) and r.get("device_id") and isinstance(r.get("cords"), dict)]
    if not placed:
        sensors = _presence_sensors(hass, floors) if link.tuning(hass, "mmwave_rooms") else {}
        if sensors:
            # No radar on the plan: the rooms' presence sensors alone, on the radar's clock.
            if _radar_frame["targets"] or _radar_tracker.tracks:   # a radar just taken off
                _radar_frame = {"t": now, "targets": [], "claims": {}}
                _radar_tracker.clear()
                _report_untracked(0, {"rooms": [], "targets": []})
                _radar_push(hass, [])
            _tell_rooms(hass, radars_mod.presence_rooms(
                {}, sensors, _room_presence_on, now, _room_holds(floors), link.tuning(hass, "mmwave_hold_s")))
            return True
        _room_presence_on.clear()
        if _radar_frame["targets"] or _radar_tracker.tracks or _rooms_told or ROOMS_UNTIL in hass.data:
            _radar_frame = {"t": now, "targets": [], "claims": {}}
            _radar_tracker.clear()
            _report_untracked(0, {"rooms": [], "targets": []})
            _tell_rooms(hass, {})
            _radar_push(hass, [])
        return False
    specs = _radar_specs(hass, now)
    targets = []
    # How many targets each radar sees - through the wall too, and before two
    # radars' views of one person become one: an automatic pin needs a
    # sensor that sees only them (a thing beside its owner on the other side
    # of the wall could otherwise claim the one inside).
    seen_by = {}
    for floor, radar in placed:
        scale = floor.get("scale")
        spec = specs.get(radar["device_id"])
        if spec is None or not isinstance(scale, (int, float)) or scale <= 0:
            continue
        for t in _radar_targets(hass, floor, radar, spec):
            seen_by[radar.get("radar_id")] = seen_by.get(radar.get("radar_id"), 0) + 1
            if t["outside"]:
                continue                     # behind a wall: someone else's room
            if any(no_go and polygon.contains(Point(*t["cords"])) for _, polygon, no_go in link.room_polygons(hass, floor["name"])):
                continue                     # the stairwell, or the garden through the window
            targets.append({"floor": floor["name"], "radar": radar.get("radar_id"), "radar_name": spec.get("name") or radar["device_id"],
                            "index": t["index"], "cords": t["cords"], "speed": t["speed"],
                            "height_m": t["height_m"], "posture": t["posture"], "limit": t["limit"], "thing": None})
    targets = _merge_radar_targets(hass, floors, targets)
    for t in targets:
        t["room"] = link.room_at(hass, t["floor"], *t["cords"])
    # Follow them as tracks; a room's own Hold keeps a lost track longer.
    _radar_tracker.verify_s = link.tuning(hass, "mmwave_verify_s")
    _radar_tracker.hold_s = link.tuning(hass, "mmwave_hold_s")
    scales = {f.get("name"): f["scale"] for f in floors if isinstance(f.get("scale"), (int, float)) and f["scale"] > 0}
    holds = _room_holds(floors)
    tracks = _radar_tracker.update(targets, now, scales, holds)
    # Pair per floor, against each thing's Bluetooth fix from the last cycle.
    rows = [r for r in link.fixes(hass) if now - (r.get("updated") or 0) <= RADAR_FRESH_S]
    class_of = {r["ent"]: r.get("class") or "" for r in rows}
    radius_m = link.tuning(hass, "mmwave_pair_m")
    owner_of = link.owners(hass)
    for floor in {t["floor"] for t in tracks}:
        scale = scales.get(floor) or 1.0
        mine = [(i, tuple(t["cords"])) for i, t in enumerate(tracks) if t["floor"] == floor]
        things = [(r["ent"], tuple(r.get("raw") or r.get("cords"))) for r in rows
                  if r.get("floor") == floor and (r.get("raw") or r.get("cords"))
                  and (r.get("robot") or class_of[r["ent"]] in RADAR_CLAIM_CLASSES)]
        held = {i: _radar_held[tracks[i]["id"]] for i, _ in mine if tracks[i]["id"] in _radar_held}
        in_state = lambda state: {i for i, _ in mine if tracks[i]["state"] == state}  # noqa: E731
        pairs, _free = radars_mod.pair(mine, things, radius_m * scale, held, owner_of, in_state("held"), in_state("new"))
        for i, ent in pairs.items():
            tracks[i]["thing"] = ent
    _radar_held.clear()
    _radar_held.update({t["id"]: t["thing"] for t in tracks if t["thing"]})
    robots = {r["ent"] for r in rows if r.get("robot")}
    claims = {t["thing"]: t for t in tracks if t["thing"] and t["thing"] not in robots}
    _radar_frame = {"t": now, "targets": tracks, "claims": claims}
    # Counted: the verified tracks, held ones included. A new one may yet be
    # a reflection, so it is drawn but not counted.
    pets = {t["id"]: t["thing"] for t in tracks if t["thing"] and class_of[t["thing"]] in PET_CLASSES}
    pets.update({t["id"]: _radar_pet_claims[t["id"]] for t in tracks
                 if t["state"] == "held" and not t["thing"] and t["id"] in _radar_pet_claims})
    _radar_pet_claims.clear()
    _radar_pet_claims.update(pets)
    counted = [t for t in tracks if t["state"] != "new"]
    unknown = [t for t in counted if not t["thing"] and t["id"] not in pets]
    _report_untracked(len(unknown), {
        "rooms": sorted(set(t["room"] for t in unknown if t.get("room") and t["room"] != "unknown")),
        "targets": [{"room": t.get("room"), "floor": t["floor"], "radar": ", ".join(_radar_names(t)),
                     **({"posture": t["posture"]} if t.get("posture") else {}),
                     **({"held": True} if t["state"] == "held" else {})} for t in unknown],
    })
    by_room = {}
    if link.tuning(hass, "mmwave_rooms"):
        for t in counted:
            if t.get("room") and t["room"] != "unknown":
                seen = by_room.setdefault((t["floor"], t["room"]), {"count": 0, "held": 0, "unknown": 0, "pets": 0})
                seen["count"] += 1
                seen["held"] += t["state"] == "held"
                seen["unknown"] += not t["thing"] and t["id"] not in pets   # no phone, watch, pet tag or robot accounts for it
                seen["pets"] += t["id"] in pets
        by_room = radars_mod.presence_rooms(by_room, _presence_sensors(hass, floors), _room_presence_on, now, holds, _radar_tracker.hold_s)
    if _first_reading is None:
        _first_reading = now
    # An answer kept over a reload stands until this one's targets are verified.
    if ROOMS_UNTIL not in hass.data or (now - _first_reading >= _radar_tracker.verify_s and len(counted) == len(tracks)):
        _tell_rooms(hass, by_room)          # every reading: a hold or "extended" runs out with nothing else changing
    _radar_push(hass, tracks)
    if link.tuning(hass, "mmwave_auto_pins"):
        await _radar_auto_pins(hass, floors, tracks, rows, now, seen_by)
    return True


async def _radar_auto_pins(hass, floors, targets, rows, now, seen_by):
    """A location pin wherever a person is the only target of every radar
    that sees them, one thing has claimed them, and both have been still for
    AUTO_PIN_STILL_S. ``seen_by`` is each radar's target count, through the
    wall included and before merging."""
    still_speed = link.tuning(hass, "stationary_speed")
    row_of = {r["ent"]: r for r in rows}
    api = link.core(hass)   # whose frame numbers these are
    frames = {f["name"]: link.floor_frame(hass, f["name"]) for f in floors}   # the targets' frame: a floor moved meanwhile pins nothing
    seen = set()
    for t in targets:
        members = t.get("radars") or [t["radar"]]
        if any(seen_by.get(r, 0) != 1 for r in members) or not t["thing"] or row_of.get(t["thing"], {}).get("robot"):
            continue
        radar = tuple(sorted(str(r) for r in members))
        ent = t["thing"]
        row = row_of.get(ent) or {}
        scale = next((f.get("scale") for f in floors if f.get("name") == t["floor"]), None) or 1.0
        still = (row.get("speed") is not None and row["speed"] < still_speed) and (t["speed"] is None or t["speed"] < 0.15)
        prev = _radar_still.get(ent)
        if not still:
            _radar_still.pop(ent, None)
            continue
        seen.add(ent)
        if not prev or prev["radar"] != radar or math.hypot(prev["cords"][0] - t["cords"][0], prev["cords"][1] - t["cords"][1]) > 0.5 * scale:
            _radar_still[ent] = {"radar": radar, "cords": t["cords"], "since": now}
            continue
        if now - prev["since"] < AUTO_PIN_STILL_S or now - _radar_last_pin.get(ent, 0.0) < AUTO_PIN_EVERY_S:
            continue
        if await _add_auto_pin(hass, ent, t, api, frames.get(t["floor"], 0)):
            _radar_last_pin[ent] = now
    for ent in [e for e in _radar_still if e not in seen]:
        _radar_still.pop(ent, None)


async def _add_auto_pin(hass, ent, target, api, frame):
    """Ask the core for an automatic location pin at a radar target. False when it
    takes none: too few recent cycles, a recent pin that close, or a moved floor."""
    if link.core(hass) is not api:   # PitterPatter was reloaded at an earlier pin: its numbers start again
        return False
    x, y = target["cords"]
    # Nothing from before the radar saw them settle here: that is ``since``.
    source = f"{AUTO_PIN_SOURCE}:{'+'.join(_radar_names(target))}"[:500]   # the core refuses a longer one
    if not await link.add_pin(hass, ent, target["floor"], x, y, source=source,
                              since=(_radar_still.get(ent) or {}).get("since", 0.0), frame=frame):
        return False
    return True


# The core's ANCHOR_CONF: a thing placed on a target is as sure as a fix gets.
ANCHOR_CONF = 0.9


def adjust_fix(hass, entity, floor):
    """A thing that claimed a target is placed on it."""
    claim = _radar_claim(hass, entity, floor)
    return None if claim is None else {"cords": claim["cords"], "conf": ANCHOR_CONF, "by": claim.get("radar_name")}


def forget(entity):
    for table in (_radar_still, _radar_last_pin):
        table.pop(entity, None)


def floor_renamed(old, new):
    """What the rooms hold of the radars' word, and the tracks, go on under the floor's new name."""
    for key in [k for k in _room_presence_on if k[0] == old]:
        _room_presence_on[(new, key[1])] = _room_presence_on.pop(key)
    held = [*(_radar_frame.get("claims") or {}).values(), *(_radar_frame.get("targets") or []), *_radar_tracker.tracks]
    for v in held:
        if isinstance(v, dict):
            if v.get("floor") == old:
                v["floor"] = new
        elif getattr(v, "floor", None) == old:
            v.floor = new


def floor_moved(floor):
    """Nothing held in the floor's old frame (a track, a claim) is used again."""
    on = lambda v: (v.get("floor") if isinstance(v, dict) else getattr(v, "floor", None)) == floor  # noqa: E731
    _radar_frame["claims"] = {e: v for e, v in (_radar_frame.get("claims") or {}).items() if not on(v)}
    _radar_frame["targets"] = [v for v in _radar_frame.get("targets") or [] if not on(v)]
    _radar_tracker.tracks = [v for v in _radar_tracker.tracks if not on(v)]


def fresh_targets(now) -> list:
    """The last reading's tracks, while they are fresh."""
    return [t for t in (_radar_frame.get("targets") or [])] if now - _radar_frame.get("t", 0) <= RADAR_FRESH_S else []


def reset() -> None:
    """Nothing from an earlier setup of the entry."""
    global _radar_frame, _radar_tracker, _radar_pushed, _rooms_told, _first_reading, on_untracked
    _radar_specs_cache.update(at=0.0, specs={})
    _radar_frame = {"t": 0.0, "targets": [], "claims": {}}
    _radar_tracker = radars_mod.Tracker()
    _radar_pushed, _rooms_told, _first_reading, on_untracked = None, False, None, None
    untracked[:] = None, {}
    for table in (_radar_still, _radar_last_pin, _room_presence_on, _radar_pet_claims, _radar_held):
        table.clear()
