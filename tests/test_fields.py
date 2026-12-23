# -*- coding: utf-8 -*-
"""字段识别的标注用例：只断言关心到的字段，组合爆炸不重复断言。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fields  # noqa: E402

CASES: list[tuple[str, dict]] = [
    # —— 卡面字段 ——
    ("等级8的光属性龙族怪兽，攻击力3000，守备力2500",
     {"level": 8, "attribute": "光属性", "race": "龙族", "atk": 3000, "defense": 2500}),
    ("4星暗属性魔法师族，攻击力?，守备力1800",
     {"level": 4, "attribute": "暗属性", "race": "魔法师族", "atk": None, "defense": 1800}),
    ("阶级4的「英雄」超量怪兽", {"rank": 4, "quoted": "英雄", "kind": "超量"}),
    ("连接3的电子界族连接怪兽", {"link": 3, "race": "电子界族", "kind": "连接"}),
    ("速攻魔法卡", {"kind": "速攻魔法"}),
    ("反击陷阱卡", {"kind": "反击陷阱"}),
    ("永续魔法卡", {"kind": "永续魔法"}),
    ("卡名：深渊之仪", {"name": "深渊之仪"}),
    ("1回合1次，可以从卡组把1张卡加入手卡", {"once_per_turn": 1}),
    # —— 目标筛选 ——
    ("从卡组把1只等级4以下的调整加入手卡",
     {"effects": [{"steps": [{"filters": {"types": ["调整"], "level_max": 4, "location": "卡组"}}]}]}),
    ("从卡组把1只攻击力1000以上的龙族怪兽加入手卡",
     {"effects": [{"steps": [{"filters": {"race": "龙族", "atk_min": 1000}}]}]}),
    ("从卡组把1只等级7的怪兽特殊召唤",
     {"effects": [{"steps": [{"filters": {"level": 7}, "actions": ["特殊召唤"]}]}]}),
    # —— 数量 ——
    ("从卡组抽2张卡", {"effects": [{"steps": [{"count": {"exact": 2}, "actions": ["抽卡"]}]}]}),
    ("从卡组选1～2张魔法卡加入手卡",
     {"effects": [{"steps": [{"count": {"min": 1, "max": 2}}]}]}),
    ("选最多2张卡送去墓地", {"effects": [{"steps": [{"count": {"min": 0, "max": 2}}]}]}),
    ("双方各抽1张卡", {"effects": [{"steps": [{"count": {"exact": 1}}]}]}),
    ("丢弃2张手卡", {"effects": [{"cost": "丢弃2张手卡"}]}),
    ("抽两张卡", {"effects": [{"steps": [{"count": {"exact": 2}, "actions": ["抽卡"]}]}]}),
    # —— 时点 ——
    ("这张卡召唤成功时，破坏对方场上1张卡",
     {"effects": [{"timing": "这张卡召唤成功时", "steps": [{"actions": ["破坏"]}]}]}),
    ("对方怪兽的攻击宣言时，把那个攻击无效",
     {"effects": [{"steps": [{"actions": ["无效"]}]}]}),
    ("这张卡被破坏的场合，自己抽1张卡", {"effects": [{"timing": "这张卡被破坏的场合"}]}),
    # —— 代价 / 条件 ——
    ("支付800基本分，从卡组把1张卡加入手卡", {"effects": [{"cost": "支付800基本分,"}]}),
    ("把这张卡解放，破坏对方场上1张卡", {"effects": [{"cost": "把这张卡解放,"}]}),
    ("1回合1次，可以丢弃1张手卡，从卡组把1只龙族怪兽加入手卡",
     {"effects": [{"cost": "丢弃1张手卡,", "steps": [{"filters": {"race": "龙族"}}]}]}),
    ("自己场上没有怪兽的场合，可以把这张卡特殊召唤", {"effects": [{"conditions": ["Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)==0"]}]}),
    # —— 多效果 / 并列 ——
    ("破坏对方场上1张卡；那之后，自己抽1张卡",
     {"effects": [{"steps": [{"actions": ["破坏"]}, {"actions": ["抽卡"]}]}]}),
    ("破坏对方场上1张卡。那之后，自己抽1张卡",
     {"effects": [{"steps": [{"actions": ["破坏"]}, {"actions": ["抽卡"]}]}]}),
    ("把1只龙族怪兽或1只魔法师族怪兽加入手卡",
     {"effects": [{"steps": [{"unions": [{"members": [{"race": "龙族"}, {"race": "魔法师族"}]}]}]}]}),
    ("①：自己抽1张卡。②：把1张手卡送去墓地",
     {"effects": [{"steps": [{"actions": ["抽卡"]}]}, {"steps": [{"actions": ["送去墓地"]}]}]}),
]


def _walk(expected, got, path=""):
    """递归子集断言，返回失败列表。"""
    fails = []
    if isinstance(expected, dict):
        if not isinstance(got, dict):
            return [f"{path}: 期望 dict，得到 {type(got).__name__}"]
        for k, v in expected.items():
            if k not in got:
                fails.append(f"{path}.{k}: 缺失")
            else:
                fails += _walk(v, got[k], f"{path}.{k}")
    elif isinstance(expected, list):
        if not isinstance(got, list):
            return [f"{path}: 期望 list，得到 {type(got).__name__}"]
        if len(expected) > len(got):
            fails.append(f"{path}: 期望 {len(expected)} 项，得到 {len(got)} 项")
        for i, v in enumerate(expected[: len(got)]):
            fails += _walk(v, got[i], f"{path}[{i}]")
    elif expected != got:
        fails.append(f"{path}: 期望 {expected!r}，得到 {got!r}")
    return fails


def test_fields():
    total = passed = 0
    details = []
    for text, expected in CASES:
        total += 1
        got = fields.extract(text)
        fails = _walk(expected, got)
        if fails:
            details.append((text, fails))
        else:
            passed += 1
    for text, fails in details:
        print("FAIL", text)
        for f in fails:
            print("   ", f)
    print(f"字段用例 {passed}/{total} 通过（{passed / total:.0%}）")
    assert passed == total


if __name__ == "__main__":
    test_fields()

