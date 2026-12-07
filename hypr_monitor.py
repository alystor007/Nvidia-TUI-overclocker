#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 alystor007
"""
hypr_monitor — Hyprland display state for the TUI.

Requires Hyprland 0.56+ (Lua config). Reads `hyprctl monitors -j` and
applies display changes live via `hyprctl eval 'hl.monitor({...})'` —
the old `hyprctl keyword monitor` was removed with the hyprlang parser.
Persisted state is a generated Lua module the user requires from
hyprland.lua once:

    require("hypr.monitors-gpu-tui")  ->  ~/.config/hypr/monitors-gpu-tui.lua

Every apply is verified by reading the live state back: hyprctl exits 0
even when it rejects a request, and eval answers "ok" even for outputs
that do not exist — neither is proof of anything.

Everything is stdlib only: json, os, re, shutil, subprocess, time.
"""

import json
import os
import re
import shutil
import subprocess
import time

# Under sudo, $HOME is /root — use the invoking user's home (SUDO_HOME)
# so the config path is the same with and without sudo.
_HOME = os.environ.get("SUDO_HOME") or os.path.expanduser("~")
HYPR_DIR = os.path.join(_HOME, ".config", "hypr")
# Generated Lua module — the user requires it from hyprland.lua once
# (require("hypr.monitors-gpu-tui")); the tool owns the file entirely and
# never touches the hand-maintained config.
DISPLAY_LUA = os.path.join(HYPR_DIR, "monitors-gpu-tui.lua")

COLOR_MODES = ("srgb", "wide", "hdr")
CM_VALUES = ("srgb", "wide", "hdr", "hdredid", "auto")

# VRR modes (the hl.monitor `vrr` field — the old `vrr, <N>` token took
# the same values): -1 = follow global, 0 = off, 1 = on, 2 = fullscreen
# only, 3 = fullscreen with video or game content type. The wizard
# offers 0..3; -1 exists in the API but is not exposed.
VRR_MODES = (0, 1, 2, 3)
VRR_LABELS = ("off", "on", "fullscreen only",
              "fullscreen with video or game content type")
VRR_SHORT = ("off", "on", "fs-only", "fs-video/game")


