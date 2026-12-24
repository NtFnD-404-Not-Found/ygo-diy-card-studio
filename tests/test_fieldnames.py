# -*- coding: utf-8 -*-
"""字段（系列）名 → SetCode 编号：标准化端与 Lua 生成端共用同一张表。"""
import sys
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import luaforge
from backend import fieldnames


class TestFieldNames(unittest.TestCase):
    def test_resolve_official_name(self):
        self.assertEqual(fieldnames.resolve("青眼"), ("青眼", "0xdd"))

    def test_resolve_hero_is_exact_field_not_substring(self):
        # 旧逻辑按子串找，「英雄」可能配到「元素英雄」(0x3008)；现在必须精确命中 0x8
        self.assertEqual(fieldnames.resolve("英雄"), ("英雄", "0x8"))
        self.assertEqual(fieldnames.resolve("元素英雄"), ("元素英雄", "0x3008"))

    def test_card_name_is_not_a_field(self):
        self.assertIsNone(fieldnames.resolve("青眼白龙"))

    def test_alias_normalized(self):
        self.assertEqual(fieldnames.resolve("ブルーアイズ"), ("青眼", "0xdd"))
        self.assertEqual(fieldnames.resolve("青眼(Blue-Eyes)"), ("青眼", "0xdd"))

    def test_canonicalize_quoted_alias(self):
        text, hits = fieldnames.canonicalize("从卡组把1张「ブルーアイズ」卡加入手卡")
        self.assertEqual(text, "从卡组把1张「青眼」卡加入手卡")
        self.assertEqual(hits, [{"raw": "ブルーアイズ", "name": "青眼", "code": "0xdd",
                                 "action": "字段"}])

    def test_canonicalize_leaves_official_and_card_names(self):
        text, hits = fieldnames.canonicalize("把「青眼」卡和「青眼白龙」加入手卡")
        self.assertEqual(text, "把「青眼」卡和「青眼白龙」加入手卡")
        self.assertEqual(hits, [])

    def test_luaforge_uses_exact_field(self):
        self.assertEqual(luaforge._series_code("英雄"), "0x8")
        self.assertEqual(luaforge._series_code("元素英雄"), "0x3008")

    def test_luaforge_generates_setscard(self):
        q = "从卡组把1张「青眼」卡加入手卡"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "spell")
        self.assertIn("IsSetCard(0xdd)", lua)


if __name__ == "__main__":
    unittest.main()
