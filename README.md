# Nvidia TUI Overclocker

A lazydocker-style terminal UI for NVIDIA GPU overclocking, with live GPU
telemetry (bar meters), savable OC profiles, fan control, Hyprland display
control, and a themeable interface.

![Nvidia TUI Overclocker](nvidia-tui-overclocker.png)

## Files

| File | Purpose |
|------|---------|
| `gpu_tui.py` | The TUI (run this). Live stats, profile menu, Display section, themes, action log. |
| `apply_overclock.py` | Applies the selected OC profile (also usable standalone). |
| `reset_overclock.py` | Restores factory defaults: power limit, locked clocks, clock offsets. |
| `fan_control.py` | Reads/sets the GPU fan speed (drives the TUI's `f` key). |
| `rebar_check.py` | Checks whether Resizable BAR (ReBAR) is active; also shown in the TUI. |
| `hypr_monitor.py` | Hyprland display state — drives the Display section (stdlib only, no pynvml). |
| `omarchy-plugin/` | Omarchy bar widget companion — viewer-only mirror of GPU and OC state (see *Bar widget*). |

## Requirements

- Linux with an NVIDIA GPU and a recent driver (NVML)
- Python 3.10+
- NVML Python bindings — the only third-party dependency for the GPU/OC
  side. The scripts import `pynvml`; the PyPI package providing it is
  `nvidia-ml-py`.
  - **Arch / Omarchy** — pacman first: system-wide, no pip, no PEP 668
    flags:
    ```
    sudo pacman -S python-nvidia-ml-py
    ```
  - **Other distros** — pip or a venv:
    ```
    pip install -r requirements.txt
    ```
    (PEP 668 systems — Debian 12+, Ubuntu 23.04+ — refuse a bare
    `pip install`; use a venv or your distro's documented override.)
- Install where the consumer sees it: activating the OC and setting the
  fan run as the TUI's user, and activating needs root — so when the TUI
  runs under `sudo`, the module must be importable by root's python.
  A plain `pip install --user` as your regular user is *not* enough.
- The **Display** section needs Hyprland running (`hyprctl` on PATH). It is
  optional — without it the section stays hidden and everything else works.

## Usage

Run the TUI (applying OC and editing profiles need root):

```
sudo python3 gpu_tui.py
```

Without sudo the TUI runs in read-only mode: live stats, status, and profile
viewing work, but OC/profile actions are disabled.

Show the version:

```
python3 gpu_tui.py --version
```

Standalone:

```
sudo python3 apply_overclock.py              # apply the selected profile
sudo python3 apply_overclock.py <profile>    # apply a profile and select it
python3 apply_overclock.py --list            # list profiles ('*' = selected)
sudo python3 reset_overclock.py              # remove OC, restore factory defaults
python3 rebar_check.py                       # ReBAR status (0 active, 1 not, 2 no GPU)
```

## Keys

| Key | Action |
|-----|--------|
| `1` / `a` | Activate overclock (selected profile) |
| `2` / `d` | Deactivate overclock |
| `x` | Open the Profiles menu |
| `1-9` | Pick a profile (menu open) |
| `n` | Define + save a new profile (menu open) |
| `d` | Delete the picked profile (menu open) |
| `t` | Cycle color theme |
| `f` | Set fan speed (manual %, or `auto` to revert) — needs sudo |
| `e` | Edit the highlighted monitor (wizard) |
| `↑↓` | Move the monitor selection (Display section) |
| `←→` | Adjust the active field (wizard open) |
| `Enter` | Save wizard changes (wizard open) |
| `?` / `h` | Help overlay |
| `q` / `Esc` | Close menu / quit |

## Profiles

Profiles live in a single file, `~/.config/gpu-tui/profiles.json` — the same
file the OC scripts read:

```json
{
  "selected": "default",
  "default": {
    "power_w": 260,    "clock_min": 210,  "clock_max": 2730,
    "mem_off": 400,    "gfx_off": 200
  }
}
```

A theme file (`~/.config/gpu-tui/theme`) stores the last-used color theme.
While an OC is applied, the active profile name is written to
`/tmp/gpu_oc_active` (removed on reset) so other tools can detect the state.

## Bar widget (Omarchy shell)

A viewer companion for the TUI, written in QML for Quickshell — the plugin
system of the Omarchy shell (`omarchy-plugin/`). It never writes and never
escalates privileges: the TUI stays the only doer. It reads the same state
the Profiles section describes — `profiles.json` and `/tmp/gpu_oc_active` —
plus live `nvidia-smi` stats.

![GPU OC Status card](gpu-oc-card.png)

The bar label is icon-only: a chip when idle, a flame when an OC profile is
applied, a thermometer in red at 83°C and above. Left click opens the
stats card — GPU model and driver, temperature, fan, load, clocks, power,
memory, and the OC applied-vs-selected state — with a handoff that opens
this TUI in a terminal, where the sudo prompt lives. The card also carries
the one flip the widget performs itself: an **HDR** row, checked while the
monitor is in HDR. It runs the repo's `hdr_toggle.py` — no sudo, hyprctl
and `~/.config` only — which snapshots the pre-HDR color state, applies
HDR with the SDR values the TUI set, and restores the snapshot exactly
when flipped back off. The TUI's display wizard records the same snapshot
whenever a save enters HDR, so either path reverts the other's flip; the
row hides itself past one monitor (the toggle is single-monitor). Right
click shows the about section and a Quit that disables the widget; the
files and bar slot survive, and `omarchy plugin enable <id>` brings it
back.

Install under your own plugin id (Omarchy convention: `<username>.<name>`):

```
./omarchy-plugin/install.sh                     # -> $(whoami).gpu-oc-status
./omarchy-plugin/install.sh yourname.gpu-oc     # or any id you like
omarchy restart shell
omarchy bar put <id> --section right
```

The installer stamps the id into the manifest and the widget, then copies
the folder to `~/.config/omarchy/plugins/<id>/` — a copy, not a symlink,
since the plugin validator rejects links. The collector (`gpu_stats.sh`)
is standalone: bash + `nvidia-smi` (plus `jq` when present, for the
selected profile), no shell dependencies — any Linux with an NVIDIA GPU
can run it, and its pipe-delimited output can feed other bars or scripts.
The widget itself needs the Omarchy shell's plugin API; Quickshell alone
is not enough.

## GPU telemetry

The GPU pane shows live stats as bar meters — clock, fan, temperature,
power (current / limit), utilization, and VRAM — refreshed every 2 seconds.
A second column lists the **top 6 VRAM-consuming processes** (name and MiB),
sourced from the same driver query as the stats. With no processes running
the column stays blank; when the driver can't map a process name it shows
the PID instead.

## ReBAR status

Under the OC profile line the TUI shows the Resizable BAR (ReBAR) status
per GPU, e.g. `ACTIVE 0000:05:00.0 RTX 4070 Ti SUPER BAR 16 GiB,
VRAM 16376 MiB`. With ReBAR enabled the CPU maps the whole framebuffer
instead of a small legacy BAR (256 MiB), which full GPU-Direct workloads
need. It is a BIOS/UEFI feature and cannot be changed from the OS. The
check reads BAR sizes from `/sys/bus/pci`, so it works without root or
even a GPU driver; the status is queried once at startup, since the BAR
size is fixed at boot.

## Display (Hyprland)

When Hyprland is running, the TUI shows a **Display** section under the ReBAR
line with one row per connected monitor, e.g.:

```
DP-2  3440x1440@99.98  sRGB  VRR idle
```

The section talks to your compositor session directly via `hyprctl`, so it
**needs no sudo** — it stays editable even when the rest of the TUI is in
read-only mode.

**The section is a live mirror.** Every value — resolution, refresh rate,
color mode, bit depth, SDR values — is the compositor's current state,
re-read every 15 s. Change something in the Omarchy monitor panel (or
anywhere else) and it shows up here on the next refresh.

Highlight a monitor and press `e` to open the edit wizard: move fields with
`↑↓`, adjust the active field with `←→`, and save with `Enter`. Fields seed
from the live values, and a save writes **only the fields you actually
adjusted**. Per monitor:

- **Refresh** — one of the rates at the current resolution
- **VRR** — `off` / `on` / `fullscreen only` / `fullscreen with video or game`.
  Until you touch it the field shows the live engagement (`on`/`idle`):
  hyprctl reports whether VRR is engaged right now, not the configured
  mode — and an untouched VRR is never written.
- **Color** — `srgb` / `wide` / `hdr`
- **Bit depth** — e.g. `10-bit` (HDR/wide only; entering HDR/wide bumps
  it to 10-bit, the link depth those modes want)
- **SDR brightness** / **SDR saturation** (HDR only)
- **Enabled** — disable a monitor (shown only with 2+ monitors)

**HDR and the bar button.** A save that brings a monitor into HDR records
its pre-HDR state (color, bit depth, SDR values) in
`~/.config/gpu-tui/hdr-snapshot.json` — the same snapshot the bar
widget's HDR toggle (plugin v0.4.0) reads, so a wizard save is revertable
from the card exactly like a button flip, and `hdr_toggle.py on|off|
status` is the script's CLI. A save that stays in HDR keeps the recorded
state (an SDR tweak never clobbers it); a save that leaves HDR clears it.

**Who owns what.** The Omarchy monitor panel owns mode, scale, position
and enabled: editing those in the wizard applies them live but the tool
never persists them — a `hyprctl reload` always restores the panel's
choices. The tool owns VRR, color, bit depth and SDR values (what the
panel doesn't cover): edits to those are also written to the generated
Lua module `~/.config/hypr/monitors-gpu-tui.lua` so they survive a
reload, and a later save that doesn't touch a monitor carries its
module rules forward. Wiring is your one-time job: add
`require("hypr.monitors-gpu-tui")` to your `~/.config/hypr/hyprland.lua`
(bottom of the file, under "Add any other personal Hyprland
configuration below") — the tool never edits that file itself. Save
*before* wiring: the module file is created by the first save carrying
tool-owned fields, and the require line must point at a file that
exists. Until wired, live apply works; the module just sits inert.

The TUI checks the wiring at startup and every 15s: if the module
exists but the line is missing, the Display section shows the
instruction — without that check the failure is silent (everything
looks saved; a reboot quietly drops your color/depth/VRR choices).
Omarchy updates don't take the line away: package updates improve the
system defaults without rewriting your `~/.config/hypr` files, and the
handful of migrations that touch hyprland.lua are surgical one-time
edits that never target user require lines. If you ever replace the
file wholesale (dotfiles sync, reinstall), the check flags the missing
line again.

Saving applies partial `hl.monitor` rules via `hyprctl eval` (Hyprland
0.56+; the old `hyprctl keyword monitor` was removed with the hyprlang
parser) — the compositor changes only the listed fields — and verifies
by reading the live state back, never by exit codes, which lie on this
API family. A save where nothing was adjusted applies nothing.

## Fan control

Press `f` and enter a percentage (e.g. `60`) to pin all fans to that speed
in manual mode, or `auto` to restore the driver's temperature curve. The
Fan row tags the current mode inline — `45 % (manual)` / `45 % (auto)` —
and falls back to a plain percentage when the script can't read the mode.
Setting a speed needs root (the TUI runs `fan_control.py` under sudo);
reading fan status does not.

## How the overclock works

A profile is three cooperating controls, all applied via NVML:

- **Power limit** (`power_w`) — the card's power ceiling. The GPU can never
  draw more than this, so the power management algorithm backs the clock
  off whenever the limit is hit. This is the main lever: a well-chosen
  limit gives most of the performance for far less heat than chasing
  clocks. The TUI shows the active limit inline on the Power row —
  `247 W / 260 W` (current draw / limit) — instead of a separate
  max-power row.

- **Clock range** (`clock_min` .. `clock_max`) — the GPU's graphics clock
  is locked inside this window. It cannot drop below `clock_min` (no
  downclocking under load spikes) or rise above `clock_max` (the boost
  ceiling).

- **Clock offset** (`gfx_off` / `mem_off`) — shifts the operating point
  along the chip's clock-vs-voltage curve: while running at clock *x*,
  the driver requests the voltage the curve assigns to clock *x + offset*.
  The chip therefore behaves like a slightly faster (or slower) chip at
  the same clock — extra stability headroom, or lower voltage for the
  same performance. The memory offset works the same way on the memory
  clock (the driver stores it x2 internally; the profile keeps plain MHz).

`reset_overclock.py` removes all three: power limit back to the factory
default, clock lock released, offsets to 0.

## Notes

- The scripts apply to GPU index 0. For multi-GPU setups, edit the
  `nvmlDeviceGetHandleByIndex` calls.
- `reset_overclock.py` restores a 285 W power limit as the factory default;
  adjust `FACTORY_POWER_W` if your card's default differs.
