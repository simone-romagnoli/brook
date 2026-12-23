"""Download the Vosk, Whisper and Nemotron models. The only script that uses the network."""

import hashlib
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from faster_whisper import download_model

from common import MODELS, NEMOTRON, VOSK_MODEL

VOSK_URL = f"https://alphacephei.com/vosk/models/{VOSK_MODEL.name}.zip"
# The publisher lists no checksum: this is the hash of the archive downloaded on 2026-12-23.
VOSK_SHA256 = "9ec65e75861d1c6c2e457cccd932705340dcdf233f5b239f00733b4de0bf3267"
WHISPER_MODELS = ("tiny", "base", "small")
# NVIDIA Nemotron 3.5 ASR streaming multilingual (OpenMDW-1.1), 475 MB, sherpa-onnx export.
NEMOTRON_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
                f"{NEMOTRON.name}.tar.bz2")
NEMOTRON_SHA256 = "c6bf5e0df765f9d5b43bc9e0536d4b4b3e7d40bdf5ecf13e45f134c51c05ae3a"
NEMOTRON_FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")


def fetch(url, path, sha256):
    urllib.request.urlretrieve(url, path)
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != sha256:
            raise SystemExit(f"Checksum mismatch for {url}: not installed.")


def download_nemotron(temp):
    """Verify the archive and copy out only the data files (and sample audio)."""
    archive = Path(temp, "model.tar.bz2")
    fetch(NEMOTRON_URL, archive, NEMOTRON_SHA256)
    target = Path(temp, "model")
    (target / "test_wavs").mkdir(parents=True)
    with tarfile.open(archive) as tar:
        for member in tar:
            path = Path(member.name)
            if member.isfile() and path.name in NEMOTRON_FILES:
                out = target / path.name
            elif member.isfile() and path.parent.name == "test_wavs" and path.suffix == ".wav":
                out = target / "test_wavs" / path.name
            else:
                continue
            with tar.extractfile(member) as source, out.open("wb") as destination:
                shutil.copyfileobj(source, destination)
    if missing := [name for name in NEMOTRON_FILES if not (target / name).is_file()]:
        raise SystemExit(f"Nemotron archive is missing: {', '.join(missing)}")
    target.rename(NEMOTRON)

MODELS.mkdir(parents=True, exist_ok=True)
# Everything is downloaded into a temporary directory and renamed at the end,
# so an existing target is always complete.
for target in [VOSK_MODEL, *(MODELS / f"whisper-{name}" for name in WHISPER_MODELS), NEMOTRON]:
    if target.exists():
        print(f"Already present: {target}")
        continue
    print(f"Downloading {target.name}...", flush=True)
    with tempfile.TemporaryDirectory(dir=MODELS) as temp:
        if target == VOSK_MODEL:
            archive = Path(temp, "model.zip")
            fetch(VOSK_URL, archive, VOSK_SHA256)
            with zipfile.ZipFile(archive) as zipped:
                zipped.extractall(temp)
            Path(temp, VOSK_MODEL.name).rename(target)
        elif target == NEMOTRON:
            download_nemotron(temp)
        else:
            download_model(target.name.removeprefix("whisper-"), output_dir=f"{temp}/model")
            Path(temp, "model").rename(target)
    print(f"Saved: {target}")
