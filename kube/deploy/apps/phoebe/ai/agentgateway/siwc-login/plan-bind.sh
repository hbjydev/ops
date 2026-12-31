#!/bin/sh
set -eu
umask 077
# Bind only the single real Codex account previously authorized by the owner.
set -- /data/auths/codex-*.json
if [ "$#" -ne 1 ] || [ ! -f "$1" ] || [ -L "$1" ]; then
  echo 'Exactly one regular Codex credential file is required; run device-login first.' >&2
  exit 1
fi
exec /CLIProxyAPI/CLIProxyAPI --config /tmp/config.yaml --siwc-bind "$1" --no-browser --oauth-callback-port 1455
