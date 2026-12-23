# -*- coding: utf-8 -*-
"""
fields.py —— 从一句中文效果文本里抽出结构化字段。

只做「可验证的识别」：每个字段都有确定的规则，抽不到就是 None，不猜。

  from fields import extract
  extract("这张卡同调召唤成功时，破坏对方场上1张卡；那之后，自己抽1张卡")
"""
from __future__ import annotations

import re
import unicodedata

import luaforge

RACES = {
    "龙": "龙族", "魔法师": "魔法师族", "恶魔": "恶魔族", "天使": "天使族", "不死": "不死族",
    "机械": "机械族", "战士": "战士族", "兽战士": "兽战士族", "兽": "兽族", "水": "水族",
    "炎": "炎族", "爬虫类": "爬虫类族", "鸟兽": "鸟兽族", "植物": "植物族", "昆虫": "昆虫族",
    "岩石": "岩石族", "恐龙": "恐龙族", "鱼": "鱼族", "海龙": "海龙族", "念动力": "念动力族",
    "幻龙": "幻龙族", "电子界": "电子界族", "雷": "雷族",
}
ATTRS = {"光": "光属性", "暗": "暗属性", "地": "地属性", "水": "水属性",
         "炎": "炎属性", "风": "风属性", "神": "神属性"}
TYPES = {
    "调整": "调整", "仪式": "仪式", "融合": "融合", "同调": "同调", "超量": "超量",
    "连接": "连接", "反转": "反转", "灵摆": "灵摆", "衍生物": "衍生物",
    "通常": "通常", "效果": "效果",
}

KIND_WORDS = [
    ("速攻魔法", "速攻魔法"), ("永续魔法", "永续魔法"), ("场地魔法", "场地魔法"),
    ("装备魔法", "装备魔法"), ("仪式魔法", "仪式魔法"), ("通常魔法", "通常魔法"),
    ("反击陷阱", "反击陷阱"), ("永续陷阱", "永续陷阱"), ("通常陷阱", "通常陷阱"),
    ("融合怪兽", "融合"), ("同调怪兽", "同调"), ("超量怪兽", "超量"), ("连接怪兽", "连接"),
    ("仪式怪兽", "仪式"), ("灵摆怪兽", "灵摆"), ("魔法卡", "通常魔法"), ("陷阱卡", "通常陷阱"),
]

CN = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
      "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}
NUM = r"([0-9]+|[零一二两三四五六七八九十半]{1,3})"


def num(tok: str | None):
    if tok is None:
        return None
    tok = tok.strip()
    if tok.isdigit():
        return int(tok)
    if tok in CN:
        return CN[tok] if tok != "半" else 0.5
    if "十" in tok:
        a, _, b = tok.partition("十")
        tens = CN.get(a, 0) if a else 1
        ones = CN.get(b, 0) if b else 0
        return tens * 10 + ones
    return CN.get(tok[0]) if tok else None


def _search(pat: str, text: str, group: int = 1):
    m = re.search(pat, text)
    return m.group(group) if m else None


def card_kind(text: str) -> str | None:
    for word, kind in KIND_WORDS:
        if word in text:
            return kind
    return None


def _fields_of(text: str) -> dict:
    """卡面级字段。"""
    out: dict = {}
    m = re.search(r"卡名\s*[:：]\s*([^\s，,。；;]+)", text)
    if m:
        out["name"] = m.group(1)
    m = re.search(r"[「『]([^」』]{1,16})[」』]", text)
    if m:
        out["quoted"] = m.group(1)
    # 等级：先排除「等级4以下」这类目标筛选
    is_filter = re.search(r"等级\s*" + NUM + r"\s*(?:以上|以下)|" + NUM + r"\s*星\s*(?:以上|以下)", text)
    if not is_filter:
        m = re.search(r"等级\s*" + NUM + r"|" + NUM + r"\s*星", text)
        if m:
            out["level"] = num(m.group(1) or m.group(2))
    m = re.search(r"阶级\s*" + NUM, text)
    if m:
        out["rank"] = num(m.group(1))
    m = re.search(r"连接\s*" + NUM + r"|LINK[- ]?([0-9])", text)
    if m:
        out["link"] = num(m.group(1) or m.group(2))
    m = re.search(r"(" + "|".join(ATTRS) + r")属性", text)
    if m:
        out["attribute"] = ATTRS[m.group(1)]
    else:
        m = re.search(r"([\u4e00-\u9fa5]{1,3})属性", text)
        if m and _diy_code("attribute", m.group(1)):
            out["attribute"] = m.group(1) + "属性"
    m = re.search(r"(" + "|".join(RACES) + r")族", text)
    if m:
        out["race"] = RACES[m.group(1)]
    else:
        m = re.search(r"([\u4e00-\u9fa5]{1,3})族", text)
        if m and _diy_code("race", m.group(1)):
            out["race"] = m.group(1) + "族"
    m = re.search(r"(?:攻击力|ATK)\s*([0-9?]+)", text, re.I)
    if m:
        out["atk"] = None if m.group(1) == "?" else int(m.group(1))
    m = re.search(r"(?:守备力|DEF)\s*([0-9?]+)", text, re.I)
    if m:
        out["defense"] = None if m.group(1) == "?" else int(m.group(1))
    kind = card_kind(text)
    if kind:
        out["kind"] = kind
    m = re.search(r"(?:(\d+|[一二])\s*回合|双方各?)\s*(?:(\d+|[一二])\s*次|1次)", text)
    if m or "1回合1次" in text or "一回合一次" in text:
        out["once_per_turn"] = 1
    return out


