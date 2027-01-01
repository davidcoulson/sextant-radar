"""PitterPatter: Radar, an add-on to PitterPatter.

It imports nothing from PitterPatter: link.py asks the object in hass.data["pitterpatter"]["api"], fetched anew each time,
so a reload of PitterPatter's code never leaves it holding the old one.
"""
import asyncio
import json
import logging
import time
from functools import partial
from pathlib import Path

from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import commands, engine, handover, link, requires, resources
from .const import DOMAIN, INTERFACES, MIN_PITTERPATTER, PARENT, PARENT_NAME, PARENT_URL, ROOMS_UNTIL

_LOGGER = logging.getLogger(__name__)

# The version this module's code is, read at import (which runs in the import executor).
_CODE_VERSION = json.loads((Path(__file__).parent / "manifest.json").read_text())["version"]

_PLATFORMS = ["sensor"]
_HALFWAY = (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS)


def _parent_entries(hass) -> list:
    return hass.config_entries.async_entries(PARENT, include_ignore=False, include_disabled=False)


async def check_parent(hass) -> bool:
    """Whether a PitterPatter this add-on can use is running; when not, Repairs says what to do about it."""
    # Read first, so nothing changes between the verdict and what the caller does with it.
    on_disk = await hass.async_add_executor_job(
        requires.read_manifest_version, hass.config.path(f"custom_components/{PARENT}/manifest.json"))
    entries, api = _parent_entries(hass), link.core(hass)
    if not entries:
        state = "missing"
    # By its state, not the flag "pitterpatter_reloading": that is still set when hot_reload fires.
    elif not any(entry.state is ConfigEntryState.LOADED for entry in entries):
        return False   # starting, or failed, which Home Assistant shows itself: the notice stays as it is
    elif api is not None and api.interface > max(INTERFACES):
        state = "too_new"
    elif (api is None or api.interface not in INTERFACES or requires.verdict(True, api.release, MIN_PITTERPATTER) != "ok"
          or not link.usable(api)):
        have = requires.parse_version(on_disk)
        # The update is there but the old code still runs: updating again would not help.
        state = "not_loaded" if have is not None and have >= requires.parse_version(MIN_PITTERPATTER) else "too_old"
    else:
        state = "ok"
    return requires.report(hass, domain=DOMAIN, needs=PARENT, name=PARENT_NAME, url=PARENT_URL, state=state,
                           installed=on_disk if api is None else api.release, minimum=MIN_PITTERPATTER)


def _clear_marketplace_restart(hass) -> None:
    """Drop Marketplace's "restart to finish the update" repair once that version runs: it cannot see reload_code."""
    # shortcut: no check for an update that changed only frontend files (the core's same_code case), add it if a stale notice is seen
    for (domain, issue_id), issue in list(ir.async_get(hass).issues.items()):
        if (domain == "marketplace" and issue_id.startswith("restart_required_")
                and issue.issue_domain == DOMAIN and issue_id.endswith(f"/{_CODE_VERSION}")):
            ir.async_delete_issue(hass, domain, issue_id)


def _register(hass, api, state: dict, entry) -> None:
    def keep(remove) -> None:
        # At once, in the state: an unload calls them early. A second call does nothing.
        state.setdefault("removers", []).append(remove)
        entry.async_on_unload(remove)

    link.register(api, keep, adjust_fix=partial(engine.adjust_fix, hass), forget=engine.forget,
                  floor_moved=engine.floor_moved, floor_renamed=engine.floor_renamed, radar_targets=lambda: engine.fresh_targets(time.time()),
                  commands={"pitterpatter/radar/devices": commands.devices, "pitterpatter/radar/targets": commands.targets})


# How long the rooms keep the radars' last word over a reload of this add-on, when no reading follows.
ROOMS_KEEP_S = 30.0


def _clear_rooms(hass) -> None:
    if until := hass.data.pop(ROOMS_UNTIL, None):
        until.cancel()
    link.room_presence(hass, {})


def _clear_rooms_later(hass) -> None:
    if ROOMS_UNTIL in hass.data:   # a reload does not give the kept answer longer
        return
    hass.data[ROOMS_UNTIL] = asyncio.get_running_loop().call_later(ROOMS_KEEP_S, _clear_rooms, hass)


async def _stop(hass, *, keep_rooms: bool = False) -> None:
    """Take the registrations back, end the loop, and take the targets off the pages and the radars' word off the rooms.
    ``keep_rooms``: for ROOMS_KEEP_S, or until the next setup reads."""
    state = hass.data.pop(DOMAIN, None) or {}
    # First, so a remover that fails cannot leave it running beside the core's.
    if task := state.get("loop"):
        task.cancel()
    try:
        for remove in state.get("removers", ()):
            remove()
        if task:
            await asyncio.wait([task])   # does not swallow a cancellation of this one, as awaiting the task would
    finally:   # or a room the radars held stays occupied
        if task:
            link.push(hass, [])
            if keep_rooms:
                _clear_rooms_later(hass)
            else:
                _clear_rooms(hass)
        engine.reset()


