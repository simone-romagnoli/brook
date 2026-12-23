"""Benchmark faster-whisper tiny, base and small on the CPU with real sentences."""

import argparse
import json
import os
import resource
import subprocess
import sys
import time

os.environ["HF_HUB_OFFLINE"] = "1"  # everything stays local

import numpy as np

from common import MODELS, RATE, RECORDINGS, load_wav, microphone, save_wav

LENGTHS = (5, 10)
NAMES = ("tiny", "base", "small")


def clip_path(seconds):
    return RECORDINGS / f"speed_{seconds}s.wav"


def record():
    for seconds in LENGTHS:
        input(f"\nPrepare a real sentence of about {seconds} seconds, in Italian, as you "
              "would dictate it. Press Enter and speak.")
        with microphone() as read:
            print(f"  recording {seconds} s...", flush=True)
            save_wav(clip_path(seconds), read(seconds))


def load_audio(seconds, synthetic):
    if synthetic:
        noise = np.random.default_rng(0).normal(0, 0.01, seconds * RATE)
        return noise.astype(np.float32)
    return np.frombuffer(load_wav(clip_path(seconds)), np.int16).astype(np.float32) / 32768


def worker(name, synthetic):
    """Run one model in its own process, so peak RAM is per model."""
    from faster_whisper import WhisperModel

    started = time.perf_counter()
    model = WhisperModel(str(MODELS / f"whisper-{name}"), device="cpu",
                         compute_type="int8", cpu_threads=4)
    results = {"load": time.perf_counter() - started, "clips": []}
    for seconds in LENGTHS:
        audio = load_audio(seconds, synthetic)
        started = time.perf_counter()
        segments, _ = model.transcribe(audio, language="it", condition_on_previous_text=False)
        text = "".join(segment.text for segment in segments).strip()  # decoding is lazy
        results["clips"].append((seconds, time.perf_counter() - started, text))
    results["ram"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(json.dumps(results))


def benchmark(synthetic):
    missing = [name for name in NAMES if not (MODELS / f"whisper-{name}").is_dir()]
    if missing:
        raise SystemExit("Whisper models missing. Run: uv run phase0/download_models.py")
    print(f"{'model':<6} | clip | time (s) | load (s) | peak RAM (MB) | text")
    for name in NAMES:
        command = [sys.executable, __file__, "--worker", name]
        if synthetic:
            command.append("--synthetic")
        process = subprocess.run(command, stdout=subprocess.PIPE, text=True)
        if process.returncode:
            print(f"{name:<6} | FAILED (exit code {process.returncode}; -9 means out of memory)")
            continue
        result = json.loads(process.stdout)
        for seconds, elapsed, text in result["clips"]:
            print(f"{name:<6} | {seconds:>3}s | {elapsed:>8.2f} | {result['load']:>8.2f} | "
                  f"{result['ram']:>13.0f} | {text}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true",
                        help="smoke test on noise, without the microphone")
    parser.add_argument("--worker", choices=NAMES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.synthetic)
    elif args.synthetic:
        benchmark(synthetic=True)
    else:
        try:
            record()
            benchmark(synthetic=False)
        finally:  # no traces: the recordings are removed even on failure or Ctrl+C
            for seconds in LENGTHS:
                clip_path(seconds).unlink(missing_ok=True)
            print("\nSpeed recordings deleted.")
