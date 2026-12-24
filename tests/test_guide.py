"""应用内「使用指南」：docs/user_guide.md 要渲染成带表格的 HTML 给弹窗用。"""
from __future__ import annotations

import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS

from backend import config, server


class GuideTest(unittest.TestCase):
    def test_guide_file_found(self):
        path = server._guide_path()
        self.assertIsNotNone(path, "docs/user_guide.md 应存在（安装包里也要带）")
        self.assertTrue(path.is_file())
        self.assertIn("使用指南", path.read_text(encoding="utf-8"))

    def test_html_has_structure(self):
        html = server._guide_html()
        self.assertIn("<h1", html)
        self.assertIn("<table", html)          # 术语对照表必须能渲染成表格
        self.assertIn("</table>", html)
        self.assertIn("<h2", html)
        self.assertNotIn("<script", html)      # 文档里不许带脚本

    def test_render_is_cached(self):
        server._guide_cache.clear()
        a = server._guide_html()
        b = server._guide_html()
        self.assertEqual(a, b)
        self.assertEqual(len(server._guide_cache), 1)

    def test_docs_dir_configurable(self):
        self.assertEqual(config.DOCS_DIR.name, "docs")


if __name__ == "__main__":
    unittest.main()
