#!/usr/bin/env bash
set -euo pipefail
umask 077

# Pin the mise release and verify the actual downloadable binary, not a mutable
# installer script. The emptyDir is mounted read-only in the gateway.
version=v2026.12.20
case "$(uname -m)" in
  x86_64)
    arch=x64
    checksum=8136a942406dbe008a5766ee59b796b043ea309aa2836b21b6c0c31eb3fd1144
    ;;
  aarch64)
    arch=arm64
    checksum=d0aba6e7f6f852470712f09608aea8ada5a64e2eeb7731284d86591501b45299
    ;;
  *) echo "Unsupported architecture" >&2; exit 1 ;;
esac
asset="mise-$version-linux-$arch"
curl --fail --silent --show-error --location --retry 4 \
  --connect-timeout 15 --max-time 300 \
  "https://github.com/jdx/mise/releases/download/$version/$asset" \
  -o /opt/mise-bin/mise.download
printf '%s  %s\n' "$checksum" /opt/mise-bin/mise.download | sha256sum --check
chmod 0755 /opt/mise-bin/mise.download
mv /opt/mise-bin/mise.download /opt/mise-bin/mise

mkdir -p "$HERMES_HOME/workspace" "$HERMES_HOME/homebrew" "$MISE_CONFIG_DIR" \
  "$MISE_DATA_DIR" "$MISE_CACHE_DIR" "$MISE_STATE_DIR"

# Seed editable, persisted files only on first start. Never replace the agent's
# plugin config, tool list, or other state on rollout or pod rescheduling.
seed() {
  if [ ! -e "$2" ]; then
    install -m 0600 "$1" "$2"
  fi
}
seed /bootstrap/config.yaml "$HERMES_HOME/config.yaml"
seed /bootstrap/mise.toml "$MISE_CONFIG_DIR/config.toml"
seed /bootstrap/Brewfile "$HERMES_HOME/Brewfile"

cd "$HERMES_HOME"
export PATH="/opt/mise-bin:$PATH"
mise trust "$MISE_CONFIG_DIR/config.toml"
MISE_YES=1 mise install
mise reshim
