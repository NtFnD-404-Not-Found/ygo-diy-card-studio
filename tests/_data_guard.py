# -*- coding: utf-8 -*-
"""外部数据依赖守卫：已随仓库附带的数据默认可用；仅未附带的 lua_corpus.db / lua/repo 测试按需跳过。"""
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def _all_exist(rel_paths):
    return all((_ROOT / r).exists() for r in rel_paths)


# 这三个数据文件已随仓库附带
HAS_REF_DATA = _all_exist([
    "ygo_cards_standard.db",
    "ypk520/520.cdb",
    "ypk520/520-strings.conf",
])

# 未随仓库附带：卡片参考脚本语料库（约 44 MB）与官方 lua 脚本目录
HAS_LUA_CORPUS = _all_exist([
    "lua_corpus.db",
])

HAS_POOL_DATA = HAS_REF_DATA and _all_exist([
    "lua/repo",
])
