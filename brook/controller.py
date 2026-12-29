"""Own the microphone and the engine on one thread, for the terminal and for the bar."""

import queue
import threading
from pathlib import Path

import sherpa_onnx
import vosk

from brook import config, typist
from brook.audio import RATE, Microphone
from brook.engine import Engine, State
from brook.transcribe import Transcriber

MODELS = Path.home() / ".local/share/brook/models"
VOSK_MODEL = MODELS / "vosk-model-small-it-0.22"
NEMOTRON = MODELS / "sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11"

ORANGE = "#f39c12"
LOOKS = {  # state: (colour, label); None: the models are loading
    None: ("#f1c40f", "One moment..."),
    State.OFF: ("#888888", "Off"),
    State.IDLE: ("#2ecc71", "Waiting"),
    State.DICTATING: ("#e74c3c", "Typing"),
    State.FINALIZING: ("#f1c40f", "One moment..."),
}


def appearance(state, error):
    """Return (colour, label). `error` is (short, detail) or None."""
    return (ORANGE, error[0]) if error else LOOKS[state]


def check_models():
    for model in (VOSK_MODEL, NEMOTRON):
        if not model.is_dir():
            raise SystemExit(f"Model missing: {model}\nRun ./install.sh in the brook folder, or "
                             "uv run diagnostics/download_models.py")


def keyword_recognizers(start, stop, send):
    """Return a factory of Vosk recognizers restricted to the three phrases."""
    vosk.SetLogLevel(-1)
    model = vosk.Model(str(VOSK_MODEL))
    if missing := sorted({w for w in f"{start} {stop} {send}".split()
                          if model.vosk_model_find_word(w) < 0}):
        raise SystemExit(f"Not in the keyword model vocabulary: {', '.join(missing)}. "
                         f"Change the phrases in {config.PATH}.")
    grammar = f'["{start}", "{stop}", "{send}", "[unk]"]'  # phrases are validated as plain words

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


class Background:
    """Run the transcriber's calls in order on their own thread.

    `discard` drops the calls still queued and silences the one in progress, without waiting
    for a write already under way. Completion callbacks are handed to `post`, so that they
    run on the caller's thread.
    """

    def __init__(self, transcriber, post, on_problem=lambda problem: None):
        self.transcriber = transcriber
        self.post = post
        self.on_problem = on_problem
        self.calls = queue.Queue()
        self.error = None
        self.generation = 0  # one more at each discard
        self.running = 0  # generation of the call in progress
        self.write, transcriber.write = transcriber.write, self._write
        self.enter, transcriber.enter = transcriber.enter, self._enter
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def close(self):
        """End the thread: a decode still running while Python exits crashes the runtime."""
        self.generation += 1
        self._queue(None)
        self.thread.join()

    def start(self):
        self._queue(self.transcriber.start)

    def audio(self, block, hold_from):
        self._queue(self.transcriber.audio, block, hold_from)

    def stop(self, cut, done, send=False):
        self._queue(self.transcriber.stop, cut, lambda: self.post(done), send)

    def discard(self):
        self.generation += 1
        self._queue(self.transcriber.discard)

    def _queue(self, call, *args):
        self.calls.put((self.generation, call, args))

    def _write(self, text):
        # No lock: typing can take seconds and switching off must not wait for it.
        if self.running == self.generation and (problem := self.write(text)):
            self.on_problem(problem)

    def _enter(self):
        if self.running == self.generation and (problem := self.enter()):
            self.on_problem(problem)

    def _run(self):
        try:
            while True:
                self.running, call, args = self.calls.get()
                if call is None:
                    return
                if self.running == self.generation:
                    call(*args)
        except BaseException as error:  # noqa: BLE001 - reported by the engine thread
            self.error = error


