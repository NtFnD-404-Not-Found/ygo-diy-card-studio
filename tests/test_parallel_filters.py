"""并列条件的过滤生成：多种族/多属性必须写成 OR，不能只留第一个。"""
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

import luaforge


class ParallelConditionTest(unittest.TestCase):
    def _filters(self, q):
        eff = luaforge.parse_effects(q)
        lua = luaforge.render(eff, "测试卡", q, "effect")
        return [ln.strip() for ln in lua.splitlines()
                if ln.strip().startswith("return ")
                and ("IsRace(" in ln or "IsAttribute(" in ln or "IsType(" in ln
                     or "IsLevel" in ln)]

    def test_parallel_races(self):
        lines = self._filters("①：这张卡召唤成功时才能发动。从卡组把1只龙族·魔法师族怪兽加入手卡。")
        self.assertTrue(any("RACE_DRAGON" in ln and "RACE_SPELLCASTER" in ln and " or " in ln
                            for ln in lines), lines)

    def test_parallel_attributes(self):
        lines = self._filters("①：这张卡特殊召唤成功时才能发动。把对方场上1只光属性或暗属性的怪兽破坏。")
        self.assertTrue(any("ATTRIBUTE_LIGHT" in ln and "ATTRIBUTE_DARK" in ln and " or " in ln
                            for ln in lines), lines)

    def test_single_race_has_no_or(self):
        lines = self._filters("①：这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。")
        self.assertTrue(any("RACE_DRAGON" in ln and " or " not in ln for ln in lines), lines)

    def test_parallel_card_types(self):
        # 「魔法卡·陷阱卡」是并列，必须 OR；分开写会变成「既是魔法又是陷阱」
        lines = self._filters("①：这张卡召唤成功时才能发动。把场上的魔法卡·陷阱卡全部破坏。")
        self.assertTrue(any("TYPE_SPELL" in ln and "TYPE_TRAP" in ln and " or " in ln
                            for ln in lines), lines)

    def test_single_card_type(self):
        lines = self._filters("①：这张卡召唤成功时才能发动。把场上的魔法卡全部破坏。")
        self.assertTrue(any("TYPE_SPELL" in ln and "TYPE_TRAP" not in ln for ln in lines), lines)

    def test_level_range(self):
        lines = self._filters("①：这张卡召唤成功时才能发动。把场上1只1～4星的怪兽破坏。")
        self.assertTrue(any("IsLevelAbove(1)" in ln and "IsLevelBelow(4)" in ln for ln in lines), lines)


if __name__ == "__main__":
    unittest.main()
