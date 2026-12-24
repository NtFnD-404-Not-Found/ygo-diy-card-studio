# -*- coding: utf-8 -*-
"""生成 Lua 与当前 EDOPro Lua API 的参数兼容性回归。"""
import sys
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import luaforge


class RuntimeApiCompatTest(unittest.TestCase):
    def render(self, text, kind="effect"):
        return luaforge.render(luaforge.parse_effects(text), "测试卡", text, kind)

    def test_discard_reason_is_fifth_argument(self):
        cost = self.render("丢弃1张手卡，从卡组把1只龙族怪兽加入手卡")
        operation = self.render("①：自己主要阶段才能发动。自己把手卡2张丢弃。", "trap")
        self.assertIn("Duel.DiscardHand(tp,Card.IsDiscardable,1,1,REASON_COST+REASON_DISCARD)", cost)
        self.assertIn("Duel.DiscardHand(tp,Card.IsDiscardable,2,2,REASON_EFFECT+REASON_DISCARD)", operation)
        self.assertNotIn("nil,REASON_COST+REASON_DISCARD", cost)
        self.assertNotIn("nil,REASON_EFFECT+REASON_DISCARD", operation)

    def test_multi_option_grave_summon_uses_supported_category(self):
        text = "①：可以从以下效果选择1个发动。●自己抽1张。●从墓地把1只龙族怪兽特殊召唤。"
        lua = self.render(text, "spell")
        self.assertIn("CATEGORY_SPECIAL_SUMMON", lua)
        self.assertNotIn("CATEGORY_GRAVE_SPSUMMON", lua)

    def test_material_grant_is_not_own_summon_procedure(self):
        cases = [
            ("场上的这张卡为素材作同调召唤的场合，手卡1只植物族怪兽也能作为同调素材。"
             "①：从卡组把1只植物族怪兽加入手卡。", "AddSynchroProcedure"),
            ("把这张卡作为超量召唤的素材的场合，不是以怪兽3只以上为素材的超量召唤不能使用。"
             "①：从卡组把1只龙族怪兽加入手卡。", "AddXyzProcedure"),
        ]
        for text, forbidden in cases:
            with self.subTest(forbidden=forbidden):
                effects = luaforge.parse_effects(text)
                self.assertFalse(any(e.procedure for e in effects))
                lua = luaforge.render(effects, "测试卡", text, "effect")
                self.assertNotIn(forbidden, lua)
                self.assertNotIn("EnableReviveLimit", lua)

    def test_explicit_extra_kind_keeps_summon_procedure(self):
        text = "这张卡同调召唤成功时，自己抽1张卡"
        effects = luaforge.parse_effects(text, "synchro")
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("aux.AddSynchroProcedure", lua)


if __name__ == "__main__":
    unittest.main()
