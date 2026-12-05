"""急停禁录闸（estop_seal_gate）：栓下录点写必须失败，急停证可回翻。

缺口：红钮已落，示波器却还在写新角；急停证空。
对外行为（定死）：
  1. 栓下录点写必须失败（错码 急停栓下，记拒录账，露拒位号）；
  2. 急停证（臂号、急停世代、证号，前缀 急证）可回翻；
  3. 无证活点上涨即错（教索核吐错码 急停未拒写）。

闸只钉一条线：栓态与录点写【同票失败闭收束】——录点闸与录点写、
栓态翻转与发证，都在同一条 BEGIN IMMEDIATE 票里，任何一步失败整票退。
不钉第二条线（急停世代票驱动拒写队列）；两边一起钉当场红——
启动核会断言不存在拒写队列表。
"""
from __future__ import annotations

import hashlib
import itertools
import json
import threading
import time
from typing import Any

from app.db import 预置目录

闸线 = "同票失败闭收束"  # 唯一允许钉的线；拒写队列线禁止同钉

DDL = """
CREATE TABLE IF NOT EXISTS 急停证册 (
  证号 TEXT PRIMARY KEY,
  臂号 TEXT NOT NULL,
  急停世代 INTEGER NOT NULL,
  态 TEXT NOT NULL,
  时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 拒录账 (
  拒号 TEXT PRIMARY KEY,
  臂号 TEXT NOT NULL,
  拒位号 INTEGER NOT NULL,
  急停世代 INTEGER NOT NULL,
  错码 TEXT NOT NULL,
  时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 急停世代链 (
  链号 TEXT PRIMARY KEY,
  臂号 TEXT NOT NULL,
  世代 INTEGER NOT NULL,
  事件 TEXT NOT NULL,
  证号 TEXT,
  时 REAL NOT NULL
);
"""

_序锁 = threading.Lock()
_序 = itertools.count(1)


def _next序() -> int:
    with _序锁:
        return next(_序)


def _now() -> float:
    return time.time()


