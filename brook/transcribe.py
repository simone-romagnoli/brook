"""Live transcription with hold-back: words are written once no stop phrase can cover them.

Every word is written only HOLD_SECONDS after its token time, which is longer than Vosk
needs to decide on the stop phrase. The last HELD_WORDS words also wait, until more follow
or the speaker pauses. When the stop is confirmed, words from that moment on are dropped.
Output is append-only: written text is never changed.
"""

import math
import re
import unicodedata

import numpy as np

from brook.audio import RATE

HOLD_SECONDS = 1.6
HELD_WORDS = 2
PAUSE_SECONDS = 2.5  # without new tokens: the held words are written
# Nemotron token times trail the sound by 0.2-0.5 s (measured on synthetic speech), so a
# word belongs to the stop phrase if its time is past the phrase start plus this margin.
# Vosk needs a short pause before the phrase, so the words before it end well ahead.
# shortcut: calibrated on synthetic English; tune on real speech if words are lost or leak.
TOKEN_DELAY_SECONDS = 0.1
FLUSH_SILENCE = bytes(RATE * 2)


def sanitize(text):
    """Turn newlines, tabs, separators and other control characters into spaces."""
    return "".join(" " if unicodedata.category(c)[0] == "C" or
                   unicodedata.category(c) in ("Zl", "Zp") else c for c in text)


def _plain(text):
    return " ".join(re.findall(r"\w+", text.lower()))


class Transcriber:
    """Run one sherpa-onnx stream per dictation and pass the safe text to `write`."""

    def __init__(self, recognizer, write, start_phrase, stop_phrase, send_phrase, language,
                 begin, enter):
        self.recognizer = recognizer
        self.write = write
        self.begin, self.enter = begin, enter  # a new dictation; the send command
        self.language = language
        # A stop or send phrase, or its first words, at the very end of the text.
        endings = "|".join(r"\W+".join(words[:n])
                           for words in (stop_phrase.split(), send_phrase.split())
                           for n in range(len(words), 0, -1))
        self.trailing = re.compile(rf"\W*\b(?:{endings})\W*$", re.IGNORECASE)
        self.start_phrase = start_phrase
        beginning = r"\W+".join(start_phrase.split())
        self.leading = re.compile(rf"^\W*{beginning}\b\W*", re.IGNORECASE)
        self.stream = None
        self.wrote_before = False

    def start(self):
        self.begin()
        self.stream = self.recognizer.create_stream()
        self.stream.set_option("language", self.language)
        self.seconds = 0.0  # audio fed to this stream
        self.written = 0  # tokens already handled
        self.begun = False  # something written in this dictation

    def audio(self, block, hold_from):
        """Feed audio. Text from `hold_from` seconds on waits: it may be the stop phrase."""
        if self.stream:
            self._decode(block)
            self._release(hold_from, self.seconds - HOLD_SECONDS, final=False)

    def stop(self, cut, done=lambda: None, send=False):
        """Finish the dictation, dropping what was said from `cut` seconds on.

        With `send`, press Enter once everything is written.
        """
        if self.stream:
            # Silence flushes the last words out of the model's look-ahead.
            self._decode(FLUSH_SILENCE)
            self.stream.input_finished()
            self._decode(b"")
            self._release(cut, math.inf, final=True)
            self.stream = None
            if send:
                self.enter()
        done()

    def discard(self):
        self.stream = None

    def _decode(self, block):
        samples = np.frombuffer(block, np.int16).astype(np.float32) / 32768
        self.seconds += len(samples) / RATE
        self.stream.accept_waveform(RATE, samples)
        while self.recognizer.is_ready(self.stream):
            self.recognizer.decode_stream(self.stream)

    def _release(self, cut, until, final):
        result = self.recognizer.get_result_all(self.stream)
        tokens, times = result.tokens, result.timestamps
        limit = math.inf if cut is None else cut + TOKEN_DELAY_SECONDS
        # A token starting with a space begins a new word; words are never split.
        starts = [i for i, token in enumerate(tokens) if i == 0 or token.startswith(" ")]
        bounds = list(zip(starts, starts[1:] + [len(tokens)]))
        if not final and tokens and self.seconds - times[-1] < PAUSE_SECONDS:
            del bounds[-HELD_WORDS:]
        end = self.written
        for first, after in bounds:
            if after <= end:
                continue
            if times[first] >= limit or times[after - 1] > until:
                break
            end = after
        text = sanitize("".join(tokens[self.written:end]))
        if not self.begun:
            text = self.leading.sub("", text).lstrip()
            # It may still turn out to be the start phrase: wait for the next word.
            if not final and f"{self.start_phrase} ".startswith(f"{_plain(text)} "):
                return
        if final:
            text = self.trailing.sub("", text)
        self.written = end
        if not text:
            return
        if not self.begun and self.wrote_before:
            text = " " + text
        self.begun = self.wrote_before = True
        self.write(text)
