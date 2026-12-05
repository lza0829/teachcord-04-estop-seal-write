"""松栓可录：松栓后须绿，活点回升可回翻，松栓世代链可回翻。"""
from app.db import 连接, 库路径
from app.modules import 教索栈, estop_seal_gate


def setup_function():
    if 库路径.exists():
        库路径.unlink()
    c = 连接()
    教索栈.初始化(c)
    教索栈.清场归零(c)
    c.close()


def test_松栓后可录且世代链可回翻():
    c = 连接()
    教索栈.灌一撮录点(c, 1)
    教索栈.扳急停(c)
    bad = 教索栈.灌一撮录点(c, 1)
    assert bad["ok"] is False
    r = 教索栈.松急停(c)
    assert r["ok"] and r["急停"] == "松" and r["急停世代"] == 1
    核 = 教索栈.教索核(c)
    assert 核["可录"] is True and 核["错码"] == "—"  # 松栓后须绿
    ok = 教索栈.灌一撮录点(c, 2)
    assert ok["ok"] and ok["急停世代"] == 1
    核2 = 教索栈.教索核(c)
    assert 核2["活点数"] == 3 and 核2["核对位"] == "通过"  # 活点回升须绿
    # 松栓世代链可回翻：落栓 → 松栓，证号挂在落栓事件上
    链 = estop_seal_gate.世代链(c, "臂甲")
    assert [row["事件"] for row in 链] == ["落栓", "松栓"]
    assert 链[0]["证号"] == "急证-臂甲-0001" and 链[0]["世代"] == 1
    c.close()


def test_再扳再松世代续链():
    c = 连接()
    教索栈.扳急停(c)
    教索栈.松急停(c)
    r = 教索栈.扳急停(c)
    assert r["急停证号"] == "急证-臂甲-0002" and r["急停世代"] == 2
    教索栈.松急停(c)
    链 = estop_seal_gate.世代链(c, "臂甲")
    assert [row["事件"] for row in 链] == ["落栓", "松栓", "落栓", "松栓"]
    assert [row["世代"] for row in 链] == [1, 1, 2, 2]
    册 = estop_seal_gate.证册(c, "臂甲")
    assert [row["证号"] for row in 册] == ["急证-臂甲-0001", "急证-臂甲-0002"]
    c.close()