def _摘要(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def 初始化(c) -> None:
    c.executescript(DDL)


def _确保票(c) -> None:
    """同票失败闭收束：调用方若尚未开票，这里开一条 IMMEDIATE 票。"""
    if not c.in_transaction:
        c.execute("BEGIN IMMEDIATE")


def _栓(c, 臂号: str):
    row = c.execute("SELECT * FROM 急停栓 WHERE 臂号=?", (臂号,)).fetchone()
    if row is None:
        raise ValueError(f"未知臂:{臂号}")
    return row


def _当前证(c, 臂号: str, 世代: int):
    return c.execute(
        "SELECT * FROM 急停证册 WHERE 臂号=? AND 急停世代=? AND 态='成'",
        (臂号, 世代),
    ).fetchone()


def 落栓票(c, 臂号: str) -> dict:
    """栓态翻转与发证同票：翻栓、世代+1、写急停证、记世代链，一步失败整票退。

    须在票内调用（_确保票）。已扳则幂等回现有证，不再涨世代。
    """
    _确保票(c)
    栓 = _栓(c, 臂号)
    if 栓["态"] == "扳":
        证 = _当前证(c, 臂号, 栓["世代"])
        return {"证号": 证["证号"] if 证 else "—", "世代": 栓["世代"], "已扳": True}
    ts = _now()
    世代 = 栓["世代"] + 1
    证号 = f"急证-{臂号}-{世代:04d}"
    c.execute(
        "UPDATE 急停栓 SET 态='扳',世代=?,时=? WHERE 臂号=?",
        (世代, ts, 臂号),
    )
    c.execute(
        "INSERT INTO 急停证册(证号,臂号,急停世代,态,时) VALUES(?,?,?,?,?)",
        (证号, 臂号, 世代, "成", ts),
    )
    c.execute(
        "INSERT INTO 急停世代链(链号,臂号,世代,事件,证号,时) VALUES(?,?,?,?,?,?)",
        (f"链-{臂号}-{世代:04d}-落", 臂号, 世代, "落栓", 证号, ts),
    )
    return {"证号": 证号, "世代": 世代, "已扳": False}


def 松栓票(c, 臂号: str) -> dict:
    """松栓同票：翻栓回松、记世代链（松栓世代链可回翻）。须在票内调用。"""
    _确保票(c)
    栓 = _栓(c, 臂号)
    if 栓["态"] == "松":
        return {"世代": 栓["世代"], "已松": True}
    ts = _now()
    世代 = 栓["世代"]
    c.execute("UPDATE 急停栓 SET 态='松',时=? WHERE 臂号=?", (ts, 臂号))
    c.execute(
        "INSERT INTO 急停世代链(链号,臂号,世代,事件,证号,时) VALUES(?,?,?,?,?,?)",
        (f"链-{臂号}-{世代:04d}-松", 臂号, 世代, "松栓", None, ts),
    )
    return {"世代": 世代, "已松": False}


def 录点闸(c, 臂号: str) -> dict:
    """栓态与录点写同票：闸读栓态必须在录点写同一条票里（失败闭）。"""
    栓 = _栓(c, 臂号)
    if 栓["态"] == "扳":
        拒位号 = (
            c.execute(
                "SELECT COALESCE(MAX(序),0) FROM 录点链 WHERE 臂号=?", (臂号,)
            ).fetchone()[0]
            + 1
        )
        return {"放行": False, "世代": 栓["世代"], "拒位号": 拒位号}
    return {"放行": True, "世代": 栓["世代"]}


def 记拒(c, 臂号: str, 闸: dict) -> dict:
    """拒录账：栓下录点写被拒这一事件要落账（拒位号露在录点链页）。"""
    ts = _now()
    拒号 = f"拒-{臂号}-{闸['世代']:04d}-{int(ts * 1000)}-{_next序()}"
    c.execute(
        "INSERT INTO 拒录账(拒号,臂号,拒位号,急停世代,错码,时) VALUES(?,?,?,?,?,?)",
        (拒号, 臂号, 闸["拒位号"], 闸["世代"], "急停栓下", ts),
    )
    return {"拒号": 拒号, "拒位号": 闸["拒位号"]}


def 急停证查(c, 臂号: str) -> dict:
    """读急证：当前世代的成证；无证即无。"""
    栓 = _栓(c, 臂号)
    证 = _当前证(c, 臂号, 栓["世代"])
    return {
        "臂号": 臂号,
        "栓态": 栓["态"],
        "急停世代": 栓["世代"],
        "急停证有无": "有" if 证 else "无",
        "急停证号": 证["证号"] if 证 else "—",
        "可录": 栓["态"] == "松",
    }


def 证册(c, 臂号: str) -> list[dict[str, Any]]:
    """急停证回翻：本臂全部证（含已回收态），别臂证串不进来。"""
    rows = c.execute(
        "SELECT * FROM 急停证册 WHERE 臂号=? ORDER BY 时,证号", (臂号,)
    ).fetchall()
    return [dict(r) for r in rows]


def 世代链(c, 臂号: str) -> list[dict[str, Any]]:
    """世代链回翻：落栓/松栓/回收事件按时序。"""
    rows = c.execute(
        "SELECT * FROM 急停世代链 WHERE 臂号=? ORDER BY 时,链号", (臂号,)
    ).fetchall()
    return [dict(r) for r in rows]


def 核(c, 臂号: str) -> dict:
    """教索核旁证：臂号、急停证有无、活点数、急停世代、可录、泄漏。"""
    栓 = _栓(c, 臂号)
    证 = _当前证(c, 臂号, 栓["世代"])
    活点 = c.execute(
        "SELECT COUNT(*) FROM 录点链 WHERE 臂号=? AND 态='活'", (臂号,)
    ).fetchone()[0]
    泄漏 = c.execute(
        "SELECT COUNT(*) FROM 录点链 WHERE 臂号=? AND 态='活' AND 时>?",
        (臂号, 栓["时"]),
    ).fetchone()[0] if 栓["态"] == "扳" else 0
    return {
        "臂号": 臂号,
        "栓态": 栓["态"],
        "急停世代": 栓["世代"],
        "急停证有无": "有" if 证 else "无",
        "急停证号": 证["证号"] if 证 else "—",
        "活点数": 活点,
        "可录": 栓["态"] == "松",
        "泄漏": 泄漏 > 0,
    }


def 启动核(c) -> dict:
    """重启回收：砍半急停证回空，无证栓下泄漏活点退回栓前，栓保持扳（失败闭）。

    顺带断言闸只钉了一条线：若出现拒写队列表（第二条线）当场红。
    """
    队列 = c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%拒写队列%'"
    ).fetchall()
    if 队列:
        raise ValueError("闸钉了两条线：同票失败闭收束与拒写队列不得同钉")
    _确保票(c)
    回收 = []
    for 栓 in c.execute("SELECT * FROM 急停栓").fetchall():
        臂号 = 栓["臂号"]
        n证 = c.execute(
            "DELETE FROM 急停证册 WHERE 臂号=? AND 态='半截'", (臂号,)
        ).rowcount
        n点 = 0
        if 栓["态"] == "扳" and _当前证(c, 臂号, 栓["世代"]) is None:
            n点 = c.execute(
                "DELETE FROM 录点链 WHERE 臂号=? AND 态='活' AND 时>?",
                (臂号, 栓["时"]),
            ).rowcount
        if n证 or n点:
            c.execute(
                "INSERT INTO 急停世代链(链号,臂号,世代,事件,证号,时) VALUES(?,?,?,?,?,?)",
                (
                    f"链-{臂号}-{栓['世代']:04d}-收-{int(_now() * 1000)}-{_next序()}",
                    臂号,
                    栓["世代"],
                    "回收",
                    None,
                    _now(),
                ),
            )
            回收.append({"臂号": 臂号, "证回空": n证, "退回点": n点})
    c.commit()
    return {"ok": True, "回收": 回收}


