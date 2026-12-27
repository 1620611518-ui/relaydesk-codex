"""Local only. No model/API access."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dispatch as d


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(d, "PRICE_THROUGH", "2999-01-01"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.q = d.Board(self.path)
        self.plan = d.sample()
        self.addCleanup(lambda: self.q.close())

    def test_routes(self):
        n = self.q.add(self.plan)
        self.assertFalse(self.q.step())
        self.q.start(n)
        for _ in range(16):
            if not self.q.step():
                break
        b = self.q.batch(n)
        self.assertEqual(
            [x["state"] for x in b["tasks"]],
            ["review", "review", "handoff", "blocked", "done"],
        )
        self.assertEqual([x["tries"] for x in b["tasks"]], [1, 2, 3, 0, 0])
        report = self.q.export(n)
        self.assertIn("Codex", report)
        self.assertIn(">= 100", report)
        self.assertIn("失败", report)
        self.assertEqual(self.q.wallet()["used"], 0)
        self.assertFalse(self.q.step())

    def test_pause(self):
        n = self.q.add(self.plan)
        self.q.start(n)
        self.q.step()
        self.q.pause(n)
        self.assertFalse(self.q.step())
        self.q.start(n)
        self.assertTrue(self.q.step())
        self.assertEqual(self.q.batch(n)["tasks"][0]["tries"], 1)

    def test_reject(self):
        for k, v in [
            ("depends", [1]),
            ("args", ["x", "x"]),
            ("file", "../../x"),
            ("before", "x()"),
            ("cases", []),
            ("command", "run me"),
            ("goal", "sk-" + "S" * 22),
        ]:
            p = d.sample()
            p["tasks"][0][k] = v
            with self.assertRaises(ValueError, msg=k):
                self.q.add(p)

    def test_budget(self):
        n = self.q.add(d.for_live(self.plan), live=True)
        self.q.external(29999999)
        self.q.start(n)
        with patch.object(d, "generate") as gen:
            self.q.step()
            gen.assert_not_called()
        self.assertEqual(self.q.batch(n)["status"], "budget")
        self.assertEqual(self.q.wallet()["held"], 0)

    def test_interrupted(self):
        n = self.q.add(d.for_live(self.plan), live=True)
        self.q.start(n)
        with (
            patch.object(d, "generate", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.q.step()
        self.q.close()
        self.q = d.Board(self.path)
        self.assertEqual(self.q.batch(n)["status"], "uncertain")
        self.assertEqual(self.q.wallet()["held"], d.RESERVE)
        self.assertFalse(self.q.step())
        with self.assertRaises(ValueError):
            self.q.start(n)

    def test_usage(self):
        p = d.for_live(self.plan)
        n = self.q.add(p, live=True)
        self.q.start(n)
        with patch.object(
            d, "generate", return_value=("0 if x >= 100 else 6", 100, 10)
        ):
            self.q.step()
        self.assertEqual(self.q.wallet()["used"], 280)
        self.assertEqual(self.q.wallet()["held"], 0)
        self.assertEqual(self.q.batch(n)["tasks"][0]["state"], "review")

    def test_pause_during_call_then_power_loss(self):
        n = self.q.add(d.for_live(self.plan), True)
        self.q.start(n)

        def crash(*_):
            self.q.pause(n)
            raise KeyboardInterrupt()

        with (
            patch.object(d, "generate", side_effect=crash),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.q.step()
        self.q.close()
        self.q = d.Board(self.path)
        self.assertEqual(self.q.batch(n)["status"], "uncertain")
        self.assertEqual(self.q.wallet()["held"], 50000)
        with self.assertRaises(ValueError):
            self.q.start(n)

    def test_budget_before_each_retry(self):
        n = self.q.add(d.for_live(self.plan), True)
        self.q.external(d.LIMIT - d.RESERVE)
        self.q.start(n)
        with patch.object(d, "generate", return_value=("6", 100, 10)) as gen:
            self.q.step()
            self.q.step()
            self.assertEqual(gen.call_count, 1)
        self.assertEqual(self.q.batch(n)["status"], "budget")

    def test_month_change(self):
        self.q.external(100)
        with patch.object(d, "month", return_value="2100-02"):
            self.assertEqual(self.q.wallet()["left"], d.LIMIT)

    def test_all_hour_pairs(self):
        for start in range(24):
            for end in range(24):
                variables = dict(start=start, end=end)
                actual = d.calculate("(end - start) % 24", variables)
                expect = (end if end >= start else end + 24) - start
                self.assertEqual(actual, expect)
                self.assertEqual(
                    d.calculate("hours * 3", dict(hours=actual)), 3 * expect
                )

    def test_avoid_duplicate_calls_while_paused(self):
        n = self.q.add(d.for_live(self.plan), True)
        self.q.start(n)

        def pause(*_):
            self.q.pause(n)
            with self.assertRaises(ValueError):
                self.q.start(n)
            return "6", 100, 10

        with patch.object(d, "generate", side_effect=pause):
            self.q.step()
        self.assertEqual(self.q.batch(n)["status"], "paused")

    def test_summary_excludes_input(self):
        n = self.q.add(self.plan)
        self.q.start(n)
        while self.q.step():
            pass
        self.assertNotIn("[8, 8]", self.q.export(n, True))
        self.assertNotIn("duration.py", self.q.export(n, True))

    def test_untrusted(self):
        for x in [
            '__import__("os")',
            "exec(1)",
            "x.__class__",
            "[x]*200",
            "x ** 10000",
            "x/0",
            "(x:=3)",
            "y",
            "True or x()",
        ]:
            with self.assertRaises(ValueError, msg=x):
                d.calculate(x, {"x": 1})
        self.assertIs(d.calculate("x < 2 and x >= 0", {"x": 1}), True)
        self.assertFalse(d.check(d.sample()["tasks"][0], "False")[0])

    @unittest.skipUnless(d.relay.EXE.is_file(), "Optional OpenCode CLI not installed")
    def test_relay(self):
        import relay

        answer = relay.opencode(
            "demo task 100", lambda: '{"expr":"0 if x >= 100 else 6"}'
        )
        self.assertEqual(json.loads(answer)["expr"], "0 if x >= 100 else 6")


if __name__ == "__main__":
    unittest.main()
