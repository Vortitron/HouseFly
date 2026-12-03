#!/usr/bin/env python3
"""Check that HouseFly's brain does what the README says it does.

Every claim the project makes about being connectome-derived is testable, so
these are the tests. Run from the repository root:

    python3 tools/validate.py

Nothing here mocks anything. It loads the shipped data pack and runs the same
code Home Assistant runs.
"""

from __future__ import annotations

import importlib.util
import hashlib
import math
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent


def load(name: str, path: Path):
    """Import a module of the integration without importing Home Assistant."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_circuits():
    spec = importlib.util.spec_from_file_location(
        "fly_circuits", ROOT / "custom_components" / "fly_house" / "circuits.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["fly_circuits"] = module
    spec.loader.exec_module(module)
    return module


PASS, FAIL = "  PASS", "  FAIL"
_results: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append(ok)
    print(f"{PASS if ok else FAIL}  {name}" + (f"  --  {detail}" if detail else ""))


def coord_const_int(name: str) -> int:
    """Read an int constant from coordinator.py, or const.py where it lives."""
    for module in ("coordinator.py", "const.py"):
        src = (ROOT / "custom_components" / "fly_house" / module).read_text()
        for line in src.splitlines():
            if line.startswith(f"{name} ="):
                return int(line.split("=")[1].split("#")[0].strip())
    raise AssertionError(f"{name} not found in coordinator.py or const.py")


def watchable_domains():
    """WATCHABLE_DOMAINS out of const.py, without importing Home Assistant."""
    src = (ROOT / "custom_components" / "fly_house" / "const.py").read_text()
    start = src.index("WATCHABLE_DOMAINS = (")
    end = src.index(")", start) + 1
    return eval(src[start + len("WATCHABLE_DOMAINS = "):end])


def coord_const(name: str) -> float:
    """Read a float constant out of coordinator.py without importing Home
    Assistant, which is not installed where these checks run."""
    src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    for line in src.splitlines():
        if line.startswith(f"{name} ="):
            # Evaluated, not float()ed: constants are allowed to be written the
            # way they are meant to be read, and "4 * 3600.0" says four hours
            # where 14400.0 says nothing.
            return float(eval(line.split("=", 1)[1].split("#")[0].strip(), {}))
    raise AssertionError(f"{name} not found in coordinator.py")


def main() -> int:
    circ = _load_circuits()
    data = circ.shared_connectome()

    print("\n1. The data pack is a real connectome, not a random matrix")
    check("neuron count matches published circuits", data.n > 4000, f"{data.n} neurons")
    check("connections are measured synapse counts",
          len(data.pre) > 100_000 and data.raw_weight.min() >= 5,
          f"{len(data.pre):,} connections, min weight {data.raw_weight.min():.0f}")
    counts = defaultdict(int)
    for t in data.types:
        counts[t] += 1
    # Published counts for these types in the hemibrain.
    for cell_type, expected in (("EPG", 46), ("Delta7", 42), ("PFL3", 24), ("PEG", 18)):
        check(f"{cell_type} count matches the literature",
              counts[cell_type] == expected,
              f"{counts[cell_type]} (expected {expected})")

    # If the pack is ever rebuilt, the checksums compiled into connectome_fetch
    # must be regenerated with it. Otherwise an install that has to fetch the
    # pack refuses the very file this repository ships.
    import hashlib as _hashlib
    import re as _re
    fetch_src = (ROOT / "custom_components" / "fly_house"
                 / "connectome_fetch.py").read_text()
    declared = dict(_re.findall(r'"(core\.npz|meta\.json\.gz)":\s*"([0-9a-f]{64})"',
                                fetch_src))
    pack_dir = ROOT / "custom_components" / "fly_house" / "connectome"
    mismatched = [
        name for name, expected in declared.items()
        if _hashlib.sha256((pack_dir / name).read_bytes()).hexdigest() != expected
    ]
    check("the fetcher's checksums match the shipped pack",
          len(declared) == 2 and not mismatched,
          f"{len(declared)} declared, mismatched: {mismatched or 'none'}")

    print("\n2. The ring attractor is in the wiring, not in our code")
    W = np.zeros((data.n, data.n), dtype=np.float32)
    W[data.pre, data.post] = data.raw_weight
    types = np.asarray(data.types)
    epg = np.where((types == "EPG") & ~np.isnan(data.phase))[0]
    d7 = np.where(types == "Delta7")[0]
    eff = W[np.ix_(epg, d7)] @ W[np.ix_(d7, epg)]
    phase = data.phase[epg]
    bins = defaultdict(list)
    for a in range(len(epg)):
        for b in range(len(epg)):
            if a == b:
                continue
            offset = (phase[b] - phase[a]) % (2 * math.pi)
            bins[int(round(offset / (2 * math.pi / 8))) % 8].append(eff[a, b])
    profile = [float(np.mean(bins[k])) if bins[k] else 0.0 for k in range(8)]
    peak = int(np.argmax(profile))
    ratio = max(profile) / max(min(profile), 1e-9)
    check("Delta7 inhibition peaks opposite the bump", peak in (3, 4, 5),
          f"peak at {peak * 45} degrees")
    check("Mexican-hat contrast is strong", ratio > 5.0, f"{ratio:.1f}:1")

    print("\n3. PEN loops shift the bump in opposite directions per hemisphere")
    for cell_type in ("PEN_a(PEN1)", "PEN_b(PEN2)"):
        idx = np.where(types == cell_type)[0]
        shifts = {}
        for side, label in ((-1, "left"), (1, "right")):
            sel = idx[data.side[idx] == side]
            loop = W[np.ix_(epg, sel)] @ W[np.ix_(sel, epg)]
            x = y = 0.0
            for a in range(len(epg)):
                for b in range(len(epg)):
                    if loop[a, b] <= 0:
                        continue
                    delta = phase[b] - phase[a]
                    x += loop[a, b] * math.cos(delta)
                    y += loop[a, b] * math.sin(delta)
            shifts[label] = math.degrees(math.atan2(y, x))
        check(f"{cell_type} hemispheres shift oppositely",
              shifts["left"] * shifts["right"] < 0,
              f"left {shifts['left']:+.1f} deg, right {shifts['right']:+.1f} deg")

    print("\n3b. What the data pack cannot do, stated as a number")
    # The README claims a directed escape is impossible with this pack. That is
    # a claim about the data and it should be checked like any other, not least
    # so that it stops being true the day someone builds a pack from a
    # whole-brain reconstruction.
    def sides(idx):
        s = data.side[idx]
        return int((s < 0).sum()), int((s > 0).sum()), int((s == 0).sum())

    loom_l, loom_r, loom_u = sides(data.group_index["loom"])
    dn_l, dn_r, _ = sides(data.group_index["descending"])
    check("the looming pathway has no left hemisphere to compare against",
          loom_l == 0 and loom_r > 0,
          f"LPLC2/LC: {loom_l} left, {loom_r} right, {loom_u} unlabelled -- "
          "the hemibrain is a hemibrain, so escape stays undirected")
    check("and the descending neurons are too few and too one-sided",
          dn_l + dn_r > 0 and min(dn_l, dn_r) < 2,
          f"DNp: {dn_l} left, {dn_r} right")
    # Repairing the hemisphere labels must not have disturbed the circuits that
    # already had them, because the compass depends on their balance.
    pen_idx = np.where(np.isin(types, ["PEN_a(PEN1)", "PEN_b(PEN2)"]))[0]
    for name, idx in (("EPG", np.where(types == "EPG")[0]),
                      ("PEN", pen_idx),
                      ("PFL3", np.where(types == "PFL3")[0])):
        left, right, unknown = sides(idx)
        check(f"{name} is still balanced across hemispheres",
              left == right and left > 0 and unknown == 0,
              f"{left} left, {right} right")

    print("\n4. The compass holds a heading and responds to turns")
    brain = circ.FlyBrain()
    brain.settle()
    for _ in range(40):
        brain.step(circ.Senses(time_of_day=0.5), sub_steps=10)
    prof = np.array(brain.compass_profile())
    check("a bump forms, and holds with the fly standing still",
          prof.max() > 3 * prof.min() and prof.max() > 0.05,
          f"peak {prof.max():.3f}, trough {prof.min():.3f}, 40 ticks after the last turn")
    # Stated rather than hidden: from absolute stillness, with no self-motion
    # ever, the bump does not ignite on its own. It used to, but only because
    # one cell (ExR7) sat a hair above threshold; with the MBONs firing as they
    # should, MBON11 holds it a hair below. settle() therefore ends with a few
    # seconds of turning. This check fails if ignition from a vacuum returns,
    # which would be worth knowing either way.
    vacuum = circ.FlyBrain()
    vacuum.step(circ.Senses(time_of_day=0.5), sub_steps=int(120.0 / circ.DT))
    for _ in range(40):
        vacuum.step(circ.Senses(time_of_day=0.5), sub_steps=10)
    check("known limitation: a brain that has never moved finds no heading",
          max(vacuum.compass_profile()) < 0.05,
          f"peak {max(vacuum.compass_profile()):.3f} with no self-motion ever")

    headings = [brain.heading]
    for _ in range(40):
        brain.step(circ.Senses(time_of_day=0.5), sub_steps=10)
        headings.append(brain.heading)
    drift = abs(math.degrees(np.unwrap(np.array(headings))[-1] - headings[0]))
    check("it holds still with no self-motion", drift < 45, f"{drift:.0f} deg of drift")

    # Sampled finely: the bump can move most of the way round in a second at
    # high angular velocity, and unwrapping a coarsely sampled angle aliases.
    rotations = []
    speeds = (-1.5, -0.7, 0.7, 1.5)
    for av in speeds:
        for _ in range(30):
            brain.step(circ.Senses(time_of_day=0.5), sub_steps=10)
        # Accumulate wrapped per-step deltas rather than unwrapping a sampled
        # angle. The bump can cross 180 degrees between samples at high angular
        # velocity, and unwrapping then aliases into a large rotation of the
        # wrong sign -- which is exactly how an earlier version of this file
        # certified a backwards compass as correct.
        prev = brain.heading
        total = 0.0
        for _ in range(50):
            brain.step(circ.Senses(angular_velocity=av, time_of_day=0.5), sub_steps=3)
            total += (brain.heading - prev + math.pi) % (2 * math.pi) - math.pi
            prev = brain.heading
        rotations.append(math.degrees(total))
    corr = float(np.corrcoef(speeds, rotations)[0, 1])
    check("turning rotates the bump, in the right direction", corr > 0.6,
          f"correlation {corr:+.2f}, rotations {[round(r) for r in rotations]}")

    # The bug that actually reached a live house. Ring neurons are GABAergic,
    # so landmark input arrives at the compass as inhibition; injected raw, a
    # single visible lamp silenced the bump entirely and the heading froze at
    # zero, which on a dashboard looks like a fly that flies right and stops.
    # A change in turn command rotates the bump; a *constant* one does not keep
    # rotating it. That distinction is the difference between an integrator and
    # a displacement, and the check above only ever exercised the first, which
    # is how the README came to claim the second. Measure it directly.
    sustained = {}
    for av in (-1.5, 0.0, 1.5):
        b = circ.FlyBrain()
        b.settle()
        prev = b.heading
        total = 0.0
        for _ in range(60):
            b.step(circ.Senses(angular_velocity=av, time_of_day=0.4), sub_steps=10)
            total += math.atan2(math.sin(b.heading - prev), math.cos(b.heading - prev))
            prev = b.heading
        sustained[av] = math.degrees(total)
    held = abs(sustained[0.0])
    turned = max(abs(sustained[-1.5]), abs(sustained[1.5]))
    check("a constant turn command does not keep rotating the bump",
          turned < 360.0,
          f"60 ticks at -1.5 rad/s moved it {sustained[-1.5]:+.0f} deg and at +1.5 "
          f"{sustained[1.5]:+.0f} deg -- an offset, not a velocity. Documented, not fixed.")
    check("and with no turn command it does not drift",
          held < 5.0,
          f"{held:.1f} deg over 60 ticks")

    print("\n4b. Seeing something does not switch the compass off")
    worst = None
    layouts = {
        "nothing visible": [],
        "one landmark": [(0.0, 0.5)],
        "two opposed": [(0.0, 0.5), (math.pi, 0.5)],
        "three": [(i * 2 * math.pi / 3, 0.5) for i in range(3)],
        "six lamps (as measured on a real house)": [
            (i * 2 * math.pi / 6, 0.5) for i in range(6)
        ],
    }
    for label, marks in layouts.items():
        b = circ.FlyBrain()
        b.settle(time_of_day=0.62)
        for _ in range(35):
            b.step(circ.Senses(landmarks=marks, time_of_day=0.62), sub_steps=10)
        peak = float(np.array(b.compass_profile()).max())
        if worst is None or peak < worst[1]:
            worst = (label, peak)
    check("the bump survives every landmark layout", worst[1] > 0.02,
          f"weakest was {worst[0]} at peak {worst[1]:.3f}")

    print("\n5. The mushroom body learns, and learns the right sign")
    brain = circ.FlyBrain()
    brain.settle()
    odour = np.zeros(len(brain.i_pn), dtype=np.float32)
    odour[: max(1, len(odour) // 6)] = 1.0
    for _ in range(20):
        brain.step(circ.Senses(odour=odour, time_of_day=0.5), sub_steps=10)
    before = float(brain.kc_mbon_gain.mean())
    for _ in range(40):
        brain.step(circ.Senses(odour=odour, punishment=1.0, time_of_day=0.5), sub_steps=10)
    after = float(brain.kc_mbon_gain.mean())
    check("punishment depresses KC->MBON synapses", after < before - 1e-4,
          f"mean gain {before:.4f} -> {after:.4f}")
    check("the memory is a real population", len(brain.kc_mbon_gain) > 10_000,
          f"{len(brain.kc_mbon_gain):,} plastic synapses")

    print("\n5d. What it learns reaches what it does (issue #4)")
    # Until 2.16 none of this was true, and these checks pinned that: a build
    # bug made the dopaminergic neurons fast excitatory synapses, so one reward
    # flipped the MBON/DAN loop into a state it held for hours with no synapse
    # changed; and learned synapses, transplanted into a fresh brain, moved
    # valence by 0.0003. Everything below measures the *synapses*: train one
    # brain, hand its gains to an untouched one, compare with an identical
    # naive one. Nothing but the memory can make that difference.
    d = circ.shared_connectome()
    dans = d.group_index["mb_dan"]
    check("dopaminergic neurons have no fast synapses",
          bool(np.all(d.sign[dans] == 0)),
          f"{len(dans)} PAM/PPL1 cells at sign 0; they act through the learning rule only")
    probe = circ.FlyBrain()
    fed = int(probe.mbon_approach.sum() + probe.mbon_avoid.sum())
    check("valence is read only from MBONs whose Kenyon input is in the data",
          40 <= fed < len(probe.i_mbon),
          f"{fed} of {len(probe.i_mbon)} MBONs: {int(probe.mbon_approach.sum())} approach, "
          f"{int(probe.mbon_avoid.sum())} avoid; the rest have their dendrites outside the hemibrain")

    def odour(seed):
        rng = np.random.default_rng(seed)
        v = np.zeros(40, dtype=np.float32)
        v[rng.choice(40, 8, replace=False)] = rng.uniform(0.5, 1.2, 8)
        return v

    def trained_on(o, **teach):
        b = circ.FlyBrain()
        b.settle(time_of_day=0.45)
        for _ in range(20):
            b.step(circ.Senses(odour=o, time_of_day=0.45, **teach), sub_steps=40)
        return b, b.kc_mbon_gain.copy()

    def valence_with(gain, o, tod=0.45):
        b = circ.FlyBrain()
        b.settle(time_of_day=tod)
        b.kc_mbon_gain = gain.copy()
        vals = [b.step(circ.Senses(odour=o, time_of_day=tod), sub_steps=40)["valence"]
                for _ in range(30)]
        return float(np.mean(vals[-10:]))

    naive = np.ones(len(probe.kc_mbon_edges), dtype=np.float32)
    a, b_ = odour(1), odour(2)
    _, rewarded = trained_on(a, reward=0.8)
    _, punished = trained_on(b_, punishment=0.8)
    up = valence_with(rewarded, a) - valence_with(naive, a)
    down = valence_with(punished, b_) - valence_with(naive, b_)
    check("a smell paired with sugar becomes more attractive",
          up > 0.08, f"valence for it {up:+.3f}, with only the learned synapses changed")
    check("and one paired with punishment, less",
          down < -0.08, f"valence for it {down:+.3f}")
    # Part of what any reward teaches is general: Kenyon cells that fire
    # whatever the smell are in every code, so everything shifts a little --
    # "good things happen", and around this hour more so. What is about the
    # smell is what the paired one gains *beyond* that, measured at another
    # hour so the hour itself cannot carry it.
    def gained(o):
        return valence_with(rewarded, o, 0.85) - valence_with(naive, o, 0.85)

    general = gained(np.zeros(40, dtype=np.float32))
    paired_own, unpaired_own = gained(a) - general, gained(b_) - general
    check("the memory is mostly about the smell it was paired with",
          paired_own > 0.02 and paired_own > 2.0 * unpaired_own,
          f"at another hour, beyond a general {general:+.3f}: the paired smell "
          f"{paired_own:+.3f}, an unpaired one {unpaired_own:+.3f}")

    lone, _ = trained_on(np.zeros(40, dtype=np.float32))
    lone.step(circ.Senses(time_of_day=0.45, reward=0.8), sub_steps=40)
    for _ in range(60):
        held = lone.step(circ.Senses(time_of_day=0.45), sub_steps=40)["valence"]
    explained = valence_with(lone.kc_mbon_gain, np.zeros(40, dtype=np.float32))
    check("nothing outlives its cause: what a reward leaves is all in the synapses",
          abs(held - explained) < 0.02,
          f"{held:+.3f} two minutes after a reward, {explained:+.3f} from its synapses alone")
    faded = 1.0 - (1.0 - rewarded) * (1.0 - 0.0005) ** 3600
    later = valence_with(faded, a) - valence_with(naive, a)
    check("and the memory fades over hours, not ticks or weeks",
          0.0 < later < 0.3 * up,
          f"{up:+.3f} when learned, {later:+.3f} two hours of 2 s ticks later")

    print("\n5b. It can tell familiar from unfamiliar, with nobody labelling anything")
    # The claim behind binary_sensor.housefly_unusual. The Kenyon layer is a
    # locality-sensitive hash (Dasgupta, Stevens & Navlakha 2017) and the
    # alpha'3 compartment habituates to whatever it has met before (Hattori et
    # al. 2017), so novelty falls with exposure and rises for something new --
    # with no teaching signal anywhere, which is what separates this from the
    # valence memory above.
    def smell(seed):
        rng = np.random.default_rng(seed)
        v = np.zeros(40, dtype=np.float32)
        v[rng.choice(40, 8, replace=False)] = rng.uniform(0.5, 1.2, 8)
        return v

    nov = circ.FlyBrain()
    nov.settle()
    first = nov.step(circ.Senses(odour=smell(1), time_of_day=0.4))["novelty"]
    for _ in range(400):
        out = nov.step(circ.Senses(odour=smell(1), time_of_day=0.4))
    learned = out["novelty"]
    stranger = nov.step(circ.Senses(odour=smell(2), time_of_day=0.4))["novelty"]
    for _ in range(300):
        nov.step(circ.Senses(odour=smell(2), time_of_day=0.4))
    back = nov.step(circ.Senses(odour=smell(1), time_of_day=0.4))["novelty"]

    check("something new registers as novel", first > 0.8,
          f"first sight {first:.3f}")
    check("and stops being novel once it has been around a while",
          learned < 0.15, f"after 400 ticks {learned:.3f}")
    check("a pattern it has never met reads as more novel than one it knows",
          stranger > back * 2.0,
          f"stranger {stranger:.3f} against the familiar one at {back:.3f}")
    check("none of which needed a teaching signal",
          abs(nov.kc_mbon_gain.mean() - 1.0) < 1e-3,
          "the valence memory is untouched -- this is unsupervised habituation")

    print("\n5c. Familiar is a question about the hour as well as the house")
    # Without time in the Kenyon code there is one habituation trace for all
    # hours, so the fly learns "lights on" and then finds lights on at three in
    # the morning perfectly ordinary. Measured before the fix: 400 evenings of a
    # pattern gave novelty 0.025, and the same pattern at 03:00 gave 0.025 --
    # the same number, because the code was identical.
    # Smells go only where the coordinator puts them: on channels that reach a
    # Kenyon cell. A house built on the rest would be partly invisible here and
    # not in Home Assistant, which is the wrong way round for a check.
    usable_channels = np.asarray(circ.FlyBrain().odour_channels)

    def house_n(seed, width, n=8):
        rng = np.random.default_rng(seed)
        v = np.zeros(width, dtype=np.float32)
        v[rng.choice(usable_channels, n, replace=False)] = rng.uniform(0.5, 1.2, n)
        return v

    def house(seed, width):
        return house_n(seed, width)

    width = circ.FlyBrain().n_odour_channels
    evening, night = 0.80, 0.125
    known, stranger = house(1, width), house(51, width)

    ctx = circ.FlyBrain()
    ctx.settle(time_of_day=evening)
    for _ in range(400):
        out = ctx.step(circ.Senses(odour=known, time_of_day=evening))
    familiar = out["novelty"]
    wrong_hour = max(ctx.step(circ.Senses(odour=known, time_of_day=night))["novelty"]
                     for _ in range(6))
    for _ in range(60):
        ctx.step(circ.Senses(odour=known, time_of_day=evening))
    wrong_house = max(ctx.step(circ.Senses(odour=stranger, time_of_day=evening))["novelty"]
                      for _ in range(6))

    check("a house it has lived in reads as familiar",
          familiar < 0.10, f"novelty {familiar:.3f}")
    check("the same house at the wrong hour does not",
          wrong_hour > familiar * 4, f"{wrong_hour:.3f} at 03:00 against {familiar:.3f} in the evening")
    check("and a strange house is still strange",
          wrong_house > familiar * 4, f"novelty {wrong_house:.3f}")
    # The threshold has to clear both, which the old 0.35 did not.
    import importlib.util as _il
    _sp = _il.spec_from_file_location(
        "fly_coord_consts", ROOT / "custom_components" / "fly_house" / "coordinator.py")
    unusual = float([ln.split("=")[1].split("#")[0].strip()
                     for ln in (ROOT / "custom_components" / "fly_house" / "coordinator.py")
                     .read_text().splitlines()
                     if ln.startswith("NOVELTY_UNUSUAL")][0])
    check("and the alert threshold sits between familiar and both of them",
          familiar < unusual < min(wrong_hour, wrong_house),
          f"{familiar:.3f} < {unusual} < {min(wrong_hour, wrong_house):.3f}")

    # The arming guard has to sit low enough that crossing it means something.
    # It was 0.5, and a fresh brain crosses 0.5 while novelty is still five
    # times the alert line -- so the guard let go before the fly knew anything
    # and the alert armed into a stretch that was unfamiliar by construction.
    src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    familiar_once = float(unusual if "FAMILIAR_ONCE = NOVELTY_UNUSUAL" in src else
                          [ln.split("=")[1].split("#")[0].strip()
                           for ln in src.splitlines()
                           if ln.startswith("FAMILIAR_ONCE")][0])
    check("the alert will not arm until the fly has seen the place look familiar",
          familiar_once <= wrong_house,
          f"arms at {familiar_once} against {wrong_house:.3f} for a house it has never seen")
    check("but it does arm once the fly has settled in",
          familiar_once >= familiar,
          f"arms at {familiar_once} against {familiar:.3f} for a house it knows")

    # And the reason the old 0.5 was wrong, measured rather than asserted: watch
    # a brand-new brain come down and see where it crosses each line.
    def settle_in(n_live, ticks=150, seed=7):
        b = circ.FlyBrain()
        b.settle(time_of_day=evening)
        pat = house_n(seed, width, n_live)
        cross_half = cross_alert = None
        for i in range(1, ticks + 1):
            nv = b.step(circ.Senses(odour=pat, time_of_day=evening))["novelty"]
            if cross_half is None and nv <= 0.5:
                cross_half = i
            if cross_alert is None and nv <= unusual:
                cross_alert = i
                break
        return cross_half, cross_alert

    small_half, small_alert = settle_in(8)
    check("a new fly crosses the old 0.5 guard long before it knows the place",
          small_half is not None and small_alert is not None and small_half < small_alert / 2,
          f"0.5 at tick {small_half}, {unusual} at tick {small_alert}")
    # Over several houses, not one. A single pattern made this pass or fail on
    # luck: across six, the old code ran from 3% to 36% apart, and the one this
    # used to test happened to be the 3%.
    #
    # Since the antennal lobe stopped latching (2.22.0) a big territory settles
    # a little *faster* than a small one -- 83-103 ticks against 98-168 -- and
    # the mean gap came out at 26% against the 25% this used to allow. What the
    # guard needs is that a big territory is not slower to settle, which would
    # leave its alert armed into a house it does not know yet; so that is what
    # is checked now, rather than the old line being moved to fit.
    smalls, bigs, pairs = [], [], []
    for seed in (1, 4, 5, 7):
        small = settle_in(8, ticks=250, seed=seed)[1]
        big = settle_in(min(101, width), ticks=250, seed=seed)[1]
        pairs.append(f"{small}/{big}")
        smalls.append(small if small is not None else 999)
        bigs.append(big if big is not None else 999)
    check("and a big territory takes no longer to settle in than a small one",
          max(smalls + bigs) < 250 and np.mean(bigs) <= 1.25 * np.mean(smalls),
          f"8 vs {min(101, width)} entities, ticks to settle: {', '.join(pairs)}; "
          f"means {np.mean(smalls):.0f} and {np.mean(bigs):.0f}")

    print("\n6. Looming drives the escape pathway, then stops")
    brain = circ.FlyBrain()
    brain.settle()
    for _ in range(30):
        quiet = brain.step(circ.Senses(time_of_day=0.5), sub_steps=10)
    for _ in range(12):
        loud = brain.step(circ.Senses(looming=2.0, time_of_day=0.5), sub_steps=10)
    check("LPLC2 input raises descending-neuron drive",
          loud["escape"] > quiet["escape"],
          f"escape {quiet['escape']:.4f} -> {loud['escape']:.4f}")

    # An escape that never ends is not an escape. Without adaptation on the
    # phasic pathways a single loom pushes them into a self-sustaining state and
    # the fly flees for the rest of its life.
    for _ in range(40):
        settled = brain.step(circ.Senses(time_of_day=0.5), sub_steps=10)
    check("and the escape is transient, not a new permanent mood",
          settled["escape"] < 0.25 * loud["escape"] + 0.01,
          f"escape fell back to {settled['escape']:.4f}")

    print("\n6b. An approach drives escape the way a real one would")
    # theta-dot = L*v/r^2, so the same footsteps count for far more close in.
    # A fly that startled at someone across the room, or at someone leaving,
    # would be a poor fly.
    far = circ.FlyBrain()
    far.settle()
    for _ in range(12):
        far_result = far.step(circ.Senses(looming=0.03, time_of_day=0.5), sub_steps=10)
    near = circ.FlyBrain()
    near.settle()
    for _ in range(12):
        near_result = near.step(circ.Senses(looming=1.25, time_of_day=0.5), sub_steps=10)
    check("something close and closing fires the escape pathway",
          near_result["escape"] > 0.05,
          f"at 0.6 m closing: escape {near_result['escape']:.4f}")
    check("something far off does not", far_result["escape"] < near_result["escape"] * 0.5,
          f"at 5 m closing: escape {far_result['escape']:.4f}")

    # The check above holds the stimulus on for twelve steps, so a weak one
    # adapts away. A real approach is a *transient*, and that is where this
    # pathway went wrong: with a resting drive parked exactly at the firing
    # threshold, a looming input of 1e-5 fired the same full escape as one of
    # 1.25, so theta-dot = v/r^2 was computed and then discarded. Measure the
    # onset response directly, across four decades.
    def first_burst(loom: float) -> float:
        b = circ.FlyBrain()
        b.settle()
        peak = 0.0
        for _ in range(12):
            peak = max(peak, b.step(circ.Senses(looming=loom, time_of_day=0.5))["escape"])
        return peak

    trivial = max(first_burst(v) for v in (1e-5, 1e-3, 1e-2))
    real = first_burst(0.5)
    check("a trivial expansion rate does not trigger anything",
          trivial < 0.05,
          f"strongest burst from 1e-5..1e-2 was {trivial:.4f}")
    check("so the escape has a real threshold, not a nominal one",
          real > 0.15 and real > trivial * 4,
          f"1e-2 -> {first_burst(1e-2):.4f}, 0.5 -> {real:.4f}")

    print("\n6c. It only looms at what it has seen")
    # The real front-path radar reports a *position*: 0 when nobody is there,
    # the far end of the path when the far radar sees its own clutter, and it
    # flicks between targets several times a second. Differencing 14.9 m
    # against 1.1 m reads as 13.8 m of closing -- a full escape, 27 times an
    # hour. Run the coordinator's own method, as it ticks, on both kinds of
    # trace, and run the old rule beside it to show the check can fail.
    from types import SimpleNamespace as _NS
    from datetime import datetime as _dt, timezone as _tz
    coord_src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    method = coord_src[coord_src.index("    def _approach_looming"):
                       coord_src.index("    def _subjective_day")]
    consts = {k: coord_const(k) for k in
              ("LOOM_SCALE", "LOOM_MIN_RANGE", "LOOM_MAX_RANGE", "LOOM_MAX_AGE")}
    old_rule = method.replace(
        "\n                    and LOOM_MIN_RANGE <= last_metres <= LOOM_MAX_RANGE", "")

    def looming_peaks(src: str, trace, tick: float = 2.0):
        ns = {"np": np, "Any": object, "DISTANCE_UNITS": {"m": 1.0}, **consts}
        exec(compile("class _C:\n" + src, "coordinator", "exec"), ns)
        fly = ns["_C"].__new__(ns["_C"])
        fly.approach_entities, fly._ranges = ["sensor.path"], {}
        now_state = {}
        fly.hass = _NS(states=_NS(get=lambda e: now_state.get(e)))
        drives, k = [], 0
        for now in np.arange(tick, trace[-1][0], tick):
            while k + 1 < len(trace) and trace[k + 1][0] <= now:
                k += 1
            at, metres = trace[k]
            now_state["sensor.path"] = _NS(
                state=str(metres), attributes={"unit_of_measurement": "m"},
                last_changed=_dt.fromtimestamp(1.8e9 + at, _tz.utc))
            drives.append(ns["_C"]._approach_looming(fly))
        return drives

    rng = np.random.default_rng(7)
    flicker, at = [], 0.0
    for _ in range(3000):          # ~15 min of an empty path, as the radar tells it
        at += float(rng.choice([0.1, 0.2, 0.3, 0.5, 0.7, 1.2]))
        flicker.append((at, float(rng.choice([0.0, 0.0, 14.88, 14.88, 1.12, 10.38]))))
    walk = [(0.3 * i, round(max(0.6, 7.5 - 1.3 * 0.3 * i) / 0.75) * 0.75)
            for i in range(60)]    # walking up the path at 1.3 m/s, in 0.75 m gates
    walk = [(0.0, 0.0)] + [(a + 1.0, m) for a, m in walk]
    new_flicker = sum(d >= 1.0 for d in looming_peaks(method, flicker))
    old_flicker = sum(d >= 1.0 for d in looming_peaks(old_rule, flicker))
    walk_drive = looming_peaks(method, walk)
    closing_ticks = [d for d in walk_drive if d > 0.0]
    check("an empty path flickering between sentinels does not loom",
          new_flicker == 0 and old_flicker > 20,
          f"escape-strength ticks in ~15 min: {new_flicker}, "
          f"against {old_flicker} judging only the new reading")
    check("someone walking up the path still does, and more so as they near",
          max(walk_drive) >= 0.2 and closing_ticks == sorted(closing_ticks)
          and len(closing_ticks) >= 3,
          "drive by tick: " + " ".join(f"{d:.2f}" for d in walk_drive))

    print("\n7. Steering output is differentiated, not saturated")
    brain = circ.FlyBrain()
    brain.settle()
    for _ in range(40):
        brain.step(circ.Senses(goal_bearing=1.0, goal_strength=1.0,
                               time_of_day=0.4), sub_steps=10)
    pfl3 = brain.rate[brain.i_pfl3]
    fb = brain.rate[brain.i_fb]
    check("PFL3 cells are not all at the same rate", float(pfl3.std()) > 1e-3,
          f"spread {pfl3.std():.4f} about a mean of {pfl3.mean():.4f}")
    check("the fan-shaped body is not flooded", float(fb.mean()) < 0.35,
          f"mean rate {fb.mean():.4f}")

    print("\n8. The house reaches the brain without being flattened first")
    import hashlib as _h
    from dataclasses import dataclass as _dc
    src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    import re as _re
    ns = {"np": np, "math": math, "hashlib": _h, "dataclass": _dc, "State": object, "re": _re}
    exec(compile(src[src.index("def _stable_channel"):src.index("class FlyHouseCoordinator")],
                 "coordinator", "exec"), ns)
    numeric, channel_of, percepts = ns["_numeric"], ns["_stable_channel"], ns["_percepts"]

    class _State:
        def __init__(self, state):
            self.state = state

    adaptation: dict = {}
    rooms = ("Allrum", "Loft", "Kitchen", "Hallway", "Bedroom", "Study", "Garage")
    glomeruli = {
        room: channel_of(numeric(_State(room), adaptation, "sensor.area").key, 131)
        for room in rooms
    }
    distinct = len(set(glomeruli.values()))
    # Collisions are expected and are not a defect: 131 glomeruli cannot give
    # every possible state its own, and a real fly has about 50 for an unbounded
    # number of odours. What matters is that most separate here and that the
    # rest are pulled apart downstream -- which is the next check.
    check("most rooms reach their own glomerulus", distinct >= len(rooms) - 1,
          f"{distinct} distinct for {len(rooms)} rooms")
    repeats = {channel_of(numeric(_State("Kitchen"), adaptation, "sensor.area").key, 131)
               for _ in range(5)}
    check("and the same room always reaches the same one", len(repeats) == 1,
          "otherwise nothing about it could ever be learned")

    # Two channels in wildly different units must both end up usable.
    for entity, values in (("sensor.power", [300, 2840, 1500]),
                           ("sensor.temp", [-4, 17, 8])):
        for _ in range(4):
            for v in values:
                numeric(_State(str(v)), adaptation, entity)
    spread = [numeric(_State(str(v)), adaptation, "sensor.power").value
              for v in (300, 1500, 2840)]
    check("a watt-scale channel uses its whole range",
          spread[0] < 0.1 and spread[-1] > 0.9 and 0.2 < spread[1] < 0.8,
          f"300W..2840W -> {spread[0]:.2f}, {spread[1]:.2f}, {spread[2]:.2f}")
    cold = numeric(_State("-15"), adaptation, "sensor.temp").value
    warm = numeric(_State("15"), adaptation, "sensor.temp").value
    check("below freezing is not the same as above it", cold < warm,
          f"-15C -> {cold:.2f}, +15C -> {warm:.2f}")
    check("dead inputs are reported rather than read as zero",
          not numeric(_State("unknown"), adaptation, "x").live
          and not numeric(_State("unavailable"), adaptation, "x").live,
          "so a misconfigured sensor does not look like a quiet one")

    # A row of detectors published as one 0/1 string (FrontPath's radar gates,
    # street end to door end) is a row of detectors, not a number.
    gates = "sensor.frontpath_gate_pattern"
    def glomeruli_of(mask):
        return {channel_of(p.key, 131) for p in percepts(_State(mask), adaptation, gates)}
    two = percepts(_State("000011000000000000"), adaptation, gates)
    check("a radar gate pattern is read as gates, not as eleven trillion",
          len(two) == 2 and all(p.value == 1.0 and "#" in p.key for p in two),
          ", ".join(p.key.split(".", 1)[1] for p in two))
    near, wider, elsewhere = (glomeruli_of("000011000000000000"),
                              glomeruli_of("000111000000000000"),
                              glomeruli_of("000000000000011000"))
    check("patterns that share gates share glomeruli, and others do not",
          near < wider and not (near & elsewhere),
          f"{len(near)} of {len(wider)} shared; {len(near & elsewhere)} with the far end")
    empty = percepts(_State("000000000000000000"), adaptation, gates)
    check("an empty path is a live channel saying nothing is there",
          len(empty) == 1 and empty[0].live and empty[0].value == 0.0,
          "not a dead input")
    check("and ordinary numbers are still numbers",
          len(percepts(_State("1500"), adaptation, "sensor.power")) == 1
          and len(percepts(_State("1010"), adaptation, "sensor.power")) == 1,
          "short 0/1 strings stay numeric; a mask needs at least eight positions")

    # Named rows of numbers (FrontPath's per-gate radar energies, published as
    # "m1:<9>;s1:<9>;m2:<9>;s2:<9>") are one channel per value, each adapting
    # to its own range: a gate over swaying plants sits near 100, one over open
    # path near 20, and on a shared scale the quiet one would never register.
    energies = "sensor.frontpath_gate_energies"
    def row(m1, s1, m2, s2):
        return ";".join(f"{t}:" + ",".join(str(v) for v in vals)
                        for t, vals in (("m1", m1), ("s1", s1), ("m2", m2), ("s2", s2)))
    calm = row([20] * 9, [30] * 4 + [95] * 5, [15] * 9, [35] * 9)
    first = percepts(_State(calm), adaptation, energies)
    check("a gate energies row is read as 36 channels",
          len(first) == 36 and all(p.live and "#" in p.key for p in first),
          f"{len(first)} percepts, e.g. {first[13].key.split('.', 1)[1]}")
    rng = np.random.default_rng(3)
    for _ in range(200):
        noisy = row(rng.integers(10, 30, 9), list(rng.integers(20, 40, 4)) + list(rng.integers(85, 100, 5)),
                    rng.integers(5, 25, 9), rng.integers(25, 45, 9))
        percepts(_State(noisy), adaptation, energies)
    person = percepts(_State(row([20] * 9, [30] * 4 + [95] * 5, [15] * 9, [35] * 7 + [90, 35])),
                      adaptation, energies)
    by_key = {p.key: p.value for p in person}
    far_door = by_key[f"{energies}#s2#7"]
    plants = by_key[f"{energies}#s1#6"]
    check("each gate adapts to its own range, so a person at a quiet gate stands out",
          far_door > 0.9 and plants < 0.9,
          f"door gate 7 at 90 (normally 25-45) -> {far_door:.2f}; "
          f"plant gate at 95 (normally 85-100) -> {plants:.2f}")
    places = [{channel_of(p.key, 131) for p in percepts(_State(calm), adaptation, energies)
               if p.key.endswith("#s2#7")} for _ in range(3)]
    check("and the same gate always reaches the same glomerulus",
          all(len(g) == 1 for g in places) and len(set.union(*places)) == 1,
          "otherwise nothing about it could ever be learned")
    check("clock times and plain numbers are not rows",
          len(percepts(_State("07:45"), adaptation, "sensor.next_bus")) == 1
          and len(percepts(_State("1500"), adaptation, "sensor.power")) == 1
          and len(percepts(_State("m1:5"), adaptation, "sensor.one")) == 1,
          "a row needs a name starting with a letter and at least two values")

    # Two inputs that land on the SAME glomerulus must still be distinguishable
    # by the time they reach the mushroom body, or the fly could never learn
    # anything about one without learning it about the other. In the animal that
    # is the job of the divergence from a few dozen projection neurons onto
    # thousands of Kenyon cells, each sampling a handful at random -- and that
    # wiring is in the connectome, so this is testing the real thing.
    collided = [a for a in rooms for b in rooms
                if a < b and glomeruli[a] == glomeruli[b]]
    brain = circ.FlyBrain()
    brain.settle()
    n_pn = len(brain.i_pn)

    def kc_code(glomerulus: int) -> np.ndarray:
        b = circ.FlyBrain()
        b.settle()
        odour = np.zeros(n_pn, dtype=np.float32)
        odour[glomerulus % n_pn] = 1.0
        for _ in range(25):
            b.step(circ.Senses(odour=odour, time_of_day=0.5), sub_steps=10)
        return (b.rate[b.i_kc] > 0.01)

    a, b = kc_code(glomeruli[rooms[0]]), kc_code(glomeruli[rooms[2]])
    overlap = int((a & b).sum())
    union = int((a | b).sum())
    check("two different smells give different Kenyon cell codes",
          union > 0 and overlap / union < 0.9,
          f"{int(a.sum())} and {int(b.sum())} cells active, {overlap} shared "
          f"({overlap / max(union, 1):.0%} overlap)"
          + (f"; {len(collided)} room pair(s) collided upstream" if collided else ""))

    print("\n9. The clock makes it crepuscular without an if-statement")
    arousal = {}
    for label, t in (("03:00", 0.125), ("06:00", 0.25), ("12:00", 0.5),
                     ("18:45", 0.78), ("23:00", 0.958)):
        b = circ.FlyBrain()
        b.settle(time_of_day=t)
        # Clock cells integrate over minutes, so this has to run for simulated
        # minutes -- 300 steps of 20 substeps is five simulated minutes.
        for _ in range(300):
            r = b.step(circ.Senses(time_of_day=t), sub_steps=20)
        arousal[label] = r["arousal"]
    print("     " + "  ".join(f"{k} {v:.2f}" for k, v in arousal.items()))
    check("dawn and dusk beat the small hours",
          min(arousal["06:00"], arousal["18:45"]) > max(arousal["03:00"], arousal["23:00"]),
          "morning and evening oscillators are doing their job")

    print("\n10. The safety layer's quiet hours mean what they say")
    safety = load("safety", ROOT / "custom_components" / "fly_house" / "safety.py")
    gov = safety.ActuationGovernor(allowlist={"light.a"}, enabled=True)

    def quiet_at(window, hours):
        gov.quiet_hours = window
        out = []
        for h in hours:
            gov._recent.clear()
            out.append(not gov.check("light.a", 1.0, local_hour=h).allowed)
        return out

    check("a normal window is quiet inside it and not outside",
          quiet_at((4, 5), [3, 4, 5, 12]) == [False, True, False, False],
          "04:00-05:00 -> quiet at 04 only")
    check("a window across midnight wraps",
          quiet_at((22, 6), [21, 22, 0, 5, 6, 12]) == [False, True, True, True, False, False],
          "22:00-06:00 -> quiet through the night, awake by 06")
    check("an empty window means no quiet hours, not every hour",
          quiet_at((4, 4), [0, 4, 5, 12, 23]) == [False] * 5,
          "start == end used to read 'hour >= 4 or hour < 4', which is every hour")

    print("\n10b. It judges a light as it is, and says when it is content")
    # On the live sandboxes every fly was refused about six hundred times a
    # day and acted about twice. Two things did it. The deadband compared a
    # wish with the fly's own last command, so it never noticed anyone else
    # changing a light; and a wish that matched the light was counted as a
    # safety refusal, though there was nothing to refuse.
    gov = safety.ActuationGovernor(allowlist={"light.a"}, enabled=True)
    gov.record("light.a", 0.5)
    gov._last_per_entity.clear()                 # long enough ago to be off cooldown
    blind = gov.check("light.a", 0.5, local_hour=12)
    seeing = gov.check("light.a", 0.5, local_hour=12, current=0.0)
    check("a light someone else switched off is put back, not refused as unchanged",
          seeing.allowed and not blind.allowed,
          f"judged by its own last command: {blind.reason or 'allowed'}; by the light as it is: "
          f"{'allowed' if seeing.allowed else seeing.reason}")
    same = gov.check("light.a", 0.52, local_hour=12, current=0.5)
    check("and a light already as it wants it is contentment, not a refusal",
          same.satisfied and not same.allowed,
          f"verdict: {same.reason}")
    coord_src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    act_src = coord_src[coord_src.index("    async def _maybe_act"):
                        coord_src.index("    def _current_level")]
    check("which the coordinator counts apart from the safety layer's refusals",
          act_src.index("record_satisfied") < act_src.index("record_block"),
          "total_already_as_wanted and total_blocked are different numbers now")

    # Reading the level back, on the motor scale.
    level_src = coord_src[coord_src.index("    def _current_level"):
                          coord_src.index("    def _entity_under_fly")]
    from types import SimpleNamespace as _NS
    lns = {"Any": object}
    exec(compile("class _C:\n" + level_src, "coordinator", "exec"), lns)
    house = {
        "light.half": _NS(state="on", attributes={"brightness": 128}),
        "light.off": _NS(state="off", attributes={}),
        "switch.on": _NS(state="on", attributes={}),
        "light.gone": _NS(state="unavailable", attributes={}),
    }
    reader = lns["_C"].__new__(lns["_C"])
    reader.hass = _NS(states=_NS(get=house.get))
    levels = {e: lns["_C"]._current_level(reader, e) for e in house}
    check("it reads a light, a switch and a missing entity on the motor scale",
          abs(levels["light.half"] - 0.502) < 0.01 and levels["light.off"] == 0.0
          and levels["switch.on"] == 1.0 and levels["light.gone"] is None,
          ", ".join(f"{e} {v if v is None else round(v, 3)}" for e, v in levels.items()))

    # And what it feels has to be able to clear the deadband at all.
    vgain, again = coord_const("MOTOR_VALENCE_GAIN"), coord_const("MOTOR_AROUSAL_GAIN")
    day_swing = again * (max(arousal.values()) - min(arousal.values()))
    check("a learned change in valence moves what it asks for past the deadband",
          vgain * 0.1 > gov.deadband,
          f"0.1 of valence -> {vgain * 0.1:.2f} against a {gov.deadband} deadband "
          f"(at the old gain of 0.5: {0.5 * 0.1:.2f})")
    check("and so does its own day, lively against drowsy",
          day_swing > gov.deadband,
          f"arousal across the sampled hours moves the wish by {day_swing:.2f} "
          f"(at the old gain of 0.2: {0.2 * (max(arousal.values()) - min(arousal.values())):.2f})")

    print("\n10c. Someone else's decision stands")
    # Once a fly could see a lamp as it is, the first thing it did on the demo
    # box was switch a light back on two to fourteen seconds after the house's
    # automation had switched it off. A person turning off a lamp would have
    # met the same. Run the safety layer and the coordinator's own reading of
    # who made the last change.
    gov = safety.ActuationGovernor(allowlist={"light.a"}, enabled=True)
    person_win, other_win = safety.LEAVE_ALONE_AFTER_PERSON, safety.LEAVE_ALONE_AFTER_OTHER

    def verdict(ago, person):
        gov._last_per_entity.clear()
        gov._recent.clear()
        return gov.check("light.a", 0.6, local_hour=12, current=0.0,
                         changed_by_other_ago=ago, by_person=person)

    check("a lamp a person just switched off stays off",
          verdict(300, True).deferred and verdict(person_win - 60, True).deferred,
          f"left alone 5 min and {(person_win - 60) / 60:.0f} min after a person's change")
    check("an automation's or another fly's change is respected for less long",
          verdict(300, False).deferred and verdict(other_win + 60, False).allowed,
          f"left alone for {other_win / 60:.0f} min, then fair game")
    check("and its own last change does not hold it back",
          verdict(None, False).allowed, "changed_by_other_ago=None: this fly made the last change")
    check("being left alone is counted apart from refusals and contentment",
          "total_left_to_others" in gov.stats and verdict(300, True).allowed is False
          and not verdict(300, True).satisfied,
          "deferred, not blocked and not satisfied")

    coord_src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    who_src = coord_src[coord_src.index("    def _changed_by_other"):
                        coord_src.index("    def _current_level")]
    reg_src = coord_src[coord_src.index("def _fly_contexts"):
                        coord_src.index("class FlyHouseCoordinator")]
    from datetime import datetime as _dt2, timezone as _tz2, timedelta as _td2
    clock_now = _dt2(2026, 10, 22, 12, 0, tzinfo=_tz2.utc)
    wns = {"Any": object, "DOMAIN": "fly_house", "FLY_CONTEXT_MEMORY": 2000,
           "STARTUP_GRACE_SECONDS": coord_const("STARTUP_GRACE_SECONDS"),
           "HomeAssistant": object,
           "dt_util": _NS(utcnow=lambda: clock_now)}
    exec(compile(reg_src, "coordinator", "exec"), wns)
    exec(compile("class _C:\n" + who_src, "coordinator", "exec"), wns)
    hass_data: dict = {}
    wns["_fly_contexts"](_NS(data=hass_data))["ctx-other-fly"] = 0.0   # another fly's change
    ago5 = clock_now - _td2(minutes=5)

    def state(ctx_id, user=None, parent=None, when=ago5):
        return _NS(context=_NS(id=ctx_id, user_id=user, parent_id=parent), last_updated=when)

    world = {
        "light.mine": state("ctx-mine"),
        "light.fly": state("ctx-other-fly"),
        "light.auto": state("ctx-a", parent="ctx-automation"),
        "light.user": state("ctx-u", user="user-1"),
        "light.wall": state("ctx-device"),
        "light.boot": state("ctx-boot", when=clock_now - _td2(hours=2)),
        "light.render": state("ctx-render", when=clock_now - _td2(minutes=58)),
        "light.early_user": state("ctx-eu", user="user-1", when=clock_now - _td2(minutes=58)),
        "light.early_auto": state("ctx-ea", parent="ctx-automation", when=clock_now - _td2(minutes=58)),
    }
    fly = wns["_C"].__new__(wns["_C"])
    fly.hass = _NS(states=_NS(get=world.get), data=hass_data)
    fly._my_context = {"light.mine": "ctx-mine"}
    fly._started_at = (clock_now - _td2(hours=1)).timestamp()
    seen = {e: wns["_C"]._changed_by_other(fly, e) for e in world}
    check("it knows its own change, another fly's, an automation's and a person's",
          seen["light.mine"] == (None, False) and seen["light.fly"][1] is False
          and seen["light.auto"][1] is False and seen["light.user"][1] is True
          and seen["light.wall"][1] is True and seen["light.boot"] == (None, False)
          and seen["light.render"] == (None, False)
          and seen["light.early_user"][1] is True and seen["light.early_auto"][0] is not None
          and abs(seen["light.user"][0] - 300) < 1,
          ", ".join(f"{e.split('.')[1]}={'self' if v[0] is None else ('person' if v[1] else 'other')}"
                    for e, v in seen.items())
          + " (a wall switch is a person; what the house restores while starting is nobody's,"
            " but a person or an automation acting then is still somebody)")

    print("\n11. The eye")
    # The visual front end is JavaScript, because it runs where the frames are.
    # Its checks live in tools/test_vision.mjs and are run here so that one
    # command still covers every claim in the README.
    vision = ROOT / "tools" / "test_vision.mjs"
    try:
        proc = subprocess.run(["node", str(vision)], capture_output=True, text=True, timeout=300)
    except (FileNotFoundError, subprocess.TimeoutExpired) as err:
        check("the visual front end's own checks pass", False,
              f"could not run node: {err}. Install Node, or run {vision} yourself.")
    else:
        tail = [ln for ln in proc.stdout.splitlines() if "vision checks passed" in ln]
        for line in proc.stdout.splitlines():
            if line.strip().startswith(("PASS", "FAIL")):
                print(f"  {line.strip()}")
        check("the visual front end's own checks pass", proc.returncode == 0,
              tail[0].strip() if tail else proc.stderr.strip()[:200])

    print("\n11. Every constant the code uses actually exists")
    # A tuning constant that is referenced but never defined is a NameError
    # waiting for the one branch that reaches it, and that branch can be rare:
    # DWELL_TICKS shipped undefined and did not raise, because the fly was
    # frozen by a second bug and never stood on anything long enough to hit the
    # line. Two faults hiding each other. This is cheap and catches the class.
    import ast as _ast
    for module in ("coordinator.py", "circuits.py", "safety.py", "sensor.py",
                   "binary_sensor.py", "websocket_api.py", "config_flow.py"):
        tree = _ast.parse((ROOT / "custom_components" / "fly_house" / module).read_text())
        defined = set()
        for node in tree.body:
            if isinstance(node, _ast.Assign):
                defined |= {t.id for t in node.targets if isinstance(t, _ast.Name)}
            elif isinstance(node, _ast.AnnAssign):
                # SENSORS: tuple[...] = (...) is still a definition.
                if isinstance(node.target, _ast.Name):
                    defined.add(node.target.id)
            elif isinstance(node, (_ast.Import, _ast.ImportFrom)):
                defined |= {a.asname or a.name.split(".")[0] for a in node.names}
            elif isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                defined.add(node.name)
        used = {n.id for n in _ast.walk(tree)
                if isinstance(n, _ast.Name) and isinstance(n.ctx, _ast.Load)
                and n.id.isupper() and len(n.id) > 3}
        missing = sorted(used - defined)
        check(f"{module} defines every constant it uses",
              not missing,
              "none dangling" if not missing else f"undefined: {', '.join(missing)}")

    print("\n11a. Being awake and being able to act are not mutually exclusive")
    # The bug this exists to catch: the actuation gate refused anything above
    # speed 0.30, and forward speed here is essentially proportional to arousal.
    # So every state slow enough to pass was asleep and barred on mode instead,
    # and the path could never fire at any hour of any day. Measured on the demo
    # over nineteen hours: zero actuations *and* zero blocks, because nothing
    # ever reached the safety layer to be refused.
    awake_hours = []
    for hour in range(0, 24, 3):
        t = hour / 24.0
        b = circ.FlyBrain()
        # Long enough to earn a sleep bout, or every hour reads awake: sleep is
        # five minutes of quiescence, not an instantaneous comparison.
        b.settle(time_of_day=t, seconds=circ.SLEEP_BOUT_SECONDS + 120.0)
        b.hunger = 0.97
        strength = float(np.clip(0.3 + 0.5 * b.hunger, 0.0, 1.0))
        for _ in range(40):
            r = b.step(circ.Senses(time_of_day=t, goal_bearing=1.0,
                                   goal_strength=strength), sub_steps=20)
        if r["mode"] not in ("sleep", "escape"):
            awake_hours.append((hour, r["arousal"], r["speed"]))
    check("there are hours when it is awake at all",
          len(awake_hours) > 0,
          f"{len(awake_hours)} of 8 sampled hours awake")
    # Whatever gates actuation must be satisfiable while awake. Dwell is, by
    # construction -- it depends on where the fly is standing, not how fast it
    # is. A gate on speed was not, and that is the regression being fenced off.
    coord_src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    gate = coord_src[coord_src.index("    async def _maybe_act"):
                     coord_src.index("    def _entity_under_fly")]
    check("and nothing gates actuation on forward speed",
          'result["speed"]' not in gate,
          "speed tracks arousal, so a speed gate can only ever admit a sleeping fly"
          + (f" -- awake speeds here were {min(x[2] for x in awake_hours):.2f}"
             f"-{max(x[2] for x in awake_hours):.2f}" if awake_hours else ""))
    # Third heading regression in a row, so it gets a check of its own: the
    # goal error must be measured against the body's heading, never against the
    # compass bump. Measured with the real control law over 100 simulated
    # minutes, against the bump gives 83 landings and against the body 1500,
    # because the controller nulls one angle while the body flies on another.
    senses_src = coord_src[coord_src.index("        # --- self-motion"):
                           coord_src.index("    def _approach_looming")]
    check("steering error is measured against the body, not the bump",
          "facing = self._body_heading" in senses_src
          and "else self.brain.heading" not in senses_src,
          "the bump is an estimate and cannot slew; nulling against it never converges")

    check("landing is what earns an action",
          "DWELL_TICKS" in gate and "_dwell_ticks" in gate,
          "it has to stay on one thing for a few seconds, not merely pass over it")

    print("\n11d. One landing, one decision")
    # A fly that settles somewhere comfortable used to ask again every two
    # ticks for as long as it stayed. The refusals were correct -- deadband and
    # cooldown doing their job -- but the demo logged three actions against a
    # hundred and fifteen refusals in seven minutes, and a safety layer asked
    # the same question a hundred times tells you nothing.
    act_src = coord_src[coord_src.index("    async def _maybe_act"):
                        coord_src.index("    def _entity_under_fly")]
    check("staying put does not ask again",
          "_dwell_spent" in act_src and "self._dwell_spent = True" in act_src,
          "the visit is finished with, whether the governor said yes or no")
    check("and leaving re-arms it",
          "self._dwell_spent = False" in act_src,
          "it has to go away and come back to get another opinion")

    # Count the decisions a settled fly would ask for, the way the loop runs.
    spent, entity_prev, ticks, asks = False, None, 0, 0
    visit = ["light.a"] * 20 + [None] * 3 + ["light.a"] * 20
    for here in visit:
        if here is None:
            entity_prev, ticks, spent = None, 0, False
            continue
        if here == entity_prev:
            ticks += 1
        else:
            entity_prev, ticks, spent = here, 1, False
        if ticks < 2 or spent:
            continue
        spent = True
        asks += 1
    check("two visits to the same light ask twice, not twenty times",
          asks == 2, f"{asks} decisions across a 43-tick stay broken by one departure")

    print("\n11c. A closed browser gives the body back")
    # One-way flags are how a fly gets frozen. The card said "I own the body",
    # nothing ever said otherwise, so closing the tab stopped the coordinator
    # integrating position -- permanently -- and the stale card rectangles kept
    # the headless fallback from engaging either.
    src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    expire = src[src.index("    def _expire_layout"):src.index("    def _effective_layout")]
    check("there is something that expires a stale layout",
          "_position_from_card = False" in expire and "LAYOUT_TTL" in expire,
          "a browser that stops reporting hands the body back to the coordinator")
    check("and it is actually called on the way into a tick",
          "self._expire_layout()" in src[src.index("    def _build_senses"):
                                         src.index("    def _approach_looming")],
          "an expiry nothing invokes is a comment")
    # The card rescans every four seconds, so the timeout has to sit clear of
    # that without being so long the fly sits still after someone closes a tab.
    ttl = float(src.split("LAYOUT_TTL = ")[1].split("\n")[0])
    scan_ms = float((ROOT / "custom_components" / "fly_house" / "www"
                     / "housefly-overlay.js").read_text()
                    .split("this._scanTimer = setInterval(() => this._scanSoon(), ")[1]
                    .split(")")[0])
    check("the timeout clears the card's own rescan interval",
          ttl > 3 * (scan_ms / 1000.0) and ttl <= 120.0,
          f"{ttl:.0f}s against a {scan_ms / 1000.0:.0f}s rescan")

    print("\n11b. It can still act with nobody watching")
    # The actuation gate needs a layout, and a layout only exists while a
    # browser has the dashboard open. Measured on the demo: zero actuations in
    # eight hours, and nothing reaching the safety layer to be refused. Correct
    # by the letter of the code and useless -- an integration that only does
    # anything while somebody looks at it is a screensaver.
    coord_src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    start = coord_src.index("    def _effective_layout")
    end = coord_src.index("    def _landmarks")
    ns = {"math": math, "Any": object}
    exec(compile(
        "class _C:\n" + coord_src[start:end] + "\n", "coordinator", "exec"), ns)

    stub = ns["_C"].__new__(ns["_C"])
    stub._layout = []
    stub._viewport = (1920.0, 1080.0)
    stub.output_entities = [f"light.room_{i}" for i in range(5)]
    grid = ns["_C"]._effective_layout(stub)
    check("with no dashboard open it still has somewhere to land",
          len(grid) == 5 and all(c.get("entity") for c in grid),
          f"{len(grid)} notional places for {len(stub.output_entities)} outputs")
    check("and they sit inside the viewport, off the walls",
          all(c["x"] > 0 and c["y"] > 0
              and c["x"] + c["w"] < 1920.0 and c["y"] + c["h"] < 1080.0 for c in grid),
          "so the wall reflex is not permanently arguing with a goal in a corner")

    stub._layout = [{"entity": "light.real", "x": 10, "y": 10, "w": 100, "h": 100}]
    check("but a real dashboard always wins",
          ns["_C"]._effective_layout(stub) is stub._layout,
          "the fly walks on things you can actually see when there are any")

    # And it has to be able to reach them. Steering on the compass bump instead
    # of on the commanded turn leaves the body flying one fixed direction for
    # ever, bouncing between walls on a billiard path that need never cross
    # anything it can land on. Same walk, same speed, both ways:
    def landings(steer: bool) -> int:
        cells, hit, dwell = grid, 0, 0
        pos = [0.5, 0.5]
        head = 0.0
        goal = cells[0]
        for _ in range(3000):
            gx = (goal["x"] + goal["w"] / 2) / 1920.0
            gy = (goal["y"] + goal["h"] / 2) / 1080.0
            if steer:
                bearing = math.atan2(gy - pos[1], gx - pos[0])
                err = math.atan2(math.sin(bearing - head), math.cos(bearing - head))
                head = (head + max(-2.0, min(2.0, 1.2 * err * 0.785)) * 0.3) % (2 * math.pi)
            step = 0.67 * 0.02 * 2
            pos[0] += math.cos(head) * step
            pos[1] += math.sin(head) * step
            for a in (0, 1):
                if pos[a] < 0.02:
                    pos[a] = 0.04 - pos[a]
                elif pos[a] > 0.98:
                    pos[a] = 1.96 - pos[a]
                pos[a] = min(1.0, max(0.0, pos[a]))
            fx, fy = pos[0] * 1920.0, pos[1] * 1080.0
            on = any(c["x"] <= fx <= c["x"] + c["w"] and c["y"] <= fy <= c["y"] + c["h"]
                     for c in cells)
            dwell = dwell + 1 if on else 0
            if dwell == 2:
                hit += 1
                goal = cells[hit % len(cells)]
                dwell = 0
        return hit

    steered, drifting = landings(True), landings(False)
    check("and steering towards them actually gets it there",
          steered > drifting * 10,
          f"{steered} landings in 100 simulated minutes, against {drifting} while "
          "flying a fixed heading")

    # Nothing to touch and nothing watched means nothing to stand on. A fly
    # that only watches does get places -- the things it watches, so that it
    # can land and eat (14b) -- but never anything invented.
    stub._layout = []
    stub.output_entities = []
    stub._watched_cache = []
    ns["NOTIONAL_PLACES"] = coord_const_int("NOTIONAL_PLACES")
    check("and with nothing to touch or watch there is nothing to stand on",
          ns["_C"]._effective_layout(stub) == [],
          "no phantom furniture: every place is a real entity")

    print("\n11e. Shifts: six hours, not twelve")
    # The obvious way to put a fly on nights is to move its day by twelve
    # hours, and for a crepuscular animal that is the one number that does not
    # work: the two peaks are already about twelve hours apart, so shifting by
    # twelve maps morning onto evening and leaves it awake at the same times.
    def awake_hours(offset_h):
        out = []
        for hour in (0, 6, 12, 18):
            subjective = ((hour + offset_h) % 24) / 24.0
            b = circ.FlyBrain()
            b.settle(time_of_day=subjective,
                     seconds=circ.SLEEP_BOUT_SECONDS + 120.0)
            for _ in range(120):
                r = b.step(circ.Senses(time_of_day=subjective), sub_steps=20)
            if r["mode"] != "sleep":
                out.append(hour)
        return out

    base, six, twelve = awake_hours(0), awake_hours(6), awake_hours(12)
    check("a six-hour shift covers the hours the others sleep through",
          six and not (set(six) & set(base)),
          f"+0h awake at {base}, +6h awake at {six}")
    check("and twelve hours is very nearly a copy",
          set(twelve) == set(base),
          f"+12h awake at {twelve}, against {base} unshifted -- "
          "the peaks are already twelve apart")

    print("\n12. It learns where this house's day actually is")
    # A fixed 06:00/18:43 is nobody's daylight. The peaks move to wherever the
    # light says dawn and dusk are, which is photoperiod tracking rather than
    # entrainment -- there is no free-running oscillator here to entrain, and
    # the README says so.
    def peak_hour(dawn, dusk, hours):
        best_h, best_a = None, -1.0
        for hh in hours:
            t = hh / 24.0
            b = circ.FlyBrain()
            b.settle(time_of_day=t)
            for _ in range(200):
                r = b.step(circ.Senses(time_of_day=t, dawn_phase=dawn, dusk_phase=dusk),
                           sub_steps=20)
            if r["arousal"] > best_a:
                best_a, best_h = r["arousal"], hh
        return best_h, best_a

    morning_default, _ = peak_hour(0.25, 0.78, (4, 6, 8))
    morning_early, _ = peak_hour(4 / 24, 22 / 24, (4, 6, 8))
    check("a house whose dawn is at 04:00 gets a fly that wakes at 04:00",
          morning_early == 4 and morning_default == 6,
          f"peak moved from {morning_default:02d}:00 to {morning_early:02d}:00")

    # The wrap case. A dusk learned at 23:30 against a time of 00:15 is 45
    # minutes apart, not three quarters of a day, and the naive squared
    # difference gets that wrong in exactly the season it matters.
    near = circ._circadian_bump(0.25 / 24, 23.5 / 24, 0.006)
    far = circ._circadian_bump(12.0 / 24, 23.5 / 24, 0.006)
    check("a dusk near midnight still counts just after midnight",
          near > 0.5 and far < 0.01,
          f"00:15 against a 23:30 dusk scores {near:.3f}, midday scores {far:.4f}")

    # Acute light on l-LNv: a light switched on at night should rouse it,
    # without being able to hold it awake against the clock all day.
    dark = circ.FlyBrain()
    dark.settle(time_of_day=0.02)
    for _ in range(200):
        quiet = dark.step(circ.Senses(time_of_day=0.02), sub_steps=20)
    lit = circ.FlyBrain()
    lit.settle(time_of_day=0.02)
    for _ in range(200):
        bright = lit.step(circ.Senses(time_of_day=0.02, light=1.0), sub_steps=20)
    check("a light switched on in the small hours rouses it",
          bright["arousal"] > quiet["arousal"] + 0.05,
          f"arousal {quiet['arousal']:.2f} in the dark, {bright['arousal']:.2f} with the light on")

    print("\n13. Where it runs, and what that costs")
    # The project page has a diagram of this, and every number in it is here.
    pack_dir = ROOT / "custom_components" / "fly_house" / "connectome"
    on_disk = sum(f.stat().st_size for f in pack_dir.iterdir())
    check("the pack is small enough to ship inside the integration",
          380_000 < on_disk < 480_000, f"{on_disk / 1024:.0f} KiB on disk")

    # One copy per process, shared by every fly. This is why a second or third
    # fly costs almost nothing: the connectome is read-only, so they share it.
    arrays = sum(v.nbytes for v in vars(data).values()
                 if isinstance(v, np.ndarray))
    fly = circ.FlyBrain()
    per_fly = sum(v.nbytes for v in vars(fly).values()
                  if isinstance(v, np.ndarray))
    check("the connectome is loaded once and shared by every fly",
          circ.shared_connectome() is data and fly.data is data
          and circ.FlyBrain().data is data,
          f"{arrays / 1024:.0f} KiB of arrays, {per_fly / 1024:.0f} KiB per fly")

    # The tick has to finish well inside the interval it simulates, or the model
    # is not running in real time at all. It runs in an executor thread, so the
    # event loop never waits on it -- but if this ratio ever approached 1, the
    # honest thing would be to say so rather than to quietly fall behind.
    fly.settle(time_of_day=0.5)
    senses = circ.Senses(time_of_day=0.5, light=0.5)
    for _ in range(3):
        fly.step(senses, 40)          # warm the caches, don't time the first
    started = time.perf_counter()
    for _ in range(10):
        fly.step(senses, 40)
    per_tick = (time.perf_counter() - started) / 10
    simulated = 40 * circ.DT
    check("a tick costs a small fraction of the time it simulates",
          per_tick < 0.25 * simulated,
          f"{per_tick * 1000:.0f} ms of CPU for {simulated:.1f} s of fly, "
          f"{100 * per_tick / simulated:.1f}% of one core")

    # "No cloud" is a claim about the source, not a promise in a paragraph.
    # connectome_fetch is the one exception and runs only at setup, only when
    # the pack is missing, and only against a version-pinned URL.
    forbidden = ("aiohttp", "urllib", "requests.", "http.client", "socket.")
    offenders = {
        path.name: [t for t in forbidden if t in path.read_text()]
        for path in sorted((ROOT / "custom_components" / "fly_house").glob("*.py"))
        if path.name != "connectome_fetch.py"
    }
    offenders = {k: v for k, v in offenders.items() if v}
    check("nothing but the pack fetcher can reach the network",
          not offenders, f"{len(offenders)} offenders: {offenders or 'none'}")

    # Loading the pack is 428 KB of np.load plus a gzip open, which are blocking
    # calls. Done inside the event loop they stall everything else that is
    # starting, and Home Assistant detects it and asks for a bug report -- it
    # did, on all three live boxes. It is cached per process, so only the first
    # fly would ever pay it, but that is not a defence.
    init_src = (ROOT / "custom_components" / "fly_house" / "__init__.py").read_text()
    warmed = init_src.find("async_add_executor_job(shared_connectome)")
    built = init_src.find("FlyHouseCoordinator(hass")
    check("and the pack is loaded off the event loop, before any brain is built",
          warmed != -1 and built != -1 and warmed < built,
          "warmed in an executor first" if warmed != -1 and warmed < built
          else "a blocking np.load inside the loop")

    print("\n12b. One dawn a day, not forty-eight")
    # Every crossing of the light threshold used to teach the clock where this
    # house's day is, and _drag_phase chases each one. A light source that
    # flips a few times an hour therefore drags dawn and dusk together until
    # they land on the same reading. Measured on a real house three days in:
    # 289 transitions seen, dawn 13:11 and dusk 13:11 -- it had concluded the
    # day begins and ends at ten past one.
    g_start = coord_src.index("    def _photoperiod_due")
    g_end = coord_src.index("    def _observe_light")
    gns = {"PHOTOPERIOD_MIN_GAP": coord_const("PHOTOPERIOD_MIN_GAP")}
    exec(compile("class _P:\n" + coord_src[g_start:g_end] + "\n", "coordinator", "exec"), gns)

    class _When:
        def __init__(self, t): self._t = t
        def timestamp(self): return self._t

    def fresh():
        st = gns["_P"].__new__(gns["_P"])
        st._last_photoperiod_at = {}
        st._photoperiod_ignored = 0
        return st

    due = gns["_P"]._photoperiod_due

    # A day of an indoor lamp flipping every twenty minutes: the light really
    # does cross, alternating dawn and dusk, seventy-two times.
    # Asserted as the invariant rather than as a count. Twice while writing
    # this the expected number was wrong and the code was right -- 72 flips
    # span 23.7 hours, not 24, so a second pair fits under any floor shorter
    # than that. The guarantee is about spacing, so test spacing.
    stub = fresh()
    accepted = {"dawn": [], "dusk": []}
    for i in range(72):
        kind = "dawn" if i % 2 == 0 else "dusk"
        when = i * 1200.0
        if due(stub, _When(when), kind):
            accepted[kind].append(when)
    gap = coord_const("PHOTOPERIOD_MIN_GAP")
    closest = min(
        (b - a for times in accepted.values() for a, b in zip(times, times[1:])),
        default=float("inf"))
    n = len(accepted["dawn"]) + len(accepted["dusk"])
    check("no two dawns land closer together than a day, whatever the lamp does",
          closest >= gap,
          f"{n} of 72 crossings accepted, closest same-kind pair "
          f"{closest / 3600:.1f} h apart against a {gap / 3600:.0f} h floor")
    check("which cuts an indoor lamp from ninety-six teachings a day to a handful",
          n <= 4, f"{n} accepted across 23.7 simulated hours")

    # A real day, and the next one.
    stub2 = fresh()
    real = [due(stub2, _When(t), k) for t, k in
            ((0.0, "dawn"), (8 * 3600.0, "dusk"),
             (24 * 3600.0, "dawn"), (32 * 3600.0, "dusk"))]
    check("but a real dawn and dusk both still count, two days running",
          all(real), f"accepted {sum(real)} of 4")

    # Counted per kind, so a short winter day cannot have its dusk swallowed
    # by its own dawn -- the case a single shared floor gets wrong.
    stub3 = fresh()
    midwinter = [due(stub3, _When(0.0), "dawn"), due(stub3, _When(7 * 3600.0), "dusk")]
    check("including a seven-hour midwinter day at 56 degrees north",
          all(midwinter),
          f"dusk seven hours after dawn, against a {coord_const('PHOTOPERIOD_MIN_GAP') / 3600:.0f} h "
          "floor that only applies dawn-to-dawn")

    # A day of 24 hours, or of none, is the signature of the collapse this
    # release fixes. Saved state saying so is discarded, not nursed back.
    credible = coord_const("MIN_CREDIBLE_DAY")
    def believable(dawn, dusk):
        lit = (dusk - dawn) % 1.0
        return not (lit < credible or lit > 1.0 - credible)
    check("a learned day of no length at all is thrown away",
          not believable(0.5694, 0.5694),
          "dawn 13:37 and dusk 13:37, measured on a real house")
    check("but a real winter day is kept",
          believable(0.34, 0.68), "08:10 to 16:19, about eight hours")
    check("and so is a midsummer one this far north",
          believable(0.17, 0.93), "04:05 to 22:19, about eighteen hours")
    check("and the reported light source is the one actually read",
          "self._light_source = entity_id" in coord_src
          and '"light_source": self._light_source,' in coord_src,
          "a nominated sensor going unavailable falls through, and it says so")

    check("and the zeitgeber can be named rather than guessed at",
          "CONF_LIGHT_ENTITIES" in coord_src
          and "for entity_id in self.light_entities" in coord_src,
          "an explicit light sensor beats whichever one sorts first out of 250")

    print("\n12c. A shift survives learning where the day is")
    import logging as _logging
    # Dawn is learned from the light, and was learned in the fly's own shifted
    # clock. A +6 h fly sees the real sunrise at its subjective 12:49, learns
    # that, and its morning cells then peak at 06:49 on the wall -- the same
    # moment as the unshifted fly. Over days the photoperiod learning erased
    # the very shift it was supposed to sit on top of. Simulated here as a
    # month of real sunrises, once with the fix and once with the old frame as
    # a control, so this fails loudly if the frame ever slips back.
    import datetime as _dt
    d_start = coord_src.index("def _drag_phase")
    d_end = coord_src.index("\n\n\n", d_start)
    pns = {"math": math}
    exec(compile(coord_src[d_start:d_end], "coordinator", "exec"), pns)
    l_start = coord_src.index("    def _learning_phase")
    l_end = coord_src.index("    def _expire_layout")
    s_start = coord_src.index("    def _subjective_day")
    s_end = coord_src.index("    def ", s_start + 10)
    exec(compile("class _F:\n" + coord_src[l_start:l_end] + coord_src[s_start:s_end] + "\n",
                 "coordinator", "exec"), pns)
    rate = coord_const("PHOTOPERIOD_RATE")
    sunrise = _dt.datetime(2026, 9, 23, 6, 49)

    def peak_after_a_month(offset_h, frame):
        fly = pns["_F"].__new__(pns["_F"])
        fly._clock_offset = offset_h / 24.0
        dawn = 0.25
        for _ in range(30):
            seen = fly._learning_phase(sunrise) if frame == "house" else fly._subjective_day(sunrise)
            dawn = pns["_drag_phase"](dawn, seen, rate)
        return ((dawn - fly._clock_offset) % 1.0) * 24.0     # wall-clock morning peak

    def apart(a, b):
        d = abs(a - b) % 24.0
        return min(d, 24.0 - d)

    fixed = apart(peak_after_a_month(0, "house"), peak_after_a_month(6, "house"))
    broken = apart(peak_after_a_month(0, "fly"), peak_after_a_month(6, "fly"))
    check("a month of real sunrises leaves a +6 h fly six hours off the day fly",
          abs(fixed - 6.0) < 0.25,
          f"morning peaks {fixed:.1f} h apart after 30 dawns")
    check("where learning in the fly's own clock would have erased the shift",
          broken < 1.0,
          f"the old frame: {broken:.1f} h apart after 30 dawns -- the control")
    check("and the unshifted fly learns the real sunrise either way",
          abs(peak_after_a_month(0, "house") - 6.82) < 0.3,
          f"learned {peak_after_a_month(0, 'house'):.2f} h against a 06:49 sunrise")

    # Restoring is load-then-judge. The judgement used to sit in the middle,
    # so a reset was followed by the old counter and the old stamps being put
    # straight back: a repaired fly reported 299 transitions seen when it had
    # just started over. Driven with the real restore code.
    r_start = coord_src.index("    def _photoperiod_from_saved")
    r_end = coord_src.index("    async def async_restore_state")
    rns = {"Any": object, "_LOGGER": _logging.getLogger("validate"),
           "MIN_CREDIBLE_DAY": coord_const("MIN_CREDIBLE_DAY")}
    exec(compile("class _R:\n" + coord_src[r_start:r_end] + "\n", "coordinator", "exec"), rns)

    def restored(saved, offset_h=0):
        f = rns["_R"].__new__(rns["_R"])
        f._clock_offset = offset_h / 24.0
        f.light_entities = []
        f._dawn_phase, f._dusk_phase = 0.25, 0.78
        f._photoperiod_seen, f._last_photoperiod_at = 0, {}
        rns["_R"]._photoperiod_from_saved(f, saved)
        return f

    stamps = {"dawn": 1.0e9, "dusk": 1.0e9}
    collapsed = restored({"photoperiod": [0.5674, 0.5674, 299], "photoperiod_at": stamps,
                          "photoperiod_frame": "house"})
    check("a discarded day really is started over, counter and all",
          (collapsed._dawn_phase, collapsed._dusk_phase) == (0.25, 0.78)
          and collapsed._photoperiod_seen == 0 and collapsed._last_photoperiod_at == {},
          f"seen {collapsed._photoperiod_seen}, pending stamps {collapsed._last_photoperiod_at}")
    shifted = restored({"photoperiod": [0.396, 0.862, 5], "photoperiod_at": stamps}, offset_h=6)
    check("a shifted fly's old-frame day is started over in the house's frame",
          shifted._dawn_phase == 0.25 and shifted._last_photoperiod_at == {},
          f"dawn {shifted._dawn_phase}, stamps {shifted._last_photoperiod_at}")
    good = restored({"photoperiod": [0.284, 0.781, 5], "photoperiod_at": stamps,
                     "photoperiod_frame": "house"}, offset_h=6)
    check("but a good house-frame day is kept, with what it has learned",
          good._dawn_phase == 0.284 and good._photoperiod_seen == 5
          and good._last_photoperiod_at == stamps,
          f"dawn {good._dawn_phase}, seen {good._photoperiod_seen}")
    def restored_with(saved, light):
        f = rns["_R"].__new__(rns["_R"])
        f._clock_offset = 0.0
        f.light_entities = list(light)
        f._dawn_phase, f._dusk_phase = 0.25, 0.78
        f._photoperiod_seen, f._last_photoperiod_at = 0, {}
        rns["_R"]._photoperiod_from_saved(f, saved)
        return f

    lamp_day = {"photoperiod": [0.341, 0.699, 4], "photoperiod_frame": "house"}
    moved = restored_with({**lamp_day, "photoperiod_light": ["sensor.indoor"]},
                          ["sensor.outdoor"])
    check("a day learned from one light is dropped when daylight is a different sensor",
          moved._dawn_phase == 0.25,
          "08:11-16:46 from an indoor sensor is not evidence about an outdoor one")
    same = restored_with({**lamp_day, "photoperiod_light": ["sensor.outdoor"]},
                         ["sensor.outdoor"])
    check("but kept when it is the same sensor, however long it was offline",
          same._dawn_phase == 0.341, "availability is not a change of instrument")
    legacy_auto = restored_with(lamp_day, [])
    legacy_named = restored_with(lamp_day, ["sensor.outdoor"])
    check("and old state is kept if it is still automatic, dropped if a sensor is now named",
          legacy_auto._dawn_phase == 0.341 and legacy_named._dawn_phase == 0.25,
          "learned from a guess either way, but only one of those is still guessing")
    check("and a nominated light that is down falls back to the sun, not a guess",
          "if best is None and not self.light_entities:" in coord_src,
          "naming a sensor says which light is daylight; guessing past it undoes that")

    print("\n12d. An alert says what kind of strange, and does not flicker")
    # Seen live: The Meddler raised "the house does not look like itself" with
    # an empty suspect list, and cleared ten seconds later. Both have one cause
    # each. The surprise was arriving through the clock-context channels, which
    # no entity maps to; and clearing took one tick below the line while
    # raising took two minutes above it. Driven here with the real code and a
    # replay of the live novelty trace.
    a_start = coord_src.index("    def _assess_novelty")
    a_end = coord_src.index("    def _suspects")

    class _Clock:
        t = 0.0
        def utcnow(self):
            me = self
            class _Now:
                def timestamp(self): return me.t
                def isoformat(self): return str(me.t)
            return _Now()

    clock = _Clock()
    fired = []
    ans = {
        "dt_util": clock, "Any": object, "DOMAIN": "fly_house",
        "_LOGGER": _logging.getLogger("validate"),
        "NOVELTY_UNUSUAL": coord_const("NOVELTY_UNUSUAL"),
        "UNUSUAL_SECONDS": coord_const("UNUSUAL_SECONDS"),
        "UNUSUAL_CLEAR_SECONDS": coord_const("UNUSUAL_CLEAR_SECONDS"),
        "LEARNING_DAY_SECONDS": coord_const("LEARNING_DAY_SECONDS"),
        "STARTUP_GRACE_SECONDS": coord_const("STARTUP_GRACE_SECONDS"),
        "FAMILIAR_ONCE": coord_const("NOVELTY_UNUSUAL"),
    }
    exec(compile("class _A:\n" + coord_src[a_start:a_end] + "\n", "coordinator", "exec"), ans)

    def fly_with(hour_share):
        f = ans["_A"].__new__(ans["_A"])
        f._ever_familiar, f._unusual = True, False
        f._unusual_since = f._settled_since = None
        f._novelty_window, f._tick_interval = [], 2
        f.entry_id = "test"
        f.hass = type("H", (), {"bus": type("B", (), {
            "async_fire": staticmethod(lambda name, data: fired.append(data))})()})()
        f._suspects = lambda: ([], hour_share)
        f._recently_changed = lambda: []
        f._learning_since = -1.0e9            # long settled, unless a test says not
        f._started_at = -1.0e9                # long since started, likewise
        return f

    # The live trace, 2 s ticks: 124 s just over the line, 10 s just under,
    # then genuinely settled.
    trace = [0.115] * 62 + [0.094] * 5 + [0.03] * 40
    fly = fly_with(0.8)
    states = []
    for i, nov in enumerate(trace):
        clock.t = i * 2.0
        states.append(ans["_A"]._assess_novelty(fly, {"novelty": nov, "settled": 0.02}))
    on = [s["unusual"] for s in states]
    raised_at = on.index(True) * 2 if True in on else None
    cleared_at = (len(on) - on[::-1].index(True)) * 2 if True in on else None
    check("a dip of ten seconds does not stand the alert down",
          all(on[62:67]), f"still raised through the 10 s dip that used to clear it")
    check("but it does clear once the house has settled for a minute",
          not on[-1] and cleared_at is not None,
          f"raised at {raised_at} s, cleared at {cleared_at} s")
    check("and it fires once, not once per flicker",
          len(fired) == 1, f"{len(fired)} rising-edge event(s)")
    check("when the surprise is the hour, it says so rather than naming nobody",
          states[62]["reason"] == "the house looks like itself, but not at this hour"
          and states[62]["hour_share"] > 0.5,
          f"reason: {states[62]['reason']!r}")
    fired.clear()
    fly2 = fly_with(0.1)
    clock.t = 0.0
    for i, nov in enumerate([0.3] * 62):
        clock.t = i * 2.0
        last = ans["_A"]._assess_novelty(fly2, {"novelty": nov, "settled": 0.02})
    check("and when it is the house, it says that instead",
          last["reason"] == "the house does not look like itself",
          f"reason: {last['reason']!r}")

    # A fly may not raise the alert until it has lived one whole day since it
    # started learning. Every marginal alert seen live fell inside that first
    # day: a new fly at 13:02 and 22:02, and two flies 9 and 52 minutes after an
    # upgrade reset their learning, the second at dusk. The hour is part of the
    # code, so being familiar at four o'clock says nothing about sunset.
    fired.clear()
    novice = fly_with(0.0)
    clock.t = 1000.0
    novice._learning_since = clock.t
    first_day = None
    for i in range(62):
        clock.t = 1000.0 + 5 * 3600 + i * 2.0          # five hours in: a spike
        first_day = ans["_A"]._assess_novelty(novice, {"novelty": 0.16, "settled": 0.02})
    check("a fly in its first day does not raise the alert",
          not first_day["unusual"] and not fired,
          f"{first_day['reason']!r}, {first_day.get('learning_hours_left')} h to go")
    for i in range(62):
        clock.t = 1000.0 + 25 * 3600 + i * 2.0         # a day and an hour in
        later = ans["_A"]._assess_novelty(novice, {"novelty": 0.16, "settled": 0.02})
    check("but a day later the same surprise does",
          later["unusual"] and len(fired) == 1, f"reason {later['reason']!r}")
    check("and every way of starting to learn again restarts the day",
          coord_src.count("self._ever_familiar = False\n                self._learning_since = dt_util.utcnow().timestamp()") >= 2,
          "a nose change, and a familiarity memory that could not be restored")

    # And not while Home Assistant is still starting. Entities come back
    # unavailable and fill in over minutes, so a fly with its memory intact
    # still reads the house as strange: first-tick novelty after one restart
    # ran 0.024, 0.078, 0.389 and 0.588 across four flies, and the 0.389 one
    # raised the alert.
    fired.clear()
    booting = fly_with(0.0)
    booting._started_at = 50_000.0
    for i in range(80):
        clock.t = 50_000.0 + i * 2.0                  # the first 160 s after start
        boot = ans["_A"]._assess_novelty(booting, {"novelty": 0.39, "settled": 0.02})
    check("a house that is still starting up is not called unusual",
          not boot["unusual"] and not fired, f"{boot['reason']!r}")
    for i in range(62):
        clock.t = 50_000.0 + 700 + i * 2.0            # once it has settled
        after = ans["_A"]._assess_novelty(booting, {"novelty": 0.39, "settled": 0.02})
    check("but the same reading once it has settled is",
          after["unusual"] and len(fired) == 1, f"{after['reason']!r}")

    rc_start = coord_src.index("    def _recently_changed")
    rc_end = coord_src.index("    def _suspects")
    import datetime as _dtm
    rcns = {"Any": object, "RECENT_CHANGE_SECONDS": coord_const("RECENT_CHANGE_SECONDS"),
            "STARTUP_GRACE_SECONDS": coord_const("STARTUP_GRACE_SECONDS"),
            "dt_util": type("U", (), {"utcnow": staticmethod(
                lambda: _dtm.datetime.fromtimestamp(10_000.0, _dtm.timezone.utc))})}
    exec(compile("class _C:\n" + coord_src[rc_start:rc_end] + "\n", "coordinator", "exec"), rcns)

    class _St:
        def __init__(self, state, at):
            self.state = state
            self.last_changed = _dtm.datetime.fromtimestamp(at, _dtm.timezone.utc)

    house_now = {"sun.sun": _St("below_horizon", 9_000.0),        # stamped at boot
                 "light.hall": _St("on", 9_990.0)}                 # a real change
    rc = rcns["_C"].__new__(rcns["_C"])
    rc._watched_cache = list(house_now)
    rc._started_at = 9_000.0 - coord_const("STARTUP_GRACE_SECONDS") + 5.0
    rc.hass = type("H", (), {"states": type("S", (), {"get": staticmethod(house_now.get)})()})()
    listed = [row["entity_id"] for row in rcns["_C"]._recently_changed(rc)]
    check("and what Home Assistant stamped at startup is not reported as a change",
          listed == ["light.hall"], f"reported: {listed}")

    print("\n12f. Who the alert blames")
    # Suspects are traced back through the measured PN->KC wiring. Weighting by
    # what each channel is carrying removes the silent channels that made small
    # flies name nobody; what the trace cannot do at all is name something that
    # has *gone*, which stays documented here as a negative result.
    def trace_trial(seed, appear):
        tb = circ.FlyBrain(); w = tb.n_odour_channels
        r = np.random.default_rng(seed)
        pool = r.choice(np.asarray(tb.odour_channels), 16, replace=False)
        fed, extra = pool[:12], pool[12:]
        base = np.zeros(w, dtype=np.float32); base[fed] = r.uniform(0.5, 1.2, 12)
        tb.settle(time_of_day=0.45)
        for _ in range(300):
            tb.step(circ.Senses(odour=base, time_of_day=0.45))
        now_smell = base.copy()
        target = extra if appear else fed[:4]
        now_smell[target] = 1.0 if appear else 0.0
        for _ in range(3):
            tb.step(circ.Senses(odour=now_smell, time_of_day=0.45))
        top = tb.novel_channels(top=4)
        silent = sum(1 for ch, _ in top if ch < w and base[ch] == 0 and now_smell[ch] == 0)
        on_target = sum(sh for ch, sh in top if ch in set(int(x) for x in target))
        return silent, on_target
    appeared = [trace_trial(s, True) for s in (0, 1, 3)]
    vanished = [trace_trial(s, False) for s in (0, 1)]
    check("the trace never blames a channel nothing is arriving on",
          all(sl == 0 for sl, _ in appeared + vanished),
          f"silent channels in the top four: {[sl for sl, _ in appeared + vanished]}")
    mean_on = sum(o for _, o in appeared) / len(appeared)
    check("and names things that appeared well above chance",
          mean_on > 0.25, f"{mean_on:.0%} of its share on what appeared, "
          f"against about 3% for four channels of 131")
    check("but cannot name what went away -- which is why recent changes ride along",
          all(o == 0 for _, o in vanished)
          and '"recently_changed": self._recently_changed()' in coord_src,
          "0% on inputs that switched off: nothing arrives on them to trace")

    init_now = (ROOT / "custom_components" / "fly_house" / "__init__.py").read_text()
    check("the service helper is called the way HA 2026.10 will still accept",
          "async_extract_config_entry_ids(call)" in init_now
          and "async_extract_config_entry_ids(hass, call)" in init_now
          and init_now.index("async_extract_config_entry_ids(call)")
              < init_now.index("async_extract_config_entry_ids(hass, call)"),
          "new form first, old form only for cores before the change")

    print("\n12e. A restart does not make the house strange")
    # "It has found this place familiar before" was saved across restarts and
    # the familiarity memory was not, so every restart kept the latch and wiped
    # the thing it latched on. Measured live: all four flies of a four-fly
    # house raised "the house does not look like itself" exactly two minutes
    # after it came back up, at novelty 0.98, naming the sun and a kitchen
    # thermometer. Round-tripped here through the bytes that are written.
    import base64 as _b64
    rng12e = np.random.default_rng(3)
    home12e = np.zeros(width, dtype=np.float32)
    home12e[rng12e.choice(usable_channels, 12, replace=False)] = rng12e.uniform(0.5, 1.2, 12)
    lived = circ.FlyBrain(); lived.settle(time_of_day=0.45)
    for _ in range(300):
        lived.step(circ.Senses(odour=home12e, time_of_day=0.45))
    written = _b64.b64encode(lived.kc_habituation.astype(np.float32).tobytes()).decode("ascii")
    amnesic = circ.FlyBrain(); amnesic.settle(time_of_day=0.45)
    forgot = amnesic.step(circ.Senses(odour=home12e, time_of_day=0.45))["novelty"]
    back = circ.FlyBrain(); back.settle(time_of_day=0.45)
    back.kc_habituation = np.frombuffer(_b64.b64decode(written), dtype=np.float32).copy()
    # Judged on the third tick, not the first. Coming back from settle() the
    # smell has an onset -- 0.20-0.25 on the first tick, the house's own level
    # by the third -- which a latched antennal lobe used to hide by never
    # having switched off. The alert ignores the first ten minutes after a
    # start in any case; what matters is that the memory is the house's.
    for _ in range(3):
        kept = back.step(circ.Senses(odour=home12e, time_of_day=0.45))["novelty"]
    unusual_line = coord_const("NOVELTY_UNUSUAL")
    check("a fly that comes back with its familiarity still knows the house",
          kept < unusual_line,
          f"third tick after restart: novelty {kept:.3f}, against {forgot:.3f} without it "
          f"and an alert line at {unusual_line}")
    check("so the familiarity memory is written with everything else",
          '"kc_habituation": base64.b64encode(' in coord_src,
          f"{len(lived.kc_habituation)} floats")
    check("and when it cannot be restored, the alert is disarmed rather than trusted",
          'if not restored_hab and self._ever_familiar:' in coord_src
          and coord_src.index('hab = saved.get("kc_habituation")')
              > coord_src.index('self._ever_familiar = bool(saved.get("ever_familiar"'),
          "judged after the latch is loaded, so it can only ever disarm it")

    print("\n13a. A service can address one fly")
    # With one fly it never mattered which fly a call meant. With four, a feed
    # that reaches all of them is not a reward, it is weather -- and there is
    # no way to teach one fly that one place is good. Checked structurally,
    # because Home Assistant is not installed where this runs: every service
    # declares a target, the handlers route through the config-entry
    # extractor, and an untargeted call still reaches every fly as it did.
    import yaml as _yaml
    services = _yaml.safe_load(
        (ROOT / "custom_components" / "fly_house" / "services.yaml").read_text())
    init_src = (ROOT / "custom_components" / "fly_house" / "__init__.py").read_text()
    check("every service declares a target",
          all("target" in services[k] for k in ("loom", "feed", "reset_memory")),
          f"{[k for k in services if 'target' in services[k]]}")
    check("and the target is limited to this integration's own entities",
          all(services[k]["target"]["entity"].get("integration") == "fly_house"
              for k in ("loom", "feed", "reset_memory")),
          "so the picker cannot offer a light as a fly")
    check("handlers resolve the target to config entries",
          "async_extract_config_entry_ids" in init_src
          and init_src.count("await _addressed(call)") == 3,
          "all three handlers go through _addressed()")
    check("and no target still means every fly",
          "if not wanted:\n            return flies" in init_src,
          "the one-fly behaviour is unchanged")

    print("\n13b. A whole-house fly does not smell itself")
    # Watching everything means the sweep will pick up the fly's own sensors
    # unless something stops it, and feeding a fly its own arousal is a loop.
    # The guard used to be a "housefly" name prefix, which the multi-fly rename
    # silently defeated: a fly called The Watcher owns sensor.the_watcher_*,
    # matched nothing, and spent its life smelling itself think. It is asked of
    # the entity registry now, so the name cannot matter.
    w_start = coord_src.index("    def _watched")
    w_end = coord_src.index("    # ----------------------------------------------------------------- sense")
    wns = {
        "MAX_WATCHED_ENTITIES": coord_const_int("MAX_WATCHED_ENTITIES"),
        "WATCHABLE_DOMAINS": watchable_domains(),
    }
    exec(compile("class _W:\n" + coord_src[w_start:w_end] + "\n",
                 "coordinator", "exec"), wns)

    class _FakeState:
        def __init__(self, entity_id): self.entity_id = entity_id

    house = ["light.kitchen", "binary_sensor.hall_motion", "sensor.porch_temperature"]
    mine = ["sensor.the_watcher_arousal", "binary_sensor.the_watcher_awake"]
    theirs = ["sensor.day_fly_mode", "binary_sensor.day_fly_escaping"]
    # What Home Assistant files as machinery rather than purpose: another fly's
    # insides, a plug's signal strength, the sun's next-dawn timestamp, a
    # device's config switch. The one false alarm in ~40 fly-days on the Swarm
    # (the Watcher, 2026-11-07) blamed the other flies' internals.
    machinery = {"sensor.day_fly_kenyon_cells_active": "diagnostic",
                 "sensor.day_fly_tick_cost": "diagnostic",
                 "sensor.plug_signal_strength": "diagnostic",
                 "sensor.sun_next_dawn": "diagnostic",
                 "switch.plug_child_lock": "config"}
    categories = {e: None for e in house + mine + theirs} | machinery
    # One entity with no registry entry at all (a YAML template without a
    # unique_id): nothing says it is machinery, so it is watched.
    house_unregistered = ["sensor.yaml_template_power"]
    wns["er"] = type("ER", (), {"async_get": staticmethod(lambda hass: type("R", (), {
        "async_get": staticmethod(lambda eid: (
            None if eid not in categories
            else type("E", (), {"entity_category": categories[eid]})()))})())})

    watcher = wns["_W"].__new__(wns["_W"])
    watcher.input_entities = []
    watcher._watch_whole_house = True
    watcher._own_entities = lambda: frozenset(mine)
    watcher.hass = type("H", (), {"states": type("S", (), {
        "async_all": staticmethod(lambda: [_FakeState(e)
                                           for e in house + mine + theirs
                                           + list(machinery) + house_unregistered])})()})()
    seen = wns["_W"]._watched(watcher)

    check("a whole-house fly watches the house",
          set(house + house_unregistered) <= set(seen), f"{len(seen)} entities watched")
    check("but not one of its own entities, whatever it is called",
          not (set(mine) & set(seen)),
          f"own entities in the sweep: {sorted(set(mine) & set(seen)) or 'none'}")
    check("and another fly's entities are still news",
          set(theirs) <= set(seen),
          "one fly turning a light on is how the others find out")
    check("but nothing filed as diagnostic or config, from any integration",
          not (set(machinery) & set(seen)),
          f"machinery in the sweep: {sorted(set(machinery) & set(seen)) or 'none'}")
    watcher.input_entities = ["sensor.plug_signal_strength"]
    check("unless somebody listed it by hand",
          "sensor.plug_signal_strength" in wns["_W"]._watched(watcher),
          "the category decides what the sweep picks up, not what a person may choose")
    watcher.input_entities = []
    sensor_src = (ROOT / "custom_components" / "fly_house" / "sensor.py").read_text()

    def sensor_block(key):
        start = sensor_src.index(f'key="{key}"')
        return sensor_src[start:sensor_src.index("FlySensorDescription(", start)
                          if "FlySensorDescription(" in sensor_src[start:] else None]

    internals = ["kenyon_cells", "network_activity", "memory", "tick_cost"]
    behaviour = ["mode", "heading", "valence", "arousal", "hunger",
                 "familiarity", "approach", "actuations"]
    check("and a fly files its own insides as diagnostic, its behaviour not",
          all("EntityCategory.DIAGNOSTIC" in sensor_block(k) for k in internals)
          and not any("EntityCategory" in sensor_block(k) for k in behaviour),
          "so another fly sweeps up what it does, not how its simulation is running")

    print("\n13c. Changing what it can smell disarms the alert")
    # "It has looked familiar before" is a claim about one set of senses.
    # Remap the odour channels by changing the watched entities and novelty
    # jumps to near 1.0, so an armed alert fires about the reconfiguration
    # rather than about the house. Measured live: switching whole-house
    # watching on took novelty from 0.06 to 0.98 and fired inside a minute.
    f_start = coord_src.index("    def _nose_fingerprint")
    f_end = coord_src.index("    def _own_entities")
    fns = {"hashlib": hashlib, "SMELL_CODE": coord_const("SMELL_CODE"),
           "SWEEP_CODE": coord_const("SWEEP_CODE")}
    exec(compile("class _N:\n" + coord_src[f_start:f_end] + "\n",
                 "coordinator", "exec"), fns)

    def fingerprint(entities, whole_house):
        stub = fns["_N"].__new__(fns["_N"])
        stub.input_entities = list(entities)
        stub._watch_whole_house = whole_house
        return fns["_N"]._nose_fingerprint(stub)

    base = fingerprint(["sensor.a", "sensor.b"], False)
    check("the same senses fingerprint the same, whatever order they are listed in",
          base == fingerprint(["sensor.b", "sensor.a"], False),
          "order must not matter, or every restart looks like a new nose")
    check("adding an entity changes it",
          base != fingerprint(["sensor.a", "sensor.b", "sensor.c"], False),
          "a wider nose is a different nose")
    check("and so does switching whole-house watching on",
          base != fingerprint(["sensor.a", "sensor.b"], True),
          "which is the change that actually fired the false alarm")
    # A new smell code is a new nose with the same entities: 2.22.0 stopped the
    # antennal lobe latching, so every saved familiarity describes codes that no
    # longer occur, and an upgraded fly armed on it would call the whole house
    # strange the moment its startup grace ran out.
    fns["SMELL_CODE"] = coord_const("SMELL_CODE") - 1
    older = fingerprint(["sensor.a", "sensor.b"], False)
    fns["SMELL_CODE"] = coord_const("SMELL_CODE")
    check("and so does a change to how smells become a code",
          base != older,
          f"smell code {coord_const('SMELL_CODE'):.0f}: an upgraded fly relearns rather than alarming")
    # A new sweep code changes what a whole-house fly picks up, so it relearns;
    # a fly watching its own list smells exactly what it did and must not.
    whole = fingerprint(["sensor.a"], True)
    listed = fingerprint(["sensor.a"], False)
    fns["SWEEP_CODE"] = coord_const("SWEEP_CODE") - 1
    whole_older, listed_older = fingerprint(["sensor.a"], True), fingerprint(["sensor.a"], False)
    fns["SWEEP_CODE"] = coord_const("SWEEP_CODE")
    check("a change to what the sweep picks up makes a whole-house fly relearn",
          whole != whole_older,
          f"sweep code {coord_const('SWEEP_CODE'):.0f}")
    check("but leaves a fly that watches its own list alone",
          listed == listed_older,
          "it smells exactly what it did, so a day of relearning would be for nothing")
    check("and the restore path compares it before trusting the guard",
          'saved.get("nose")' in coord_src and "_ever_familiar = False" in coord_src,
          "a fingerprint nothing compares is a comment")
    # State saved before the fingerprint existed could have been learned with
    # any nose at all, so "no fingerprint" must disarm too. Writing that
    # comparison as `not in (None, fp)` left the alert armed across the very
    # upgrade meant to fix it -- seen on a live house.
    check("and state with no fingerprint at all disarms it as well",
          'saved.get("nose") != self._nose_fingerprint()' in coord_src,
          "an unknown nose is the least trustworthy one, not an exemption")

    print("\n14. Sleep is a bout, and hunger comes back down")
    # Both of these were found by leaving three flies running overnight rather
    # than by reading the code, and both were invisible to every check above.

    # Quiescence has to be sustained before it counts as sleep, and any rousing
    # ends the bout at once. A bare threshold on a continuous signal chatters:
    # live, one fly's awake sensor toggled eight times in eighty seconds.
    sleepy = circ.FlyBrain()
    sleepy.settle(time_of_day=0.375)          # 09:00, a fly's subjective midday
    early, asleep_at = None, None
    for i in range(1, 400):
        out = sleepy.step(circ.Senses(time_of_day=0.375), sub_steps=20)
        if sleepy.arousal >= circ.SLEEP_BELOW:
            break
        if early is None and out["mode"] != "sleep":
            early = round(sleepy._quiet_for, 1)
        if asleep_at is None and out["mode"] == "sleep":
            asleep_at = round(sleepy._quiet_for, 1)
            break
    check("being quiet for a moment is not yet sleep",
          early is not None and early < circ.SLEEP_BOUT_SECONDS,
          f"still awake {early}s into the quiet, against a {circ.SLEEP_BOUT_SECONDS:.0f}s criterion")
    check("but staying quiet is",
          asleep_at is not None and asleep_at >= circ.SLEEP_BOUT_SECONDS,
          f"asleep once quiet for {asleep_at}s")

    # And waking does not need another five minutes. It is not instant either:
    # arousal is carried by the l-LNv cells, which integrate over minutes, so
    # the light has to be on a little while before it clears the line. What the
    # bout criterion guarantees is that once it does clear, sleep ends at once
    # rather than being averaged away.
    woke_after = None
    for i in range(1, 400):
        r = sleepy.step(circ.Senses(time_of_day=0.375, light=1.0), sub_steps=20)
        if r["mode"] != "sleep":
            woke_after = i
            break
    check("a light gets it up again, and in well under a sleep bout",
          woke_after is not None and woke_after < circ.SLEEP_BOUT_SECONDS,
          f"awake {woke_after}s after the light came on, against a "
          f"{circ.SLEEP_BOUT_SECONDS:.0f}s bout")
    check("and waking clears the bout rather than averaging it away",
          sleepy._quiet_for == 0.0, f"bout counter {sleepy._quiet_for}s")

    # Hunger has to cycle. Pinned at its maximum it is not a drive, and it takes
    # "walk" and "groom" out of the mode vocabulary entirely, because mode asks
    # about hunger before it asks about speed.
    rise = coord_const("HUNGER_RISE")
    to_full = (1.0 - 0.2) / rise / 3600.0
    check("hunger takes hours to build, not minutes",
          to_full > 4.0, f"{to_full:.1f} h awake to go from its default to full")

    # The regression that actually bit: with hunger latched high, an awake fly
    # can only ever forage, because mode asks about hunger before speed. Drive
    # the selector from both sides and see that hunger still decides.
    def mode_at(hunger):
        b = circ.FlyBrain()
        b.settle(time_of_day=0.25)            # 06:00, the morning peak
        b._quiet_for = 0.0
        seen = set()
        for _ in range(40):
            b.hunger = hunger                 # hold it, the coordinator owns drift
            out = b.step(circ.Senses(time_of_day=0.25), sub_steps=20)
            seen.add(out["mode"])
        return seen

    hungry, fed = mode_at(0.9), mode_at(0.1)
    check("a hungry fly forages",
          "forage" in hungry, f"modes seen at hunger 0.9: {sorted(hungry)}")
    check("and a fed one does not -- walk and groom are live, not dead branches",
          "forage" not in fed and bool(fed & {"walk", "groom"}),
          f"modes seen at hunger 0.1: {sorted(fed)}")

    print("\n14b. Meals, not a timetable, bring hunger down")
    # The previous fix let sleep discharge hunger at rates balanced for a fly
    # awake three hours in eight. The live Swarm flies were awake two in three,
    # and a week later every one was pinned again. Run the coordinator's own
    # meal code through a week at the waking share the live flies actually
    # had, with the sleep-discharge rule beside it as the control.
    from types import SimpleNamespace as _NS
    coord_src = (ROOT / "custom_components" / "fly_house" / "coordinator.py").read_text()
    meal_src = coord_src[coord_src.index("    def _eat_or_starve"):
                         coord_src.index("    # ---------------------------------------------------------------- action")]
    clock = {"t": 0.0}
    ns = {"np": np, "Any": object,
          "dt_util": _NS(utcnow=lambda: _NS(timestamp=lambda: clock["t"])),
          **{k: coord_const(k) for k in ("HUNGER_RISE", "HUNGER_ASLEEP", "MEAL_RATE",
                                          "SATED", "MEAL_RESUME_SECONDS")}}
    exec(compile("class _C:\n" + meal_src, "coordinator", "exec"), ns)

    def fresh_fly():
        f = ns["_C"].__new__(ns["_C"])
        f.brain = _NS(hunger=0.2)
        f._tick_interval = 2
        f._eating, f._meal_at, f._meal_ended_at = False, None, 0.0
        f._meals, f._last_meal_at, f._pending_reward = 0, None, 0.0
        f._sugar, f._sugar_until = 0.0, 0.0
        f._under = None
        f._entity_under_fly = lambda: f._under
        return f

    def week(awake_share, rule):
        f = fresh_fly()
        old_fall = 1.3e-5                        # the rule being replaced, as the control
        foraging_for, pinned, awake, forage, rewards, eating = 0, 0, 0, 0, 0, 0
        for tick in range(7 * 43200):
            clock["t"] = tick * 2.0
            asleep = (tick % 43200) / 43200 >= awake_share
            mode = "sleep" if asleep else ("forage" if f.brain.hunger > 0.5 else "walk")
            foraging_for = foraging_for + 1 if mode == "forage" else 0
            # A forager reaches something within a minute and stays on it; a
            # walker is somewhere else.
            f._under = "light.a" if foraging_for > 30 or f._eating else None
            if rule == "meals":
                f._pending_reward = 0.0
                f._eat_or_starve({"mode": mode})
                rewards += f._pending_reward > 0
                eating += f._eating
            else:
                f.brain.hunger = min(1.0, max(0.0, f.brain.hunger + 2 * (
                    -old_fall if asleep else rise)))
            if not asleep:
                awake += 1
                forage += mode == "forage"
            pinned += f.brain.hunger >= 0.99
        return pinned / (7 * 43200), forage / max(awake, 1), f._meals, (rewards, eating)

    old_pin, old_forage, _, _ = week(0.65, "sleep")
    new_pin, new_forage, meals, rewards = week(0.65, "meals")
    check("at the live flies' real waking share, the old rule pins and meals do not",
          old_pin > 0.3 and new_pin == 0.0,
          f"time at 99%+ hunger over a week: {old_pin:.0%} sleep-discharged, {new_pin:.0%} with meals")
    check("so a fed fly spends most of its waking day doing something other than forage",
          old_forage > 0.9 and new_forage < 0.5,
          f"foraging {old_forage:.1%} of waking time before, {new_forage:.1%} now")
    q_pin, q_forage, _, _ = week(0.375, "meals")
    check("and it does not depend on how much the house lets it sleep",
          q_pin == 0.0 and q_forage < 0.5,
          f"at three hours in eight awake: {q_pin:.0%} pinned, foraging {q_forage:.1%}")
    sugar_ticks, eating_ticks = rewards
    check("sugar is a reward for as long as the fly is eating, and only then",
          meals > 7 and sugar_ticks == eating_ticks > 0,
          f"{meals} meals in a week; sugar on {sugar_ticks} ticks, eating on {eating_ticks}")

    f = fresh_fly()
    f.brain.hunger, f._under = 0.9, "light.a"
    for tick in range(400):
        clock["t"] = 1e6 + tick * 2.0
        f._eat_or_starve({"mode": "forage" if f.brain.hunger > 0.5 else "walk"})
    check("a meal runs to satiety, not just under the line",
          f.brain.hunger <= coord_const("SATED") + 0.02 and not f._eating,
          f"left the food at {f.brain.hunger:.2f}, forage line 0.5, sated "
          f"{coord_const('SATED')}")
    f = fresh_fly()
    f.brain.hunger, f._under = 0.9, "light.a"
    f._eat_or_starve({"mode": "forage"})
    f._under = None
    f._eat_or_starve({"mode": "forage"})
    check("and leaving the food ends it",
          not f._eating, "walked off mid-meal; eating is now off")
    f = fresh_fly()
    f.brain.hunger = 0.5
    for _ in range(100):
        f._eat_or_starve({"mode": "sleep"})
    slept = f.brain.hunger - 0.5
    check("a sleeping fly burns less, but sleep does not feed it",
          0.0 < slept < 100 * 2 * rise,
          f"+{slept:.5f} over 200 s asleep against +{200 * rise:.5f} awake")
    # The whole-house fly could not eat because it had nowhere to land: no
    # outputs meant no notional room. It now walks among what it watches.
    layout_src = coord_src[coord_src.index("    def _effective_layout"):
                           coord_src.index("    def _landmarks")]
    lns = {"math": math, "Any": object, "NOTIONAL_PLACES": coord_const_int("NOTIONAL_PLACES")}
    exec(compile("class _C:\n" + layout_src + "\n", "coordinator", "exec"), lns)
    watcher = lns["_C"].__new__(lns["_C"])
    watcher._layout, watcher._viewport, watcher.output_entities = [], (1920.0, 1080.0), []
    watcher._watched_cache = [f"sensor.thing_{i:03d}" for i in range(101)]
    grid = lns["_C"]._effective_layout(watcher)
    check("a fly that may touch nothing still has somewhere to land",
          0 < len(grid) <= 9 and all(c["entity"] in watcher._watched_cache for c in grid),
          f"{len(grid)} places drawn from 101 watched entities")

    print("\n14c. A fly that is kept up sleeps anyway")
    # The clock was the only reason to sleep, so a fly whose clock a busy house
    # held up never did: The Watcher, smelling 101 entities, did not sleep once
    # in a week. Replay arousal shaped like its real day (never under 0.50, a
    # night floor near 0.55) and like a quiet fly's, through the brain's own
    # bout and pressure code, with the pressure gain zeroed as the control.
    def replay_sleep(trace, gain=None, days=5):
        b = circ.FlyBrain.__new__(circ.FlyBrain)
        b._quiet_for, b.sleep_pressure = 0.0, 0.0
        saved = circ.SLEEP_PRESSURE_GAIN
        if gain is not None:
            circ.SLEEP_PRESSURE_GAIN = gain
        try:
            slept, bouts, was = 0, 0, False
            for d in range(days):
                for x in trace:
                    b.arousal = x
                    asleep = circ.FlyBrain._sleep_bout(b, 60.0)
                    circ.FlyBrain._carry_pressure(b, asleep, 60.0)
                    if d == days - 1:
                        slept += asleep
                        bouts += asleep and not was
                    was = asleep
        finally:
            circ.SLEEP_PRESSURE_GAIN = saved
        return slept / len(trace), bouts

    minutes = np.arange(1440) / 60.0
    rng = np.random.default_rng(3)
    busy = 0.72 + 0.17 * np.cos((minutes - 11.0) / 24 * 2 * math.pi) + rng.normal(0, 0.03, 1440)
    quiet = 0.45 + 0.45 * np.cos((minutes - 13.0) / 24 * 2 * math.pi) + rng.normal(0, 0.03, 1440)
    busy, quiet = np.clip(busy, 0.5, 1.0), np.clip(quiet, 0.0, 1.0)
    never, _ = replay_sleep(busy, gain=0.0)
    kept_up, kept_bouts = replay_sleep(busy)
    q_before, _ = replay_sleep(quiet, gain=0.0)
    q_after, _ = replay_sleep(quiet)
    check("a fly a busy house holds up still sleeps, in broken bouts",
          never == 0.0 and kept_up > 0.05 and kept_bouts >= 2,
          f"{never:.0%} asleep without pressure, {kept_up:.0%} with, in {kept_bouts} bouts")
    check("while a quiet fly's sleep barely moves",
          abs(q_after - q_before) < 0.12,
          f"{q_before:.0%} -> {q_after:.0%} of the day asleep")
    b = circ.FlyBrain.__new__(circ.FlyBrain)
    b.sleep_pressure = 0.0
    for _ in range(18 * 60):
        circ.FlyBrain._carry_pressure(b, False, 60.0)
    up = b.sleep_pressure
    for _ in range(4 * 60):
        circ.FlyBrain._carry_pressure(b, True, 60.0)
    check("pressure is slow to build and quick to clear",
          0.5 < up <= 1.0 and b.sleep_pressure < up * 0.6,
          f"{up:.2f} after a day up, {b.sleep_pressure:.2f} after four hours down")

    print("\n14d. The house does not startle a sleeping fly; a swat does")
    # Every walk past the demo radar fired one tick of escape in a sleeping
    # fly: the awake sensor flicked on for two seconds and off again 720 times
    # a day, and the escape drive kicked a sleeping body across the room.
    def startled(asleep):
        b = circ.FlyBrain()
        b.settle(time_of_day=0.375)
        b._quiet_for = circ.SLEEP_BOUT_SECONDS if asleep else 0.0
        modes, peak = set(), 0.0
        for _ in range(6):
            out = b.step(circ.Senses(time_of_day=0.375, looming=1.25), sub_steps=20)
            if not asleep:
                b._quiet_for = 0.0
            modes.add(out["mode"])
            peak = max(peak, out["escape"])
        return modes, peak

    awake_modes, awake_peak = startled(False)
    asleep_modes, asleep_peak = startled(True)
    check("an approach that makes a waking fly bolt",
          "escape" in awake_modes, f"modes {sorted(awake_modes)}, escape {awake_peak:.3f}")
    check("leaves a sleeping one asleep, and where it was",
          asleep_modes == {"sleep"} and asleep_peak < 0.05,
          f"modes {sorted(asleep_modes)}, escape {asleep_peak:.3f}")
    loom_src = coord_src[coord_src.index("    def loom"):coord_src.index("    def see")]
    check("but swatting it ends the bout first",
          "self.brain._quiet_for = 0.0" in loom_src
          and loom_src.index("_quiet_for") < loom_src.index("_pending_loom ="),
          "the loom service wakes it, then the looming arrives")

    print("\n15. The notification blueprint reads what the fly actually reports")
    # The blueprint is where most people will meet the alert, and it reads the
    # sensor's attributes by name inside templates, where a renamed key is not
    # an error, only an empty line in a notification nobody can explain. So
    # the names it reads are compared with the dicts the coordinator builds,
    # found by parsing the code rather than searching its text.
    import ast as _ast

    class _BlueprintLoader(_yaml.SafeLoader):
        pass
    _BlueprintLoader.add_constructor(
        "!input", lambda loader, node: {"!input": loader.construct_scalar(node)})
    bp_path = ROOT / "blueprints" / "automation" / "housefly" / "unusual_notify.yaml"
    bp_src = bp_path.read_text()
    bp = _yaml.load(bp_src, Loader=_BlueprintLoader)

    tree = _ast.parse(coord_src)

    def dict_keys(node):
        return {k.value for k in node.keys if isinstance(k, _ast.Constant)}

    report_keys, item_keys = set(), {}
    for node in _ast.walk(tree):
        if (isinstance(node, _ast.Assign) and isinstance(node.value, _ast.Dict)
                and any(isinstance(t, _ast.Name) and t.id == "report"
                        for t in node.targets)):
            report_keys |= dict_keys(node.value)
        if isinstance(node, _ast.FunctionDef) and node.name in ("_suspects",
                                                                 "_recently_changed"):
            for call in _ast.walk(node):
                if (isinstance(call, _ast.Call) and getattr(call.func, "attr", "") == "append"
                        and call.args and isinstance(call.args[0], _ast.Dict)):
                    item_keys[node.name] = dict_keys(call.args[0])
    bs_src = (ROOT / "custom_components" / "fly_house" / "binary_sensor.py").read_text()
    bs_tree = _ast.parse(bs_src)
    for node in _ast.walk(bs_tree):
        if isinstance(node, _ast.FunctionDef) and node.name == "extra_state_attributes":
            for d in _ast.walk(node):
                if isinstance(d, _ast.Dict):
                    report_keys |= dict_keys(d)

    import re as _re
    read = (set(_re.findall(r"\b(?:report|a)\.(\w+)", bp_src)) - {"get"}) | set(
        _re.findall(r"\ba\.get\('(\w+)'", bp_src))
    lists = {"recently_changed": "_recently_changed", "suspects": "_suspects"}
    item_read = {
        name: set(_re.findall(r"\bs\.(\w+)", body))
        for name, body in _re.findall(
            r"for s in a\.(\w+)\[:\d+\] -?%}(.*?){%-? endfor", bp_src, _re.S)}
    check("the blueprint parses, and listens only to this integration's alert",
          bp["blueprint"]["domain"] == "automation"
          and bp["blueprint"]["input"]["flies"]["selector"]["entity"]["filter"][0]
          == {"integration": "fly_house", "domain": "binary_sensor",
              "device_class": "problem"}
          and "BinarySensorDeviceClass.PROBLEM" in bs_src,
          f"{len(bp['blueprint']['input'])} inputs")
    check("every attribute it reads is one the sensor reports",
          bool(read) and read <= report_keys,
          f"reads {sorted(read)}; missing {sorted(read - report_keys) or 'none'}")
    check("and so is every field of the suspects and the recent changes",
          set(item_read) == set(lists)
          and all(item_read[k] and item_read[k] <= item_keys.get(fn, set())
                  for k, fn in lists.items()),
          ", ".join(f"{k}: {sorted(v)}" for k, v in item_read.items()))

    print("\n16. The smell reaches the code, and the alert hears the house")
    # Planted anomalies on the Swarm were missed six times in seven. Traced
    # back, the antennal lobe was bistable: its measured PN->PN synapses held
    # about 40 PNs up with nothing arriving, so a running fly's Kenyon code
    # hashed the first smell it ever had rather than the house it was in.
    def lobe(gain):
        saved = dict(circ.CIRCUIT_GAIN)
        circ.CIRCUIT_GAIN["olfactory"] = gain
        try:
            b = circ.FlyBrain()
        finally:
            circ.CIRCUIT_GAIN.clear(); circ.CIRCUIT_GAIN.update(saved)
        b.settle(time_of_day=0.5)
        return b

    lr = np.random.default_rng(5)
    nch = circ.FlyBrain().n_odour_channels
    smell_a = np.clip(lr.random(nch) * (lr.random(nch) < 0.4), 0, 1.5).astype(np.float32)
    smell_b = np.clip(lr.random(nch) * (lr.random(nch) < 0.4), 0, 1.5).astype(np.float32)
    nothing = np.zeros(nch, np.float32)

    def expose(b, od, ticks):
        for _ in range(ticks):
            b.step(circ.Senses(time_of_day=0.5, light=0.5, odour=od), 40)
        return b._kc_code() > 0

    def latched(b):
        expose(b, nothing, 5); expose(b, smell_a, 12); expose(b, nothing, 12)
        return int((b.rate[b.i_pn][:nch] > 0.5).sum())

    old_lobe, new_lobe = latched(lobe(1.0)), latched(lobe(circ.CIRCUIT_GAIN["olfactory"]))
    check("the antennal lobe lets go when the smell does",
          new_lobe == 0 and old_lobe > 20,
          f"PNs still above 0.5 a minute after: {new_lobe} (at the old gain, {old_lobe})")
    jac = lambda x, y: float((x & y).sum()) / max(1, int((x | y).sum()))
    fly16 = circ.FlyBrain(); fly16.settle(time_of_day=0.5)
    code_a = expose(fly16, smell_a, 12); code_b = expose(fly16, smell_b, 12)
    code_a2 = expose(fly16, smell_a, 12)
    check("so the same smell makes the same code a minute later, and another smell another",
          jac(code_a, code_a2) >= 0.8 and jac(code_a, code_b) <= 0.2,
          f"same {jac(code_a, code_a2):.2f}, different {jac(code_a, code_b):.2f}")

    kc_targets = np.zeros(len(fly16.i_pn), int)
    to_kc = np.isin(fly16.data.post, fly16.i_kc)
    for pre in fly16.data.pre[to_kc & np.isin(fly16.data.pre, fly16.i_pn)]:
        kc_targets[np.searchsorted(fly16.i_pn, pre)] += 1
    usable16 = fly16.odour_channels
    check("every channel an entity can land on reaches a Kenyon cell",
          all(kc_targets[i] > 0 for i in usable16)
          and len(usable16) == int((kc_targets[:nch] > 0).sum()),
          f"{len(usable16)} of {nch}; the {nch - len(usable16)} that reach none are left out")

    # A house of n entities, encoded the way the coordinator does it, learned
    # for ten minutes; then something that has never happened happens. The
    # alert averages novelty over two minutes, so that is what is measured.
    def planted(n_entities, event, seed):
        r = np.random.default_rng(seed)
        b = circ.FlyBrain(); b.settle(time_of_day=0.5)
        ents = [("b", f"switch.s{seed}e{i}", float(r.random() < 0.25)) if i % 3 == 0
                else ("n", f"sensor.s{seed}e{i}", float(r.uniform(0.2, 0.8)))
                for i in range(n_entities)]

        def smell(extra):
            v = np.zeros(b.n_odour_channels, np.float32)
            for kind, eid, base in ents:
                jitter = r.normal(0, 0.03) if kind == "n" else 0.0
                v[channel_of(eid, b.odour_channels)] += float(np.clip(base + jitter, 0, 1))
            for eid in extra:
                v[channel_of(eid, b.odour_channels)] += 1.0
            return np.clip(v, 0, 1.5)

        for _ in range(300):
            b.step(circ.Senses(time_of_day=0.5, light=0.5, odour=smell([])), 40)
        trace = []
        for _ in range(60):
            b.step(circ.Senses(time_of_day=0.5, light=0.5, odour=smell(event)), 40)
            trace.append(b.novelty)
        return float(np.mean(trace))

    line = coord_const("NOVELTY_UNUSUAL")
    four = [f"light.l1{k}" for k in range(4)]
    small_four, house_four = planted(6, four, 1), planted(113, four, 1)
    check("four things changing at once are heard by a small fly and a whole-house one",
          small_four >= line and house_four >= line,
          f"two-minute average {small_four:.3f} with 6 watched, {house_four:.3f} with 113")
    house_one = planted(113, ["switch.garage1"], 1)
    check("known limitation: a whole-house fly does not hear one switch",
          house_one < line,
          f"{house_one:.3f} against a line of {line}: a locality-sensitive hash calls "
          f"one change among a hundred the same house, which is what it is for")
    # Which one depends on the projection neuron its channel lands on, not on
    # how many Kenyon cells that reaches: driven at full strength, the PNs of
    # the usable channels answer anywhere from 0.02 to about 0.5 (median 0.34,
    # a quarter under 0.2), because some are held down by inhibition. The first
    # guess here was Kenyon fan-out, and it was wrong: a channel reaching 255
    # cells was missed while one reaching 93 was heard.
    def own_response(ch):
        b = circ.FlyBrain(); b.settle(time_of_day=0.5)
        drive = np.zeros(b.n_odour_channels, np.float32); drive[ch] = 1.0
        for _ in range(3):
            b.step(circ.Senses(time_of_day=0.5, light=0.5, odour=drive), 20)
        return float(b.rate[b.i_pn][ch])

    loud, quiet = planted(6, ["switch.garage1"], 1), planted(6, ["switch.garage3"], 3)
    pn_loud = own_response(channel_of("switch.garage1", usable16))
    pn_quiet = own_response(channel_of("switch.garage3", usable16))
    check("known limitation: in a small fly one device is heard or not by its PN",
          loud >= line > quiet and pn_loud > 2 * pn_quiet,
          f"{loud:.3f} where its PN answers {pn_loud:.2f}, {quiet:.3f} where it answers {pn_quiet:.2f}")

    print("\n16b. Yesterday is not news today")
    # With the lobe hearing the house again (2.22.0), the Swarm's day and night
    # flies raised the alert at the same two hours of their own day, every day,
    # about nothing: a memory of about four and a half hours made anything that
    # happens once a day news again -- the fly's own clock included. Two days of
    # a house where nothing happens, thirty times fast (a tick is a minute) with
    # habituation scaled to match, run with the old memory as the control.
    def two_days(memory_hours, plant):
        speed = 30
        saved = (circ.NOVELTY_RECOVERY, circ.NOVELTY_DEPRESSION)
        circ.NOVELTY_RECOVERY = 1 - (1 - 2.0 / (memory_hours * 3600.0)) ** speed
        circ.NOVELTY_DEPRESSION = 1 - (1 - saved[1]) ** speed
        try:
            r = np.random.default_rng(11)
            b = circ.FlyBrain(); b.settle(time_of_day=0.0)
            home = np.zeros(b.n_odour_channels, np.float32)
            home[r.choice(np.asarray(b.odour_channels), 12, replace=False)] = r.uniform(0.3, 1.0, 12)
            never = [channel_of(f"switch.never{k}", b.odour_channels) for k in range(4)]
            per_day, window = int(86400 / (2.0 * speed)), max(1, int(120 / (2.0 * speed)))
            trace = []
            for t in range(2 * per_day):
                hour = (t % per_day) / per_day * 24
                smell = home + r.normal(0, 0.02, home.shape).astype(np.float32) * (home > 0)
                if plant and t >= per_day and 14.0 <= hour < 14.33:
                    smell[never] += 1.0
                trace.append(b.step(circ.Senses(time_of_day=hour / 24, light=0.5,
                                                odour=np.clip(smell, 0, 1.5)), 20)["novelty"])
        finally:
            circ.NOVELTY_RECOVERY, circ.NOVELTY_DEPRESSION = saved
        trace = np.asarray(trace)
        avg = np.array([trace[max(0, i - window + 1):i + 1].mean() for i in range(len(trace))])
        hours = (np.arange(len(trace)) % per_day) / per_day * 24
        above = avg >= coord_const("NOVELTY_UNUSUAL")
        rising = above & ~np.r_[False, above[:-1]]
        day2 = np.arange(len(trace)) >= per_day
        planted = day2 & (hours >= 14.0) & (hours < 14.5)
        false_at = sorted({round(float(h), 1) for h in hours[rising & day2 & ~planted]})
        return false_at, float(avg[planted].max()) if planted.any() else 0.0

    old_false, _ = two_days(4.6, plant=False)
    new_false, heard = two_days(circ.NOVELTY_MEMORY_HOURS, plant=True)
    check("a house where nothing happens is not news at the same hours every day",
          old_false and not new_false,
          f"day 2 alerts with the old 4.6 h memory at {old_false} h; with "
          f"{circ.NOVELTY_MEMORY_HOURS:g} h, {new_false or 'none'}")
    check("and something that has never happened is still heard the day after",
          heard >= coord_const("NOVELTY_UNUSUAL"),
          f"four new switches at 14:00 on day 2: two-minute average {heard:.3f}")

    print("\n17. Nothing a browser or a dashboard says becomes markup")
    # Found in review for the Marketplace (hacs/default#14979): the house card
    # wrote its title and the fly's goal into innerHTML, and the goal is an
    # entity named in a layout any logged-in browser can send, so markup in it
    # ran in every browser showing the card. Two guards, each tested here: the
    # server drops a layout entity that is not an entity id, and no card
    # assigns innerHTML from anything but a literal of its own constants.
    import re as _re
    ws_src = (ROOT / "custom_components" / "fly_house" / "websocket_api.py").read_text()
    e_start = ws_src.index("def _entity_or_none")
    e_end = ws_src.index("@websocket_api.websocket_command", e_start)
    # Home Assistant's own entity id pattern (homeassistant.core), so the stub
    # agrees with what the real valid_entity_id accepts.
    ha_entity = _re.compile(r"^(?!.+__)(?!_)[\da-z_]+(?<!_)\.(?!_)[\da-z_]+(?<!_)$")
    ens = {"Any": object, "valid_entity_id": lambda v: bool(ha_entity.match(v))}
    exec(compile("from __future__ import annotations\n" + ws_src[e_start:e_end],
                 "websocket_api", "exec"), ens)
    keep = ens["_entity_or_none"]
    attack = 'light.x"><img src=x onerror=alert(1)>'
    check("a layout entity carrying markup is dropped by the server",
          keep(attack) is None and keep("<b>hi</b>") is None and keep(5) is None,
          "it would otherwise become the fly's goal, published to every dashboard")
    check("while a real entity, or none, comes through unchanged",
          keep("light.kitchen") == "light.kitchen" and keep(None) is None,
          "one odd card costs that card, not the layout")
    check("and the layout command actually uses it",
          'vol.Required("entity"): _entity_or_none' in ws_src,
          "a validator nothing calls is a comment")

    # Every innerHTML assignment in the cards: its right-hand side must be a
    # template or string literal, and nothing interpolated into it may reach
    # for the card's config, Home Assistant, or a state.
    dynamic = _re.compile(r"\bthis\b|hass|config|state|attributes|goal|entity|name")
    offenders = []
    for js in sorted((ROOT / "custom_components" / "fly_house" / "www").glob("*.js")):
        src = js.read_text()
        for m in _re.finditer(r"innerHTML\s*=\s*", src):
            rhs = src[m.end():]
            line = src.count("\n", 0, m.start()) + 1
            if rhs[:1] == "`":
                body = rhs[1:rhs.index("`", 1)]
                bad = [x for x in _re.findall(r"\$\{([^}]*)\}", body) if dynamic.search(x)]
                if bad:
                    offenders.append(f"{js.name}:{line} interpolates {bad}")
            elif rhs[:1] in "'\"" or rhs.lstrip().startswith(("out.selfMotion",)):
                continue      # a literal, or a choice between two literals
            else:
                offenders.append(f"{js.name}:{line} assigns {rhs.split(';')[0][:40]!r}")
    check("and no card writes anything but its own literals into innerHTML",
          not offenders, "; ".join(offenders) or "titles, goals and group names go in as text")

    # The reviewer's other point: the house card was loaded in every browser on
    # every install, and it is drawn for the demo house. It is still served, so
    # the demo can load it, but HouseFly does not load it for everybody.
    init_src = (ROOT / "custom_components" / "fly_house" / "__init__.py").read_text()
    c_start = init_src.index("CARDS = (")
    cards_ns: dict = {}
    exec(init_src[c_start:init_src.index(")", c_start) + 1], cards_ns)
    www = ROOT / "custom_components" / "fly_house" / "www"
    check("the house card is not loaded on an ordinary install",
          "housefly-house-card.js" not in cards_ns["CARDS"]
          and all((www / c).exists() for c in cards_ns["CARDS"]),
          f"loaded: {', '.join(cards_ns['CARDS'])}")
    demo_cards = (ROOT / "testbed" / "demo" / "demo_cards.yaml").read_text()
    check("but it is still served, and the demo package loads it from there",
          (www / "housefly-house-card.js").exists()
          and "- /fly_house/housefly-house-card.js" in demo_cards,
          "a demo house opts in; nobody else runs it")

    print("\n18. The lights prank changes something a fly can smell")
    # "Every light on" was planted five times on the Swarm and heard none, and
    # it never changed anything: a fly only ever turns a light on or dims it,
    # nothing else there turns one off, so all four were on for weeks. The
    # three facts that made it a no-op, and the prank that replaces it.
    bright = numeric(_NS(state="on", attributes={"brightness": 255}), None, "light.k")
    dim = numeric(_NS(state="on", attributes={"brightness": 13}), None, "light.k")
    dark = numeric(_NS(state="off", attributes={}), None, "light.k")
    check("a fly smells a light as on or off, not by its brightness",
          bright.value == dim.value == 1.0 and dark.value == 0.0,
          f"full {bright.value}, 5% {dim.value}, off {dark.value}")
    light_services = {safety.describe_action("light.k", v)["service"]
                      for v in (0.0, 0.01, 0.5, 1.0)}
    check("and a fly can only ever turn a light on, never off",
          light_services == {"light.turn_on"},
          f"motor values 0..1 give {sorted(light_services)}: a lamp is nudged, a room is not blacked out")
    pranks = _yaml.safe_load((ROOT / "testbed" / "demo" / "demo_pranks.yaml").read_text())
    prank = next(a for a in pranks["automation"] if a["id"] == "housefly_prank")
    choose = next(step["choose"] for step in prank["actions"] if "choose" in step)
    lights_branch = next(c["sequence"] for c in choose if "'lights'" in str(c["conditions"]))

    def _prank_actions(steps):
        for st in steps:
            if "action" in st:
                yield st["action"]
            for key in ("then", "else", "sequence"):
                if key in st:
                    yield from _prank_actions(st[key])
    prank_acts = set(_prank_actions(lights_branch))
    check("so the lights prank flips them, turning lit ones off, and puts them back",
          {"scene.create", "light.turn_off", "light.turn_on", "scene.turn_on"} <= prank_acts,
          f"lights prank calls {sorted(prank_acts)}")

    ok = all(_results)
    print(f"\n{sum(_results)}/{len(_results)} checks passed\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
