"""用户自定义（DIY）字段：名称 → SetCode 编号，存本地 JSON。

官方字段来自 `strings.conf`，只覆盖实卡字段；DIY 卡需要自己的系列名，
本模块让用户把「星尘」这类名字登记成 `IsSetCard(0x…)`。

约定：
- 编号用十六进制，范围 0x1–0xffff；自动分配从 **0x1000** 起（官方字段都在 0x1–0x0fff）；
- 与官方字段同名、同号，或与已有 DIY 重名/重号，一律拒绝；
- 存储位置：`%LOCALAPPDATA%\\YGO-DIY-Card-Studio\\diy_fields.json`（可用 YGO_DATA_DIR 覆盖）。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from . import config

_MAX_NAME = 24
_AUTO_BASE = 0x1000
_LOCK = threading.Lock()
_CACHE: tuple[tuple[str, int], dict[str, dict]] | None = None
_NAME_BAD = re.compile(r"[「」『』\x00-\x1f]")


def _path() -> Path:
    env = os.getenv("YGO_DIY_FIELDS")
    if env:
        return Path(env)
    return Path(config.LOCAL_DATA_DIR) / "diy_fields.json"


def _norm(name: str) -> str:
    return re.sub(r"\s+", "", name or "").lower()


def _clean_name(name: str) -> str:
    name = (name or "").strip()
    name = re.sub(r"\s+", "", name)
    if not name:
        raise ValueError("字段名不能为空")
    if len(name) > _MAX_NAME:
        raise ValueError(f"字段名最多 {_MAX_NAME} 个字")
    if _NAME_BAD.search(name):
        raise ValueError("字段名里不能有「」『』或控制字符")
    return name


def _parse_code(text: str | None) -> int:
    s = (text or "").strip().lower()
    if s.startswith("0x"):
        s = s[2:]
    if not s:
        raise ValueError("编号为空")
    try:
        n = int(s, 16)
    except ValueError:
        raise ValueError("编号要写成十六进制，例如 1a00 或 0x1a00") from None
    if not 0x1 <= n <= 0xFFFF:
        raise ValueError("编号范围 0x1–0xffff")
    return n


def _official() -> dict[str, str]:
    """官方表：中文名 → 编号，以及编号集合。"""
    from .fieldnames import table

    return table()


def _read() -> dict[str, dict]:
    global _CACHE
    p = _path()
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns)
    except OSError:
        return {}
    if _CACHE is not None and _CACHE[0] == key:
        return _CACHE[1]
    data: dict[str, dict] = {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        for rec in raw.get("fields") or []:
            nm = _clean_name(str(rec.get("name") or ""))
            code = _parse_code(str(rec.get("code") or ""))
            data[_norm(nm)] = {"name": nm, "code": f"0x{code:x}",
                               "created": str(rec.get("created") or "")}
    except Exception:
        data = {}
    _CACHE = (key, data)
    return data


def _write(data: dict[str, dict]) -> None:
    global _CACHE
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "fields": [data[k] for k in sorted(data)]}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    _CACHE = None


def lookup() -> dict[str, tuple[str, str]]:
    """归一化名 → (显示名, 0x 编号)，给 fieldnames.resolve 合并用。"""
    return {k: (v["name"], v["code"]) for k, v in _read().items()}


def list_fields() -> list[dict]:
    return sorted(_read().values(), key=lambda v: int(v["code"], 16))


def next_code() -> str:
    used_official = {int(c, 16) for c in _official().values()
                     if c.lower().startswith("0x")}
    used = used_official | {int(v["code"], 16) for v in _read().values()}
    n = _AUTO_BASE
    while n in used:
        n += 1
    return f"0x{n:x}"


def add(name: str, code: str | None = None) -> dict:
    name = _clean_name(name)
    official = _official()
    if name in official:
        raise ValueError(f"「{name}」是官方字段，直接用官方名即可")
    data = _read()
    if _norm(name) in data:
        raise ValueError(f"已有同名字段「{data[_norm(name)]['name']}」")
    num = _parse_code(code) if code and code.strip() else int(next_code(), 16)
    off_by_code = {int(c, 16): n for n, c in official.items() if c.lower().startswith("0x")}
    if num in off_by_code:
        raise ValueError(f"编号 0x{num:x} 已被官方字段「{off_by_code[num]}」占用")
    for rec in data.values():
        if int(rec["code"], 16) == num:
            raise ValueError(f"编号 0x{num:x} 已被 DIY 字段「{rec['name']}」占用")
    rec = {"name": name, "code": f"0x{num:x}",
           "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    data[_norm(name)] = rec
    _write(data)
    return rec


def remove(name: str) -> bool:
    data = _read()
    key = _norm(name)
    if key not in data:
        return False
    del data[key]
    _write(data)
    return True
