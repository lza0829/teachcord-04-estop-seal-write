"""急停双入口交错：真双线程对撞 —— 急停入口（落栓/松栓）× 录点入口（灌点）。

不变量（栓侧只能红、同刻整票退）：
  1. 栓下录点写必须失败：活点不得落在栓窗（落栓→松栓区间）里；
  2. 栓态翻转与录点写同刻整票退：每张录点票要么全在要么全不在；
  3. 不错杀绿票：被拒的票必须落在栓窗里；
  4. 收尾一致：栓扳则急停证必有。

用法：python3 backend/scripts/急停双入口交错.py  （退出码 0 通过 / 1 失败）
"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import 连接  # noqa: E402
from app.modules import 教索栈  # noqa: E402

轮数 = 40
批量 = 2
结果 = {"绿": 0, "红": 0, "错": []}


def 录点入口():
    for _ in range(轮数):
        c = 连接()
        try:
            r = 教索栈.灌一撮录点(c, 批量, "臂甲")
            if r.get("ok"):
                结果["绿"] += 1
            elif r.get("错码") == "急停栓下":
                结果["红"] += 1
            else:
                结果["错"].append(f"录点异常回执:{r}")
        except Exception as e:  # noqa: BLE001
            结果["错"].append(f"录点异常:{e}")
        finally:
            c.close()
        time.sleep(0.002)


def 急停入口():
    for i in range(轮数):
        c = 连接()
        try:
            (教索栈.扳急停 if i % 2 == 0 else 教索栈.松急停)(c, "臂甲")
        except Exception as e:  # noqa: BLE001
            结果["错"].append(f"急停异常:{e}")
        finally:
            c.close()
        time.sleep(0.003)


def main() -> int:
    c = 连接()
    教索栈.初始化(c)
    教索栈.清场归零(c)
    c.close()

    t1 = threading.Thread(target=录点入口)
    t2 = threading.Thread(target=急停入口)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    c = 连接()
    问题 = []
    # 栓窗：世代链落栓/松栓事件排出栓下区间
    事件 = c.execute(
        "SELECT 事件,时 FROM 急停世代链 WHERE 臂号='臂甲' ORDER BY 时,链号"
    ).fetchall()
    栓窗 = []
    起 = None
    for e in 事件:
        if e["事件"] == "落栓":
            起 = e["时"]
        elif e["事件"] == "松栓" and 起 is not None:
            栓窗.append((起, e["时"]))
            起 = None
    if 起 is not None:
        栓窗.append((起, float("inf")))

    def 在栓窗(t: float) -> bool:
        return any(a <= t <= b for a, b in 栓窗)

    # 1. 栓侧只能红：活点不得落在栓窗
    for r in c.execute(
        "SELECT 点号,时 FROM 录点链 WHERE 臂号='臂甲' AND 态='活'"
    ).fetchall():
        if 在栓窗(r["时"]):
            问题.append(f"栓下漏写:{r['点号']}")
    # 2. 同刻整票退：票号计数必须整批
    for r in c.execute(
        "SELECT 票号,COUNT(*) AS n FROM 录点链 WHERE 臂号='臂甲' GROUP BY 票号"
    ).fetchall():
        if r["n"] != 批量:
            问题.append(f"半票:{r['票号']} 只有 {r['n']} 条")
    # 3. 不错杀绿票：被拒的票必须落在栓窗
    for r in c.execute("SELECT 拒号,时 FROM 拒录账 WHERE 臂号='臂甲'").fetchall():
        if not 在栓窗(r["时"]):
            问题.append(f"窗下误拒:{r['拒号']}")
    # 4. 收尾一致：栓扳则证必有
    核 = 教索栈.教索核(c)
    if 核["急停态"] == "扳" and 核["急停证有无"] != "有":
        问题.append("栓扳无证")
    c.close()
    问题 += 结果["错"]

    print(f"录点入口 {轮数} 次：绿 {结果['绿']}，红 {结果['红']}；急停入口 {轮数} 次")
    print(f"栓窗 {len(栓窗)} 段；活点 {核['活点数']}；末态 急停{核['急停态']} 证{核['急停证有无']}")
    if 问题:
        print("交错校验失败：")
        for q in 问题[:20]:
            print(" -", q)
        return 1
    print("交错校验通过：栓侧只能红，同刻整票退")
    return 0


if __name__ == "__main__":
    sys.exit(main())
