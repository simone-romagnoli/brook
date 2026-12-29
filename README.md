# brook

Offline voice dictation for Linux/KDE (X11): what you say is typed where the cursor is.
Nothing leaves your PC.

## Install

```bash
sudo apt install git curl pulseaudio-utils xdotool x11-xserver-utils libxcb-cursor0
curl -LsSf https://astral.sh/uv/install.sh | sh    # uv; then open a new terminal
git clone https://github.com/simone-romagnoli/brook.git brook
cd brook
./install.sh                                       # downloads about 500 MB the first time
brook start                                        # or just log in again
```

`install.sh` installs brook in `~/.local/share/brook`, adds the `brook` command and a KDE
menu entry, and starts brook at every login (systemd user service, restarted after a
crash). brook does not run from the `brook` folder, but keep it (or clone it again) to update
or to run `uninstall.sh`. Run `install.sh` again to update.

## Use

Click where you want to write, say **"brook start"**, speak, say **"brook stop"**.
Say **"brook send"** instead of "brook stop" to also press Enter once everything is typed, for
example to send a chat message. Enter is not pressed if the focused window changed while the
text was being typed, or if typing failed. Dictated text alone never presses Enter.

The bar at the top shows the state and switches listening and language (IT/EN). Its **x**
hides it; click the tray icon to show it again. Right-click the tray icon or the bar to
open the configuration, restart or quit.

| Command | What it does |
|---|---|
| `brook start` | Turns listening on, starting brook if needed. |
| `brook stop` | Turns listening off: the microphone is closed. |
| `brook status` | Prints the state. |
| `brook test` | Checks microphone, models and typing tool. |

Settings are in `~/.config/brook/config.toml`; restart brook after editing them.

## Uninstall

```bash
./uninstall.sh    # removes brook and its models; asks before deleting your settings
```

## Run without installing

```bash
uv sync
uv run diagnostics/download_models.py    # only once
./launch.sh                              # detached; quit from the tray icon
```

## Known issues

- X11 only: typing on Wayland is not supported.
- Text appears about 2 s after you speak, in whatever window has the focus by then.
- Pause briefly before and after "brook stop" or "brook send", or it may be missed.
- Punctuation and capitals in Italian are inconsistent.
- Caps Lock does not reliably give capitals while dictating.
- Uses about 1.2 GB of RAM.
- If brook does not start, look at `journalctl --user -u brook`.

## Logo

The logo (`brook/assets/logo.svg`) is fan art of a third-party character. It belongs to its
respective rights holders and is **excluded from the MIT licence**.
