"""触发句 → (SetType, SetCode) 规则表（由 mine_timings.py 统计得出，只用于怪兽）。

优先级从上到下，第一条命中即用。魔法/陷阱不走这里。
"""
from __future__ import annotations

import re

TRIGGER_RULES: list[tuple[str, str, str | None]] = [
    # 召唤 / 特殊召唤
    (r"召唤·特殊召唤|召唤或者特殊召唤", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SUMMON_SUCCESS"),
    (r"特殊召唤成功|特殊召唤时", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS"),
    (r"召唤成功", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SUMMON_SUCCESS"),
    # 离场 / 墓地 / 除外
    (r"被战斗·效果破坏|被战斗或者效果破坏", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_DESTROYED"),
    (r"被战斗破坏|战斗破坏", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BATTLE_DESTROYING"),
    (r"被送去墓地|送去墓地时|被送入墓地", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_TO_GRAVE"),
    (r"被除外|除外时", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_REMOVE"),
    (r"从场上离开|离开场上", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_LEAVE_FIELD"),
    # 战斗
    (r"攻击宣言|攻击时", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_ATTACK_ANNOUNCE"),
    # 反转
    (r"反转|翻转", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_FLIP", None),
    # 起动：墓地/手卡/场上主动发动
    (r"主要阶段|自己回合", "EFFECT_TYPE_IGNITION", None),
    (r"在墓地存在|墓地的这张卡", "EFFECT_TYPE_IGNITION", None),
    (r"在手卡存在|手卡的这张卡", "EFFECT_TYPE_IGNITION", None),
    # 陷阱卡发动时
    (r"的效果发动时|效果发动时", "EFFECT_TYPE_QUICK_O", "EVENT_CHAINING"),
]


def match(seg: str) -> tuple[str, str | None] | None:
    for pat, type_, code in TRIGGER_RULES:
        if re.search(pat, seg):
            return type_, code
    return None
