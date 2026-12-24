"""官方化替换的回归测试：这几条替换曾经把文本改得比原文更不「官方」。

语料依据（ypk520\\520.cdb 12614 条中文正文）：
- 「场上存在的」257 篇、「在场上存在」194 篇，而「场上有的」只有 1 篇；
- 「回到卡组最下面」39 篇，「用喜欢的顺序回到卡组下面」21 篇（多卡时用）。

所以 normalize 不能再做「场上存在→场上有」；卡组顺序交给 rules21 的 R16，且必须幂等，
不能产出「用喜欢的顺序用喜欢的顺序」。
"""
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

import official
import rules21


class OfficialTermsTest(unittest.TestCase):
    def test_keep_field_exist_phrase(self):
        out, _ = official.normalize("自己场上存在的这张卡被破坏的场合才能发动。")
        self.assertIn("场上存在的", out)
        self.assertNotIn("场上有的", out)

    def test_keep_on_field_exist_phrase(self):
        out, _ = official.normalize("只要这张卡在场上存在，自己不能把这张卡作为效果的对象。")
        self.assertIn("在场上存在", out)
        self.assertNotIn("在场上有的", out)

    def test_keep_bottom_phrase(self):
        out, _ = official.normalize("把卡回到卡组最下面。")
        self.assertIn("卡组最下面", out)

    def test_bottom_rule_is_idempotent(self):
        once = rules21.apply("把卡回到卡组最下面。")
        twice = rules21.apply(once)
        self.assertEqual(once, twice)
        self.assertNotIn("用喜欢的顺序用喜欢的顺序", twice)
        # NW：官方写「卡组最下面」，不再改写成「用喜欢的顺序回到卡组下面」
        self.assertIn("卡组最下面", once)

    def test_bottom_rule_keeps_single_suffix(self):
        once = rules21.apply("用喜欢的顺序回到卡组最下面。")
        self.assertEqual(once.count("用喜欢的顺序"), 1)


if __name__ == "__main__":
    unittest.main()
