# -*- coding: utf-8 -*-
"""LoRA 效果头预测器的纯逻辑测试（不加载模型）：python -m unittest tests.test_lora_header -v"""
import sys
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.lua_lora import _grab


class TestHeaderGrab(unittest.TestCase):
    def test_normal(self):
        lua = ("local e1=Effect.CreateEffect(c)\n"
               "e1:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)\n"
               "e1:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)\n"
               "e1:SetCode(EVENT_SUMMON_SUCCESS)\n"
               "e1:SetRange(LOCATION_MZONE)\n")
        self.assertEqual(_grab(lua, "Type"), "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O")
        self.assertEqual(_grab(lua, "Code"), "EVENT_SUMMON_SUCCESS")
        self.assertEqual(_grab(lua, "Category"), "CATEGORY_TOHAND+CATEGORY_SEARCH")
        self.assertEqual(_grab(lua, "Range"), "LOCATION_MZONE")

    def test_rejects_garbage(self):
        # 模型偶尔会写中文、变量名或半个表达式，这些不能进最终脚本
        self.assertIsNone(_grab("e1:SetType(效果类型)", "Type"))
        self.assertIsNone(_grab("e1:SetCode(EVENT_)", "Code"))
        self.assertIsNone(_grab("e1:SetCategory(s.cat)", "Category"))
        self.assertIsNone(_grab("e1:SetType()", "Type"))
        self.assertIsNone(_grab("没有任何 SetType", "Type"))

    def test_strips_whitespace(self):
        self.assertEqual(_grab("e1:SetCode( EVENT_PHASE )", "Code"), "EVENT_PHASE")


if __name__ == "__main__":
    unittest.main()
