# brook

Offline voice dictation for Linux/KDE: say "brook start", speak, say "brook stop".
The full specification (in Italian) is [ISTRUZIONI.md](ISTRUZIONI.md).

**Status: Phase 2.** Text is typed into the focused window (X11 only). No bar or tray,
no `brook` command, no service yet. Enter is never pressed.

## Run

Needs `parec` (package `pulseaudio-utils`), `xdotool` and [uv](https://docs.astral.sh/uv/).

```bash
sudo apt install pulseaudio-utils xdotool
uv sync                              # Python 3.13 and dependencies in .venv
uv run phase0/download_models.py     # once; the only step that uses the network
uv run python -m brook               # types into the focused window; Ctrl+C to quit
uv run python -m brook --terminal    # prints the text instead of typing it
uv run python -m brook --wav FILE    # 16 kHz mono 16-bit file, always printed
```

Start it in a terminal, then click into the window you want to write in. State messages
go to standard error; when typing, the dictated text is not echoed there. Nothing is
saved or logged.

The configuration is `~/.config/brook/config.toml`, created on first run:
`[keywords]` (the two phrases), `[transcription]` (language `it`, `en` or `auto`; threads),
`[audio]` (PulseAudio source name, empty for the default) and `[typing]` (`auto` or
`xdotool`; `kwin-type` and `paste`, for Wayland, are not implemented).

## Tests

No microphone needed:

```bash
uv run python -m unittest discover -s tests
```

The end-to-end test uses the downloaded models and speech synthesised by ffmpeg
(`flite`); it is skipped if either is missing.

## Known issues

- Text appears about 2 s after you speak: words are held until Vosk has had time to
  recognise "brook stop". The last two words wait for more speech or a 2.5 s pause.
- Pause briefly before "brook stop": glued to the sentence it may not be recognised.
  Pause after it too: if you keep talking, the decision can come late and some of the
  words that follow can be printed.
- The hold-back timing is calibrated on synthetic English speech, not yet on real Italian.
- Punctuation and capitals are inconsistent in Italian.
- Words go to whatever has the focus when they are written, about 2 s after you say them:
  changing window during a dictation moves the rest of the text there.
- Avoid holding Ctrl, Alt, Shift or Super while text appears: xdotool releases them to
  type and presses them again, so one you let go meanwhile can stay "stuck" until you
  press it once more.
