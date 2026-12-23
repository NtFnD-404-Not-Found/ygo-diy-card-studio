"""官方写法对齐：把「非官方但同义」的表述改成官方（zh-CN）习惯的说法。

依据（对 14,032 张有发售日卡片的统计 + 26,153 组中日句对）：
- 2024 年后官方中文里「才能发动」占 89.5%，「可以发动」只有 1.4%；
- 触发条件「的场合」76.4%，纯「时」9.2%；
- 中日句对是一一对应的直译（条件前置比例 66%/70%），差异集中在虚词与情态：
  日文「発動できる」→「才能发动」，「特殊召喚できる」→「才能特殊召唤」，
  「このカード名」→「这个卡名的」，「墓地へ送る」→「送去墓地」。
- 中/日字数比中位 0.67，即中文约是日文的 2/3 长。

本模块只做「同义不同说法」的替换，不改变条件类型（时 vs 场合 是语义差别，不做互换）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

TERMS = [
    ("送入", "送去"),
    ("送去墓地的效果", "送去墓地的效果"),
    ("对手", "对方"),
    ("此卡", "这张卡"),
    ("手牌", "手卡"),
    ("返回", "回到"),
    ("除外区", "除外状态"),
    ("魔法陷阱区域", "魔法与陷阱区域"),
    ("魔法与陷阱区域", "魔法与陷阱区域"),
    ("从卡组最上面", "从卡组上面"),
]
# 注意 1：这里**不要**加「卡组最下面」→「卡组下面」。语料里单卡文案多用「回到卡组最下面」
# （39 篇），「卡组下面」多见于「用喜欢的顺序回到卡组下面」（21 篇）；顺序问题交给
# rules21 的 R16 处理（它只在缺「用喜欢的顺序」时补），不加这层无条件替换。
# 注意 2：这里**不要**加「场上存在」→「场上有」。语料里「场上存在的」257 篇、「在场上存在」
# 194 篇（520.cdb 12614 条），而「场上有的」只有 1 篇；这条替换会把「自己场上存在的这张卡」
# 改成「自己场上有的这张卡」、「只要这张卡在场上存在」改成「…在场上有的」，都与官方不符。

MODAL = [
    (re.compile(r"(?<!才)可以发动"), "才能发动"),
    (re.compile(r"(?<!才)能够发动"), "才能发动"),
    (re.compile(r"可以特殊召唤"), "才能特殊召唤"),
    (re.compile(r"可以通常召唤"), "才能通常召唤"),
]

NUM = [
    (re.compile(r"１回合"), "1回合"),
    (re.compile(r"１次"), "1次"),
    (re.compile(r"１只"), "1只"),
    (re.compile(r"１张"), "1张"),
]

JP_CN = [
    ("このカード名", "这个卡名的"),
    ("１ターンに１度", "1回合1次"),
    ("墓地へ送", "送去墓"),
    ("手札に加え", "加入手卡"),
    ("破壊", "破坏"),
    ("無効", "无效"),
    ("発動できる", "才能发动"),
    ("特殊召喚できる", "才能特殊召唤"),
    ("自分", "自己"),
    ("相手", "对方"),
]

_CHECK = [
    ("O1", "「可以发动」应改「才能发动」", re.compile(r"可以发动")),
    ("O2", "「送入」应改「送去」", re.compile(r"送入")),
    ("O3", "「对手」应改「对方」", re.compile(r"对手")),
    ("O4", "全角数字应改半角", re.compile(r"[０-９]")),
]


@dataclass
class Change:
    rule: str
    before: str
    after: str


def normalize(text: str) -> tuple[str, list[Change]]:
    """官方化改写，返回 (新文本, 改动列表)。"""
    out = text
    changes: list[Change] = []
    for pat, rep in MODAL:
        if pat.search(out):
            changes.append(Change("modal", pat.pattern, rep))
            out = pat.sub(rep, out)
    for a, b in TERMS:
        if a != b and a in out:
            changes.append(Change("term", a, b))
            out = out.replace(a, b)
    for pat, rep in NUM:
        if pat.search(out):
            changes.append(Change("num", pat.pattern, rep))
            out = pat.sub(rep, out)
    return out, changes


def jp_to_cn_markers(text: str) -> str:
    """日文→中文的固定译法（只处理标记词，不做整句翻译）。"""
    out = text
    for a, b in JP_CN:
        out = out.replace(a, b)
    return out


def lint(text: str) -> list[str]:
    issues = []
    for rid, name, pat in _CHECK:
        if pat.search(text):
            issues.append(f"{rid} {name}")
    return issues


if __name__ == "__main__":
    demo = "可以发动。把对手场上的卡送去墓地。手牌返回卡组最下面。１回合１次。"
    new, ch = normalize(demo)
    print("原文：", demo)
    print("改后：", new)
    for c in ch:
        print(" -", c.rule, c.before, "->", c.after)
