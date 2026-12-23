"""Self-check without microphone or window: uv run diagnostics/test_diagnostics.py"""

import json

import numpy as np
import vosk

import keywords
import mic_check


def count(needed, *texts):
    """Partial blocks; a trailing "." marks a final result."""
    blocks = [(text.removesuffix("."), text.endswith(".")) for text in texts]
    return keywords.count(blocks, "brook start", needed)


assert count(3, *["brook start"] * 5) == 1
assert count(2, "brook start", "", "brook start") == 0  # not consecutive
assert count(1, *["brook started"] * 3) == 0  # whole words only
assert count(1, "brook start", "", "brook start.") == 1  # one per utterance
assert count(1, "[unk] brook start.", "", "brook start") == 2  # two utterances
assert count(2, "brook start.", "brook start") == 0  # no streak across utterances

# A start clip also heard as stop, a missed stop clip, a stop phrase in normal speech.
texts = {"start": [[("brook start", False), ("brook stop", True)]], "stop": [[("", True)]]}
assert keywords.score(texts, [("brook stop", True)], "brook start", "brook stop", 1) == (
    0, 1, 0, 1, 1, 0)

tone = (np.sin(np.arange(32000) / 5) * 8000).astype(np.int16)
quiet = tone // 1000
assert mic_check.verdict(np.concatenate([quiet, tone])) == []
assert "clipping" in mic_check.verdict(np.clip(tone.astype(int) * 10, -32768, 32767))[0]
assert "quiet" in mic_check.verdict(quiet)[0]

# Real recognizer on silence: the grammar loads and nothing is detected.
model = keywords.load_model()
assert not keywords.missing_words(model, [keywords.START, keywords.STOP])
grammar = json.dumps([keywords.START, keywords.STOP, "[unk]"])
recognizer = vosk.KaldiRecognizer(model, 16000, grammar)
assert keywords.count(keywords.transcribe(recognizer, bytes(64000)), keywords.START, 1) == 0
print("OK")
