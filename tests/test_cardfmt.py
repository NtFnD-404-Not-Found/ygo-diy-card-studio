import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

import cardfmt


CARD = """狂化寄染种 血肉兽

这个卡名的①的方法的特殊召唤1回合只能有1次，②③的效果1回合各能使用1次
①：这张卡可以让自己墓地2张「生物质」卡回到卡组，从手卡特殊召唤。

①这张卡在手卡存在，自己墓地没有『生物质』存在的场合
把这张卡向对方展示才能发动
从卡组把一张『生物质』加入手卡，这张卡返回卡组

②自己●对方回合
以除这张卡以外的场上一只怪兽为对象才能发动
那张卡破坏

③只要对方场上有表侧表示怪兽存在
这张卡的攻击力上升1000

五星  暗  恶魔族  1500/1200
"""


class CardFmtTest(unittest.TestCase):
    def test_header(self):
        out = cardfmt.export(CARD)
        self.assertTrue(out.startswith("狂化寄染种 血肉兽|暗"))
        self.assertIn("5|1500/1200", out)
        self.assertIn("【恶魔族/效果】", out)

    def test_limit_merged(self):
        out = cardfmt.export(CARD)
        self.assertIn("这个卡名的①的方法的特殊召唤1回合只能有1次，②③的效果1回合各能使用1次。", out)

    def test_procedure_renumbered(self):
        out = cardfmt.export(CARD)
        self.assertIn("①：这张卡可以让自己墓地2张「生物质」回到卡组", out)
        self.assertRegex(out, r"②：(这张卡在手卡存在|手卡的这张卡)")
        self.assertRegex(out, r"③：自己·对方(的)?回合")
        self.assertIn("④：只要对方场上有表侧表示怪兽存在", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)


