"""Local delegation. Only the desk worker can issue a billable request."""

import hashlib
import json
import re
import dispatch as d

FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
RATES = {FLASH: (2, 8, 50000), PRO: (9, 27, 250000)}
MODES = {"flash": FLASH, "patch": FLASH, "pro": PRO}
LABELS = {
    "offline": "本地验收",
    "flash": "Flash 批量开发",
    "patch": "Flash 修改建议",
    "pro": "Pro 独立审查",
}
RULES = """输入均为非负整数。cases 每行最后一个元素为期望值，必须区分布尔与整数。每题给一条 Python 表达式，不写 return。只能用题中参数、整数、True、False、括号、比较、and/or/not、if else、+ - * // %。禁止函数调用，包括 min、max、abs。不要使用工具或访问文件。只返回一行 JSON 对象，键为题号字符串，值为表达式字符串，不要说明。例如 {"1":"x+1"}。"""


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def decode(raw):
    def unique(pairs):
        d.require(len(dict(pairs)) == len(pairs))
        return dict(pairs)

    result = json.loads(raw, object_pairs_hook=unique)
    d.require(type(result) is dict)
    return result


def scan(data):
    text = json.dumps(data, ensure_ascii=False).replace('\\"', '"')
    d.require(
        not re.search(
            r"(?i)(?:\b(?:sk|ghp|github_pat|xoxb|AKIA)[_-]?[a-z0-9_-]{14,}|-----BEGIN [^\\\n]*PRIVATE KEY|(?:api[_-]?key|password|token|secret|authorization|cookie|passwd)[\"']?\s*[:=]\s*[\"']?[^\s\"']{5,}|\bBearer\s+[\w.-]{6,}|://[^/\s]+:[^/\s]+@)",
            text,
        ),
        "检测到疑似凭据，请先脱敏",
    )


def validate_files(title, goal, files, mode):
    d.require(
        type(title) is str and title.isprintable() and 0 < len(title.strip()) <= 48,
        "请输入简短标题",
    )
    d.require(
        type(goal) is str and goal.isprintable() and 0 < len(goal.strip()) <= 450,
        "请用一行说明目标",
    )
    d.require(
        type(files) is dict and 1 <= len(files) <= 6, "需要 1 至 6 个已脱敏的文件片段"
    )
    for name, code in files.items():
        d.require(
            re.fullmatch(
                r"[a-zA-Z][a-zA-Z0-9_-]{0,48}\.(?:py|js|jsx|ts|tsx|css|html|go|rs|java|md|sql|json|c|cpp|h|vue)",
                name,
            )
            and type(code) is str
            and code.strip()
            and "\x00" not in code,
            "仅支持文件别名与文本片段，不读取磁盘路径",
        )
    scan([title, goal, files])
    d.require(
        len(compact(files).encode()) <= 9500, "片段过长，请缩小范围至 9500 字节以内"
    )
    try:
        body = d.team.package("review" if mode == "pro" else "develop", goal, files)
    except d.team.Failure as e:
        raise ValueError(str(e)) from None
    return body


def spec(t):
    return {k: t[k] for k in ("goal", "args", "before", "cases")}


def request_body(b):
    mode = b["channel"]
    if mode in ("pro", "patch"):
        s = b["tasks"][0]["spec"]
        body = validate_files(b["title"], s["goal"], s["files"], mode)
        body.update(model=MODES[mode], max_tokens=1800 if mode == "pro" else 1200)
    else:
        items = {}
        for i, t in enumerate(b["tasks"], 1):
            if t["state"] not in ("waiting", "retry"):
                continue
            item = spec(t["spec"])
            if t["history"]:
                h = t["history"][-1]
                item["previous"] = dict(expr=h["expr"], note=h["note"])
            items[str(i)] = item
        rules = (
            RULES
            if b.get("domain") == "nonnegative"
            else RULES.replace("输入均为非负整数。", "输入范围以各题目标为准。")
        )
        message = (
            "独立修正每题的 before，输出所列每一题的最终答案。"
            + rules
            + "\n"
            + compact(items)
        )
        body = dict(
            model=FLASH,
            messages=[dict(role="user", content=message)],
            response_format={"type": "json_object"},
            thinking={"type": "disabled"},
            max_tokens=1200,
            stream=False,
        )
    scan(body["messages"])
    d.require(
        len(compact(body["messages"]).encode()) <= 14500,
        "消息过长，未发出请求，请拆分任务",
    )
    return body


