#!/usr/bin/env bash
# Remove what install.sh installed, and the models. Asks before deleting the configuration.
set -euo pipefail

data="$HOME/.local/share/brook"
config="$HOME/.config/brook"
command_link="$HOME/.local/bin/brook"

systemctl --user disable --now brook.service 2>/dev/null || true
pkill -f "^$data/venv/bin/python" || true  # an installed instance started outside the service
if [[ $(readlink "$command_link" || true) == "$data/venv/bin/brook" ]]; then
    rm "$command_link"
fi
rm -f "$HOME/.local/share/applications/brook.desktop" \
    "$HOME/.config/autostart/brook.desktop" \
    "$HOME/.config/systemd/user/brook.service" \
    "$HOME/.config/systemd/user/graphical-session.target.wants/brook.service"
systemctl --user daemon-reload || true
systemctl --user reset-failed brook.service 2>/dev/null || true
rm -rf "$data"

if [[ -d $config ]]; then
    read -r -p "Delete the configuration in $config? [y/N] " answer || answer=
    if [[ $answer == [yY]* ]]; then
        rm -rf "$config"
    else
        echo "Configuration kept."
    fi
fi
echo "brook is uninstalled."
# Still locked after a few seconds: an instance run from the repository (launch.sh, uv run).
lock="${XDG_RUNTIME_DIR:-}/brook.lock"
if [[ -e $lock ]] && ! flock -w 5 "$lock" true; then
    echo "A brook started from the repository is still running: right click its tray icon, Quit."
fi
