"""教索主链：示教录点 → 回放 → 急停互锁 → 围栏核证。"""
from __future__ import annotations

import hashlib
import itertools
import threading
import time
from typing import Any

from app.modules import estop_seal_gate


DDL = """
CREATE TABLE IF NOT EXISTS 录点链 (
  点号 TEXT PRIMARY KEY,
  臂号 TEXT NOT NULL,
  位姿摘要 TEXT NOT NULL,
  序 INTEGER NOT NULL,
  态 TEXT NOT NULL,
  时 REAL NOT NULL DEFAULT 0,
  票号 TEXT NOT NULL DEFAULT '',
  急停世代 INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS 回放轨 (
  轨号 TEXT PRIMARY KEY,
  链号 TEXT NOT NULL,
  进度序 INTEGER NOT NULL,
  态 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 急停栓 (
  栓号 TEXT PRIMARY KEY,
  臂号 TEXT NOT NULL DEFAULT '',
  态 TEXT NOT NULL,
  时 REAL NOT NULL,
  世代 INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS 围栏区 (
  区号 TEXT PRIMARY KEY,
  名 TEXT NOT NULL,
  边界摘要 TEXT NOT NULL,
  态 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 关节态 (
  臂号 TEXT PRIMARY KEY,
  当前摘要 TEXT NOT NULL,
  更新时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 传感册 (
  传感号 TEXT PRIMARY KEY,
  臂号 TEXT NOT NULL,
  读数摘要 TEXT NOT NULL,
  时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 回放账 (
  账号 TEXT PRIMARY KEY,
  轨号 TEXT NOT NULL,
  结果 TEXT NOT NULL,
  时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 空桩 (
  名 TEXT PRIMARY KEY,
  说明 TEXT NOT NULL,
  态 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 半截脏 (
  键 TEXT PRIMARY KEY,
  脏 INTEGER NOT NULL
);
"""

_票序锁 = threading.Lock()
_票序 = itertools.count(1)


def _下一票序() -> int:
    with _票序锁:
        return next(_票序)


def _确保列(c, 表: str, 列: str, 定义: str) -> None:
    有 = [r[1] for r in c.execute(f"PRAGMA table_info({表})")]
    if 列 not in 有:
        c.execute(f"ALTER TABLE {表} ADD COLUMN {列} {定义}")


def 初始化(c) -> None:
    c.executescript(DDL)
    estop_seal_gate.初始化(c)
    # 旧库迁移：补急停禁录所需列
    for 列, 定义 in (("时", "REAL NOT NULL DEFAULT 0"), ("票号", "TEXT NOT NULL DEFAULT ''"), ("急停世代", "INTEGER NOT NULL DEFAULT 0")):
        _确保列(c, "录点链", 列, 定义)
    _确保列(c, "急停栓", "臂号", "TEXT NOT NULL DEFAULT ''")
    _确保列(c, "急停栓", "世代", "INTEGER NOT NULL DEFAULT 0")
    c.execute("UPDATE 急停栓 SET 臂号='臂甲' WHERE 栓号='栓甲' AND 臂号=''")
    if c.execute("SELECT COUNT(*) FROM 急停栓").fetchone()[0] > 0:
        # 旧库迁移才补邻臂栓；空库交给清场归零统一播种
        c.execute(
            "INSERT OR IGNORE INTO 急停栓(栓号,臂号,态,时,世代) VALUES(?,?,?,?,?)",
            ("栓乙", "臂乙", "松", time.time(), 0),
        )
    c.commit()


def _now() -> float:
    return time.time()


