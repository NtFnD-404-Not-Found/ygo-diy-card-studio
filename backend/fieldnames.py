"""字段（系列）名 → SetCode 编号：文本标准化与 Lua 生成共用的唯一映射。

数据来自 `strings.conf` 的 `!setname` 行（605 条；每行「中文名<TAB>日文名」，
中文名在第一个）。规则：
- 卡名优先于字段名（「青眼白龙」是卡名，「青眼」才是字段）；
- 别名（日文名、全角/半角、括号注释）统一转成官方中文名；
- 只做「确定映射」，认不出就原样保留，不猜。
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_CONF = _ROOT / "strings.conf"
_QUOTED = re.compile(r"[「『]([^」』]{1,24})[」』]")

_ALIAS: dict[str, tuple[str, str]] | None = None
_CARDS: dict[str, int] | None = None


def _find_db() -> Path | None:
    """卡片库在源码树根目录；打包后在 exe 同级的 _internal 合并目录里，按候选路径找。"""
    cands = [
        _ROOT / "ygo_cards_standard.db",
        Path(sys.executable).resolve().parent / "ygo_cards_standard.db",
        Path(sys.executable).resolve().parent / "_internal" / "ygo_cards_standard.db",
        Path.cwd() / "ygo_cards_standard.db",
    ]
    for p in cands:
        if p.exists():
            return p
    return None


def _norm(s: str) -> str:
    """比较用的键：去间隔点、空白、全角括号，转小写。"""
    s = s.replace("·", "").replace("・", "").replace("･", "")
    s = s.replace("（", "(").replace("）", ")").replace("　", "").replace(" ", "")
    return s.lower()


def _load_alias() -> dict[str, tuple[str, str]]:
    global _ALIAS
    if _ALIAS is not None:
        return _ALIAS
    table: dict[str, tuple[str, str]] = {}
    if _CONF.exists():
        for line in _CONF.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.startswith("!setname"):
                continue
            parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            code = parts[1]
            names = [n.strip() for n in re.split(r"[\t|]", parts[2]) if n.strip()]
            if not names:
                continue
            official = names[0]
            for nm in names:
                table.setdefault(_norm(nm), (official, code))
    _ALIAS = table
    return table


def _load_cards() -> dict[str, int]:
    global _CARDS
    if _CARDS is not None:
        return _CARDS
    _CARDS = {}
    db = _find_db()
    try:
        if db is not None:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            for (nm,) in conn.execute("select name from cards"):
                if nm:
                    _CARDS.setdefault(nm, 1)
            conn.close()
    except Exception:
        pass
    return _CARDS


def _diy() -> dict[str, tuple[str, str]]:
    """DIY 字段表（归一化名 → (显示名, 编号)）；导入失败时当空表。"""
    try:
        from . import diy_fields

        return diy_fields.lookup()
    except Exception:
        return {}


def resolve(token: str) -> tuple[str, str] | None:
    """字段名/别名 → (官方中文名, 0x 编号)；卡名或未知词返回 None。"""
    token = (token or "").strip()
    if not token:
        return None
    if token in _load_cards():
        return None
    table = _load_alias()
    hit = table.get(_norm(token))
    if hit:
        return hit
    # 「青眼（Blue-Eyes）」这类带注释的写法：取括号前的部分再查一次
    m = re.match(r"^(.+?)[（(]", token)
    if m:
        hit = table.get(_norm(m.group(1)))
        if hit:
            return hit
    return _diy().get(_norm(token))


def canonicalize(text: str) -> tuple[str, list[dict]]:
    """把「「X」」里的字段别名统一成官方中文名；返回 (新文本, 命中列表)。

    只改引号里的字段引用，引号外的文字不动；卡名不替换。
    """
    hits: list[dict] = []
    diy_names = {v[0] for v in _diy().values()}

    def repl(m: re.Match) -> str:
        raw = m.group(1)
        hit = resolve(raw)
        if not hit:
            return m.group(0)
        name, code = hit
        if name == raw:
            return m.group(0)
        kind = "DIY字段" if name in diy_names else "字段"
        hits.append({"raw": raw, "name": name, "code": code, "action": kind})
        return f"「{name}」"

    return _QUOTED.sub(repl, text), hits


def table() -> dict[str, str]:
    """官名 → 编号（给调试/文档用）。"""
    return {v[0]: v[1] for v in _load_alias().values()}
