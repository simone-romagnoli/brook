"""Type a test sentence into the focused window after 5 seconds. Never presses Enter."""

import shutil
import subprocess
import time

TEXT = "Perché no? È così: città, €10"

if not shutil.which("xdotool"):
    raise SystemExit("xdotool not found. Install it with: sudo apt install xdotool")

for remaining in range(5, 0, -1):
    print(f"Focus the target window... {remaining}", flush=True)
    time.sleep(1)
subprocess.run(["xdotool", "type", "--clearmodifiers", "--", TEXT], check=True)
print(f"\nDone. The window should show exactly: {TEXT}")
