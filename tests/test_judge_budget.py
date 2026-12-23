import unittest

from stream_clipper.judge_budget import JudgeBudget, JudgeUnavailable, call_cost

MODEL = "claude-haiku-4-5"


class JudgeBudgetTests(unittest.TestCase):
    def test_cached_input_costs_a_tenth(self):
        self.assertAlmostEqual(call_cost(MODEL, input_tokens=1_000_000), 1.00)
        self.assertAlmostEqual(call_cost(MODEL, cache_read=1_000_000), 0.10)

    def test_unknown_model_is_never_free(self):
        self.assertGreater(call_cost("some-new-model", input_tokens=1000), 0)

    def test_stops_at_the_cap(self):
        budget = JudgeBudget(":memory:", daily_cap_usd=0.50)
        budget.check()
        budget.record(MODEL, output_tokens=100_000)   # $0.50
        with self.assertRaises(JudgeUnavailable):
            budget.check()

    def test_zero_turns_the_cap_off(self):
        budget = JudgeBudget(":memory:", daily_cap_usd=0)
        budget.record(MODEL, output_tokens=1_000_000)
        budget.check()


if __name__ == "__main__":
    unittest.main()
