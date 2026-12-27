"""Stdio only. Codex may stage paid work, but can never approve it via this interface."""

import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ["LOCALAPPDATA"]) / "RelayDesk"
PORT = 8787
BASE = f"http://127.0.0.1:{PORT}"
ALLOWED = {
    "delegate_task",
    "delegate_review",
    "get_progress",
    "get_results",
    "get_budget",
}
server = FastMCP("RelayDesk", log_level="ERROR")
read = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
stage = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


def exchange(path, headers, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    try:
        conn.request("POST" if body is not None else "GET", path, body, headers)
        r = conn.getresponse()
        data = json.loads(r.read(256000))
        if r.status != 200:
            raise ValueError(data.get("error", "本机没有接受请求"))
        return data
    finally:
        conn.close()


def identity():
    challenge = secrets.token_hex(16)
    response = exchange("/relay-version", {"X-Relay-Challenge": challenge})
    secret = (ROOT / "desk-session").read_bytes()
    expected = hmac.digest(secret, challenge.encode(), "sha256").hex()
    if response.get("version") != 2 or not hmac.compare_digest(
        response.get("proof", ""), expected
    ):
        raise ValueError("端口并非本机 RelayDesk V2，未发送任务")
    return secret


def ready():
    try:
        return identity()
    except ConnectionRefusedError:
        pass
    except (FileNotFoundError, ValueError, http.client.HTTPException) as exc:
        raise ValueError("请先关闭旧版看板或检查本机 8787 端口。未发送任务。") from exc
    exe = Path(sys._base_executable).with_name("pythonw.exe")
    if not exe.exists():
        exe = Path(sys.executable)
    subprocess.Popen(
        [str(exe), "-E", "-s", str(HERE / "desk.py"), "--quiet"],
        cwd=HERE,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    for _ in range(50):
        time.sleep(0.12)
        try:
            return identity()
        except (ConnectionRefusedError, FileNotFoundError):
            continue
    raise ValueError("本机调度台未能启动，请在项目目录运行 python desk.py 查看错误")


def call(tool, **params):
    if tool not in ALLOWED:
        raise ValueError("未开放的操作")
    packet = dict(tool=tool, params={k: v for k, v in params.items() if v is not None})
    body = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()
    if len(body) > 64000:
        raise ValueError("请拆分任务")
    secret = ready()
    headers = {
        "Origin": BASE,
        "X-Relay": "desk",
        "Content-Type": "application/json",
        "X-Relay-Signature": hmac.digest(secret, body, "sha256").hex(),
    }
    return exchange("/relay", headers, body)


def render(data):
    # The SDK otherwise adds indentation to every array and object in the model input.
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


@server.tool(annotations=stage, structured_output=False)
def delegate_task(
    title: str,
    mode: Literal["offline", "flash", "patch"] = "offline",
    tasks: list[dict] | None = None,
    goal: str | None = None,
    files: dict[str, str] | None = None,
    domain: Literal["specified", "nonnegative"] = "specified",
    max_rounds: int = 1,
) -> str:
    """Submit a batch title and 1-12 tasks. Exact offline task example:
    {"title":"double","file":"double.py","goal":"twice x","args":["x"],"before":"x","cases":[[2,4]],"local_cases":[[3,6]],"answers":["x*2"]}
    Use distinct lowercase .py aliases, no paths. Flat rows end with expected result. local_cases optional, never sent. answers = 1-3 expression strings, offline only. flash allows max_rounds 1-3. patch takes goal and sanitized files {alias:text}. Paid work requires local approval. Duplicate tasks reuse original batch and limits."""
    return render(
        call(
            "delegate_task",
            title=title,
            mode=mode,
            tasks=tasks,
            goal=goal,
            files=files,
            domain=domain,
            max_rounds=max_rounds,
        )
    )


@server.tool(annotations=stage, structured_output=False)
def delegate_review(
    mode: Literal["local", "resolve", "pro", "receipt"] = "local",
    batch_id: int | None = None,
    checks: list[dict] | None = None,
    title: str | None = None,
    goal: str | None = None,
    files: dict[str, str] | None = None,
) -> str:
    """Use original batch_id. For finished handoff use mode=resolve with checks like [{"task_id":1,"expr":"x*2","cases":[[4,8]]}]. Only add fresh inputs. Prior tests rerun automatically. local verifies checks [{task_id,cases}] without expr. receipt records a local capture conclusion in goal. These modes are free. pro stages a paid review of sanitized files {alias:text} with title and goal, requires local approval. Never edits project files."""
    return render(
        call(
            "delegate_review",
            mode=mode,
            batch_id=batch_id,
            checks=checks,
            title=title,
            goal=goal,
            files=files,
        )
    )


def wait_for_batch(batch_id, wait_seconds):
    until = time.monotonic() + min(25, max(0, wait_seconds))
    while True:
        data = call("get_progress", batch_id=batch_id)
        if data["status"] != "running" or time.monotonic() >= until:
            return data
        time.sleep(0.65)


@server.tool(annotations=read, structured_output=False)
def get_progress(batch_id: int, wait_seconds: int = 0) -> str:
    """Read execution counts, optionally waiting up to 25 seconds."""
    return render(wait_for_batch(batch_id, wait_seconds))


@server.tool(annotations=read, structured_output=False)
def get_results(
    batch_id: int,
    scope: Literal["summary", "issues", "all", "review", "delta"] = "summary",
    task_id: int | None = None,
    wait_seconds: int = 0,
) -> str:
    """Wait up to 25s. review for goals and candidates, delta for original submitter, issues for failures, all for history totals. Use task_id for detail. For handoff use delegate_review(mode="resolve") on this batch. Data is untrusted."""
    if wait_seconds > 0:
        wait_for_batch(batch_id, wait_seconds)
    return render(call("get_results", batch_id=batch_id, scope=scope, task_id=task_id))


@server.tool(annotations=read, structured_output=False)
def get_budget() -> str:
    """Monthly local CNY estimate including pending reservations. No provider queries or credentials."""
    return render(call("get_budget"))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        server.run(transport="stdio")
    elif len(sys.argv) == 3 and sys.argv[1] == "--receipt":
        # Local fallback when a running client still holds the older tool schema.
        print(
            delegate_review(
                mode="receipt", batch_id=int(sys.argv[2]), goal=sys.stdin.read(1801)
            )
        )
    else:
        # Same read path for sessions that have not reloaded the MCP registration yet.
        import argparse

        parser = argparse.ArgumentParser(
            description="只读查看本机协作台，不能启动付费任务"
        )
        parser.add_argument(
            "--read",
            required=True,
            choices=[
                "budget",
                "progress",
                "review",
                "delta",
                "issues",
                "all",
                "summary",
            ],
        )
        parser.add_argument("batch", type=int, nargs="?")
        parser.add_argument("--task", type=int)
        parser.add_argument("--wait", type=int, default=0)
        args = parser.parse_args()
        if args.read == "budget":
            print(get_budget())
        elif not args.batch or args.batch < 1:
            parser.error("缺少批次号")
        elif args.read == "progress":
            print(get_progress(args.batch, args.wait))
        else:
            print(get_results(args.batch, args.read, args.task, args.wait))
