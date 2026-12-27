#!/usr/bin/env bash
set -euo pipefail

# The default Linuxbrew prefix is a PVC subPath owned by the unprivileged user.
# No sudo or changes to the immutable Hermes application environment.
if [ "$(id -u)" -eq 0 ]; then
  echo "Run the Homebrew bootstrap as the hermes user, not root." >&2
  exit 1
fi

prefix=/home/linuxbrew/.linuxbrew
if [ ! -x "$prefix/bin/brew" ]; then
  mkdir -p "$prefix/bin"
  if [ ! -d "$prefix/Homebrew/.git" ]; then
    # Stage beside the final path, then move only a complete clone.
    stage=$(mktemp -d "$prefix/.bootstrap.XXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    git clone --depth 1 --branch 7.0.22 https://github.com/Homebrew/brew.git "$stage/Homebrew"
    mv "$stage/Homebrew" "$prefix/Homebrew"
  fi
  ln -sfn ../Homebrew/bin/brew "$prefix/bin/brew"
fi
eval "$("$prefix/bin/brew" shellenv)"
export HOMEBREW_NO_AUTO_UPDATE=1
brew bundle --file="$HERMES_HOME/Brewfile"
