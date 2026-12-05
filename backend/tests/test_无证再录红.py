"""无证再录红：工程旁路落栓无证，再录即红；旁路臂急停票串不进本臂。"""
from app.db import 连接, 库路径
from app.modules import 教索栈, estop_seal_gate


def setup_function():
    if 库路径.exists():
        库路径.unlink()
    c = 连接()
    教索栈.初始化(c)
    教索栈.清场归零(c)
    c.close()


def test_旁路臂急停票串不进本臂():
    c = 连接()
    教索栈.灌一撮录点(c, 1)
    estop_seal_gate.工程旁路落栓(c, "臂乙")  # 邻臂旁路落栓
    核乙 = 教索栈.教索核(c, "臂乙")
    assert 核乙["急停态"] == "扳" and 核乙["急停证有无"] == "无"
    核甲 = 教索栈.教索核(c, "臂甲")
    # 邻臂急停票不得抬本臂可录灯，本臂世代不被串动
    assert 核甲["可录"] is True and 核甲["急停世代"] == 0 and 核甲["急停证有无"] == "无"
    ok = 教索栈.灌一撮录点(c, 1)  # 本臂仍绿
    assert ok["ok"]
    assert estop_seal_gate.证册(c, "臂乙") == []  # 旁路不发证
    assert estop_seal_gate.证册(c, "臂甲") == []  # 票不串臂
    c.close()


def test_无证再录红():
    c = 连接()
    教索栈.灌一撮录点(c, 1)
    estop_seal_gate.工程旁路落栓(c, "臂甲")  # 本臂旁路落栓：无证
    bad = 教索栈.灌一撮录点(c, 1)  # 无证再录红
    assert bad["ok"] is False and bad["错码"] == "急停栓下"
    核 = 教索栈.教索核(c)
    assert 核["急停证有无"] == "无" and 核["可录"] is False
    assert 核["错码"] == "急停未拒写" and 核["核对位"] == "未齐"
    assert 教索栈.情概况(c)["录点活"] == 1  # 活点未涨
    # 松栓后须绿：旁路栓也能正常松，松后可录
    教索栈.松急停(c)
    ok = 教索栈.灌一撮录点(c, 1)
    assert ok["ok"]
    assert 教索栈.教索核(c)["核对位"] == "通过"
    c.close()
