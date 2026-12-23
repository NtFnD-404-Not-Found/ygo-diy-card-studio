"""效果文本标准化：字段名规范化 → 卡名展开 → rules21 逐条改写 → textsim 同义压缩。

同一套逻辑被三处共用：
- ``POST /api/normalize``：独立预览（「标准化文本」按钮）；
- ``POST /api/generate``：生成中文效果描述后，自动把文案改写成官方语体；
- ``POST /api/lua``：生成 Lua 前，自动把输入文本改写成官方语体。

这是确定性管线，不经过模型：同样输入永远得到同样输出。
"""
from __future__ import annotations

import logging
import threading
import time

from . import config, fieldnames

log = logging.getLogger("ygo.norm")

_lock = threading.Lock()
_names_cache: dict | None = None


def load_names() -> dict:
    """names.json（中文名 ↔ 日文名）只读一次；读不到返回空表，不阻断生成。"""
    global _names_cache
    with _lock:
        if _names_cache is None:
            try:
                import textnorm

                _names_cache = textnorm.load_names(config.ROOT / "names.json")
            except Exception:
                log.warning("names.json 读取失败，跳过卡名展开", exc_info=True)
                _names_cache = {}
        return _names_cache


def _inject_known_names(names: dict) -> None:
    """rules21 的「卡名后面不加卡」依赖 known_card_names()；打包后它读不到程序目录的库，
    这里把 names.json 里的名字直接注入。"""
    if not names:
        return
    try:
        import rules21

        rules21._KNOWN_NAMES = set(names) | set(names.values())
    except Exception:
        log.warning("注入 known_names 失败", exc_info=True)


def _safe_fires(fn, text: str) -> bool:
    try:
        return fn(text) != text
    except Exception:
        return False


def normalize(raw: str, limit: int = 200) -> dict:
    """返回 {text, chars, limit, over_limit, changed, hits, compressed, fields, elapsed_ms}。"""
    import rules21
    import textsim
    import textnorm

    t0 = time.time()
    names = load_names()
    _inject_known_names(names)
    # 字段（系列）名先规范化：把「「XX」」统一成 strings.conf 的官方名，
    # Lua 生成端再按官方名精确查 SetCode，避免子串匹配把「英雄」认成「元素英雄」
    try:
        text, fields = fieldnames.canonicalize(raw)
    except Exception:
        log.warning("字段名规范化失败", exc_info=True)
        text, fields = raw, []
    try:
        text = textnorm.expand_names(text, names) if names else text
        # 口胡/口语 → 官方语义（「摸一张」→「抽1张卡」、口语时点等），在规则替换前做
        text = textnorm.colloquial(text)
    except Exception:
        log.warning("卡名展开/口语归一失败", exc_info=True)
    try:
        hits = [{"code": code, "name": name}
                for code, name, fn in rules21.FIXES if _safe_fires(fn, text)]
    except Exception:
        log.warning("规则命中统计失败", exc_info=True)
        hits = []
    out = rules21.apply(text)
    # fix_stop 在 rules21.FIXES 中先于 official.normalize 执行，漏掉「可以发动，」刚改成
    # 「才能发动，」的句子；这里补跑一次断句（rules21.apply 本身保持不动以守单测口径）。
    try:
        out = rules21.fix_stop(out)
    except Exception:
        pass
    compressed: list[str] = []
    try:
        out, compressed = textsim.compress(out)
    except Exception:
        log.warning("同义压缩失败", exc_info=True)
    # DIY 单卡效果句末补「。」（不动 rules21.apply 的无句号约定，避免误给融合素材行加句号）；
    # 已以句末标点结尾的行不动，保证幂等。
    lines = []
    for ln in out.split("\n"):
        s = ln.rstrip()
        if s and s[-1] not in "。！？；":
            s += "。"
        lines.append(s)
    out = "\n".join(lines).strip("\n")
    try:
        import official

        checks = list(rules21.lint(out)) + list(official.lint(out))
    except Exception:
        checks = []
    chars = textsim.count_chars(out)
    return {
        "text": out,
        "chars": chars,
        "limit": limit,
        "over_limit": bool(chars > limit),
        "changed": out != raw or bool(fields),
        "hits": hits,
        "compressed": compressed,
        "fields": fields,
        "checks": checks,
        "elapsed_ms": round((time.time() - t0) * 1000, 1),
    }
