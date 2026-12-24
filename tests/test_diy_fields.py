# -*- coding: utf-8 -*-
"""DIY 字段库：用户自建字段 → IsSetCard 编号，标准化端与生成端共用。"""
import os
import shutil
import sys
import tempfile
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import luaforge
from backend import diy_fields, fieldnames

NAME = "幻星测试"
NAME2 = "晨星测试"


class TestDiyFields(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["YGO_DIY_FIELDS"] = os.path.join(self.tmp, "diy_fields.json")
        diy_fields._CACHE = None

    def tearDown(self):
        os.environ.pop("YGO_DIY_FIELDS", None)
        diy_fields._CACHE = None
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_auto_code(self):
        rec = diy_fields.add(NAME)
        self.assertEqual(rec["code"], "0x1000")
        self.assertEqual(diy_fields.next_code(), "0x1001")

    def test_add_custom_code(self):
        rec = diy_fields.add(NAME, "0x1a00")
        self.assertEqual(rec["code"], "0x1a00")

    def test_reject_duplicate_name(self):
        diy_fields.add(NAME)
        with self.assertRaises(ValueError):
            diy_fields.add("幻星 测试")

    def test_reject_official_name(self):
        with self.assertRaises(ValueError):
            diy_fields.add("青眼")

    def test_reject_duplicate_or_invalid_code(self):
        diy_fields.add(NAME, "0x1a00")
        with self.assertRaises(ValueError):
            diy_fields.add(NAME2, "0x1a00")
        with self.assertRaises(ValueError):
            diy_fields.add(NAME2, "zz")
        with self.assertRaises(ValueError):
            diy_fields.add(NAME2, "0x0")

    def test_reject_official_code(self):
        with self.assertRaises(ValueError):
            diy_fields.add("备用测试字段", "0xdd")

    def test_resolve_and_series_code(self):
        diy_fields.add(NAME)
        self.assertEqual(fieldnames.resolve(NAME), (NAME, "0x1000"))
        self.assertEqual(luaforge._series_code(NAME), "0x1000")

    def test_canonicalize_reports_diy_field(self):
        diy_fields.add(NAME)
        text, hits = fieldnames.canonicalize("把「幻星 测试」卡加入手卡")
        self.assertEqual(text, "把「幻星测试」卡加入手卡")
        self.assertEqual(hits, [{"raw": "幻星 测试", "name": NAME, "code": "0x1000",
                                 "action": "DIY字段"}])

    def test_generate_lua_uses_diy_field(self):
        diy_fields.add(NAME)
        q = "从卡组把1张「幻星测试」卡加入手卡"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "spell")
        self.assertIn("IsSetCard(0x1000)", lua)

    def test_remove(self):
        diy_fields.add(NAME)
        self.assertTrue(diy_fields.remove(NAME))
        self.assertIsNone(fieldnames.resolve(NAME))
        self.assertEqual(diy_fields.next_code(), "0x1000")


if __name__ == "__main__":
    unittest.main()