async def async_setup_entry(hass, entry) -> bool:
    """Set up, or wait for PitterPatter: Home Assistant tries again by itself."""
    if not await check_parent(hass):
        raise ConfigEntryNotReady("Waiting for a PitterPatter that this version can use; if PitterPatter is running, see Repairs")
    await hass.data["pitterpatter"]["api"].take_over(DOMAIN, entry)   # an install from before the rename: its entry's devices and entities
    _clear_marketplace_restart(hass)

    async def _check_again() -> None:
        if not await check_parent(hass) and not any(e.state in _HALFWAY for e in _parent_entries(hass)):
            # Halfway through a setup or unload there is no verdict yet, and its end is another change.
            hass.config_entries.async_schedule_reload(entry.entry_id)   # and that setup waits

    @callback
    def _on_entry_change(change, changed) -> None:
        """Any integration's config entry was added, removed or changed state."""
        # An ordinary reload of PitterPatter passes through these states; a disabled one stays there.
        if changed.domain == PARENT and (change is not ConfigEntryChange.UPDATED or changed.disabled_by
                                         or changed.state not in (ConfigEntryState.NOT_LOADED, *_HALFWAY)):
            entry.async_create_background_task(hass, _check_again(), f"{DOMAIN} check {PARENT}")

    @callback
    def _on_hot_reload(event) -> None:
        if event.data.get("domain") == PARENT:
            entry.async_create_background_task(hass, _check_again(), f"{DOMAIN} check {PARENT}")

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _on_entry_change))
    entry.async_on_unload(hass.bus.async_listen("hot_reload", _on_hot_reload))
    # After the listeners, so a change of PitterPatter while this waits is not missed.
    try:
        await handover.take_over(hass, entry)
    # The next try goes on from here, but a removal that failed raises its first error again until a restart.
    except Exception as err:  # noqa: BLE001 - whatever stopped it, setup waits
        raise ConfigEntryNotReady(f"Could not take the untracked people sensor over from PitterPatter: {err}") from err

    engine.reset()
    state = hass.data[DOMAIN] = {}
    forwarded = False
    try:
        api = link.core(hass)
        if api is None or api.interface not in INTERFACES or not link.usable(api):   # changed while this waited
            raise ConfigEntryNotReady("Waiting for PitterPatter")
        _register(hass, api, state, entry)
        entry.runtime_data = None   # what sensor.py says of its own setup, not what it said the time before
        await resources.async_load(hass, entry, _CODE_VERSION)
        forwarded = True
        await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
        # Home Assistant only logs what a platform raises. The entry would be loaded, with no sensor.
        if entry.runtime_data is None:
            raise ConfigEntryNotReady("Its sensor could not be set up; the log has the cause")
        state["loop"] = entry.async_create_background_task(hass, engine._radar_loop(hass), f"{DOMAIN} loop")
    # A cancellation too. A failed setup is never unloaded, so nothing may be left.
    except (Exception, asyncio.CancelledError):
        await _stop(hass)
        if forwarded:
            try:
                if await hass.config_entries.async_unload_platforms(entry, _PLATFORMS):   # or the next try finds it set up already
                    hass.data.pop(f"{DOMAIN}_sensor", None)
            except Exception:  # noqa: BLE001 - it was never set up
                _LOGGER.debug("The sensor's platform was not unloaded after a failed setup", exc_info=True)
        raise
    return True


async def async_unload_entry(hass, entry) -> bool:
    """What it adds to hass.data goes here, as reload_code leaves it to this unload; the static paths stay (resources.py).

    Never the flags "<domain>_reloading" and "<domain>_reload_blocked": they are reload_code's."""
    # The platform first: when Home Assistant cannot unload it the entry stays loaded, and so the add-on stays at work.
    if not await hass.config_entries.async_unload_platforms(entry, _PLATFORMS):
        return False
    # Home Assistant marks an entry disabled before it unloads it; a removal clears in async_remove_entry.
    await _stop(hass, keep_rooms=not entry.disabled_by)
    hass.data.pop(f"{DOMAIN}_sensor", None)
    return True


async def async_remove_entry(hass, entry) -> None:
    """Drop its notice, which one removed while it waited would leave until a restart, and give the sensor back."""
    ir.async_delete_issue(hass, DOMAIN, f"needs_{PARENT}")
    # Home Assistant removes the entry whatever its unload said, and the registry does not move a loaded entity.
    # A step that fails must not skip the hand-back: Home Assistant deletes what is still this entry's afterwards.
    if DOMAIN in hass.data:
        try:
            await _stop(hass)
        except Exception:
            _LOGGER.exception("Could not stop radar while removing it")
    if sensor := hass.data.pop(f"{DOMAIN}_sensor", None):
        try:
            await sensor.async_remove()
        except Exception:
            _LOGGER.exception("Could not remove the untracked people sensor cleanly")
    try:
        _clear_rooms(hass)
    except Exception:
        _LOGGER.exception("Could not clear the rooms while removing radar")
    handover.give_back(hass)
