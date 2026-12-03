# Changelog

## 2.24.2 — the house card stays at the demo

The other half of the Marketplace review
([hacs/default#14979](https://github.com/hacs/default/pull/14979)): the house
card was loaded in every browser on every install, and it is drawn for the
demo house by that house's own entity ids. On a real home it draws the demo's
four rooms, whatever the house is actually like, lit wherever one of its
entities happens to share a demo name.

HouseFly no longer loads it. It is still served at
`/fly_house/housefly-house-card.js`, so a demo house can add it as a dashboard
resource or with the new `testbed/demo/demo_cards.yaml` package, which both
public demos now use. The overlay, brain and eye cards load as before. Check 17
covers both halves.

## 2.24.1 — nothing it is told becomes markup

A security fix, found in review for the Home Assistant Marketplace
([hacs/default#14979](https://github.com/hacs/default/pull/14979)). Thanks to
Frenck.

The house card wrote two things into `innerHTML`: its own title, and the
fly's goal. The goal is an entity named in the dashboard layout a browser
reports to the fly, and any logged-in user can report one. So a layout naming
an "entity" that was really markup would run as script in the browser of
everyone with the house card on a dashboard. The card is loaded on every
install, whether or not a dashboard uses it.

- The server now drops any layout entity that is not an entity id, so the bad
  value never reaches the fly's goal or its state attributes.
- The house card puts its title and its legend in as text.
- The brain card's legend, whose names can come from the downloaded data
  pack, is built the same way.
- Check 17 tests the server side with markup and with real entity ids. It
  also scans every card for `innerHTML` built from anything but its own
  literals; run on 2.24.0 it names all three places.

`brain.py`, the version-1 reservoir that nothing imported and that could no
longer be imported, is gone.

## 2.24.0 — it does not smell the machinery

Scored on the Swarm over ten days, 2.23.0 kept the daily alarms away and heard
the planted visitor three times out of three, once naming the very occupancy
sensor the visitor had switched on. The garage motor went unheard four times,
as the detection table says a whole-house fly would. Every light at 3am went
unheard once, which the offline test does hear; one event is too few to say
why. It raised one false alarm in about forty fly-days, from
the whole-house fly, and the suspects it named were the other flies' insides:
Kenyon-cell counts, network activity, memory.

A whole-house fly now sweeps nothing that Home Assistant files as diagnostic or
config, from any integration, unless it has been listed by hand. A fly's own
Kenyon cells active, Network activity and Memory sensors are now diagnostic, as
Tick cost already was. They are the simulation's insides, not its behaviour.
They move to the device page's Diagnostic section and off auto-generated
dashboards. Dashboards that name them keep working.

What a whole-house fly smells has changed, so it relearns for a day after the
upgrade rather than alarming about the difference. A fly that watches only
its own list smells exactly what it did and keeps its memory. Checks 13b and
13c cover both.

## 2.23.0 — yesterday is not news

Scored on the Swarm for a week, 2.22.0 heard none of five planted events and
raised the alert every day at the same two hours of each fly's own day: the day
fly at 08:10 and 09:50, the night fly — six hours ahead — at 02:45 and 03:52.
Nothing in the house was happening then; the day fly was awake and walking
throughout. Familiarity faded with a time constant of about four and a half
hours, so anything that happens once a day was news again every day, and the
first thing that happens once a day is the fly's own clock. The latched lobe of
2.21.0 had been too deaf to show it.

Reproduced offline on a house where nothing happens: the old memory alerts at
fixed hours on every day after the first; a memory of a day or longer, never.
On a lived-in house over five days (`tools/novelty_days.py`), four false alarms
a day became none at one, three and seven days, and two planted events — four
never-seen switches at 14:00, the evening lights at 03:00 — were heard at all
of them, with less margin the longer the memory (0.197 → 0.132 and 0.254 →
0.122). The memory is now three days: one would forget a bin day between bin
days. Only a few per cent of the Kenyon cells are habituated after five days
even at seven, so capacity is not what limits it. Check 16b runs two days of a
quiet house thirty times fast with the old memory as the control, and plants a
never-seen event on the second day.

The README's "different timescales" reason for several flies is gone: there is
one recovery rate, shared by every fly, and there never was an option for it.

The manifest now carries a Marketplace category, `helpers.calculate_value`,
which the released hassfest refused until 2026.11.

## 2.22.0 — it smells the house it is in

The planted anomalies on the Swarm (2.21.0) did their job inside four days:
six of the first seven went unheard by every fly that could have smelled them,
and the whole-house fly's familiarity moved from 97.95% to 97.6% when a garage
motor ran for the first time in its life. The quiet weeks before had been
partly deafness. Three faults, found in order:

**The antennal lobe latched.** Its measured PN→PN synapses, at the recurrent
gain everything runs at, made it bistable: once a smell had lit it, about 40 of
123 projection neurons held themselves above 0.5 with nothing arriving. A live
house is never smell-free, so a running fly's Kenyon code hashed whatever the
lobe had first fallen into — one smell and another 36% alike, the same smell a
minute later 36% alike too, a middling smell 85–95% alike with no smell at all.
The PNs now carry a static circuit gain of 3.0, as the Kenyon cells and the
fan-shaped body already did (swept: the latch ends near 2.4, the code is
repeatable from 2.75). Adaptation, the looming pathway's fix, was tried first
and rang. Check 16 runs the old gain as a control, so it can fail.

**One entity in five was invisible.** 22 of the 123 odour channels reach no
Kenyon cell — real PNs that go only to the lateral horn — and the hash put
entities on them anyway, the visitor prank's own `input_boolean` among them.
Entities and suspects now hash onto the 101 that reach the mushroom body.

**The alert threw away what it heard.** It wanted two unbroken minutes above
0.10, and novelty fades with exposure by design: a never-seen event peaked at
0.27 and was at 0.05 two minutes later. It now judges the two-minute average
(reported as `averaged`), which still ignores a twitch: one tick at 1.0 among
fifty-nine at 0.03 averages 0.046.

**What moved with it.** The Kenyon cells' gain (3.0) had been set against a
latched lobe's input; with the lobe letting go it starved the code to about
nine cells and the valence memory to a third (+0.04 for sugar). Swept 1.5–3.0,
it trades the memory against hearing, and 1.75 is the only value that keeps
both: sugar +0.13, punishment −0.09. The clock's channels are PNs, so the 3.0
turned the hour down too — the same house at 03:00 fell to 0.053, under the
line — and its gain goes from 0.55 to three times that, 1.65 (wrong hour 0.245,
strange house 0.521). A restored fly's first tick back is an onset transient
(0.20) that the latched lobe used to hide; it knows the house by the third, so
check 12e reads the third. And a big territory now settles a little sooner than
a small one (about 90 ticks against 125), one point past the 25% the old check
allowed; the check now asks for the safe direction — no slower — rather than
having its line moved.

What a fly hears now, three houses each: four things at once, 3/3 at 6 and 12
watched and 1/3 at 113; one device, 1/3, 1/3 and 0/3. A whole-house fly hears
only big changes, some of the time, and never one switch — a locality-sensitive
hash is meant not to — and one device in a small fly is heard when its
channel's projection neuron answers strongly, which a quarter of them do not. Both stay written down
as known limitations, each with a check. The README's "watch more and it hears
more" was wrong and is gone; a first explanation for the single-device misses
(Kenyon fan-out) was wrong too, and the check measures the PN instead.

Every fly relearns once. The smell code is now part of the nose fingerprint, so
an upgraded fly treats its old familiarity as describing codes that no longer
occur and spends a day re-earning the alert, instead of calling the whole house
strange the moment it starts.

## 2.21.0 — something to install, not only something to watch

Groundwork for the Home Assistant Marketplace, which replaces HACS in 2026.11.

**A blueprint for the unusual alert.** The notification that turned "something
unusual" into something a person reads lived only on the Swarm, built by hand.
It is now `blueprints/automation/housefly/unusual_notify.yaml`, importable with
one button from the README: pick the flies, choose whether alerts where only
the hour is strange are worth hearing about, and add your own actions (`title`,
`message`, `fly` and `report` are passed to them). Three things went wrong on
the way, all found by running it on the Swarm against a probe sensor rather
than by reading it: `device_attr` raises for an entity with no device; a dict
of the sensor's attributes cannot be passed on, because Home Assistant's own
keys are enum members and the text does not read back, so `report` arrived as
a string and every alert was dropped as "not yet learned"; and a folded YAML
block ran the list of changes into one line. Check 15 pins every attribute and
field the blueprint reads to the dicts the coordinator builds, and fails when
either side is renamed (tried both ways).

**A fly says what it costs.** A new diagnostic sensor, **Tick cost**, reports
the milliseconds of brain per tick on the machine it runs on, averaged over a
minute, with the event-loop time, the share of one core and the CPU
architecture as attributes. `tools/bench.py` measures the same with nothing
but numpy, before installing: 61 ms per two-second tick here, 3.0% of one core,
in line with the README's 59 ms. On the Swarm, a hosted virtual machine with
four flies, it read 136–153 ms per fly within minutes of going in: more than
twice the desktop, and now in the README beside it. Nobody has measured a Raspberry Pi or a Home
Assistant Green yet; the README says so, expects a small board to need several
times as much, and explains what the tick interval does and does not buy (up
to three seconds, nothing per second; beyond that, a tick still simulates only
three, so the brain runs slower and costs less).

**Smaller things.** The device page reported firmware "2.0.0" for twenty
releases; it now reads the manifest. `hacs.json` asks for Home Assistant
2026.9 or later, the oldest version this has actually been run on, instead of
2024.7, which nobody had tried. (A Marketplace category, `categories` in the
manifest, waits for 2026.11: the HACS action asks for one and the released
hassfest still rejects the key.)

**Scoring the alert, starting now.** One alert in about 28 fly-days on the
Swarm reads well, but nothing on a simulated house is ever unusual, so a
detector that hears nothing would read the same. `testbed/demo/demo_pranks.yaml`
plants one thing a day at no set hour — the garage door motor running, every
light on at once, or somebody walking round a house nobody walks round — holds
it twenty minutes, puts it back and logs it, so the next fortnight's alerts can
be scored for hits and false alarms per fly. Nothing in the README claims the
alert catches anything until that is in.

**The README starts with what you get.** The Marketplace shows the README, so
its first screen now lists the entities, the event, the blueprint, the cards
and the safety default before the neuroscience, and installation covers the
Marketplace as well as HACS.

## 2.20.2 — but a person just after a restart is still a person

2.20.1 treated every change in a fly's first ten minutes as nobody's,
including a person's or an automation's. Only what nobody caused — the states
Home Assistant restores while starting, with no user and no parent context —
is ignored now; a lamp a person switches off just after a restart stays off,
and an automation's change is respected as usual. Check 10c covers both.

## 2.20.1 — a restart is nobody's decision

2.20.0 counted only states stamped *before* a fly started as the house
restoring itself. On the Swarm the template lights rendered two seconds
*after*, with no user and no parent, so every fly took that for a person and
left every light alone for an hour after each restart. Anything stamped during
the first ten minutes — the same startup grace the unusual alert already uses —
is now nobody's decision. Check 10c covers it.

## 2.20.0 — someone else's decision stands

2.19.0 let a fly see a lamp as it is, and the first thing that showed on the
demo box was a fly switching a light back on two to fourteen seconds after the
house's own automation had switched it off — four times an hour on one light.
A person turning off a lamp a fly may touch would have met the same.

A fly now leaves alone anything someone else changed recently: for an hour
after a person (a logged-in user, or a device reporting its own change, which
is what a wall switch looks like), and for ten minutes after an automation, a
script or another fly. It knows which is which from the context Home Assistant
stamps on every change; every fly registers its own, so it can tell another
fly from a person, and a restart's restored states count as nobody's.

Counted as `total_left_to_others`, apart from `total_already_as_wanted` and
from `total_blocked`. Five new checks in section 10c of `tools/validate.py`.

## 2.19.0 — it sees the lamp it lands on

On the sandboxes, a week after 2.16.0, each fly was "refused" about six
hundred times a day and acted about twice. None of those were the safety layer
protecting anything. Three things, all fixed:

- The deadband compared a wish with the fly's own last command, so it never
  noticed anyone else changing a light. It now compares with the light as it
  actually is: a fly that lands on a lamp another fly or a person has switched
  off sees it off.
- A wish that matched the lamp was counted as a safety refusal. It is now
  counted apart, as `total_already_as_wanted`; `total_blocked` means the
  safety layer said no.
- The fly's state barely moved what it asked for. At gains of 0.5 on valence
  and 0.2 on arousal every wish sat between about 0.45 and 0.6 — inside the
  0.15 deadband — so nothing it learned or felt could reach a light. At 2.0
  and 0.4, a learned valence shift of 0.1 is a change of 0.2, and its day is
  bright when it is lively and dim when it is drowsy.

A switch is now asked for as on or off rather than as a level, so "already as
it wants it" means the same thing for a switch as for a lamp. Six new checks
in section 10b of `tools/validate.py`.

## 2.18.0 — rows of numbers, one channel each

A state made of named rows of numbers, `m1:21,18,13;s1:0,0,80`, is now read as
one channel per value, and each channel adapts to its own range like any
numeric sensor. Home Assistant has no array type, so this is how a device
publishes several readings at once; FrontPath sends both radars' per-gate
energies this way, thirty-six numbers a second.

Read as one string it was a word, a new odour every second. And one shared
scale would not do either: a gate over swaying plants sits near 100 all day
while one over open path sits near 20, so a person at the quiet gate would
vanish into the noisy gate's range. Per channel, the fly learns what the wind
does to each gate and a person at an unusually quiet one is new.

A row name has to start with a letter, so a clock time such as `07:45` is
still a word. Two to sixty-four values per entity, so one sensor cannot crowd
out the house. Suspects name the row and position
(`sensor.gate_energies#s2#7`). Four new checks in section 8 of
`tools/validate.py`.

## 2.17.0 — a row of detectors is a row of detectors

A state made only of 0s and 1s, eight to sixty-four long, is now read as that
many separate detectors, one glomerulus per position. FrontPath publishes its
eighteen radar gates this way, street end to door end, and a fly watching it
was getting nonsense: `float("000011000000000000")` succeeds, so the pattern
arrived as one reading of eleven trillion, squeezed by range adaptation into a
number that meant nothing.

Reading it as a word would not have been much better — every pattern its own
glomerulus, so gates 4+5 and gates 4+5+6 as unrelated as two rooms. Per
position, patterns that share gates share glomeruli, which is what lets the
mushroom body habituate to the wind's few repeated patterns while a person
walking the path still reads as new. An all-zero mask is a live channel saying
nothing is there. Suspects name the position (`sensor.gates#4`).

Four new checks in section 8 of `tools/validate.py`.

## 2.1.0 — what a real house exposed

Run against a live installation's entities rather than a generated fake house,
the sensory front end turned out to be destroying most of its input before a
single neuron saw it. Five defects, all in the same twenty lines.

- **Categorical states were flattened to a constant.** Every state that was a
  word rather than a number returned 0.35, so `Allrum`, `Loft` and `Kitchen`
  arrived as the same smell and the mushroom body could not learn that one room
  differed from another. Words now pick a *glomerulus* rather than a magnitude,
  which is how odour identity actually works — and where two collide, the
  measured projection-neuron to Kenyon-cell divergence pulls them apart
  downstream (12% code overlap, verified).
- **One fixed scale for every unit.** `tanh(value / 60)` put seven temperatures
  spanning 11–25 °C into a 0.2-wide band, pinned a 2,840 W power sensor at 1.0,
  and rendered an electricity price of 0.43 as 0.007. Each channel now learns
  its own range, the way a receptor neuron adapts its gain, and the learned
  ranges persist across restarts.
- **`abs(value)`** meant −15 °C and +15 °C were the same reading. On a Swedish
  install that is the signal.
- **`sun.sun` was unparseable**, so the sun was a constant.
- **Dead inputs were silently read as zero.** On the installation tested, four
  of nine configured inputs were `unknown` and nothing said so. Live and dead
  input counts are now attributes on the mode sensor.

Six new checks in `tools/validate.py` cover all of it; 26 total.

## 2.4.0 — install where binaries cannot reach

- **The connectome pack can be fetched at setup** if it is missing or corrupt.
  Normally a no-op: HACS, a clone and a manual copy all bring it along. It
  exists for install routes that cannot carry 432 KB of binary — a text-only
  file API, a constrained pipeline, a sandbox that strips anything but source.
  The URL is pinned to the integration's own version tag so the pack always
  matches the code reading it, and each file is checked against a compiled-in
  SHA-256 and discarded on mismatch. Running the model on an unidentified pack
  would invalidate every measured claim here, so it refuses rather than guesses.
- `tools/validate.py` now checks those checksums against the shipped pack, so
  rebuilding the connectome without regenerating them fails CI rather than
  breaking installs that need the fetch.

## 2.2.x — what a live dashboard exposed

- **Landmarks switched the compass off.** Ring neurons are GABAergic, so
  landmark input reaches the compass as inhibition — about −1.1 per EPG cell
  with 7% spatial modulation on top. Injected raw, a single visible lamp
  silenced the bump, the heading froze at 0 radians, and 0 radians points right:
  the reported symptom was a fly that flew to the right-hand edge and stayed
  there. The component carrying net drive onto EPG is now projected out.
- **The card and the brain each integrated position separately**, so the brain
  took bearings from somewhere the fly visibly was not. The card is the
  authority now.
- **Arousal read a flat 0.0** — reported as "asleep" at eight in the evening —
  because the window was calibrated without sensory input and real input shifts
  the operating point outside it. Measured with the network running instead, and
  padded. Clock cells are also charged during `settle()` rather than taking a
  quarter of an hour.
- **Approach as looming.** Ranging sensors now drive LPLC2 with θ̇ = v/r², the
  actual quantity the circuit responds to.
- **A real tripod gait** with two-link IK legs and feet planted in viewport
  coordinates: zero foot slip during stance, three legs down every frame.
- Novelty feeds goal choice, so the fly goes to look at whatever just changed.

29 checks in `tools/validate.py`.

## 2.0.0 — connectome rewrite

The reservoir is gone. The brain is now a rate model of 4,724 identified
*Drosophila* neurons connected by 126,108 measured synapses.

### Why

The 256-unit reservoir had random recurrent weights, random input projections
and random readouts, none of which ever changed. Every motor channel was a
fixed random projection of a random projection of the sensors, so nothing the
fly did depended on anything. Every observable behaviour — mode, hunger,
phototaxis — was a hand-written conditional sitting beside the reservoir rather
than emerging from it. The reservoir could have been deleted without changing
what the integration appeared to do.

It also cited the connectome in its docstring and then declined to use it, and
wrote a service call to every configured output on every tick with a value that
was noise.

### Added

- **Connectome data pack** (450 KB): Janelia hemibrain v1.2 connectivity joined
  to FlyWire transmitter predictions and soma positions, both CC-BY 4.0, both
  fetched at build time by `tools/build_connectome.py`.
- **Circuits with known function** — central complex compass (EPG/PEN/PEG/Δ7),
  PFL3 steering, mushroom body with real anti-Hebbian plasticity on 20,391
  KC→MBON synapses, LPLC2 looming → descending escape, olfactory projection
  neurons, and the circadian morning and evening oscillators.
- **`housefly-overlay`** — the fly walks over your actual Lovelace dashboard.
  Cards are found by walking the shadow DOM and reported to the brain as
  landmarks with real bearings. Click it to swat at it.
- **`housefly-brain-card`** — the connectome rendered at real soma positions
  with live per-neuron activity, plus the heading bump drawn on the ellipsoid
  body. No WebGL, no CDN.
- **`safety.py`** — domain blocklist, name-based refusal, allowlist, hourly
  budget, per-entity cooldown, deadband, quiet hours. Bad outputs are refused in
  the config flow.
- **Websocket streaming** (`fly_house/subscribe`, `/neurons`, `/connectome`,
  `/layout`) so the visuals run at display rate without writing 1.7 million
  state changes a day to the recorder.
- **`tools/validate.py`** — 17 checks against the shipped brain covering every
  claim in the README.
- **`testbed/`** — a throwaway Home Assistant with a fake ten-room house, plus
  six entities that exist to demonstrate the safety refusals. Verified against
  Home Assistant 2026.9.2: 92 entities register and every trap is refused.
- Learned synaptic weights persist across restarts.

### Changed

- **Actuation is off by default.** A fresh install watches and walks.
- The fly acts by landing on something, not on a timer.
- `poke` became `loom`, because the circuit it drives is a looming detector.
- Sensors report heading, valence, memory, arousal, Kenyon cell sparseness and
  the safety budget instead of ASCII art.

### Removed

- The reservoir, the 16×16 "compound eye" that fed 16 of its 256 values to the
  brain, and the synthetic visual field that placed lights by string hash.
- `cover` as an output domain. It is now permanently blocked.

### Fixed during development, worth recording

- FlyWire's `known_nt` column is free text containing co-transmitters and
  explicit negatives. Reading it literally assigned a synaptic sign of zero to
  EPG — silencing the compass's main excitatory cell. Now parsed properly.
- Ring neurons came back cholinergic from FlyWire's classifier; they are
  GABAergic. The literature overrides the prediction, and every override is
  listed in `tools/build_connectome.py`.
- Normalising each cell's input regardless of sign let Delta7's mutual
  inhibition swallow its EPG drive, so no bump could form. Excitatory and
  inhibitory budgets are now normalised separately.
- Both halves of the protocerebral bridge were given the same angular order.
  The real bridge is a mirror-symmetric double map; correcting it sharpened the
  ring-attractor signature from 2.7:1 to 23:1.
- Measuring bump rotation by unwrapping a coarsely sampled heading aliased past
  180° and certified a backwards compass as correct. Now measured as summed
  wrapped per-step deltas.
- The testbed generator emitted the long-removed `light: - platform: template`
  form. It is valid YAML, so it passed every check short of actually starting
  Home Assistant, which rejects it. The generator now builds Python structures
  and dumps them with PyYAML instead of concatenating strings, and emits the
  modern `template:` schema.
- `testbed/up.sh` now falls back to `sudo docker` and pulls Home Assistant
  through a throwaway client config: a stale `ghcr.io` login is offered for what
  is a public image, and the registry answers `denied: denied`, which reads like
  a missing image rather than a credentials problem.

## 1.0.1 and earlier

See git history. Those releases describe the reservoir implementation, which no
longer exists.
