#!/usr/bin/env sh
# Install or update the HA MCP admin tools custom integration without HACS.
#
# Run inside Home Assistant OS (Terminal & SSH add-on) or any host where /config is
# the Home Assistant configuration directory:
#
#   curl -fsSL https://raw.githubusercontent.com/zakarls/ha-mcp/main/install.sh | sh
#
# Optional: HA_MCP_REF=v0.1.0 to pin a tag; HA_CONFIG=/path to override the config dir.
# It downloads one tarball from GitHub, copies custom_components/ha_mcp into place
# atomically, and tells you to restart. Nothing else is touched.
set -eu

REF="${HA_MCP_REF:-main}"
CONFIG="${HA_CONFIG:-/config}"
URL="https://github.com/zakarls/ha-mcp/archive/${REF}.tar.gz"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

[ -d "$CONFIG" ] || { echo "Config dir $CONFIG not found (set HA_CONFIG)"; exit 1; }
echo "Downloading ha-mcp@${REF} ..."
curl -fsSL "$URL" -o "$TMP/src.tar.gz"
tar -xzf "$TMP/src.tar.gz" -C "$TMP"
SRC="$(find "$TMP" -maxdepth 3 -type d -path '*/custom_components/ha_mcp' | head -n 1)"
[ -n "$SRC" ] || { echo "custom_components/ha_mcp not found in archive"; exit 1; }

mkdir -p "$CONFIG/custom_components"
DEST="$CONFIG/custom_components/ha_mcp"
rm -rf "$DEST.new"
cp -R "$SRC" "$DEST.new"
if [ -d "$DEST" ]; then rm -rf "$DEST.old" && mv "$DEST" "$DEST.old"; fi
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"

VERSION="$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$DEST/manifest.json")"
echo "Installed HA MCP admin tools ${VERSION} to $DEST"
echo "Next: restart Home Assistant, then Settings -> Devices & services -> Add integration -> 'HA MCP admin tools'."