def 灌夹具(c, 名: str) -> dict:
    """灌急停夹具（estop_ok / estop_torn）：seed 臂甲栓已落。

    estop_ok：栓扳 + 成证 + 栓前活点（健康栓下）。
    estop_torn：栓扳 + 半截证 + 栓前活点 + 栓下泄漏活点（砍半现场）。
    """
    p = 预置目录 / f"{名}.json"
    if not p.exists():
        raise ValueError(f"未知夹具:{名}")
    d = json.loads(p.read_text(encoding="utf-8"))
    臂号 = d["臂号"]
    世代 = int(d["急停世代"])
    ts = _now()
    _确保票(c)
    for t in ("录点链", "急停证册", "拒录账"):
        c.execute(f"DELETE FROM {t} WHERE 臂号=?", (臂号,))
    c.execute(
        "UPDATE 急停栓 SET 态=?,世代=?,时=? WHERE 臂号=?",
        (d["栓态"], 世代, ts, 臂号),
    )
    证 = d.get("急停证")
    if 证:
        c.execute(
            "INSERT INTO 急停证册(证号,臂号,急停世代,态,时) VALUES(?,?,?,?,?)",
            (证["证号"], 臂号, 世代, 证["态"], ts),
        )
    序 = 0
    for i in range(int(d.get("栓前活点", 0))):
        序 = i + 1
        c.execute(
            "INSERT INTO 录点链(点号,臂号,位姿摘要,序,态,时,票号,急停世代)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (
                f"点-夹具-{名}-前-{i}",
                臂号,
                _摘要(f"夹具-{名}-前-{i}"),
                序,
                "活",
                ts - 100,
                f"票-夹具-{名}-前",
                世代 - 1,
            ),
        )
    for j in range(int(d.get("泄漏活点", 0))):
        c.execute(
            "INSERT INTO 录点链(点号,臂号,位姿摘要,序,态,时,票号,急停世代)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (
                f"点-夹具-{名}-漏-{j}",
                臂号,
                _摘要(f"夹具-{名}-漏-{j}"),
                序 + j + 1,
                "活",
                ts + 100,
                f"票-夹具-{名}-漏",
                世代,
            ),
        )
    c.commit()
    return {"ok": True, "夹具": 名, "臂号": 臂号}


def 工程旁路落栓(c, 臂号: str) -> dict:
    """急停工程旁路（隔离）：只翻栓态，不发证、不记链、不涨世代。

    旁路与互锁隔离：不进路由、不进世代链，仅供测试与回收演练；
    旁路臂的急停票串不进本臂（按臂号隔离）。
    """
    c.execute("UPDATE 急停栓 SET 态='扳',时=? WHERE 臂号=?", (_now(), 臂号))
    c.commit()
    return {"ok": True, "旁路": True, "臂号": 臂号}
