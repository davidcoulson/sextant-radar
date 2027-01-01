# PitterPatter: Radar

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=davidcoulson&repository=pitterpatter-radar&category=integration)

An add-on to [PitterPatter](https://github.com/davidcoulson/pitterpatter) that puts mmWave presence sensors (Everything Presence,
Apollo R PRO-1 and others that report target coordinates) on PitterPatter's floor plan. A thing near a sensor's target is
placed on it, one still target and one still thing make a location pin, and a person no tracked thing accounts for is
counted in `sensor.pitterpatter_untracked_people`.

## Requirements

- Home Assistant 2026.10.0 or newer.
- PitterPatter 2026.12.28.2 or later, set up.

## Install

1. In the **Marketplace**, open **⋮ → Custom repositories**, add `https://github.com/davidcoulson/pitterpatter-radar` as an
   **Integration** and download **PitterPatter: Radar**.
2. Restart Home Assistant.
3. Add **PitterPatter: Radar** under **Settings → Devices & services → Add integration**.
4. Reload any open browser tab, or restart the companion app.

Until the PitterPatter it needs is running, setup waits and **Settings → Repairs** says what to do. Nothing reads the
sensors in the meantime.

## What it adds

The **mmWave** tool, the map layers and a room's mmWave settings on PitterPatter's **Edit** page, the mmWave settings on
**Settings → Tuning → Robots and mmWave**, and `sensor.pitterpatter_untracked_people`. Sensors you placed while PitterPatter did
this itself stay where they are, the settings keep their values, and the sensor keeps its entity id, its history and
your changes to it.

## Place a sensor

The **mmWave** tool is on PitterPatter's **Edit** page, under **More**. Editing is for Home Assistant administrators.

An mmWave presence sensor that tracks people as coordinates - an Everything
Presence Pro or Lite, an Apollo R PRO-1, anything reporting
`target_1_x` / `target_1_y`, or an Inovelli Blue mmWave switch (VZM32-SN)
whose targets come as one `mmwave_targets` list - can be put on the plan
with the **mmWave** tool. Click where it is mounted, pick the device (PitterPatter finds every
device with enabled target-coordinate entities), and turn the marker the way the
sensor faces: 0° is straight up the plan, clockwise from there, with quick
buttons for the four walls and 15° nudges. The wedge drawn from it is what
it sees: the range set on the device, ±60° either side.

The Inovelli switch fills its `mmwave_targets` list only on Zigbee2MQTT with
`mmWaveTargetInfoReport` turned on. On ZHA it has no such entity and is not
offered; with reporting off it may still be offered but shows no targets.

A sensor that only says someone is there, with no coordinates, does not go
on the plan with this tool: add its occupancy `binary_sensor` to the room's
inputs in the room setup's **Who is here** step instead.

While it is selected, its targets show as pink dots, placed as the draft
has it, refreshed every two seconds. Walk straight away from the sensor:
your dot should follow the wedge's centre line. Off at an angle, turn the
marker; moving the wrong way sideways, turn on **Flip left/right** (makers
disagree on which side positive x is). An installation angle set on the
device already turns the coordinates it reports, so face the marker the way
that turned frame points.

**Line it up** does the turning for you. Stand still a couple of metres out,
off to one side of the centre line, press **Freeze** on the dot that's you,
then tap the plan where you were really standing. The card says how far to
turn the marker (and to what), and for a sensor on the wall whether the
distance read long or short - a mount height that accounts for it is
offered alongside. **Apply** puts the change in the draft; Save keeps it.
One spot gives a rough answer, so do it again from somewhere else to check.

**Mounted** is on the wall (the default) or on the ceiling. On the ceiling
the sensor sees a circle below it, sized by the mount height, and its x/y
are taken as offsets across the floor from the point below it; the facing
is the way its y axis points. An LD2450-type sensor (x and y only) is made
to look out from a wall, and the card says so if you put one on the
ceiling: looking down, it loses one floor direction.

