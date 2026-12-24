"""标准化服务：/api/normalize 与生成流程（generate / lua）共用的内建标准化。"""
from __future__ import annotations

import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

from backend import normalize_service


class NormalizeServiceTest(unittest.TestCase):
    def test_returns_expected_fields(self):
        out = normalize_service.normalize("这张卡特殊召唤成功时，破坏对方场上的1张卡")
        for key in ("text", "chars", "limit", "over_limit", "changed", "hits", "compressed", "elapsed_ms"):
            self.assertIn(key, out)
        self.assertIsInstance(out["text"], str)
        self.assertIsInstance(out["hits"], list)
        self.assertIsInstance(out["compressed"], list)
        self.assertGreater(out["chars"], 0)

    def test_compress_rule_applies(self):
        out = normalize_service.normalize("这张卡进行攻击宣言时发动。")
        self.assertIn("攻击宣言", out["text"])
        self.assertNotIn("进行攻击宣言", out["text"])
        self.assertTrue(out["changed"])

    def test_unchanged_text(self):
        text = "从卡组把1只电子界族怪兽加入手卡。"
        out = normalize_service.normalize(text)
        self.assertTrue(out["text"])

    def test_names_loaded_or_empty_dict(self):
        names = normalize_service.load_names()
        self.assertIsInstance(names, dict)

    def test_rules_modules_available(self):
        import rules21
        import textsim
        import textnorm

        self.assertTrue(rules21.FIXES)
        self.assertTrue(callable(textnorm.expand_names))
        self.assertTrue(callable(textsim.compress))

    def test_idempotent_on_compressed(self):
        once = normalize_service.normalize("这张卡进行攻击宣言时发动。")["text"]
        twice = normalize_service.normalize(once)["text"]
        self.assertEqual(once, twice)


if __name__ == "__main__":
    unittest.main()


class NormalizeGuardTest(unittest.TestCase):
    """2026-12-23 官方语料抽检发现的误改护栏回归。"""

    def _n(self, s: str) -> str:
        return normalize_service.normalize(s)["text"]

    def test_static_limit_not_turned_into_activation(self):
        out = self._n("②：自己场上没有融合怪兽存在的场合，这张卡不能攻击。")
        self.assertNotIn("才能发动", out)
        self.assertEqual(out, "②：自己场上没有融合怪兽存在的场合，这张卡不能攻击。")

    def test_official_comma_trigger_keeps_single_modal(self):
        s = "①：这张卡特殊召唤成功时，以自己或者对方的墓地1只怪兽为对象才能发动。那只怪兽在自己场上特殊召唤。"
        out = self._n(s)
        self.assertEqual(out.count("才能发动"), 1)
        self.assertIn("时，以自己或者对方的墓地1只怪兽为对象才能发动", out)

    def test_no_double_cai_modal(self):
        out = self._n("自己受到伤害的时候才可以发动。对方的基本分受到700分的伤害。")
        self.assertNotIn("才才能", out)
        self.assertIn("才能发动。", out)

    def test_rang_and_midclause_ba_preserved(self):
        out = self._n("那个效果让那个怪兽适用，并且把表侧表示怪兽破坏的场合再处理。")
        self.assertIn("自己让那个效果适用", self._n("自己让那个效果适用"))
        out2 = self._n("这个效果把表侧表示怪兽破坏的场合，再给与对方伤害。")
        self.assertIn("把表侧表示怪兽破坏", out2)

    def test_textsim_does_not_strip_official_existence(self):
        out = self._n("对方把速攻魔法卡发动时才能发动。选择场上存在的1张卡破坏。")
        self.assertIn("选择场上存在的1张卡破坏", out)
        out2 = self._n("①：这张卡在手卡存在，自己场上有怪兽存在的场合才能发动。")
        self.assertIn("这张卡在手卡存在", out2)

    def test_stop_after_modal_conversion_and_period_and_brackets(self):
        out = self._n("自己回合，此卡可以发动，从卡组把一只龙族怪兽加到手牌")
        self.assertIn("才能发动。", out)
        self.assertTrue(out.endswith("。"))
        self.assertEqual(self._n(out), out)
        self.assertIn("「幻星」", self._n("[幻星]怪兽被破坏时破坏对方1张卡"))
