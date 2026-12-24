"""并列条件识别（3.3.3）：或=or、并且/且=and、单边条件不能丢。"""

import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

import luaforge
import lua_sandbox


def _cond(text: str) -> list[str]:
    return luaforge.split_conditions(text)[1]


class TestCompoundConditions(unittest.TestCase):
    def test_or_keeps_both_branches(self):
        c = _cond("自己场上有怪兽存在或者对方场上有怪兽存在的场合才能发动，自己抽1张。")
        self.assertEqual(c, ["(Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)>0 or "
                             "Duel.GetFieldGroupCount(1-tp,LOCATION_MZONE,0)>0)"])

    def test_or_with_short_connector(self):
        c = _cond("自己场上有怪兽存在或对方场上有怪兽存在，那个场合才能发动，自己抽1张。")
        self.assertEqual(len(c), 1)
        self.assertIn(" or ", c[0])

    def test_and_keeps_both_branches(self):
        c = _cond("自己场上有怪兽存在，并且自己墓地有卡的场合才能发动，自己抽1张。")
        self.assertEqual(c, ["Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)>0",
                             "Duel.GetFieldGroupCount(tp,0,LOCATION_GRAVE)>0"])

    def test_positive_and_negative_mixed(self):
        c = _cond("自己手卡有卡存在，对方场上没有怪兽存在的场合才能发动，自己抽1张。")
        self.assertEqual(c, ["Duel.GetFieldGroupCount(tp,LOCATION_HAND,0)>0",
                             "Duel.GetFieldGroupCount(1-tp,LOCATION_MZONE,0)==0"])

    def test_quantity_not_misread_as_presence(self):
        # 「2只以上」不是「存在」，不能被当成条件
        self.assertEqual(_cond("自己场上有怪兽2只以上存在的场合才能发动，自己抽1张。"), [])

    def test_rendered_lua_is_sandbox_clean(self):
        for text in ("自己场上有怪兽存在或者对方场上有怪兽存在的场合才能发动，自己抽1张。",
                     "自己场上没有怪兽存在的场合或者自己墓地没有卡的场合才能发动，自己抽1张。"):
            effs = luaforge.parse_effects(text, "effect")
            lua = luaforge.render(effs, "测试", text, "effect", allow_stub=False)
            self.assertEqual(lua_sandbox.check(lua), [])
            self.assertIn("SetCondition", lua)


if __name__ == "__main__":
    unittest.main()
