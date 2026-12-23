"""效果文本规范化：把非官方写法整理成官方卡文样式，并按印卡器模板导出。

纯离线、纯规则：不调用模型、不联网、不读参考脚本。
所有替换表都在文件顶部，方便后续从语料统计结果自动生成。

用法：
    python textnorm.py --text "1.此卡特殊召唤的场合可以发动……"
    python textnorm.py --id 12345678        # 从标准库取原文
    python textnorm.py --text "..." --json  # 输出结构化结果
    python textnorm.py --text "..." --export --names names.json
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# ---------------------------------------------------------------- 规则表
# 指代词归一
PRONOUNS = [
    ("此卡", "这张卡"), ("该卡", "这张卡"), ("本卡", "这张卡"),
    ("自身", "这张卡"), ("它", "这张卡"),
]
# 术语归一（左：常见 DIY 写法，右：官方写法）
TERMS = [
    ("叠放", "重叠"), ("额外区", "额外怪兽区域"), ("去除", "取除"),
    ("墓地除外", "除外"), ("送入墓地", "送去墓地"), ("送入墓场", "送去墓地"), ("星级", "等级"),
]
# 语气 / 虚词归一
TONE = [
    ("才可以发动", "才能发动"), ("可以发动", "才能发动"),
    ("不能进行攻击宣言", "不能攻击宣言"), ("不能进行攻击", "不能攻击"),
    ("将", "把"),
]
# 口胡/口语 → 官方用语（只映射语义明确的词；语序重排不在这一层做）
COLLOQUIAL = [
    # NW/OCG 中文标准：官方卡文用「手卡」「丢弃」「卡组」；MD 文本的「手牌/舍弃/牌组」统一过来
    ("手牌", "手卡"), ("牌组", "卡组"), ("舍弃", "丢弃"),
    ("对面", "对方"),
    # 官方 OCG 中文用「对方」（cards.cdb 7,562 次），「对手」仅 27 次
    ("对手", "对方"),
    ("摸一张", "抽1张卡"), ("摸两张", "抽2张卡"), ("摸三张", "抽3张卡"),
    ("摸1张", "抽1张卡"), ("摸2张", "抽2张卡"), ("摸3张", "抽3张卡"),
    ("特招", "特殊召唤"), ("通招", "通常召唤"), ("堆墓", "送去墓地"),
    ("炸掉", "破坏"), ("炸了", "破坏"), ("无效掉", "无效化"),
    ("破坏掉", "破坏"), ("除外掉", "除外"),
    ("弹回手卡", "回到持有者手卡"), ("弹回", "回到持有者手卡"),
    ("释放", "解放"), ("献祭", "解放"),
    ("扣血", "失去基本分"), ("回血", "回复基本分"),
    # 口语「打脸」= 攻击（「直接打脸」→「直接攻击」；「打脸」→「攻击」）
    ("打脸", "攻击"),
    ("直接直接攻击", "直接攻击"),
]
CN_NUM = {"一": "1", "两": "2", "二": "2", "三": "3", "四": "4", "五": "5",
          "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}
# 「所有X + 动作」→「X全部 + 动作」（对象不跨句）
ALL_RE = re.compile(r"所有([^，。；]{1,30}?)(破坏|送去墓地|除外|返回|加入手卡|回到卡组)$")
# 阶段表述
PHASE_RE = re.compile(r"在(自己|对方)的(主要阶段|准备阶段|战斗阶段|结束阶段)")
# 可选拆分：一个效果里同时写了双方时点
DUAL_RE = re.compile(r"(.+?)，?这个效果也能在对方的主要阶段去除(\d+)个超量素材来发动")

NUMBERING = "①②③④⑤⑥⑦⑧⑨⑩"

ATTR_CHARS = {"光": "光", "暗": "暗", "风": "风", "水": "水", "炎": "炎", "地": "地", "神": "神"}
TYPE_TAGS = ["融合", "同调", "超量", "连接", "灵摆", "仪式", "特殊召唤", "通常", "效果", "调整",
             "同盟", "二重", "反转", "灵魂", "卡通"]
SPELL_KINDS = ["速攻", "永续", "装备", "场地", "仪式", "通常"]
KINDS_ORDER = ["融合", "同调", "超量", "连接", "仪式", "同盟", "二重", "反转", "灵魂", "卡通", "调整", "特殊召唤"]

# 卡名/系列登记表：别名 → 完整卡名（同名为系列词）
NAMES: dict[str, str] = {}


def load_names(path: str | Path | None) -> dict[str, str]:
    global NAMES
    if not path:
        p = ROOT / "names.json"
        if not p.exists():
            NAMES = {}
            return {}
    else:
        p = Path(path)
    NAMES = json.loads(p.read_text(encoding="utf-8"))
    return NAMES


def expand_names(t: str, names: dict[str, str] | None = None) -> str:
    """把「别名」展开成「完整卡名」；系列词保持原样。"""
    names = names if names is not None else NAMES
    for alias in sorted(names, key=len, reverse=True):
        full = names[alias]
        t = t.replace(f"「{alias}」", f"「{full}」")
        if alias != full:
            t = t.replace(f"［{alias}］", f"「{full}」")
        else:
            t = re.sub(rf"(?<!「){re.escape(alias)}(?=(怪兽|卡|魔法卡|陷阱卡))", f"「{alias}」", t)
    return t


def _apply(t: str, table: list[tuple[str, str]]) -> str:
    for a, b in table:
        t = t.replace(a, b)
    return t


def colloquial(t: str) -> str:
    """只做「口胡 → 官方」的语义归一：词表 + 中文数字量词 + 口语时点。

    不剥编号、不补句号，供 normalize_service 在规则替换前调用。
    """
    t = _apply(t, COLLOQUIAL)
    # 中文数字量词 → 阿拉伯数字（「第一章」等序数词不转；官方语料量词全部用阿拉伯数字）
    t = re.sub(r"(?<![第每这那某另同多几唯单逐统])([一二两三四五六七八九十])([张只枚个次])",
               lambda m: CN_NUM[m.group(1)] + m.group(2), t)
    # 口语时点 → 官方时点
    t = re.sub(r"对方(?:打|攻击)我的?时(?:候)?", "对方怪兽攻击宣言时", t)
    t = re.sub(r"对方发动效果(?:的)?时(?:候)?", "对方把效果发动时", t)
    t = re.sub(r"让([^，。；]{1,12}?)消失", r"把\1破坏", t)
    t = re.sub(r"我(?:召唤|召唤出|特招)(?:它|这张卡)(?:的)?时(?:候)?", "这张卡召唤成功时", t)
    t = re.sub(r"(?:它|这张卡)被破坏(?:的)?时(?:候)?", "这张卡被破坏的场合", t)
    # 语体（3.6.14）：口语固定说法 → 官方 NW 写法
    # 证据（cards.cdb 15,250 张，2026-12-11 统计）：
    #   「送墓」0 /「送去墓地」4,307；「特召」0 /「特殊召唤」12,481；
    #   「返回」1 /「回到」2,053；「的时候」23 /「时，」2,583
    t = re.sub(r"送墓", "送去墓地", t)
    t = re.sub(r"特召", "特殊召唤", t)
    t = re.sub(r"返回(手卡|卡组|墓地|卡组最上面)", r"回到\1", t)
    t = re.sub(r"的时候", "时", t)
    # 口语人称/指示词（2026-12-14 反馈：示例句「他那只怪」「我抽」不标准）
    t = re.sub(r"(?:他|她|它)那只", "那只", t)
    t = re.sub(r"只怪(?!兽)", "只怪兽", t)
    t = re.sub(r"我(?:摸|抽)", "自己抽", t)
    t = re.sub(r"(抽\d+张)卡", r"\1", t)
    # 「才可以发动」先归一成「才能发动」，避免后面官方 MODAL 把「可以发动」子串替成「才才能发动」
    t = _apply(t, [("才可以发动", "才能发动")])
    # 时点 + 动作句 →「……时才能发动。<动作>」（口语反馈：缺发动语；normalize_service 直接调 colloquial）
    # 严格护栏（2026-12-23 官方库 4000 句抽检：原规则误插「才能发动。」576 句）：
    # 官方触发句本就写「…时，以…为对象才能发动。」（时点与对象/代价之间是逗号），同句后续已有「发动」时
    # 绝不能再插，否则变成一句两个「才能发动」；静态/素材手续/代替抽卡/贯通伤害句也不插。
    m = re.match(r"^(.{2,30}?(?:时|场合))[，,]?\s*(.+)$", t)
    if m and "发动" not in m.group(1):
        head, tail = m.group(1), m.group(2)
        sent1 = re.split(r"[。！？]", tail, maxsplit=1)[0]
        first_seg = re.split(r"[，,；]", sent1, maxsplit=1)[0]
        non_activation = (
            "发动" in sent1
            or "不能" in first_seg
            or "可以" in first_seg
            or "伤害步骤" in sent1
            or any(w in sent1 for w in ("作为", "当作", "代替", "战斗伤害", "得到以下效果"))
            or any(w in head for w in ("素材", "召唤手续"))
            or bool(re.match(r"^(?:才|还|也|即)*(?:可以|能够|能|才能)+", tail))
        )
        if not non_activation and not tail.startswith("发动"):
            t = head + "才能发动。" + tail
    # 破坏句型去「把」仅限句首（官方语料 把X破坏 279 处在句中、仅 17 处在句首；
    # 句中去「把」会把「这个效果把表侧表示怪兽破坏的场合」改成病句）
    t = re.sub(r"(^|[。；\n])把([^，。；]{1,14}?)破坏", r"\1\2破坏", t, flags=re.M)
    # 注：原先「让(?=[他她它对那])」去「让」会误伤官方句「自己让那个效果适用」（去掉「那」前的让），
    # 且示例句「让他那只怪消失」在前面「让X消失→把X破坏」已走完，不需要这条兜底，故移除。
    # 口语「回手」→「回到手卡」（排除「返回手卡」，那里走上面的「返回→回到」规则）
    t = re.sub(r"(?<!返)回手", "回到手卡", t)
    # 方括号卡名/系列标记 → 官方「」；常见术语补齐（原只在 normalize_line 做，normalize_service 走不到）
    t = re.sub(r"[\[［]([^\]］\[\n]{1,40})[\]］]", r"「\1」", t)
    t = _apply(t, TERMS)
    t = re.sub(r"灵摆区(?!域)", "灵摆区域", t)
    return t


def normalize_line(line: str) -> str:
    """规范化单条效果文本（不含编号）。"""
    t = line.strip()
    t = re.sub(r"^\s*(?:\d+[.、]|[①②③④⑤⑥⑦⑧⑨⑩]|\d+[)）])\s*[：:]?\s*", "", t)
    t = _apply(t, PRONOUNS)
    t = _apply(t, TERMS)
    t = _apply(t, TONE)
    t = colloquial(t)
    # 时点 + 动作句 →「……时才能发动。<动作>」（口语反馈：缺发动语）
    m = re.match(r"^(.{2,30}?(?:时|场合))[，,]?\s*(.+)$", t)
    if (m and "发动" not in m.group(1)
            and not m.group(2).startswith("才能发动")):
        t = m.group(1) + "才能发动。" + m.group(2)
    t = re.sub(r"[\[［]([^\]］\[]+)[\]］]", r"「\1」", t)
    t = PHASE_RE.sub(r"\1\2", t)
    t = re.sub(r"灵摆区(?!域)", "灵摆区域", t)
    t = re.sub(r"取除(\d+)个素材", r"取除\1个超量素材", t)
    t = re.sub(r"包含把卡除外", "包含除外", t)
    t = re.sub(r"(超量|同调|连接|融合|仪式)召唤的场合", r"\1召唤成功的场合", t)
    t = re.sub(r"来发动", "发动", t)
    t = re.sub(r"可以(?!把)(.{2,40}?)发动", r"\1才能发动", t)
    t = re.sub(r"攻击力低于(这张卡|自己)", r"攻击力比\1低", t)
    t = re.sub(r"(^|[。，])(破坏|送去墓地|除外|返回)(.+?)所有(.+)$", r"\1把\3\4全部\2", t)
    m2 = re.search(r"把(.+?)在(.+?)下方重叠作为超量素材", t)
    if m2:
        t = t[: m2.start()] + f"把{m2.group(1).strip('，')}作为{m2.group(2)}的超量素材" + t[m2.end():]
    m = ALL_RE.search(t)
    if m:
        t = t[: m.start()] + m.group(1) + "全部" + m.group(2)
    # 触发句与正文之间用「。」断开：才能发动，→ 才能发动。
    t = re.sub(r"(才能发动|场合发动)，", r"\1。", t)
    t = re.sub(r"[，,]\s*$", "", t)
    t = expand_names(t).strip()
    if t and t[-1] not in "。！？":
        t += "。"
    return t


def split_dual(line: str) -> list[str]:
    """把「自己阶段 + 对方阶段去素材也能发动」拆成两条效果。"""
    m = DUAL_RE.search(line)
    if not m:
        return [normalize_line(line)]
    body = m.group(1).rstrip("，")
    n = m.group(2)
    tail = body.split("，", 1)[-1] if "，" in body else body
    return [
        normalize_line(body),
        normalize_line(f"对方主要阶段，把这张卡{n}个超量素材取除才能发动。{tail}"),
    ]


MATERIAL_RE = re.compile(r"^\s*[R](\d+)\s*[Xx×]\s*(\d+)\s*(.*)$")


ATK_RE = re.compile(r"(?:ATK|攻击力)\s*[:：]?\s*(\d+)\s*(?:[/／]\s*)?(?:DEF|守备力)\s*[:：]?\s*(\d+)")
KNOWN_RACES = ["战士", "魔法师", "天使", "恶魔", "不死", "机械", "水", "炎", "岩石",
               "鸟兽", "植物", "昆虫", "雷", "龙", "兽", "兽战士", "恐龙", "鱼", "海龙",
               "爬虫类", "念动力", "幻龙", "电子界", "幻想魔"]


def _tokens(line: str, out: dict) -> bool:
    """解析「暗/机械/超量/灵摆」这类复合头行。"""
    parts = [p.strip() for p in re.split(r"[/／]", line) if p.strip()]
    if len(parts) < 2:
        return False
    hit = False
    for p in parts:
        if p in ATTR_CHARS:
            out["attribute"] = p
            hit = True
        elif p in ("魔法", "陷阱") or p in TYPE_TAGS:
            out.setdefault("tags", []).append(p)
            hit = True
        elif re.fullmatch(r"\d+星", p):
            out["level"] = int(p[:-1])
            hit = True
        elif p.endswith("族"):
            out["race"] = p
            hit = True
        elif p in KNOWN_RACES:
            out["race"] = p + "族"
            hit = True
    return hit


def _meta_words(line: str, out: dict) -> bool:
    """解析空格分隔的头行：水 9星 机械族 效果 同盟 3000/2500。"""
    parts = [p for p in re.split(r"\s+", line.strip()) if p]
    if len(parts) < 3:
        return False
    hit = 0
    for p in parts:
        if p in ATTR_CHARS:
            out["attribute"] = p
            hit += 1
        elif re.fullmatch(r"\d+星", p):
            out["level"] = int(p[:-1])
            hit += 1
        elif p in TYPE_TAGS or p in ("魔法", "陷阱"):
            out.setdefault("tags", []).append(p)
            hit += 1
        elif p.endswith("族"):
            out["race"] = p
            hit += 1
        elif p in KNOWN_RACES:
            out["race"] = p + "族"
            hit += 1
        elif re.fullmatch(r"\d+\s*[/／]\s*\d+", p):
            a, d = re.split(r"[/／]", p)
            out["atk"], out["defense"] = int(a), int(d)
            hit += 1
    return hit >= 3


def _meta(line: str, out: dict) -> bool:
    """从卡片头部行里抽属性/种族/星级/攻守。"""
    if _meta_words(line, out):
        return True
    if _tokens(line, out):
        return True
    m = re.fullmatch(r"(光|暗|风|水|炎|地|神)(属性)?", line)
    if m:
        out["attribute"] = m.group(1)
        return True
    m = re.fullmatch(r"属性[:：]?\s*(光|暗|风|水|炎|地|神)", line)
    if m:
        out["attribute"] = m.group(1)
        return True
    m = re.fullmatch(r"([\u4e00-\u9fa5]{1,6}族)", line)
    if m:
        out["race"] = m.group(1)
        return True
    m = re.fullmatch(r"(?:星级|等级)[:：]?\s*(\d+)", line)
    if m:
        out["level"] = int(m.group(1))
        return True
    if re.fullmatch(r"\d+星", line):
        out["level"] = int(line[:-1])
        return True
    if re.fullmatch(r"\d{1,2}", line) and "level" not in out:
        out["level"] = int(line)
        return True
    m = ATK_RE.search(line)
    if m:
        out["atk"], out["defense"] = int(m.group(1)), int(m.group(2))
        return True
    return False


def parse_card(raw: str) -> dict:
    """把一段卡片文本拆成结构化字段。"""
    out = {"name": None, "materials": None, "scale": None,
           "monster": [], "pendulum": [], "mon_num": [], "pend_num": []}
    lines = [x.strip() for x in raw.splitlines() if x.strip()]
    in_pend = False
    for i, line in enumerate(lines):
        # DIY 卡面格式：卡名:/种类:/属性:/等级:/种族:/ATK:… DEF:…
        m = re.fullmatch(r"(?:卡名|卡牌名)[:：]\s*(.+)", line)
        if m:
            out["name"] = m.group(1).strip()
            continue
        m = re.fullmatch(r"(?:种类|类型)[:：]\s*(.+)", line)
        if m:
            for p in re.split(r"[/／、,，\s]+", m.group(1)):
                if p in ("怪兽", "魔法", "陷阱") or p in TYPE_TAGS:
                    out.setdefault("tags", []).append(p)
            continue
        m = re.fullmatch(r"种族[:：]\s*([\u4e00-\u9fa5]{1,6})", line)
        if m:
            out["race"] = m.group(1) if m.group(1).endswith("族") else m.group(1) + "族"
            continue
        if re.fullmatch(r"【?(怪兽|灵摆)效果】?", line):
            in_pend = "灵摆" in line
            continue
        if "♢" in line or "◇" in line:
            m = re.search(r"(\d+)\s*[—\-]+\s*(\d+)", line)
            if m:
                out["scale"] = int(m.group(1))
            in_pend = True
            continue
        if re.fullmatch(r"\d+星怪兽\s*[×xX]\s*\d+", line):
            out["materials"] = line.replace("x", "×").replace("X", "×")
            out.setdefault("level", int(re.match(r"\d+", line).group()))
            continue
        m = MATERIAL_RE.match(line)
        if m:
            rank, num, rest = m.groups()
            label = rest.strip() or f"{rank}星怪兽"
            label = re.sub(r"[xX×]\s*\d+\s*$", "", label).strip()
            out["materials"] = f"{label}×{num}"
            out.setdefault("level", int(rank))
            continue
        if i == 0:
            if not re.match(r"^\d+[.、]|[①②③④⑤]", line):
                out["name"] = re.sub(r"\s+", " ", line)
            continue
        m = re.match(r"^(怪兽|怪|灵摆|灵)\s*[：:]\s*(.*)$", line)
        if m:
            is_pend_line = m.group(1) in ("灵摆", "灵")
            rest = m.group(2).strip()
            if is_pend_line:
                in_pend = True
                if not rest:
                    continue
                line = rest
            elif rest and re.search(r"调整|＋|\+|融合|同调|超量|连接|仪式", rest):
                out["materials"] = rest
                in_pend = False
                continue
            elif not rest:
                continue
            else:
                line = rest
        if _meta(line, out):
            continue
        if re.match(r"^(这张卡|此卡)拥有.*获得以下效果$", line):
            extra = re.sub(r"[\[［]([^\]］\[]+)[\]］]", r"「\1」", line.replace("此卡", "这张卡"))
            out.setdefault("outer", []).append(expand_names(extra))
            continue
        # 召唤条件 / 效果外文本：不参与效果编号
        if re.match(r"^(这张卡|此卡)(不用|不能通常|只有|仅能).*(召唤|特殊召唤)", line):
            t = _apply(line, PRONOUNS)
            out.setdefault("outer", []).append(expand_names(t))
            continue
        if re.match(r"^这个卡名的[①②③④⑤⑥⑦⑧⑨⑩0-9、和及]+的", line):
            out.setdefault("outer", []).append(expand_names(_apply(line, PRONOUNS)))
            continue
        if re.match(r"^(暗|光|水|炎|地|风|神)\s*/", line) or line.upper().startswith("ATK"):
            out.setdefault("header", []).append(line)
            continue
        if line in TYPE_TAGS or line in ("怪兽", "魔法", "陷阱"):
            out.setdefault("tags", []).append(line)
            continue
        target = out["pendulum"] if in_pend else out["monster"]
        if line.startswith("●") and target:
            target[-1] = target[-1] + "\n" + line
            continue
        num = bool(re.match(r"^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|\d+[.、)）])", line))
        (out["pend_num"] if in_pend else out["mon_num"]).append(num)
        target.append(line)
    return out


def normalize_card(raw: str) -> dict:
    card = parse_card(raw)
    def expand(lines: list[str], flags: list[bool]) -> tuple[list[str], list[bool]]:
        out, out_flags = [], []
        for line, flag in zip(lines, flags):
            parts = split_dual(line)
            out.extend(parts)
            out_flags.extend([flag] + [True] * (len(parts) - 1))
        return out, out_flags

    mon, mf = expand(card["monster"], card.get("mon_num", []))
    pend, pf = expand(card["pendulum"], card.get("pend_num", []))
    card["monster"], card["mon_num"] = mon, mf
    card["pendulum"], card["pend_num"] = pend, pf
    return card


def render(card: dict) -> str:
    out = []
    if card.get("name"):
        out.append(card["name"])
    if card.get("materials"):
        out.append(card["materials"])
    for e in card.get("outer", []):
        out.append(e if e.endswith("。") else e + "。")
    if card["monster"]:
        out.append("【怪兽效果】")
        for i, t in enumerate(card["monster"]):
            out.append(f"{NUMBERING[i]}：{t}")
    if card["pendulum"]:
        out.append("【灵摆效果】")
        for i, t in enumerate(card["pendulum"]):
            out.append(f"{NUMBERING[i]}：{t}")
    return "\n".join(out)


def to_export(card: dict) -> str:
    """按印卡器小程序模板导出。"""
    name = card.get("name") or "未命名"
    attr = ATTR_CHARS.get(card.get("attribute", ""), "")
    tags = card.get("tags", [])
    is_pend = "灵摆" in tags or bool(card.get("pendulum"))
    is_spell = "魔法" in tags
    is_trap = "陷阱" in tags
    kinds = [t for t in tags if t in KINDS_ORDER]
    normal = "通常" in tags
    if not kinds and not (is_spell or is_trap):
        kinds = ["通常"] if normal else (["效果"] if (card.get("monster") or card.get("extra")) else ["通常"])

    lines = [f"{name}|{attr}" if attr else name]
    if is_spell or is_trap:
        text = " ".join(card.get("tags", []) + card.get("monster", []))[:60]
        kind = next((k for k in SPELL_KINDS if k in text), None) or "通常"
        lines.append(kind)
    else:
        row = f"{card.get('level') or 0}|{card.get('atk', 0)}/{card.get('defense', 0)}"
        if is_pend and card.get("scale") is not None:
            row += f"|{card['scale']}"
        lines.append(row)
        effect_tag = "" if normal else ("效果" if (card.get("monster") or card.get("extra")) else "")
        seg = "/".join(dict.fromkeys([x for x in [card.get("race", "")] + kinds + [effect_tag] if x]))
        lines.append(f"【{seg}】")

    if not is_pend and card.get("materials"):
        lines.append(card["materials"])
    if not is_pend:
        for e in card.get("outer", []):
            lines.append(e if e.endswith("。") else e + "。")

    # 《二十一诫》规范修正（数字/用语/序号/标点/句号）
    try:
        import rules21

        card = dict(card)
        for key in ("outer", "monster", "pendulum"):
            vals = []
            for line in card.get(key, []):
                fixed = rules21.apply(line)
                if fixed.endswith("。"):
                    fixed = fixed[:-1]
                vals.append(fixed)
            card[key] = vals
    except Exception:
        pass
    def _dot(t: str) -> str:
        t = t.rstrip()
        return t if t.endswith(("。", "！", "？")) else t + "。"

    mon = card.get("monster", [])
    pend = card.get("pendulum", [])
    if is_pend:
        # 灵摆：P效果 在「效果：」之前；效果外文本归怪兽效果框
        if pend:
            flags = card.get("pend_num") or [False] * len(pend)
            first = pend[0]
            if re.match(r"^[①-⑩]", first) or (len(pend) > 1 and all(flags)):
                lines.append("P效果：")
                for i, t in enumerate(pend):
                    lines.append(_dot(f"{NUMBERING[i]}：{re.sub(r'^[①-⑩]：?', '', t)}"))
            else:
                lines.append("P效果：" + _dot(re.sub(r"^[①-⑩]：?", "", first)))
                for i, t in enumerate(pend[1:]):
                    lines.append(_dot(f"{NUMBERING[i]}：{re.sub(r'^[①-⑩]：?', '', t)}"))
        outer_txt = "".join(card.get("outer", []))
        if outer_txt and outer_txt[-1] not in "。！？":
            outer_txt += "。"
        items = []
        if card.get("materials"):
            items.append(card["materials"])
        if outer_txt:
            items.append(outer_txt)
        for i, t in enumerate(mon):
            items.append(_dot(f"{NUMBERING[i]}：{re.sub(r'^[①-⑩]：?', '', t)}"))
        if items:
            lines.append("效果：" + items[0] if items[0] == card.get("materials") else _dot("效果：" + items[0]))
            lines.extend(items[1:])
    elif kinds == ["通常"] and mon:
        lines.append("效果：" + _dot(mon[0]))
    else:
        for i, t in enumerate(mon):
            body = re.sub(r"^\s*(?:[①-⑩]|\d+[.、)）])\s*[：:]?\s*", "", t)
            lines.append(_dot(f"{NUMBERING[i]}：{body}"))
    return "\n".join(lines)


def from_db(card_id: int) -> str:
    con = sqlite3.connect(ROOT / "ygo_cards_standard.db")
    row = con.execute("select desc_norm from cards where id=?", (card_id,)).fetchone()
    con.close()
    if not row:
        raise SystemExit(f"找不到卡密 {card_id}")
    return row[0]


def main() -> None:
    ap = argparse.ArgumentParser(description="效果文本规范化（离线、纯规则）")
    ap.add_argument("--text", help="原始卡片文本")
    ap.add_argument("--id", type=int, help="从标准库按卡密取文本")
    ap.add_argument("--json", action="store_true", help="输出结构化 JSON")
    ap.add_argument("--names", help="卡名登记表 JSON 路径")
    ap.add_argument("--export", action="store_true", help="按印卡器小程序模板导出")
    args = ap.parse_args()
    if args.names:
        load_names(args.names)
    else:
        load_names(None)
    raw = args.text or (from_db(args.id) if args.id else None)
    if not raw:
        ap.error("需要 --text 或 --id")
    card = normalize_card(raw)
    if args.plain:
        print(plain(text))
        return
    if args.export:
        print(to_export(card))
    else:
        print(json.dumps(card, ensure_ascii=False, indent=1) if args.json else render(card))




def plain(text: str) -> str:
    """对 DIY 文本做规范化，保持分行与编号；句中停顿用逗号承接。"""
    import rules21 as _r

    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return ""
    out = [lines[0], ""]
    buf = ""
    for line in lines[1:]:
        m = re.match(r"^[\u2460-\u2469]\s*[：:]?\s*(.+)$", line)
        prefix = ""
        if m:
            prefix, line = line[0] + "：", m.group(1)
        if re.search(r"(族|属性)\s*\S*\s*\d+|^(?:[0-9]+)星", line) and not m:
            out.append(re.sub(r"\s{2,}", " ", _r.apply(line).rstrip("。")))
            continue
        body_ = _r.apply(line).rstrip("。")
        buf = (buf.rstrip("，。") + "，" + body_) if buf else (prefix + body_)
        if body_.endswith(("场合", "时", "回合", "存在", "的", "才能发动")):
            continue
        out.append(buf.rstrip("，") + "。")
        buf = ""
    if buf:
        out.append(buf.rstrip("，") + "。")
    return "\n".join(out)


if __name__ == "__main__":
    main()




if __name__ == "__main__":
    main()




if __name__ == "__main__":
    main()




def plain(text: str) -> str:
    """对 DIY 文本做规范化，保持原有分行与编号。"""
    import rules21 as _r

    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return ""
    name = lines[0]
    out = [name, ""]
    for line in lines[1:]:
        m = re.match(r"^[\u2460-\u2469]\s*[：:]?\s*(.+)$", line)
        if m:
            body = _r.apply(m.group(1))
            body = body.rstrip("。") + "。"
            out.append(line[0] + "：" + body)
        elif re.search(r"(族|属性|ATK|攻击力)\s*\d|^[0-9一二三四五六七八九十]+星", line):
            out.append(_r.apply(line).rstrip("。"))
        else:
            body = _r.apply(line)
            body = body.rstrip("。") + "。"
            out.append(body)
    return "\n".join(out)
