"""Keyword spotting, audio cutting and the state machine."""

import json
from enum import Enum

from brook.audio import RATE

CONFIRM_BLOCKS = 5  # partial results with the start phrase before asking for the final one
MIN_CONFIDENCE = 0.9
# Vosk shows the first stop word in its partials up to 0.5 s after it began (synthetic speech).
PARTIAL_LAG_SECONDS = 0.6
BUFFER_BYTES = 10 * RATE * 2  # audio kept while waiting, to cut at the end of the start phrase


class State(Enum):
    OFF = "off"
    IDLE = "waiting"
    DICTATING = "dictating"
    FINALIZING = "finalizing"


def find_phrase(words, phrase):
    """Return the Vosk words matching the phrase, all confident enough, or None."""
    size = len(phrase)
    for i in range(len(words) - size + 1):
        found = words[i:i + size]
        if [w["word"] for w in found] == phrase and \
                all(w["conf"] >= MIN_CONFIDENCE for w in found):
            return found
    return None


def may_be_stopping(partial, phrase):
    """The partial holds the phrase, or ends with its first words."""
    heard = partial.split()
    return f" {' '.join(phrase)} " in f" {partial} " or \
        any(heard[-n:] == phrase[:n] for n in range(1, len(phrase)))


class Engine:
    """Feed it 100 ms blocks; it drives the transcriber.

    `new_recognizer` returns a fresh Vosk recognizer with word times enabled (not partial
    word times: they delay the partial results). One is made after every final result, so
    its word times count from a sample position we know.
    """

    def __init__(self, start, stop, send, new_recognizer, transcriber, on_state=lambda state: None):
        self.start_phrase, self.stop_phrase = start.split(), stop.split()
        self.send_phrase = send.split()
        self.new_recognizer = new_recognizer
        self.transcriber = transcriber
        self.on_state = on_state
        self.switch_on()

    def switch_on(self):
        self.audio = bytearray()
        self.samples = 0  # total fed
        self.dictation_start = 0
        self._reset_recognizer()
        self._set(State.IDLE)

    def switch_off(self):
        self.transcriber.discard()
        self.audio = bytearray()
        self._set(State.OFF)

    def _set(self, state):
        self.state = state
        self.on_state(state)

    def _reset_recognizer(self):
        self.recognizer = self.new_recognizer()
        self.origin = self.samples
        self.streak = 0
        self.candidate = None  # sample where a possible stop phrase showed up

    def feed(self, block):
        if self.state is State.OFF:
            return
        self.samples += len(block) // 2
        self.audio += block
        del self.audio[:-BUFFER_BYTES]
        dictating = self.state is State.DICTATING
        phrase = self.stop_phrase if dictating else self.start_phrase

        final = self.recognizer.AcceptWaveform(block)
        result = json.loads(self.recognizer.Result() if final
                            else self.recognizer.PartialResult())
        if not (dictating or final):
            heard = f" {result.get('partial', '')} "
            self.streak = self.streak + 1 if f" {' '.join(phrase)} " in heard else 0
        elif not dictating:
            self.streak += f" {' '.join(phrase)} " in f" {result.get('text', '')} "
        if not dictating and self.streak >= CONFIRM_BLOCKS and not final:
            result, final = json.loads(self.recognizer.FinalResult()), True

        found, send = None, False
        if final:
            # A natural final starts a dictation only after enough confirmations.
            if dictating or self.streak >= CONFIRM_BLOCKS:
                found = find_phrase(result.get("result", []), phrase)
            # Stop wins if the phrases overlap: when in doubt, Enter is not pressed.
            if dictating and not found:
                found = find_phrase(result.get("result", []), self.send_phrase)
                send = found is not None
            origin = self.origin
            self._reset_recognizer()

        if dictating and found:
            self._set(State.FINALIZING)
            cut = origin + round(found[0]["start"] * RATE) - self.dictation_start
            self.transcriber.stop(max(cut, 0) / RATE, self._finished, send)
        elif dictating:
            hold_from = None
            partial = result.get("partial", "")
            if not final and (may_be_stopping(partial, phrase)
                              or may_be_stopping(partial, self.send_phrase)):
                self.candidate = self.candidate or self.samples
                hold_from = (self.candidate - self.dictation_start) / RATE - PARTIAL_LAG_SECONDS
            else:
                self.candidate = None
            self.transcriber.audio(block, hold_from)
        elif found:
            end = origin + round(found[-1]["end"] * RATE)
            buffered_from = self.samples - len(self.audio) // 2
            self.dictation_start = max(end, buffered_from)
            self._set(State.DICTATING)
            self.transcriber.start()
            self.transcriber.audio(
                bytes(self.audio[(self.dictation_start - buffered_from) * 2:]), None)

    def _finished(self):
        if self.state is State.FINALIZING:
            self._set(State.IDLE)

    def end_of_input(self):
        """Write what is left when the audio ends without a stop phrase (WAV files)."""
        if self.state is State.DICTATING:
            self._set(State.FINALIZING)
            self.transcriber.stop(None, self._finished)
