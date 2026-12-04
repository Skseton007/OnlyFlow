import unittest

import numpy as np

from onlyflow.stt import SPECIALIST_CHUNK_SECONDS, Transcriber, split_at_pauses, trim_silence


class TrimSilenceTest(unittest.TestCase):
    def test_trims_only_the_ends(self):
        rate = 16000
        quiet = np.zeros(rate, np.float32) + 1e-4
        word = (0.3 * np.sin(np.linspace(0, 2000, rate // 2))).astype(np.float32)
        audio = np.concatenate([quiet, word, quiet, word, quiet])  # 1 s pause in the middle must survive
        out = trim_silence(audio)
        self.assertAlmostEqual(out.size / rate, 0.5 + 1.0 + 0.5 + 2 * 0.35, delta=0.05)


class SplitAtPausesTest(unittest.TestCase):
    def test_short_audio_is_not_split(self):
        audio = np.ones(16000 * 10, np.float32) * 0.1
        self.assertEqual(len(split_at_pauses(audio, SPECIALIST_CHUNK_SECONDS)), 1)

    def test_long_audio_is_cut_at_quiet_points_and_loses_nothing(self):
        rate = 16000
        audio = np.ones(rate * 55, np.float32) * 0.3
        for sec in (10.5, 21.5, 33, 44):  # a quiet 0.3 s pause roughly every 11 s
            audio[int(sec * rate):int((sec + 0.3) * rate)] = 0.0
        parts = split_at_pauses(audio, SPECIALIST_CHUNK_SECONDS)
        self.assertGreaterEqual(len(parts), 4)
        self.assertEqual(sum(p.size for p in parts), audio.size)
        self.assertTrue(all(p.size <= 15 * rate for p in parts))
        # every cut landed inside one of the silent gaps, never in the middle of "speech"
        edge = 0
        for p in parts[:-1]:
            edge += p.size
            self.assertEqual(float(audio[edge - 100:edge + 100].max()), 0.0)


class SparseOutputTest(unittest.TestCase):
    def test_sparse_transcripts_are_detected(self):
        self.assertTrue(Transcriber._too_short("", 24.0))
        self.assertTrue(Transcriber._too_short("hello world", 20.0))
        self.assertFalse(Transcriber._too_short("a b c d e f", 9.3))      # slow but plausible
        self.assertFalse(Transcriber._too_short("", 3.0))                # too short a clip to judge
        self.assertFalse(Transcriber._too_short("one two three", 8.0, words_per_second=0.4, min_seconds=10.0))


if __name__ == "__main__":
    unittest.main()
