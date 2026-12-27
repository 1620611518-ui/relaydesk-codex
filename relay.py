"""One isolated OpenCode run. Local endpoint answers at most once, never forwards raw context."""

import json
import os
import secrets
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

EXE = Path(os.environ["LOCALAPPDATA"]) / "Programs/OpenCode-CLI/opencode.exe"


def opencode(prompt, reply):
    ticket = secrets.token_hex(24)
    called = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.connection.settimeout(5)
            size = int(self.headers.get("Content-Length", "0"))
            if (
                self.path != "/v1/chat/completions"
                or not 0 < size <= 800000
                or called
                or self.headers.get("Authorization") != "Bearer " + ticket
            ):
                return self.send_error(403)
            data = json.loads(self.rfile.read(size))
            if data.get("model") != "deepseek-flash" or not any(
                m.get("role") == "user" and prompt in str(m.get("content"))
                for m in data["messages"]
            ):
                return self.send_error(400)
            called.append(True)
            try:
                text = reply()
            except Exception:
                return self.send_error(400)
            msg = dict(id="preview", created=1, model="deepseek-flash")
            if data.get("stream"):
                frames = []
                for delta, finish in [
                    ({"role": "assistant", "content": text}, None),
                    ({}, "stop"),
                ]:
                    frame = dict(
                        msg,
                        object="chat.completion.chunk",
                        choices=[dict(index=0, delta=delta, finish_reason=finish)],
                    )
                    frames.append("data: " + json.dumps(frame) + "\n\n")
                body = ("".join(frames) + "data: [DONE]\n\n").encode()
                mime = "text/event-stream"
            else:
                body = json.dumps(
                    dict(
                        msg,
                        object="chat.completion",
                        choices=[
                            dict(
                                index=0,
                                finish_reason="stop",
                                message=dict(role="assistant", content=text),
                            )
                        ],
                    )
                ).encode()
                mime = "application/json"
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with (
        tempfile.TemporaryDirectory(
            prefix="task-oc-", ignore_cleanup_errors=True
        ) as home,
        HTTPServer(("127.0.0.1", 0), Handler) as server,
    ):
        config = dict(
            permissions=[dict(action="*", resource="*", effect="deny")],
            share="disabled",
            model="deepseek/deepseek-flash",
            agent={k: dict(disable=True) for k in ("title", "summary")},
            providers={
                "deepseek": {
                    "settings": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1"}
                }
            },
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in (
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "COMSPEC",
                "SYSTEMDRIVE",
                "PATHEXT",
                "PROGRAMFILES",
                "PROGRAMDATA",
                "OS",
                "PROCESSOR_ARCHITECTURE",
            )
        }
        env.update(
            HOME=home,
            USERPROFILE=home,
            APPDATA=home,
            LOCALAPPDATA=home,
            TEMP=home,
            TMP=home,
            DEEPSEEK_API_KEY=ticket,
            OPENCODE_CONFIG_CONTENT=json.dumps(config),
            NO_PROXY="127.0.0.1,localhost",
            HTTPS_PROXY="http://127.0.0.1:1",
            HTTP_PROXY="http://127.0.0.1:1",
        )
        for kind in ("CONFIG", "STATE", "CACHE", "DATA"):
            env["XDG_" + kind + "_HOME"] = str(Path(home) / kind.lower())
        for option in (
            "AUTOUPDATE",
            "EXTERNAL_SKILLS",
            "PROJECT_CONFIG",
            "CLAUDE_CODE",
            "CLAUDE_CODE_PROMPT",
            "CLAUDE_CODE_SKILLS",
            "DEFAULT_PLUGINS",
            "MODELS_FETCH",
        ):
            env["OPENCODE_DISABLE_" + option] = "true"
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        try:
            p = subprocess.run(
                [
                    str(EXE),
                    "run",
                    "--standalone",
                    "--format",
                    "json",
                    "--model",
                    "deepseek/deepseek-flash",
                    "--title",
                    "Local task",
                    "--archived",
                ],
                input=prompt.encode(),
                capture_output=True,
                cwd=home,
                env=env,
                timeout=100,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        finally:
            server.shutdown()
        chunks = []
        for raw in p.stdout.splitlines():
            event = json.loads(raw)
            if event.get("type") == "text":
                chunks.append(event.get("part", {}).get("text", ""))
        if not called or p.returncode or not chunks:
            raise RuntimeError("OpenCode did not complete")
        return "".join(chunks).strip()
