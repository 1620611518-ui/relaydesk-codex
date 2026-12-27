"""Review the fictitious handoff independently of the running desk."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dispatch as d


class Recheck(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((ROOT / "examples/recheck-4.json").read_text("utf8"))
        self.tasks = self.plan["tasks"]

    def test_full_review_queue(self):
        for original, updated in zip(d.sample()["tasks"][:4], self.tasks):
            for case in original["cases"]:
                self.assertIn(case, updated["cases"])
        self.assertEqual(sum(len(t.get("cases", [])) for t in self.tasks), 21)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(d, "generate") as generate,
        ):
            board = d.Board(Path(tmp))
            try:
                n = board.add(self.plan)
                board.start(n)
                for _ in range(10):
                    if not board.step():
                        break
                states = [t["state"] for t in board.batch(n)["tasks"]]
                self.assertEqual(states, ["review"] * 4 + ["done"])
                generate.assert_not_called()
            finally:
                board.close()

    def test_zero_length_booking(self):
        booking = self.tasks[1]
        self.assertFalse(d.check(booking, booking["before"])[0])
        intervals = [(a, b) for a in range(7) for b in range(a, 7)]
        for a, b in intervals:
            for c, e in intervals:
                actual = d.calculate(booking["answers"][0], dict(a=a, b=b, c=c, d=e))
                self.assertIs(actual, bool(set(range(a, b)).intersection(range(c, e))))

    def test_duration_and_cost_together(self):
        duration, cost = self.tasks[2:4]
        for start in range(24):
            for end in range(24):
                hours = d.calculate(duration["answers"][0], dict(start=start, end=end))
                total = d.calculate(cost["answers"][0], dict(hours=hours))
                expected = end - start if end >= start else 24 - start + end
                self.assertEqual((hours, total), (expected, 3 * expected))
