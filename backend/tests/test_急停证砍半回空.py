"""急停证砍半回空：砍半急停证重启后回空，活点退回栓前，栓保持扳（失败闭）。"""
from app.db import 连接, 库路径
from app.modules import 教索栈, estop_seal_gate


def setup_function():
    if 库路径.exists():
        库路径.unlink()
    c = 连接()
    教索栈.初始化(c)
    教索栈.清场归零(c)
    c.close()


def test_砍半急停证重启后回空():
    c = 连接()
    estop_seal_gate.灌夹具(c, "estop_torn")  # 栓扳 + 半截证 + 栓前2点 + 栓下泄漏2点
    assert 教索栈.情概况(c)["录点活"] == 4
    c.close()
    # 重启：初始化 + 启动核回收
    c = 连接()
    教索栈.初始化(c)
    回收 = estop_seal_gate.启动核(c)
    assert 回收["ok"] and len(回收["回收"]) == 1
    assert 回收["回收"][0]["臂号"] == "臂甲"
    assert 回收["回收"][0]["证回空"] == 1 and 回收["回收"][0]["退回点"] == 2
    核 = 教索栈.教索核(c)
    assert 核["急停证有无"] == "无"  # 砍半回空
    assert 核["活点数"] == 2  # 活点退回栓前
    assert 核["急停态"] == "扳" and 核["可录"] is False  # 失败闭：栓保持扳
    assert 核["错码"] == "急停未拒写" and 核["核对位"] == "未齐"
    册 = c.execute("SELECT * FROM 急停证册 WHERE 臂号='臂甲'").fetchall()
    assert all(row["态"] == "成" for row in 册)  # 半截证已清
    # 回收事件进了世代链，可回翻
    链 = estop_seal_gate.世代链(c, "臂甲")
    assert [row["事件"] for row in 链] == ["回收"]
    c.close()


def test_回收后松栓可录():
    c = 连接()
    estop_seal_gate.灌夹具(c, "estop_torn")
    estop_seal_gate.启动核(c)
    bad = 教索栈.灌一撮录点(c, 1)
    assert bad["ok"] is False and bad["错码"] == "急停栓下"
    教索栈.松急停(c)
    ok = 教索栈.灌一撮录点(c, 2)
    assert ok["ok"]
    核 = 教索栈.教索核(c)
    assert 核["可录"] is True and 核["活点数"] == 4 and 核["核对位"] == "通过"
    c.close()
