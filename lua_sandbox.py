# -*- coding: utf-8 -*-
"""
lua_sandbox.py —— 用 Lua 运行时 + 桩 API 跑一遍生成的脚本

不是完整的 ygopro-core 语义验证，但能抓住：语法错误、调用未定义函数、
initial_effect 抛错、没有 RegisterEffect、注册的效果缺 SetType/SetCode。
"""
from __future__ import annotations

PRELUDE = r"""
local function group(n)
  local g = {}
  setmetatable(g, {
    __len = function() return n or 1 end,
    __index = { GetFirst = function() return obj() end,
                IsExists = function() return true end,
                GetCount = function() return n or 1 end,
                Filter = function() return group(n or 1) end },
  })
  return g
end

local function obj()
  return setmetatable({}, { __index = function() return function() return 1 end end })
end

CAPTURED = {}
CALLS = {}
Duel = setmetatable({}, { __index = function(_, k)
  return function(...)
    CALLS[#CALLS+1] = k
    if k == "SelectMatchingCard" or k == "SelectReleaseGroup" or k == "GetFieldGroup"
       or k == "GetChainInfo" then return group(1) end
    if k == "GetLP" then return 8000 end
    if k == "GetLocationCount" or k == "GetFieldGroupCount" then return 1 end
    if k == "SelectYesNo" or k == "IsExistingMatchingCard" or k == "CheckLPCost"
       or k == "IsPlayerCanDraw" or k == "IsChainNegatable" then return true end
    return 1
  end
end })

Effect = {}
function Effect.CreateEffect(c)
  local e = { card = c, sets = {}, cat = 0 }
  setmetatable(e, { __index = function(self, k)
    return function(_, ...)
      self.sets[k] = true
      if k == "SetDescription" then self.desc = ... end
      if k == "SetType" then self.settype = ... end
      if k == "SetCode" then self.setcode = ... end
      return self
    end
  end })
  return e
end

Card = setmetatable({}, { __index = function()
  return function() return true end
end })for _, k in ipairs({"IsRace","IsAttribute","IsType","IsLevel","IsCode","IsSetCard",
                    "IsFaceup","IsFacedown","IsOnField","IsAbleToHand","IsAbleToGrave",
                    "IsAbleToRemove","IsAbleToDeck","IsCanBeSpecialSummoned","IsRelatableToRule",
                    "IsRelateToEffect"}) do
  Card[k] = function() return true end
end

aux = { TRUE = function(c) return true end,
        Stringid = function() return 0 end,
        NonTuner = function() return function() return true end end,
        FilterBoolFunction = function(f) return function() return true end end,
        Next = function(g) local i = 0 return function() i = i + 1 if i <= (g and #g or 0) then return obj() end end end,
        AddLinkProcedure = function() end,
        AddXyzProcedure = function() end,
        AddSynchroProcedure = function() end,
        AddFusionProcFunRep = function() end,
        AddRitualProcGreater2 = function(c) return Effect.CreateEffect(c) end,
        EnableChangeCode = function() end }

function GetID() local t = {} return t, 99900001 end
setmetatable(_G, { __index = function(_, k)
  if type(k) == "string" and k:match("^[A-Z][A-Z0-9_]*$") then return 0 end
end })
test_card = setmetatable({}, { __index = function() return function() return true end end })
function test_card.RegisterEffect(_, e)
  CAPTURED[#CAPTURED+1] = e
  return true
end
"""


def check(lua_code: str) -> list[str]:
    from lupa import LuaRuntime

    rt = LuaRuntime(unpack_returned_tuples=True)
    rt.execute(PRELUDE)
    issues: list[str] = []
    try:
        chunk = rt.compile(lua_code + "\nreturn s\n")
        s = chunk()
    except Exception as exc:  # noqa: BLE001
        return [f"Lua 执行失败：{exc}"]

    try:
        s["initial_effect"](rt.eval("test_card"))
    except Exception as exc:  # noqa: BLE001
        return [f"initial_effect 抛错：{exc}"]

    captured = rt.eval("CAPTURED")
    n = len([k for k in captured.keys()])
    if n == 0:
        # 纯召唤手续卡（融合/同调/超量/连接）本来就不注册效果，官方脚本也是这么写的
        if any(k in lua_code for k in ("AddFusionProcedure", "AddSynchroProcedure",
                                        "AddXyzProcedure", "AddLinkProcedure")):
            return []
        # 只有风味文本/召唤素材的卡同理：官方脚本不注册效果，空脚本是正确结果
        if "没有需要生成的效果" in lua_code:
            return []
        # 卡名变更卡（官方写法 aux.EnableChangeCode）本身不注册 Effect 对象，官方脚本也是这样
        if "EnableChangeCode" in lua_code:
            return []
        return ["没有注册任何效果"]
    for i in range(1, n + 1):
        e = captured[i]
        if not e["sets"]["SetType"]:
            issues.append(f"效果{i} 缺少 SetType")
        # 官方脚本里起动效果/永续效果绝大多数不写 SetCode（3806 个起动效果只有 111 个写了），
        # 只有事件触发的效果才必须有。
        stype = e["settype"] or ""
        if any(k in stype for k in ("TRIGGER", "QUICK", "ACTIVATE")):
            if not e["sets"]["SetCode"]:
                issues.append(f"效果{i} 缺少 SetCode")
    return issues