def quote(b):
    mode = b["channel"]
    remaining = max(0, b["round_limit"] - len(b.get("group_usage", [])))
    return dict(
        model=MODES[mode],
        local_checks=sum(len(t["spec"].get("local_cases", [])) for t in b["tasks"]),
        max_calls=remaining,
        reserve_micro=RATES[MODES[mode]][2] * remaining,
        messages=request_body(b)["messages"],
    )


def validate_expression_tasks(title, tasks, live, domain):
    """Keep local cases separate from the public contract and every retry."""
    d.require(isinstance(tasks, list) and all(type(t) is dict for t in tasks))
    public = [{k: v for k, v in t.items() if k != "local_cases"} for t in tasks]
    d.validate(dict(title=title, tasks=public), live)
    for t in tasks:
        if "local_cases" not in t:
            continue
        d.require("cases" in t, "仅表达式任务支持本地用例")
        local = t["local_cases"]
        extra = {**spec(t), "title": t["title"], "file": t["file"], "cases": local}
        d.validate(dict(title=title, tasks=[extra]), True)
        seen = {compact(row[:-1]) for row in t["cases"]}
        d.require(
            all(compact(row[:-1]) not in seen for row in local),
            "本地用例须使用不同于公开用例的输入",
        )
        if domain == "nonnegative":
            d.require(all(type(x) is int and x >= 0 for row in local for x in row[:-1]))


def prepare(
    board,
    mode,
    title,
    tasks=None,
    goal=None,
    files=None,
    domain="specified",
    max_rounds=1,
):
    d.require(
        type(max_rounds) is int
        and 1 <= max_rounds <= 3
        and (mode == "flash" or max_rounds == 1),
        "仅 Flash 批量开发可选 1 到 3 轮",
    )
    d.require(
        mode in LABELS and domain in ("specified", "nonnegative"), "不支持该派发模式"
    )
    if mode in ("patch", "pro"):
        d.require(not tasks and domain == "specified")
        validate_files(title, goal, files, mode)
        tasks = [dict(title=title, goal=goal, files=files, kind=mode)]
    else:
        d.require(not files and not goal)
        validate_expression_tasks(title, tasks, mode == "flash", domain)
        if mode == "flash":
            d.require(
                all(not t.get("depends") and "kind" not in t for t in tasks),
                "仅合并独立任务，请将依赖拆成下一批",
            )
            if domain == "nonnegative":
                d.require(
                    all(
                        type(v) is int and v >= 0
                        for t in tasks
                        for case in t["cases"]
                        for v in case[:-1]
                    )
                )
    scan([title, tasks])
    key = hashlib.sha256(
        json.dumps([mode, title, tasks, domain], sort_keys=True).encode()
    ).hexdigest()
    for old in board.all():
        if old.get("relay_id") == key:
            return status(old, duplicate=True)
    meta = dict(
        channel=mode,
        relay_id=key,
        domain=domain,
        group_usage=[],
        round_limit=max_rounds,
    )
    if mode != "offline":
        request_body(
            dict(
                **meta,
                title=title,
                tasks=[dict(spec=s, state="waiting", history=[]) for s in tasks],
            )
        )
    n = board.enqueue(
        dict(title=title, tasks=tasks), live=mode != "offline", metadata=meta
    )
    if mode == "offline" and not any(
        x["status"] == "running" or any(t["state"] == "running" for t in x["tasks"])
        for x in board.all()
    ):
        board.start(n)
    return status(board.batch(n), duplicate=False)