def _摘要(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def 清场归零(c) -> dict:
    for t in ("录点链", "回放轨", "围栏区", "关节态", "传感册", "回放账", "半截脏", "急停证册", "拒录账", "急停世代链"):
        c.execute(f"DELETE FROM {t}")
    c.execute("DELETE FROM 急停栓")
    ts = _now()
    c.execute(
        "INSERT INTO 急停栓(栓号,臂号,态,时,世代) VALUES(?,?,?,?,?)",
        ("栓甲", "臂甲", "松", ts, 0),
    )
    c.execute(
        "INSERT INTO 急停栓(栓号,臂号,态,时,世代) VALUES(?,?,?,?,?)",
        ("栓乙", "臂乙", "松", ts, 0),
    )
    c.execute(
        "INSERT INTO 围栏区(区号,名,边界摘要,态) VALUES(?,?,?,?)",
        ("区甲", "作业围栏", _摘要("fence-A"), "开"),
    )
    c.execute(
        "INSERT INTO 关节态(臂号,当前摘要,更新时) VALUES(?,?,?)",
        ("臂甲", _摘要("home"), _now()),
    )
    c.execute(
        "INSERT INTO 传感册(传感号,臂号,读数摘要,时) VALUES(?,?,?,?)",
        ("感甲", "臂甲", _摘要("0"), _now()),
    )
    c.execute("INSERT INTO 半截脏(键,脏) VALUES('录点',0)")
    c.commit()
    return {"ok": True, "急停": "松", "围栏": 1}


def 灌一撮录点(c, 条数: int = 3, 臂号: str = "臂甲") -> dict:
    n = max(1, min(条数, 6))
    # 栓态与录点写同票失败闭收束：闸与写在同一条 IMMEDIATE 票里
    estop_seal_gate._确保票(c)
    闸 = estop_seal_gate.录点闸(c, 臂号)
    if not 闸["放行"]:
        estop_seal_gate.记拒(c, 臂号, 闸)
        c.commit()
        return {
            "ok": False,
            "错码": "急停栓下",
            "臂号": 臂号,
            "拒位号": 闸["拒位号"],
            "急停世代": 闸["世代"],
        }
    ts = _now()
    票号 = f"票-{臂号}-{int(ts * 1000)}-{_下一票序()}"
    基 = c.execute(
        "SELECT COALESCE(MAX(序),0) FROM 录点链 WHERE 臂号=?", (臂号,)
    ).fetchone()[0]
    出 = []
    摘要 = ""
    for i in range(n):
        点号 = f"点-{票号}-{i}"
        摘要 = _摘要(f"pose-{臂号}-{基 + i + 1}-{ts}")
        c.execute(
            "INSERT INTO 录点链(点号,臂号,位姿摘要,序,态,时,票号,急停世代)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (点号, 臂号, 摘要, 基 + i + 1, "活", ts, 票号, 闸["世代"]),
        )
        出.append({"点号": 点号, "序": 基 + i + 1})
    c.execute(
        "INSERT OR REPLACE INTO 关节态(臂号,当前摘要,更新时) VALUES(?,?,?)",
        (臂号, 摘要, ts),
    )
    c.commit()
    return {"ok": True, "行": 出, "票号": 票号, "臂号": 臂号, "急停世代": 闸["世代"]}


def 开回放(c) -> dict:
    栓 = c.execute("SELECT 态 FROM 急停栓 WHERE 栓号='栓甲'").fetchone()
    if 栓 and 栓["态"] == "扳":
        return {"ok": False, "错码": "急停已扳"}
    点 = c.execute(
        "SELECT COUNT(*) FROM 录点链 WHERE 臂号='臂甲' AND 态='活'"
    ).fetchone()[0]
    if 点 == 0:
        return {"ok": False, "错码": "无活录点"}
    栏 = c.execute("SELECT 态 FROM 围栏区 WHERE 区号='区甲'").fetchone()
    if 栏 and 栏["态"] != "开":
        return {"ok": False, "错码": "围栏已封"}
    ts = _now()
    轨号 = f"轨-{int(ts)}"
    c.execute("UPDATE 回放轨 SET 态='停' WHERE 态='放'")
    c.execute(
        "INSERT INTO 回放轨(轨号,链号,进度序,态) VALUES(?,?,?,?)",
        (轨号, "链甲", 点, "放"),
    )
    c.execute(
        "INSERT INTO 回放账(账号,轨号,结果,时) VALUES(?,?,?,?)",
        (f"账-{轨号}", 轨号, "放成", ts),
    )
    c.commit()
    return {"ok": True, "轨号": 轨号, "进度序": 点}


def 扳急停(c, 臂号: str = "臂甲") -> dict:
    estop_seal_gate._确保票(c)
    证 = estop_seal_gate.落栓票(c, 臂号)
    ts = _now()
    放 = c.execute("SELECT 轨号 FROM 回放轨 WHERE 态='放'").fetchall()
    for row in 放:
        c.execute("UPDATE 回放轨 SET 态='停' WHERE 轨号=?", (row["轨号"],))
        c.execute(
            "INSERT INTO 回放账(账号,轨号,结果,时) VALUES(?,?,?,?)",
            (f"账-急-{row['轨号']}-{int(ts)}", row["轨号"], "急停打断", ts),
        )
    c.commit()
    return {
        "ok": True,
        "急停": "扳",
        "臂号": 臂号,
        "打断轨": len(放),
        "急停证号": 证["证号"],
        "急停世代": 证["世代"],
    }


def 松急停(c, 臂号: str = "臂甲") -> dict:
    estop_seal_gate._确保票(c)
    链 = estop_seal_gate.松栓票(c, 臂号)
    c.commit()
    return {"ok": True, "急停": "松", "臂号": 臂号, "急停世代": 链["世代"]}


def 半截录点(c) -> dict:
    c.execute("UPDATE 半截脏 SET 脏=1 WHERE 键='录点'")
    c.commit()
    return {"ok": True, "半截脏": True}


def 教索核(c, 臂号: str = "臂甲") -> dict:
    活点 = c.execute("SELECT COUNT(*) FROM 录点链 WHERE 态='活'").fetchone()[0]
    放中 = c.execute("SELECT COUNT(*) FROM 回放轨 WHERE 态='放'").fetchone()[0]
    栏 = c.execute("SELECT 态 FROM 围栏区 WHERE 区号='区甲'").fetchone()
    围栏态 = 栏["态"] if 栏 else "开"
    脏 = c.execute("SELECT 脏 FROM 半截脏 WHERE 键='录点'").fetchone()
    半截脏 = bool(脏 and 脏[0])
    闸核 = estop_seal_gate.核(c, 臂号)
    急停态 = 闸核["栓态"]
    急停松 = 急停态 == "松"
    围栏开 = 围栏态 == "开"
    # 无证活点上涨即错：栓下无证或栓下有泄漏 → 急停未拒写
    急停错 = 急停态 == "扳" and (闸核["急停证有无"] == "无" or 闸核["泄漏"])
    核对位 = "通过" if (not 半截脏 and 围栏开 and (急停松 or 放中 == 0) and not 急停错) else "未齐"
    return {
        "核对位": 核对位,
        "录点活": 活点,
        "回放中": 放中,
        "急停态": 急停态,
        "围栏态": 围栏态,
        "半截脏": 半截脏,
        "急停松": 急停松,
        "围栏开": 围栏开,
        "臂号": 臂号,
        "活点数": 闸核["活点数"],
        "急停世代": 闸核["急停世代"],
        "急停证有无": 闸核["急停证有无"],
        "急停证号": 闸核["急停证号"],
        "可录": 闸核["可录"],
        "错码": "急停未拒写" if 急停错 else "—",
    }


def 列表(c, 名: str) -> list[dict[str, Any]]:
    允许 = {
        "录点链",
        "回放轨",
        "急停栓",
        "围栏区",
        "关节态",
        "传感册",
        "回放账",
        "空桩",
        "急停证册",
        "拒录账",
        "急停世代链",
    }
    if 名 not in 允许:
        raise ValueError(f"未知表:{名}")
    rows = c.execute(f"SELECT * FROM {名}").fetchall()
    return [dict(r) for r in rows]


def 情概况(c) -> dict:
    闸核 = estop_seal_gate.核(c, "臂甲")
    return {
        "录点活": c.execute("SELECT COUNT(*) FROM 录点链 WHERE 态='活'").fetchone()[0],
        "回放中": c.execute("SELECT COUNT(*) FROM 回放轨 WHERE 态='放'").fetchone()[0],
        "急停态": (c.execute("SELECT 态 FROM 急停栓 WHERE 栓号='栓甲'").fetchone() or {"态": "松"})[
            "态"
        ],
        "围栏开": c.execute("SELECT COUNT(*) FROM 围栏区 WHERE 态='开'").fetchone()[0],
        "回放账": c.execute("SELECT COUNT(*) FROM 回放账").fetchone()[0],
        "空桩": c.execute("SELECT COUNT(*) FROM 空桩").fetchone()[0],
        "急停世代": 闸核["急停世代"],
        "可录": 闸核["可录"],
    }
