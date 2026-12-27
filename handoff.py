"""Desk-only approvals. An offer is a routing identifier, never an authorization."""

import hashlib
import json
import secrets
import re
import time
import dispatch as d

KINDS = ("rules", "hours")
TTL = 1800
ROUTE = re.compile(r"(rules|hours)-[a-f0-9]{20}")


def custom_draft(board, obj, save):
    """A link can carry a plan, never a command, payment approval or receipt."""
    d.require(set(obj) == ({"raw", "confirm"} if save else {"raw"}))
    raw = obj["raw"]
    d.require(
        type(raw) is str and 0 < len(raw.encode()) <= 16000,
        "链接内容为空或过长，请改用导入任务单",
    )

    def unique(pairs):
        out = dict(pairs)
        d.require(len(out) == len(pairs), "任务单中有重复字段")
        return out

    try:
        plan = json.loads(raw, object_pairs_hook=unique)
    except json.JSONDecodeError:
        raise ValueError("链接内容不完整，请让 GPT 重新生成") from None
    d.require(type(plan) is dict and type(plan.get("tasks")) is list)
    live = not any(type(t) is dict and "answers" in t for t in plan["tasks"])
    d.validate(plan, live)
    key = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    for b in board.all():
        if b.get("draft") == key:
            return {"id": b["id"], "live": live}
    if not save:
        return {"plan": plan, "live": live}
    d.require(
        obj["confirm"] == ("prepare-only" if live else "offline"), "请核对任务模式"
    )
    return {"id": board.add(plan, live, draft=key)}


def plan(kind):
    if kind == "rules":
        return d.sample()
    d.require(kind == "hours")
    return dict(
        title="跨日计时与计费复核",
        tasks=[
            dict(
                title="按次日计算时长",
                file="duration.py",
                goal="从开始到结束，同一时刻时长为 0，跨日按 24 小时循环",
                args=["start", "end"],
                before="end - start if end > start else end - start + 24",
                cases=[[23, 1, 2], [8, 8, 0], [1, 22, 21], [23, 0, 1]],
                answers=["(end - start) % 24"],
            ),
            dict(
                title="每小时计费 3 元",
                file="charge.py",
                goal="每小时 3 元，按整小时计费",
                args=["hours"],
                before="hours * 2",
                cases=[[0, 0], [2, 6], [23, 69]],
                answers=["hours * 3"],
                depends=[1],
            ),
            dict(title="整理复核结论", kind="report", depends=[1, 2]),
        ],
    )


class Offers:
    def __init__(self, board):
        self.board = board
        self.pending = {}

    def new(self, kind):
        self.pending[kind] = (
            kind + "-" + secrets.token_hex(10),
            int(time.time()) + TTL,
        )

    def published(self):
        current = int(time.time())
        for kind in KINDS:
            if kind not in self.pending or self.pending[kind][1] <= current:
                self.new(kind)
        return dict(
            offers={k: v[0] for k, v in self.pending.items()}, last=self.receipt()
        )

    def lookup(self, ticket):
        d.require(type(ticket) is str and ROUTE.fullmatch(ticket), "未知演练链接")
        kind = ticket.split("-")[0]
        for b in self.board.all():
            if b.get("offer") == ticket and not b["live"]:
                return kind, b["id"], None
        item = self.pending.get(kind)
        d.require(
            item and ticket == item[0] and time.time() < item[1],
            "链接已失效或服务重启，请让 GPT 重新查询",
        )
        return kind, None, item[1]

    def preview(self, ticket):
        kind, n, end = self.lookup(ticket)
        p = plan(kind)
        return dict(
            title=p["title"],
            id=n,
            expires=end,
            items=[
                dict(title=t["title"], cases=len(t.get("cases", [])))
                for t in p["tasks"]
            ],
        )

    def accept(self, obj):
        d.require(
            set(obj) == {"ticket", "confirm"} and obj["confirm"] == "offline",
            "只能确认固定的离线演练",
        )
        kind, n, _ = self.lookup(obj["ticket"])
        if n is not None:
            return n
        n = self.board.add(plan(kind), offer=obj["ticket"])
        self.new(kind)
        return n

    def receipt(self):
        # Do not expose IDs, text, times, paths, balances or results of arbitrary batches.
        b = next(
            (x for x in self.board.all() if x.get("offer") and not x["live"]), None
        )
        if b is None or not 0 <= time.time() - b["accepted"] < TTL:
            return None
        kind = b["offer"].split("-")[0]
        tasks = b["tasks"]
        if kind not in KINDS or [t["spec"] for t in tasks] != plan(kind)["tasks"]:
            return None
        return dict(
            kind=kind,
            ref=b["offer"][-6:],
            state=b["status"],
            tries=sum(t["tries"] for t in tasks),
            checks=sum(len(t["spec"].get("cases", [])) for t in tasks),
            passed=sum(
                len(t["spec"]["cases"]) for t in tasks if t["state"] == "review"
            ),
            **{
                s: sum(t["state"] == s for t in tasks)
                for s in ("review", "handoff", "done", "blocked")
            },
        )
