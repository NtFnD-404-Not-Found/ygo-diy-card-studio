"""《二十一诫》——官方式效果文本规范的自动修正与检查.

能可靠自动改的写进 FIXES；只提示的写进 CHECKS（lint 时报告）。
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import official

CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"

TERMS = [
    ("送入墓地", "送去墓地"), ("送入", "送去"),
    ("对手", "对方"), ("此卡", "这张卡"),
    ("手里", "手卡"), ("手牌", "手卡"), ("返回", "回到"),
    ("除外区", "除外状态"), ("魔法陷阱区域", "魔法与陷阱区域"),
    ("魔陷区域", "魔法与陷阱区域"),
]

# 这些位置用「把」，不用「将」
CLAUSE_START = r"(^|[。，；：\n]|\d+[：:])\s*将"


def _digits(text: str) -> str:
    pat = re.compile(r"(?:第)?([一二两三四五六七八九十])(?=(?:回合|次|张|只|个|枚|体|名|种|条|项|星|阶))")

    def repl(m: re.Match[str]) -> str:
        ch = m.group(1)
        return "10" if ch == "十" else str(CN_NUM.get(ch, ch))

    return pat.sub(repl, text)


def _fullwidth(text: str) -> str:
    table = str.maketrans({",": "，", ";": "；", ":": "：", "(": "（", ")": "）", "?": "？", "!": "！"})
    return text.translate(table)


def fix_terms(text: str) -> str:
    for bad, good in TERMS:
        if bad in text and good not in text:
            text = text.replace(bad, good)
    text = re.sub(CLAUSE_START, lambda m: m.group(1) + "把", text)
    return text


def fix_refs(text: str) -> str:
    """R2：次数限制句里用「这个卡名的①②的效果」。"""
    pat = re.compile(
        r"这张卡的([" + CIRCLED + r"]+)的?效果(?=[^。]{0,12}(?:1回合|1次|才能使用|只能使用))"
    )
    return pat.sub(r"这个卡名的\1的效果", text)


def fix_num_link(text: str) -> str:
    """R4：①②效果 → ①②的效果。"""
    return re.sub(r"([" + CIRCLED + r"]+)(?!的效果)效果", r"\1的效果", text)


_CLAUSE_BREAK = re.compile(r"[。；;，,：:！？!?\n]")
_QUOTE_LEFT = re.compile(r"[\"“”「」『』＞][^\"“”「」『』＞]{0,20}[\"“”「」『』＞]$")
_QUOTE_RIGHT = re.compile(r"^[\"“”「」『』＞]")


def _clause_after(text: str, pos: int) -> str:
    """从 pos 到本分句结束（下一个句读之前）的文本。"""
    m = _CLAUSE_BREAK.search(text, pos)
    return text[pos:m.start()] if m else text[pos:]


def _pick_or(text: str, pos: int, end: int) -> str:
    """按语境选「或 / 或者」。

    语料统计（corpus_v2，2,443 处）：条件/时点分句里「或者」占 81%，
    卡名引用并列「或」占 86%，「自己或对手」固定用「或」，其余默认「或」。
    条件词几乎都在分句末尾（两个操作数之后），所以看的是 token 之后到句读。
    """
    left = text[max(0, pos - 16):pos]
    right = text[end:end + 12]
    after = _clause_after(text, pos)
    if re.search(r"(时|的场合|才能发动|的回合|场合|情况下)$", after):
        return "或者"
    if _QUOTE_LEFT.search(left) or _QUOTE_RIGHT.match(right):
        return "或"
    if left.rstrip().endswith("自己") and right.lstrip().startswith(("对手", "对方")):
        return "或"
    return "或"


def fix_or(text: str) -> str:
    """R8：按语境分流「或 / 或者」（语料统计依据，非 2.1.5）。"""
    pat = re.compile(r"(?<!或)或(?!者|以上|以下|更多|更少|以)|或者")
    out = []
    last = 0
    for m in pat.finditer(text):
        out.append(text[last:m.start()])
        end = m.end()
        out.append(_pick_or(text, m.start(), end))
        last = end
    out.append(text[last:])
    return "".join(out)


def fix_dash(text: str) -> str:
    """R6 附带：当逗号用的「·」。"""
    return re.sub(r"(?<=[\u4e00-\u9fa5])·(?=(?:对方|自己|那张|这个|破坏|送去|除外))", "，", text)


def fix_cost_kaeru(text: str) -> str:
    """R14：cost 里的「回到卡组」搭「让」。"""
    m = re.search(r"才能发动", text)
    head, tail = (text, "") if not m else (text[: m.start()], text[m.start():])
    head = re.sub(r"(?<!让)(自己|对方)?把([^。，「」]{0,20}?)回到卡组", r"让\1\2回到卡组", head)
    return head + tail


def fix_count(text: str) -> str:
    """R15：怪兽用「只」。"""
    return re.sub(r"(\d+)(?:张|枚)(?=怪兽(?!卡))", r"\1只", text)


def fix_bottom(text: str) -> str:
    """R16：多卡回卡组时补「用喜欢的顺序」。

    语料：「用喜欢的顺序回到卡组下面」21 篇、「回到卡组最下面」39 篇（多为单卡）。
    只在缺「用喜欢的顺序」时补，已经写了就只把「最下面」改成「下面」，
    避免出现「用喜欢的顺序用喜欢的顺序回到卡组下面」。
    """
    out = text.replace("用喜欢的顺序回到卡组最下面", "用喜欢的顺序回到卡组下面")
    return re.sub(r"(?<!喜欢的顺序)回到卡组最下面", "用喜欢的顺序回到卡组下面", out)


def fix_region(text: str) -> str:
    """R18：墓地、除外状态、表侧额外卡组要写明归属。

    同一句里已经出现过从属（自己/对方/双方）时不再重复声明，
    例如「把自己场上的1张卡送去墓地」不应该变成「送去自己的墓地」。
    """
    owner = re.compile(r"自己|对方|双方")
    region = re.compile(r"(?<![自对双])(?<!的)(墓地|除外状态)")
    out = []
    pos = 0
    seen = False
    for m in region.finditer(text):
        seg = text[pos:m.start()]
        if owner.search(seg):
            seen = True
        if not seen:
            out.append(text[pos:m.start()])
            out.append("自己的" + m.group(1))
            pos = m.end()
    out.append(text[pos:])
    return "".join(out)


def fix_end(text: str) -> str:
    """R13：效果以句号结尾。"""
    t = text.rstrip()
    return t if not t or t[-1] in "。！？" else t + "。"


def fix_stop(text: str) -> str:
    """R11：「才能发动」后接句号。"""
    return re.sub(r"才能发动[，,；;]", "才能发动。", text)



_CN = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def fix_quotes(text: str) -> str:
    """DIY 文本的『』统一成官方「」。"""
    return text.replace("『", "「").replace("』", "」")


def fix_round_sep(text: str) -> str:
    """R5d：官方只写「自己·对方回合」；「自己●对方回合」是旧 MD 写法（误用 bullet）。"""
    t = text.replace("自己●对方回合", "自己·对方回合").replace("对方●自己回合", "自己·对方回合")
    return t


def fix_bullet(text: str) -> str:
    """● 作并列分隔时去掉；自己●对方 这类用「·」。"""
    t = re.sub(r"[」』]\s*●\s*[「『]", "」「", text)
    t = t.replace("自己●对方回合", "自己·对方回合").replace("对方●自己回合", "自己·对方回合")
    return t.replace("●", "·")


def fix_decl(text: str) -> str:
    """数字与次数：一回合一次 / 两张 / 五星。"""
    t = text.replace("一回合一次", "1回合1次").replace("一回合中一次", "1回合1次")
    t = t.replace("只能有一次", "只能有1次").replace("有一回合一次", "有1回合1次")
    t = t.replace("各能发动一次", "各能使用1次").replace("各能发动1次", "各能使用1次")
    t = re.sub(r"(?<![一二三四五六七八九十])([一二两三四五六七八九])(张|只|枚|个|次|星|回合)",
               lambda m: str(_CN[m.group(1)]) + m.group(2), t)
    return re.sub(r"(?<![一二三四五六七八九十])十(张|只|枚|个|次|星)", r"10\1", t)


def fix_show(text: str) -> str:
    """向对方展示 → 给对方观看。"""
    return text.replace("向对方展示", "给对方观看").replace("向对方公开", "给对方观看")


def fix_procedure(text: str) -> str:
    """召唤手续的固定写法：①的方法的特殊召唤 / 从手卡特殊召唤。"""
    t = text.replace("特殊召唤的方法", "的方法的特殊召唤")
    t = t.replace("这个卡名的①的方法的特殊召唤一回合只能有1次",
                  "这个卡名的①的方法的特殊召唤1回合只能有1次")
    t = re.sub(r"从手牌特殊召唤", "从手卡特殊召唤", t)
    return re.sub(r"这个卡名的方法的特殊召唤", "这个卡名的①的方法的特殊召唤", t)


def fix_limit_merge(text: str) -> str:
    """相邻的「这个卡名的…」次数限制句合并成一句，用「，」连接。"""
    pat = re.compile(r"(这个卡名的[^。]{0,40}?1回合[^。]{0,24}?次)。这个卡名的(?=[^。]{0,40}1回合)")
    prev = None
    while prev != text:
        prev = text
        text = pat.sub(r"\1，", text)
    return text


_KNOWN_NAMES: set[str] | None = None


def known_card_names() -> set[str]:
    """卡名集合：官方库 + names.json（懒加载，失败就空集）。"""
    global _KNOWN_NAMES
    if _KNOWN_NAMES is not None:
        return _KNOWN_NAMES
    names: set[str] = set()
    base = Path(__file__).resolve().parent
    for root in (base, Path(getattr(sys, "_MEIPASS", base))):
        db = root / "ygo_cards_standard.db"
        if db.exists():
            try:
                con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
                names |= {r[0] for r in con.execute("select name from cards")}
                con.close()
            except sqlite3.Error:
                pass
            break
    try:
        data = json.loads((base / "names.json").read_text(encoding="utf-8"))
        names |= set(data.values()) | set(data.keys())
    except (OSError, ValueError):
        pass
    _KNOWN_NAMES = names
    return names


def fix_cardname_ka(text: str) -> str:
    """卡名后面不加「卡」：「生物质」卡 → 「生物质」。"""
    known = known_card_names()

    def repl(m):
        inner = m.group(1)
        return f"「{inner}」" if inner in known else m.group(0)

    return re.sub(r"「([^」]{1,40})」卡", repl, text)


def fix_game_exclude(t: str) -> str:
    """从游戏中除外 → 除外（语料：2021 年后 0 次，2023+ 用「除外状态」）。"""
    return t.replace("从游戏中除外", "除外").replace("游戏中除外", "除外").replace("从游戏中除外的", "除外的")


FIXES = [
    ("R1", "汉字数字", _digits),
    ("R5b", "『』→「」", fix_quotes),
    ("R1b", "次数/数量", fix_decl),
    ("R6b", "展示→观看", fix_show),
    ("R6e", "卡名不加卡", fix_cardname_ka),
    ("R6c", "召唤手续写法", fix_procedure),
    ("R6d", "次数限制合并", fix_limit_merge),
    ("R2", "这个卡名的①的效果", fix_refs),
    ("R4", "①②的效果", fix_num_link),
    ("R6a", "官方用语(对手/手牌/此卡)", fix_terms),
    ("R5d", "●回合分隔→·", fix_round_sep),
    ("R11", "才能发动后句号", fix_stop),
    ("R14", "cost 用「让」", fix_cost_kaeru),
    ("R15", "只/张", fix_count),
]

# 2026-12-11 按 NW 标准停用：以下规则在官方 OCG 库（cards.cdb 15,248 张）命中率过高，
# 会把官方写法改错（详见 docs/rules21_official_check.md，函数保留供统计/检查用）：
#   R27 从游戏中除外→除外        2.51%（官方用「从游戏中除外」）
#   R5c ●分隔→·                  7.97%（官方用「●」）
#   R8  或者→或                  6.16%（官方用「或者」）
#   R6  官方用语/把             0.60%（官方用「变为」「自己」）
#   R5  全角标点 ?→？            0.23%（官方用「?」表示未知数值）
#   R16 卡组下面（加「用喜欢的顺序」）0.86%（语义变化）
#   R18 区域归属（加「自己的」）  9.60%（改 flavor 文本）
#   R13 句号结尾（给「A＋B」加句号）1.04%（改融合素材行）

# 停用但仍参与统计/检查的规则（stats_rules21.py 会列出来，便于复核误改率）
DISABLED = [
    ("R27", "从游戏中除外→除外", fix_game_exclude),
    ("R5c", "●分隔", fix_bullet),
    ("R5", "全角标点", _fullwidth),
    ("R8", "或者", fix_or),
    ("R16", "卡组下面", fix_bottom),
    ("R18", "区域归属", fix_region),
    ("R13", "句号结尾", fix_end),
]

CHECKS = [
    ("R3", "效果序号用带圈数字", r"(?<![①-⑩0-9])(?:^|\s)\d+[.、)）]\s*(?=[\u4e00-\u9fa5])"),
    ("R19", "选择卡片要声明数量", r"选择?(?!择)[^。，]{0,6}?(?<!张)(?<!只)(?<!枚)卡(?=[。，])"),
    # 以下是 2023-04 后官方文本的新倾向（只提示，不强改，避免改变语义）
    ("N1", "这张卡的N效果（新写法用这个卡名的）", r"这张卡的[①-⑩0-9]+的?效果"),
    ("N3", "多段处理用「那之后」", r"之后[，,]?\s*(?:自己|对方|那之后)"),
]


def apply(text: str) -> str:
    out = text
    for _rid, _name, fn in FIXES:
        out = fn(out)
    out, _ = official.normalize(out)
    return out


def lint(text: str) -> list[str]:
    issues = []
    for rid, name, pat in CHECKS:
        m = re.search(pat, text)
        if m:
            s = max(0, m.start() - 8)
            issues.append(f"{rid} {name}：…{text[s: m.end() + 8]}…")
    return issues


if __name__ == "__main__":
    import sys

    for line in sys.argv[1:] or ["对方送入墓地的场合，把这张卡返回手牌"]:
        fixed = apply(line)
        print(f"原文：{line}\n修正：{fixed}")
        for i in lint(fixed):
            print(f"  待查：{i}")



