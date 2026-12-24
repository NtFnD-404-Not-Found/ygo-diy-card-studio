# -*- coding: utf-8 -*-
"""按段检索官方日文（ja_translate）。"""
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS
from types import SimpleNamespace

from ygoengine import ja_translate


def _cl(cn, ja):
    return {"cn": cn, "ja": ja, "actions": (), "name": "x", "cid": 1, "pack": "t", "weight": 1}


CORPUS = SimpleNamespace(effects=[
    _cl("自己从卡组抽1张。", "自分はデッキから１枚ドローする。"),
    _cl("对方场上的1只怪兽破坏。", "相手フィールドのモンスター１体を破壊する。"),
    _cl("自己从卡组抽2张。", "自分はデッキから２枚ドローする。"),
])


class JaTranslateTest(unittest.TestCase):
    def test_marker_blocks_matched(self):
        text = "①：自己从卡组抽1张。②：对方场上的1只怪兽破坏。"
        out = ja_translate.translate(text, CORPUS)
        self.assertEqual(out["matched"], 2)
        self.assertEqual(out["total"], 2)
        self.assertIn("①：自分はデッキから１枚ドローする。", out["text"])
        self.assertIn("②：相手フィールドのモンスター１体を破壊する。", out["text"])

    def test_head_line_uses_fixed_ja(self):
        text = "这个卡名的①②的效果1回合各能使用1次。①：自己从卡组抽1张。②：自己从卡组抽2张。"
        out = ja_translate.translate(text, CORPUS)
        self.assertTrue(out["text"].startswith("このカード名の①②の効果はそれぞれ１ターンに１度しか使用できない。"))

    def test_unmatched_leaves_blank_marker(self):
        out = ja_translate.translate("①：把这张卡以里侧除外。", CORPUS)
        self.assertEqual(out["matched"], 0)
        self.assertIn("①：", out["text"])

    def test_single_effect_without_marker(self):
        out = ja_translate.translate("自己从卡组抽1张。", CORPUS)
        self.assertEqual(out["matched"], 1)
        self.assertEqual(out["text"], "自分はデッキから１枚ドローする。")

    def test_empty_text(self):
        out = ja_translate.translate("", CORPUS)
        self.assertEqual(out, {"text": "", "matched": 0, "total": 0})
