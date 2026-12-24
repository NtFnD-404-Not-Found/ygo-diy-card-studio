"""textnorm 的回归用例：离线、纯规则。"""
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS
import textnorm as tn


DIY = """机变福牌·翻天雷·8万
暗/机械/超量/灵摆
ATK 3000 / DEF 3000
R8X3   8星怪兽x3
1.此卡特殊召唤的场合可以发动，选自己墓地1张卡，在此卡下方叠放作为超量素材
2.在自己的主要阶段可以发动，将场上所有攻击力比此卡低的怪兽破坏，这个效果也能在对方的主要阶段去除1个超量素材来发动
3.怪兽区域的此卡被破坏的场合可以发动，此卡在自己的灵摆区放置
♢ 8——8 ♢
① 对方场上有装备卡的怪兽不能进行攻击宣言
② 自己的[福牌]怪兽攻击宣言时才可以发动，将对方场上所有表侧表示的装备卡送去墓地
"""


class TextNormTest(unittest.TestCase):
    def test_pronoun_and_tone(self):
        self.assertEqual(tn.normalize_line("此卡特殊召唤的场合可以发动，选自己墓地1张卡"),
                         "这张卡特殊召唤的场合才能发动。选自己墓地1张卡。")
        self.assertEqual(tn.normalize_line("对方场上有装备卡的怪兽不能进行攻击宣言"),
                         "对方场上有装备卡的怪兽不能攻击宣言。")

    def test_all_to_quantifier(self):
        self.assertEqual(tn.normalize_line("将场上所有攻击力比这张卡低的怪兽破坏"),
                         "把场上攻击力比这张卡低的怪兽全部破坏。")

    def test_colloquial_phrases(self):
        # 口胡动作词 → 官方用语；中文数字量词 → 阿拉伯数字；口语时点 → 官方时点
        out = tn.normalize_line("对面打我的时候，我摸一张")
        self.assertIn("对方怪兽攻击宣言时才能发动", out)
        self.assertIn("自己抽1张", out)
        self.assertEqual(tn.normalize_line("特招两只"), "特殊召唤2只。")
        self.assertEqual(tn.normalize_line("把那只怪炸掉"), "那只怪兽破坏。")
        self.assertEqual(tn.normalize_line("我召唤它的时候"), "这张卡召唤成功时。")
        self.assertEqual(tn.normalize_line("它被破坏的时候"), "这张卡被破坏的场合。")

    def test_nw_terminology(self):
        # 按 NW/OCG 中文标准：MD 的「手牌/舍弃/牌组」统一成「手卡/丢弃/卡组」
        self.assertEqual(tn.normalize_line("从手牌把1张卡舍弃。"), "从手卡把1张卡丢弃。")
        self.assertEqual(tn.normalize_line("从牌组把1张卡加入手牌。"), "从卡组把1张卡加入手卡。")

    def test_opponent_and_quantifier(self):
        self.assertEqual(tn.normalize_line("对手场上的1张卡破坏。"), "对方场上的1张卡破坏。")
        self.assertEqual(tn.normalize_line("把三只怪兽解放。"), "把3只怪兽解放。")
        self.assertEqual(tn.normalize_line("破坏掉对方场上的卡。"), "破坏对方场上的卡。")
        self.assertEqual(tn.normalize_line("第一只怪兽。"), "第一只怪兽。")

    def test_official_text_unchanged_by_colloquial(self):
        # 官方语体不会被口语映射误改
        for s in ("这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。",
                  "对方场上的怪兽全部破坏。",
                  "把自己场上1只怪兽解放。"):
            self.assertEqual(tn.normalize_line(s), s)

    def test_dual_timing_split(self):
        outs = tn.split_dual("在自己的主要阶段可以发动，把怪兽破坏，这个效果也能在对方的主要阶段去除1个超量素材来发动")
        self.assertEqual(len(outs), 2)
        self.assertIn("对方主要阶段", outs[1])
        self.assertIn("1个超量素材取除", outs[1])

    def test_diy_card_structure(self):
        card = tn.normalize_card(DIY)
        self.assertEqual(card["materials"], "8星怪兽×3")
        self.assertEqual(card["scale"], 8)
        self.assertEqual(len(card["monster"]), 4)  # 第 2 条拆成两条
        self.assertEqual(len(card["pendulum"]), 2)
        self.assertTrue(all("「福牌」" in t for t in card["pendulum"][1:]))
        text = tn.render(card)
        for bad in ("此卡", "叠放", "将", "[福牌]", "♢"):
            self.assertNotIn(bad, text)

    def test_noop_on_official_text(self):
        official = "①：这张卡特殊召唤成功的场合才能发动。从卡组把1只龙族怪兽加入手卡。"
        self.assertEqual(tn.normalize_line(official),
                         "这张卡特殊召唤成功的场合才能发动。从卡组把1只龙族怪兽加入手卡。")

    def test_export_normal_monster(self):
        raw = """青眼白龙
            光/龙/通常
            8
            ATK 3000 / DEF 2500
            以高攻击力著称的传说之龙。任何对手都能粉碎，其破坏力不可估量。"""
        out = tn.to_export(tn.normalize_card(raw)).splitlines()
        self.assertEqual(out[0], "青眼白龙|光")
        self.assertEqual(out[1], "8|3000/2500")
        self.assertEqual(out[2], "【龙族/通常】")
        self.assertTrue(out[3].startswith("效果："))

    def test_export_xyz_monster(self):
        raw = """No.39 希望皇 霍普
            光/战士/超量/效果
            4星怪兽×2
            ATK 2500 / DEF 2000
            ①：自己或对方的怪兽的攻击宣言时，把这张卡1个超量素材取除才能发动。那次攻击无效。"""
        out = tn.to_export(tn.normalize_card(raw)).splitlines()
        self.assertEqual(out[1], "4|2500/2000")
        self.assertEqual(out[2], "【战士族/超量/效果】")
        self.assertEqual(out[3], "4星怪兽×2")
        self.assertTrue(out[4].startswith("①："))

    def test_export_pendulum(self):
        out = tn.to_export(tn.normalize_card(DIY)).splitlines()
        self.assertEqual(out[0], "机变福牌·翻天雷·8万|暗")
        self.assertEqual(out[1], "8|3000/3000|8")
        self.assertEqual(out[2], "【机械族/超量/效果】")
        self.assertTrue(any(x.endswith("8星怪兽×3") for x in out))
        self.assertTrue(any(x.startswith("P效果：") for x in out))
        self.assertTrue(any(x.startswith("①：") for x in out))

    def test_export_trap(self):
        raw = """落穴
            陷阱/通常
            ①：对方对攻击力1000以上的怪兽的召唤·反转召唤成功时，以那1只怪兽为对象才能发动。那只攻击力1000以上的怪兽破坏。"""
        out = tn.to_export(tn.normalize_card(raw)).splitlines()
        self.assertEqual(out[0], "落穴")
        self.assertEqual(out[1], "通常")
        self.assertTrue(out[2].startswith("①："))


