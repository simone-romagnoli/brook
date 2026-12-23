"""Dictate into the focused window: python -m brook"""

import argparse
import queue
import resource
import signal
import sys
import threading
import time
import wave
from pathlib import Path

import sherpa_onnx
import vosk

from brook import config, typist
from brook.audio import BLOCK_BYTES, RATE, Microphone
from brook.engine import Engine
from brook.transcribe import Transcriber

MODELS = Path.home() / ".local/share/brook/models"
VOSK_MODEL = MODELS / "vosk-model-small-it-0.22"
NEMOTRON = MODELS / "sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11"


def keyword_recognizers(start, stop):
    """Return a factory of Vosk recognizers restricted to the two phrases."""
    vosk.SetLogLevel(-1)
    model = vosk.Model(str(VOSK_MODEL))
    if missing := sorted({w for w in f"{start} {stop}".split()
                          if model.vosk_model_find_word(w) < 0}):
        raise SystemExit(f"Not in the keyword model vocabulary: {', '.join(missing)}. "
                         f"Change the phrases in {config.PATH}.")
    grammar = f'["{start}", "{stop}", "[unk]"]'  # phrases are validated as plain words

    def new():
        recognizer = vosk.KaldiRecognizer(model, RATE, grammar)
        recognizer.SetWords(True)
        return recognizer

    return new


def speech_model(threads):
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(NEMOTRON / "tokens.txt"),
        encoder=str(NEMOTRON / "encoder.int8.onnx"),
        decoder=str(NEMOTRON / "decoder.int8.onnx"),
        joiner=str(NEMOTRON / "joiner.int8.onnx"),
        num_threads=threads,
    )


def status(state):
    print(f"\n[{state.value}]", file=sys.stderr, flush=True)


class Background:
    """Run the transcriber's calls in order on their own thread.

    `discard` drops the calls still queued and silences the one in progress. Completion
    callbacks are handed to `post`, so that they run on the caller's thread.
    """

    def __init__(self, transcriber, post):
        self.transcriber = transcriber
        self.post = post
        self.calls = queue.Queue()
        self.error = None
        self.generation = 0  # one more at each discard
        self.running = 0  # generation of the call in progress
        self.lock = threading.Lock()
        self.write, transcriber.write = transcriber.write, self._write
        threading.Thread(target=self._run, daemon=True).start()

    def start(self):
        self._queue(self.transcriber.start)

    def audio(self, block, hold_from):
        self._queue(self.transcriber.audio, block, hold_from)

    def stop(self, cut, done):
        self._queue(self.transcriber.stop, cut, lambda: self.post(done))

    def discard(self):
        with self.lock:
            self.generation += 1
        self._queue(self.transcriber.discard)

    def _queue(self, call, *args):
        self.calls.put((self.generation, call, args))

    def _write(self, text):
        with self.lock:
            if self.running == self.generation:
                self.write(text)

    def _run(self):
        try:
            while True:
                self.running, call, args = self.calls.get()
                if self.running == self.generation:
                    call(*args)
        except BaseException as error:  # noqa: BLE001 - reported by the main thread
            self.error = error


def read_wav(path):
    try:
        with wave.open(path, "rb") as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != \
                    (RATE, 1, 2):
                raise SystemExit(f"{path}: expected a 16 kHz mono 16-bit WAV file.")
            return source.readframes(source.getnframes())
    except (OSError, EOFError, wave.Error) as error:
        raise SystemExit(f"{path}: {error}") from error


def interrupt(*_):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--terminal", action="store_true",
                        help="print the text here instead of typing it into the focused window")
    parser.add_argument("--wav", help="process a 16 kHz mono 16-bit WAV instead of the "
                        "microphone; implies --terminal")
    args = parser.parse_args()
    try:
        settings = config.load()
    except config.ConfigError as error:
        raise SystemExit(str(error)) from error
    write = typist.writer(settings["typing"]["method"], args.terminal or bool(args.wav))
    for model in (VOSK_MODEL, NEMOTRON):
        if not model.is_dir():
            raise SystemExit(f"Model missing: {model}\nRun: uv run phase0/download_models.py")
    start, stop = settings["keywords"]["start"], settings["keywords"]["stop"]
    recognizers = keyword_recognizers(start, stop)
    print("Loading the speech model...", file=sys.stderr, flush=True)
    began = time.perf_counter()
    transcriber = Transcriber(speech_model(settings["transcription"]["threads"]), write, start,
                              stop, settings["transcription"]["language"])
    print(f"Loaded in {time.perf_counter() - began:.1f} s.", file=sys.stderr)

    if args.wav:
        data = read_wav(args.wav) + bytes(3 * RATE * 2)
        engine = Engine(start, stop, recognizers, transcriber, status)
        began = time.perf_counter()
        for offset in range(0, len(data), BLOCK_BYTES):
            engine.feed(data[offset:offset + BLOCK_BYTES])
        engine.end_of_input()
        print(f"\nreal-time factor {(time.perf_counter() - began) / (len(data) / 2 / RATE):.2f}"
              f" | peak RAM {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB",
              file=sys.stderr)
        return

    signal.signal(signal.SIGTERM, interrupt)
    events = queue.Queue()  # audio blocks and callbacks; unbounded: capture never waits
    worker = Background(transcriber, events.put)
    engine = Engine(start, stop, recognizers, worker, status)
    microphone = Microphone(events.put, settings["audio"]["device"])
    print(f"Say '{start}' to dictate, '{stop}' to finish. Ctrl+C to quit.", file=sys.stderr)
    try:
        while not worker.error:
            try:
                event = events.get(timeout=0.5)
            except queue.Empty:
                continue
            if callable(event):
                event()
            else:
                engine.feed(event)
        raise worker.error
    except KeyboardInterrupt:
        pass
    finally:
        microphone.close()
        engine.switch_off()


if __name__ == "__main__":
    main()
