# -*- coding: utf-8 -*-
"""旧版 ocgcore 公共 Lua 兼容层的回归测试。"""
import ctypes as C
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA, HAS_LUA_CORPUS
from unittest import mock

import ocgduel


class CoreCompatTest(unittest.TestCase):
    def _load_shim(self):
        duel = ocgduel.Duel.__new__(ocgduel.Duel)
        duel._duel = C.c_void_p()
        duel._keep = []
        duel._find_script = lambda name: None
        duel.dll = mock.Mock()
        duel.dll.OCG_LoadScript.return_value = 0
        duel._load_core_scripts()
        compat = [
            call for call in duel.dll.OCG_LoadScript.call_args_list
            if call.args[3] == b"compat.lua"
        ]
        self.assertEqual(1, len(compat))
        return compat[0].args[1].value.decode("utf-8")

    def test_sendto_grave_forwards_third_argument_as_legacy_reason(self):
        shim = self._load_shim()
        self.assertIn("local _old_sendto_grave=Duel.SendtoGrave", shim)
        self.assertIn("Duel.SendtoGrave=function(g,reason,...)", shim)
        self.assertIn("if reason==nil and compat_reason~=nil then", shim)
        self.assertIn("return _old_sendto_grave(g,compat_reason)", shim)

    def test_sendto_grave_preserves_normal_and_other_legacy_calls(self):
        shim = self._load_shim()
        self.assertIn("return _old_sendto_grave(g,reason,...)", shim)
        self.assertEqual(1, shim.count("Duel.SendtoGrave=function"))


if __name__ == "__main__":
    unittest.main()
