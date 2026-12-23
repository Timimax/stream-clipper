"""Simulate a 10-minute stream and plot the detector's z-score.

The chat here is SYNTHETIC (random but seeded), made only to show the detector
reacting to a burst. It is not real stream data.  Run: python demo.py
"""
import random
from unittest import mock

from stream_clipper import chat_detector as detect

random.seed(7)
PLAIN = ["same", "true", "ok then", "lol", "what game is this", "nice", "gg"]
HYPE = ["LMAO NO WAY", "clip it", "WTF", "KEKW", "holy", "bro what"]

t = [1_000_000.0]
with mock.patch.object(detect.time, "time", lambda: t[0]):
    pulse = detect.ChatPulse(z_threshold=3.0, min_messages=8)
    times, zs, fired = [], [], []
    for sec in range(600):
        burst = 420 <= sec < 428            # an 8-second hype burst at t=420s
        n = random.randint(4, 6) if burst else random.choice([0, 1, 1, 2])
        for _ in range(n):
            pulse.add_message(random.choice(HYPE if burst else PLAIN))
        t[0] += 1
        s = pulse.stats()
        times.append(sec)
        zs.append(s["z"] if s["z"] is not None else float("nan"))
        if pulse.check():
            fired.append(sec)

print("seconds where the detector fired:", fired)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

fig, ax = plt.subplots(figsize=(8, 3.2))
ax.plot(times, zs, lw=1.2)
ax.axhline(3.0, ls="--", lw=1, color="gray")
ax.text(155, 3.4, "z threshold = 3.0", fontsize=8, color="gray")
for f in fired[:1]:
    ax.axvline(f, color="tab:red", lw=1)
ax.axvspan(420, 428, alpha=0.15, color="tab:red", label="hype burst (simulated)")
ax.set_xlabel("seconds into simulated stream")
ax.set_ylabel("z-score vs rolling baseline")
ax.set_title("Detector stays quiet on normal chat, fires on the burst (synthetic data)")
ax.legend(loc="upper left", fontsize=8)
fig.tight_layout()
fig.savefig("results/zscore_simulation.png", dpi=150)
print("saved results/zscore_simulation.png")
