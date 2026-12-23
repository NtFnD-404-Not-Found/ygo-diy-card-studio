# -*- coding: utf-8 -*-
"""外部数据依赖守卫：仅在本地备齐参考数据库/脚本时运行对应测试。"""
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def _all_exist(rel_paths):
    return all((_ROOT / r).exists() for r in rel_paths)


HAS_REF_DATA = _all_exist([
    "lua_corpus.db",
    "ygo_cards_standard.db",
    "ypk520/520-strings.conf",
])

HAS_POOL_DATA = HAS_REF_DATA and _all_exist([
    "ypk520/520.cdb",
    "lua/repo",
])