A **3D sensor** - one that also reports `target_N_z`, such as the Hi-Link
LD6004 - reports positions across the floor already, so the height doesn't
change them, and it says how high each target is. Its dot shows that height
and a rough posture (lying, sitting or standing). Firmwares disagree on
what z means, so **Its z is** picks how to read it: down from the sensor
(the default on the ceiling), up from it (the default on the wall), or
height above the floor. Stand under it and check your dot reads about chest
height. Sensors with more than three targets are read in full.

**Mount height** is how high the sensor is. It measures a straight line from
there to your chest (about a metre up), so from 2 m up someone a metre out
reads 40 % too far and someone 3 m out 5 % too far; with the height set,
PitterPatter turns that into distance across the floor, and the wedge shows how
far across the floor the range reaches. **Counts people in** keeps its
targets to one room: by default the room the sensor is in (or on the wall
of), any room you pick, or "Everywhere it sees". These sensors see through
drywall, so without it someone on the other side of the wall is a target
too. Targets outside the room are hollow dots while you check it, and the
wedge is filled only inside the room. To stop it seeing past a doorway at
all, lower the max distance on the device itself.

Two sensors that can see the same spot both report whoever is there. Their
targets within `mmwave_merge_m` (0.8 m) of each other are one person - one
sensor's targets are always different people, however close, and so are two
sensors' targets kept to different rooms (two people either side of a
wall) - placed at the mean of the two, claimed once and counted once.

Saved, a placed sensor is read every half second (`mmwave_tick_s`), on
its own clock between the 15 s cycles, and each target is followed from
reading to reading as a track: smoothed, so a still person's dot does not
jitter; counted only once it has been seen for `mmwave_verify_s` (2 s), so
a reflection off a door that flickers for one reading is never a person;
and kept where the sensor lost it for `mmwave_hold_s` (10 s), so someone
who sits still, or crosses a doorway between readings, is not lost and
found again as somebody new. A room's **Stays occupied for** overrides the
hold for tracks in that room: give a bedroom minutes, since someone lying
still drops out of a radar's view. A target in a no-go area is never a
target: draw one over the stairwell, or the garden a window looks onto.

### What a placed sensor does

With its tracks, a placed sensor does four things:

- **Places things.** A thing whose Bluetooth fix is within
  `mmwave_pair_m` (1.5 m) of a target is put on the target, to a few tens of
  centimetres. Its Live card says "placed by" the sensor. Only things that
  go with a body can claim a target - a phone, a watch, a person, a pet, or
  a thing with no class - because the radar sees people and animals, not
  objects: headphones on the desk or a Tile on the shelf never take the
  person sitting beside them.
  A thing keeps its target while its fix stays within that distance, so
  someone walking in does not take the target of whoever is already there.
  The things of one person take one target between them: a phone left on
  the counter does not give its owner's name to whoever sits beside it.
- **Takes location pins.** When every sensor that sees someone sees only
  them (one target each), one thing has claimed them, and both have been still for a minute, that is a location
  pin nobody had to tap - at most one per thing per half hour, never within
  a metre of one of that thing's last five, and the newest 30 per thing kept (not counting pins marked to keep). They join
  the pins you place yourself, as fingerprint references and in the
  accuracy score, marked as coming from the sensor.
- **Counts people without a device.** A target no thing claims - a guest, or
  someone whose phone is in another room - shows on Live, with **Radar targets** on under **Advanced** in Map look, as a dashed
  marker with a question mark, and in `sensor.pitterpatter_untracked_people`
  (the count, with the rooms as an attribute). One the sensor has lost
  stays, fainter and marked held, until its hold runs out. A robot vacuum
  claims its target like any thing, so it is not counted, but it is not
  moved by it.
