import array
import tempfile
import unittest
import wave
from pathlib import Path

from stream_clipper.audio_detector import AudioPulse, envelope

ROOM = [1000 + (i % 7) * 20 for i in range(120)]   # ordinary, slightly varying room


def check(levels):
    pulse = AudioPulse()
    pulse.add(levels)
    return pulse.check()


class AudioDetectorTests(unittest.TestCase):
    def test_fires_on_a_loud_reaction(self):
        hit = check(ROOM + [4000, 3800, 1100])
        self.assertIsNotNone(hit)
        self.assertEqual(hit["seconds_ago"], 2.0)

    def test_steady_room_does_not_fire(self):
        self.assertIsNone(check(ROOM))

    def test_needs_history_first(self):
        self.assertIsNone(check(ROOM[:30] + [4000]))

    def test_recording_coming_back_from_a_dropout_does_not_fire(self):
        self.assertIsNone(check(ROOM[:70] + [2.0] * 40 + [3000]))

    def test_envelope_reads_one_level_per_second(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
                w.writeframes(array.array("h", [100] * 8000 + [900] * 8000).tobytes())
            self.assertEqual(envelope(path), [100.0, 900.0])


if __name__ == "__main__":
    unittest.main()
