"""Local serial task desk. No background paid work after restart."""

import hmac
import io
import ipaddress
import json
import os
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import dispatch as d
import handoff
import delegation
import capture
import segno

WEB = Path(__file__).resolve().parent / "web"
ROOT = Path(os.environ["LOCALAPPDATA"]) / "RelayDesk"
PORT = 8787


class Desk:
    def __init__(self, path):
        self.board = d.Board(path)
        self.offers = handoff.Offers(self.board)
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.viewer = None
        self.viewkey = ""
        self.expires = 0
        self.quit = False
        self.approvals = {}
        self.bridge_secret = secrets.token_hex(32)

    def loop(self):
        while not self.quit:
            self.wake.wait(2)
            self.wake.clear()
            if self.viewer and time.time() >= self.expires:
                with self.lock:
                    self.stop_view()
            while self.board.step(self.lock):
                time.sleep(0.65)

    def state(self, n=None, mobile=False):
        with self.lock:
            bs = self.board.all()
            b = self.board.batch(n) if n else (bs[0] if bs else None)
            wallet = self.board.wallet()
            if mobile:
                live = next((x for x in bs if x["status"] == "running"), b)
                return dict(
                    mobile=True,
                    wallet=wallet,
                    batch=None
                    if not live
                    else dict(
                        id=live["id"],
                        status=live["status"],
                        updated=live["updated"],
                        live=live["live"],
                        retry_limit=live["round_limit"] - 1
                        if live["live"] and live.get("channel")
                        else 2,
                        tasks=[
                            dict(
                                state=t["state"],
                                tries=t["tries"],
                                report=t["spec"].get("kind") == "report",
                                resolved="resolution" in t or "receipt" in t,
                            )
                            for t in live["tasks"]
                        ],
                    ),
                )
            active = next((x["id"] for x in bs if x["status"] == "running"), 0)
            return dict(
                batch=b,
                active=active,
                wallet=wallet,
                price=d.PRICE_THROUGH,
                batches=[
                    {
                        **{k: x[k] for k in ("id", "title", "live", "status")},
                        **(
                            {"intake_state": x["tasks"][0]["state"]}
                            if x.get("channel") == "capture"
                            else {}
                        ),
                    }
                    for x in bs
                ],
                viewer=(
                    f"http://{self.viewer.server_address[0]}:{self.viewer.server_port}/#{self.viewkey}"
                    if self.viewer
                    else ""
                ),
                expires=self.expires,
            )

    def stop_view(self):
        self.viewkey = ""
        self.expires = 0
        if self.viewer:
            self.viewer.shutdown()
            self.viewer.server_close()
            self.viewer = None

    def action(self, path, obj):
        with self.lock:
            b = self.board
            n = obj.get("id")
            if n is not None:
                d.require(type(n) is int and 0 < n < 2**53)
            if path == "/quote":
                batch = b.batch(n)
                d.require(
                    batch.get("channel")
                    and batch["live"]
                    and batch["status"] in ("ready", "budget", "paused")
                    and not any(t["state"] == "running" for t in batch["tasks"]),
                    "批次不可确认",
                )
                info = delegation.quote(batch)
                token = secrets.token_hex(16)
                self.approvals[n] = (token, time.monotonic() + 300, info)
                return dict(**info, confirm=token)
            if path == "/capture-save":
                return capture.submit(b, obj)
            if path in ("/draft-check", "/draft-save"):
                return handoff.custom_draft(b, obj, path == "/draft-save")
            if path == "/accept":
                n = self.offers.accept(obj)
            elif path == "/demo":
                d.require(
                    not any(x["status"] == "running" for x in b.all()),
                    "请先暂停当前批次",
                )
                n = b.add(d.sample())
                b.start(n)
            elif path == "/sample":
                return d.for_live(d.sample()) if obj.get("live") else d.sample()
            elif path == "/add":
                live = obj.get("live", False)
                d.require(type(live) is bool)
                d.require(
                    not live or obj.get("confirm") == "preview-paid", "请核对派发方式"
                )
                n = b.add(obj["plan"], live)
            elif path == "/start":
                batch = b.batch(n)
                if batch["live"]:
                    if batch.get("channel"):
                        approval = self.approvals.get(n)
                        d.require(
                            approval
                            and time.monotonic() < approval[1]
                            and approval[0] == obj.get("confirm")
                            and approval[2] == delegation.quote(batch),
                            "请重新预览本批次的发送范围和费用",
                        )
                        self.approvals.pop(n)
                        d.require(
                            b.wallet()["left"] >= approval[2]["reserve_micro"],
                            "本月可用预算不足",
                        )
                    else:
                        d.require(
                            obj.get("confirm") == "send-" + str(n),
                            "请确认本批次的发送范围和费用",
                        )
                    d.require(
                        (batch.get("channel") == "pro" or d.relay.EXE.is_file())
                        and d.vault.read(True),
                        "请检查 OpenCode 和 Windows 凭据",
                    )
                b.start(n)
            elif path == "/pause":
                b.pause(n)
            elif path == "/external":
                b.external(obj["amount"])
            elif path == "/reconcile":
                b.reconcile(n, obj["amount"])
            elif path == "/view":
                if obj.get("on") is True:
                    d.require(
                        obj.get("confirm") == "summary-only", "请确认只分享匿名进度"
                    )
                    d.require(not self.viewer, "只读页已开启")
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                        s.connect(("192.0.2.1", 9))
                        addr = s.getsockname()[0]
                    ip = ipaddress.ip_address(addr)
                    d.require(
                        any(
                            ip in ipaddress.ip_network(r)
                            for r in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")
                        ),
                        "未找到局域网 IPv4 地址",
                    )
                    self.viewkey = secrets.token_urlsafe(24)
                    self.expires = time.time() + 1800
                    self.viewer = listen(self, addr, 8790, True)
                    threading.Thread(
                        target=self.viewer.serve_forever, daemon=True
                    ).start()
                else:
                    self.stop_view()
            elif path == "/stop":
                d.require(
                    not any(
                        x["status"] == "running"
                        or any(t["state"] == "running" for t in x["tasks"])
                        for x in b.all()
                    ),
                    "请等待当前请求结束并暂停批次",
                )
                self.stop_view()
                self.quit = True
            else:
                raise ValueError("操作无效")
            self.wake.set()
            return {"id": n}


