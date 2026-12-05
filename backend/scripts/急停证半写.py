"""急停证半写：红钮已落、急停证写一半进程即死的崩溃现场。

票一（提交）：栓甲扳起、急停世代+1 —— 红钮已落。
旁路票（提交）：栓下漏写 2 个活点 —— 示波器还在写新角。
证票（不提交）：急停证写一半，进程即死 —— 整票退，急停证空。

重启后由 estop_seal_gate.启动核 回收：砍半证回空、泄漏活点退回栓前、
栓保持扳（失败闭）。用法：
    python3 backend/scripts/急停证半写.py
    # 然后重启后端（启动时 初始化库 → 启动核），看 /api/教索核
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import 连接  # noqa: E402
from app.modules import 教索栈  # noqa: E402


def main() -> None:
    c = 连接()
    教索栈.初始化(c)
    row = c.execute("SELECT * FROM 急停栓 WHERE 臂号='臂甲'").fetchone()
    新世代 = row["世代"] + 1
    ts = time.time()

    # 票一（提交）：栓落、世代+1 —— 红钮已落
    c.execute("BEGIN IMMEDIATE")
    c.execute(
        "UPDATE 急停栓 SET 态='扳',世代=?,时=? WHERE 臂号='臂甲'",
        (新世代, ts),
    )
    c.commit()
    print(f"票一已提交：栓甲扳起，急停世代 {新世代}（急停证未发）", flush=True)

    # 旁路票（提交）：栓下漏写 2 个活点 —— 示波器还在写
    基 = c.execute(
        "SELECT COALESCE(MAX(序),0) FROM 录点链 WHERE 臂号='臂甲'"
    ).fetchone()[0]
    for i in range(2):
        c.execute(
            "INSERT INTO 录点链(点号,臂号,位姿摘要,序,态,时,票号,急停世代)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (
                f"点-旁路-半写-{int(ts * 1000)}-{i}",
                "臂甲",
                f"半写泄漏{i}",
                基 + i + 1,
                "活",
                ts + 1,
                "票-旁路-半写",
                新世代,
            ),
        )
    c.commit()
    print("旁路票已提交：栓下漏写 2 个活点（红钮已落，示波器还在写）", flush=True)

    # 证票（不提交）：急停证写一半，进程即死 —— 整票退，证空
    c.execute("BEGIN IMMEDIATE")
    c.execute(
        "INSERT INTO 急停证册(证号,臂号,急停世代,态,时) VALUES(?,?,?,?,?)",
        (f"急证-臂甲-{新世代:04d}", "臂甲", 新世代, "半截", time.time()),
    )
    print("证票写一半，进程即死：急停证未提交，重启后回空", flush=True)
    print("下一步：重启后端，启动核回收后查 /api/教索核（证无、活点退回栓前）", flush=True)
    os._exit(0)  # 模拟崩溃：证票随进程消亡，未提交即回滚


if __name__ == "__main__":
    main()