class Controller:
    """Load the models and feed the engine from the microphone, all on one thread.

    Other threads only call `switch`, `set_language`, `report`, `fail`
    and `close`, which never block
    on audio or typing, and read `wanted`, `state`, `error`, `failed` and `language`.
    `on_change` is called, from any thread, when one of them changes.
    """

    def __init__(self, settings, terminal=False, on_change=lambda: None):
        self.settings = settings
        self.terminal = terminal
        self.on_change = on_change
        self.wanted = terminal or settings["ui"]["on_at_startup"]
        self.language = settings["transcription"]["language"]
        self.state = None  # loading
        self.error = None  # (short, detail)
        self.failed = False  # nothing will work until a restart
        self.events = queue.Queue()  # audio blocks and calls; unbounded: capture never waits
        self.microphone = self.transcriber = self.worker = self.engine = self.thread = None

    def load(self):
        write = typist.writer(self.settings["typing"]["method"], self.terminal)
        check_models()
        start, stop, send = (self.settings["keywords"][k] for k in ("start", "stop", "send"))
        recognizers = keyword_recognizers(start, stop, send)
        self.transcriber = Transcriber(
            speech_model(self.settings["transcription"]["threads"]), write, start, stop, send,
            self.language, write.begin, write.enter)
        self.worker = Background(self.transcriber, self.events.put, self._typing_failed)
        self.engine = Engine(start, stop, send, recognizers, self.worker, self._state)

    def run(self):
        """Handle events until `close`. The microphone is closed on the way out."""
        try:
            self._apply()
            while not self.worker.error:
                try:
                    event = self.events.get(timeout=0.5)
                except queue.Empty:
                    continue
                if event is None:
                    return
                if callable(event):
                    event()
                elif self.wanted:  # once switched off, audio still queued is dropped
                    self.engine.feed(event)
            raise self.worker.error
        finally:
            self._close_microphone()
            self.engine.switch_off()
            self.worker.close()

    def start(self):
        """Load and run on a thread of its own, reporting failures instead of raising."""
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        try:
            self.load()
        except (Exception, SystemExit) as error:  # noqa: BLE001 - shown in the bar
            self.fail("Startup error", str(error))
            return
        try:
            self.run()
        except SystemExit as error:  # parec is missing: the message says what to install
            self.fail("Mic error", str(error))
        except BaseException as error:  # noqa: BLE001 - shown in the bar
            # The type only: a message could quote dictated text.
            self.fail("Engine error", type(error).__name__)

    def fail(self, short, detail):
        self.failed, self.wanted = True, False
        self.report((short, detail))

    def switch(self, on):
        if self.failed:
            return
        self.wanted = on
        # "Off" has its own call, so that a following "on" cannot merge with it.
        self.events.put(self._apply if on else self._switch_off)
        self.on_change()

    def set_language(self, language):
        """Takes effect from the next dictation."""
        self.language = language
        self.events.put(self._apply_language)
        self.on_change()

    def close(self):
        self.wanted = False
        self.events.put(None)
        if self.thread:
            self.thread.join()

    def _apply(self):
        """Open or close the microphone to match `wanted`."""
        self._apply_language()
        if not self.wanted:
            self._switch_off()
        elif not self.microphone:
            self.error = None
            self.engine.switch_on()
            self.microphone = Microphone(
                self.events.put, self.settings["audio"]["device"],
                lambda lost: self.events.put(lambda: self._microphone_lost(lost)))

    def _switch_off(self):
        self._close_microphone()  # first: "Off" means the microphone is closed
        self.error = None
        self.engine.switch_off()

    def _apply_language(self):
        if self.transcriber:
            self.transcriber.language = self.language

    def _close_microphone(self):
        if self.microphone:
            self.microphone.close()
            self.microphone = None

    def _microphone_lost(self, lost):
        if self.microphone:
            self.report(("Mic lost", "Microphone lost, retrying...") if lost else None)

    def _typing_failed(self, problem):
        self.report(("Typing failed", problem))

    def _state(self, state):
        self.state = state
        if state is State.DICTATING:
            self.error = None
        self.on_change()

    def report(self, error):
        """Show an error, or clear it with None."""
        self.error = error
        self.on_change()
