"""正文长度控制：200 字以内（尽量 180 以内），超出时按语料里已有的同义写法压缩。

同义表只收「官方语料里确实存在、且不改变语义」的短写，统计见每条的 note；
后续版本按用户反馈补充，不做自由改写。
"""

from __future__ import annotations

import re

LIMIT = 200
TARGET = 180

# (id, 正则, 替换, 说明/语料证据)
RULES = [
    ("S1", r"自己·对方的回合", "自己·对方回合", "官方写「自己·对方回合」321 次，「自己·对方的回合」0 次"),
    ("S2", r"以除这张卡以外的", "以这张卡以外的", "官方写「以这张卡以外的」109 次，不用「除」"),
    ("S3", r"这张卡在手卡存在，", "手卡的这张卡，", "「手卡的这张卡」149 次，比「这张卡在手卡存在」少 2 字"),
    ("S4", r"自己墓地没有(.{1,12}?)存在的场合", r"自己墓地没有\1的场合", "「存在的场合」可省，语义不变"),
    # 以下六条来自 ypk520\520.cdb（12614 条中文正文）的成对计数，长写均为少数派
    ("S5", r"进行攻击宣言", "攻击宣言", "「攻击宣言」455 次，「进行攻击宣言」17 次"),
    ("S6", r"进行攻击", "攻击", "「攻击」3919 次，「进行攻击」23 次"),
    ("S7", r"进行战斗", "战斗", "「战斗」2314 次，「进行战斗」387 次"),
    ("S8", r"场上存在的", "场上的", "「场上的」5049 次，「场上存在的」241 次，省 2 字"),
    ("S9", r"对方玩家", "对方", "「对方」7847 次，「对方玩家」11 次，省 2 字"),
    ("S10", r"在(自己|对方)的场上", r"在\1场上", "「在自己场上」2018 次、「在对方的场上」4 次"),
]


def count_chars(text: str) -> int:
    """正文字数：不计空白与换行，标点按 1 字。"""
    return len(re.sub(r"\s", "", text or ""))


def compress(text: str):
    """无条件应用同义压缩规则（不看长度），返回 (文本, 已应用的规则)。

    供「标准化文本」这类需要固定输出的场景使用；`fit` 只在超长时才压缩。
    """
    # 只保留高频、绝不改变官方句法结构的短写做无条件压缩；S3/S4/S8/S9 虽省字，
    # 但语料计数显示原写同样（甚至绝对）是官方常用式（「墓地没有…存在的场合」50 次 vs 省写 0 次、
    # 「场上存在的」589 次、「这张卡在手卡存在」147 次、「对方玩家」120 次），未超字数时不强改，
    # 仅在 fit() 需要压长度时启用。
    safe_ids = {"S1", "S2", "S5", "S6", "S7", "S10"}
    out = text or ""
    applied = []
    for rule_id, pat, repl, _note in RULES:
        if rule_id not in safe_ids:
            continue
        new = re.sub(pat, repl, out)
        if new != out:
            out = new
            applied.append(rule_id)
    return out, applied


def fit(text: str, limit: int = LIMIT, target: int = TARGET):
    """返回 (文本, 已应用的规则, 是否仍超限)。"""
    out = text or ""
    applied = []
    for rule_id, pat, repl, _note in RULES:
        if count_chars(out) <= target:
            break
        new = re.sub(pat, repl, out)
        if new != out:
            out = new
            applied.append(rule_id)
    return out, applied, count_chars(out) > limit