def listen(app, addr="127.0.0.1", port=PORT, mobile=False):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reject(self, status=403):
            self.send(status, {"error": "无权访问或链接已过期"})

        def reject_unread_post(self):
            # Close cleanly on Windows when the client is still writing a short
            # payload. Never parse or dispatch rejected data.
            self.close_connection = True
            self.reject()
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if 0 < size <= 64000:
                    self.connection.settimeout(0.25)
                    self.rfile.read(size)
            except (OSError, ValueError):
                pass

        def send(self, status, data, mime="application/json", filename=None):
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'; object-src 'none'",
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            if filename:
                self.send_header(
                    "Content-Disposition", f'attachment; filename="{filename}"'
                )
            self.end_headers()
            self.wfile.write(data)

        def valid(self, write=False):
            self.connection.settimeout(6)
            host = "%s:%s" % self.server.server_address
            if self.headers.get("Host") != host or self.headers.get(
                "Sec-Fetch-Site", "none"
            ) not in ("same-origin", "none"):
                return False
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + host:
                return False
            if write:
                return (
                    not mobile
                    and bool(origin)
                    and self.headers.get("X-Relay") == "desk"
                    and self.headers.get_content_type() == "application/json"
                )
            return True

        def do_GET(self):
            # Top-level links from ChatGPT may load the static page only. All
            # data reads and writes still go through the ordinary origin checks.
            if not mobile and self.path in ("/draft", "/draft?utm_source=chatgpt.com"):
                if self.headers.get("Host") != "%s:%s" % self.server.server_address:
                    return self.reject()
                return self.send(200, (WEB / "index.html").read_bytes(), "text/html")
            if not mobile and self.path.startswith("/offer/"):
                if self.headers.get("Host") != "%s:%s" % self.server.server_address:
                    return self.reject()
                # ChatGPT adds this tag to outbound links. Never treat query
                # parameters as commands or pass them on to the approval API.
                route = self.path[7:].removesuffix("?utm_source=chatgpt.com")
                if not handoff.ROUTE.fullmatch(route):
                    return self.reject(404)
                return self.send(200, (WEB / "index.html").read_bytes(), "text/html")
            if not self.valid():
                return self.reject()
            if not mobile and self.path == "/relay-version":
                challenge = self.headers.get("X-Relay-Challenge", "")
                if len(challenge) != 32 or not challenge.isalnum():
                    return self.reject()
                proof = hmac.digest(
                    app.bridge_secret.encode(), challenge.encode(), "sha256"
                ).hex()
                return self.send(200, dict(version=2, proof=proof))
            assets = {
                "/": ("index.html", "text/html"),
                "/desk.js": ("desk.js", "application/javascript"),
                "/style.css": ("style.css", "text/css"),
                "/logo.svg": ("logo.svg", "image/svg+xml"),
            }
            if not mobile:
                if self.path == "/capture-options":
                    with app.lock:
                        options = capture.options(app.board)
                    return self.send(200, options)
                if self.path == "/rework-data":
                    report = WEB.parent / "examples" / "rework-010" / "scenarios.json"
                    if not report.is_file():
                        return self.reject(404)
                    return self.send(200, report.read_bytes(), "application/json")
                assets.update(
                    {
                        "/capture": ("capture.html", "text/html"),
                        "/capture.js": ("capture.js", "application/javascript"),
                        "/capture.css": ("capture.css", "text/css"),
                        "/rework": ("rework.html", "text/html"),
                        "/rework.js": ("rework.js", "application/javascript"),
                        "/rework.css": ("rework.css", "text/css"),
                    }
                )
            if self.path in assets:
                f, m = assets[self.path]
                return self.send(200, (WEB / f).read_bytes(), m)
            if mobile:
                if (
                    self.path != "/state"
                    or not app.viewkey
                    or time.time() >= app.expires
                    or not hmac.compare_digest(
                        self.headers.get("X-View", "").encode(), app.viewkey.encode()
                    )
                ):
                    return self.reject()
                return self.send(200, app.state(mobile=True))
            if self.path == "/view.png":
                viewer = app.state()["viewer"]
                if not viewer or time.time() >= app.expires:
                    return self.reject(404)
                image = io.BytesIO()
                segno.make_qr(viewer, error="m").save(image, kind="png", scale=6)
                return self.send(200, image.getvalue(), "image/png")
            if self.path == "/handoff":
                with app.lock:
                    result = app.offers.published()
                return self.send(200, result)
            if self.path.startswith("/offer-info/"):
                try:
                    with app.lock:
                        result = app.offers.preview(self.path[12:])
                    return self.send(200, result)
                except ValueError as e:
                    return self.send(400, dict(error=str(e)))
            try:
                if self.path == "/state":
                    return self.send(200, app.state())
                if self.path.startswith("/state/") and self.path[7:].isdigit():
                    return self.send(200, app.state(int(self.path[7:])))
                if self.path.startswith(("/review/", "/brief/", "/issues/")):
                    _, kind, value = self.path.split("/")
                    n = int(value)
                    with app.lock:
                        data = app.board.export(
                            n, kind == "brief", issues=kind == "issues"
                        )
                    return self.send(
                        200, data.encode(), "text/markdown", f"{kind}-{n}.md"
                    )
            except (ValueError, OverflowError):
                pass
            self.reject(404)

        def do_POST(self):
            if self.path == "/capture-ocr":
                if (
                    mobile
                    or not self.valid()
                    or not self.headers.get("Origin")
                    or self.headers.get("X-Relay") != "desk"
                    or self.headers.get_content_type() != "application/octet-stream"
                ):
                    return self.reject_unread_post()
                try:
                    w, h = int(self.headers["X-Width"]), int(self.headers["X-Height"])
                    d.require(
                        16 <= w <= capture.LIMIT
                        and 16 <= h <= capture.LIMIT
                        and int(self.headers["Content-Length"]) == w * h,
                        "请使用有效的截图尺寸",
                    )
                    result = capture.recognize(w, h, self.rfile.read(w * h))
                    return self.send(200, result)
                except (ValueError, TypeError, OSError) as exc:
                    return self.send(
                        400,
                        dict(
                            error=str(exc)[:110]
                            if type(exc) is ValueError
                            else "截图读取失败"
                        ),
                    )
            if not self.valid(True):
                return self.reject_unread_post()
            try:
                size = int(self.headers["Content-Length"])
                d.require(1 <= size <= 64000, "任务单过大")
                obj = json.loads(self.rfile.read(size))
                d.require(type(obj) is dict)
                if self.path == "/relay":
                    signature = self.headers.get("X-Relay-Signature", "")
                    expected = hmac.digest(
                        app.bridge_secret.encode(),
                        delegation.compact(obj).encode(),
                        "sha256",
                    ).hex()
                    if not hmac.compare_digest(signature.encode(), expected.encode()):
                        return self.reject()
                    d.require(set(obj) == {"tool", "params"})
                    with app.lock:
                        result = delegation.command(
                            app.board, obj["tool"], obj["params"]
                        )
                        if obj["tool"] == "delegate_task":
                            app.wake.set()
                    return self.send(200, result)
                return self.send(200, app.action(self.path, obj))
            except (
                ValueError,
                TypeError,
                KeyError,
                RecursionError,
                OverflowError,
            ) as e:
                return self.send(
                    400,
                    dict(
                        error=str(e)[:150]
                        if type(e) is ValueError
                        else "格式错误，请检查输入"
                    ),
                )
            except Exception:
                return self.send(
                    500, dict(error="本机操作失败，请检查端口、网络与文件权限")
                )

    class Server(ThreadingHTTPServer):
        allow_reuse_address = False

        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    return Server((addr, port), Handler)


def main():
    # Bind before opening SQLite. A second launch cannot interrupt the active worker.
    import webbrowser

    open_browser = "--quiet" not in sys.argv
    app = Desk.__new__(Desk)
    url = f"http://127.0.0.1:{PORT}/"
    try:
        server = listen(app)
    except OSError:
        if open_browser:
            import http.client

            try:
                c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=1)
                c.request("GET", "/state")
                if "wallet" in json.loads(c.getresponse().read(2000000)):
                    webbrowser.open(url)
            except Exception:
                pass
        return
    app.__init__(ROOT)
    (ROOT / "desk-session").write_text(app.bridge_secret, encoding="ascii")
    if not app.board.all():
        app.action("/demo", {})
        while app.board.step():
            pass
    worker = threading.Thread(target=app.loop, daemon=True)
    worker.start()
    server.timeout = 0.5
    if open_browser:
        webbrowser.open(url)
    while not app.quit:
        server.handle_request()
    server.server_close()
    worker.join(4)
    app.board.close()


if __name__ == "__main__":
    main()
