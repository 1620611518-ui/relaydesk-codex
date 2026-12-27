import json, sys, tempfile, unittest, threading, http.client
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import capture, desk, delegation as m


class Intake(unittest.TestCase):
    def setUp(self):
        path = tempfile.TemporaryDirectory()
        self.addCleanup(path.cleanup)
        self.app = desk.Desk(Path(path.name))
        self.db = self.app.board
        self.addCleanup(self.db.close)
        self.args = dict(
            goal="应在边界处返回正确值",
            text="本地材料示例",
            target=None,
            confirmed=True,
        )
        block = patch.object(
            m, "invoke", side_effect=AssertionError("no online requests")
        )
        block.start()
        self.addCleanup(block.stop)

    def save(self, **kwargs):
        return self.app.action("/capture-save", {**self.args, **kwargs})

    def test_review_and_receipt(self):
        n = self.save()["id"]
        self.assertEqual(self.save()["id"], n)
        self.assertEqual(len(self.db.all()), 1)
        self.assertFalse(self.db.step())
        for path in ["/quote", "/start"]:
            with self.assertRaises(ValueError):
                self.app.action(path, dict(id=n))

        def finish(note):
            return m.command(
                self.db, "delegate_review", dict(mode="receipt", batch_id=n, goal=note)
            )

        for scope in ["review", "delta", "all", "issues"]:
            self.assertIn("本地材料示例", str(m.results(self.db.batch(n), scope)))
        self.assertNotIn("本地材料示例", str(m.results(self.db.batch(n))))
        self.assertEqual(finish("结论已核实")["counts"], {"done": 1})
        self.assertEqual(finish("结论已核实")["resolved_by_codex"], [n])
        with self.assertRaises(ValueError):
            finish("改写")
        self.assertIn("结论已核实", self.db.export(n))
        for content in [self.db.export(n, True), str(self.app.state(mobile=True))]:
            for text in ["本地材料示例", "结论已核实", "边界"]:
                self.assertNotIn(text, content)
        self.assertEqual(self.db.wallet()["used"] + self.db.wallet()["held"], 0)

    def test_real_local_verification(self):
        task = dict(
            title="示例",
            file="fee.py",
            goal="x doubled",
            args=["x"],
            before="x",
            cases=[[1, 2]],
            answers=["x*2"],
        )
        n = m.prepare(self.db, mode="offline", title="边界", tasks=[task])["batch_id"]
        while self.db.step():
            pass
        before = self.db.batch(n)
        self.assertEqual(capture.options(self.db)[0]["batch"], n)
        for text, passed in [("０ => ０\n2 4", True), ("2, 5", False)]:
            r = self.save(target=[n, 1], text=text)
            self.assertEqual(r["verification"]["passed"], passed)
            self.assertEqual(self.db.batch(n), before)
        with self.assertRaises(ValueError):
            capture.receipt(self.db, n, "不能修改普通批次")

    def test_fail_closed(self):
        for args in [
            dict(confirmed=False),
            dict(text="password=badvalue"),
            dict(goal="  "),
            dict(target=[1, False]),
            dict(text="\0"),
            dict(image="never"),
            dict(text="a" * 6001),
        ]:
            with self.subTest(args=list(args)), self.assertRaises(ValueError):
                self.save(**args)
        self.assertFalse(self.db.all())
        for text in ["x", "1 2 3", "__import__('os') 2", "", "1 0\n" * 21]:
            with self.assertRaises(ValueError):
                capture.cases(text, 1)
        self.assertEqual(capture.cases("0,1 → true", 2), [[0, 1, True]])
        with self.assertRaises(ValueError):
            capture.recognize(50, 60, b"1")

    def test_desktop_only_and_exact_length(self):
        for mobile in [True, False]:
            server = desk.listen(self.app, port=0, mobile=mobile)
            self.addCleanup(server.server_close)
            threading.Thread(
                target=server.serve_forever, args=(0.02,), daemon=True
            ).start()
            self.addCleanup(server.shutdown)

            def request(path, payload=None, **kw):
                conn = http.client.HTTPConnection(*server.server_address, timeout=5)
                conn.request("GET" if payload is None else "POST", path, payload, kw)
                result = conn.getresponse()
                body = result.read()
                conn.close()
                return result.status, body

            for route in [
                "/capture",
                "/capture-options",
                "/capture.css",
                "/capture.js",
            ]:
                self.assertEqual(request(route)[0], 403 if mobile else 200)
            h = {
                "Origin": "http://%s:%d" % server.server_address,
                "Content-Type": "application/octet-stream",
                "X-Relay": "desk",
                "X-Width": "16",
                "X-Height": "16",
            }
            with patch.object(
                capture, "recognize", return_value=dict(text="测试")
            ) as fake:
                for extra in [
                    {"Origin": "http://example.org"},
                    {"X-Relay": "other"},
                    {"Content-Type": "text/plain"},
                ]:
                    self.assertEqual(
                        request("/capture-ocr", b"", **{**h, **extra})[0], 403
                    )
                self.assertEqual(
                    request("/capture-ocr", b"", **h)[0], 403 if mobile else 400
                )
                fake.assert_not_called()
                self.assertEqual(
                    request("/capture-ocr", b"" if mobile else bytes(256), **h)[0],
                    403 if mobile else 200,
                )
                self.assertEqual(fake.call_count, int(not mobile))
            self.assertEqual(
                request(
                    "/capture-save",
                    b"" if mobile else json.dumps(self.args),
                    **{**h, "Content-Type": "application/json"},
                )[0],
                403 if mobile else 200,
            )
