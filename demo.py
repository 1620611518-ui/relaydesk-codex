"""Offline example. Only the temporary board is written. No model required."""

from pathlib import Path
from tempfile import TemporaryDirectory
import delegation
import dispatch


def main():
    tasks = [
        dict(title="托盘数", file="pallets.py", goal="每托盘最多 12 件，求最少托盘数",
             args=["n"], before="n", answers=["n//12"],
             cases=[[0, 0], [12, 1], [24, 2]], local_cases=[[13, 2], [25, 3]]),
        dict(title="仓储费", file="storage.py", goal="前 3 天免费，之后每天 4 元",
             args=["d"], before="d*4", answers=["0 if d<=3 else (d-3)*4"],
             cases=[[0, 0], [3, 0], [6, 12]], local_cases=[[4, 4], [10, 28]]),
    ]
    with TemporaryDirectory() as tmp:
        board = dispatch.Board(Path(tmp))
        try:
            result = delegation.prepare(board, "offline", "仓储验收", tasks=tasks)
            number = result["batch_id"]
            while board.step():
                pass
            batch = board.batch(number)
            initial = delegation.results(batch, "review")
            if initial["counts"] != {"handoff": 1, "review": 1}:
                raise RuntimeError(initial)
            print("首次验收", initial["items"]["1"]["note"])
            fix = dict(task_id=1, expr="(n+11)//12",
                       cases=[[1, 1], [11, 1], [23, 2], [36, 3], [37, 4]])
            delegation.resolve(board, batch, [fix])
            batch = board.batch(number)
            final = delegation.results(batch, "review")
            if (final["resolved_by_codex"] != [1] or final["counts"] != {"review": 2}
                    or batch["tasks"][0]["history"][0]["ok"]
                    or final["estimated_cny"] != 0):
                raise RuntimeError(final)
            total = sum(row["checks"] + row["local_checks"] + row.get("additional_checks", 0)
                        for row in final["items"].values())
            print("预设修复", final["items"]["1"]["candidate"])
            print(f"复测 {total}/{total} 通过，已保留首次失败记录。额外 API 费用 0 元。")
        finally:
            board.close()


if __name__ == "__main__":
    main()
