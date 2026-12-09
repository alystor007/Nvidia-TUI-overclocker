#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 alystor007
"""hdr_toggle.py — the one-flip HDR toggle the bar button fires, and
the CLI half of the state the TUI's display-save hook shares with it.

    python3 hdr_toggle.py on | off | status

No sudo: hyprctl talks to the user's compositor session and the
generated module lives under ~/.config. Single monitor only — a second
output is a refusal, not a guess (the button has no monitor picker).

on:  capture the monitor's pre-HDR tool-owned fields into the shared
     snapshot (hypr_monitor.capture_display_fields — the same capture
     the TUI's save hook uses), apply cm=hdr + bitdepth=10 + the SDR
     values the TUI set (module first, then live, then 1.0), then
     persist the merged module and write the snapshot. A failed apply
     writes nothing — live first, config never outlives it.
off: restore the snapshot exactly — cm and bit depth as they were
     (10- or 8-bit, whatever preceded HDR), the module entry back to
     its pre-HDR shape (VRR carried) — then persist and drop the
     snapshot. Refuses when no snapshot exists: HDR was enabled
     outside both paths and there is no recorded pre-HDR state.

status prints the monitor's color mode — "srgb"/"wide"/"hdr" (exit 0),
or an error (exit 2). The bar widget probes live state through
gpu_stats.sh instead — this is for tests, the terminal, and anyone who
wants the truth on one line.
"""

import sys

try:
    import hypr_monitor   # stdlib-only Hyprland state, lives beside this file
except ImportError:
    hypr_monitor = None


def _monitor():
    """(mon, error) — the single monitor, or the refusal reason."""
    if hypr_monitor is None:
        return None, "hypr_monitor module not found beside hdr_toggle.py"
    if not hypr_monitor.hyprctl_available():
        return None, "hyprctl not available"
    if not hypr_monitor.hyprland_ok():
        return None, "Hyprland < 0.56 — the Lua-era hl.monitor path is unsupported"
    mons = hypr_monitor.get_monitors()
    if len(mons) != 1:
        return None, (f"{len(mons)} monitors — the HDR toggle is "
                      "single-monitor only")
    return mons[0], ""


def _color(mon) -> str:
    """The monitor's color mode: live first (eotf/cm as hyprctl
    reports it), the module's persisted cm when live says nothing —
    the same mapping the TUI seeds its Display section from."""
    raw = str(mon.get("eotf", "") or "")
    if raw:
        return hypr_monitor.color_from_eotf(raw)
    mod = hypr_monitor.parse_module(hypr_monitor.DISPLAY_LUA).get(mon["name"], {})
    cm = str(mod.get("cm", "") or "")
    return hypr_monitor.color_from_eotf(cm) if cm else "srgb"


def _persist(name: str, fields: dict) -> bool:
    """Merge fields into the module's entry for `name` — the entry's
    VRR and every other monitor carry forward untouched — and rewrite
    the generated file. Returns the persist result."""
    merged = hypr_monitor.parse_module(hypr_monitor.DISPLAY_LUA)
    entry = dict(merged.get(name, {}))
    for k in ("cm", "bitdepth", "sdrbrightness", "sdrsaturation"):
        entry.pop(k, None)
    entry.update({k: v for k, v in fields.items()
                  if k in hypr_monitor.TOOL_OWNED_FIELDS and k != "vrr"})
    merged[name] = entry
    rules = [{"output": n, **f} for n, f in merged.items() if f]
    return hypr_monitor.persist_file(hypr_monitor.DISPLAY_LUA, rules)


def _wiring_warn() -> str:
    if hypr_monitor.wiring_status() == "unwired":
        return "  [warn] module not wired — persistence inactive"
    return ""


