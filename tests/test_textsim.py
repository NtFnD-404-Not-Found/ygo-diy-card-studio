import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

import textsim


class TextSimTest(unittest.TestCase):
    def test_count_ignores_whitespace(self):
        self.assertEqual(textsim.count_chars("自己·对方回合\n 抽1张"), 10)

    def test_compress_short_forms(self):
        src = "自己·对方的回合，以除这张卡以外的场上1只怪兽为对象才能发动。"
        out, applied, over = textsim.fit(src, limit=40, target=20)
        self.assertEqual(out, "自己·对方回合，以这张卡以外的场上1只怪兽为对象才能发动。")
        self.assertIn("S1", applied)
        self.assertIn("S2", applied)
        self.assertFalse(over)

    def test_over_limit_kept(self):
        src = "破坏。" * 120
        out, _applied, over = textsim.fit(src)
        self.assertTrue(over)
        self.assertEqual(out, src)

    def test_hand_card_short(self):
        out, applied, _ = textsim.fit("这张卡在手卡存在，自己墓地没有「生物质」存在的场合才能发动。" * 2, limit=30, target=20)
        self.assertIn("S3", applied)
        self.assertIn("手卡的这张卡", out)

    def test_filler_words(self):
        # S5-S10：长写是少数派的同义压缩（计数见 textsim.py 注释）
        out, applied, _ = textsim.fit(
            "对方玩家可以攻击宣言，进行攻击宣言时进行战斗。" * 12, limit=40, target=20)
        self.assertIn("S5", applied)
        self.assertNotIn("进行攻击宣言", out)
        self.assertNotIn("对方玩家", out)
        out2, _, _ = textsim.fit("在自己场上把场上存在的怪兽破坏。" * 20, limit=30, target=15)
        self.assertNotIn("场上存在的", out2)
        self.assertNotIn("在自己的场上", out2)


if __name__ == "__main__":
    unittest.main(verbosity=2)


