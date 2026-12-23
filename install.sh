#!/usr/bin/env bash
# Install brook for the current user. Safe to run again (also to update). Never uses sudo.
set -euo pipefail

repo="$(dirname "$(readlink -f "$0")")"
data="$HOME/.local/share/brook"
venv="$data/venv"
command_link="$HOME/.local/bin/brook"
menu_entry="$HOME/.local/share/applications/brook.desktop"
autostart="$HOME/.config/autostart/brook.desktop"
unit="$HOME/.config/systemd/user/brook.service"

missing=()
command -v parec >/dev/null || missing+=(pulseaudio-utils)
command -v xdotool >/dev/null || missing+=(xdotool)
command -v xset >/dev/null || missing+=(x11-xserver-utils)
dpkg -s libxcb-cursor0 >/dev/null 2>&1 || missing+=(libxcb-cursor0)
if ((${#missing[@]})); then
    echo "Missing system packages. Install them, then run this script again:"
    echo "  sudo apt install ${missing[*]}"
    exit 1
fi
uv="$(command -v uv || echo "$HOME/.local/bin/uv")"
if [[ ! -x $uv ]]; then
    echo "uv not found. Install it, then run this script again:"
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
    exit 1
fi

[[ -x $venv/bin/python ]] || "$uv" venv --clear --python 3.13 "$venv"
"$uv" pip install --python "$venv/bin/python" --reinstall-package brook "$repo"
"$venv/bin/python" -B "$repo/diagnostics/download_models.py"

# The icon as the tray draws it: the bare logo is black and would vanish on a dark menu.
QT_QPA_PLATFORM=offscreen "$venv/bin/python" -P -c '
import sys
from PySide6.QtGui import QGuiApplication
from brook import ui
app = QGuiApplication([])
sys.exit(not ui.icon().pixmap(128, 128).save(sys.argv[1]))
' "$data/icon.png"

mkdir -p "${command_link%/*}" "${menu_entry%/*}" "${autostart%/*}" "${unit%/*}"
ln -sfn "$venv/bin/brook" "$command_link"

cat >"$menu_entry" <<END
[Desktop Entry]
Type=Application
Name=brook
Comment=Offline voice dictation
Exec="$command_link" start
Icon=$data/icon.png
Terminal=false
Categories=Utility;Accessibility;
END

# KillMode=process: an editor opened with "Open configuration" must survive Quit and Restart.
# Status 3 is a second instance: restarting it would loop.
cat >"$unit" <<'END'
[Unit]
Description=brook voice dictation
PartOf=graphical-session.target
After=graphical-session.target
StartLimitIntervalSec=60
StartLimitBurst=4

[Service]
ExecStart=%h/.local/share/brook/venv/bin/brook
Restart=on-failure
RestartSec=5
RestartPreventExitStatus=3
KillMode=process

[Install]
WantedBy=graphical-session.target
END

# Plasma on systemd older than 246 never activates graphical-session.target, so the
# desktop session starts the service itself.
cat >"$autostart" <<END
[Desktop Entry]
Type=Application
Name=brook
Exec=sh -c "systemctl --user reset-failed brook.service; systemctl --user start brook.service"
Icon=$data/icon.png
Terminal=false
NoDisplay=true
X-KDE-autostart-after=panel
END

systemctl --user daemon-reload
systemctl --user enable brook.service
systemctl --user try-restart brook.service  # an update takes effect at once

echo
# The running application holds this lock, however it was started.
lock="${XDG_RUNTIME_DIR:-}/brook.lock"
if [[ -e $lock ]] && ! flock -n "$lock" true && ! systemctl --user is-active --quiet brook.service
then
    echo "Note: a brook not managed by the service is running, and brook start would talk to it."
    echo "      Quit it first (right click its tray icon, Quit)."
fi
echo "brook is installed and will start at your next login. To start it now: brook start"
[[ :$PATH: == *":${command_link%/*}:"* ]] || echo "Note: ${command_link%/*} is not in your PATH."