def toggle_on(mon) -> tuple[bool, str]:
    name = mon["name"]
    if _color(mon) == "hdr":
        return False, f"{name}: already HDR"
    # Capture BEFORE the apply — live still shows the pre-HDR state.
    entry = hypr_monitor.capture_display_fields(name, mon)
    if "cm" not in entry:
        return False, (f"{name}: could not capture a pre-HDR state "
                       "(no module entry, no live color) — refusing to "
                       "enable HDR with no way back")
    # The SDR values are the ones the TUI set: the module's persisted
    # values first, then the live read-back, then the 1.0 default.
    mod = hypr_monitor.parse_module(hypr_monitor.DISPLAY_LUA).get(name, {})
    rule = {"output": name, "cm": "hdr", "bitdepth": 10,
            "sdrbrightness": round(float(mod.get(
                "sdrbrightness", mon.get("sdr_brightness", 1.0))), 2),
            "sdrsaturation": round(float(mod.get(
                "sdrsaturation", mon.get("sdr_saturation", 1.0))), 2)}
    ok, out = hypr_monitor.apply_rule(rule)
    if not ok:
        return False, f"{name}: apply failed — {out}"
    snap = hypr_monitor.read_snapshot()
    snap[name] = entry
    snap_ok = hypr_monitor.write_snapshot(snap)
    okp = _persist(name, rule)
    msg = (f"{name}: HDR on — was {entry.get('cm')}/"
           f"{entry.get('bitdepth')}-bit; snapshot saved for revert")
    if not okp:
        msg += "  [warn] config not saved — a reload would not restore HDR"
    else:
        msg += _wiring_warn()
    if not snap_ok:
        msg += "  [warn] snapshot not saved — HDR-off cannot revert"
    return True, msg


def toggle_off(mon) -> tuple[bool, str]:
    name = mon["name"]
    if _color(mon) != "hdr":
        return False, f"{name}: not in HDR — nothing to revert"
    snap = hypr_monitor.read_snapshot()
    entry = snap.get(name) or {}
    if not entry:
        return False, (f"{name}: no HDR snapshot — HDR was not enabled "
                       "through the toggle or a TUI save, so no "
                       "pre-HDR state is recorded")
    if "cm" not in entry:
        return False, f"{name}: snapshot incomplete (no color) — not restoring"
    if entry["cm"] == "hdr":
        return False, f"{name}: snapshot says HDR — refusing to restore HDR over HDR"
    # The restore rule follows the TUI's own field semantics: bit depth
    # travels with hdr/wide (never with srgb), and the SDR values only
    # mean something under hdr — which is refused above.
    rule = {"output": name, "cm": entry["cm"]}
    if entry["cm"] in ("hdr", "wide"):
        bd = entry.get("bitdepth")
        rule["bitdepth"] = int(bd) if bd in (8, 10) else 10
    ok, out = hypr_monitor.apply_rule(rule)
    if not ok:
        return False, f"{name}: apply failed — {out}"
    # Persist the SNAPSHOT entry, not the minimal rule: the module goes
    # back to its exact pre-HDR shape — SDR values the TUI had set
    # survive the cycle (they only travel in the module, and the rule
    # above carries just what the compositor needs to retrain). VRR
    # carries forward untouched; every other monitor is untouched.
    okp = _persist(name, entry)
    if okp:
        # The snapshot goes only once the module holds the restored
        # state — a failed persist keeps the revert path alive.
        snap.pop(name, None)
        hypr_monitor.write_snapshot(snap)
    msg = (f"{name}: HDR off — restored {rule['cm']}/"
           f"{rule.get('bitdepth', '-')}-bit from snapshot")
    if not okp:
        msg += ("  [warn] config not saved — snapshot kept; a reload "
                "would restore HDR")
    else:
        msg += _wiring_warn()
    return True, msg


def main(argv: list) -> int:
    if len(argv) != 2 or argv[1] not in ("on", "off", "status"):
        print("usage: hdr_toggle.py on|off|status")
        return 2
    if argv[1] == "status":
        mon, err = _monitor()
        if err:
            print(err)
            return 2
        print(_color(mon))
        return 0
    mon, err = _monitor()
    if err:
        print(f"[hdr] {err}")
        return 1
    ok, msg = toggle_on(mon) if argv[1] == "on" else toggle_off(mon)
    print(f"[hdr] {msg}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))