def _diy_code(kind: str, token: str) -> str | None:
    try:
        import fieldmap
        return fieldmap.resolve(kind, token)
    except Exception:
        return None


def _filters(raw: str) -> dict:
    """单步的目标筛选，结构化输出。"""
    f: dict = {}
    if m := re.search(r"(" + "|".join(RACES) + r")族", raw):
        f["race"] = RACES[m.group(1)]
    elif (m := re.search(r"([\u4e00-\u9fa5]{1,3})族", raw)) and _diy_code("race", m.group(1)):
        f["race"] = m.group(1) + "族"
    if m := re.search(r"(" + "|".join(ATTRS) + r")属性", raw):
        f["attribute"] = ATTRS[m.group(1)]
    elif (m := re.search(r"([\u4e00-\u9fa5]{1,3})属性", raw)) and _diy_code("attribute", m.group(1)):
        f["attribute"] = m.group(1) + "属性"
    types = [v for k, v in TYPES.items() if k in raw]
    if types:
        f["types"] = types
    if m := re.search(r"等级\s*" + NUM + r"以上|" + NUM + r"\s*星以上", raw):
        f["level_min"] = num(m.group(1) or m.group(2))
    elif m := re.search(r"等级\s*" + NUM + r"以下|" + NUM + r"\s*星以下", raw):
        f["level_max"] = num(m.group(1) or m.group(2))
    elif m := re.search(r"等级\s*" + NUM + r"|" + NUM + r"\s*星", raw):
        f["level"] = num(m.group(1) or m.group(2))
    if m := re.search(r"攻击力\s*([0-9]+)\s*以上", raw):
        f["atk_min"] = int(m.group(1))
    if m := re.search(r"攻击力\s*([0-9]+)\s*以下", raw):
        f["atk_max"] = int(m.group(1))
    if m := re.search(r"守备力\s*([0-9]+)\s*以上", raw):
        f["def_min"] = int(m.group(1))
    if m := re.search(r"守备力\s*([0-9]+)\s*以下", raw):
        f["def_max"] = int(m.group(1))
    keys = ("场地", "卡组", "墓地", "手卡", "手牌", "额外卡组")
    locs = [k for k in keys if k in raw]
    if locs:
        f["location"] = "手卡" if "手牌" in locs else locs[0]
    return f


def _count(raw: str) -> dict:
    """数量：单值、区间、上限、下限。"""
    m = re.search(NUM + r"\s*[～~\-至]\s*" + NUM + r"\s*[张只枚个]", raw)
    if m:
        return {"min": num(m.group(1)), "max": num(m.group(2))}
    m = re.search(r"最多\s*" + NUM + r"\s*[张只枚个]", raw)
    if m:
        return {"min": 0, "max": num(m.group(1))}
    m = re.search(r"至少\s*" + NUM + r"\s*[张只枚个]", raw)
    if m:
        return {"min": num(m.group(1))}
    m = re.search(r"各\s*" + NUM + r"|" + NUM + r"\s*[张只枚个]", raw)
    if m:
        v = num(m.group(1) or m.group(2))
        return {"exact": v, "min": v, "max": v}
    return {}


def _unions(raw: str) -> list[dict]:
    """「A 或 B」这类并列。"""
    if "或" not in raw:
        return []
    parts = [p.strip() for p in re.split(r"或", raw) if p.strip()]
    if len(parts) < 2:
        return []
    members = []
    for p in parts:
        f = _filters(p)
        if f:
            members.append(f)
    return [{"members": members}] if len(members) >= 2 else []


def _effects(text: str) -> list[dict]:
    parsed = luaforge.parse_effects(text)
    out = []
    for eff in parsed:
        item = {
            "timing": eff.timing,
            "conditions": list(eff.conditions),
            "cost": eff.cost[0] if eff.cost else None,
            "optional": bool(eff.optional),
            "steps": [],
        }
        for st in eff.steps:
            if not st.actions:
                continue
            raw = st.raw.strip()
            # 「…时」「…场合」「…才能发动」是时点/条件/费用说明，不是效果动作
            if re.search(r"(?:时|场合|才能发动|才能把|才能特殊召唤)[，,]?$", raw):
                continue
            if "除外状态" in raw:
                continue
            # 「不会被破坏」「不受效果影响」是保护性说明，不是当次效果的动作
            if re.search(r"不会被|不受|不能成为", raw):
                continue
            # 「攻击力3000」这类纯数值描述是卡面字段，不是效果
            if set(st.actions) <= {"攻击力", "守备力"} and not re.search(
                    r"上升|下降|变成|交换|加倍|减半|相加", st.raw):
                continue
            item["steps"].append({
                "actions": list(st.actions),
                "targets": list(st.targets),
                "count": _count(st.raw) or ({"exact": st.count} if st.count else {}),
                "filters": _filters(st.raw),
                "unions": _unions(st.raw),
                "optional": bool(st.optional),
                "text": st.raw,
            })
        if item["steps"] or item["cost"]:
            out.append(item)
    return out


def extract(text: str) -> dict:
    """→ {name, kind, level, rank, link, attribute, race, atk, defense, effects}"""
    raw = unicodedata.normalize("NFKC", text).strip()
    out = _fields_of(raw)
    out["effects"] = _effects(raw)
    out["normalized"] = raw
    return out
