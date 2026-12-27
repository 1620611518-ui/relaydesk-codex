"""Preview small Python changes against an exact caller-held snapshot. No I/O or execution."""

import ast
import difflib
import hashlib
import json
import re


def fingerprint(sources):
    data = json.dumps(
        sources, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(data.encode("utf8")).hexdigest()


def _unique(pairs):
    if len(pairs) != len(dict(pairs)):
        raise ValueError("存在重复文件名")
    return dict(pairs)


def preview(sources, expected, raw, allowed):
    """Caller controls allowed filenames and expected fingerprint. Apply in memory only."""
    if type(sources) is not dict or fingerprint(sources) != expected:
        raise ValueError("基线已变化，请重新核对原文")
    if type(raw) is not str or len(raw.encode("utf8")) > 24000:
        raise ValueError("补丁过长或格式错误")
    changes = json.loads(raw, object_pairs_hook=_unique)
    if type(changes) is not dict or len(changes) > 12:
        raise ValueError("须为文件到修改清单的映射")
    revised = dict(sources)
    diffs = {}
    for name, edits in changes.items():
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]{0,35}\.py", name)
            or name not in allowed
            or name not in sources
        ):
            raise ValueError("目标文件不在本次允许范围")
        if type(edits) is not list or not 1 <= len(edits) <= 8:
            raise ValueError("每文件需要 1 到 8 处修改")
        before = sources[name]
        if type(before) is not str:
            raise ValueError("基线需为文本")
        lines = before.splitlines(keepends=True)
        seen = set()
        for pair in edits:
            if (
                type(pair) is not list
                or len(pair) != 2
                or not all(
                    type(s) is str and s.strip() and s.isprintable() and len(s) <= 512
                    for s in pair
                )
            ):
                raise ValueError("每处提供原行和新行，均须为非空单行")
            old, new = pair
            hits = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == old]
            if old == new or len(hits) != 1 or hits[0] in seen:
                raise ValueError("原行需唯一，不能重复或无变化")
            # Always compare with the original, never with prior edits in this packet.
            seen.add(hits[0])
        replacements = {old: new for old, new in edits}
        after = "".join(
            replacements.get(s.rstrip("\r\n"), s.rstrip("\r\n"))
            + s[len(s.rstrip("\r\n")) :]
            for s in lines
        )
        try:
            tree = ast.parse(after, filename=name)
            compile(tree, name, "exec")
        except (SyntaxError, RecursionError, ValueError) as exc:
            raise ValueError("补丁生成的 Python 语法无效") from exc
        revised[name] = after
        diffs[name] = "".join(
            difflib.unified_diff(
                before.splitlines(True),
                after.splitlines(True),
                "a/" + name,
                "b/" + name,
            )
        )
    return revised, diffs
