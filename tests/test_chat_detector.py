"""Tests for the chat-velocity detector. Run: python -m unittest discover -s tests -v

Time is faked so the tests run instantly and deterministically.
"""
import unittest
from unittest import mock

from stream_clipper import chat_detector as detect


class Clock:
    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def make_pulse(clock):
    with mock.patch.object(detect.time, "time", clock):
        return detect.ChatPulse(z_threshold=3.0, min_messages=8)


def feed_quiet_chat(pulse, clock, seconds, msgs_per_sec=1):
    """Ordinary chat: one plain message per second."""
    for _ in range(seconds):
        for _ in range(msgs_per_sec):
            pulse.add_message("just chatting about the game")
        clock.advance(1)


class DetectorTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        patcher = mock.patch.object(detect.time, "time", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pulse = detect.ChatPulse(z_threshold=3.0, min_messages=8)

    def test_silent_during_first_two_minutes(self):
        feed_quiet_chat(self.pulse, self.clock, 60)
        for _ in range(30):
            self.pulse.add_message("POG POG POG")
        self.assertIsNone(self.pulse.check(), "must not fire before baseline exists")

    def test_fires_on_real_burst_after_baseline(self):
        feed_quiet_chat(self.pulse, self.clock, 300)
        for _ in range(40):
            self.pulse.add_message("LMAO NO WAY clip it")
        spike = self.pulse.check()
        self.assertIsNotNone(spike)
        self.assertGreaterEqual(spike.z, 3.0)
        self.assertGreater(spike.signal["clip"], 0.5)

    def test_steady_chat_does_not_fire(self):
        feed_quiet_chat(self.pulse, self.clock, 300)
        self.assertIsNone(self.pulse.check())

    def test_sub_gift_burst_is_not_a_moment(self):
        feed_quiet_chat(self.pulse, self.clock, 300)
        for _ in range(40):
            self.pulse.add_message("someone is gifting 10 Tier 1 Subs to the community!")
        self.assertIsNone(self.pulse.check(), "bot announcements must not count")

    def test_hype_messages_weigh_more_than_plain_ones(self):
        self.assertGreater(detect.message_weight("LMAO NO WAY"),
                           detect.message_weight("ok then"))
        self.assertLessEqual(detect.message_weight("POG LMAO WTF!!! ???"), 2.5)

    def test_baseline_ignores_outliers(self):
        """Median + MAD: one huge burst in history must not deafen the detector."""
        feed_quiet_chat(self.pulse, self.clock, 200)
        for _ in range(200):                      # a big earlier burst
            self.pulse.add_message("KEKW")
        feed_quiet_chat(self.pulse, self.clock, 100)
        stats = self.pulse.stats()
        self.assertTrue(stats["ready"])
        self.assertLess(stats["mean"], 3.0, "median baseline should stay near 1 msg/s")


if __name__ == "__main__":
    unittest.main()
