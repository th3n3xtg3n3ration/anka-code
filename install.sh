#!/bin/sh
# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# Install or update Anka Code: curl -LsSf <address of this file> | sh
# ANKA_VERSION=<version> installs that release. uv or pipx is used when one is installed.
set -eu

SOURCE="git+https://github.com/th3n3xtg3n3ration/anka-code.git${ANKA_VERSION:+@v$ANKA_VERSION}"

say() { printf '%s\n' "$*"; }
has() { command -v "$1" >/dev/null 2>&1; }

has git || { say "Anka needs Git: https://git-scm.com"; exit 1; }

if has uv; then
  uv tool install --quiet --force "$SOURCE"
  bin=$(uv tool dir --bin)
elif has pipx; then
  pipx install --force "$SOURCE" >/dev/null
  bin=${PIPX_BIN_DIR:-$HOME/.local/bin}
else
  python=
  for name in python3 python3.13 python3.12 python3.11 python3.10 python3.9; do
    if has "$name" && "$name" -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
      python=$name
      break
    fi
  done
  [ -n "$python" ] || { say "Anka needs Python 3.9 or newer with venv, or uv: https://docs.astral.sh/uv"; exit 1; }
  home=${XDG_DATA_HOME:-$HOME/.local/share}/anka-code
  bin=$HOME/.local/bin
  if [ -e "$bin/anka" ] && [ ! -L "$bin/anka" ]; then
    say "$bin/anka is something else; move it away first"
    exit 1
  fi
  # The old version stays until the new one works; its paths allow only one place.
  if [ -e "$home.old" ] && ! "$home/bin/anka" --version >/dev/null 2>&1; then
    rm -rf "$home"
    mv "$home.old" "$home"
  fi
  rm -rf "$home.old"
  if [ -e "$home" ]; then mv "$home" "$home.old"; fi
  put_back() {
    trap '' HUP INT TERM
    rm -rf "$home"
    if [ -e "$home.old" ]; then mv "$home.old" "$home"; fi
    say "The installation failed; what was there before is unchanged"
    exit 1
  }
  trap put_back HUP INT TERM
  "$python" -m venv "$home" &&
    "$home/bin/python" -m pip install --quiet --disable-pip-version-check "$SOURCE" &&
    "$home/bin/anka" --version >/dev/null || put_back
  trap - HUP INT TERM
  rm -rf "$home.old"
  mkdir -p "$bin"
  ln -sf "$home/bin/anka" "$bin/anka"
fi

say "Installed: $("$bin/anka" --version)"
case ":$PATH:" in
  *":$bin:"*) say "Start it in a project with: anka" ;;
  *) say "Add $bin to your PATH, then start it in a project with: anka" ;;
esac
if [ "$(uname)" = Linux ] && ! has bwrap; then
  say "For the test sandbox, also install bubblewrap (apt install bubblewrap)"
fi
