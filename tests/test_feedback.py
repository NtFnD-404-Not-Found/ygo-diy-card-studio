"""反馈导出 v2 单测：标准化 diff 口径、旧记录兼容、Lua 反馈与批量头部文案。"""
from __future__ import annotations

import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

from backend import feedback


def _norm_rec(**kw) -> dict:
    base = {
        "id": "fb-test-1",
        "ts": "2026-12-23 22:30:00",
        "version": "1.0.1",
        "mode": "normalize",
        "kind": "文本标准化",
        "card_name": "—",
        "author": "测试者",
        "text": "对面打我时让他那只怪消失，自己抽1张",
        "generated_cn": "对方怪兽攻击宣言时才能发动。那只怪兽破坏，自己抽1张。",
        "generated_ja": "相手モンスターが攻撃宣言を行った時に発動できる。",
        "generated_lua": "",
        "edited_lua": "对方怪兽攻击宣言时才能发动。那只怪兽破坏，自己抽2张。",
        "issue_type": "over_edit",
        "issue_note": "测试 diff 口径",
        "norm_info": {"chars": 28, "limit": 200, "over_limit": False, "hits": ["R6a"], "compressed": [], "fields": ["幻星→幻星(0x1000)"], "checks": [], "ja_matched": 1, "ja_total": 1},
        "env": {"程序版本": "1.0.1"},
    }
    base.update(kw)
    return base


class FeedbackV2Test(unittest.TestCase):
    def test_norm_diff_compares_cn_only_and_uses_text_fence(self):
        rec = _norm_rec()
        # 旧式拼接字段也留着（前端兼容载荷），绝不能把日文段带进人工 diff
        rec["generated_lua"] = "【中文】\n" + rec["generated_cn"] + "\n\n【日本語】\n" + rec["generated_ja"]
        md = feedback.render_md([rec], single=True)
        self.assertIn("误改（原文写对了）", md)
        self.assertIn("### 原文 → 生成中文的差异（规则改动一览）", md)
        self.assertIn("### 生成中文 → 测试者修改后差异", md)
        self.assertIn("### 标准化上下文", md)
        self.assertIn("测试 diff 口径", md)
        self.assertIn("本文件只包含「这一次修改」", md)
        self.assertNotIn("```lua", md)
        # 人工修改段只应有抽卡数量差异，不应出现日文行删除
        user_sec = md.split("### 生成中文 → 测试者修改后差异", 1)[1].split("###", 1)[0]
        self.assertIn("抽2张", user_sec)
        self.assertNotIn("相手モンスター", user_sec)
        self.assertNotIn("-【日本語】", user_sec)

    def test_legacy_norm_record_splits_combined_string(self):
        legacy = _norm_rec(generated_cn="", generated_ja="", norm_info={})
        legacy["generated_lua"] = "【中文】\n旧标准中文A\n\n【日本語】\n旧日文B"
        md = feedback.render_md([legacy], single=True)
        self.assertIn("旧标准中文A", md)
        self.assertIn("旧日文B", md)
        user_sec = md.split("### 生成中文 → 测试者修改后差异", 1)[1].split("###", 1)[0]
        self.assertNotIn("旧日文B", user_sec)

    def test_multi_export_header_not_misleading(self):
        md = feedback.render_md([_norm_rec(), _norm_rec(id="fb-test-2")], single=False)
        self.assertIn("记录条数：2", md)
        self.assertNotIn("本文件只包含「这一次修改」", md)
        self.assertNotIn("· 本次修改", md)

    def test_lua_mode_unchanged_and_jsonl(self):
        rec = _norm_rec(mode="lua", issue_type="runtime_error", generated_lua="function s.initial_effect(c) end", edited_lua="")
        md = feedback.render_md([rec], single=True)
        self.assertIn("```lua\nfunction s.initial_effect(c) end", md)
        self.assertIn("运行报错", md)
        self.assertTrue(feedback.render_jsonl([rec]).strip().startswith("{"))


if __name__ == "__main__":
    unittest.main()