def status(b, **extra):
    states = [t["state"] for t in b["tasks"]]
    active = b["status"] in ("ready", "paused", "budget") and b["live"]
    cost = sum(t["cost"] for t in b.get("group_usage", [])) + sum(
        h["cost"] for t in b["tasks"] for h in t["history"]
    )
    cost += b.get("reconciled_cost", 0)
    return dict(
        batch_id=b["id"],
        title=b["title"],
        mode=b.get("channel", "legacy" if b["live"] else "offline"),
        status=b["status"],
        needs_local_approval=active,
        max_rounds=b.get("round_limit") if b["live"] else None,
        counts={k: states.count(k) for k in sorted(set(states))},
        resolved_by_codex=[
            i
            for i, t in enumerate(b["tasks"], 1)
            if "resolution" in t or "receipt" in t
        ],
        estimated_cny=cost / 1e6,
        url=f"http://127.0.0.1:8787/#batch-{b['id']}",
        **extra,
    )


def review_packet(b, task_id, delta=False):
    """One compact, self-contained pass for Codex. Retain all candidates and exceptions."""
    info = status(b)
    packet = {
        k: info[k]
        for k in ("batch_id", "status", "counts", "estimated_cny", "resolved_by_codex")
    }
    packet.update(untrusted_data=True, items={})
    if delta:
        packet["candidates"] = {}
        packet["requires_original_tasks"] = True
    if b.get("domain") == "nonnegative":
        packet["domain"] = "nonnegative"
    if b["status"] != "finished":
        packet.update(
            needs_local_approval=info["needs_local_approval"], url=info["url"]
        )
    for i, t in enumerate(b["tasks"], 1):
        if task_id is not None and task_id != i:
            continue
        s = t["spec"]
        last = t.get("resolution") or (t["history"] or [{}])[-1]
        if (
            delta
            and t["state"] == "review"
            and last.get("ok")
            and last.get("expr")
            and "cases" in s
        ):
            packet["candidates"][str(i)] = last["expr"]
            continue
        row = {"state": t["state"], "goal": s.get("goal", s["title"])}
        packet["items"][str(i)] = row
        if b.get("channel") == "capture":
            from capture import packet as intake

            row.update(intake(b))
        if s.get("depends"):
            row["depends"] = s["depends"]
        if "cases" in s:
            row.update(args=s["args"], checks=len(s["cases"]))
            if s.get("local_cases"):
                row["local_checks"] = len(s["local_cases"])
            if "resolution" in t:
                row["additional_checks"] = len(last["cases"])
        if "proposal" in last:
            row["proposal"] = last["proposal"]
        if last.get("expr"):
            row["candidate"] = last["expr"]
        if t["state"] not in ("review", "done") or not (
            last.get("expr") or "proposal" in last
        ):
            row["note"] = t["note"]
            if "cases" in s:
                row.update(file=s["file"], before=s["before"], cases=s["cases"])
                if s.get("local_cases"):
                    row["local_cases"] = s["local_cases"]
    return packet


