# 派发与验收参数

## 图文回填

任意目录的旧会话可用本机签名入口。先读该批次的 `review`，确认图文任务编号及尚无回执。将下方编号和文字换成实际内容。仅记录本机复核，不触发付费流程。同一批次不允许用不同内容覆盖结论。

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
"复核结论及测试范围" | & "$env:LOCALAPPDATA\RelayDesk\mcp-env\Scripts\python.exe" -I -X utf8 "$env:LOCALAPPDATA\RelayDesk\app\relay_mcp.py" --receipt 11
```

## 逐行修复

仅在本机用 `%LOCALAPPDATA%\RelayDesk\app\local_repair.py`。审查前由调用方用 `fingerprint(sources)` 固定文件名到源码文本的快照摘要，并限定允许修改的文件别名。Codex 给出保留缩进的完整原行和新行，例如 `{"minute.py":[["    return s//60","    return (s+59)//60"]]}`。没有修改时返回 `{}`。

`preview(sources, expected, raw, allowed)` 使用当前源码、先前保存的摘要、原始 JSON 文本和允许的别名集合，在内存中返回修改后的副本和差异。每个文件最多 8 处，每条原行须唯一。摘要过期、原行冲突或语法错误时整组拒绝。预览只检查格式、范围和语法。Codex 仍要核对行为与副作用，确认可信后在隔离副本上重跑失败用例与全套回归。禁止直接执行外部回复。

## 派发示例

离线验收可直接使用以下 `delegate_task` 参数。整数或布尔输入，最后一列是期望值，支持受限的 Python 表达式，每题 1 至 3 条候选。

```json
{"mode":"offline","title":"本地验收示例","tasks":[{"title":"向上取整","file":"minute.py","goal":"非负秒数按开始的分钟计费","args":["s"],"before":"s//60","cases":[[0,0],[1,1],[60,1],[61,2]],"local_cases":[[120,2],[121,3]],"answers":["(s+59)//60"]}]}
```

- 批量开发用 `delegate_task(mode="flash",title=...,tasks=...)`，移除 answers，限 1 至 12 道独立题，默认一轮。确有需要才设 `max_rounds=2` 或 `3`，后续只发失败项。全部参数为非负整数时可设 `domain="nonnegative"`。
- 片段开发用 `delegate_task(mode="patch",title=...,goal=...,files={"sample.py":"脱敏片段"})`。独立审查用 `delegate_review(mode="pro",title=...,goal=...,files=...)`。最多 6 个别名，序列化后合计最多 9500 字节，不能使用路径。各一次，建议不自动执行。
- 追加验收用 `delegate_review(mode="local",batch_id=N,checks=[{"task_id":1,"cases":[[120,2]]}])`。仅对已结束的协作批次中 handoff 表达式用 `mode="resolve"`，每项还须提供 `expr` 和全新的测试输入。原用例和追加用例都通过才会整组写入看板。仍须复核，未自动合并。

每题可加 `local_cases`。最多 64 行，输入不得与公开用例重复。只在本地验收，不给 DeepSeek 及其重试。失败立即转交。接手时提供的追加输入须与这两组都不同。数据依然可由本机看板、导出单和 Codex 访问。
