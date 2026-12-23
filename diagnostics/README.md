# Diagnostics

Model download, plus scripts that check the microphone, keywords, transcription and typing
on this PC. Run them from the repository root, after `uv sync`.

| Script | What it is for |
|---|---|
| `download_models.py` | **Required to install brook.** Downloads the keyword and speech models to `~/.local/share/brook/models`, checking their SHA-256. |
| `mic_check.py` | Records 5 s, prints the levels and a verdict, plays it back. Nothing is saved. |
| `keywords.py` | Measures missed and false "brook start" / "brook stop" on your own voice. |
| `live.py` | Prints a live transcription, with speed and memory figures. |
| `typing_check.py` | Types a test sentence with accents into the focused window. Never presses Enter. |
| `test_diagnostics.py` | Self-check of the scripts, without microphone or window. Needs the Vosk model. |
| `common.py` | Shared code, not run directly. |

```bash
uv run diagnostics/download_models.py      # once; uses the network
uv run diagnostics/test_diagnostics.py     # prints OK
uv run diagnostics/mic_check.py            # press Enter, then speak

uv run diagnostics/keywords.py vocabulary  # are the words known to the model?
uv run diagnostics/keywords.py record      # about 8 minutes, guided
uv run diagnostics/keywords.py evaluate    # asks to delete the recordings at the end
uv run diagnostics/keywords.py delete      # if you kept them

uv run diagnostics/live.py                 # Ctrl+C to stop; --threads N, --language it|en|auto
uv run diagnostics/live.py --wav FILE.wav  # 16 kHz mono 16-bit

uv run diagnostics/typing_check.py         # focus the target window within 5 s
```

`mic_check.py`, `keywords.py` and `live.py` use the default microphone. If `mic_check.py`
reports clipping or a low level, adjust the volume and run it again:

```bash
pactl set-source-volume @DEFAULT_SOURCE@ 30%
```

## Speech model licence

Nemotron 3.5 ASR Streaming multilingual 0.6B by NVIDIA, licence OpenMDW-1.1
([model card](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)), int8
export with 560 ms chunks from the sherpa-onnx releases (475 MB download).
