"""Finds moments that are loud but quiet in chat.

It reads a one-value-per-second loudness envelope from low-rate mono audio and
never transcribes, so it is cheap enough to run on a live stream. Transcription
happens later, once, on the clip that actually fires.

The hard part is the silence trap: when a recording drops out and comes back,
the jump from silence looks bigger than any real reaction. The guards in
`check()` exist to reject that case.
"""
from __future__ import annotations

import array
import statistics
import subprocess
import wave
from pathlib import Path
from typing import Optional

BIN_S = 1.0              # one loudness sample per second
WINDOW_S = 180.0         # baseline: the last three minutes
MIN_BASELINE_BINS = 45   # refuse to score against too little history
ABS_FLOOR = 120.0        # below this the room is silent, not quiet
MIN_RISE = 1.35          # the peak must clearly beat the seconds before it


def decode_to_wav(ffmpeg: str, source: Path, wav: Path) -> None:
    """Shrink any media file to the 8 kHz mono audio this detector needs."""
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(source), "-vn",
                    "-ac", "1", "-ar", "8000", str(wav)], check=True, timeout=120)


def envelope(wav: Path) -> list[float]:
    """Loudness (RMS) of each second of a 16-bit mono wav file."""
    levels: list[float] = []
    with wave.open(str(wav), "rb") as w:
        per_bin = int(w.getframerate() * BIN_S)
        for _ in range(w.getnframes() // per_bin):
            samples = array.array("h")
            samples.frombytes(w.readframes(per_bin))
            levels.append((sum(v * v for v in samples) / len(samples)) ** 0.5)
    return levels


class AudioPulse:
    """Rolling loudness of one channel."""

    def __init__(self, z_threshold: float = 2.6):
        self.z_threshold = z_threshold
        self.env: list[float] = []

    def add(self, levels: list[float]) -> None:
        self.env.extend(levels)
        self.env = self.env[-int(WINDOW_S / BIN_S) * 2:]

    def check(self) -> Optional[dict]:
        """Describe a peak in the last five seconds, or return None."""
        n = int(WINDOW_S / BIN_S)
        recent = self.env[-5:]
        baseline = self.env[-(n + 5):-5]
        if len(baseline) < MIN_BASELINE_BINS:
            return None

        ordered = sorted(self.env)
        noise_floor = max(ordered[int(len(ordered) * 0.05)], 1e-6)
        base = statistics.median(baseline)
        spread = statistics.pstdev(baseline) or 1.0
        peak = max(recent)
        idx = len(self.env) - 5 + recent.index(peak)
        before = self.env[max(0, idx - 5):idx]
        run_up = statistics.median(before) if before else 0.0

        # Guard 1: the run-up must be real audio, not a hole in the recording.
        if run_up < noise_floor:
            return None
        # Guard 2: a long dropout drags the noise floor down to meet it, so guard
        # 1 misses it. Comparing with the room's normal level still catches it.
        if base > 0 and run_up < 0.25 * base:
            return None

        z = (peak - base) / spread
        rise = peak / max(run_up, noise_floor)
        if peak < ABS_FLOOR or z < self.z_threshold or rise < MIN_RISE:
            return None
        return {"z": z, "rise": rise, "peak": peak,
                "seconds_ago": float(len(self.env) - 1 - idx)}