def results(b, scope="summary", task_id=None):
    d.require(scope in ("summary", "issues", "all", "review", "delta"))
    if task_id is not None:
        d.require(
            type(task_id) is int and 1 <= task_id <= len(b["tasks"]), "任务编号超出范围"
        )
    if scope in ("review", "delta"):
        return review_packet(b, task_id, scope == "delta")
    rows = []
    for i, t in enumerate(b["tasks"], 1):
        if task_id is not None and i != task_id:
            continue
        failed = t["state"] in ("handoff", "blocked", "uncertain")
        findings = bool(
            t["history"] and t["history"][-1].get("proposal", {}).get("findings")
        )
        if scope == "issues" and not (failed or findings):
            continue
        s = t["spec"]
        row = dict(
            task=i,
            name=s["title"],
            state=t["state"],
            attempts=t["tries"],
            note=t["note"][:240],
        )
        if "cases" in s:
            row["checks"] = len(s["cases"])
            if s.get("local_cases"):
                row["local_checks"] = len(s["local_cases"])
        if b.get("channel") == "capture" and scope in ("all", "issues"):
            from capture import packet as intake

            row.update(intake(b), goal=s["goal"])
        if "resolution" in t:
            row.update(resolved=True, additional_checks=len(t["resolution"]["cases"]))
        if (scope == "all" or failed or findings or task_id is not None) and (
            t["history"] or "resolution" in t
        ):
            last = t.get("resolution") or t["history"][-1]
            if "proposal" in last:
                row["proposal"] = last["proposal"]
            elif last.get("expr"):
                row["candidate"] = last["expr"]
        if (failed or task_id is not None) and "file" in s:
            if s.get("local_cases"):
                row["local_cases"] = s["local_cases"]
            row.update(
                file=s["file"],
                goal=s["goal"],
                before=s["before"],
                args=s["args"],
                cases=s["cases"],
                depends=s.get("depends", []),
            )
        rows.append(row)
    return status(b, items=rows, rounds=b.get("group_usage", []), untrusted_data=True)


def check_more(b, checks):
    d.require(type(checks) is list and 1 <= len(checks) <= 12, "请提供独立用例")
    rows = []
    for item in checks:
        d.require(type(item) is dict and set(item) == {"task_id", "cases"})
        i = item["task_id"]
        d.require(type(i) is int and 1 <= i <= len(b["tasks"]))
        t = b["tasks"][i - 1]
        last = t.get("resolution") or (t["history"] or [{}])[-1]
        d.require(
            "cases" in t["spec"] and last.get("expr"),
            "任务没有可复核的候选",
        )
        spec = dict(t["spec"], cases=item["cases"])
        spec.pop("depends", None)
        spec.pop("answers", None)
        spec.pop("local_cases", None)
        d.validate(dict(title="独立复核", tasks=[spec]), True)
        ok, note = d.check(spec, last["expr"])
        rows.append(dict(task=i, passed=ok, note=note))
    return dict(
        batch_id=b["id"], local=True, checks=rows, passed=all(r["passed"] for r in rows)
    )


def resolve(board, b, checks):
    """Attach a tested local correction without mutating model history or the project."""
    d.require(
        b.get("channel") in ("flash", "offline") and b["status"] == "finished",
        "仅允许接手已结束的表达式批次",
    )
    d.require(type(checks) is list and 1 <= len(checks) <= 12)
    seen = set()
    changed = False
    for item in checks:
        d.require(type(item) is dict and set(item) == {"task_id", "cases", "expr"})
        i = item["task_id"]
        d.require(type(i) is int and 1 <= i <= len(b["tasks"]) and i not in seen)
        seen.add(i)
        t = b["tasks"][i - 1]
        if "resolution" in t:
            old = t["resolution"]
            d.require(
                item["expr"] == old["expr"]
                and compact(item["cases"]) == compact(old["cases"]),
                "该任务已有接手记录，不允许覆盖",
            )
            continue
        s = t["spec"]
        d.require(t["state"] == "handoff" and "cases" in s, "只允许接手失败的表达式")
        expr = item["expr"]
        d.parse(expr, s["args"])
        d.require(expr != s["before"], "没有改动")
        extra = {
            **spec(s),
            "title": s["title"],
            "file": s["file"],
            "cases": item["cases"],
        }
        d.validate(dict(title="接手验收", tasks=[extra]), True)
        inputs = {compact(c[:-1]) for c in s["cases"] + s.get("local_cases", [])}
        d.require(
            all(compact(c[:-1]) not in inputs for c in extra["cases"]),
            "请补充未用过的测试输入",
        )
        for plan in (dict(s, cases=s["cases"] + s.get("local_cases", [])), extra):
            ok, note = d.check(plan, expr)
            d.require(ok, f"第 {i} 项未通过，{note}")
        note = f"Codex 接手，原有 {len(inputs)} 项和追加 {len(extra['cases'])} 项用例通过，未合并"
        t.update(
            state="review",
            note=note,
            resolution=dict(
                expr=expr,
                ok=True,
                note=note,
                diff=d.delta(s, expr),
                time=d.now(),
                cases=extra["cases"],
                previous_note=t["note"],
            ),
        )
        changed = True
    if changed:
        with board.db:
            board.save(b)
    return status(b, updated=changed)


