# brook

Offline voice dictation for Linux/KDE: say "brook start", speak, say "brook stop".
The full specification (in Italian) is [ISTRUZIONI.md](ISTRUZIONI.md).

**Status: Phase 1, the engine.** Text is printed to the terminal only: no typing into
windows, no bar or tray, no `brook` command, no service yet.

## Run

Needs `parec` (package `pulseaudio-utils`) and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                              # Python 3.13 and dependencies in .venv
uv run phase0/download_models.py     # once; the only step that uses the network
uv run python -m brook               # Ctrl+C to quit (closes the microphone)
uv run python -m brook --wav FILE    # 16 kHz mono 16-bit file instead of the microphone
```

Dictated text goes to standard output; state messages go to standard error, so
`uv run python -m brook 2>/dev/null` shows the text alone. Nothing is saved or logged.

The configuration is `~/.config/brook/config.toml`, created on first run. Phase 1 uses
`[keywords]` (the two phrases), `[transcription]` (language `it`, `en` or `auto`; threads)
and `[audio]` (PulseAudio source name, empty for the default).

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
