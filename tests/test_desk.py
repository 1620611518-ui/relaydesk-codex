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


class WebTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(d, "PRICE_THROUGH", "2999-01-01"))
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.a = desk.Desk(Path(root.name))
        self.addCleanup(self.a.board.close)
        self.s = desk.listen(self.a, port=0)
        self.addCleanup(self.s.server_close)
        threading.Thread(target=self.s.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.s.shutdown)

    def request(self, path, data=None, **headers):
        c = http.client.HTTPConnection(*self.s.server_address, timeout=4)
        c.request(
            "GET" if data is None else "POST",
            path,
            None if data is None else json.dumps(data),
            headers,
        )
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, body

    def test_host(self):
        self.assertEqual(self.request("/state", Host="other.com")[0], 403)
        self.assertEqual(self.request("/state", Origin="https://other.com")[0], 403)
        self.assertEqual(self.request("/start", {"id": 1})[0], 403)
        self.assertEqual(self.request("/../vault.py")[0], 404)
        self.assertEqual(self.request("/")[0], 200)

    def test_offline_rework_report(self):
        for route in ["/rework", "/rework.js", "/rework.css", "/rework-data"]:
            self.assertEqual(self.request(route)[0], 200)
        payload = json.loads(self.request("/rework-data")[1])
        self.assertEqual(payload["scope"], "offline")
        self.assertEqual(len(payload["rows"]), 15)
        self.assertEqual(
            self.request("/rework-data", Origin="https://invalid.example")[0], 403
        )

    def test_online_guard(self):
        with self.assertRaises(ValueError):
            self.a.action("/add", dict(plan=d.for_live(d.sample()), live=True))
        self.assertEqual(self.a.board.all(), [])

    def test_qr_only_on_admin(self):
        self.assertEqual(self.request("/view.png")[0], 404)
        self.a.viewer = self.s
        self.a.viewkey = "example"
        self.a.expires = 9999999999
        status, body = self.request("/view.png")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))
        self.a.viewer = None

    def test_mobile(self):
        self.a.action("/demo", {})
        body = json.dumps(self.a.state(mobile=True), ensure_ascii=False)
        for word in (
            "shipping",
            "订单",
            "before",
            "expr",
            "goal",
            "args",
            "cases",
            "answers",
            "diff",
            "note",
            "token",
            "secret",
        ):
            self.assertNotIn(word, body)

    def test_temporary_link(self):
        import time

        self.a.action("/demo", {})
        self.a.viewkey = "fake"
        self.a.expires = time.time() + 300
        local = self.s
        self.s = desk.listen(self.a, port=0, mobile=True)
        self.addCleanup(self.s.server_close)
        threading.Thread(target=self.s.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.s.shutdown)
        headers = {"X-View": "fake"}
        self.assertEqual(self.request("/state")[0], 403)
        self.assertEqual(self.request("/state", **headers)[0], 200)
        self.assertEqual(self.request("/review/1", **headers)[0], 403)
        for route in ["/rework", "/rework-data", "/rework.js", "/rework.css"]:
            self.assertEqual(self.request(route, **headers)[0], 403)
        self.assertEqual(self.request("/demo", {}, **headers)[0], 403)
        self.a.expires = 0
        self.assertEqual(self.request("/state", **headers)[0], 403)
        self.s = local

    def test_hold(self):
        b = self.a.board
        n = b.add(d.for_live(d.sample()), True)
        b.start(n)
        with patch.object(d, "generate", side_effect=TimeoutError):
            b.step()
        self.assertEqual(b.wallet()["held"], d.RESERVE)
        b.reconcile(n, 300)
        self.assertEqual(b.wallet()["held"], 0)
        self.assertEqual(b.wallet()["used"], 300)
        self.assertEqual(b.batch(n)["tasks"][0]["state"], "handoff")
        self.assertFalse(b.step())
        with self.assertRaises(ValueError):
            b.reconcile(n, 20)

    def test_live_through_mock(self):
        def fake(key, body):
            self.assertEqual(key, "fake")
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertNotIn("shipping.py", json.dumps(body))
            return {
                "usage": {"prompt_tokens": 120, "completion_tokens": 12},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"expr":"0 if x >= 100 else 6"}'},
                    }
                ],
            }

        with (
            patch.object(d.relay, "opencode", side_effect=lambda prompt, reply: reply()),
            patch.object(d.vault, "read", return_value="fake"),
            patch.object(d.team, "api", side_effect=fake) as m,
        ):
            self.assertEqual(
                d.generate(d.sample()["tasks"][0], {}),
                ("0 if x >= 100 else 6", 120, 12),
            )
            self.assertEqual(m.call_count, 1)
