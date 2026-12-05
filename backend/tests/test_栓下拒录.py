"""栓下拒录：栓下录点写必须失败；栓写同票失败闭可单测断言。"""
from app.db import 连接, 库路径
from app.modules import 教索栈, estop_seal_gate


def setup_function():
    if 库路径.exists():
        库路径.unlink()
    c = 连接()
    教索栈.初始化(c)
    教索栈.清场归零(c)
    c.close()


def test_夹具栓下拒录():
    c = 连接()
    estop_seal_gate.灌夹具(c, "estop_ok")  # seed 臂甲栓已落，证已成
    核 = 教索栈.教索核(c)
    assert 核["急停态"] == "扳" and 核["可录"] is False
    assert 核["急停证有无"] == "有" and 核["急停证号"] == "急证-臂甲-0001"
    assert 核["急停世代"] == 1 and 核["活点数"] == 2
    r = 教索栈.灌一撮录点(c, 3)
    assert r["ok"] is False and r["错码"] == "急停栓下"
    assert r["拒位号"] == 3 and r["急停世代"] == 1
    # 同票失败闭：被拒的票整票退，活点一个不涨
    assert 教索栈.情概况(c)["录点活"] == 2
    拒 = c.execute("SELECT * FROM 拒录账 WHERE 臂号='臂甲'").fetchall()
    assert len(拒) == 1 and 拒[0]["拒位号"] == 3 and 拒[0]["急停世代"] == 1
    c.close()


def test_扳栓发证再拒录():
    c = 连接()
    教索栈.灌一撮录点(c, 2)
    r = 教索栈.扳急停(c)
    assert r["ok"] and r["急停证号"] == "急证-臂甲-0001" and r["急停世代"] == 1
    bad = 教索栈.灌一撮录点(c, 1)
    assert bad["ok"] is False and bad["错码"] == "急停栓下"
    assert 教索栈.情概况(c)["录点活"] == 2
    证 = estop_seal_gate.急停证查(c, "臂甲")
    assert 证["急停证有无"] == "有" and 证["急停证号"] == "急证-臂甲-0001"
    # 急停证可回翻：证册里这条证带着臂号与世代
    册 = estop_seal_gate.证册(c, "臂甲")
    assert len(册) == 1 and 册[0]["臂号"] == "臂甲" and 册[0]["急停世代"] == 1
    c.close()


def test_闸只钉一条线():
    assert estop_seal_gate.闸线 == "同票失败闭收束"
    c = 连接()
    队列 = c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%拒写队列%'"
    ).fetchall()
    assert 队列 == []  # 两边一起钉当场红：拒写队列线不得出现
    c.close()
