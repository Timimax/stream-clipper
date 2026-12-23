"""Chat-velocity moment detection.

Twitch/Kick chat is a crowd-sourced highlight detector: when something great
happens, message rate spikes. We track a weighted messages-per-second rate,
compare it to a rolling baseline for that channel, and fire when the z-score
crosses a threshold. Hype-signal messages (emote spam, caps, "CLIP IT") are
weighted up so a hype burst outranks ordinary chatter of the same volume.
"""
from __future__ import annotations

import math
import statistics
import time
from collections import deque
from dataclasses import dataclass
from typing import Optional

HYPE_TERMS = (
    "lul", "lmao", "lmfao", "omeg", "kekw", "pog", "icant", "wtf", "no way",
    "clip it", "clip that", "clipped", "insane", "holy", "nahh", "bro what",
    "what the", "dead", "crying", "cooked", "aura", "\U0001f480", "\U0001f602",
    "\U0001f923", "?!",
)


# What chat SAYS, not just how much of it there is. Volume alone can't tell a
# room laughing at each other (which the judge now scores ~4) from something
# genuinely notable. These are free to evaluate — the messages are already in
# memory — and reading them lets us skip a moment before paying for capture,
# transcription and a judge call.
LAUGH_TERMS = (
    "lmao", "lmfao", "lol", "haha", "kekw", "lul", "omegalul", "icant",
    "crying", "dead", "😂", "🤣", "💀",
)
# Chat literally asking for a clip is the single strongest signal available.
CLIP_TERMS = ("clip it", "clip that", "clipped", "someone clip", "clip this")
# Shock / something-happened, as opposed to amusement.
SHOCK_TERMS = (
    "no way", "nah", "what the", "bro what", "did he", "did she", "he said",
    "she said", "wtf", "oh my", "omg", "hold on", "wait what", "exposed",
    "fr?", "for real", "👀", "😨", "😭",
)


# Messages the platform wrote, not the room. Sub-gift announcements and OBS
# scene-change notices arrive in bursts, so a ten-sub gift looks like a chat
# spike with no moment behind it. On a small chat these dominate.
#
# Keep these patterns specific: a person typing "gifted my friend a sub" must
# survive. Every entry is a fixed phrase the platform emits verbatim.
NOISE_PATTERNS = (
    "is gifting",              # "X is gifting 5 Tier 1 Subs to Y's community!"
    "gifted a tier",           # "X gifted a Tier 1 sub to Y!"
    "tier 1 sub",              # covers both gift shapes
    "scene switched to",       # OBS scene-change notice
    "subscribed at tier",
    "is now live",
    "has just raided",
    "thanks for the raid",
)


def is_noise_message(text: str) -> bool:
    """True for platform/bot lines that should not count as chat velocity.

    Shared by the live detector and the offline sweep so they always agree.
    """
    low = (text or "").lower()
    return any(p in low for p in NOISE_PATTERNS)


def classify_chat(texts: list[str]) -> dict:
    """Fractions of recent chat matching each intent. Cheap string work."""
    if not texts:
        return {"laugh": 0.0, "clip": 0.0, "shock": 0.0, "n": 0}
    laugh = clip = shock = 0
    for t in texts:
        low = t.lower()
        if any(k in low for k in CLIP_TERMS):
            clip += 1
        if any(k in low for k in SHOCK_TERMS):
            shock += 1
        if any(k in low for k in LAUGH_TERMS):
            laugh += 1
    n = len(texts)
    return {"laugh": laugh / n, "clip": clip / n, "shock": shock / n, "n": n}


@dataclass
class Spike:
    ts: float
    z: float
    rate: float          # weighted msgs/sec over the last 10s
    raw_count: int       # unweighted messages in the last 10s
    sample: str          # recent chat messages, newline-joined
    signal: Optional[dict] = None  # classify_chat() of the sample


def message_weight(text: str) -> float:
    t = text.strip()
    low = t.lower()
    w = 1.0
    for term in HYPE_TERMS:
        if term in low:
            w += 0.8
            break
    if len(t) >= 4 and t.isupper():
        w += 0.5
    if "?" * 3 in t or "!" * 3 in t:
        w += 0.3
    return min(w, 2.5)