class StyleTest(unittest.TestCase):
    """3.6.14 语体：口语固定说法 → 官方 NW 写法（cards.cdb 证据见 textnorm.colloquial 注释）。"""

    def test_send_to_grave(self):
        self.assertEqual(tn.normalize_line("把这张卡送墓"), "把这张卡送去墓地。")

    def test_special_summon(self):
        self.assertEqual(tn.normalize_line("从卡组特召1只怪兽"), "从卡组特殊召唤1只怪兽。")

    def test_return_to_hand_or_deck(self):
        self.assertEqual(tn.normalize_line("把场上的卡返回手卡"), "把场上的卡回到手卡。")
        self.assertEqual(tn.normalize_line("把场上的卡返回卡组"), "把场上的卡回到卡组。")

    def test_de_no_phrase(self):
        self.assertEqual(tn.normalize_line("对方发动效果的时候，抽一张卡"),
                         "对方把效果发动时，抽1张。")

    def test_colloquial_time_pronoun_and_draw(self):
        # 2026-12-14 反馈：示例句缺「才能发动」、代词/人称不标准
        out = tn.normalize_line("对面打我时让他那只怪消失，我摸一张")
        self.assertEqual(out, "对方怪兽攻击宣言时才能发动。那只怪兽破坏，自己抽1张。")


if __name__ == "__main__":
    unittest.main()
