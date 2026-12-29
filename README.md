# Sextant: Radar

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=davidcoulson&repository=sextant-radar&category=integration)

An add-on to [Sextant](https://github.com/davidcoulson/sextant) that puts mmWave presence sensors (Everything Presence,
Apollo R PRO-1 and others that report target coordinates) on Sextant's floor plan. A thing near a sensor's target is
placed on it, one still target and one still thing make a location pin, and a person no tracked thing accounts for is
counted in `sensor.sextant_untracked_people`.

## Requirements

- Home Assistant 2026.10.0 or newer.
- Sextant 2026.12.28.2 or later, set up.

## Install

1. In the **Marketplace**, open **⋮ → Custom repositories**, add `https://github.com/davidcoulson/sextant-radar` as an
   **Integration** and download **Sextant: Radar**.
2. Restart Home Assistant.
3. Add **Sextant: Radar** under **Settings → Devices & services → Add integration**.
4. Reload any open browser tab, or restart the companion app.

Until the Sextant it needs is running, setup waits and **Settings → Repairs** says what to do. Sextant keeps doing the
radar work itself in the meantime.

## What it takes over

The sensors you placed stay where they are, in Sextant's floor plan. `sensor.sextant_untracked_people` keeps its
entity id, its history and your changes to it. The mmWave tool, map layers and room settings look as before. The
settings on **Settings → Tuning → Robots and mmWave** stay with Sextant.

To change its code without a restart, call Sextant's `sextant.reload_code` action with `integration: sextant_radar`.

## Disabling or removing

**Remove** the integration to give the radar work back to Sextant, including the untracked people sensor with its
history. A **disabled** Sextant: Radar still counts as yours: Sextant then does no radar work until you enable or remove
it.

## Problems and source

Report them at [Sextant](https://github.com/davidcoulson/sextant/issues). This add-on is built from
`addons/sextant_radar` in that repository; change it there.
