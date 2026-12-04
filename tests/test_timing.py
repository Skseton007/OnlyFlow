import unittest

from onlyflow import timing


class TimingTest(unittest.TestCase):
    def test_report_numbers_dictations_and_lists_network(self):
        first, second = timing.Timeline(), timing.Timeline()
        self.assertEqual(second.number, first.number + 1)
        timing.use(second)
        with second.step("voice"):
            timing.network("api.groq.com: reused connection, upload 0.01s (40 KB), server 0.30s")
        second.add("paste", 0.05)
        report = second.report(0.5)
        self.assertIn(f"#{second.number} since start", report)
        self.assertIn("voice", report)
        self.assertIn("reused connection", report)
        self.assertIn("release->text 0.50s", report)
        timing.use(None)

    def test_network_outside_a_step_is_ignored(self):
        tl = timing.Timeline()
        timing.use(tl)
        timing.network("x")
        timing.use(None)
        self.assertEqual(tl.steps, [])


if __name__ == "__main__":
    unittest.main()