class ChatPulse:
    BASELINE_WINDOW = 600   # max seconds of history the baseline looks back over
    BIN = 10                # seconds per bin
    CURRENT_WINDOW = 10     # the "now" window compared against baseline
    LAG = 30                # baseline ends here, so the spike itself isn't in it
    MIN_BASELINE_SPAN = 120 # need this much real history before firing at all

    def __init__(self, z_threshold: float, min_messages: int):
        self.z_threshold = z_threshold
        self.min_messages = min_messages
        self.events: deque[tuple[float, float]] = deque()   # (ts, weight)
        self.recent_text: deque[str] = deque(maxlen=40)
        self.started_at = time.time()

    def reset(self) -> None:
        self.events.clear()
        self.recent_text.clear()
        self.started_at = time.time()

    def add_message(self, text: str) -> None:
        # Dropped before it reaches the rate window, so a sub-gift burst cannot
        # manufacture a spike, and before recent_text, so the sample passed to the
        # judge is what the room said.
        if is_noise_message(text):
            return
        now = time.time()
        self.events.append((now, message_weight(text)))
        self.recent_text.append(text[:200])
        cutoff = now - self.BASELINE_WINDOW
        while self.events and self.events[0][0] < cutoff:
            self.events.popleft()

    def stats(self) -> dict:
        """What check() is seeing right now, without firing anything.

        A channel whose chat connection has died looks exactly like a channel
        that is not spiking: no log lines either way. Logging this periodically
        tells the two apart.

        Keys: msgs_10s (raw count in the current window), rate (weighted
        msgs/sec), mean/std (the baseline it is compared against), z, span
        (seconds of usable history), ready (whether it CAN fire yet), total
        (events held). z/mean/std are None until the baseline is mature.
        """
        now = time.time()
        cur_cut = now - self.CURRENT_WINDOW
        cur_weight = 0.0
        cur_count = 0
        for ts, w in reversed(self.events):
            if ts < cur_cut:
                break
            cur_weight += w
            cur_count += 1
        out = {
            "msgs_10s": cur_count,
            "rate": cur_weight / self.CURRENT_WINDOW,
            "total": len(self.events),
            "mean": None, "std": None, "z": None,
            "span": 0.0, "ready": False,
        }
        if not self.events:
            return out
        base = self._baseline(now)
        if base is None:
            out["span"] = max(0.0, (now - self.LAG)
                              - max(now - self.BASELINE_WINDOW,
                                    self.events[0][0], self.started_at))
            return out
        mean, std, span = base
        out.update(mean=mean, std=std, span=span, ready=True,
                   z=(out["rate"] - mean) / std)
        return out

    def _baseline(self, now: float) -> Optional[tuple[float, float, float]]:
        """(mean, std, span) of the lagged baseline window, or None if too young."""
        base_end = now - self.LAG
        base_start = max(now - self.BASELINE_WINDOW, self.events[0][0],
                         self.started_at)
        span = base_end - base_start
        if span < self.MIN_BASELINE_SPAN:
            return None
        n_bins = max(int(span // self.BIN), 1)
        bins: dict[int, float] = {}
        for ts, w in self.events:
            if base_start <= ts < base_end:
                idx = int((ts - base_start) // self.BIN)
                if idx < n_bins:
                    bins[idx] = bins.get(idx, 0.0) + w
        rates = [bins.get(i, 0.0) / self.BIN for i in range(n_bins)]
        # Median + MAD, not mean + standard deviation. The first version raised
        # its own firing bar whenever the stream got busy, so it went deaf when
        # the stream was most worth watching. Across 3,757 logged readings,
        # 97.8% of the samples that had enough messages were blocked purely by
        # the z-score, and the bar was 13.5x higher on busy chat than on quiet.
        #
        # Most of that came from the dispersion term, so swapping only the
        # centre was not enough. MAD x 1.4826 is the standard scaling that makes
        # it comparable to a standard deviation, so z_threshold keeps its meaning.
        mean = statistics.median(rates)
        mad = statistics.median([abs(r - mean) for r in rates])
        std = mad * 1.4826
        std = max(std, 0.05, mean * 0.25)  # floor so quiet chats don't over-fire
        return mean, std, span

    def check(self) -> Optional[Spike]:
        now = time.time()
        if not self.events:
            return None

        cur_cut = now - self.CURRENT_WINDOW
        cur_weight = 0.0
        cur_count = 0
        for ts, w in reversed(self.events):
            if ts < cur_cut:
                break
            cur_weight += w
            cur_count += 1
        rate = cur_weight / self.CURRENT_WINDOW

        # Baseline spans only the history we actually observed. Using the full
        # BASELINE_WINDOW right after connecting would pad the mean with empty
        # bins and inflate every z-score, firing false moments on every join.
        # (Shared with stats() via _baseline so the two can never disagree —
        # the tests guard this windowing.)
        base = self._baseline(now)
        if base is None:
            return None
        mean, std, _span = base

        z = (rate - mean) / std
        if z >= self.z_threshold and cur_count >= self.min_messages:
            texts = list(self.recent_text)
            # `signal` must be set: a later step reads it to skip laughter-only
            # spikes before paying for capture and transcription.
            return Spike(ts=now, z=z, rate=rate, raw_count=cur_count,
                         sample="\n".join(texts),
                         signal=classify_chat(texts))
        return None
