#!/bin/sh
# Install the GPU OC Status bar widget as an Omarchy shell plugin under your
# own id. The shell does not inject moduleName, so the id is stamped into
# the manifest and the widget before the copy — everything ends up matching.
#
# Usage:
#   ./install.sh                      -> $(whoami).gpu-oc-status
#   ./install.sh yourname.gpu-oc      -> any id you like
#
# Omarchy convention is <username>.<name>; the id must match the folder name.
set -eu

id="${1:-$(whoami).gpu-oc-status}"
case "$id" in
  ''|*[!a-zA-Z0-9._-]*)
    echo "error: invalid plugin id '$id' (allowed: letters, digits, dot, dash, underscore)" >&2
    exit 1
    ;;
esac

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
dest="$HOME/.config/omarchy/plugins/$id"

if [ -L "$dest" ]; then
  echo "error: $dest is a symlink — the plugin validator rejects them; remove it first" >&2
  exit 1
fi

mkdir -p "$HOME/.config/omarchy/plugins"
if [ "$here" != "$dest" ]; then
  rsync -a --delete "$here/" "$dest/"
fi

# Stamp the chosen id into the manifest and the widget (idempotent).
sed -i "/^  \"id\":/s/: \"[^\"]*\"/: \"$id\"/" "$dest/manifest.json"
sed -i "s/moduleName: \"[^\"]*\"/moduleName: \"$id\"/" "$dest/BarWidget.qml"

echo "Installed as: $id"
echo
echo "Next:"
echo "  omarchy restart shell"
echo "  omarchy bar put $id --section right"