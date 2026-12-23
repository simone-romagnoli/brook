"""Paths and microphone helpers shared by the diagnostic scripts."""

import shutil
import subprocess
import wave
from contextlib import contextmanager
from pathlib import Path

MODELS = Path.home() / ".local/share/brook/models"
VOSK_MODEL = MODELS / "vosk-model-small-it-0.22"
NEMOTRON = MODELS / "sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11"
RECORDINGS = Path(__file__).parent / "recordings"  # gitignored
RATE = 16000
BYTES_PER_SECOND = RATE * 2  # mono s16


@contextmanager
def microphone():
    """Yield read(seconds) -> bytes; the microphone is closed on exit."""
    if not shutil.which("parec"):
        raise SystemExit("parec not found. Install it with: sudo apt install pulseaudio-utils")
    command = ["parec", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1",
               "--latency-msec=100"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE)

    def read(seconds):
        size = int(seconds * RATE) * 2
        data = process.stdout.read(size)
        if len(data) < size:
            raise SystemExit("Recording stopped: parec ended. Check the microphone.")
        return data

    try:
        read(0.5)  # skip the click of the device opening
        yield read
    finally:
        process.terminate()
        process.wait()


def save_wav(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(data)


def load_wav(path):
    with wave.open(str(path), "rb") as source:
        return source.readframes(source.getnframes())
