# brook

Offline voice dictation for Linux/KDE (X11): what you say is typed where the cursor is.

## Install

```bash
sudo apt install git curl pulseaudio-utils xdotool x11-xserver-utils libxcb-cursor0
curl -LsSf https://astral.sh/uv/install.sh | sh    # uv; then open a new terminal
git clone https://github.com/simone-romagnoli/brook.git brook
cd brook
uv sync                                            # also fetches Python 3.13 if needed
uv run diagnostics/download_models.py              # about 500 MB, only once
```

## Use

From the `brook` folder:

```bash
uv run brook &
```

Click where you want to write, say **"brook start"**, speak, say **"brook stop"**.
To close brook, right click its tray icon and choose **Quit**.

## Known issues

- Text appears about 2 s after you speak, in whatever window has the focus by then.
- Pause briefly before and after "brook stop", or it may be missed.
- Uses about 1.2 GB of RAM.
