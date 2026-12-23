# Phase 0: checks on this PC

Throwaway scripts. Run from the repository root, in this order.

```bash
sudo apt install xdotool              # needed only for the typing check
uv sync                               # Python 3.13 and dependencies in .venv
uv run phase0/download_models.py      # only step that uses the network
uv run phase0/test_phase0.py          # self-check, no microphone

# 1. Typing: run, then focus the window within 5 s. Repeat for Kate, Konsole,
#    the browser and IntelliJ IDEA.
uv run phase0/typing_check.py

# 2. Microphone: run this first. Fix the volume before judging any recognition.
uv run phase0/mic_check.py

# 3. Keywords (about 8 minutes of recording)
uv run phase0/keywords.py vocabulary
uv run phase0/keywords.py record
uv run phase0/keywords.py evaluate    # asks to delete the recordings at the end
uv run phase0/keywords.py delete      # if you kept them

# 4. Speed (records a 5 s and a 10 s sentence, then deletes them).
#    Close what you can first: low free RAM distorts the timings.
uv run phase0/speed.py

# 5. Live transcription with Nemotron: speak, text appears as you go, Ctrl+C to stop.
uv run phase0/live.py                 # --threads N, --language it|en|auto
uv run phase0/live.py --wav FILE.wav  # 16 kHz mono 16-bit
```

## Microphone gain

With the source at 100 % this PC applies about +60 dB and the signal clips badly.
Start from 30 %, then run `mic_check.py` and adjust until the verdict is OK:

```bash
pactl set-source-volume alsa_input.pci-0000_04_00.6.analog-stereo 30%
```

## Models

Nemotron 3.5 ASR Streaming multilingual 0.6B by NVIDIA, licence OpenMDW-1.1
([model card](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)), int8
export with 560 ms chunks from the sherpa-onnx releases (475 MB download).