def command(board, tool, params):
    d.require(type(params) is dict)
    if tool == "get_budget":
        d.require(not params)
        w = board.wallet()
        return dict(
            month=w["month"],
            **{
                k + "_cny": w[k] / 1e6
                for k in ("limit", "used", "held", "external", "left")
            },
            valid_until=d.PRICE_THROUGH,
            scope="本机估算，账户其他开销需手工登记",
        )
    if tool == "delegate_task":
        d.require(
            set(params)
            <= {"title", "mode", "tasks", "goal", "files", "domain", "max_rounds"}
            and params.get("mode") in ("offline", "flash", "patch")
        )
        return prepare(board, **params)
    if tool == "delegate_review":
        if params.get("mode") == "receipt":
            from capture import receipt

            d.require(set(params) == {"mode", "batch_id", "goal"})
            return receipt(board, params["batch_id"], params["goal"])
        if params.get("mode") in ("local", "resolve"):
            d.require(
                set(params) == {"mode", "batch_id", "checks"}
                and type(params["batch_id"]) is int
                and 0 < params["batch_id"] < 2**53
            )
            if params["mode"] == "resolve":
                return resolve(board, board.batch(params["batch_id"]), params["checks"])
            return check_more(board.batch(params["batch_id"]), params["checks"])
        d.require(
            params.get("mode") == "pro"
            and set(params) == {"mode", "title", "goal", "files"}
        )
        return prepare(board, **params)
    n = params.get("batch_id")
    d.require(type(n) is int and 0 < n < 2**53)
    if tool == "get_progress":
        d.require(set(params) == {"batch_id"})
        return status(board.batch(n))
    if tool == "get_results":
        d.require(set(params) <= {"batch_id", "scope", "task_id"})
        return results(
            board.batch(n), params.get("scope", "summary"), params.get("task_id")
        )
    raise ValueError("不支持该操作")


def invoke(body):
    """Return text and measured usage. If OpenCode drops a known response, retain the bill."""
    measured = []

    def answer():
        d.require(not measured)
        data = d.team.api(d.vault.read(), body)
        usage = data["usage"]
        p, c = usage["prompt_tokens"], usage["completion_tokens"]
        d.require(
            type(p) is int
            and 0 < p <= 20000
            and type(c) is int
            and 0 <= c <= body["max_tokens"]
        )
        measured.append((p, c))
        a = data["choices"][0]
        content = a["message"]["content"]
        return content if a["finish_reason"] == "stop" and type(content) is str else ""

    try:
        raw = (
            d.relay.opencode(compact(body["messages"]), answer)
            if body["model"] == FLASH
            else answer()
        )
    except Exception:
        if not measured:
            raise
        raw = ""
    return raw, measured[0]


def evaluate_file(s, mode, obj):
    try:
        scan(obj)
        d.require(len(compact(obj).encode()) <= 18000)
        result = d.team.validate(
            "review" if mode == "pro" else "develop", obj, s["files"]
        )
        if mode == "pro":
            fields = ("file", "line", "issue", "example", "suggestion")
            result["findings"] = [{k: r[k] for k in fields} for r in result["findings"]]
            for row in result["findings"]:
                d.require(row["line"] <= len(s["files"][row["file"]].splitlines()))
            note = f"独立审查报告 {len(result['findings'])} 项，需由 Codex 核实"
        else:
            note = "已核对替换位置，仅生成差异，未执行或写入项目"
        d.require(len(compact(result).encode()) < 32000)
        result["baselines"] = {
            name: hashlib.sha256(text.encode()).hexdigest()
            for name, text in s["files"].items()
        }
        return True, note, result
    except (ValueError, TypeError, KeyError, d.team.Failure):
        return False, "模型建议无效或不完整，交给 Codex 核实", None


