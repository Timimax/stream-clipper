"""Records what each AI judge call cost and stops when the daily cap is reached.

A capped clip raises `JudgeUnavailable`, so the pipeline parks it to be scored
later. Returning "no score" instead would have thrown away good clips.
"""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime

# US dollars per million tokens: (input, output). Check the provider's current prices.
PRICES_PER_MTOK = {"claude-haiku-4-5": (1.00, 5.00)}
CACHE_WRITE_MULT = 1.25
CACHE_READ_MULT = 0.10


class JudgeUnavailable(Exception):
    """The judge could not run. The clip is not bad; try it again later."""


def call_cost(model: str, input_tokens: int = 0, cache_write: int = 0,
              cache_read: int = 0, output_tokens: int = 0) -> float:
    """Cost of one call in US dollars.

    An unknown model is priced at the dearest known rate, not zero. Zero would
    make the run look free and let the cap run forever.
    """
    price_in, price_out = PRICES_PER_MTOK.get(model) or max(PRICES_PER_MTOK.values())
    return (input_tokens * price_in
            + cache_write * price_in * CACHE_WRITE_MULT
            + cache_read * price_in * CACHE_READ_MULT
            + output_tokens * price_out) / 1_000_000


class JudgeBudget:
    def __init__(self, db_path: str, daily_cap_usd: float):
        self.daily_cap_usd = daily_cap_usd
        self.db = sqlite3.connect(db_path)
        self.db.execute("CREATE TABLE IF NOT EXISTS api_usage "
                        "(ts REAL NOT NULL, model TEXT NOT NULL, cost_usd REAL NOT NULL)")

    def record(self, model: str, **tokens: int) -> float:
        cost = call_cost(model, **tokens)
        with self.db:
            self.db.execute("INSERT INTO api_usage VALUES (?, ?, ?)", (time.time(), model, cost))
        return cost

    def spent_today(self) -> float:
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        return self.db.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM api_usage WHERE ts >= ?",
                               (midnight,)).fetchone()[0]

    def check(self) -> None:
        """Call before every judge request. A cap of 0 turns the limit off."""
        spent = self.spent_today()
        if self.daily_cap_usd > 0 and spent >= self.daily_cap_usd:
            raise JudgeUnavailable(f"daily cap reached: ${spent:.2f} of ${self.daily_cap_usd:.2f}")
