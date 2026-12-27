"""No network model requests. Use only temporary SQLite files and local loopback."""

import hmac
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desk
import dispatch as d
import delegation as m


def task(i):
    return dict(
        title=f"加 {i}",
        file=f"sum{i}.py",
        goal=f"整数加 {i}",
        args=["x"],
        before="x",
        cases=[[0, i], [1, i + 1]],
    )


class Delegation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = desk.Desk(Path(temp.name))
        self.b = self.app.board
        self.addCleanup(self.b.close)
        self.start_patch(patch.object(d, "PRICE_THROUGH", "2999-01-01"))
        self.start_patch(patch.object(d.vault, "read", return_value=True))
        self.start_patch(patch.object(d.relay, "EXE", Path(__file__)))
        self.api = self.start_patch(
            patch.object(d.team, "api", side_effect=AssertionError("No API allowed"))
        )
        self.worker = self.start_patch(
            patch.object(
                m, "invoke", side_effect=AssertionError("No outgoing call allowed")
            )
        )
        self.files = {"test.py": "x = 1\nreturn x\n"}

    def start_patch(self, p):
        self.addCleanup(p.stop)
        return p.start()

    def tearDown(self):
        self.api.assert_not_called()

    def submit(self, rounds=1):
        return m.command(
            self.b,
            "delegate_task",
            dict(
                title="两个任务",
                tasks=[task(1), task(2)],
                mode="flash",
                max_rounds=rounds,
            ),
        )

    def start(self):
        q = self.app.action("/quote", dict(id=1))
        self.app.action("/start", dict(id=1, confirm=q["confirm"]))
        return q

    def once(self, raw):
        self.worker.side_effect = [(raw, (100, 10))]
        self.assertTrue(self.b.step(self.app.lock))
        return self.b.batch(1)

    def test_offline(self):
        s = m.prepare(self.b, "offline", "加法", tasks=[dict(task(1), answers=["x+1"])])
        self.assertEqual(s["status"], "running")
        while self.b.step():
            pass
        self.assertEqual(
            m.results(self.b.batch(1), "all")["items"][0]["candidate"], "x+1"
        )
        self.assertEqual(self.b.wallet()["used"], 0)
        self.worker.assert_not_called()

    def test_no_send_and_dedup(self):
        self.assertTrue(self.submit()["needs_local_approval"])
        self.assertTrue(self.submit(3)["duplicate"])
        self.assertEqual(len(self.b.all()), 1)
        self.assertFalse(self.b.step())
        for payload in (dict(id=1), dict(id=1, confirm="send-1")):
            with self.assertRaises(ValueError):
                self.app.action("/start", payload)
        q = self.app.action("/quote", dict(id=1))
        self.assertEqual((q["max_calls"], q["reserve_micro"]), (1, 50000))
        with (
            patch("desk.time.monotonic", return_value=10**12),
            self.assertRaises(ValueError),
        ):
            self.app.action("/start", dict(id=1, confirm=q["confirm"]))
        self.worker.assert_not_called()

    def test_atomic_retry_ledger_and_pause(self):
        self.submit(3)
        self.assertEqual(self.start()["reserve_micro"], 150000)

        def paused(body):
            self.assertEqual(self.b.wallet()["held"], 50000)
            self.b.pause(1)
            return '{"1":"x+1","2":"x"}', (100, 10)

        self.worker.side_effect = paused
        self.b.step(self.app.lock)
        self.assertEqual(self.b.batch(1)["status"], "paused")
        self.assertFalse(self.b.step())
        q = self.start()
        self.assertEqual(q["reserve_micro"], 100000)
        b = self.once('{"2":"x+2"}')
        self.assertEqual([r["sent"] for r in b["group_usage"]], [["1", "2"], ["2"]])
        self.assertEqual([t["tries"] for t in b["tasks"]], [1, 2])
        self.assertEqual(m.results(b, "issues")["items"], [])
        self.assertEqual(self.b.wallet()["held"], 0)
        self.assertEqual(self.b.wallet()["used"], 560)
        self.assertEqual(m.status(b)["estimated_cny"], 0.00056)
        self.assertEqual(b["status"], "finished")

    def test_budget(self):
        self.submit(3)
        self.b.external(d.LIMIT - 149999)
        with self.assertRaises(ValueError):
            self.start()
        self.b.external(0)
        self.start()
        self.b.external(d.LIMIT)
        self.assertFalse(self.b.step())
        self.assertEqual(self.b.batch(1)["status"], "budget")
        self.worker.assert_not_called()

    def test_expired_price(self):
        self.submit()
        self.start()
        with patch.object(d, "PRICE_THROUGH", "2000-01-01"):
            self.assertFalse(self.b.step())
        self.worker.assert_not_called()
        self.assertEqual(self.b.wallet()["held"], 0)

    def test_unknown_bill(self):
        self.submit(3)
        self.start()
        self.worker.side_effect = TimeoutError()
        self.assertFalse(self.b.step())
        self.assertEqual(self.b.wallet()["held"], 50000)
        self.assertEqual(self.b.batch(1)["status"], "uncertain")
        self.b.reconcile(1, 755)
        b = self.b.batch(1)
        self.assertEqual(m.status(b)["estimated_cny"], 0.000755)
        self.assertEqual(b["status"], "finished")
        self.assertFalse(self.b.step())
        self.assertEqual(self.worker.call_count, 1)

    def test_reject_shadowed_json_and_no_replay(self):
        self.submit(3)
        self.start()
        for raw in [
            '{"1":"x","1":"x+1"}',
            '{"1":"x+1","3":"x+2"}',
            '{"1":"print(x)","2":"x+1"}',
        ]:
            b = self.once(raw)
        self.assertEqual(m.status(b)["counts"], {"handoff": 2})
        self.assertFalse(self.b.step())
        self.assertEqual(self.worker.call_count, 3)
        self.assertEqual(m.results(b, "issues")["items"][0]["cases"], task(1)["cases"])

    def test_resolution_is_atomic_and_checked(self):
        self.submit()
        self.start()
        b = self.once("{}")

        def resolve(*checks):
            return m.command(
                self.b,
                "delegate_review",
                dict(mode="resolve", batch_id=1, checks=list(checks)),
            )

        a = dict(task_id=1, expr="x+1", cases=[[2, 3]])
        c = dict(task_id=2, expr="x+2", cases=[[2, 4]])
        for bad in [
            dict(c, cases=[[1, 3]]),
            dict(c, cases=[[2, 3]]),
            dict(c, expr="x*2"),
            dict(c, expr="open(x)"),
            a,
        ]:
            with self.assertRaises(ValueError):
                resolve(a, bad)
            self.assertEqual(b, self.b.batch(1))
        self.assertTrue(resolve(a, c)["updated"])
        self.assertFalse(resolve(a, c)["updated"])
        with self.assertRaises(ValueError):
            resolve(dict(a, expr="1+x"))
        final = self.b.batch(1)
        self.assertEqual(final["tasks"][0]["history"], b["tasks"][0]["history"])
        self.assertEqual(final["group_usage"], b["group_usage"])
        self.assertIn("Codex 接手", self.b.export(1))
        self.assertTrue(
            m.check_more(final, [dict(task_id=1, cases=[[4, 5]])])["passed"]
        )
        self.assertEqual(m.results(final, "all")["items"][0]["candidate"], "x+1")
        self.assertFalse(m.results(final, "issues")["items"])

    def test_patch_diffs_only(self):
        m.prepare(self.b, "patch", "修改", goal="增加 1", files=self.files)
        q = self.start()
        self.assertEqual(q["model"], m.FLASH)
        raw = json.dumps(
            dict(
                test="assert x==2",
                edits=[dict(file="test.py", old="x = 1", new="x = 2")],
            )
        )
        b = self.once(raw)
        proposal = m.results(b, "all")["items"][0]["proposal"]
        self.assertIn("+x = 2", proposal["proposed_diffs"]["test.py"])
        self.assertEqual(self.files, b["tasks"][0]["spec"]["files"])
        self.assertNotIn("test.py", [p.name for p in self.b.root.iterdir()])

    def test_pro_findings_and_rate(self):
        m.command(
            self.b,
            "delegate_review",
            dict(mode="pro", title="检查", goal="找缺陷", files=self.files),
        )
        q = self.start()
        self.assertEqual((q["model"], q["reserve_micro"]), (m.PRO, 250000))
        row = dict(
            file="test.py",
            line=1,
            issue="常量错误",
            example="预期 2",
            suggestion="加一",
        )
        b = self.once(json.dumps(dict(findings=[row])))
        self.assertEqual(
            m.results(b, "issues")["items"][0]["proposal"]["findings"], [row]
        )
        self.assertEqual(self.b.wallet()["used"], 1170)
        self.assertFalse(
            m.evaluate_file(
                dict(files=self.files), "pro", dict(findings=[dict(row, line=3)])
            )[0]
        )

    def test_invalid_requests(self):
        for files in [
            {"../a.py": "1"},
            {"s.py": "api_key = 'not-a-real-key'"},
            {"s.py": "z" * 9501},
            {"s.py": "Bearer exampletoken123"},
        ]:
            with self.assertRaises(ValueError):
                m.prepare(self.b, "patch", "检查", files=files, goal="检查")
        with self.assertRaises(ValueError):
            m.prepare(
                self.b, "flash", "检查", tasks=[task(1), dict(task(2), depends=[1])]
            )
        for n in [0, 4, True]:
            with self.assertRaises(ValueError):
                self.submit(n)
        with self.assertRaises(ValueError):
            m.command(self.b, "start", {"batch_id": 1})
        self.assertFalse(self.b.all())

    def test_local_checks_stay_out_of_quotes_and_retries(self):
        tasks = [
            dict(task(1), local_cases=[[76543, 76544]]),
            dict(task(2), local_cases=[[87654, 87656]]),
        ]
        m.prepare(self.b, "flash", "仅本机反例", tasks=tasks, max_rounds=3)
        quote = self.start()
        self.assertEqual(quote["local_checks"], 2)
        first = self.once('{"1":"x+1 if x<2 else 0","2":"x+3"}')
        self.assertEqual(m.status(first)["counts"], {"handoff": 1, "retry": 1})
        self.assertIn("76543", first["tasks"][0]["note"])
        self.assertEqual(
            m.results(first, "delta")["items"]["1"]["local_cases"], [[76543, 76544]]
        )
        final = self.once('{"2":"x+2"}')
        for obj in [quote] + [x.args[0] for x in self.worker.call_args_list]:
            for marker in ("76543", "87654", "local_cases", "本地复核"):
                self.assertNotIn(marker, m.compact(obj))
        self.assertEqual(final["group_usage"][1]["sent"], ["2"])
        self.assertEqual(m.results(final, "delta")["candidates"], {"2": "x+2"})
        self.assertEqual(m.results(final, "review")["items"]["2"]["local_checks"], 1)
        self.assertIn("76543", self.b.export(1, issues=True))
        self.assertNotIn("76543", m.compact(self.app.state(mobile=True)))
        self.assertTrue(
            m.check_more(final, [dict(task_id=2, cases=[[4, 6]])])["passed"]
        )
        for expr, cases in [
            ("x+1 if x<10 else 0", [[3, 4]]),
            ("x+1", [[76543, 76544]]),
        ]:
            with self.assertRaises(ValueError):
                m.resolve(
                    self.b, self.b.batch(1), [dict(task_id=1, expr=expr, cases=cases)]
                )
        m.resolve(
            self.b, self.b.batch(1), [dict(task_id=1, expr="x+1", cases=[[3, 4]])]
        )
        fixed = m.results(self.b.batch(1), "delta")
        self.assertEqual(fixed["resolved_by_codex"], [1])
        self.assertEqual(fixed["candidates"]["1"], "x+1")

    def test_local_checks_dedup_and_validation(self):
        for cases in (
            None,
            [],
            [[0, 1]],
            [[3, 4], [3, 5]],
            [[-1, 0]],
            [[1, 2, 3]],
            [[True, 1]],
        ):
            with self.assertRaises(ValueError):
                m.prepare(
                    self.b,
                    "flash",
                    "加法",
                    tasks=[dict(task(1), local_cases=cases)],
                    domain="nonnegative",
                )
        self.assertFalse(self.b.all())
        for n, expected in [(10, 1), (10, 1), (11, 2)]:
            batch = m.prepare(
                self.b, "flash", "加法", tasks=[dict(task(1), local_cases=[[n, n + 1]])]
            )
            self.assertEqual(batch["batch_id"], expected)

    def test_private_cases_find_both_known_counterexamples(self):
        cases = {5: [[2, 7]], 10: [[2, 12]]}
        fake = {str(i): f"x+{i}" for i in range(1, 11)}
        for i in cases:
            fake[str(i)] = f"x%2+{i}"
        tasks = [dict(task(i), answers=[expr],
                      **({"local_cases": cases[i]} if i in cases else {}))
                 for i, expr in enumerate(fake.values(), 1)]
        m.prepare(self.b, "offline", "反例复现", tasks=tasks)
        while self.b.step():
            pass
        b = self.b.batch(1)
        packet = m.results(b, "delta")
        self.assertEqual(set(packet["items"]), {"5", "10"})
        self.assertEqual(len(packet["candidates"]), 8)
        self.assertEqual(set(m.results(b, "review")["items"]), set(fake))
        self.assertEqual(m.results(b, "delta", 5)["candidates"], {})
        self.assertEqual(m.results(b, "all", 5)["items"][0]["local_cases"], cases[5])
        self.assertEqual(self.b.wallet()["used"], 0)
        self.worker.assert_not_called()

    def test_packets_do_not_hide_pro_findings_or_uncertainty(self):
        m.prepare(self.b, "pro", "检查", goal="找缺陷", files=self.files)
        before = m.results(self.b.batch(1), "delta")
        self.assertTrue(before["needs_local_approval"])
        self.start()
        row = dict(
            file="test.py",
            line=1,
            issue="常量错误",
            example="预期 2",
            suggestion="加一",
        )
        b = self.once(json.dumps(dict(findings=[row])))
        for scope in ["review", "delta"]:
            self.assertEqual(
                m.results(b, scope)["items"]["1"]["proposal"]["findings"], [row]
            )
        self.submit()
        self.b.start(2)
        self.worker.side_effect = TimeoutError()
        self.assertFalse(self.b.step())
        packet = m.results(self.b.batch(2), "delta")
        self.assertEqual(packet["status"], "uncertain")
        self.assertEqual(len(packet["items"]), 2)
        self.assertFalse(packet["candidates"])

    def test_signed_local_request(self):
        s = desk.listen(self.app, port=0)
        self.addCleanup(s.server_close)
        threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(s.shutdown)

        def send(data, signature, origin=None):
            c = http.client.HTTPConnection(*s.server_address, timeout=4)
            headers = {
                "Origin": origin or "http://%s:%s" % s.server_address,
                "X-Relay": "desk",
                "Content-Type": "application/json",
                "X-Relay-Signature": signature,
            }
            c.request("POST", "/relay", data, headers)
            r = c.getresponse()
            r.read()
            c.close()
            return r.status

        data = m.compact(dict(tool="get_budget", params={})).encode()
        sig = hmac.digest(self.app.bridge_secret.encode(), data, "sha256").hex()
        self.assertEqual(send(data, ""), 403)
        self.assertEqual(send(data, sig, "https://example.com"), 403)
        self.assertEqual(send(data, sig), 200)
        self.assertEqual(send(data.replace(b"budget", b"results"), sig), 403)


if __name__ == "__main__":
    unittest.main()
