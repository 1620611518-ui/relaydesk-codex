"""Run from the installed MCP environment. No Codex session or external request."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

APP = Path(os.environ["LOCALAPPDATA"]) / "RelayDesk/app"
if not (APP / "desk.py").is_file():
    raise SystemExit("先运行 python publish_global.py --apply")
sys.path.insert(0, str(APP))
import desk

# Use a private loopback port and a disposable database, even if 8787 is busy.
CHILD = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import relay_mcp as bridge
bridge.ROOT = Path(sys.argv[2])
bridge.PORT = int(sys.argv[3])
bridge.BASE = f"http://127.0.0.1:{bridge.PORT}"
bridge.server.run(transport="stdio")
"""


async def exercise(root, port):
    params = StdioServerParameters(
        command=sys.executable, args=["-I", "-B", "-X", "utf8", "-c", CHILD,
                                      str(APP), str(root), str(port)], cwd=str(root)
    )
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
        await client.initialize()
        names = {t.name for t in (await client.list_tools()).tools}
        if names != {"get_progress", "get_budget", "delegate_task", "delegate_review", "get_results"}:
            raise RuntimeError(names)

        async def call(name, **kwargs):
            result = await client.call_tool(name, kwargs)
            if result.isError:
                raise RuntimeError(result.content[0].text)
            return json.loads(result.content[0].text)

        before = await call("get_budget")
        task = dict(title="托盘", file="pallets.py", goal="每托盘至多12件，求最少托盘数",
                    args=["n"], before="n", answers=["n//12"],
                    cases=[[0, 0], [12, 1]], local_cases=[[13, 2]])
        packet = await call("delegate_task", mode="offline", title="安装自检", tasks=[task])
        n = packet["batch_id"]
        review = await call("get_results", batch_id=n, scope="review", wait_seconds=12)
        if review["items"]["1"]["state"] != "handoff":
            raise RuntimeError(review)
        await call("delegate_review", mode="resolve", batch_id=n,
                   checks=[dict(task_id=1, expr="(n+11)//12", cases=[[25, 3]])])
        final = await call("get_results", batch_id=n, scope="review")
        after = await call("get_budget")
        if (final["resolved_by_codex"] != [1] or final["estimated_cny"] != 0
                or final["items"]["1"]["candidate"] != "(n+11)//12"
                or before["used_cny"] != after["used_cny"] or after["held_cny"]):
            raise RuntimeError(final)
        print("MCP OK | 5 tools | offline > handoff > resolve > review | CNY 0")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app = desk.Desk(root)
        (root / "desk-session").write_text(app.bridge_secret, encoding="ascii")
        http = desk.listen(app, port=0)
        worker = threading.Thread(target=app.loop, daemon=True)
        listener = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        listener.start()
        try:
            asyncio.run(exercise(root, http.server_port))
        finally:
            http.shutdown()
            http.server_close()
            app.quit = True
            app.wake.set()
            worker.join(5)
            app.board.close()


if __name__ == "__main__":
    main()
