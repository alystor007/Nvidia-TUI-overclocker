#!/bin/sh
# gpu_stats.sh — read-only stat collector for the alystor.gpu-oc-status
# Omarchy bar widget. Emits exactly one '|'-separated line on stdout:
#
#   name|temp|util_gpu|util_mem|fan|power|power_limit|clock_gfx|
#   clock_mem|mem_used|mem_total|driver|applied|selected|tui_path
#
# Sources (all read-only — this script never writes anything):
#   nvidia-smi -i 0                    live GPU stats, unprivileged
#   /tmp/gpu_oc_active                 profile with OC applied (TUI writes it)
#   ~/.config/gpu-tui/profiles.json    profile the TUI selected (jq)
#   <script dir>/../gpu_tui.py         handoff target, resolved physically;
#                                      copy-installs outside the repo fall
#                                      back to ~/Git/Nvidia-TUI-overclocker
#
# If nvidia-smi fails, the ten stat fields come back empty and the widget
# degrades to profile-state-only display.

FIELDS="name,temperature.gpu,utilization.gpu,utilization.memory,fan.speed,power.draw,power.limit,clocks.current.graphics,clocks.current.memory,memory.used,memory.total,driver_version"

stats=$(nvidia-smi -i 0 --query-gpu="$FIELDS" --format=csv,noheader,nounits 2>/dev/null | head -1)

applied=""
if [ -r /tmp/gpu_oc_active ]; then
    applied=$(head -1 /tmp/gpu_oc_active 2>/dev/null | tr -d '|')
fi

selected=""
if [ -r "$HOME/.config/gpu-tui/profiles.json" ] && command -v jq >/dev/null 2>&1; then
    selected=$(jq -r '.selected // ""' "$HOME/.config/gpu-tui/profiles.json" 2>/dev/null | head -1 | tr -d '|')
fi

# Resolve the TUI path physically (pwd -P) so the symlinked plugin install
# still points at the real repo copy, and normalize away the "..".
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo_dir=$(CDPATH= cd -- "$script_dir/.." && pwd -P)
tui_path="$repo_dir/gpu_tui.py"
if [ ! -f "$tui_path" ]; then
    # Copy-installed outside the repo: fall back to the canonical location.
    tui_path="$HOME/Git/Nvidia-TUI-overclocker/gpu_tui.py"
fi
if [ ! -f "$tui_path" ]; then
    tui_path=""
fi

if [ -n "$stats" ]; then
    stat_fields=$(printf '%s' "$stats" | sed 's/, */|/g')
else
    stat_fields="|||||||||||"
fi

printf '%s|%s|%s|%s\n' "$stat_fields" "$applied" "$selected" "$tui_path"