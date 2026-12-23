#!/usr/bin/env bash
# Run brook from this folder, detached from the terminal. Quit it from the tray icon.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
if ! command -v uv >/dev/null; then
    echo "uv not found in PATH: see Install in README.md." >&2
    exit 1
fi
nohup uv run brook >/dev/null 2>&1 &
