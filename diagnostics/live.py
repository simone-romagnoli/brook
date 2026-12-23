"""Live transcription with Nemotron 3.5 streaming: text appears while you speak."""

import argparse
import resource
import signal
import sys
import time
import wave

import numpy as np
import sherpa_onnx

from common import NEMOTRON, RATE, load_wav, microphone

BLOCK_SECONDS = 0.1


def load(threads):
    if not NEMOTRON.is_dir():
        raise SystemExit("Nemotron model missing. Run: uv run diagnostics/download_models.py")
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(NEMOTRON / "tokens.txt"),
        encoder=str(NEMOTRON / "encoder.int8.onnx"),
        decoder=str(NEMOTRON / "decoder.int8.onnx"),
        joiner=str(NEMOTRON / "joiner.int8.onnx"),
        num_threads=threads,
    )


def microphone_blocks():
    with microphone() as read:
        print("Speak. Ctrl+C to stop.", flush=True)
        while True:
            yield read(BLOCK_SECONDS)


def wav_blocks(path):
    with wave.open(path, "rb") as source:
        if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (RATE, 1, 2):
            raise SystemExit(f"{path}: expected a 16 kHz mono 16-bit WAV file.")
    data = load_wav(path)
    size = int(RATE * BLOCK_SECONDS) * 2
    for offset in range(0, len(data), size):
        yield data[offset:offset + size]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--language", default="it", help="it, en, ... or auto")
    parser.add_argument("--wav", help="transcribe a 16 kHz mono WAV instead of the microphone")
    args = parser.parse_args()

    started = time.perf_counter()
    recognizer = load(args.threads)
    stream = recognizer.create_stream()
    stream.set_option("language", args.language)
    print(f"Model loaded in {time.perf_counter() - started:.1f} s.", flush=True)

    audio = busy = finished = max_lag = 0.0
    text, revisions = "", 0

    def feed(samples):
        nonlocal busy, finished, max_lag, text, revisions
        began = time.perf_counter()
        stream.accept_waveform(RATE, samples)
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        result = recognizer.get_result(stream)
        spent = time.perf_counter() - began
        busy += spent
        # When this block is done if it arrives in real time (same formula for a file).
        finished = max(finished, audio) + spent
        max_lag = max(max_lag, finished - audio)
        if result.startswith(text):
            sys.stdout.write(result[len(text):])
        else:
            revisions += 1
            sys.stdout.write(f"\n[revised] {result}")
        sys.stdout.flush()
        text = result

    try:
        for block in wav_blocks(args.wav) if args.wav else microphone_blocks():
            samples = np.frombuffer(block, np.int16).astype(np.float32) / 32768
            audio += len(samples) / RATE
            feed(samples)
    except KeyboardInterrupt:
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # a second one must not lose the summary
    # Measured before the flush, whose decode time has no matching audio.
    rtf, lag = busy / max(audio, BLOCK_SECONDS), max_lag
    # Silence flushes the last words out of the model's look-ahead.
    feed(np.zeros(RATE, dtype=np.float32))
    stream.input_finished()
    feed(np.zeros(0, dtype=np.float32))

    ram = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(f"\n\naudio {audio:.1f} s | real-time factor {rtf:.2f} "
          f"(below 1 keeps up) | max processing lag {lag:.2f} s, plus the 0.56 s model chunk"
          f" | revisions {revisions} | peak RAM {ram:.0f} MB | threads {args.threads}")


if __name__ == "__main__":
    main()
