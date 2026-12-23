"""DIY 字段编码表：内置表认不出的「自定义种族/属性/卡种/系列」，问用户一次，之后自动套用。

用法：
    resolve("race", "电子界族")      -> "RACE_CYBERSE"（内置或用户表）
    save_code("race", "电子界族", "RACE_CYBERSE")
    scan_unknowns(text)              -> [{"kind": "race", "token": "电子界族", ...}]

存盘位置：与 luaforge.py 同目录的 field_codes.json（打包后在 exe 旁边）。
"""
from __future__ import annotations

import json
import re
import os
import sys
from pathlib import Path

def _codes_path() -> Path:
    """用户表位置：优先环境变量；打包后放 %LOCALAPPDATA%（安装目录可能只读）。"""
    env = os.environ.get("YGO_CODES_PATH")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "YGO-DIY"
        base.mkdir(parents=True, exist_ok=True)
        return base / "field_codes.json"
    return Path(__file__).with_name("field_codes.json")


CODES_PATH = _codes_path()

KIND_LABEL = {"race": "种族", "attribute": "属性", "types": "卡种", "series": "系列"}

KIND_PATTERN = {
    "race": re.compile(r"^RACE_[A-Z0-9_]+$"),
    "attribute": re.compile(r"^ATTRIBUTE_[A-Z0-9_]+$"),
    "types": re.compile(r"^TYPE_[A-Z0-9_]+(?:\+TYPE_[A-Z0-9_]+)*$"),
    "series": re.compile(r"^(?:0x[0-9a-fA-F]+|\d+)$"),
}

KIND_HINT = {
    "race": "写 RACE_XXX（如 RACE_CYBERSE）",
    "attribute": "写 ATTRIBUTE_XXX（如 ATTRIBUTE_DIVINE）",
    "types": "写 TYPE_XXX，多选用 + 连接（如 TYPE_TUNER+TYPE_EFFECT）",
    "series": "写系列码 0x1a 这样的十六进制",
}


def _empty() -> dict:
    return {k: {} for k in KIND_LABEL}


def load() -> dict:
    if not CODES_PATH.exists():
        return _empty()
    try:
        data = json.loads(CODES_PATH.read_text(encoding="utf-8-sig"))
    except Exception:
        return _empty()
    out = _empty()
    for kind in out:
        for token, code in (data.get(kind) or {}).items():
            if isinstance(token, str) and isinstance(code, str):
                out[kind][token] = code
    return out


def save(data: dict) -> None:
    CODES_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def user_table(kind: str) -> dict[str, str]:
    return load().get(kind, {})


def _variants(token: str) -> list[str]:
    """「电子界」「电子界族」视作同一个字段。"""
    token = (token or "").strip()
    base = token
    for suf in ("族", "属性"):
        if base.endswith(suf) and len(base) > len(suf):
            base = base[: -len(suf)]
    return list(dict.fromkeys([token, base, base + "族", base + "属性"]))


def resolve(kind: str, token: str) -> str | None:
    table = user_table(kind)
    for t in _variants(token):
        if t in table:
            return table[t]
    return None


def validate(kind: str, code: str) -> tuple[bool, str]:
    pat = KIND_PATTERN.get(kind)
    if not pat:
        return False, f"未知字段类型 {kind}"
    code = (code or "").strip()
    if not pat.match(code):
        return False, f"编码格式不对，{KIND_HINT.get(kind, '')}"
    return True, code


def save_code(kind: str, token: str, code: str) -> tuple[bool, str]:
    """校验并落盘；返回 (ok, 消息或规范化后的编码)。"""
    token = (token or "").strip()
    if not token:
        return False, "字段内容为空"
    ok, msg = validate(kind, code)
    if not ok:
        return False, msg
    data = load()
    base = _variants(token)[1]
    data.setdefault(kind, {})[base] = msg
    save(data)
    return True, msg


def remove_code(kind: str, token: str) -> bool:
    """删除登记；「星灵」「星灵族」都指向同一条。"""
    data = load()
    table = data.get(kind, {})
    hit = None
    for t in _variants(token):
        if t in table:
            hit = t
            break
    if hit is None:
        return False
    del table[hit]
    data[kind] = table
    save(data)
    return True


def _candidate_tokens(text: str, suffix: str) -> list[str]:
    """从描述里抓「X族 / X属性」这类可能没见过的词。"""
    out = []
    for m in re.finditer(r"([\u4e00-\u9fa5]{1,3})" + suffix, text):
        w = m.group(1)
        # 「这只怪兽的种族族」这类误抓，跳过含虚词的
        if any(x in w for x in ("的", "该", "此", "那只", "这只")):
            continue
        w = w.lstrip('只个张名体枚匹条项种')
        if len(w) >= 1:
            out.append(w)
    return out


def _rules_know(kind: str, token: str) -> bool:
    """规则引擎（luaforge）已经认识的字段，不算待登记。"""
    try:
        import luaforge
    except Exception:
        return False
    if kind == "race":
        return token in luaforge.RACES
    if kind == "attribute":
        return token in luaforge.ATTRS
    return False


def scan_unknowns(text: str) -> list[dict]:
    """扫出内置表和用户表都认不出的字段；返回可直接问用户的列表。"""
    from luaforge import ATTRS, RACES, _card_code, _series_code

    found: dict[tuple[str, str], dict] = {}

    def add(kind: str, token: str, where: str):
        if resolve(kind, token):
            return
        key = (kind, token)
        if key in found:
            return
        found[key] = {"kind": kind, "label": KIND_LABEL[kind], "token": token,
                      "where": where, "hint": KIND_HINT[kind]}

    for w in _candidate_tokens(text, "族"):
        if w not in RACES:
            add("race", w, w + "族")

    for w in _candidate_tokens(text, "属性"):
        if w not in ATTRS:
            add("attribute", w, w + "属性")

    for w in re.findall(r"[「『](.+?)[」』]", text):
        if _card_code(w) or _series_code(w) or resolve("series", w):
            continue
        add("series", w, f"「{w}」")

    return list(found.values())
