"""「卡名当作「X」使用」→ EFFECT_ADD_CODE 的回归测试。"""

import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA

import lua_sandbox
import luaforge


def render(text):
    effs = luaforge.parse_effects(text, "effect")
    return effs, luaforge.render(effs, "测试卡", text, "effect", allow_stub=False)


class TestChangeCode(unittest.TestCase):
    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_name_change_parsed(self):
        effs, lua = render("这张卡的卡名只要在场上·墓地存在当作「恶魔召唤」使用。")
        self.assertTrue(any(e.change_code for e in effs))
        self.assertIn("SetCode(EFFECT_ADD_CODE)", lua)
        self.assertIn("SetRange(LOCATION_MZONE+LOCATION_GRAVE)", lua)
        self.assertIn("SetValue(70781052)", lua)
        self.assertNotIn("aux.EnableChangeCode", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_field_not_treated_as_name_change(self):
        effs, lua = render("这张卡在规则上也当作「青眼」卡使用。")
        self.assertFalse(any(e.change_code for e in effs))

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_part_of_multi_effect_card(self):
        text = ("这个卡名的①②的效果1回合各能使用1次。\n"
                "①：这张卡的卡名只要在场上存在当作「恶魔召唤」使用。\n"
                "②：这张卡召唤成功的场合才能发动。从卡组把1张「恶魔召唤」加入手卡。")
        effs, lua = render(text)
        self.assertIn("SetCode(EFFECT_ADD_CODE)", lua)
        self.assertIn("SetRange(LOCATION_ONFIELD)", lua)
        self.assertIn("SetValue(70781052)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_rule_wide_name_has_no_range(self):
        effs, lua = render("这个卡名在规则上也当作「恶魔召唤」使用。")
        self.assertIn("SetCode(EFFECT_ADD_CODE)", lua)
        self.assertIn("SetValue(70781052)", lua)
        self.assertNotIn("SetRange", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


if __name__ == "__main__":
    unittest.main()
