"""rules21 回归测试。

2026-12-11 按 NW 标准停用了 8 条会改官方写法的规则（R27/R5c/R8/R5/R16/R18/R13），
对应断言改为「官方文本保持原样」，避免再犯「改掉官方标准写法」的错误。
"""

import sys
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import rules21


class Rules21Test(unittest.TestCase):
    def test_digits(self):
        self.assertEqual(rules21.apply("把1张卡加入手卡"), "把1张卡加入手卡")
        self.assertIn("2张", rules21.apply("把两张卡送去墓地"))

    def test_terms(self):
        out = rules21.apply("对手把2张手牌送入墓地")
        self.assertIn("对方", out)
        self.assertIn("手卡", out)
        self.assertIn("送去", out)

    def test_card_name_ref(self):
        out = rules21.apply("这张卡的①②效果1回合各能使用1次")
        self.assertEqual(out, "这个卡名的①②的效果1回合各能使用1次")

    def test_num_link(self):
        self.assertIn("①②的效果", rules21.apply("①②效果"))

    # ---- 以下规则已停用：官方写法必须原样保留 ----
    def test_fullwidth_kept(self):
        self.assertEqual(rules21.apply("把卡送去墓地,然后抽卡"), "把卡送去墓地,然后抽卡")

    def test_or_kept(self):
        self.assertEqual(rules21.apply("A的场合或B的场合"), "A的场合或B的场合")

    def test_region_kept(self):
        self.assertEqual(rules21.apply("把墓地1张卡除外"), "把墓地1张卡除外")

    def test_bottom_kept(self):
        self.assertEqual(rules21.apply("那张卡回到卡组最下面"), "那张卡回到卡组最下面")

    def test_no_period_appended(self):
        self.assertFalse(rules21.apply("抽1张卡").endswith("。"))

    # ---- 仍生效的安全规则 ----
    def test_stop_period(self):
        self.assertIn("才能发动。", rules21.apply("支付500基本分才能发动,抽1张卡"))

    def test_cost_let(self):
        out = rules21.apply("把这张卡回到卡组才能发动")
        self.assertIn("让这张卡回到卡组", out)

    def test_keeps_player_separator(self):
        self.assertIn("自己·对方回合", rules21.apply("自己·对方回合1次，可以发动"))

    def test_procedure_limit_wording(self):
        out = rules21.apply("这个卡名的①的方法的特殊召唤一回合只能有一次")
        self.assertEqual(out, "这个卡名的①的方法的特殊召唤1回合只能有1次")

    def test_procedure_limit_merged(self):
        out = rules21.apply("这个卡名的①的方法的特殊召唤1回合只能有1次。"
                            "这个卡名的②的效果1回合只能使用1次。")
        self.assertEqual(out, "这个卡名的①的方法的特殊召唤1回合只能有1次，"
                              "②的效果1回合只能使用1次。")
        self.assertNotIn("，这个卡名的②", out)

    def test_procedure_sp_to_hand(self):
        self.assertIn("从手卡特殊召唤", rules21.apply("这张卡从手牌特殊召唤"))

    def test_cardname_no_ka(self):
        self.assertEqual(rules21.apply("自己墓地2张「生物质」卡回到卡组"),
                         "自己墓地2张「生物质」回到卡组")

    def test_field_keeps_ka(self):
        self.assertIn("「寄染」怪兽", rules21.apply("把「寄染」怪兽特殊召唤"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
