import json, sys, tempfile, unittest, time, http.client, threading
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desk
import dispatch


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(dispatch, "PRICE_THROUGH", "2999-01-01"))
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.app = desk.Desk(Path(t.name))
        self.b = self.app.board
        self.addCleanup(self.b.close)
        self.s = desk.listen(self.app, port=0)
        self.addCleanup(self.s.server_close)
        threading.Thread(target=self.s.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.s.shutdown)

    def req(self, path, body=None, site="same-origin"):
        c = http.client.HTTPConnection(*self.s.server_address, timeout=2)
        headers = {"Sec-Fetch-Site": site}
        if body is not None:
            headers.update(
                {
                    "X-Relay": "desk",
                    "Content-Type": "application/json",
                    "Origin": "http://%s:%s" % self.s.server_address,
                }
            )
        c.request(
            "GET" if body is None else "POST",
            path,
            None if body is None else json.dumps(body),
            headers,
        )
        r = c.getresponse()
        content = r.read()
        c.close()
        return r.status, json.loads(content) if "json" in r.getheader(
            "Content-Type", ""
        ) else None

    def ticket(self, kind="rules"):
        status, data = self.req("/handoff")
        self.assertEqual(status, 200)
        return data["offers"][kind]

    def confirm(self, ticket):
        return self.req("/accept", dict(ticket=ticket, confirm="offline"))

    def test_link_not_command(self):
        k = self.ticket()
        self.assertEqual(self.req("/offer/" + k, site="cross-site")[0], 200)
        self.assertEqual(self.req("/state", site="cross-site")[0], 403)
        self.assertEqual(self.req("/handoff", site="cross-site")[0], 403)
        self.assertEqual(
            self.req("/accept", dict(ticket=k, confirm="offline"), site="cross-site")[
                0
            ],
            403,
        )
        self.assertEqual(self.req("/accept", dict(ticket=k))[0], 400)
        self.assertEqual(
            self.req("/accept", dict(ticket=k, confirm="offline", live=True))[0], 400
        )
        self.assertEqual(self.req("/offer/other")[0], 404)
        self.assertEqual(self.b.all(), [])

    def test_chatgpt_source_tag_only_on_preview(self):
        k = self.ticket("hours")
        tag = "?utm_source=chatgpt.com"
        path = "/offer/" + k
        self.assertEqual(self.req(path + tag, site="cross-site")[0], 200)
        self.assertEqual(self.req(path + tag + "&live=true")[0], 404)
        self.assertEqual(self.req(path + "?confirm=offline")[0], 404)
        self.assertEqual(self.req("/offer-info/" + k + tag)[0], 400)
        self.assertEqual(self.req("/handoff" + tag, site="cross-site")[0], 403)
        self.assertEqual(self.b.all(), [])

    def test_confirm_and_receipt(self):
        k = self.ticket()
        self.assertEqual(self.req("/offer-info/" + k)[1]["title"], "订单与预约规则")
        with patch.object(dispatch, "generate") as paid:
            self.assertEqual(self.confirm(k)[0], 200)
            while self.b.step():
                pass
            paid.assert_not_called()
        self.assertEqual(self.confirm(k)[1]["id"], 1)
        self.assertEqual(len(self.b.all()), 1)
        code, data = self.req("/handoff")
        self.assertEqual(data["last"]["state"], "finished")
        self.assertEqual(data["last"]["review"], 2)
        self.assertEqual(data["last"]["handoff"], 1)
        self.assertEqual(data["last"]["blocked"], 1)
        self.assertEqual(data["last"]["tries"], 6)
        self.assertNotIn("shipping.py", json.dumps(data))
        self.assertNotIn("id", data["last"])
        self.assertNotEqual(k, self.ticket())

    def test_expiry(self):
        k = self.ticket("hours")
        with patch.object(time, "time", return_value=time.time() + 1900):
            self.assertEqual(self.confirm(k)[0], 400)
        self.assertEqual(self.b.all(), [])

    def test_never_expose_custom_batch(self):
        p = dispatch.sample()
        p["title"] = "NEVER_SHARE"
        self.b.add(p)
        self.assertIsNone(self.req("/handoff")[1]["last"])
        k = self.ticket("hours")
        self.assertEqual(self.confirm(k)[0], 200)
        while self.b.step():
            pass
        self.assertNotIn("NEVER_SHARE", json.dumps(self.req("/handoff")[1]))
        self.assertEqual(self.req("/handoff")[1]["last"]["passed"], 7)
        self.assertEqual(self.req("/handoff")[1]["last"]["checks"], 7)
        self.assertEqual(self.b.wallet()["used"], 0)
        with patch.object(time, "time", return_value=time.time() + 1900):
            self.assertIsNone(self.req("/handoff")[1]["last"])

    def test_busy_and_tampering(self):
        k = self.ticket()
        self.assertEqual(self.confirm(k + "0")[0], 400)
        self.app.action("/demo", {})
        self.assertEqual(self.confirm(k)[0], 400)
        self.assertEqual(len(self.b.all()), 1)

    def test_custom_link_is_only_a_preview(self):
        data = {"raw": json.dumps(dispatch.sample())}
        self.assertEqual(
            self.req("/draft?utm_source=chatgpt.com", site="cross-site")[0], 200
        )
        self.assertEqual(self.req("/draft?live=true", site="cross-site")[0], 403)
        self.assertEqual(self.req("/draft-check", data, site="cross-site")[0], 403)
        self.assertFalse(self.req("/draft-check", data)[1]["live"])
        self.assertEqual(self.req("/draft-save", data)[0], 400)
        self.assertEqual(self.b.all(), [])
        data["confirm"] = "offline"
        self.assertEqual(self.req("/draft-save", data, site="cross-site")[0], 403)
        self.assertEqual(self.req("/draft-save", data)[1]["id"], 1)
        self.assertEqual(self.b.batch(1)["status"], "ready")
        self.b.start(1)
        while self.b.step():
            pass
        data["raw"] = json.dumps(dispatch.sample(), sort_keys=True, ensure_ascii=False)
        self.assertEqual(self.req("/draft-save", data)[1]["id"], 1)
        self.assertEqual(len(self.b.all()), 1)
        self.assertIsNone(self.req("/handoff")[1]["last"])
        issues = self.b.export(1, issues=True)
        self.assertIn("duration.py", issues)
        self.assertIn("charge.py", issues)
        self.assertIn("得到 24", issues)
        self.assertNotIn("shipping.py", issues)
        self.assertNotIn("start - end", issues)
        self.assertLess(len(issues), len(self.b.export(1)))

    def test_custom_paid_plan_stays_idle(self):
        data = {"raw": json.dumps(dispatch.for_live(dispatch.sample()))}
        with patch.object(dispatch, "generate") as generate:
            self.assertTrue(self.req("/draft-check", data)[1]["live"])
            self.assertEqual(
                self.req("/draft-save", dict(data, confirm="offline"))[0], 400
            )
            self.assertEqual(
                self.req("/draft-save", dict(data, confirm="prepare-only"))[0], 200
            )
            self.assertTrue(self.b.batch(1)["live"])
            self.assertFalse(self.b.step())
            self.assertEqual(self.b.wallet()["held"], 0)
            self.assertEqual(self.req("/start", dict(id=1))[0], 400)
            generate.assert_not_called()

    def test_bad_custom_plans(self):
        p = dispatch.sample()
        bad = json.dumps(p)
        raw = [
            bad.replace('{"title":', '{"title":"duplicate","title":', 1),
            bad[:-1],
            " " * 17000,
        ]
        for key, value in [
            ("file", "../test.py"),
            ("answers", ["open(1)"]),
            ("live", True),
        ]:
            sample = dispatch.sample()
            sample["tasks"][0][key] = value
            raw.append(json.dumps(sample))
        for item in raw:
            self.assertEqual(self.req("/draft-check", dict(raw=item))[0], 400)
            self.assertEqual(
                self.req("/draft-save", dict(raw=item, confirm="offline"))[0], 400
            )
        self.assertEqual(self.b.all(), [])

    def test_gpt_draft_against_independent_expected_values(self):
        path = Path(__file__).resolve().parents[1] / "examples/draft-5.json"
        data = dict(raw=path.read_text("utf8"), confirm="offline")
        n = self.req("/draft-save", data)[1]["id"]
        self.b.start(n)
        while self.b.step():
            pass
        seats, points = self.b.batch(n)["tasks"]
        self.assertEqual([seats["state"], points["state"]], ["review", "review"])
        for total in range(11):
            for used in range(13):
                actual = dispatch.calculate(
                    seats["history"][-1]["expr"], dict(total=total, used=used)
                )
                self.assertEqual(actual, max(0, total - used))
        for minute in range(301):
            actual = dispatch.calculate(
                points["history"][-1]["expr"], dict(minutes=minute)
            )
            self.assertEqual(actual, sum(minute >= t for t in (30, 60, 90, 120, 150)))

    def test_custom_plan_opencode_repair_with_local_responses(self):
        path = Path(__file__).resolve().parents[1] / "examples/draft-6.json"
        data = dict(raw=path.read_text("utf8"), confirm="prepare-only")
        n = self.req("/draft-save", data)[1]["id"]
        requests = []

        def simulate(key, body):
            assert key == "dummy"
            message = body["messages"][0]["content"]
            requests.append(json.loads(message.split("\n", 1)[1]))
            expr = (
                "minutes//30"
                if len(requests) == 1
                else "minutes//30 if minutes<150 else 5"
            )
            return {
                "usage": {"prompt_tokens": 150, "completion_tokens": 15},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps({"expr": expr})},
                    }
                ],
            }

        with (
            patch.object(dispatch.relay, "EXE", Path(__file__)),
            patch.object(dispatch.relay, "opencode", side_effect=lambda prompt, reply: reply()),
            patch.object(dispatch.vault, "read", return_value="dummy"),
            patch.object(dispatch.team, "api", side_effect=simulate),
            patch.object(dispatch, "now", return_value="2026-12-20T12:00:00+08:00"),
        ):
            self.assertFalse(self.b.step())
            self.assertEqual(
                self.req("/start", dict(id=n, confirm="send-" + str(n)))[0], 200
            )
            self.assertTrue(self.b.step())
            self.assertEqual(self.b.batch(n)["tasks"][0]["state"], "retry")
            self.assertTrue(self.b.step())
            self.assertFalse(self.b.step())
            self.assertEqual(self.b.batch(n)["tasks"][0]["state"], "review")
            self.assertEqual(self.b.wallet()["held"], 0)
        self.assertEqual(len(requests), 2)
        for task in requests:
            self.assertEqual(set(task), {"goal", "before", "cases", "args", "previous"})
        self.assertEqual(requests[0]["previous"], {})
        self.assertIn("180", requests[1]["previous"]["note"])
        self.assertEqual(requests[1]["previous"]["expr"], "minutes//30")
        self.assertIsNone(self.req("/handoff")[1]["last"])