def group_step(board, lock, n):
    """One request per round. Pause is observed only after the in-flight response."""
    with lock:
        b = board.batch(n)
        if b["status"] != "running":
            return False
        pending = {
            str(i): t
            for i, t in enumerate(b["tasks"], 1)
            if t["state"] in ("waiting", "retry")
        }
        attempt = len(b["group_usage"]) + 1
        if not pending or attempt > b["round_limit"]:
            for t in pending.values():
                t.update(state="handoff", note="已达到本批次请求上限")
            b["status"] = "finished"
            with board.db:
                board.save(b)
            return False
        mode = b["channel"]
        rate_in, rate_out, reserve = RATES[MODES[mode]]
        try:
            body = request_body(b)
        except Exception:
            for t in pending.values():
                t.update(state="handoff", note="请求在本地校验时被拦截，未发送")
            b["status"] = "finished"
            with board.db:
                board.save(b)
            return False
        with board.db:
            board.db.execute("BEGIN IMMEDIATE")
            if board.wallet()["left"] < reserve or d.now()[:10] > d.PRICE_THROUGH:
                b["status"] = "budget"
                for t in pending.values():
                    t["note"] = "预算不足或计价到期，未发送"
                board.save(b)
                return False
            row = board.db.execute(
                "insert into ledger(month,batch,cost,hold) values(?,?,0,?)",
                (d.month(), n, reserve),
            ).lastrowid
            for t in pending.values():
                t.update(state="running", note="正在等待批量回复")
            board.save(b)
    try:
        raw, (p, c) = invoke(body)
        cost = p * rate_in + c * rate_out
        d.require(0 <= cost <= reserve)
    except Exception:
        with lock, board.db:
            b["status"] = "uncertain"
            for t in pending.values():
                t.update(state="uncertain", note="请求中断，请先核账，未自动重发")
            board.save(b)
        return False
    try:
        answers = decode(raw)
        if mode == "flash":
            d.require(
                answers.keys() <= pending.keys()
                and all(type(v) is str for v in answers.values())
            )
    except (ValueError, TypeError, RecursionError):
        answers = {}
    failed = []
    for key, t in pending.items():
        s = t["spec"]
        expr = ""
        proposal = None
        local_failed = False
        if mode == "flash":
            try:
                value = answers.get(key, "")
                d.parse(value, s["args"])
                expr = value
                ok, note = d.check(s, expr)
                if ok and expr == s["before"]:
                    ok, note = False, "候选与原表达式完全相同"
                if ok and s.get("local_cases"):
                    ok, note = d.check_local(s, expr)
                    local_failed = not ok
            except (ValueError, TypeError, RecursionError, OverflowError):
                ok, note = False, "请按原题号提交合法表达式，用 if else 代替函数调用"
        else:
            ok, note, proposal = evaluate_file(s, mode, answers)
        if not ok:
            failed.append(key)
        h = dict(
            expr=expr,
            ok=ok,
            note=note,
            diff=d.delta(s, expr) if expr else "",
            time=d.now(),
            cost=0,
            tokens=None,
        )
        if proposal is not None:
            h["proposal"] = proposal
        t["history"].append(h)
        t.update(
            state="review"
            if ok
            else "retry"
            if attempt < b["round_limit"] and not local_failed
            else "handoff",
            note=note,
            tries=attempt,
        )
    b["group_usage"].append(
        dict(sent=list(pending), failed=failed, input=p, output=c, cost=cost)
    )
    with lock, board.db:
        current = board.batch(n)
        remaining = any(t["state"] in ("waiting", "retry") for t in b["tasks"])
        b["status"] = current["status"] if remaining else "finished"
        board.db.execute("update ledger set cost=?,hold=0 where id=?", (cost, row))
        board.save(b)
    return True
