"""Record 5 seconds, print the levels, and play them back. Nothing is saved."""

import subprocess

import numpy as np

from common import RATE, microphone

SECONDS = 5


def levels(samples):
    """Peak, speech and noise level in dBFS, and the percentage of clipped samples."""
    x = samples.astype(np.float64)
    frames = x[: len(x) // 1600 * 1600].reshape(-1, 1600)  # 100 ms
    rms = frames.std(axis=1)

    def db(value):
        return 20 * np.log10(max(value, 1) / 32768)

    return (db(np.abs(x).max()), db(np.percentile(rms, 95)), db(np.percentile(rms, 10)),
            (np.abs(x) >= 32700).mean() * 100)


def verdict(samples):
    _, speech, noise, clipped = levels(samples)
    problems = []
    if clipped > 0.1:
        problems.append("clipping: lower the microphone volume")
    if speech < -35:
        problems.append("too quiet: raise the volume, or speak closer to the microphone")
    elif noise > -40:
        problems.append("noisy background: lower the volume or find a quieter place")
    return problems


def main():
    input("Press Enter, stay silent for 1 s, then speak normally until the end.")
    with microphone() as read:
        sources = subprocess.run(["pactl", "list", "short", "sources"], check=True,
                                 capture_output=True, text=True).stdout.splitlines()
        outputs = subprocess.run(["pactl", "list", "short", "source-outputs"], check=True,
                                 capture_output=True, text=True).stdout.splitlines()
        used = {line.split("\t")[1] for line in outputs}
        names = [line.split("\t")[1] for line in sources if line.split("\t")[0] in used]
        print(f"Recording {SECONDS} s from: {', '.join(names) or 'unknown'}", flush=True)
        data = read(SECONDS)
    samples = np.frombuffer(data, np.int16)
    peak, speech, noise, clipped = levels(samples)
    print(f"peak {peak:.1f} dBFS | speech {speech:.1f} dBFS | noise {noise:.1f} dBFS | "
          f"clipped {clipped:.1f}%")
    print("Verdict:", "; ".join(verdict(samples)) or f"OK ({RATE} Hz mono)")
    print("Playing it back...", flush=True)
    # pacat ships with parec; the audio goes through a pipe and never touches the disk.
    subprocess.run(["pacat", "--playback", "--raw", "--format=s16le", f"--rate={RATE}",
                    "--channels=1"], input=data, check=True)


if __name__ == "__main__":
    main()
