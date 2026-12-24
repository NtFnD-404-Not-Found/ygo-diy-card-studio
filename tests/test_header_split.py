"""split_effects 署名/风味块过滤的回归测试。

DIY 卡正文末尾常见「DoItYourself By 蚀日」「ScriptBy 增熵星」这类署名行，
过去会被当成效果块，抬高骨架条数、污染多效果对齐。
"""

import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

import header_knn


class TestSplitCredit(unittest.TestCase):
    def test_credit_lines_dropped(self):
        desc = ("①：自己场上的怪兽被破坏的场合才能发动。选自己墓地1只怪兽加入手卡。\n"
                "DoItYourself By 蚀日\nScriptBy增熵星")
        blocks = header_knn.split_effects(desc)
        self.assertEqual(len(blocks), 1)
        self.assertIn("选自己墓地1只怪兽", blocks[0])

    def test_credit_marker_variants(self):
        for line in ("DoItYourself——神明也会陨落", "ScriptBy 测试", "DIY by tester",
                     "——DIY 测试", "作者：某人", "——DoItYourselfby千鸢彩花",
                     "--Luaby零衣", "版权所属：520乐土", "-MidJourney制图-"):
            desc = "①：这张卡召唤成功的场合才能发动。从卡组把1张「青眼」卡加入手卡。\n" + line
            self.assertEqual(len(header_knn.split_effects(desc)), 1, line)

    def test_normal_effects_kept(self):
        desc = ("这个卡名的①②的效果1回合各能使用1次。\n"
                "①：这张卡召唤成功的场合才能发动。从卡组把1张「青眼」卡加入手卡。\n"
                "②：这张卡被送去墓地的场合才能发动。自己抽1张。")
        blocks = header_knn.split_effects(desc)
        self.assertEqual(len(blocks), 2)


if __name__ == "__main__":
    unittest.main()