def _f(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _hz(r) -> str:
    """Refresh rate as the config wants it: 60.00 -> '60', 144.02 -> '144.02'."""
    r = _f(r)
    return str(int(r)) if r == int(r) else f"{r:g}"


def _scale(s) -> str:
    """Scale factor as the config wants it: 1.0 -> '1', 1.5 -> '1.5'."""
    s = _f(s, 1.0)
    return str(int(s)) if s == int(s) else f"{s:g}"


def hyprctl_available() -> bool:
    return shutil.which("hyprctl") is not None


def hyprland_ok() -> bool:
    """Hyprland >= 0.56 — the Lua-era hl.monitor/eval path is the only
    supported one (single-path decision, v1.3.0). Parsed from
    `hyprctl version` ('Hyprland 0.57.2 built from ...')."""
    r = hyprctl_raw("version")
    if r is None or r.returncode != 0:
        return False
    m = re.search(r"Hyprland (\d+)\.(\d+)", r.stdout or "")
    if not m:
        return False
    return (int(m.group(1)), int(m.group(2))) >= (0, 56)


def _caller_sig(uid: int) -> str:
    """HYPRLAND_INSTANCE_SIGNATURE from the caller's own process envs
    (/proc — readable as root, which is when this is needed)."""
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/status") as f:
                status = f.read()
        except OSError:
            continue
        for line in status.splitlines():
            if line.startswith("Uid:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1] == str(uid):
                    try:
                        with open(f"/proc/{pid}/environ") as e:
                            for tok in e.read().split("\0"):
                                if tok.startswith("HYPRLAND_INSTANCE_SIGNATURE="):
                                    return tok.split("=", 1)[1]
                    except OSError:
                        pass
                break
    return ""


def _hypr_env(xdg_base: str = "/run/user") -> dict:
    """Extra env for reaching the caller's Hyprland when the TUI runs as
    root (sudo).

    sudo's env_reset strips the session variables, so a root hyprctl
    cannot find Hyprland's socket and the Display section would vanish.
    Restore them from the caller's uid (SUDO_UID): XDG_RUNTIME_DIR is
    /run/user/<uid>; the instance signature is the name of the hypr
    socket dir, or, when several sessions exist, from the caller's
    process envs. {} when not running as root (env stays untouched)."""
    if os.geteuid() != 0:
        return {}
    uid = os.environ.get("SUDO_UID", "")
    if not uid.isdigit():
        # Direct root run (no sudo): fall back to the sole login session.
        try:
            cands = [d for d in os.listdir(xdg_base) if d.isdigit()]
        except OSError:
            return {}
        if len(cands) != 1:
            return {}
        uid = cands[0]
    xrt = os.path.join(xdg_base, uid)
    if not os.path.isdir(xrt):
        return {}
    env = {"XDG_RUNTIME_DIR": xrt}
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if not sig:
        hypr = os.path.join(xrt, "hypr")
        try:
            sigs = [d for d in os.listdir(hypr)
                    if os.path.exists(os.path.join(hypr, d, ".socket.sock"))
                    or os.path.exists(os.path.join(hypr, d, "agent.sock"))]
        except OSError:
            sigs = []
        if len(sigs) == 1:
            sig = sigs[0]
        elif len(sigs) > 1:
            # several live sessions — pick the caller's own (the one whose
            # signature matches the caller's envs), else none (never guess)
            want = _caller_sig(int(uid))
            sig = want if want in sigs else ""
    if sig:
        env["HYPRLAND_INSTANCE_SIGNATURE"] = sig
    return env


def hyprctl_raw(*args, timeout=5) -> subprocess.CompletedProcess | None:
    # _hypr_env() restores the caller's Hyprland session vars when the
    # TUI runs under sudo (empty dict otherwise — env stays as-is).
    env = {**os.environ, **_hypr_env()}
    try:
        return subprocess.run(["hyprctl", *args], capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return None


def _parse_mode(m) -> dict:
    """One entry of a monitor's modes list."""
    return {
        "w": int(_f(m.get("width"))),
        "h": int(_f(m.get("height"))),
        "hz": _f(m.get("refresh_rate")),
        "vrr": bool(m.get("vrr", False)),
    }


_MODE_RE = re.compile(r"^(\d+)x(\d+)@([\d.]+)")


def _parse_avail(s) -> dict | None:
    """One `availableModes` string: '3440x1440@164.90Hz' -> mode dict.

    The string format carries no per-mode vrr flag, so the vrr key is
    omitted (unknown) rather than assumed off."""
    m = _MODE_RE.match(str(s or ""))
    if not m:
        return None
    return {"w": int(m.group(1)), "h": int(m.group(2)),
            "hz": _f(m.group(3))}


def parse_monitors(data) -> list:
    """`hyprctl monitors -j` payload -> clean per-monitor dicts.

    Hyprland changed field names between releases (max_refresh vs
    maxRefresh, refreshRate, vrr_enabled vs vrr, ...), so every read
    tolerates both spellings and unknown values. The mode table comes
    from the structured `modes` list when present, else from the
    `availableModes` string list; the active rate from `active_mode`
    or the top-level refresh-rate field.
    """
    mons = []
    if isinstance(data, dict):
        data = data.get("monitors", [])
    if not isinstance(data, list):
        return mons
    for m in data:
        if not isinstance(m, dict):
            continue
        name = m.get("name") or ""
        if not name:
            continue
        modes = []
        raw_modes = m.get("modes")
        if isinstance(raw_modes, list) and raw_modes:
            modes = [_parse_mode(x) for x in raw_modes if isinstance(x, dict)]
        if not modes:
            for s in (m.get("availableModes") or []):
                p = _parse_avail(s)
                if p:
                    modes.append(p)
        active = m.get("active_mode")
        if isinstance(active, dict):
            active = _parse_mode(active)
        else:
            hz = _f(m.get("refresh_rate"), _f(m.get("refreshRate")))
            if hz <= 0 and modes:
                hz = max(x["hz"] for x in modes)
            active = {"w": int(_f(m.get("width"))),
                      "h": int(_f(m.get("height"))),
                      "hz": hz,
                      "vrr": False}
        max_hz = _f(m.get("max_refresh"), _f(m.get("maxRefresh")))
        if max_hz <= 0 and modes:
            max_hz = max(x["hz"] for x in modes)
        enabled = m.get("enabled")
        if enabled is None:
            # enabled unless the monitor is explicitly disabled
            enabled = not m.get("disabled", False)
        _vs = m.get("vrr_supported")
        if _vs is None:
            _vs = m.get("vrr_enabled_supported")
        mons.append({
            "name": str(name),
            "make": str(m.get("make", "")),
            "model": str(m.get("model", "")),
            "active": active,
            "modes": modes,
            "max_hz": max_hz,
            "vrr": m.get("vrr", m.get("vrr_enabled", False)),
            # None when the field is absent (older hyprctl) — "unknown",
            # not "unsupported".
            "vrr_supported": bool(_vs) if _vs is not None else None,
            "eotf": str(m.get("eotf", m.get("cm", m.get("colorManagementPreset", ""))) or ""),
            "sdr_brightness": _f(m.get("sdr_brightness", m.get("sdrBrightness", 1.0)), 1.0),
            "sdr_saturation": _f(m.get("sdr_saturation", m.get("sdrSaturation", 1.0)), 1.0),
            "enabled": bool(enabled),
            "position": (int(_f(m.get("x"))), int(_f(m.get("y")))),
            # Live compositor scale — what the OS (on Omarchy, the monitor
            # panel) currently runs. Carried through so generated lines
            # latch onto it instead of stomping it with a hardcoded 1.
            "scale": _f(m.get("scale"), 1.0),
        })
    return mons


def get_monitors() -> list:
    """Query hyprctl. [] when hyprctl is missing or the output unparseable."""
    if not hyprctl_available():
        return []
    r = hyprctl_raw("monitors", "-j")
    if r is None or r.returncode != 0:
        return []
    try:
        return parse_monitors(json.loads(r.stdout))
    except (ValueError, TypeError):
        return []


def native_mode(m: dict) -> dict:
    """Highest-resolution mode; ties broken by refresh rate."""
    if not m.get("modes"):
        return m["active"]
    return max(m["modes"], key=lambda x: (x["w"], x["h"], x["hz"]))


def rates_at_native(m: dict) -> list:
    """Refresh rates available at the monitor's native resolution,
    highest first. Falls back to the active rate when the mode list is
    missing or has no native entry."""
    nat = native_mode(m)
    rates = sorted({round(x["hz"], 2) for x in m.get("modes", [])
                    if x["w"] == nat["w"] and x["h"] == nat["h"]}, reverse=True)
    if rates:
        return rates
    return [round(nat["hz"], 2)]


def vrr_available_at(m: dict, hz: float) -> bool | None:
    """True/False when the mode table says; None when unknown (no vrr
    flags in the mode list — old hyprctl or no VRR on the panel)."""
    nat = native_mode(m)
    for x in m.get("modes", []):
        if x["w"] == nat["w"] and x["h"] == nat["h"] and round(x["hz"], 2) == round(_f(hz), 2):
            if "vrr" in x:
                return bool(x["vrr"])
            return None
    return None


def vrr_supported(m: dict) -> bool | None:
    """True/False when hyprctl reports it; None when unknown (older
    hyprctl omits the flag, or the monitor JSON carries no
    vrr_supported — e.g. the availableModes-only shape)."""
    v = m.get("vrr_supported")
    if v is None:
        v = m.get("vrr_enabled_supported")
    if v is None:
        return None
    return bool(v)


def color_from_eotf(eotf: str) -> str:
    """Map a reported eotf/cm value onto the wizard's color modes.

    hyprctl reports eotf as SDR / PQ / HLG (PQ = HDR10), so PQ maps to
    hdr; cm-style values (wide, bt.2020, ...) map to wide; everything
    else to srgb.
    """
    e = (eotf or "").lower().replace(".", "")
    if "hdr" in e or e in ("pq", "hlg"):
        return "hdr"
    if "wide" in e or "bt2020" in e:
        return "wide"
    return "srgb"


def build_rule(m: dict, *, enabled: bool = True, hz: float | None = None,
               color: str = "srgb", vrr: int | None = 0,
               bitdepth: int = 10,
               sdr_brightness: float = 1.0, sdr_saturation: float = 1.0) -> dict:
    """An hl.monitor({...}) rule dict for one display (Hyprland 0.56+).

    vrr: -1 follow global, 0 off, 1 on, 2 fullscreen only, 3 fullscreen
    with video/game content type; None = omit. sdrbrightness/
    sdrsaturation are set only for HDR (no-ops otherwise). bitdepth (8
    or 10) is set for HDR and wide — both need the link negotiated at
    the chosen depth; `monitors -j` reports no bit-depth field
    (currentFormat encodes it; upstream issue #4971), so it is not
    auto-detected.

    A re-enabled monitor gets an explicit disabled = false: restating
    mode/position/scale alone leaves an output disabled.

    scale is the monitor's live compositor scale — what the OS (on
    Omarchy, the monitor panel) currently runs — carried from m['scale'],
    never hardcoded, so a saved rule never stomps a chosen scale.
    """
    rule = {"output": m["name"]}
    if not enabled:
        rule["disabled"] = True
        return rule
    rule["disabled"] = False
    nat = native_mode(m)
    h = _f(hz) if hz else nat["hz"]
    pos = m.get("position", (0, 0))
    rule["mode"] = f"{nat['w']}x{nat['h']}@{_hz(h)}"
    rule["position"] = f"{pos[0]}x{pos[1]}"
    rule["scale"] = _f(m.get("scale", 1.0), 1.0)
    if vrr is not None:
        rule["vrr"] = int(vrr)
    if color in CM_VALUES and color != "srgb":
        rule["cm"] = color
    if color in ("hdr", "wide"):
        # Both HDR and wide color space need the link negotiated at the
        # chosen depth (Hyprland warns on wide without 10-bit).
        bd = int(bitdepth)
        if bd in (8, 10):
            rule["bitdepth"] = bd
    if color == "hdr":
        b, s = round(float(sdr_brightness), 2), round(float(sdr_saturation), 2)
        if b != 1.0:
            rule["sdrbrightness"] = b
        if s != 1.0:
            rule["sdrsaturation"] = s
    return rule


def _lua_value(v) -> str:
    """One Lua literal for an eval expression: bools and numbers bare,
    strings single-quoted with backslash and quote escaped."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    s = str(v).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{s}'"


def rule_to_lua(rule: dict) -> str:
    """The `hl.monitor({...})` call string for `hyprctl eval`.

    Keys are emitted unquoted (all are valid Lua identifiers); insertion
    order is kept, so `output` stays first.
    """
    items = ", ".join(f"{k} = {_lua_value(v)}" for k, v in rule.items())
    return f"hl.monitor({{{items}}})"


def _live_raw() -> dict:
    """Raw `hyprctl monitors -j` payload keyed by output name ({} on any
    failure)."""
    if not hyprctl_available():
        return {}
    r = hyprctl_raw("monitors", "-j")
    if r is None or r.returncode != 0:
        return {}
    try:
        data = json.loads(r.stdout)
    except (ValueError, TypeError):
        return {}
    if isinstance(data, dict):
        data = data.get("monitors", [])
    if not isinstance(data, list):
        return {}
    return {str(m.get("name") or ""): m for m in data if isinstance(m, dict)}


def _verify_once(rule: dict, live) -> list:
    """Single-snapshot read-back comparison; [] = OK, else one message
    per mismatch.

    hyprctl exits 0 on rejected requests and eval says "ok" for outputs
    that do not exist, so the read-back is the only trustworthy success
    signal — a monitor missing from it is itself a failure. Checks the
    structural fields that round-trip reliably (presence, mode,
    position, scale, SDR values when set); cm/bitdepth/vrr have no
    reliable read-back field and are not verified. A disabled monitor
    may drop out of `monitors -j` entirely — absence passes a disable
    rule.
    """
    name = str(rule.get("output", ""))
    if rule.get("disabled") is True:
        if live is not None and not live.get("disabled", False):
            return ["still enabled after disable"]
        return []
    if live is None:
        return [f"output {name} not in read-back"]
    if live.get("disabled", False):
        return ["still disabled after enable"]
    problems = []
    mm = _MODE_RE.match(str(rule.get("mode", "")))
    if mm:
        a = live.get("active_mode") if isinstance(live.get("active_mode"), dict) else {}
        w = int(_f(a.get("width"), _f(live.get("width"))))
        h = int(_f(a.get("height"), _f(live.get("height"))))
        hz = _f(a.get("refresh_rate"), _f(a.get("refreshRate"),
                                         _f(live.get("refresh_rate"),
                                             _f(live.get("refreshRate")))))
        if (w, h) != (int(mm.group(1)), int(mm.group(2))) or \
                round(hz, 2) != round(_f(mm.group(3)), 2):
            problems.append(f"mode {w}x{h}@{hz:g} != {mm.group(0)}")
    pos = str(rule.get("position", ""))
    if "x" in pos:
        px, _, py = pos.partition("x")
        if (int(_f(live.get("x"))), int(_f(live.get("y")))) != (int(_f(px)), int(_f(py))):
            problems.append(f"position {live.get('x')}x{live.get('y')} != {pos}")
    if "scale" in rule and \
            round(_f(live.get("scale"), 1.0), 4) != round(_f(rule["scale"], 1.0), 4):
        problems.append(f"scale {live.get('scale')} != {rule['scale']}")
    for k, spellings in (("sdrbrightness", ("sdr_brightness", "sdrBrightness")),
                         ("sdrsaturation", ("sdr_saturation", "sdrSaturation"))):
        if k in rule:
            got = None
            for spelling in spellings:
                if spelling in live:
                    got = _f(live[spelling])
                    break
            if got is not None and round(got, 2) != round(_f(rule[k]), 2):
                problems.append(f"{k} {got} != {rule[k]}")
    return problems


def _verify_rule(rule: dict, grace_s: float = 3.0) -> list:
    """Read-back verification with a grace period.

    The compositor defers some fields — SDR values update asynchronously
    (observed on 0.57.2: the change lands a second or so after the eval)
    and a mode switch needs link retraining — so mismatches are re-
    queried every 0.25s until they resolve or grace_s expires. A first-
    snapshot match returns immediately; the wait is only paid by changes
    that are genuinely slow or genuinely failed.
    """
    name = str(rule.get("output", ""))
    deadline = time.monotonic() + grace_s
    problems = [f"output {name} not in read-back"]
    while True:
        problems = _verify_once(rule, _live_raw().get(name))
        if not problems or time.monotonic() >= deadline:
            return problems
        time.sleep(0.25)


def apply_rule(rule: dict) -> tuple[bool, str]:
    """Apply one hl.monitor rule live via `hyprctl eval`, verified.

    Runtime override — `hyprctl reload` reverts to the on-disk config;
    the generated Lua module (persist_file) is what survives a reload.
    Success means the read-back matches (polled within a short grace
    period — the compositor defers some fields), never the exit code or
    "ok".
    """
    expr = rule_to_lua(rule)
    r = hyprctl_raw("eval", expr)
    if r is None:
        return False, "hyprctl not available"
    out = (r.stderr or r.stdout).strip()
    if r.returncode != 0:
        return False, out or f"hyprctl rc={r.returncode}"
    problems = _verify_rule(rule)
    if problems:
        return False, "; ".join(problems) + (f" (eval said: {out})" if out else "")
    return True, out or "ok"


def persist_file(path: str, rules: list) -> bool:
    """Write the generated Lua module atomically (tmp + rename).

    `rules` are hl.monitor rule dicts; the file holds one call each.
    Wiring is the user's one-time job: require("hypr.monitors-gpu-tui")
    in hyprland.lua (the file's header comment says so).
    """
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        content = ("-- generated by nvidia-tui-overclocker — do not edit by hand;\n"
                   "-- re-generated every time the display wizard saves.\n"
                   "-- wire once from hyprland.lua:  require(\"hypr.monitors-gpu-tui\")\n\n")
        content += "\n".join(rule_to_lua(r) for r in rules) + "\n"
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(content)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def load_display_state() -> dict:
    """Last-saved per-monitor display options (wizard defaults)."""
    try:
        with open(os.path.join(HYPR_DIR, "gpu-tui-display.json")) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_display_state(state: dict) -> bool:
    path = os.path.join(HYPR_DIR, "gpu-tui-display.json")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(state, f, indent=2)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    # Probe: dump the parsed state (run this on the real machine first —
    # the sandbox has no hyprctl, so field names are verified here).
    if not hyprctl_available():
        print("hyprctl not available")
    else:
        print(json.dumps(get_monitors(), indent=2))
