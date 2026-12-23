# -*- coding: utf-8 -*-
import json
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA
from unittest.mock import Mock

import behave_batch


class BehaveBatchReferenceTests(unittest.TestCase):
    @unittest.skipUnless(HAS_POOL_DATA, "缺少本地 520 卡库或 lua/repo 官方脚本目录（见 README 外部数据文件）")
    def test_known_bad_references_are_removed_before_sampling(self):
        pool = behave_batch.candidates(
            300, max_len=200, lv_min=1, lv_max=6,
            atk_min=0, atk_max=3000, simple=False)
        ids = {card["id"] for card in pool}
        self.assertTrue(ids.isdisjoint(behave_batch.REFERENCE_EXCLUSIONS))
        self.assertIn(10105658, ids)
        self.assertTrue(pool)

    def test_reference_exclusion_reasons_cover_all_entries(self):
        self.assertEqual(set(behave_batch.REFERENCE_EXCLUSIONS), {
            10105689, 10111110, 10111113, 13131309, 13501571, 17700020,
            52020003,
        })
        for reason in behave_batch.REFERENCE_EXCLUSIONS.values():
            self.assertTrue(reason.strip())

    def test_official_lua_errors_invalidate_reference(self):
        path = Mock()
        path.read_text.return_value = json.dumps({
            "logs": ["attempt to index a nil value"],
            "stream": [{"n": "DRAW"}, {"n": "NEW_TURN"}, {"n": "WIN"}],
        })
        self.assertEqual(behave_batch.official_runtime_errors(path),
                         ["attempt to index a nil value"])

    def test_draw_and_win_only_is_not_duel_activity(self):
        path = Mock()
        path.read_text.return_value = json.dumps({
            "stream": [{"n": "DRAW"}, {"n": "WIN"}],
        })
        self.assertFalse(behave_batch.has_duel_activity(path))
        path.read_text.assert_called_once_with(encoding="utf-8")

    def test_real_turn_is_duel_activity(self):
        path = Mock()
        path.read_text.return_value = json.dumps({
            "stream": [{"n": "DRAW"}, {"n": "NEW_TURN"}, {"n": "WIN"}],
        })
        self.assertTrue(behave_batch.has_duel_activity(path))

    def test_only_completed_duels_are_valid(self):
        path = Mock()
        for status, expected in (("win", True), ("turn_limit", True),
                                 ("unhandled:ANNOUNCE_CARD", False), (None, False)):
            with self.subTest(status=status):
                path.read_text.return_value = json.dumps({"status": status})
                self.assertIs(behave_batch.has_valid_duel_status(path), expected)


if __name__ == "__main__":
    unittest.main()
