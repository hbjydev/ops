#!/bin/sh
set -eu
umask 077
# No accidental overwrite of an existing login.
set -- /data/auths/codex-*.json
if [ -e "$1" ]; then
  echo 'A Codex credential already exists; use plan-bind or explicitly review the stored account.' >&2
  exit 1
fi
exec /CLIProxyAPI/CLIProxyAPI --config /tmp/config.yaml --codex-device-login --no-browser