- **Fills the room sensors.** A room with a track in it is occupied
  (`binary_sensor.<room>_pitterpatter_occupancy`) whether or not the person
  carries anything, and stays so through the hold: see
  [Rooms](https://github.com/davidcoulson/pitterpatter/blob/main/docs/automation.md#rooms) and [How occupancy works](https://github.com/davidcoulson/pitterpatter/blob/main/docs/occupancy.md).

`mmwave_fusion`, `mmwave_auto_pins` and `mmwave_rooms` on the Tuning page
turn the first, the second and the fourth off without removing the sensor.

### A room's settings

On the **Edit** page a room takes two more settings from this add-on, with or without an mmWave sensor on the plan.

**Stays occupied for** is the room's own hold: how long it stays occupied, and the last person stays on the map, after
an mmWave sensor loses everyone in it. Blank follows `mmwave_hold_s`.

A room's **Presence sensor** adds a plain occupancy sensor to what fills the room: one that says
someone is there without saying where, such as the LD2412 half of an Apollo R PRO-1. The room is
occupied while it is on and through the room's hold after it goes off. It sees a still audience that
a tracking sensor drops, and works with or without an mmWave sensor placed on the plan. On its own
it counts as one person (`radar: 1`), whoever is there. It adds one to a room that has only pets'
tracks, and nothing to a room that already has a person's track.

## Settings

In PitterPatter's **Settings**, open **Tuning → Robots and mmWave**:

| Setting | Default | What it does |
|---|---|---|
| `mmwave_fusion` (Place things on mmWave targets) | on | a thing whose Bluetooth fix is near an mmWave target is placed on the target |
| `mmwave_auto_pins` (Pins from mmWave) | on | one still target and one still thing make a location pin |
| `mmwave_rooms` (Rooms from mmWave) | on | whether radar tracks and presence sensors count towards rooms at all |
| `mmwave_pair_m` (Claim a target within) | 1.5 m (0.3 to 5) | how near a thing's Bluetooth fix must be to claim a target |
| `mmwave_merge_m` (One person within) | 0.8 m (0.2 to 2) | two sensors' targets this close are one person seen by both |
| `mmwave_tick_s` (Read mmWave every) | 0.5 s (0.2 to 15) | how often the radars are read |
| `mmwave_verify_s` (Count a target after) | 2 s (0 to 30) | how long a new target must be seen before it counts |
| `mmwave_hold_s` (Keep a lost target for) | 10 s (0 to 3600) | how long someone stays, counted and their room occupied, after a radar loses them |

## Sensor

`sensor.pitterpatter_untracked_people` (Untracked People) counts the people the placed mmWave sensors see that no tracked
thing accounts for. Someone two sensors both see counts once.

| Attribute | Value |
|---|---|
| `rooms` | the rooms they are in |
| `targets` | each one's `room`, `floor` and `radar` (the sensors that see it), a 3D sensor's `posture` (lying, sitting or standing), and `held` while a sensor has lost them but the hold has not run out |

The `radar`, `unknown` and `held` attributes of PitterPatter's room occupancy sensors come from what this add-on reads; see
[Rooms](https://github.com/davidcoulson/pitterpatter/blob/main/docs/automation.md#rooms).

## Update without a restart

To load an update of its code without a restart, call PitterPatter's `pitterpatter.reload_code` action (admins only) with
`integration: pitterpatter_radar`, then reload the browser tab.

## While it is not loaded

While the integration is **disabled** or **removed**, nothing reads the sensors: they place nobody, count nobody and
keep no room occupied. PitterPatter keeps what you placed and set, and the untracked people sensor's history, for when you
enable or add it again.

## Known limits

- These sensors see through drywall; keep each to its room with **Counts people in**.
- Someone who sits or lies very still can drop out of a radar's view. A longer **Stays occupied for**, or a room's
  **Presence sensor**, covers that.
- A radar cannot tell a person from a pet. A pet's tag on a track marks it as the pet.
- The Inovelli switch shows targets only on Zigbee2MQTT with `mmWaveTargetInfoReport` turned on.

## Removing

Delete **PitterPatter: Radar** under **Settings → Devices & services**, then remove the download in the Marketplace and
restart Home Assistant.

## Problems and source

Report them at [PitterPatter](https://github.com/davidcoulson/pitterpatter/issues). This add-on is built from
`addons/pitterpatter_radar` in that repository; change it there.
