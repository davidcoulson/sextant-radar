"""The Edit page's two websocket commands. The core keeps their schemas and lets only an administrator call them."""
import math

from . import engine, link, radars


async def devices(hass, msg) -> dict:
    """Every device that reports mmWave target coordinates, for the Edit page:
    its name, model, area, range and installation angle as set on the device."""
    out = []
    for device_id, spec in engine._radar_specs(hass).items():
        angle = None
        if spec.get("angle_entity"):
            st = hass.states.get(spec["angle_entity"])
            try:
                angle = float(st.state) if st else None
            except (TypeError, ValueError):
                angle = None
        out.append({"device_id": device_id, "name": spec.get("name"), "model": spec.get("model"), "macs": spec.get("macs") or [],
                    "area_id": spec.get("area_id"), "targets": len(spec.get("targets") or []),
                    "has_z": bool(spec.get("has_z")),
                    "range_m": radars.radar_range_m(spec, hass.states.get),
                    "installation_angle": angle, "fov_deg": radars.FOV_DEG})
    return {"devices": sorted(out, key=lambda d: str(d["name"]))}


async def targets(hass, msg) -> dict:
    """One radar's targets right now, placed as the Edit page has it (which
    may not be saved yet): what you see while you walk past it to check the
    direction."""
    spec = engine._radar_specs(hass).get(msg["device_id"])
    floor = next((f for f in link.floors(hass) or [] if f["name"] == msg["floor"]), None)
    scale = (floor or {}).get("scale")
    if spec is None or not isinstance(scale, (int, float)) or not math.isfinite(scale) or scale <= 0:
        return {"targets": []}
    radar = {"cords": {"x": msg["x"], "y": msg["y"]}, "heading": msg.get("heading", 0.0), "flip": msg.get("flip", False),
             "height_m": msg.get("height_m"), "room": msg.get("room"), "mount": msg.get("mount"),
             "z_ref": msg.get("z_ref")}
    out = engine._radar_targets(hass, floor, radar, spec)
    room, _poly = engine._radar_room(hass, floor, radar)
    return {"targets": out, "room": room}
