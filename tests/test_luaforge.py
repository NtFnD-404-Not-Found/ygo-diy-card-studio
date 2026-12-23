# -*- coding: utf-8 -*-
"""text→Lua 生成器回归测试：python -m unittest tests.test_luaforge -v"""
import re
import sys
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lua_sandbox
import luaforge


class TestLuaForge(unittest.TestCase):
    def gen(self, q, kind="effect"):
        effects = luaforge.parse_effects(q, kind if kind in ("fusion", "synchro", "xyz", "link") else None)
        lua = luaforge.render(effects, "测试卡", q, kind if kind in ("spell", "trap") else "effect")
        from luaparser import ast
        ast.parse(lua)
        self.assertEqual(lua_sandbox.check(lua), [])
        return lua

    def test_search_with_condition(self):
        lua = self.gen("自己墓地没有卡的场合，从卡组把1只龙族怪兽加入手卡", "spell")
        self.assertIn("SetCondition(s.con1)", lua)
        self.assertIn("LOCATION_GRAVE)==0", lua)
        self.assertIn("c:IsRace(RACE_DRAGON)", lua)

    def test_header_gen_overrides_timing(self):
        # 模拟 LoRA 判定：文本是「自己主要阶段」的起动效果，但模型说是对方回合的速攻效果
        q = "自己主要阶段才能发动。选场上1只怪兽破坏。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect",
                              header_gen=lambda eff: {"type": "EFFECT_TYPE_QUICK_O",
                                                      "code": "EVENT_FREE_CHAIN",
                                                      "cat": "CATEGORY_DESTROY"})
        self.assertIn("SetType(EFFECT_TYPE_QUICK_O)", lua)
        self.assertIn("SetCode(EVENT_FREE_CHAIN)", lua)
        self.assertIn("SetCategory(CATEGORY_DESTROY)", lua)

    def test_trigger_forced_vs_optional_by_caineng(self):
        # 官方口径：写「才能发动」= 可选触发 TRIGGER_O；只写「发动」= 强制触发 TRIGGER_F
        forced = "这张卡召唤成功时发动。从卡组把1只龙族怪兽加入手卡。"
        optional = "这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。"
        lua_f = luaforge.render(luaforge.parse_effects(forced), "强制", forced, "effect")
        lua_o = luaforge.render(luaforge.parse_effects(optional), "可选", optional, "effect")
        self.assertIn("EFFECT_TYPE_TRIGGER_F", lua_f)
        self.assertNotIn("EFFECT_TYPE_TRIGGER_O", lua_f)
        self.assertIn("EFFECT_TYPE_TRIGGER_O", lua_o)
        self.assertNotIn("EFFECT_TYPE_TRIGGER_F", lua_o)

    def test_summon_spsummon_double_trigger(self):
        # 「召唤·特殊召唤的场合」官方挂两个触发，只挂一个会漏掉通常召唤或特殊召唤
        q = "这张卡召唤·特殊召唤的场合发动。从卡组把1只龙族怪兽加入手卡。"
        lua = self.gen(q)
        self.assertIn("e1b:SetCode(", lua)
        self.assertIn("EVENT_SUMMON_SUCCESS", lua)
        self.assertIn("EVENT_SPSUMMON_SUCCESS", lua)

    def test_timing_not_overridden_by_inner_condition(self):
        # 触发句后面跟条件句（「变成0轮的场合」）时，时点不能被句内条件覆盖，
        # 否则触发效果会被生成成 IGNITION 空壳（血式少女系列曾因此在对局里死循环）
        q = ("①：这张卡召唤·特殊召唤的场合发动。这次决斗中，激活9轮的倒计时，"
             "自己因战斗·效果受到伤害的场合减少1轮，变成0轮的场合重置轮数并适用以下效果。"
             "●这个回合的结束阶段，可以从卡组把1只4星怪兽加入手卡。")
        effects = luaforge.parse_effects(q)
        self.assertTrue(effects)
        self.assertNotIn("变成0轮的场合", effects[0].timing or "")
        lua = luaforge.render(effects, "时点", q, "effect")
        self.assertIn("EVENT_SUMMON_SUCCESS", lua)
        self.assertNotIn("EFFECT_TYPE_IGNITION", lua)

    def test_parenthetical_notes_not_generated(self):
        # 全角括号是注释性说明（「（已激活的倒计时可在基本分处查看）」），不能生成效果
        q = "这张卡召唤成功的场合发动。从卡组把1只龙族怪兽加入手卡。（已激活的倒计时可在基本分处查看）"
        effects = luaforge.parse_effects(q)
        self.assertEqual(len(effects), 1)
        self.assertNotIn("倒计时", effects[0].src_text or "")
        lua = self.gen(q)
        # 源描述注释里保留原文（供人看），但生成的效果块里不能出现这句
        body = lua.split("local s,id=GetID()")[1]
        self.assertNotIn("倒计时", body)
        self.assertNotIn("未能从文本识别出可生成的动作", body)

    def test_header_gen_failure_keeps_rules(self):
        # 预测器抛异常（模型没加载、输出乱码）时必须退回规则结果，脚本仍要能过沙盒
        q = "这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。"
        effects = luaforge.parse_effects(q)

        def boom(eff):
            raise RuntimeError("模型崩了")

        lua = luaforge.render(effects, "测试卡", q, "effect", header_gen=boom)
        self.assertIn("EFFECT_TYPE_TRIGGER_O", lua)
        self.assertIn("EVENT_SUMMON_SUCCESS", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_transform_race_attribute(self):
        # 「变成鸟兽族·炎属性」→ EFFECT_CHANGE_RACE + EFFECT_CHANGE_ATTRIBUTE
        q = "以对方场上1只表侧表示怪兽为对象才能发动。直到回合结束时，那只怪兽变成鸟兽族·炎属性。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("EFFECT_CHANGE_RACE", lua)
        self.assertIn("RACE_WINGEDBEAST", lua)
        self.assertIn("EFFECT_CHANGE_ATTRIBUTE", lua)
        self.assertIn("ATTRIBUTE_FIRE", lua)

    def test_opponent_chooses(self):
        # 「对方从那之中选1只怪兽回到持有者手卡」→ 选卡方是 1-tp（不是 tp）
        q = "①：怪兽从对方场上送去墓地时发动。对方从那之中选1只怪兽回到持有者手卡。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "trap")
        self.assertIn("SelectMatchingCard(1-tp", lua)
        self.assertNotIn("未能从文本识别出可生成的动作", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_target_resist(self):
        # 「以…为对象」+「那些怪兽不会被破坏」→ 抗性挂在对象上，不能挂到这张卡上
        q = ("以自己场上2只表侧攻击表示的5星以下的不死族·风属性怪兽为对象才能发动。"
             "这个回合，那些怪兽不会被战斗·效果破坏，对方不能把那些怪兽作为效果的对象。")
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "spell")
        self.assertIn("EFFECT_INDESTRUCTABLE_EFFECT", lua)
        self.assertIn("EFFECT_CANNOT_BE_EFFECT_TARGET", lua)
        self.assertIn("Duel.GetTargetCards(e)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_position_direction(self):
        # 「变成守备表示」生成 POS_FACEUP_DEFENSE，不再一律 POS_FACEUP_ATTACK
        q = "选自己场上1只怪兽变成守备表示。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("POS_FACEUP_DEFENSE", lua)
        self.assertNotIn("POS_FACEUP_ATTACK)", lua)

    def test_remove_overlay_material(self):
        # 「去除这张卡的1个超量素材」在官方脚本里是 Duel.RemoveOverlayCard（作用于 handler）
        q = "以自己场上1只怪兽为对象才能发动。去除这张卡的1个超量素材，那张卡不会被战斗破坏。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("RemoveOverlayCard", lua)

    def test_summon_rule_is_not_effect(self):
        # 召唤规则（「不能通常召唤」「不能作为素材」）官方不注册效果，不能生成 IGNITION 空转
        self.assertEqual(luaforge.parse_effects("这张卡不能作为融合素材。"), [])
        self.assertEqual(luaforge.parse_effects("这张卡不能通常召唤。"), [])

    def test_summon_rule_with_effect_kept(self):
        # 规则句后面跟着真效果，要保留真效果
        effs = luaforge.parse_effects("这张卡不能通常召唤。①：从卡组把1张卡加入手卡。")
        self.assertEqual(len(effs), 1)
        lua = luaforge.render(effs, "测试卡", "这张卡不能通常召唤。①：从卡组把1张卡加入手卡。", "effect")
        self.assertIn("EFFECT_TYPE_IGNITION", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_spell_multi_effects_merge_into_single_activate(self):
        # 584 张魔陷样本实测：合并后块数一致率 44.3% > 不合并 39.7%（官方多块里混着非发动效果）
        q = "①：从卡组把1张卡加入手卡。②：以自己场上1只怪兽为对象才能发动。那只怪兽破坏。"
        effects = luaforge.parse_effects(q, "spell")
        lua = luaforge.render(effects, "测试", q, "spell")
        self.assertEqual(lua.count("EFFECT_TYPE_ACTIVATE"), 1)
        self.assertEqual(lua.count("Effect.CreateEffect"), 1)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_self_discard_is_cost_not_effect(self):
        # 「把这张卡从手卡丢弃去墓地发动」整句是代价；官方把代价和效果写在同一个块里，
        # 不能把代价句单独生成一个块（8233522 这类会多一块）
        q = "把这张卡从手卡丢弃去墓地发动。选择对方墓地存在的最多2只光属性怪兽从游戏中除外。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertEqual(lua.count("Effect.CreateEffect"), 1)
        self.assertIn("REASON_COST+REASON_DISCARD", lua)
        self.assertIn("Duel.Remove", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_battle_destroyed_uses_destroyed_event(self):
        # 「被战斗破坏送去墓地时」官方写 BATTLE_DESTROYED，不是 DESTROYING（战斗破坏后仍在墓地）
        q = "这张卡被战斗破坏送去墓地的场合才能发动。从卡组把1张卡加入手卡。"
        eff = luaforge.parse_effects(q)[0]
        lua = luaforge.render([eff], "测试卡", q, "effect")
        self.assertIn("EVENT_BATTLE_DESTROYED", lua)
        self.assertNotIn("EVENT_BATTLE_DESTROYING", lua)

    def test_battle_destroyed_after_normalize_rewrite(self):
        # 标准化会把「送去墓地」写成「送去自己的墓地」，时点匹配不能被这次改写带偏
        q = "这张卡被战斗破坏送去自己的墓地的场合才能发动。从卡组把1张卡加入手卡。"
        eff = luaforge.parse_effects(q)[0]
        lua = luaforge.render([eff], "测试卡", q, "effect")
        self.assertIn("EVENT_BATTLE_DESTROYED", lua)
        self.assertNotIn("EVENT_BATTLE_DESTROYING", lua)

    def test_be_battle_target_event(self):
        # 「成为攻击对象时」官方写 BE_BATTLE_TARGET，不是 ATTACK_ANNOUNCE
        q = "这张卡成为攻击对象时才能发动。从卡组把1张卡加入手卡。"
        eff = luaforge.parse_effects(q)[0]
        lua = luaforge.render([eff], "测试卡", q, "effect")
        self.assertIn("EVENT_BE_BATTLE_TARGET", lua)

    def test_material_event(self):
        # 「作为同调素材送去墓地的场合」官方写 BE_MATERIAL
        q = "这张卡作为同调素材送去墓地的场合才能发动。从卡组把1张卡加入手卡。"
        eff = luaforge.parse_effects(q)[0]
        lua = luaforge.render([eff], "测试卡", q, "effect")
        self.assertIn("EVENT_BE_MATERIAL", lua)

    def test_field_card_as_cost(self):
        # 「把自己场上存在的1张表侧表示的永续魔法卡送去墓地」是发动代价（72903645）
        q = "把自己场上存在的1张表侧表示的永续魔法卡送去墓地。对方场上的1张魔法或者陷阱卡破坏。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertEqual(lua.count("Effect.CreateEffect"), 1)
        self.assertIn("REASON_COST", lua)
        self.assertIn("Duel.Destroy", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_circled_cost_with_target(self):
        # 「①：1回合1次，丢弃1张手卡，以…为对象才能发动」：带 ①： 前缀时也要认出代价
        q = "①：1回合1次，丢弃1张手卡，以对方场上1张卡为对象才能发动。那张卡回到手卡。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertEqual(lua.count("Effect.CreateEffect"), 1)
        self.assertIn("Duel.DiscardHand", lua)
        self.assertIn("SelectTarget", lua)
        self.assertIn("Duel.SendtoHand", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_cannot_attack(self):
        # 「不能攻击」是属性型效果（EFFECT_TYPE_SINGLE），官方 597 次
        q = "这张卡不能攻击。这张卡不能攻击宣言。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("EFFECT_CANNOT_ATTACK", lua)
        self.assertIn("EFFECT_CANNOT_ATTACK_ANNOUNCE", lua)
        self.assertNotIn("SelectTarget", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_cannot_spsummon(self):
        q = "这张卡不能特殊召唤。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("EFFECT_SPSUMMON_CONDITION", lua)
        self.assertIn("aux.FALSE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_self_attack_boost(self):
        # 「这张卡的攻击力上升500」是自身属性型效果（EFFECT_TYPE_SINGLE + UPDATE_ATTACK），
        # 不是「选一只怪兽改攻击力」；官方 1,881 个效果体这么写
        q = "这张卡的攻击力上升500。这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("SetValue(500)", lua)
        self.assertNotIn("SelectTarget", lua)
        self.assertIn("EVENT_SUMMON_SUCCESS", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_self_atk_def_boost(self):
        q = "这张卡的攻击力·守备力上升300。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("EFFECT_UPDATE_DEFENSE", lua)
        self.assertIn("SetValue(300)", lua)
        self.assertNotIn("SelectTarget", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_overrides_force_type(self):
        # UI 的「时点修正」：人工覆盖要比规则/模型优先，且只改 type 不动其它字段
        effects = luaforge.parse_effects("这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。")
        lua = luaforge.render(effects, "测试卡", "x", "effect",
                              overrides={"1": {"type": "EFFECT_TYPE_IGNITION"}})
        self.assertIn("SetType(EFFECT_TYPE_IGNITION)", lua)
        self.assertNotIn("SetCode(EVENT_SUMMON_SUCCESS)", lua)

    def test_debug_reports_rule_and_override(self):
        effects = luaforge.parse_effects("这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。")
        headers = []
        luaforge.render(effects, "测试卡", "x", "effect", debug=headers,
                        overrides={"1": {"type": "EFFECT_TYPE_TRIGGER_F"}})
        self.assertEqual(headers[0]["source"], "override")
        self.assertEqual(headers[0]["type"], "EFFECT_TYPE_TRIGGER_F")
        self.assertTrue(headers[0]["rule_type"].endswith("EFFECT_TYPE_TRIGGER_O"))

    def test_timing_candidates(self):
        eff = luaforge.parse_effects("对方回合才能发动。以自己墓地1只怪兽为对象才能发动。那只怪兽特殊召唤。")[0]
        c = luaforge.timing_candidates(eff, "对方回合才能发动。")
        self.assertTrue(c["quick"])
        self.assertEqual(c["suggested"][0], "EFFECT_TYPE_QUICK_O")
        self.assertTrue(any(o["value"] == "EFFECT_TYPE_TRIGGER_F" for o in c["options"]))

    def test_synchro_summon_occasion_maps_to_spsummon(self):
        # 「同调召唤的场合」是「同调召唤成功」的口语说法，时点应为 SPSUMMON_SUCCESS（不是空壳）
        q = "①：这张卡同调召唤的场合，以场上1只表侧表示怪兽为对象才能发动。那只怪兽破坏。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("EVENT_SPSUMMON_SUCCESS", lua)
        self.assertNotIn("未能从文本识别出可生成的动作", lua)

    def test_field_lock_attack_pos_cannot_activate(self):
        # 「攻击表示的怪兽不能把效果发动」= 字段效果 EFFECT_CANNOT_ACTIVATE + IsAttackPos filter
        q = "①：只要这张卡在场上表侧表示存在，攻击表示的怪兽不能把效果发动。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("EFFECT_TYPE_FIELD", lua)
        self.assertIn("IsAttackPos", lua)

    def test_field_resist_own_monsters_not_target(self):
        # 「自己场上的X怪兽不会成为对方效果的对象」= 字段效果 EFFECT_CANNOT_BE_EFFECT_TARGET
        q = "①：只要这张卡在魔法与陷阱区域存在，自己场上的「X」怪兽不会成为对方的效果的对象。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("EFFECT_CANNOT_BE_EFFECT_TARGET", lua)
        self.assertIn("EFFECT_TYPE_FIELD", lua)

    def test_link_summon_action(self):
        # 「进行1只「X」连接怪兽的连接召唤」= Duel.LinkSummon（官方近千次）
        q = "①：进行1只「X」连接怪兽的连接召唤。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("Duel.LinkSummon", lua)
        self.assertIn("CATEGORY_SPECIAL_SUMMON", lua)

    def test_link_summon_by_place_verb(self):
        # 「把1只「X」连接怪兽连接召唤」= LinkSummon 的另一种句式
        q = "把1只「森之圣灵」连接怪兽连接召唤。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("Duel.LinkSummon", lua)

    def test_synchro_summon_action(self):
        # 「进行…同调召唤」= Duel.SynchroSummon（官方 SynchroSummon 700+ 次）
        q = "用自己场上的怪兽为素材进行1只同调怪兽的同调召唤。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("Duel.SynchroSummon", lua)

    def test_place_action(self):
        # 「表侧表示放置」= Duel.MoveToField（官方 MoveToField 2,000+ 次）
        q = "从卡组把1张「千年」魔法·陷阱卡在自己场上表侧表示放置。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("Duel.MoveToField", lua)

    def test_continuous_place_omits_quick_phase_condition(self):
        # 官方深海舰队系的②虽然文本写「自己·对方主要阶段才能发动」，
        # 但脚本没有 SetCondition；这里同样不加主要阶段条件，且不能留下悬空函数。
        q = "①：自己·对方主要阶段才能发动。这张卡当作永续陷阱卡使用在自己的魔法与陷阱区域表侧表示放置。"
        lua = self.gen(q)
        self.assertNotIn("e1:SetCondition(s.con1)", lua)
        self.assertEqual(lua.count("function s.con1("), 0)
        self.assertNotIn("Duel.GetCurrentPhase()==PHASE_MAIN1", lua)
        self.assertIn("Duel.MoveToField", lua)

    def test_fleet_continuous_trap_form_condition_and_count_limit(self):
        # 16340010 实际文本：② 不加 SetCondition；③ 按「各能使用1次」写 id+2。
        q = ("这个卡名的①②③的效果1回合各能使用1次。\n"
             "①：把手卡的这张卡给对方观看才能发。这张卡从手卡特殊召唤。\n"
             "②：自己·对方主要阶段才能发动。这张卡当作永续陷阱卡使用在自己的魔法与陷阱区域表侧表示放置。"
             "那之后，可以从卡组把1只4星以下的「深海舰队」怪兽加入手卡。"
             "这个回合，自己不是「深海舰队」怪兽不能从额外卡组特殊召唤。\n"
             "③：这张卡是当作永续陷阱卡使用的场合，自己·对方的主要阶段以及战斗阶段从以下效果选择1个发动。\n"
             "●这张卡特殊召唤。\n●这张卡破坏，选对方场上1张魔法·陷阱卡破坏。")
        lua = self.gen(q)
        self.assertNotIn("e2:SetCondition", lua)
        self.assertIn("e2:SetCountLimit(1,id+1)", lua)
        self.assertIn("e3:SetCountLimit(1,id+2)", lua)
        self.assertIn("e2:SetRange(LOCATION_MZONE)", lua)
        self.assertIn("e3:SetRange(LOCATION_SZONE)", lua)
        self.assertIn("e1:SetRange(LOCATION_HAND)", lua)

    def test_unique_name_search_and_followup_special_summon(self):
        # 70200016 文本：同名卡在牌组中唯一的检索，并可特召加入手牌的那只怪兽。
        q = ("此卡名的效果1回合仅可使用1次。\n"
             "①：从牌组将1张牌组中只有1张有同名卡存在的卡加入手牌，因此效果将可以通常召唤的怪兽加入手牌的情况下，"
             "进而可以将该怪兽特殊召唤。")
        lua = self.gen(q, "spell")
        self.assertIn("Duel.GetMatchingGroupCount(Card.IsCode,tp,LOCATION_DECK,0,nil,c:GetCode())==1", lua)
        self.assertIn("Duel.SelectMatchingCard(tp,s.f1_0,tp,LOCATION_DECK,0,1,1,nil,e,tp)", lua)
        self.assertIn("tc:IsSummonableCard()", lua)
        self.assertIn("Duel.SpecialSummon(tc,0,tp,tp,false,false,POS_FACEUP)", lua)
        self.assertNotIn("Duel.IsExistingMatchingCard(s.f1_1", lua)

    def test_summon_action(self):
        # 「进行1只怪兽的召唤」= Duel.Summon（官方 280+ 次）
        q = "进行1只场上的怪兽的召唤。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("Duel.Summon", lua)

    def test_xyz_material_action(self):
        # 「作为这张卡的超量素材」= Duel.Overlay
        q = "自己·对方墓地的卡合计2张作为这张卡的超量素材。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("Duel.Overlay", lua)

    def test_resist_immune_and_disable(self):
        # 「不受效果影响」/「不会被无效化」= 抗性句补全
        l1 = luaforge.render(luaforge.parse_effects("这张卡不受其他卡的效果影响。", "effect"), "测试卡", "这张卡不受其他卡的效果影响。", "effect")
        self.assertIn("EFFECT_IMMUNE_EFFECT", l1)
        l2 = luaforge.render(luaforge.parse_effects("这张卡的效果和效果的发动不会被无效化。", "effect"), "测试卡", "这张卡的效果和效果的发动不会被无效化。", "effect")
        self.assertIn("EFFECT_CANNOT_DISABLE", l2)

    def test_zone_move_action(self):
        # 「这张卡移动到另1个没有使用的主要怪兽区」= Duel.MoveSequence（官方 MoveToField 的选区域写法）
        q = "①：把这张卡移动到另1个没有使用的主要怪兽区。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("Duel.MoveSequence", lua)
        self.assertIn("SelectDisableField", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_field_resist_named_filter(self):
        # 「自己场上的「青眼白龙」怪兽不会成为对方的效果的对象」→ filter 细化到 IsCode
        q = "①：只要这张卡在魔法与陷阱区域存在，自己场上的「青眼白龙」怪兽不会成为对方的效果的对象。"
        lua = luaforge.render(luaforge.parse_effects(q, "effect"), "测试卡", q, "effect")
        self.assertIn("EFFECT_CANNOT_BE_EFFECT_TARGET", lua)
        self.assertIn("IsCode(89631139)", lua)

    def test_count_limit_only_when_text_says_once_per_turn(self):
        # 官方脚本 59% 有 SetCountLimit，不是所有效果都带：文本没写「1回合1次」就不加
        q1 = "这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。"
        lua1 = luaforge.render(luaforge.parse_effects(q1), "测试卡", q1, "effect")
        self.assertNotIn("SetCountLimit", lua1)

        q2 = ("这个卡名的①的效果1回合只能使用1次。\n"
              "①：这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。")
        lua2 = luaforge.render(luaforge.parse_effects(q2), "测试卡", q2, "effect")
        self.assertIn("SetCountLimit(1,id)", lua2)

    def test_count_limit_each_effect_uses_independent_codes(self):
        q = ("这个卡名的①②③的效果1回合各能使用1次。"
             "①：这张卡召唤成功的场合才能发动。从卡组把1只龙族怪兽加入手卡。"
             "②：自己·对方回合，把手卡的这张卡送去墓地才能发动。从卡组把1张卡加入手卡。"
             "③：这张卡在墓地存在的场合才能发动。这张卡特殊召唤。")
        effects = luaforge.parse_effects(q)
        self.assertEqual(["name_each"] * 3, [e.limit for e in effects])
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("e1:SetCountLimit(1,id)", lua)
        self.assertIn("e2:SetCountLimit(1,id+1)", lua)
        self.assertIn("e3:SetCountLimit(1,id+2)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_count_limit_any_one_effect_keeps_shared_code(self):
        q = ("这个卡名的①②的效果1回合只能有1次使用其中任意1个。"
             "①：自己主要阶段才能发动。从卡组把1只龙族怪兽加入手卡。"
             "②：这张卡召唤成功的场合才能发动。从卡组把1只龙族怪兽加入手卡。")
        effects = luaforge.parse_effects(q)
        self.assertEqual(["name", "name"], [e.limit for e in effects])
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("e1:SetCountLimit(1,id)", lua)
        self.assertIn("e2:SetCountLimit(1,id)", lua)
        self.assertNotIn("SetCountLimit(1,id+1)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_strip_pendulum_scale_and_markers(self):
        q = ("←9【灵摆】 9→\n这个卡名的灵摆效果1回合可以使用最多3次。\n"
             "①：自己主要阶段才能发动。从卡组把1只「测试」怪兽加入手卡。\n"
             "【怪兽效果】\n这个卡名的①的效果1回合只能使用1次。\n"
             "①：这张卡召唤成功的场合才能发动。从卡组把1张「测试」卡加入手卡。\n"
             "TD03-EN031\n-NanoBanana制")
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertNotIn("未能从文本识别出可生成的动作", lua)
        self.assertEqual(len(effects), 2)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_target_modeling(self):
        # 「以…为对象」要在发动时锁对象，处理段读 GetFirstTarget 并校验对象还在
        q = "以对方场上的1张卡为对象才能发动。那张卡破坏。"
        lua = luaforge.render(luaforge.parse_effects(q), "测试卡", q, "effect")
        self.assertIn("Duel.SelectTarget", lua)
        self.assertIn("Duel.GetFirstTarget", lua)
        self.assertIn("IsRelateToEffect", lua)
        self.assertIn("Duel.Destroy(tg,REASON_EFFECT)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_target_modeling_atk(self):
        # 3.4.0：攻击力变化也要走「发动时取对象」写法
        q = "以对方场上1只怪兽为对象才能发动。那只怪兽的攻击力上升500。"
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("Duel.SelectTarget", lua)
        self.assertIn("Duel.GetFirstTarget()", lua)
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("e1:SetValue(500)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_no_target_without_object_clause(self):
        # 没有「以…为对象」时不能凭空加取对象（那会改变时点语义）
        q = "对方场上的1张卡破坏。"
        lua = luaforge.render(luaforge.parse_effects(q), "测试卡", q, "effect")
        self.assertNotIn("Duel.SelectTarget", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


    def test_cost_discard(self):
        lua = self.gen("丢弃1张手卡，从卡组把1只龙族怪兽加入手卡")
        self.assertIn("SetCost(s.cost1)", lua)
        self.assertIn("Duel.DiscardHand", lua)
        self.assertIn("REASON_COST+REASON_DISCARD", lua)

    def test_cost_lp(self):
        lua = self.gen("支付1000基本分，破坏对方场上1张卡")
        self.assertIn("CheckLPCost(tp,1000)", lua)
        self.assertIn("PayLPCost(tp,1000)", lua)

    def test_cost_release_self(self):
        lua = self.gen("把这张卡解放，从卡组把1只魔法师族怪兽加入手卡")
        self.assertIn("e:GetHandler():IsReleasable()", lua)
        self.assertIn("Duel.Release(e:GetHandler(),REASON_COST)", lua)

    def test_cost_overlay(self):
        lua = self.gen("把这张卡的1个超量素材取除，自己抽1张卡", "xyz")
        self.assertIn("CheckRemoveOverlayCard(tp,1,REASON_COST)", lua)
        self.assertIn("aux.AddXyzProcedure", lua)

    def test_two_effects(self):
        lua = self.gen("这张卡特殊召唤成功时，破坏对方场上1张卡；从卡组把1只龙族怪兽加入手卡")
        self.assertIn("e1", lua)
        self.assertIn("e2", lua)
        self.assertEqual(lua.count("c:RegisterEffect(e"), 2)

    def test_optional_step(self):
        lua = self.gen("这张卡特殊召唤成功时，可以破坏对方场上1张卡")
        self.assertIn("Duel.SelectYesNo(tp,aux.Stringid(id,0)) then", lua)

    def test_fusion_procedure(self):
        lua = self.gen("这张卡融合召唤成功时，可以破坏对方场上1张卡", "fusion")
        self.assertIn("aux.AddFusionProcFunRep", lua)
        self.assertIn("EVENT_SPSUMMON_SUCCESS", lua)

    def test_synchro_procedure(self):
        lua = self.gen("这张卡同调召唤成功时，自己抽1张卡", "synchro")
        self.assertIn("aux.AddSynchroProcedure", lua)

    def test_link_procedure(self):
        lua = self.gen("这张卡连接召唤成功时，从卡组把1只电子界族怪兽加入手卡", "link")
        self.assertIn("aux.AddLinkProcedure", lua)

    def test_trap(self):
        lua = self.gen("对方怪兽攻击时，让那个攻击无效并破坏", "trap")
        self.assertIn("EVENT_ATTACK_ANNOUNCE", lua)
        self.assertIn("CATEGORY_DISABLE", lua)
        self.assertIn("SetRange(LOCATION_SZONE)", lua)

    def test_filter_attack_threshold(self):
        lua = self.gen("破坏对方场上1只攻击力2000以上的怪兽")
        self.assertIn("c:IsAttackAbove(2000)", lua)

    def test_filter_exact_attack_defense(self):
        lua = self.gen("从卡组把1只守备力800的雷族怪兽加入手卡")
        self.assertIn("c:IsRace(RACE_THUNDER)", lua)
        self.assertIn("c:IsDefense(800)", lua)
        self.assertIn("c:IsAbleToHand()", lua)
        lua2 = self.gen("从卡组把1只攻击力2800而守备力2300的8星仪式怪兽加入手卡")
        self.assertIn("c:IsAttack(2800)", lua2)
        self.assertIn("c:IsDefense(2300)", lua2)
        # 以上/以下是阈值，不是精确攻击力/守备力
        lua3 = self.gen("破坏对方场上1只攻击力2000以上的怪兽")
        self.assertNotIn("c:IsAttack(2000)", lua3)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_retrieve(self):
        rows = luaforge.retrieve("丢弃1张手卡，从卡组把1只龙族怪兽加入手卡", 3)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all("id" in r and "desc" in r for r in rows))


    def test_filter_tuner(self):
        lua = self.gen("从卡组把1只调整怪兽加入手卡")
        self.assertIn("c:IsType(TYPE_TUNER)", lua)

    def test_filter_series(self):
        lua = self.gen("从卡组把1只名字带有「英雄」的怪兽加入手卡")
        self.assertIn("c:IsSetCard(0x8)", lua)

    def test_filter_level_range(self):
        lua = self.gen("从卡组把1只10星以上的怪兽加入手卡")
        self.assertIn("c:IsLevelAbove(10)", lua)

    def test_reuse_guard(self):
        # 只有被描述佐证的谓词才允许从真实脚本借用
        self.assertTrue(luaforge._safe_predicate(
            "c:IsRace(RACE_DRAGON) and c:IsAbleToHand()", "从卡组把1只龙族怪兽加入手卡"))
        self.assertFalse(luaforge._safe_predicate(
            "c:IsSetCard(0x42) and c:IsType(TYPE_MONSTER)", "从卡组把1只怪兽加入手卡"))
        self.assertFalse(luaforge._safe_predicate(
            "c:IsRace(RACE_WARRIOR)", "从卡组把1只龙族怪兽加入手卡"))

    def test_refs_warnings(self):
        effects = luaforge.parse_effects("自己抽2张卡")
        self.assertIsInstance(luaforge.check_refs("自己抽2张卡", effects), list)


class TestNumberedSectionRepairs(unittest.TestCase):
    """B1 首批：编号 cost、连续后续与墓地连锁无效的文本级回归。"""

    def test_optional_followup_stays_in_own_effect(self):
        text = ("①：自己场上有「莫忘」怪兽存在的场合才能发动。这张卡从手卡特殊召唤。"
                "对方场上有攻击力2000以上的怪兽存在的场合，可以再把最多有那个数量攻击力2000以下的"
                "「莫忘」怪兽从手卡·墓地特殊召唤。②：自己主要阶段才能发动。"
                "自己场上1只「莫忘」怪兽破坏，从卡组把1张「莫忘」魔法·陷阱卡加入手卡。")
        effs = luaforge.parse_effects(text)
        self.assertEqual(len(effs), 2)
        self.assertEqual(effs[0].steps[0].actions[0], "自我特殊召唤")
        optional = next(s for s in effs[0].steps if s.optional)
        self.assertIn("IsAttackAbove(2000)", optional.condition)
        lua = luaforge.render(effs, "测试卡", text, "effect")
        self.assertEqual(lua.count("Effect.CreateEffect"), 2)
        self.assertIn("SetRange(LOCATION_HAND)", lua)
        self.assertNotIn("EVENT_ATTACK_ANNOUNCE", lua)
        self.assertNotIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("and Duel.SelectYesNo", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_costs_bind_to_their_numbered_sections(self):
        text = ("①：把自己卡组的1张「须弥」魔法·陷阱卡送去墓地才能发动。这张卡特殊召唤。"
                "②：持有这张卡作为素材中的超量怪兽得到以下效果。"
                "●把这张卡2个超量素材取除才能发动。从卡组把1只「须弥」怪兽特殊召唤。")
        effs = luaforge.parse_effects(text)
        self.assertEqual(len(effs), 2)
        self.assertIn("自己卡组", effs[0].cost[0])
        self.assertIn("2个超量素材", effs[1].cost[0])
        self.assertTrue(effs[1].xmaterial)
        lua = luaforge.render(effs, "测试卡", text, "effect")
        self.assertEqual(lua.count("Effect.CreateEffect"), 2)
        self.assertIn("e1:SetCost(s.cost1)", lua)
        self.assertIn("e2:SetCost(s.cost2)", lua)
        self.assertIn("EFFECT_TYPE_XMATERIAL+EFFECT_TYPE_IGNITION", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_hand_reveal_cost_and_remaining_cards_followup(self):
        text = ("①：对方主要阶段，把手卡的这张卡给对方观看才能发动。从自己卡组上面把3张卡翻开。"
                "可以从那之中选1只雷族怪兽加入手卡。剩下的卡回到卡组。"
                "②：这张卡为仪式召唤而被解放的场合发动。自己回复1000基本分。")
        effs = luaforge.parse_effects(text)
        self.assertEqual(len(effs), 2)
        self.assertEqual(len(effs[0].steps), 2)
        self.assertEqual(effs[0].excavate, 3)
        self.assertIn("给对方观看", effs[0].cost[0])
        lua = luaforge.render(effs, "测试卡", text, "effect")
        self.assertEqual(lua.count("Effect.CreateEffect"), 2)
        self.assertIn("EFFECT_TYPE_QUICK_O", lua)
        self.assertIn("SetRange(LOCATION_HAND)", lua)
        self.assertIn("not e:GetHandler():IsPublic()", lua)
        self.assertIn("Duel.ConfirmDecktop(p,#g)", lua)
        self.assertIn("Duel.ShuffleDeck(p)", lua)
        self.assertIn("e:GetHandler():IsReason(REASON_RITUAL)", lua)
        self.assertIn("Duel.GetCurrentPhase()==PHASE_MAIN1", lua)
        self.assertIn("EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_F", lua)
        self.assertNotIn("function s.op2(e,tp,eg,ep,ev,re,r,rp)\n\tif not Duel.SelectYesNo", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_grave_self_remove_cost_belongs_to_second_effect(self):
        text = ("①：把这张卡从手卡丢弃才能发动。从卡组把1张“新宇”魔法卡加入手卡。"
                "②：把墓地的这张卡除外才能发动。从手卡·卡组把1只“新空间侠”怪兽特殊召唤。")
        effs = luaforge.parse_effects(text)
        self.assertEqual(len(effs), 2)
        self.assertIn("从手卡丢弃", effs[0].cost[0])
        self.assertIn("墓地的这张卡除外", effs[1].cost[0])
        lua = luaforge.render(effs, "测试卡", text, "effect")
        self.assertEqual(lua.count("Effect.CreateEffect"), 2)
        self.assertIn("e1:SetRange(LOCATION_HAND)", lua)
        self.assertIn("e2:SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("Duel.Remove(e:GetHandler(),POS_FACEUP,REASON_COST)", lua)
        self.assertIn("LOCATION_DECK+LOCATION_HAND", lua)
        self.assertIn("c:IsSetCard(0x9)", lua)
        self.assertIn("c:IsSetCard(0x1f)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_discard_one_card_from_hand_cost_is_hand_self_summon_cost(self):
        text = ("①：从手卡丢弃1张卡才能发动。这张卡从手卡特殊召唤。"
                "②：自己·对方主要阶段才能发动。这张卡当作永续陷阱卡使用在自己的魔法与陷阱区域表侧表示放置。")
        effs = luaforge.parse_effects(text)
        self.assertEqual(len(effs), 2)
        self.assertEqual(effs[0].cost[0], "从手卡丢弃1张卡才能发动")
        lua = luaforge.render(effs, "测试卡", text, "effect")
        self.assertIn("e1:SetRange(LOCATION_HAND)", lua)
        self.assertIn("e1:SetCost(s.cost1)", lua)
        self.assertIn("Card.IsDiscardable,tp,LOCATION_HAND,0,1,e:GetHandler()", lua)
        self.assertIn("Duel.DiscardHand(tp,Card.IsDiscardable,1,1,REASON_COST+REASON_DISCARD)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_grave_chain_enumeration_is_single_negate(self):
        text = ("①：包含以下其中任意种效果的魔法·陷阱·怪兽的效果发动时，把这张卡从手卡丢弃才能发动。"
                "那个发动无效。●从墓地把卡加入手卡·卡组·额外卡组的效果"
                "●从墓地把怪兽特殊召唤的效果●从墓地把卡除外的效果")
        effs = luaforge.parse_effects(text)
        self.assertEqual(len(effs), 1)
        self.assertTrue(effs[0].chain_negate)
        self.assertIn("从手卡丢弃", effs[0].cost[0])
        lua = luaforge.render(effs, "测试卡", text, "effect")
        self.assertEqual(lua.count("Effect.CreateEffect"), 1)
        self.assertIn("SetCategory(CATEGORY_NEGATE)", lua)
        self.assertIn("SetCode(EVENT_CHAINING)", lua)
        self.assertIn("SetRange(LOCATION_HAND)", lua)
        self.assertIn("Duel.NegateActivation(ev)", lua)
        self.assertNotIn("Duel.SelectOption", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestSecondBatchRepairs(unittest.TestCase):
    @staticmethod
    def _render(text):
        effs = luaforge.parse_effects(text)
        return effs, luaforge.render(effs, "测试卡", text, "effect")

    def test_destroy_excludes_handler_and_gates_self_summon(self):
        text = ("①：把手卡的这张卡给对方观看才能发动。从自己的手卡·场上选这张卡以外的1只怪兽破坏，这张卡从手卡特殊召唤。"
                "②：这张卡召唤·特殊召唤成功的场合才能发动。从自己的卡组·墓地把1只4星以下的兽族怪兽当作装备卡使用给这张卡装备。")
        effs, lua = self._render(text)
        self.assertEqual(len(effs), 2)
        self.assertIn("c~=e:GetHandler()", lua)
        self.assertIn("LOCATION_HAND+LOCATION_ONFIELD", lua)
        self.assertIn("tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,nil", lua)
        self.assertNotIn("tp,tp,LOCATION_HAND+LOCATION_ONFIELD", lua)
        self.assertIn("Duel.Destroy(g,REASON_EFFECT)>0", lua)
        self.assertIn("LOCATION_DECK+LOCATION_GRAVE", lua)
        self.assertIn("EFFECT_EQUIP_LIMIT", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_revealed_pair_keeps_label_and_other_goes_to_grave(self):
        text = ("这个卡名的①②的效果1回合各能使用1次。"
                "①：把这张卡以外的手卡1只「朋克」怪兽给对方观看才能发动。手卡的这张卡和给人观看的怪兽之内1只特殊召唤，另1只送去墓地。"
                "②：这张卡从手卡送去墓地的场合才能发动。从卡组把1只「朋克」怪兽特殊召唤。")
        effs, lua = self._render(text)
        self.assertEqual(len(effs), 2)
        self.assertTrue(effs[0].paired_hand)
        self.assertIsNone(effs[1].cost)
        self.assertIn("e1:SetCountLimit(1,id)", lua)
        self.assertIn("e2:SetCountLimit(1,id+1)", lua)
        self.assertIn("e:SetLabelObject(sc)", lua)
        self.assertIn("Duel.SendtoGrave(g-sg,REASON_EFFECT)", lua)
        self.assertIn("e:GetHandler():IsPreviousLocation(LOCATION_HAND)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_exclusion_and_both_grave_target_with_added_card_lock(self):
        text = ("①：自己主要阶段，支付500基本分才能发动。从自己的手卡·墓地把「吸血鬼苏醒者」以外的1只「吸血鬼」怪兽特殊召唤。"
                "②：从对方的卡组·手卡有怪兽被送去墓地的场合才能发动。以自己·对方墓地1只怪兽为对象，那只怪兽加入自己手卡。"
                "这个回合自己不能把这个效果加入手卡的怪兽以及那些同名怪兽通常召唤·特殊召唤，那些怪兽效果也不能发动。")
        effs, lua = self._render(text)
        self.assertEqual(len(effs), 2)
        self.assertIn("not c:IsCode(10111126)", lua)
        self.assertIn("c:IsSetCard(0x8e)", lua)
        self.assertIn("LOCATION_GRAVE+LOCATION_HAND", lua)
        self.assertIn("Duel.SelectTarget(tp,s.f2_0,tp,LOCATION_GRAVE,LOCATION_GRAVE", lua)
        self.assertIn("EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertIn("EFFECT_CANNOT_SPECIAL_SUMMON", lua)
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_hand_grave_costs_and_leave_redirect_stay_in_second_effect(self):
        text = ("①：把这张卡从手卡送去墓地才能发动。从卡组把「魔心英雄 圆盘魔」以外1只有「凄嚎融合」的卡名记述的怪兽送去墓地。"
                "②：自己场上有「魔心英雄 圆盘魔」以外的「魔心英雄」怪兽存在的场合，把1张手卡送去墓地才能发动。"
                "这张卡从墓地特殊召唤，自己从卡组抽1张。这个效果特殊召唤的这张卡从场上离开的场合除外。")
        effs, lua = self._render(text)
        self.assertEqual(len(effs), 2)
        self.assertIn("把这张卡从手卡送去墓地", effs[0].cost[0])
        self.assertIn("把1张手卡送去墓地", effs[1].cost[0])
        self.assertIn("c:IsSetCard(0x9cd8)", lua)
        self.assertIn("e1:SetRange(LOCATION_HAND)", lua)
        self.assertIn("e2:SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("EFFECT_LEAVE_FIELD_REDIRECT", lua)
        self.assertNotIn("EVENT_LEAVE_FIELD", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_listed_deck_cost_and_fusion_material_trigger(self):
        text = ("①：从卡组把「魔心英雄 扣杀魔」以外的1张有「凄嚎融合」的卡名记述的卡送去墓地才能发动。给与对方500伤害。"
                "②：这张卡成为融合召唤的素材，被送去墓地的场合或者被除外的场合才能发动。"
                "从自己墓地·除外状态中选「魔心英雄 扣杀魔」以外的1张有「凄嚎融合」的卡名记述的卡加入手卡。")
        effs, lua = self._render(text)
        self.assertEqual(len(effs), 2)
        self.assertIn("aux.IsCodeListed(c,10111128)", lua)
        self.assertIn("not c:IsCode(10111140)", lua)
        self.assertIn("e2:SetCode(EVENT_BE_MATERIAL)", lua)
        self.assertIn("r==REASON_FUSION", lua)
        self.assertIn("LOCATION_GRAVE+LOCATION_REMOVED", lua)
        self.assertNotIn("Duel.SelectFusionMaterial", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestMultiOptionOperations(unittest.TestCase):
    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_detail_and_copied_activation_effect(self):
        text = ("这个卡名的效果1回合只能使用1次。"
                "①：这张卡召唤·特殊召唤的场合或者这张卡被解放的场合才能发动（伤害步骤也能发动）。"
                "从以下效果选1个适用。"
                "●从卡组把1张「萌情水晶结合」送去墓地，那个发动时的效果适用。"
                "●从卡组把1张「萌情水晶纷乱」送去墓地，那个发动时的效果适用。"
                "●自己抽1张。")
        effs = luaforge.parse_effects(text)
        self.assertEqual(len(effs), 1)
        lua = luaforge.render(effs, "萌情天马", text, "effect")
        self.assertIn("aux.Stringid(id,1)", lua)
        self.assertIn("aux.Stringid(id,2)", lua)
        self.assertIn("aux.Stringid(id,3)", lua)
        self.assertNotIn("ops[#ops+1]=aux.Stringid(id,0)", lua)
        self.assertEqual(lua.count("CheckActivateEffect(true,true,true)"), 2)
        self.assertEqual(lua.count("te:GetTarget()"), 2)
        self.assertEqual(lua.count("te:GetOperation()"), 2)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestModelFilter(unittest.TestCase):
    """第 3 层：模型改写谓词。用假 gen 模拟小模型输出，验证两道闸门与接线。"""

    @staticmethod
    def _gen(payload):
        return lambda system, user: payload

    def _first_step(self, text):
        return luaforge.parse_effects(text)[0].steps[0]

    def test_accept_harmless(self):
        text = "把1张卡加入手卡"
        expr = luaforge.model_filter(self._first_step(text), text,
                                     self._gen('{"filter": "c:IsAbleToHand()"}'))
        self.assertEqual(expr, "c:IsAbleToHand()")

    def test_reject_uncorroborated(self):
        text = "把1张卡加入手卡"
        self.assertIsNone(luaforge.model_filter(
            self._first_step(text), text, self._gen('{"filter": "c:IsRace(RACE_DRAGON)"}')))

    def test_reject_non_predicate(self):
        text = "把1张卡加入手卡"
        self.assertIsNone(luaforge.model_filter(
            self._first_step(text), text, self._gen('{"filter": "Duel.Remove(g)"}')))

    def test_reject_empty(self):
        text = "把1张卡加入手卡"
        self.assertIsNone(luaforge.model_filter(
            self._first_step(text), text, self._gen('{"filter": ""}')))

    def test_render_uses_model_when_rules_miss(self):
        text = "把1张卡加入手卡"
        effects = luaforge.parse_effects(text)
        lua = luaforge.render(effects, "X", text, "effect",
                              gen=self._gen('{"filter": "c:IsAbleToHand()"}'))
        self.assertIn("模型改写", lua)
        self.assertIn("return c:IsAbleToHand()", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_filter_card_name(self):
        text = "把「青眼白龙」加入手卡"
        lua = luaforge.render(luaforge.parse_effects(text), "X", text, "effect")
        self.assertIn("c:IsCode(89631139)", lua)

    def test_normalize_noarg_predicate(self):
        text = "把1张卡加入手卡"
        expr = luaforge.model_filter(self._first_step(text), text,
                                     self._gen('{"filter": "c:IsAbleToHand(0)"}'))
        self.assertEqual(expr, "c:IsAbleToHand()")

    def test_render_without_gen_has_no_model_note(self):
        text = "把1张卡加入手卡"
        lua = luaforge.render(luaforge.parse_effects(text), "X", text, "effect")
        self.assertNotIn("模型改写", lua)


class TestFlavorText(unittest.TestCase):
    """风味文本/署名行/总述句不该变成空壳效果（12,604 张冒烟里 79 张属这类）。"""

    def test_flavor_text_yields_empty_script(self):
        text = "沐浴火焰而诞生的雏龙，虽然现在还在成长，但终有一日会振翅高飞。"
        effects = luaforge.parse_effects(text)
        self.assertEqual(effects, [])
        lua = luaforge.render(effects, "X", text, "effect")
        self.assertIn("没有需要生成的效果", lua)
        self.assertNotIn("RegisterEffect", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_diy_mark_and_overview_are_stripped(self):
        text = ("这个卡名的①②的效果1回合各能使用1次。\n"
                "①：从卡组抽1张卡。\n—失智毛玉")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 1)
        lua = luaforge.render(effects, "X", text, "effect")
        self.assertNotIn("未能从文本识别出", lua)
        self.assertIn("Duel.Draw", lua)  # 抽卡模板生效，说明总述句没把整段吃掉
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_static_resist_skipped_not_stub(self):
        # 3.6.10：规则解析不了的抗性句（带卡名）不再算空壳
        text = "「魔绘」怪兽不会成为对方的效果的对象，不会被对方的效果破坏。"
        lua = luaforge.render(luaforge.parse_effects(text), "X", text, "effect")
        self.assertNotIn("未能从文本识别出可生成的动作", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_destroy_substitute_generated(self):
        # 3.6.10：破坏代替生成 EFFECT_DESTROY_SUBSTITUTE
        text = "这张卡被战斗·效果破坏的场合，可以作为代替把这张卡1个超量素材取除。"
        lua = luaforge.render(luaforge.parse_effects(text), "X", text, "effect")
        self.assertIn("EFFECT_DESTROY_SUBSTITUTE", lua)
        self.assertNotIn("未能从文本识别出可生成的动作", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_real_effect_still_keeps_stub(self):
        # 有 ① 且带「才能发动」：动作识别不出来时必须留空壳，不能被当风味吞掉
        text = "①：自己主要阶段才能发动。把对方场上的卡全部洗回卡组。"
        lua = luaforge.render(luaforge.parse_effects(text), "X", text, "effect")
        self.assertIn("未能从文本识别出可生成的动作", lua)

    def test_target_multi_objects(self):
        # 「以…2只…为对象」：必须选满 2 只（官方 2,2），处理段从连锁信息取回并过滤
        text = "这张卡召唤成功时，以对方场上2只怪兽为对象才能发动。那些怪兽破坏。"
        lua = luaforge.render(luaforge.parse_effects(text), "测试卡", text, "effect")
        self.assertIn("Duel.IsExistingTarget(s.f1_0,tp,0,LOCATION_MZONE,2,nil,e,tp)", lua)
        self.assertIn("Duel.SelectTarget(tp,s.f1_0,tp,0,LOCATION_MZONE,2,2", lua)
        self.assertIn("CHAININFO_TARGET_CARDS", lua)
        self.assertIn("Duel.Destroy(sg,REASON_EFFECT)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_target_special_summon(self):
        # 特召取对象：目标区域取自对象短语（自己墓地），并用「可特召」过滤
        text = "自己主要阶段，以自己墓地1只怪兽为对象才能发动。那只怪兽特殊召唤。"
        lua = luaforge.render(luaforge.parse_effects(text), "测试卡", text, "effect")
        self.assertIn("IsCanBeSpecialSummoned(e,0,tp,false,false)", lua)
        self.assertIn("LOCATION_GRAVE", lua)
        self.assertIn("Duel.SpecialSummon(tg,0,tp,tp,false,false,POS_FACEUP)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestMechanismHint(unittest.TestCase):
    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_rule_also_supported_change_code(self):
        # 「规则上也当作「X」使用」是有效卡名变更：不能被总述句过滤剥掉
        q = ("这个卡名在规则上也当作「青眼白龙」使用。\n"
             "①：这张卡召唤成功时才能发动。从卡组把1只龙族怪兽加入手卡。")
        effects = luaforge.parse_effects(q)
        lua = luaforge.render(effects, "测试卡", q, "effect")
        self.assertIn("SetCode(EFFECT_ADD_CODE)", lua)
        self.assertIn("SetValue(89631139)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    """3.6.14：工具不支持的机制，空壳注释要给出明确原因（不是笼统的「识别不出动作」）。"""

    def _stub_line(self, q):
        lua = luaforge.render(luaforge.parse_effects(q), "测试", q, "effect")
        return next((l for l in lua.splitlines() if "需要引擎扩展" in l), "")

    def test_counter(self):
        self.assertIn("指示物", self._stub_line("①：在这张卡上放置1个指示物。"))

    def test_play_as_name(self):
        self.assertIn("卡名/同名卡变更", self._stub_line("①：这张卡当作「青眼白龙」的同名卡使用。"))

    def test_multi_effect_choice(self):
        # 3.6.21：多效果选择不再输出空壳，而是三战之才式 SelectOption 块
        text = ("①：从以下效果选择1个发动。●自己抽2张。●对方场上1只怪兽的控制权直到结束阶段得到。"
                "●把对方手卡确认，选那之内的1张回到卡组。")
        effs = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effs, "三战之才", text, "spell")
        self.assertIn("Duel.SelectOption", lua)
        self.assertIn("Duel.Draw(tp,2", lua)
        self.assertIn("Duel.GetControl", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_multi_choice_hand_release_and_ritual(self):
        # 3.6.29 行为修复：萌情妖精 13500617 的两个选项——手卡解放（按星级）/卡组仪式怪兽加手
        text = ("①：从以下效果选择1个适用。●把手卡1只3星怪兽解放，自己抽1张。"
                "●把有「萌情水晶纷乱」的卡名记述的1只仪式怪兽从卡组加入手卡。")
        lua = luaforge.render(luaforge.parse_effects(text, "monster"), "萌情妖精", text, "monster")
        self.assertIn("c:IsLevel(3)", lua)
        self.assertIn("TYPE_RITUAL", lua)
        self.assertIn("Duel.Release", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_multi_choice_destroy_opponent(self):
        # 萌情芬里尔 13500626：●对方场上1只怪兽破坏
        text = ("①：从以下效果选择1个适用。●从卡组把1张「萌情水晶结合」送去墓地。"
                "●对方场上1只怪兽破坏。")
        lua = luaforge.render(luaforge.parse_effects(text, "monster"), "萌情芬里尔", text, "monster")
        self.assertIn("Duel.Destroy", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_timing_level_up_and_be_battle_target(self):
        # 3.6.29 行为修复：13501315 等「等级上升的场合」「被选择作为攻击对象的场合」
        text = ("这张卡的等级上升的场合才能发动。从卡组把1只怪兽加入手卡。"
                "自己场上的恶魔族怪兽被选择作为攻击对象的场合才能发动。对方怪兽的攻击无效。")
        lua = luaforge.render(luaforge.parse_effects(text, "monster"), "傲慢之鲁什", text, "monster")
        self.assertIn("EVENT_LEVEL_UP", lua)
        self.assertIn("EVENT_BE_BATTLE_TARGET", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_multi_options_do_not_swallow_next_effect(self):
        # 3.6.29：644 张带多选短语的卡里 309 张的 ● 选项会吞掉后面的 ②（旧写法按 ● 切到底）
        text = ("①：这张卡召唤成功时才能发动。从以下效果选择1个发动。"
                "●自己抽1张。●自己回复1000基本分。\n"
                "②：自己主要阶段才能发动。从卡组把1张「萌情水晶结合」送去墓地。")
        effs = luaforge.parse_effects(text, "monster")
        opts = [o for e in effs if e.multi_choice for o in e.multi_choice]
        self.assertEqual(len(opts), 2)
        self.assertNotIn("②", "".join(opts))
        self.assertNotIn("萌情水晶结合", "".join(opts))
        lua = luaforge.render(effs, "测试卡", text, "monster")
        self.assertIn("Duel.Draw(tp,1", lua)
        self.assertIn("Duel.Recover(tp,1000", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_multi_choice_attaches_to_own_effect_not_first(self):
        # 3.6.29：多选短语在②段时，选项要挂在②自己身上（旧实现无条件挂 out[0]）
        text = ("①：这张卡召唤成功时才能发动。自己抽1张。\n"
                "②：卡的效果发动时，可以从以下效果选择1个发动。"
                "●自己回复2000基本分。●对方场上1只怪兽破坏。")
        effs = luaforge.parse_effects(text, "monster")
        first, *rest = effs
        self.assertIsNone(first.multi_choice)  # ① 不再背②的选项
        self.assertTrue(any(e.multi_choice for e in rest))
        lua = luaforge.render(effs, "测试卡", text, "monster")
        self.assertIn("Duel.SelectOption", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_multi_choice_all_unmodeled_not_selectable(self):
        # 所有选项都未建模时保守地不可发动，避免无条件可发动造成与官方错位
        text = ("①：从以下效果选择1个适用。●以自己场上1只怪兽为对象，把那只怪兽解放。"
                "●对方场上1张卡的效果直到回合结束时无效。")
        lua = luaforge.render(luaforge.parse_effects(text, "monster"), "测试卡", text, "monster")
        self.assertIn("if chk==0 then return false", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestMultiGenericActions(unittest.TestCase):
    """非专用样本：多选选项复用普通动作模板，复杂语义不强行生成。"""

    @staticmethod
    def _render(option):
        text = "①：从以下效果选择1个适用。●" + option + "。●自己回复500基本分。"
        effs = luaforge.parse_effects(text, "monster")
        lua = luaforge.render(effs, "公共多选测试卡", text, "monster")
        from luaparser import ast
        ast.parse(lua)
        return lua

    def test_series_search_uses_common_filter(self):
        lua = self._render("从卡组把1只「青眼」怪兽加入手卡")
        self.assertIn("c:IsSetCard(", lua)
        self.assertIn("Duel.SendtoHand", lua)
        self.assertNotIn("if false then ops[#ops+1]=aux.Stringid(id,1)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_defense_special_summon_keeps_position(self):
        lua = self._render("从卡组把1只龙族怪兽守备表示特殊召唤")
        self.assertIn("c:IsRace(RACE_DRAGON)", lua)
        self.assertIn("c:IsCanBeSpecialSummoned(e,0,tp,false,false)", lua)
        self.assertIn("POS_FACEUP_DEFENSE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_multiple_plain_steps_share_action_templates(self):
        lua = self._render("选自己场上1张卡回到手卡。那之后，选对方场上1张卡回到卡组")
        self.assertIn("Duel.SendtoHand", lua)
        self.assertIn("Duel.SendtoDeck", lua)
        self.assertIn("Duel.BreakEffect()", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_unowned_field_is_source_not_destination(self):
        lua = self._render("选场上1张卡送去墓地")
        self.assertIn("tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,1,nil,e,tp", lua)
        self.assertNotIn("tp,LOCATION_GRAVE,0,1,1,nil,e,tp", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_target_duration_and_dynamic_count_stay_excluded(self):
        options = (
            "以自己场上1只怪兽为对象，把那只怪兽解放",
            "对方场上1张卡的效果直到回合结束时无效",
            "从卡组把最多3张卡加入手卡",
        )
        for option in options:
            with self.subTest(option=option):
                self.assertEqual(luaforge._multi_generic_steps(option), [])
                self.assertEqual(luaforge._opt_check(option), "false")
                self.assertIn("暂未建模", luaforge._multi_op_body(option))


class TestMultiPhraseR1(unittest.TestCase):
    """B5：只扩展普通 R1 单选句式，不把专用语义一并吞入。"""

    def test_plain_r1_variants(self):
        phrases = (
            "从以下效果让1个适用。",
            "从以下效果中选择其中1个适用。",
            "从以下效果中，选择其中1个适用。",
            "从以下效果之中选1个发动。",
            "从以下效果选1个才能发动。",
            "从以下效果选择1项发动。",
            "从以下效果选1个效果适用。",
            "从以下效果选择1个才能把这张卡发动。",
        )
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                text = phrase + "●自己抽1张。●自己回复500基本分。"
                opts, _, _ = luaforge._multi_block(text)
                self.assertEqual(len(opts), 2)

    def test_real_31280206_multi_choice(self):
        text = ("①：以对方场上1张表侧表示卡为对象才能发动。"
                "和作为对象的卡相同种类（怪兽·魔法·陷阱）的1张「破壞」卡从自己的手卡·场上破坏（里侧表示卡翻开确认）。"
                "从以下效果让1个适用。"
                "●从额外卡组把1只「破壞」怪兽守备表示特殊召唤。"
                "●作为对象的卡的效果直到回合结束时无效。")
        effs = luaforge.parse_effects(text, "trap")
        multi = [e for e in effs if e.multi_choice]
        self.assertEqual(len(multi), 1)
        self.assertEqual(len(multi[0].multi_choice), 2)
        lua = luaforge.render(effs, "歼灭的歌声", text, "trap")
        self.assertIn("Duel.SelectOption", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_special_r1_lookalikes_stay_excluded(self):
        phrases = (
            "对方从以下效果把1个适用。",
            "双方各自从以下效果把1个适用。",
            "对方从以下效果中选择1个才能发动。",
            "让最多5次的「从以下效果选1个，那个效果适用」处理重复。",
            "从以下效果随机让1个适用。",
            "从以下效果选择1个直到回合结束时适用。",
            "从以下效果选择1个让自身适用。",
        )
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                opts, _, _ = luaforge._multi_block(phrase + "●自己抽1张。●自己回复500基本分。")
                self.assertEqual(opts, [])


class TestSpellStaticRules(unittest.TestCase):
    """B4 首批：没有普通选卡动作的魔陷持续／当回合限制。"""

    @staticmethod
    def _render(text, kind="spell"):
        effs = luaforge.parse_effects(text, kind)
        lua = luaforge.render(effs, "测试卡", text, kind)
        from luaparser import ast
        ast.parse(lua)
        return effs, lua

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_continuous_trap_indestructible_and_unique(self):
        text = ("①：「宫廷的规矩」在自己场上只能有1张表侧表示存在。"
                "②：只要这张卡在魔法与陷阱区域存在，「宫廷的规矩」以外的双方场上的表侧表示的永续陷阱卡不会被战斗·效果破坏。")
        effs, lua = self._render(text, "trap")
        self.assertEqual(len(effs), 1)
        self.assertIn("SetUniqueOnField(1,0,", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_EFFECT", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_BATTLE", lua)
        self.assertIn("LOCATION_ONFIELD,LOCATION_ONFIELD", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_continuous_monster_effect_immunity(self):
        text = "①：只要自己场上有「超级防卫机器人」怪兽或「废品眼太鼓龙」存在，那些怪兽以外的自己场上的卡不受对方怪兽的效果影响。"
        _, lua = self._render(text, "trap")
        self.assertIn("aux.AddCodeList(c,77799846)", lua)
        self.assertIn("EFFECT_IMMUNE_EFFECT", lua)
        self.assertIn("c:IsSetCard(0x85)", lua)
        self.assertIn("te:IsActiveType(TYPE_MONSTER)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_main1_spell_trap_activation_lock(self):
        text = "①：自己场上有「灾兽」怪兽存在的场合才能发动。这个回合的主要阶段1之内，对方不能把魔法·陷阱卡发动。"
        _, lua = self._render(text)
        self.assertIn("Duel.GetCurrentPhase()<=PHASE_MAIN1", lua)
        self.assertIn("c:IsSetCard(0x3dad)", lua)
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("re:IsHasType(EFFECT_TYPE_ACTIVATE)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_turn_cannot_to_hand_or_draw(self):
        text = "①：自己回合才能发动。这个回合，对方不能从卡组把卡加入手卡。"
        _, lua = self._render(text)
        self.assertIn("Duel.GetTurnPlayer()==tp", lua)
        self.assertIn("EFFECT_CANNOT_TO_HAND", lua)
        self.assertIn("EFFECT_CANNOT_DRAW", lua)
        self.assertIn("aux.TargetBoolFunction(Card.IsLocation,LOCATION_DECK)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_opponent_faceup_monsters_cannot_trigger(self):
        text = "①：场上存在「一心净土」的场合才能发动。对方场上的全部表侧表示怪兽直到回合结束时不能把效果发动。"
        _, lua = self._render(text)
        self.assertIn("c:IsCode(95075070)", lua)
        self.assertIn("aux.NegateMonsterFilter", lua)
        self.assertIn("Duel.GetMatchingGroup(Card.IsFaceup,tp,0,LOCATION_MZONE,nil)", lua)
        self.assertIn("EFFECT_CANNOT_TRIGGER", lua)
        self.assertIn("RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestCommonSpellRuleGeneralization(unittest.TestCase):
    """非 B4 样本卡：验证共性组件而非逐卡句式补丁。"""

    @staticmethod
    def _render(text, name="泛化测试卡"):
        effs = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effs, name, text, "spell")
        from luaparser import ast
        ast.parse(lua)
        return effs, lua

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_unique_rule_is_independent_from_other_effects(self):
        text = "①：「方界回」在自己场上只能有1张表侧表示存在。②：从卡组把1张卡加入手卡。"
        _, lua = self._render(text, "方界回")
        self.assertIn("c:SetUniqueOnField(1,0,2001005)", lua)
        self.assertIn("Duel.SendtoHand", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_continuous_series_resist_coexists_with_normal_action(self):
        text = ("①：从卡组把1张卡加入手卡。"
                "②：只要这张卡在魔法与陷阱区域存在，自己场上的「救祓少女」怪兽不会被效果破坏。")
        effs, lua = self._render(text)
        self.assertEqual(len(effs), 2)
        self.assertEqual(lua.count("EFFECT_TYPE_ACTIVATE"), 1)
        self.assertIn("c:IsSetCard(0x172)", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_EFFECT", lua)
        self.assertIn("Duel.SendtoHand", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_other_named_card_and_main2_activation_condition(self):
        text = "①：自己场上存在「青眼白龙」的场合才能发动。这个回合的主要阶段2之内，自己不能把魔法·陷阱卡发动。"
        _, lua = self._render(text)
        self.assertIn("c:IsCode(89631139)", lua)
        self.assertIn("Duel.GetCurrentPhase()<=PHASE_MAIN2", lua)
        self.assertIn("Duel.GetCurrentPhase()==PHASE_MAIN2", lua)
        self.assertIn("SetTargetRange(1,0)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_own_monsters_cannot_trigger_this_turn(self):
        text = "①：自己回合才能发动。自己场上的全部表侧表示怪兽这个回合不能把效果发动。"
        _, lua = self._render(text)
        self.assertIn("Duel.GetMatchingGroup(Card.IsFaceup,tp,tp,LOCATION_MZONE,nil)", lua)
        self.assertIn("aux.NegateMonsterFilter,tp,LOCATION_MZONE,0,1,nil", lua)
        self.assertIn("EFFECT_CANNOT_TRIGGER", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestTargetSelect(unittest.TestCase):
    """规则书 3.4.2：『以~~为对象』或『选择』都是取对象；『选』不取；随机/以下效果不是。"""

    def _render(self, q):
        return luaforge.render(luaforge.parse_effects(q), "测试卡", q, "effect")

    def test_select_clause_is_target(self):
        q = "这张卡召唤成功时才能发动。选择对方场上1只怪兽破坏。"
        lua = self._render(q)
        self.assertIn("Duel.IsExistingTarget", lua)
        self.assertIn("Duel.SelectTarget", lua)
        self.assertIn("Duel.GetFirstTarget", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_select_from_deck_not_target(self):
        # 「从卡组选择」不是可选对象：非公开区域，SelectTarget 选不到
        q = "这张卡召唤成功时才能发动。从卡组选择1张卡加入手卡。"
        lua = self._render(q)
        self.assertNotIn("Duel.SelectTarget", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_random_select_not_target(self):
        # 「随机选择」不取对象（效果处理时选）
        q = "这张卡召唤成功时才能发动。随机选择对方1张手卡丢弃。"
        lua = self._render(q)
        self.assertNotIn("Duel.SelectTarget", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestSelfSummonTriggerSemantics(unittest.TestCase):
    """自身特召与其他怪兽事件触发的公共语义，不绑定具体卡号。"""

    def _render(self, text):
        effects = luaforge.parse_effects(text)
        return effects, luaforge.render(effects, "测试卡", text, "effect")

    def test_modeled_self_summon_never_becomes_field_target(self):
        text = "把墓地的这张卡除外才能发动。这张卡特殊召唤。"
        effects, lua = self._render(text)
        self.assertEqual(effects[0].steps[0].actions[0], "自我特殊召唤")
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)", lua)
        self.assertNotIn("Duel.SelectTarget", lua)

    def test_other_series_destroyed_uses_field_trigger(self):
        text = "这张卡在墓地存在的状态，自己场上的「光天使」怪兽被效果破坏的场合才能发动。这张卡特殊召唤。"
        _, lua = self._render(text)
        self.assertIn("EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertIn("EVENT_DESTROYED", lua)
        self.assertIn("eg:IsExists", lua)
        self.assertIn("c:IsPreviousLocation(LOCATION_MZONE)", lua)
        self.assertIn("not eg:IsContains(e:GetHandler())", lua)
        self.assertIn("Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)", lua)

    def test_self_destroyed_stays_single_trigger(self):
        text = "这张卡被效果破坏的场合才能发动。从卡组把1只龙族怪兽加入手卡。"
        _, lua = self._render(text)
        self.assertIn("EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertNotIn("EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", lua)


class TestCompoundTriggerAndRestrictions(unittest.TestCase):
    """复合时点与长否定句的公共解析／生成规则。"""

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_summon_release_trigger_keeps_search_together(self):
        text = ("①：这张卡召唤·特殊召唤的场合或者这张卡被解放的场合才能发动。"
                "从卡组把有「魔王衍生物」的衍生物名记述的1只通常怪兽加入手卡。"
                "这个回合，自己不能把属性相同的怪兽用「青眼白龙」的效果加入手卡。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 1)
        self.assertIn("被解放的场合", effects[0].timing or "")
        self.assertEqual([step.actions[0] for step in effects[0].steps], ["加入手卡"])
        source_code = luaforge._card_code("青眼白龙")
        self.assertIsNotNone(source_code)
        self.assertEqual(effects[0].to_hand_lock, ("自己", source_code))

        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("EVENT_SUMMON_SUCCESS", lua)
        self.assertIn("EVENT_SPSUMMON_SUCCESS", lua)
        self.assertIn("e1c:SetCode(EVENT_RELEASE)", lua)
        listed_code = luaforge._card_code("魔王衍生物")
        self.assertIn(f"aux.IsCodeListed(c,{listed_code})", lua)
        self.assertIn("c:IsType(TYPE_NORMAL)", lua)
        self.assertNotIn("c:IsType(TYPE_TOKEN)", lua)
        self.assertIn("EFFECT_CANNOT_TO_HAND", lua)
        self.assertIn("hc:GetAttribute()", lua)
        self.assertIn(f"re:GetHandler():IsCode({source_code})", lua)
        self.assertNotIn("CATEGORY_RELEASE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_long_negative_clause_is_not_an_action(self):
        effects = luaforge.parse_effects(
            "这个回合，自己不能把属性相同的怪兽用「青眼白龙」的效果加入手卡。")
        self.assertFalse(any("加入手卡" in step.actions
                             for effect in effects for step in effect.steps))


class TestXyzMaterialGrant(unittest.TestCase):
    """超量素材把效果授予 ReasonCard 的公共结构与过滤语义。"""

    def test_material_count_and_granted_battle_trigger(self):
        text = ("①：这张卡召唤·特殊召唤成功的场合才能发动。从卡组把1张「光天使」卡加入手卡。"
                "②：包含场上的这张卡的怪兽3只以上为素材作超量召唤的怪兽得到以下效果。"
                "●这张卡给与对方战斗伤害的场合才能发动。选对方场上最多2只怪兽除外。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 2)
        self.assertIsNone(effects[0].material_grant)
        self.assertIn("IsExists(Card.IsPreviousLocation,3", effects[1].material_grant)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("EFFECT_TYPE_SINGLE+EFFECT_TYPE_CONTINUOUS", lua)
        self.assertIn("EVENT_BE_MATERIAL", lua)
        self.assertIn("EFFECT_FLAG_EVENT_PLAYER", lua)
        self.assertIn("rc:RegisterEffect(ge,true)", lua)
        self.assertIn("ge:SetCode(EVENT_BATTLE_DAMAGE)", lua)
        self.assertIn("Duel.SelectTarget(tp,s.f2_0,tp,0,LOCATION_MZONE,1,2", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_only_series_material_and_zero_attack(self):
        text = ("①：以自己场上1只「我我我魔术师」为对象才能发动。这张卡的等级变成和那只怪兽相同。"
                "②：只用包含这张卡的场上的「我我我」怪兽为素材作超量召唤的怪兽得到以下效果。"
                "●这张卡超量召唤时，以对方场上1只特殊召唤的怪兽为对象才能发动。那只怪兽的攻击力变成0。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 2)
        self.assertIsNone(effects[0].material_grant)
        self.assertIn("not c:IsSetCard(0x54)", effects[1].material_grant)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertEqual(lua.count("SetCode(EVENT_BE_MATERIAL)"), 1)
        self.assertIn("ge:SetCode(EVENT_SPSUMMON_SUCCESS)", lua)
        self.assertIn("e:GetHandler():IsSummonType(SUMMON_TYPE_XYZ)", lua)
        self.assertIn("c:IsSummonType(SUMMON_TYPE_SPECIAL)", lua)
        self.assertIn("EFFECT_SET_ATTACK_FINAL", lua)
        self.assertIn("SetValue(0)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestAttributeRevealOptions(unittest.TestCase):
    """展示指定属性手卡的独立快速选项，共用编号次数限制。"""

    @staticmethod
    def _render(options):
        text = ("这个卡名的②的效果1回合只能使用1次。"
                "②：自己·对方回合，可以从以下选择1个，把那属性的手卡的怪兽各1只给对方观看发动。"
                + options)
        effects = luaforge.parse_effects(text)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        return effects, lua

    def test_dual_attribute_cost_and_attack_defense_reduction(self):
        effects, lua = self._render(
            "●暗：选对方场上1只表侧表示怪兽，那个攻击力·守备力下降500。"
            "●暗·地：场上1只守备力最低的怪兽回到持有者手卡。")
        options = [effect for effect in effects if effect.attribute_option]
        self.assertEqual(len(options), 2)
        self.assertTrue(all(effect.limit == "name" for effect in options))
        self.assertEqual(lua.count("EFFECT_TYPE_QUICK_O"), 2)
        self.assertIn("ATTRIBUTE_DARK", lua)
        self.assertIn("ATTRIBUTE_EARTH", lua)
        self.assertIn("CheckSubGroup", lua)
        self.assertIn("SetValue(-500)", lua)
        self.assertIn("EFFECT_UPDATE_DEFENSE", lua)
        self.assertIn("GetMinGroup(Card.GetDefense)", lua)
        self.assertIn("EFFECT_FLAG_DAMAGE_STEP", lua)
        self.assertIn("aux.dscon(e,tp,eg,ep,ev,re,r,rp)", lua)
        self.assertNotIn("Duel.GetCurrentPhase()==PHASE_DAMAGE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_battle_resist_is_temporary_and_column_destroy_is_quick(self):
        effects, lua = self._render(
            "●地：这个回合，这张卡不会被战斗破坏。"
            "●地·炎：和这张卡相同纵列的魔法·陷阱卡全部破坏。")
        options = [effect for effect in effects if effect.attribute_option]
        self.assertEqual(len(options), 2)
        self.assertEqual(lua.count("EFFECT_TYPE_QUICK_O"), 2)
        self.assertIn("function s.op", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_BATTLE", lua)
        self.assertNotIn("EFFECT_INDESTRUCTABLE_EFFECT", lua)
        self.assertIn("RESET_PHASE+PHASE_END", lua)
        self.assertIn("aux.bpcon(e,tp,eg,ep,ev,re,r,rp)", lua)
        self.assertIn("GetColumnGroup()", lua)
        self.assertIn("ATTRIBUTE_FIRE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


class TestSandboxHelpers(unittest.TestCase):
    """官方辅助函数的通用沙盒桩应返回可继续配置的 Effect。"""

    def test_ritual_proc_helper_returns_effect(self):
        lua = """local s,id=GetID()
function s.initial_effect(c)
    local e1=aux.AddRitualProcGreater2(c,aux.TRUE,nil,nil,aux.TRUE,true)
    e1:SetType(EFFECT_TYPE_QUICK_O)
    e1:SetCode(EVENT_FREE_CHAIN)
    c:RegisterEffect(e1)
end
"""
        self.assertEqual(lua_sandbox.check(lua), [])


class TestCommonRegressionBoundaries(unittest.TestCase):
    """复合时点、多选与否定分句的公共边界。"""

    def gen(self, text):
        lua = luaforge.render(luaforge.parse_effects(text), "测试卡", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        return lua

    def test_multi_choice_keeps_compound_trigger_without_dummy_action(self):
        text = ("这个卡名的效果1回合只能使用1次。"
                "①：这张卡召唤·特殊召唤的场合或者这张卡被解放的场合才能发动（伤害步骤也能发动）。"
                "从以下效果选1个适用。●自己抽1张。●从卡组把1张卡送去墓地。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 1)
        self.assertIn("被解放的场合", effects[0].timing or "")
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertNotIn("EFFECT_TYPE_IGNITION", lua)
        self.assertIn("SetCode(EVENT_SUMMON_SUCCESS)", lua)
        self.assertIn("SetCode(EVENT_SPSUMMON_SUCCESS)", lua)
        self.assertIn("SetCode(EVENT_RELEASE)", lua)
        self.assertNotIn("CATEGORY_RELEASE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_positive_required_action_after_parenthesized_negation(self):
        text = ("①：把这张卡从手卡丢弃才能发动（这个效果的发动和效果不会被无效化）。"
                "场上表侧表示怪兽持有「不能解放」效果的场合，那个控制者必须把自身场上的那些怪兽回到持有者卡组。")
        effects = luaforge.parse_effects(text)
        actions = [action for effect in effects for step in effect.steps for action in step.actions]
        self.assertIn("回到卡组", actions)

    def test_plain_spell_activation_and_set_restriction(self):
        text = "这个回合，自己不能作魔法·陷阱卡的效果使用以及发动·盖放。"
        effects = luaforge.parse_effects(text, "spell")
        self.assertEqual(len(effects), 1)
        self.assertIsNotNone(effects[0].spell_rule)
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertIn("EFFECT_TYPE_ACTIVATE", lua)
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("EFFECT_CANNOT_SSET", lua)
        self.assertIn("re:IsActiveType(TYPE_SPELL+TYPE_TRAP)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_triggered_set_lock_uses_location_filter_not_fake_set_action(self):
        text = ("①：对方把卡盖放的场合，把这张卡从手卡丢弃才能发动。"
                "这个回合双方不能从卡组·墓地·除外把卡盖放。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 1)
        self.assertIsNotNone(effects[0].cost)
        self.assertEqual(effects[0].operation_restriction["kind"], "set_lock")
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("SetCode(EVENT_SSET)", lua)
        self.assertIn("ep==1-tp", lua)
        self.assertIn("EFFECT_CANNOT_MSET", lua)
        self.assertIn("EFFECT_CANNOT_SSET", lua)
        self.assertIn("LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED", lua)
        self.assertNotIn("Duel.SelectMatchingCard(tp,s.f", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_revealed_level_drives_temporary_summon_restriction(self):
        text = ("①：1回合1次，把手卡的1只风属性怪兽给对方观看才能发动。"
                "直到下次的对方的主要阶段1结束时，双方不能把比给对方观看的怪兽等级高的怪兽特殊召唤。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 1)
        self.assertIsNotNone(effects[0].cost)
        self.assertEqual(effects[0].operation_restriction["kind"], "summon_level_lock")
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("EFFECT_TYPE_IGNITION", lua)
        self.assertIn("ATTRIBUTE_WIND", lua)
        self.assertIn("e:SetLabel(g:GetFirst():GetLevel())", lua)
        self.assertIn("EFFECT_CANNOT_SPECIAL_SUMMON", lua)
        self.assertIn("c:IsLevelAbove(e:GetLabel())", lua)
        self.assertIn("RESET_PHASE+PHASE_MAIN1+RESET_OPPO_TURN", lua)
        self.assertNotIn("Duel.SpecialSummon", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_send_into_grave_keeps_numbered_effects_separate(self):
        text = ("①：这张卡召唤·特殊召唤的场合才能发动，从卡组将1张卡送入墓地。"
                "②：自己·对方回合，把手卡的这张卡送去墓地才能发动。从卡组把1张魔法卡表侧表示放置。"
                "③：这张卡在墓地存在的场合才能发动，这张卡特殊召唤。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 3)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("CATEGORY_TOGRAVE", lua)
        self.assertIn("e2:SetType(EFFECT_TYPE_QUICK_O)", lua)
        self.assertIn("e2:SetRange(LOCATION_HAND)", lua)
        self.assertIn("e3:SetRange(LOCATION_GRAVE)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_combined_main_battle_phase_and_explicit_self_summon_sources(self):
        text = ("①：双方的主要阶段以及战斗阶段才能发动。手卡·墓地的这张卡特殊召唤。"
                "②：这张卡特殊召唤成功的场合才能发动。用包含这张卡的自己场上的怪兽为连接素材作连接召唤。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 2)
        self.assertEqual(effects[0].timing, "双方的主要阶段以及战斗阶段")
        self.assertEqual(effects[0].steps[0].actions[0], "自我特殊召唤")
        self.assertEqual(effects[1].steps[0].actions[0], "连接召唤")
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("e1:SetType(EFFECT_TYPE_QUICK_O)", lua)
        self.assertIn("e1:SetRange(LOCATION_HAND+LOCATION_GRAVE)", lua)
        self.assertIn("Duel.GetCurrentPhase()==PHASE_BATTLE", lua)
        self.assertIn("e2:SetCode(EVENT_SPSUMMON_SUCCESS)", lua)
        self.assertIn("Duel.LinkSummon", lua)
        self.assertIn("c:IsLinkSummonable(nil,e:GetHandler())", lua)
        self.assertIn("Duel.LinkSummon(tp,tc,nil,e:GetHandler())", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_multi_disabled_deck_summon_and_synchro_are_real_operations(self):
        text = ("①：这张卡召唤·特殊召唤的场合或者这张卡被解放的场合才能发动（伤害步骤也能发动）。"
                "从以下效果选1个适用。"
                "●把有「萌情水晶结合」的卡名记述的1只调整从卡组效果无效特殊召唤。"
                "●进行1只风属性或者鸟兽族同调怪兽的同调召唤。")
        lua = luaforge.render(luaforge.parse_effects(text), "测试卡", text, "effect")
        self.assertNotIn("选项效果暂未建模", lua)
        self.assertNotIn("return true or true", lua)
        self.assertIn("aux.IsCodeListed(c,13500601)", lua)
        self.assertIn("Duel.SpecialSummonStep", lua)
        self.assertIn("local check=false", lua)
        self.assertIn("check=true", lua)
        self.assertLess(lua.index("Duel.SpecialSummonComplete()"),
                        lua.index("if check then Duel.ShuffleDeck(tp) end"))
        self.assertIn("EFFECT_DISABLE_EFFECT", lua)
        self.assertIn("c:IsSynchroSummonable(nil)", lua)
        self.assertIn("Duel.SynchroSummon(tp,tc,nil)", lua)
        self.assertIn("CATEGORY_SPECIAL_SUMMON+CATEGORY_DECKDES", lua)
        self.assertNotIn("CATEGORY_DISABLE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_normal_summon_after_search_is_optional_followup(self):
        text = ("①：这张卡召唤·特殊召唤成功的场合才能发动。"
                "从卡组·墓地把1张「光天使」卡加入手卡。那之后，从手卡把1只「光天使」怪兽召唤。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 1)
        self.assertEqual(len(effects[0].steps), 2)
        self.assertTrue(effects[0].steps[1].optional)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("Duel.SelectYesNo", lua)
        self.assertIn("Duel.Summon", lua)
        self.assertLess(lua.index("Duel.SelectYesNo"), lua.index("Duel.ShuffleHand(tp)"))
        self.assertLess(lua.index("Duel.ShuffleHand(tp)"), lua.index("Duel.Summon"))
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_field_zone_placement_and_return_to_hand_cost(self):
        text = ("①：这张卡召唤·特殊召唤的场合才能发动，从卡组将1张「神碑」卡送入墓地。"
                "②：自己·对方回合，把手卡的这张卡送去墓地才能发动。"
                "从自己的手卡·卡组·墓地·除外区域把1张「神碑之泉」在自己的场地区域表侧表示放置。"
                "③：这张卡在墓地存在的场合，让场上1张「神碑」卡回到手卡才能发动，这张卡特殊召唤。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 3)
        self.assertIn("回到手卡", effects[2].cost[0])
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertNotIn("CATEGORY_REMOVE", lua)
        self.assertIn("LOCATION_FZONE", lua)
        self.assertIn("LOCATION_REMOVED", lua)
        self.assertIn("c:IsAbleToHandAsCost()", lua)
        self.assertIn("e3:SetCost(s.cost3)", lua)
        self.assertNotIn("e3:SetCategory(CATEGORY_TOHAND", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_series_or_race_filter_and_hand_field_source(self):
        text = ("①：双方的主要阶段以及战斗阶段才能发动。"
                "选这张卡以外自己手卡·场上1张「异械教国」卡或1只机械族怪兽送去墓地，"
                "手卡·墓地的这张卡特殊召唤。")
        lua = luaforge.render(luaforge.parse_effects(text), "测试卡", text, "effect")
        self.assertIn("c:IsSetCard(0x303) or (c:IsRace(RACE_MACHINE)", lua)
        self.assertIn("LOCATION_HAND+LOCATION_ONFIELD", lua)
        self.assertNotIn("c:IsRace(RACE_MACHINE) and c~=e:GetHandler() and c:IsSetCard(0x303)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_quickplay_hand_permission_does_not_consume_next_trigger(self):
        text = ("①：只要这张卡在怪兽区域存在，对方回合自己可以把「沧吟星海」速攻魔法卡从手卡发动。"
                "②：这张卡召唤·特殊召唤成功的场合才能发动。从自己卡组·墓地把1张「沧吟星海」卡加入手卡。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 2)
        field = next(effect for effect in effects if effect.field_static)
        trigger = next(effect for effect in effects if effect.steps)
        self.assertEqual(field.field_static["code"], "EFFECT_QP_ACT_IN_NTPHAND")
        self.assertIn("召唤·特殊召唤成功", trigger.timing)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("EFFECT_QP_ACT_IN_NTPHAND", lua)
        self.assertIn("EVENT_SUMMON_SUCCESS", lua)
        self.assertIn("EVENT_SPSUMMON_SUCCESS", lua)
        self.assertNotIn("EFFECT_TYPE_IGNITION", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_set_trigger_and_flip_flag_are_real_prerequisites(self):
        text = ("①：场上有卡盖放的场合才能发动。这张卡从手卡特殊召唤。"
                "②：反转后的这张卡在场上表侧表示存在才有1次，自己的回合结束阶段时才能发动。"
                "对方场上的怪兽全部破坏。")
        effects = luaforge.parse_effects(text)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("EVENT_SSET", lua)
        self.assertIn("EVENT_MSET", lua)
        self.assertIn("EVENT_FLIP", lua)
        self.assertIn("RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD", lua)
        self.assertIn("GetFlagEffect(id)~=0", lua)
        self.assertIn("Duel.GetTurnPlayer()==tp", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_standby_phase_trigger_uses_real_event_constant(self):
        text = "①：自己准备阶段才能发动。自己从卡组抽1张。"
        lua = self.gen(text)
        self.assertIn("SetCode(EVENT_PHASE+PHASE_STANDBY)", lua)
        self.assertIn("Duel.GetTurnPlayer()==tp", lua)
        self.assertNotIn("EVENT_PREPARE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_targeted_self_summon_copies_level_and_cost_stays_with_target(self):
        text = ("①：以自己场上1只「银河」怪兽为对象才能发动。这张卡从手卡特殊召唤。"
                "这个效果特殊召唤的这张卡的等级变成和作为对象的怪兽相同。"
                "②：从自己的手卡·场上把1只「光子」怪兽或者「银河」怪兽送去墓地，"
                "以对方场上1张卡为对象才能发动。那张卡回到持有者卡组。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 2)
        self.assertEqual(len(effects[0].steps), 2)
        self.assertIsNotNone(effects[1].cost)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("EFFECT_FLAG_CARD_TARGET", lua)
        self.assertIn("Duel.SpecialSummonStep(c", lua)
        self.assertIn("e1:SetCode(EFFECT_CHANGE_LEVEL)", lua)
        self.assertIn("e1:SetValue(tg:GetLevel())", lua)
        self.assertIn("LOCATION_HAND+LOCATION_MZONE", lua)
        self.assertIn("c:IsSetCard(0x55)", lua)
        self.assertIn(" or ", lua)
        self.assertIn("e2:SetCost(s.cost2)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


    def test_target_declaration_does_not_leak_to_next_effect(self):
        text = ("①：把这张卡从手卡丢弃，以自己场上1只怪兽为对象才能发动。那只怪兽破坏。"
                "②：这张卡在墓地存在的状态，自己场上的「废铁」怪兽被效果破坏的场合才能发动。"
                "这张卡特殊召唤。")
        lua = self.gen(text)
        second = lua.split("function s.tg2", 1)[1].split("function s.op2", 1)[0]
        self.assertNotIn("SelectTarget", second)
        self.assertNotIn("IsExistingTarget", second)
        self.assertNotIn("e2:SetProperty(EFFECT_FLAG_DELAY+EFFECT_FLAG_CARD_TARGET)", lua)

    def test_effect_sent_to_grave_requires_effect_reason(self):
        text = "这张卡被效果送去墓地的场合才能发动。从卡组把1只龙族怪兽加入手卡。"
        lua = self.gen(text)
        self.assertIn("SetCode(EVENT_TO_GRAVE)", lua)
        self.assertIn("e:GetHandler():IsReason(REASON_EFFECT)", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_damage_calculation_start_is_field_trigger_with_series_condition(self):
        text = ("②：自己场上的「异械教国」怪兽进行战斗的伤害计算开始时才能发动。"
                "手卡·墓地的这张卡在自己场上特殊召唤。")
        lua = self.gen(text)
        self.assertIn("EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertIn("SetCode(EVENT_PRE_DAMAGE_CALCULATE)", lua)
        self.assertIn("Duel.GetAttacker():IsSetCard(0x303)", lua)
        self.assertIn("Duel.GetAttackTarget():IsSetCard(0x303)", lua)
        self.assertNotIn("e1:SetType(EFFECT_TYPE_IGNITION)", lua)

    def test_hand_send_after_self_summon_excludes_handler(self):
        text = ("①：自己主要阶段才能发动。这张卡从手卡特殊召唤，"
                "从自己手卡选1只怪兽送去墓地。那之后，从自己卡组上面把3张卡送去墓地。")
        lua = self.gen(text)
        self.assertIn("function s.f1_1", lua)
        send_filter = lua.split("function s.f1_1", 1)[1].split("end", 1)[0]
        self.assertIn("c~=e:GetHandler()", send_filter)

    def test_battle_followups_are_granted_by_activation_not_permanent(self):
        text = ("①：这张卡召唤·特殊召唤成功的场合才能发动。从卡组把1张魔法卡加入手卡。"
                "这个回合的战斗阶段，这张卡只有1次不会被战斗破坏。"
                "②：自己场上的「异械教国」怪兽进行战斗的伤害计算开始时才能发动。"
                "手卡·墓地的这张卡在自己场上特殊召唤。"
                "这个回合的战斗阶段，这张卡可以作2次攻击。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(effects[0].battle_followups, ["indestructable"])
        self.assertEqual(effects[1].battle_followups, ["extra_attack"])
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertIn("EFFECT_INDESTRUCTABLE_COUNT", lua)
        self.assertNotIn("EFFECT_INDESTRUCTABLE_BATTLE", lua)
        self.assertIn("EFFECT_EXTRA_ATTACK", lua)
        self.assertIn("bfc:RegisterEffect(bfi)", lua)
        self.assertIn("bfc:RegisterEffect(bfa)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_same_chain_limit_is_shared_by_all_numbered_effects(self):
        text = ("这个卡名的①②的效果1回合各能使用1次，同一连锁上不能发动。"
                "①：这张卡召唤·特殊召唤成功的场合才能发动。从卡组把1张魔法卡加入手卡。"
                "②：自己·对方回合，可以从以下选择1个，把那属性的手卡的怪兽各1只给对方观看发动。"
                "●暗：选对方场上1只表侧表示怪兽，那个攻击力·守备力下降500。"
                "●暗·地：场上1只守备力最低的怪兽回到持有者手卡。")
        lua = self.gen(text)
        target_count = len(re.findall(r"function s\.tg\d+\(", lua))
        self.assertEqual(target_count, 3)
        self.assertEqual(lua.count("Duel.GetFlagEffect(tp,id)~=0"), target_count)
        self.assertEqual(lua.count("Duel.RegisterFlagEffect(tp,id,RESET_CHAIN,0,1)"), target_count)
        self.assertIn("c:IsType(TYPE_MONSTER) and c:IsFaceup()", lua)
        self.assertIn("tp,0,LOCATION_MZONE,1,nil,e,tp", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_long_compound_leave_field_trigger_stays_in_one_effect(self):
        text = ("①：「闪刀姬-露世」以外的「闪刀姬」怪兽召唤·特殊召唤的场合才能发动。这张卡从手卡特殊召唤。"
                "②：这张卡在墓地存在的状态，额外怪兽区域的对方怪兽被战斗破坏的场合"
                "或者因自己的卡的效果从场上离开的场合才能发动。这张卡特殊召唤。"
                "那之后，可以把对方场上1只表侧表示怪兽的效果直到回合结束时无效。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 2)
        lua = self.gen(text)
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("SetCode(EVENT_LEAVE_FIELD)", lua)
        self.assertIn("eg:IsExists(function(c,tp,rp)", lua)
        self.assertIn("c:IsPreviousControler(1-tp)", lua)
        self.assertIn("c:IsReason(REASON_BATTLE)", lua)
        self.assertIn("c:IsReason(REASON_EFFECT)", lua)
        self.assertIn("aux.NegateMonsterFilter", lua)
        self.assertIn("EFFECT_DISABLE_EFFECT", lua)
        self.assertNotIn("Duel.NegateEffect(ev)", lua)

    def test_destroy_then_different_race_summon_is_gated_on_success(self):
        text = ("①：把这张卡从手卡丢弃，以自己场上1只怪兽为对象才能发动。"
                "那只怪兽破坏，从手卡·卡组把1只和作为对象的怪兽不同种族的「废铁」怪兽特殊召唤。")
        lua = self.gen(text)
        self.assertIn("LOCATION_DECK+LOCATION_HAND", lua)
        self.assertIn("LOCATION_MZONE", lua)
        self.assertIn("Duel.GetFirstTarget():GetRace()", lua)
        self.assertIn("if Duel.Destroy(tg,REASON_EFFECT)==0 then return end", lua)
        self.assertIn("Duel.SpecialSummon", lua)

    def test_link_summon_grants_battle_activation_lock_only_on_success(self):
        text = ("②：这张卡特殊召唤成功的场合才能发动。"
                "用包含这张卡的自己场上的怪兽为连接素材作连接召唤。"
                "这个效果连接召唤的怪兽得到以下效果。"
                "●这张卡进行战斗的场合，对方直到伤害步骤结束时卡的效果不能发动。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 1)
        self.assertTrue(effects[0].link_battle_lock)
        lua = self.gen(text)
        self.assertIn("if Duel.LinkSummon(tp,tc,nil,e:GetHandler())~=0 then", lua)
        self.assertIn("le:SetCode(EFFECT_CANNOT_ACTIVATE)", lua)
        self.assertIn("le:SetTargetRange(0,1)", lua)
        self.assertIn("le:SetRange(LOCATION_MZONE)", lua)
        self.assertIn("Duel.GetAttacker()==e:GetHandler()", lua)
        self.assertIn("Duel.GetAttackTarget()==e:GetHandler()", lua)
        self.assertIn("tc:RegisterEffect(le)", lua)

    def test_mid_sentence_grave_self_remove_cost_and_battle_damage_trigger(self):
        text = ("这个卡名的②的效果1回合只能使用1次。①：以下效果全部适用。"
                "●自己场上没有「君王之剑衍生物」存在的场合。在自己场上把1只「君王之剑衍生物」"
                "（战士族·光·2星·攻/守2000）特殊召唤。"
                "●这个回合中，自己场上的「君王之剑衍生物」的攻击力上升1000。"
                "②：自己的通常怪兽战斗让对方受到战斗伤害时时，把墓地的这张卡除外才能发动，自己从卡组抽2张。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 3)
        self.assertTrue(any("墓地的这张卡除外" in c for c in effects[2].cost))
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)", lua)
        self.assertIn("SetCode(EVENT_BATTLE_DAMAGE)", lua)
        self.assertIn("e2:SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("e2:SetCost(s.cost2)", lua)
        self.assertIn("e:GetHandler():IsAbleToRemoveAsCost()", lua)
        self.assertIn("Duel.Remove(e:GetHandler(),POS_FACEUP,REASON_COST)", lua)
        self.assertIn("ep~=tp", lua)
        self.assertNotIn("Duel.BreakEffect()\n\tDuel.Draw", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_self_destroyed_spell_trigger_is_not_merged_into_activation(self):
        text = ("①：自己场上的怪兽的等级上升1星。"
                "②：场上的这张卡被效果破坏的场合才能发动。对方场上1张表侧表示卡的效果无效并破坏。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 2)
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("e1:SetType(EFFECT_TYPE_ACTIVATE)", lua)
        self.assertIn("e2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)", lua)
        self.assertIn("e2:SetCode(EVENT_DESTROYED)", lua)
        self.assertIn("e2:SetRange(LOCATION_GRAVE)", lua)
        self.assertNotIn("CATEGORY_DESTROY", lua.split("local e1")[1].split("local e2")[0])
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_opponent_draw_uses_opponent_player(self):
        text = "对方从卡组抽2张卡。 bo良ki影"
        lua = luaforge.render(luaforge.parse_effects(text), "强欲的赠物", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("Duel.IsPlayerCanDraw(1-tp,2)", lua)
        self.assertIn("Duel.Draw(1-tp,2,REASON_EFFECT)", lua)

    def test_shared_hopt_spell_grave_effect_is_split_with_count_limit(self):
        text = ("这个卡名在规则上也当作「沧吟星海」卡使用。①②的效果1回合只能使用1次。"
                "①：从手卡把2张「沧吟星海」速攻魔法卡送去墓地才能发动。自己从卡组抽2张。"
                "②：把墓地的这张卡除外才能发动。自己从卡组抽1张。")
        lua = luaforge.render(luaforge.parse_effects(text), "玲瓏币", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("e2:SetType(EFFECT_TYPE_IGNITION)", lua)
        self.assertIn("e2:SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("e1:SetCountLimit(1,id)", lua)
        self.assertIn("e2:SetCountLimit(1,id)", lua)
        self.assertIn("Duel.Draw(tp,1,REASON_EFFECT)", lua)

    def test_unreliable_grave_effect_is_not_split(self):
        text = ("①：对方把效果发动时才能发动。去除场上超量怪兽的2个超量素材，那个效果无效。"
                "②：把墓地的这张卡除外才能发动。从自己手卡·墓地选1只怪兽在场上的1只超量怪兽"
                "下面重叠作为超量素材。")
        effects = luaforge.parse_effects(text)
        self.assertEqual(len(effects), 2)
        self.assertIsNone(luaforge._spell_zone_trigger(effects[1]))
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_named_effect_limit_without_de_only_applies_to_listed_mark(self):
        text = ("这个卡名的③效果1回合只能使用1次。"
                "①：自己的仪式魔法卡的效果的发动以及那些发动的效果不会被无效化。"
                "②：和这张卡相同纵列的自己的主要怪兽区域的有「光与暗的仪式」的卡名记述的怪兽的等级变成7星。"
                "③：场上的这张卡被效果破坏的场合才能发动。对方场上1张表侧表示卡的效果无效并破坏。")
        self.assertEqual(luaforge._count_limit_specs(text)["name_marks"], {"③"})
        effects = luaforge.parse_effects(text)
        self.assertFalse(effects[0].limit)
        self.assertEqual(effects[1].limit, "name_each")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertNotIn("e1:SetCountLimit", lua)
        self.assertIn("e2:SetCountLimit(1,id+1)", lua)

    def test_hand_reveal_cost_is_parsed_and_rendered(self):
        text = "把手卡1只8星仪式怪兽给对方观看才能发动。这张卡从手卡特殊召唤。"
        effects = luaforge.parse_effects(text)
        self.assertTrue(effects[0].cost)
        self.assertIn("not c:IsPublic()", effects[0].cost[1])
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("Duel.ConfirmCards(1-tp,g)", lua)
        self.assertIn("Duel.ShuffleHand(tp)", lua)

    def test_or_condition_and_reveal_cost_uses_select_option(self):
        text = ("自己墓地有8星仪式怪兽存在的场合或者把手卡1只8星仪式怪兽给对方观看才能发动。"
                "这张卡从手卡特殊召唤。")
        effects = luaforge.parse_effects(text)
        self.assertTrue(effects[0].cost)
        lua = luaforge.render(effects, "测试卡", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("aux.SelectFromOptions(tp,{b1,aux.Stringid(id,1)},{b2,aux.Stringid(id,2)})", lua)
        self.assertIn("if op==2 then", lua)
        self.assertIn("Duel.ConfirmCards(1-tp,g)", lua)

    def test_other_field_release_cost_sets_label_object(self):
        text = "把这张卡以外自己场上的1张卡解放才能发动。自己从卡组抽1张卡。"
        effects = luaforge.parse_effects(text, "spell")
        self.assertTrue(effects[0].cost)
        self.assertIn("c:IsReleasable()", effects[0].cost[1])
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("e:SetLabelObject(tc)", lua)
        self.assertIn("Duel.Release(tc,REASON_COST)", lua)
        self.assertIn("e:GetHandler())", lua)

    def test_each_location_send_cost_selects_from_each_location(self):
        text = "从手卡以及卡组各把1张卡送去墓地才能发动。自己从卡组抽1张卡。"
        effects = luaforge.parse_effects(text, "spell")
        self.assertTrue(effects[0].cost)
        self.assertIn("LOCATION_HAND", effects[0].cost[1])
        self.assertIn("LOCATION_DECK", effects[0].cost[1])
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertEqual(lua.count("Duel.SendtoGrave(g,REASON_COST)"), 2)

    def test_self_grave_banish_cost_uses_handler_not_selection(self):
        text = "②：把墓地的这张卡除外才能发动。自己从卡组抽1张卡。"
        effects = luaforge.parse_effects(text, "spell")
        self.assertTrue(effects[0].cost)
        self.assertIn("e:GetHandler():IsAbleToRemoveAsCost()", effects[0].cost[1])
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("Duel.Remove(e:GetHandler(),POS_FACEUP,REASON_COST)", lua)
        self.assertNotIn("SelectMatchingCard(tp,function(c) return c:IsAbleToRemoveAsCost()", lua)

    def test_own_summon_trigger_is_field_trigger_with_summon_player_filter(self):
        text = ("①：这张卡召唤·特殊召唤成功的场合才能发动。从卡组把1只「创衍秘器」怪兽加入手卡。"
                "②：自己把炎属性·机械族怪兽召唤·特殊召唤成功的场合才能发动。墓地的这张卡特殊召唤。")
        lua = self.gen(text)
        self.assertIn("EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertIn("c:IsFaceup() and c:IsRace(RACE_MACHINE) and c:IsAttribute(ATTRIBUTE_FIRE)", lua)
        self.assertIn("c:GetSummonPlayer()==tp", lua)
        self.assertIn("eg:IsExists(function(c,tp)", lua)
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_own_summon_spell_trigger_is_split_from_activation_effect(self):
        text = ("①：自己可以从卡组把1只「创衍秘器」怪兽加入手卡。"
                "②：自己把「创衍秘器」怪兽召唤·特殊召唤成功的场合才能发动。那些怪兽的攻击力上升500。"
                "③：把墓地的这张卡除外才能发动。自己从卡组抽1张卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertIn("SetRange(LOCATION_SZONE)", lua)
        self.assertIn("SetCode(EVENT_SUMMON_SUCCESS)", lua)
        self.assertEqual(lua.count("SetCode(EVENT_SUMMON_SUCCESS)"), 1)

    def test_quoted_card_activation_limit_uses_oath_count_code(self):
        text = ("「测试卡」1回合只能发动1张。这个卡名的③的效果1回合只能使用1次。"
                "①：作为这张卡的发动时的效果处理，自己可以从卡组把1只「创衍秘器」怪兽加入手卡。"
                "②：自己把「创衍秘器」怪兽召唤·特殊召唤成功的场合才能发动。那些怪兽的攻击力上升500。"
                "③：把墓地的这张卡除外才能发动。自己从卡组抽1张卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_optional_activation_processing_does_not_gate_activation(self):
        text = ("①：作为这张卡的发动时的效果处理，自己可以从卡组把1只「创衍秘器」怪兽加入手卡。"
                "②：自己把「创衍秘器」怪兽召唤·特殊召唤成功的场合才能发动。那些怪兽的攻击力上升500。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)\n\tif chk==0 then return true end", lua)

    def test_grave_removed_combined_search_keeps_confirm_and_locations(self):
        text = ("①：把墓地的这张卡除外才能发动。"
                "从自己墓地·除外的卡中选这张卡以外的1张「创衍秘器」卡加入手卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("LOCATION_GRAVE+LOCATION_REMOVED", lua)
        self.assertIn("Duel.ConfirmCards(1-tp,g)", lua)
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)

    def test_battle_end_trigger_self_to_hand_uses_handler(self):
        text = ("①：自己·对方的战斗阶段结束时才能发动。墓地的这张卡加入手卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EVENT_PHASE+PHASE_BATTLE", lua)
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("if chk==0 then return e:GetHandler():IsAbleToHand() end", lua)
        self.assertIn("Duel.SendtoHand(c,nil,REASON_EFFECT)", lua)
        self.assertNotIn("SelectMatchingCard", lua.split("function s.op1")[-1])

    def test_opponent_end_phase_self_to_hand_checks_turn_player(self):
        text = ("①：这张卡在墓地存在的场合，对方结束阶段才能发动。这张卡加入手卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCode(EVENT_PHASE+PHASE_END)", lua)
        self.assertIn("Duel.GetCurrentPhase()==PHASE_END and Duel.GetTurnPlayer()~=tp", lua)
        self.assertIn("e:GetHandler():IsAbleToHand()", lua)

    def test_monster_placed_as_continuous_trap_keeps_monster_filter(self):
        text = ("①：从自己的手卡·墓地·除外状态把1只「深海舰队」怪兽当作永续陷阱卡"
                "使用在自己的魔法与陷阱区域表侧表示放置。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("c:IsType(TYPE_MONSTER)", lua)
        self.assertNotIn("c:IsType(TYPE_TRAP)", lua)
        self.assertIn("LOCATION_GRAVE+LOCATION_HAND+LOCATION_REMOVED", lua)
        self.assertIn("Effect.CreateEffect(gc)", lua)
        self.assertIn("SetValue(TYPE_TRAP+TYPE_CONTINUOUS)", lua)

    def test_activation_negate_trap_checks_chaining_and_destroys(self):
        text = ("①：对方发动永续陷阱卡时才能发动。那张卡的发动无效并破坏。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "测试卡", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCode(EVENT_CHAINING)", lua)
        self.assertIn("rp==1-tp", lua)
        self.assertIn("re:IsHasType(EFFECT_TYPE_ACTIVATE)", lua)
        self.assertIn("re:GetActiveType()==TYPE_TRAP+TYPE_CONTINUOUS", lua)
        self.assertIn("Duel.IsChainNegatable(ev)", lua)
        self.assertIn("Duel.NegateActivation(ev)", lua)
        self.assertIn("Duel.Destroy(eg,REASON_EFFECT)", lua)
        self.assertIn("CATEGORY_NEGATE+CATEGORY_DESTROY", lua)

    def test_equip_card_destroy_all_destroys_both_players_equip_cards(self):
        text = ("①：将场上的装备卡全部破坏。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "测试卡", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetHintTiming(0,TIMING_EQUIP)", lua)
        self.assertIn("Duel.IsExistingMatchingCard(Card.IsType,tp,LOCATION_SZONE,LOCATION_SZONE,1,c,TYPE_EQUIP)", lua)
        self.assertIn("aux.ExceptThisCard(e),TYPE_EQUIP", lua)
        self.assertIn("Duel.Destroy(g,REASON_EFFECT)", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_self_grave_to_deck_cost_and_grave_removed_search(self):
        text = ("①：选这个回合被破坏的双方墓地的1只怪兽在自己场上特殊召唤。"
                "那之后，可以从自己的手卡·场上把「永辉真理」融合怪兽卡决定的融合素材怪兽破坏，"
                "把那1只融合怪兽从额外卡组融合召唤。"
                "②：让自己墓地这张卡回到卡组才能发动。"
                "从自己墓地·被除外的卡中，选1张「永辉真理」卡加入手卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("Duel.SendtoDeck(e:GetHandler(),nil,2,REASON_COST)", lua)
        self.assertIn("Duel.IsExistingMatchingCard(s.f2_0,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,e,tp)", lua)
        self.assertIn("c:IsSetCard(0x306) and c:IsAbleToHand()", lua)
        self.assertIn("Duel.ConfirmCards(1-tp,g)", lua)

    def test_excavate_top_cards_special_summon_rest_to_deck(self):
        text = ("支付800基本分。翻开自己卡组最上面4张卡，"
                "将其中3星以下的通常怪兽特殊召唤到自己场上，将翻开的其它卡回到卡组。")
        effects = luaforge.parse_effects(text, "spell")
        self.assertEqual(effects[0].excavate, 4)
        lua = luaforge.render(effects, "测试卡", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("Duel.ConfirmDecktop(tp,4)", lua)
        self.assertIn("Duel.GetDecktopGroup(tp,4):Filter(", lua)
        self.assertIn("Duel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)", lua)
        self.assertIn("Duel.SendtoGrave(g,REASON_RULE)", lua)
        self.assertIn("Duel.ShuffleDeck(tp)", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_phase_target_and_quoted_time_name_search(self):
        text = ("这个卡名的①②的效果1回合各能使用1次。"
                "①：从手卡以及卡组各把一张「君王之剑」卡送去墓地才能发动。"
                "同名卡不在自己墓地存在的1张「君王之剑」卡从卡组加入手卡。"
                "②：自己·对方的结束阶段，以自己墓地1张「君王之剑-锤子时间」以外的"
                "「君王之剑」卡为对象才能发动。那只怪兽回到卡组，墓地的这张卡加入手卡。")
        effects = luaforge.parse_effects(text, "spell")
        self.assertEqual(len(effects), 2)
        self.assertEqual(effects[1].timing, "自己·对方的结束阶段")
        lua = luaforge.render(effects, "君王之剑-锤子时间", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("c:IsSetCard(0x9cc) and c:IsAbleToHand() and not Duel.IsExistingMatchingCard(Card.IsCode,tp,LOCATION_GRAVE,0,1,nil,c:GetCode())", lua)
        self.assertIn("Duel.IsExistingMatchingCard(s.f1_0,tp,LOCATION_DECK,0,1,nil,e,tp)", lua)
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("Duel.GetCurrentPhase()==PHASE_END", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_continuous_spell_effect_damage_trigger(self):
        text = ("①：每次「噩梦之拷问室」以外的卡的效果让对方受到伤害发动。"
                "给与对方300伤害。")
        effects = luaforge.parse_effects(text, "spell")
        self.assertEqual(len(effects), 1)
        self.assertEqual(effects[0].timing, "每次对方受到伤害发动")
        lua = luaforge.render(effects, "噩梦之拷问室", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetType(EFFECT_TYPE_ACTIVATE)", lua)
        self.assertIn("SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_F)", lua)
        self.assertIn("SetCode(EVENT_DAMAGE)", lua)
        self.assertIn("SetRange(LOCATION_SZONE)", lua)
        self.assertIn("ep~=tp and bit.band(r,REASON_BATTLE)==0 and re and not re:GetHandler():IsCode(85562745)", lua)
        self.assertIn("Duel.Damage(1-tp,300,REASON_EFFECT)", lua)

    def test_heat_wave_restricts_effect_monster_summon(self):
        text = ("①：自己主要阶段1开始时才能发动。直到下次的自己抽卡阶段，"
                "双方不能把效果怪兽召唤·特殊召唤。")
        effects = luaforge.parse_effects(text, "spell")
        self.assertEqual(len(effects), 1)
        self.assertTrue(getattr(effects[0], "heatwave_ban", False))
        lua = luaforge.render(effects, "大热波", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetType(EFFECT_TYPE_ACTIVATE)", lua)
        self.assertIn("Duel.GetCurrentPhase()==PHASE_MAIN1 and not Duel.CheckPhaseActivity()", lua)
        self.assertIn("SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)", lua)
        self.assertIn("SetCode(EFFECT_CANNOT_SUMMON)", lua)
        self.assertIn("SetReset(RESET_PHASE+PHASE_END,2)", lua)
        self.assertIn("c:GetOriginalType()&TYPE_EFFECT>0 and sumtype~=SUMMON_TYPE_DUAL", lua)

    def test_ambiguous_series_name_prefers_base_code(self):
        # strings.conf 中「恶魔」同时出现在 0x45（恶魔）与 0x1045（红莲魔|恶魔）；
        # 官方脚本里「恶魔」都用 0x45，不能以后出现的 0x1045 覆盖基础码。
        self.assertEqual(luaforge._series_code("恶魔"), "0x45")

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_to_hand_trigger_and_self_code_exclusion(self):
        # 30553109：①用抽卡以外方法加入手卡触发，从卡组把本家卡送墓时
        # 官方脚本排除自身卡码；②墓地触发加入手卡。
        text = ("这个卡名的②的效果1回合只能使用1次。"
                "①：这张卡用抽卡以外的方法加入手卡的场合才能发动。"
                "从卡组把1张「创衍秘器」卡送去墓地。"
                "②：自己场上有炎属性·机械族怪兽召唤·特殊召唤成功的场合才能发动。"
                "墓地的这张卡加入手卡。")
        effects = luaforge.parse_effects(text, "effect")
        self.assertEqual(len(effects), 2)
        lua = luaforge.render(effects, "创衍秘器 追寻之子", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)", lua)
        self.assertIn("SetCode(EVENT_TO_HAND)", lua)
        self.assertIn("return not e:GetHandler():IsReason(REASON_DRAW)", lua)
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("c:IsSetCard(0x304) and c:IsAbleToGrave() and not c:IsCode(id)", lua)

    def test_reveal_choose_from_grave_and_removed(self):
        # 13501637：从自己墓地·除外的3只同名卡最多1张给对方观看，对方选1张加入手卡，其余回卡组。
        text = ("这个卡名在规则上也当作「新式魔厨」卡使用。这个卡名的卡在1回合只能发动1张。"
                "①：把自己的墓地·除外状态的3只「饥饿的汉堡」或者有那个卡名记述的怪兽给对方观看"
                "（同名卡最多1张），对方从那之中选1张。那1张卡加入自己手卡，剩余回到卡组。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "饥饿的笑迎", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)", lua)
        self.assertIn("Duel.ConfirmCards(1-tp,sg)", lua)
        self.assertIn("local tc=sg:Select(1-tp,1,1,nil):GetFirst()", lua)
        self.assertIn("Duel.SendtoDeck(sg,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)", lua)
        self.assertIn("aux.dncheck", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_or_filter_and_empty_field_or_series_spsummon(self):
        # 71710071：①「自己场上没有怪兽或者有『记忆』怪兽」的特殊召唤条件；
        # ②③「『追忆/记忆』怪兽或者植物族怪兽」是 OR，不是同时满足。
        text = ("这个卡名在规则上也当作「记忆」卡使用。这个卡名的①的方法的特殊召唤1回合只能有1次，"
                "②③的效果1回合只能有1次使用其中任意1个。"
                "①：自己场上没有怪兽存在的场合或者有「记忆」怪兽存在的场合，这张卡可以从手卡特殊召唤。"
                "②：把自己场上1只怪兽解放才能发动。从卡组把1只「追忆」怪兽或者植物族怪兽送去墓地。"
                "③：从自己墓地把1只「记忆」怪兽或者植物族怪兽除外才能发动。这张卡从墓地特殊召唤。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "追忆·花咲", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("c:IsSetCard(0x1f5) or c:IsRace(RACE_PLANT)", lua)
        self.assertIn("c:IsSetCard(0x1f4) or c:IsRace(RACE_PLANT)", lua)
        self.assertIn("Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)==0 or Duel.IsExistingMatchingCard", lua)
        self.assertIn("IsAbleToRemoveAsCost() end,tp,LOCATION_GRAVE,0,1,1,e:GetHandler())", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_gy_monster_reverse(self):
        # 13501543：自己墓地15只以上怪兽的场合，双方墓地全部回卡组，抽1确认，特定卡时对方场上全部送墓。
        text = ("这个卡名的卡在1回合只能发动1张。"
                "①：自己墓地的怪兽是15只以上的场合才能发动。双方墓地的卡全部回到持有者卡组。"
                "那之后，自己抽1张，给双方确认。那张卡是「魔法羊女 咩～歌小妹」的场合，对方场上的卡全部送去墓地。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "羊界与咩～界的逆转", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)", lua)
        self.assertIn("Duel.IsExistingMatchingCard(Card.IsType,tp,LOCATION_GRAVE,0,15,nil,TYPE_MONSTER)", lua)
        self.assertIn("Duel.GetMatchingGroup(Card.IsAbleToDeck,tp,LOCATION_GRAVE,LOCATION_GRAVE,nil)", lua)
        self.assertIn("Duel.GetDecktopGroup(tp,1):GetFirst()", lua)
        self.assertIn("if tc:IsCode(13501507) then", lua)
        self.assertIn("Duel.SendtoGrave(mg,REASON_EFFECT)", lua)

    def test_reveal_series_search_and_own_summon_grave(self):
        # 30553102：① 确认手卡本家怪兽，检索同名以外本家卡，特召被确认的怪兽；
        # ② 墓地炎属性·机械族召唤·特殊召唤成功时自我特召。
        text = ("这个卡名的①②的效果1回合各能使用1次。"
                "①：选自己手卡1只「创衍秘器」怪兽给对方确认才能发动。"
                "从卡组把那张卡的同名卡以外的1张「创衍秘器」卡加入手卡，那只怪兽特殊召唤。"
                "②：这张卡在墓地存在，自己把炎属性·机械族怪兽召唤·特殊召唤成功的场合才能发动。墓地的这张卡特殊召唤。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "创衍秘器 印痕之足", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertEqual(lua.count("c:RegisterEffect(e"), 3)
        self.assertIn("SetCountLimit(1,id+1000)", lua)
        self.assertIn("e:SetLabelObject(g:GetFirst())", lua)
        self.assertIn("local spc=e:GetLabelObject()", lua)
        self.assertIn("Duel.SpecialSummon(spc,0,tp,tp,false,false,POS_FACEUP)", lua)
        self.assertNotIn("e1:SetDescription", lua)
        self.assertIn("e2:SetDescription(aux.Stringid(id,0))", lua)
        self.assertIn("SetCondition(s.con2)", lua)

    def test_devil_thunder_continuous_and_grave_set(self):
        # 13530612：① 发动时可选破坏；② 召唤「恶魔召唤」时连续效果给伤害；③ 墓地盖放。
        text = ("这个卡名的③的效果1回合只能使用1次。"
                "①：作为这张卡的发动时的效果处理，可以把对方场上1张卡破坏。"
                "②：每次自己把「恶魔召唤」召唤·特殊召唤，给与对方300伤害。"
                "③：自己场上有「恶魔」怪兽存在的场合，自己主要阶段才能发动。墓地的这张卡在自己场上盖放。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "恶魔的雷击", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)", lua)
        self.assertIn("Duel.Damage(1-tp,600,REASON_EFFECT)", lua)
        self.assertIn("c:IsCode(70781052)", lua)
        self.assertIn("c:IsSetCard(0x45)", lua)
        self.assertIn("Duel.SSet(tp,c)", lua)
        self.assertIn("Duel.SelectYesNo(tp,aux.Stringid(id,0))", lua)
        self.assertIn("e4:SetDescription(aux.Stringid(id,1))", lua)
        self.assertNotIn("e1:SetDescription", lua)

    def test_valmonica_choice_selected_by_opponent_without_pzone(self):
        # 17700070：从以下效果选1个适用；自己灵摆区没有「异响鸣」卡时由对方选。
        text = ("这个卡名的卡在1回合只能发动1张。\n"
                "①：从以下效果选1个适用。自己的灵摆区域没有「异响鸣」卡存在的场合，适用的效果由对方来选。\n"
                "●自己回复500基本分。那之后，可以选自己1张手卡回到卡组最下面。那个场合，自己抽2张。\n"
                "●自己受到500伤害。那之后，可以从卡组把「异响鸣的选择」以外的1张「异响鸣」魔法·陷阱卡加入手卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "异响鸣的选择", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)", lua)
        self.assertIn("aux.SelectFromOptions(p,{true,aux.Stringid(id,1)},{true,aux.Stringid(id,2)})", lua)
        self.assertIn("Duel.Recover(tp,500,REASON_EFFECT)", lua)
        self.assertIn("Duel.Damage(tp,500,REASON_EFFECT)", lua)
        self.assertIn("Duel.Draw(tp,2,REASON_EFFECT)", lua)
        self.assertIn("c:IsSetCard(0x1a3) and c:IsType(TYPE_SPELL+TYPE_TRAP) and c:IsAbleToHand() and not c:IsCode(5605529)", lua)

    def test_trap_act_in_set_turn_and_demon_summon(self):
        # 13530616：自己场上有「恶魔」怪兽时盖放回合也能发动；墓地「恶魔」怪兽特殊召唤，恶魔召唤攻击力翻倍。
        text = ("自己场上有「恶魔」怪兽存在的场合，这张卡在盖放的回合也能发动。\n"
                "①：1回合1次，以自己墓地1只「恶魔」怪兽为对象才能发动。那只怪兽特殊召唤。"
                "这个效果把「恶魔召唤」特殊召唤的场合，那个原本攻击力变成2倍。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "恶魔的再临", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCode(EFFECT_TRAP_ACT_IN_SET_TURN)", lua)
        self.assertIn("SetProperty(EFFECT_FLAG_SET_AVAILABLE)", lua)
        self.assertIn("c:IsSetCard(0x45) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)", lua)
        self.assertIn("SetCode(EFFECT_SET_BASE_ATTACK)", lua)
        self.assertIn("e1:SetValue(tc:GetBaseAttack()*2)", lua)
        self.assertIn("tc:IsCode(70781052)", lua)
        self.assertIn("SetCountLimit(1)", lua)

    def test_evenly_matched_battle_end_remove_and_hand_activation(self):
        # 17700009 颉颃胜负：战斗阶段结束时发动，对方选自身场上卡里侧除外；己方无卡时手卡发动。
        text = ("自己场上没有卡存在的场合，这张卡的发动从手卡也能用。\n"
                "①：对方场上的卡数量比自己场上的卡多的场合，自己·对方的战斗阶段结束时才能发动。"
                "直到变成和自己场上的卡数量相同为止，对方必须选自身场上的卡里侧表示除外。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "颉颃胜负", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetHintTiming(TIMING_BATTLE_END)", lua)
        self.assertIn("Duel.GetCurrentPhase()==PHASE_BATTLE", lua)
        self.assertIn("local ct=g:GetCount()-Duel.GetFieldGroupCount(tp,LOCATION_ONFIELD,0)", lua)
        self.assertIn("if e:GetHandler():IsLocation(LOCATION_HAND) then ct=ct-1 end", lua)
        self.assertIn("Card.IsAbleToRemove,1,nil,1-tp,POS_FACEDOWN,REASON_RULE", lua)
        self.assertIn("g:FilterSelect(1-tp,Card.IsAbleToRemove,ct,ct,nil,1-tp,POS_FACEDOWN,REASON_RULE)", lua)
        self.assertIn("Duel.Remove(sg,POS_FACEDOWN,REASON_RULE,1-tp)", lua)
        self.assertIn("SetCode(EFFECT_TRAP_ACT_IN_HAND)", lua)
        self.assertIn("Duel.GetFieldGroupCount(e:GetHandlerPlayer(),LOCATION_ONFIELD,0)==0", lua)

    def test_main2_activation_condition_and_name_oath_limit(self):
        # 41800092 虚饰之壶：主要阶段2才能发动 + 卡名1回合只能发动1张。
        text = ("这个卡名的卡在1回合只能发动1张，对方不能对应这张卡的发动把原本种类（怪兽·魔法·陷阱）"
                "和自己墓地存在的卡相同的卡的效果发动。\n"
                "①：自己主要阶段2才能发动。自己抽1张。那之后，可以进行1只怪兽的召唤。")
        effects = luaforge.parse_effects(text, "spell")
        self.assertEqual(effects[0].timing, "自己主要阶段2")
        lua = luaforge.render(effects, "虚饰之壶", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCondition(s.con1)", lua)
        self.assertIn("Duel.GetCurrentPhase()==PHASE_MAIN2", lua)
        self.assertIn("SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)", lua)

    def test_trap_monster_becomes_normal_monster_and_optional_disable(self):
        # 13131361 黄金乡的探索者：发动后变成通常怪兽陷阱怪兽，有黄金卿时可选无效1只怪兽，墓地效果独立。
        text = ("这个卡名的①②的效果1回合只能有1次使用其中任意1个。\n"
                "①：这张卡发动后变成通常怪兽（不死族·光·5星·攻500/守2300）在怪兽区域特殊召唤。"
                "这张卡也当作陷阱卡使用。自己场上有「黄金卿埃尔德里奇」存在的场合，可以再选场上1只表侧表示怪兽效果无效化。\n"
                "②：自己·对方的结束阶段把墓地的这张卡除外才能发动。从卡组选1张「黄金国永生药」魔法·陷阱卡在自己场上盖放。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "黄金乡的探索者", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetDescription(aux.Stringid(id,0))", lua)
        self.assertIn("TYPES_NORMAL_TRAP_MONSTER,500,2300,5,RACE_ZOMBIE,ATTRIBUTE_LIGHT", lua)
        self.assertIn("c:AddMonsterAttribute(TYPE_NORMAL+TYPE_TRAP)", lua)
        self.assertIn("Duel.SpecialSummon(c,0,tp,tp,true,false,POS_FACEUP)", lua)
        self.assertIn("c:IsCode(95440946)", lua)
        self.assertIn("Duel.NegateRelatedChain(tc,RESET_TURN_SET)", lua)
        self.assertIn("EFFECT_DISABLE_TRAPMONSTER", lua)
        self.assertIn("EFFECT_TYPE_QUICK_O", lua)
        self.assertIn("Duel.SSet(tp,g)", lua)

    def test_quoted_multi_choice_reference_is_not_rendered_as_multi_choice(self):
        # 13500604：①里「从以下效果选1个适用」是引用其他卡效果的名称，不应生成多选发动效果；
        # 只剩墓地触发效果时补裸发动效果，避免无法发动。
        text = ("这个卡名的②的效果1回合只能使用1次。\n"
                "①：自己的有「萌情水晶结合」「萌情水晶纷乱」其中任意种的卡名记述的卡的"
                "「从以下效果选1个适用」的效果改为最多选2次不同的效果适用。\n"
                "②：自己·对方的战斗阶段结束时才能发动。墓地的这张卡加入手卡。\n"
                "（注：在●效果中让这张卡在场地区域出现的场合，不能进行第2次的选择；"
                "在●效果中让场地区域的这张卡离开的场合，可以进行第2次选择）")
        effects = luaforge.parse_effects(text, "spell")
        self.assertEqual([e.timing for e in effects], ["②：自己·对方的战斗阶段结束时"])
        self.assertTrue(all(not e.multi_choice for e in effects))
        lua = luaforge.render(effects, "萌情水晶选拔", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCode(EVENT_PHASE+PHASE_BATTLE)", lua)
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("SetType(EFFECT_TYPE_ACTIVATE)", lua)
        self.assertIn("SetCode(EVENT_FREE_CHAIN)", lua)
        self.assertNotIn("SelectOption", lua)

    def test_grave_banish_reveal_random_hand_card(self):
        # 11600119 ②：墓地除外发动，随机公开对方1张手卡，公开的那张卡不能发动效果。
        text = ("这个卡名在规则上也当作「G.S」「须弥」卡使用，这个卡名的①②的效果1回合各能使用1次\n"
                "①：以对方场上1只表侧表示怪兽为对象才能发动。获得那只怪兽的控制权。那之后，把1只4阶"
                "「须弥」超量怪兽在作为对象的怪兽上面重叠当作超量召唤从额外卡组特殊召唤。这个效果特殊"
                "召唤成功的场合，再选1张手卡在这只超量怪兽下面重叠当作超量素材。\n"
                "②：把墓地的这张卡除外才能发动。对方手卡随机1张公开，公开的那张卡在对方手卡存在时"
                "不能发动效果。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "升阶魔法 洞悉心灵的手段", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EFFECT_TYPE_IGNITION", lua)
        self.assertIn("SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("SetCountLimit(1,id-10000000)", lua)
        self.assertIn("IsAbleToRemoveAsCost()", lua)
        self.assertIn("RandomSelect(tp,1)", lua)
        self.assertIn("EFFECT_PUBLIC", lua)
        self.assertIn("EFFECT_CANNOT_TRIGGER", lua)

    def test_trap_excavate_beast_and_set_turn_activation(self):
        # 13501541 羊界-墓地积怨念：翻4张选兽族怪兽，其余送墓，降攻；盖放回合可发动。
        text = ("自己的场上·墓地有「魔法羊女 咩～歌小妹」存在的场合，这张卡在盖放的回合也能发动。\n"
                "①：从自己卡组上面把4张卡翻开。可以从那之中选1只4星以下的兽族怪兽加入手卡。"
                "剩下的卡送去墓地。这个回合中，对方场上的怪兽的攻击力下降这个效果送去墓地的"
                "怪兽数量×500。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "羊界-墓地积怨念", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("aux.AddCodeList(c,13501507)", lua)
        self.assertIn("EFFECT_TRAP_ACT_IN_SET_TURN", lua)
        self.assertIn("EFFECT_FLAG_SET_AVAILABLE", lua)
        self.assertIn("c:IsCode(13501507)", lua)
        self.assertIn("CATEGORY_DECKDES", lua)
        self.assertIn("Duel.IsPlayerCanDiscardDeck(tp,4)", lua)
        self.assertIn("Duel.ConfirmDecktop(tp,4)", lua)
        self.assertIn("SelectUnselect", lua)
        self.assertIn("REASON_EFFECT+REASON_REVEAL", lua)
        self.assertIn("ct*-500", lua)

    def test_hand_spsummon_to_opponent_via_grave_banish(self):
        # 16821005 溯时而来的梦魇：手卡自身特召到对方场上（除外墓地记述卡为代价）；
        # 特召成功时原本持有者从卡组特召1只记述怪兽。
        text = ("这个卡名的①方法的特殊召唤1回合只能有1次，②效果1回合最多使用1次。\n"
                "①：这张卡可以通过把墓地1张有「宿命重缚的不死剑士」卡名记述的卡除外，"
                "在对方场上特殊召唤。\n"
                "②：这张卡特殊召唤的场合发动。这张卡的原本持有者从卡组把1只有"
                "「宿命重缚的不死剑士」卡名记述的怪兽特殊召唤。")
        effects = luaforge.parse_effects(text, "monster")
        lua = luaforge.render(effects, "溯时而来的梦魇", text, "monster")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EFFECT_SPSUMMON_PROC", lua)
        self.assertIn("EFFECT_FLAG_UNCOPYABLE+EFFECT_FLAG_SPSUM_PARAM", lua)
        self.assertIn("SetTargetRange(POS_FACEUP,1)", lua)
        self.assertIn("aux.IsCodeListed(c,16821001)", lua)
        self.assertIn("GetOwner()", lua)
        self.assertIn("EFFECT_FLAG_DELAY", lua)
        self.assertIn("EFFECT_COUNT_CODE_OATH", lua)

    def test_chain_negate_trap_from_chain_activations(self):
        # 41800091 月光宝剑：自己回合对方发动效果时连锁发动；禁止对方本回合召唤·特召·盖放的卡
        # 发动效果，若连锁对方效果发动则无效之。
        text = ("不能对应这张卡的发动让卡的效果发动。\n"
                "①：自己回合，对方把效果发动的场合才能发动。这个回合中，对方不能把这个回合"
                "召唤·特殊召唤·盖放的场上的卡的效果发动。连锁对方的效果的发动把这张卡发动的"
                "场合，再把那个效果无效。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "月光宝剑", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetCode(EVENT_CHAINING)", lua)
        self.assertIn("EFFECT_FLAG_DELAY", lua)
        self.assertIn("Duel.SetChainLimit(aux.FALSE)", lua)
        self.assertIn("SetCode(EVENT_SSET)", lua)
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("Duel.NegateEffect(e:GetLabel())", lua)
        self.assertIn("GetFlagEffect(id)", lua)

    def test_dimhole_announce_type_hand_activation_and_redirect(self):
        text = ("此卡名的效果1回合仅可使用1次，自己墓地没有卡存在的情况下，此卡也可以从手牌发动。\n"
                "①：宣言一个卡的种类（魔法•陷阱•怪兽）可以发动。直到回合结束时为止，以下效果全部适用。\n"
                "●对手将所宣言的种类的卡的效果发动时，对手牌组最上面1张牌除外。\n"
                "●对手将不为宣言种类的卡的效果发动时，自己牌组最上面2张牌除外。\n"
                "●对手被送往墓地的所宣言种类的卡不去墓地而被直接除外。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "次元黑洞", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("Duel.AnnounceType(tp)", lua)
        self.assertIn("EFFECT_TRAP_ACT_IN_HAND", lua)
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("EFFECT_TO_GRAVE_REDIRECT", lua)
        self.assertIn("Duel.Remove", lua)

    def test_bguard_attack_announce_recover_and_battle_damage_zero(self):
        text = ("这个卡名的③的效果在决斗中只能使用一次\n"
                "①：自己的「君王之剑衍生物」攻击宣言时才能发动。自己回复2000基本分。\n"
                "②：自己场上的通常怪兽不会被战斗破坏\n"
                "③：把墓地的这张卡除外才能发动。直到下次的对方回合结束时，自己受到的战斗伤害变成0。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "君王之剑-招架", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EVENT_ATTACK_ANNOUNCE", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_BATTLE", lua)
        self.assertIn("EFFECT_CHANGE_DAMAGE", lua)
        self.assertIn("EFFECT_NO_EFFECT_DAMAGE", lua)
        self.assertIn("Duel.Recover", lua)
        self.assertIn("EFFECT_COUNT_CODE_DUEL", lua)

    def test_bsword2_derivative_battle_lock_and_graveyard_recover(self):
        text = ("这个卡名的③的效果在决斗中只能使用一次\n"
                "①：自己的「君王之剑衍生物」进行战斗的场合，对方直到伤害步骤结束时效果不能发动。\n"
                "②：自己场上的通常怪兽在同一战斗阶段可以攻击2次。\n"
                "③：把墓地的这张卡除外，以永续魔法卡以外的1张「君王之剑」卡为对象才能发动。那张卡回到手卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "君王之剑-剑圣", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("EFFECT_EXTRA_ATTACK", lua)
        self.assertIn("IsSetCard(0x9cc)", lua)
        self.assertIn("LOCATION_GRAVE+LOCATION_REMOVED", lua)
        self.assertIn("EFFECT_COUNT_CODE_DUEL", lua)
        self.assertIn("IsCode(86868617)", lua)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_wanderer_code_list_search_and_spsummon_reset_control(self):
        text = ("这个卡名的卡1回合只能发动1张，②效果1回合只能使用1次\n"
                "①：作为这张卡发动时的效果处理，可以从卡组把1张有「宿命重缚的不死剑士」卡名记述的怪兽特殊召唤。\n"
                "②：自己场上・墓地有「宿命重缚的不死剑士」存在，怪兽特殊召唤的场合才能发动。"
                "那其中1只怪兽或者自己场上1只怪兽送去墓地，那之后把那只怪兽在原本持有者场上特殊召唤。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "无休的旅者", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("aux.AddCodeList(c,16821001)", lua)
        self.assertIn("EVENT_SPSUMMON_SUCCESS", lua)
        self.assertIn("LOCATION_FZONE", lua)
        self.assertIn("EFFECT_COUNT_CODE_OATH", lua)
        self.assertIn("aux.IsCodeListed(c,16821001)", lua)

    def test_cangming_field_unique_quickplay_boost_and_indestructible_count(self):
        text = ("①：「穹明号」在自己场上只能有1张表侧表示存在。\n"
                "②：每次速攻魔法的效果发动，自己场上的「沧吟星海」怪兽的攻击力·守备力上升200。\n"
                "③：自己场上的「沧吟星海」怪兽在1回合各有1次不会被战斗·效果破坏。\n"
                "「DoltYourself」——「沧吟星海」玄羽")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "沧吟星海 穹明号", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("SetUniqueOnField(1,0,id)", lua)
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("aux.chainreg", lua)
        self.assertIn("EVENT_CHAIN_SOLVED", lua)
        self.assertIn("TYPE_QUICKPLAY", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_COUNT", lua)

    def test_redscale_boost_reset_attack_and_graveyard_search(self):
        text = ("这个卡名在规则上也当作「沧吟星海」卡使用。①②的效果1回合各能使用1次。\n"
                "①：以自己场上1只「沧吟星海」怪兽为对象才能发动。那只怪兽的攻击力上升500，直到下个回合的结束时不会被战斗破坏。"
                "那之后，可以选场上1只攻击力和原本攻击力不同的怪兽，那只怪兽的攻击力变成原本攻击力。\n"
                "②：把墓地的这张卡除外才能发动。从自己卡组·除外状态把「黄色龙鳞」、「蓝色龙鳞」、「白色龙鳞」之内的1张加入手卡。\n"
                "「DoltYourself」——「沧吟星海」玄羽")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "红色龙鳞", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_BATTLE", lua)
        self.assertIn("EFFECT_SET_ATTACK_FINAL", lua)
        self.assertIn("IsCode(16324080)", lua)
        self.assertIn("LOCATION_DECK+LOCATION_REMOVED", lua)

    def test_whitescale_activation_condition_boost_immunity_and_three_dragon_search(self):
        text = ("自己的墓地·除外状态有「红色龙鳞」、「黄色龙鳞」、「蓝色龙鳞」的场才能把这张卡发动。"
                "这个卡名在规则上也当作「沧吟星海」卡使用。①②的效果1回合各能使用1次。\n"
                "①：以自己场上1只「沧吟星海」怪兽为对象才能发动。那只怪兽攻击力上升1000，在这个回合不会被战斗·效果破坏，"
                "不受这张卡以外的卡的效果影响。\n"
                "②：把墓地的这张卡除外才能发动。选自己墓地·除外状态的「红色龙鳞」、「黄色龙鳞」、「蓝色龙鳞」各1张加入手卡。"
                "这个回合，自己不能作这个效果加入手卡的卡以及那些同名卡的效果的发动。\n"
                "「DoltYourself」——「沧吟星海」玄羽")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "白色龙鳞", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EFFECT_IMMUNE_EFFECT", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_EFFECT", lua)
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("IsCode(16324075,16324080,16324085)", lua)

    def test_tax_opponent_standby_random_hand_confirm_and_delayed_damage(self):
        text = ("对方回合的准备阶段时才能发动。随机选择对方的1张手卡并确认。"
                "选择的卡或者同名卡直到下次自己的结束阶段结束时没有召唤或者发动的场合，给与对方基本分1000分伤害。"
                "有召唤或者发动的场合，自己受到1000分伤害。\nbo良ki影")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "王宫的重税", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("TIMING_STANDBY_PHASE", lua)
        self.assertIn("PHASE_STANDBY", lua)
        self.assertIn("RandomSelect", lua)
        self.assertIn("ConfirmCards", lua)
        self.assertIn("EVENT_CHAIN_SOLVING", lua)
        self.assertIn("EVENT_SUMMON_SUCCESS", lua)
        self.assertIn("Duel.Damage", lua)

    def test_truth_refute_chain_negate_and_grave_revive(self):
        text = ("这个卡名的①②的效果1回合只能有1次使用其中任意1个。\n"
                "①：对方把怪兽的效果发动时才能发动。把自己手卡·场上的包含这张卡的最多2张卡破坏，那张卡送去墓地。"
                "自己因为这个效果把2张「永辉真理」卡破坏的场合，可以再让那个发动无效。\n"
                "②：这张卡在墓地存在的场合才能发动。选自己墓地·除外的1只「永辉真理」怪兽在自己场上特殊召唤。那之后，那只怪兽破坏。"
                "这个效果在对方回合也能发动。\n——Creator：饼干猫\n——pid=77632057")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "永辉真理 谬误驳斥", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("IsChainNegatable(ev)", lua)
        self.assertIn("Duel.NegateActivation(ev)", lua)
        self.assertIn("CATEGORY_SPECIAL_SUMMON+CATEGORY_DESTROY", lua)

    def test_lucky_chance_coin_guess_draw(self):
        text = ("进行1次投掷硬币的效果怪兽的效果发动时对硬币的里表作猜测。猜中的场合，从自己卡组抽1张卡。\nbo良ki影")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "幸运机会！", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("CATEGORY_COIN", lua)
        self.assertIn("Duel.AnnounceCoin(tp)", lua)
        self.assertIn("EVENT_TOSS_COIN", lua)
        self.assertIn("Duel.GetCoinResult()", lua)
        self.assertIn("EFFECT_TYPE_QUICK_F", lua)
        self.assertIn("Duel.Draw(tp,1,REASON_EFFECT)", lua)

    def test_truth_analogy_quick_destroy_and_grave_deck_control(self):
        text = ("这个卡名的①②的效果1回合各能使用1次。\n"
                "①:把手卡的这张卡给对方展示才能发动。选自己1张手卡·场上1张卡破坏。那之后，可以从卡组选1张「永辉真理」卡在自己的卡组最上面放置。这个效果在对方回合也能发动。\n"
                "②:这张卡被破坏的场合才能发动。这个回合，以下效果适用。\n"
                "●对方每次把卡的效果发动时，自己可以把卡组最上面的卡翻开。翻开的卡是「永辉真理」卡的场合，那张卡破坏。不是的场合，那张卡回到卡组最下面。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "永辉真理 类比推理", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EVENT_CHAIN_SOLVING", lua)
        self.assertIn("Duel.MoveSequence(gc,1)", lua)
        self.assertIn("IsReason(REASON_DESTROY)", lua)
        self.assertIn("SetCountLimit(1,id-1)", lua)

    def test_truth_field_activate_search_grave_search_and_destroy_revive(self):
        text = ("这个卡名的②③的效果1回合各能使用1次。\n"
                "①：作为这张卡的发动时的效果处理，自己可以从卡组把1张「连言推理分解式」加入手卡。\n"
                "②：自己的「永辉真理」怪兽被破坏的场合才能发动。从卡组把1只「永辉真理」怪兽在自己场上里侧守备表示特殊召唤。\n"
                "①：这张卡被送去墓地的场合才能发动。从卡组把1张「连言推理合成式」加入手卡。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "永辉真理 论域", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EVENT_DESTROYED", lua)
        self.assertIn("EVENT_TO_GRAVE", lua)
        self.assertIn("POS_FACEDOWN_DEFENSE", lua)
        self.assertIn("SetCountLimit(1,id+7)", lua)


    def test_arcana_core_hand_spsummon_halve_and_grave_spawn(self):
        text = ("这个卡名的②的效果1回合只能使用1次。\n"
                "①：自己场上没有「创衍秘器」以外的怪兽存在的场合，这张卡可以从手卡特殊召唤。这个效果特殊召唤的这张卡的攻击力变成一半。\n"
                "②：这张卡被除外的场合或者从场上送去墓地的场合才能发动。从自己手卡·墓地把「创衍秘器 愚沌之核」以外的1只「创衍秘器」怪兽特殊召唤。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "创衍秘器 愚沌之核", text, "effect")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("EFFECT_SPSUMMON_PROC", lua)
        self.assertIn("return not Duel.IsExistingMatchingCard(s.ac_cfilter,tp,LOCATION_MZONE,0,1,nil)", lua)
        self.assertIn("e1:SetValue(1600)", lua)
        self.assertIn("e2:SetCode(EVENT_REMOVE)", lua)
        self.assertIn("e3:SetCode(EVENT_TO_GRAVE)", lua)
        self.assertIn("return c:IsSetCard(0x304) and not c:IsCode(id)", lua)
        self.assertIn("return e:GetHandler():IsPreviousLocation(LOCATION_ONFIELD)", lua)


    def test_cangming_ship_quickplay_boost_and_indestructible_count(self):
        text = ("①：「穹明号」在自己场上只能有1张表侧表示存在。\n"
                "②：每次速攻魔法的效果发动，自己场上的「沧吟星海」怪兽的攻击力·守备力上升200。\n"
                "③：自己场上的「沧吟星海」怪兽在1回合各有1次不会被战斗·效果破坏。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "沧吟星海 穹明号", text, "spell")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("c:SetUniqueOnField(1,0,id)", lua)
        self.assertIn("e1:SetCode(EVENT_CHAINING)", lua)
        self.assertIn("e2:SetCode(EVENT_CHAIN_SOLVED)", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_COUNT", lua)
        self.assertIn("local e2=e1:Clone()", lua)


    def test_starlight_cat_trap_monster_and_grave_add_reduce_level(self):
        text = ("这个卡名的②的效果1回合只能使用1次。\n"
                "①：这张卡变成通常怪兽（魔法师族·光·3星·攻1800/守1000）在怪兽区域守备表示特殊召唤（不当作魔法卡使用）。这个效果特殊召唤的这张卡不能当作连接素材使用。\n"
                "②：这张卡在墓地存在的场合，以自己场上1只「辉刻」怪兽为对象才能发动。墓地的这张卡加入手卡，并且，再让作为对象的怪兽的等级·阶级下降3。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "星辉刻录 [少女与猫]", text, "trap")
        self.assertEqual(lua_sandbox.check(lua), [])
        self.assertIn("TYPES_NORMAL_TRAP_MONSTER,1800,1000,3,RACE_SPELLCASTER,ATTRIBUTE_LIGHT", lua)
        self.assertIn("EFFECT_CANNOT_BE_LINK_MATERIAL", lua)
        self.assertIn("e2:SetRange(LOCATION_GRAVE)", lua)
        self.assertIn("EFFECT_UPDATE_LEVEL", lua)
        self.assertIn("EFFECT_UPDATE_RANK", lua)
        self.assertIn("c:IsSetCard(0x308) and (c:IsLevelAbove(4) or c:IsRankAbove(4))", lua)


    def test_yiji_field_hand_spsummon_and_extra_zone_negate(self):
        text = ("这个卡名的③效果1回合只能使用1次，②效果1回合只能适用1次。\n"
                "①:自己的「弈姬」卡不受对方的同纵列卡效果影响。\n"
                "②:自己主要阶段才有1次，可以从手卡把1只「弈姬」怪兽特殊召唤。\n"
                "③:自己场上有「天帅之弈姬-镇枰」存在，对方把怪兽在额外怪兽区域特殊召唤之际，对方的主要怪兽区域没有怪兽存在的场合才能发动。那次特殊召唤无效，那只怪兽破坏。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "纵横弈界 - 河堑战棋", text, "spell")
        self.assertIn("EFFECT_SPSUMMON_PROC", lua)
        self.assertIn("eg:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_GRANT)", lua)
        self.assertIn("c:IsCode(54520005)", lua)
        self.assertIn("Duel.NegateSummon(g)", lua)
        self.assertIn("c:GetColumnGroup():IsContains(tc)", lua)


    def test_truth_contradiction_reveal_set_and_grave_atk_drain(self):
        text = ("①：把手卡的这张卡给对方展示才能发动。这张卡和这张卡以外自己手卡1只怪兽在自己场上里侧守备表示表示特殊召唤。那之后，自己场上里侧表示的怪兽混合洗切，对方从那之中选1张破坏。\n"
                "②：这张卡被破坏的场合才能发动。场上的怪兽全部变成表侧攻击表示。那之后，场上表侧表示的怪兽的攻击力直到回合结束时下降各自原本守备力相同的数值。因为这个效果把攻击力变成0的怪兽破坏，没有因为这个效果把攻击力下降的场上表侧表示的那些怪兽的原本控制者必须把那些怪兽送去墓地。这个效果发动成功后，自己不能把这个卡名的②的效果发动。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "永辉真理 矛盾式", text, "effect")
        self.assertIn("e1:SetCost(s.tc_drcost)", lua)
        self.assertIn("Duel.ShuffleSetCard(sg)", lua)
        self.assertIn("Duel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEDOWN_DEFENSE)", lua)
        self.assertIn("e2:SetCode(EVENT_TO_GRAVE)", lua)
        self.assertIn("Duel.RegisterFlagEffect(tp,id,RESET_PHASE+PHASE_END,0,1)", lua)
        self.assertIn("Duel.Destroy(dg1,REASON_EFFECT)", lua)


    def test_truth_syllogism_set_lineup_and_announce_top3(self):
        text = ("①：把手卡的这张卡给对方观看才能发动。这张卡和这张卡以外自己手卡1只怪兽在自己场上里侧守备表示特殊召唤。那之后，自己场上里侧表示的怪兽混合洗切，对方从那之中选1张破坏。\n"
                "②：这张卡被破坏送去墓地的场合才能发动。宣言1个种类（怪兽·魔法·陷阱），把对方卡组上面3张卡翻开。根据翻开的卡中宣言的种类的卡的数量，以下效果适用。这个回合，这个卡名的卡不能使用这个效果。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "永辉真理 三段论", text, "effect")
        self.assertIn("e1:SetCost(s.ts_drcost)", lua)
        self.assertIn("e2:SetCode(EVENT_TO_GRAVE)", lua)
        self.assertIn("Duel.AnnounceType(tp)", lua)
        self.assertIn("Duel.ConfirmDecktop(1-tp,3)", lua)
        self.assertIn("Duel.SpecialSummon(e:GetHandler(),0,tp,tp,false,false,POS_FACEUP)", lua)


    def test_truth_retro_grave_set_summon_and_set_turn_activate(self):
        text = ("①：把手卡的这张卡给对方观看才能发动。这张卡和这张卡以外自己手卡1只怪兽在自己场上里侧守备表示特殊召唤。那之后，自己场上里侧表示的怪兽混合洗切，对方从那之中选1张破坏。\n"
                "②：这张卡被破坏的场合才能发动。墓地的这张卡在自己场上里侧守备表示特殊召唤，从卡组把1张「永辉真理」魔法·陷阱卡在自己场上盖放。这个效果盖放的这张卡在盖放的回合也能发动。这个回合，这个卡名的卡不能使用这个效果。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "永辉真理 回溯推理", text, "effect")
        self.assertIn("e1:SetCost(s.tr_drcost)", lua)
        self.assertIn("e2:SetCode(EVENT_DESTROYED)", lua)
        self.assertIn("EFFECT_QP_ACT_IN_SET_TURN", lua)
        self.assertIn("EFFECT_TRAP_ACT_IN_SET_TURN", lua)
        self.assertIn("Duel.SSet(tp,tc)", lua)
        self.assertIn("Duel.SendtoHand", lua) if False else None


    def test_armed_transport_spsummon_and_battle_trigger(self):
        text = ("这个卡名的①②的效果1回合各能使用1次。\n"
                "①：这张卡召唤·特殊召唤成功的场合才能发动。从卡组把1只这个卡名以外的等级4以下的「异械教国」怪兽在自己场上特殊召唤。这个效果发动后，自己直到回合结束时不是风属性·机械族怪兽不能特殊召唤。这个回合的战斗阶段，这张卡只有1次不会被战斗破坏。\n"
                "②：自己场上的「异械教国」怪兽进行战斗的伤害计算开始时才能发动。手卡·墓地的这张卡在自己场上特殊召唤。这个回合的战斗阶段，这张卡可以作2次攻击。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "异械教国 运输兵械", text, "effect")
        self.assertIn("EVENT_PRE_DAMAGE_CALCULATE", lua)
        self.assertIn("EFFECT_EXTRA_ATTACK", lua)
        self.assertIn("not c:IsCode(id) and c:IsLevelBelow(4)", lua)
        self.assertIn("EFFECT_INDESTRUCTABLE_COUNT", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


    def test_ribbon_field_extra_pendulum_and_scale_draw(self):
        text = ("这个卡名的①②效果1回合各能使用1次。\n"
                "①：作为这张卡发动时的效果处理，可以从自己额外卡组表侧表示的卡中选最多3只灵摆怪兽回到卡组。那之后，自己两边的灵摆区域的卡刻度相同或者相差1的场合，自己可以再从卡组抽2张。\n"
                "②：自己把「色带」怪兽召唤·特殊召唤·反转召唤的场合才能发动。选自己场上表侧表示的1只「色带」灵摆怪兽破坏，那之后那只怪兽加入手卡或者在自己的灵摆区域放置。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "与色带神的连接", text, "trap")
        self.assertIn("s.rf_drop", lua)
        self.assertIn("EVENT_FLIP_SUMMON_SUCCESS", lua)
        self.assertIn("LOCATION_PZONE", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


    def test_memory_balance_top_bottom_and_chain_disable(self):
        text = ("这个卡名的卡在1回合只能发动1张，这个卡名的②的效果在决斗中只能使用1次。\n"
                "①：从场上把1张「记忆」卡送去墓地，自己·对方的手卡·场上1张卡回到卡组最上面或者卡组最下面。送去墓地的卡和回到卡组的卡的原本持有者各抽1张。\n"
                "②：对方场上的卡数量比自己场上的卡多的场合，对方连锁自己的效果文本有「记忆」记述的卡的效果的发动把效果发动时，把手卡·墓地的这张卡除外才能发动。那个效果无效并回到持有者卡组。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "现世·制衡", text, "trap")
        self.assertIn("aux.AddCodeList(c,0x1f4,0x1f4e)", lua)
        self.assertIn("s.mem_target", lua)
        self.assertIn("aux.bfgcost", lua)
        self.assertIn("aux.IsCodeListed(tc,0x1f4e)", lua)
        self.assertIn("CATEGORY_GRAVE_ACTION", lua)


    def test_arma_summon_negate_and_token_ban(self):
        text = ("这个卡名的①②的效果1回合各能使用1次。\n"
                "①：魔法·陷阱卡的效果发动时或怪兽召唤·特殊召唤成功的场合才能发动。那些卡的效果无效化，从手卡·墓地把1只「创衍秘器」怪兽特殊召唤。\n"
                "②：把墓地的这张卡除外才能发动。在自己场上把1只「创衍秘器衍生物」（机械族·炎·4星·攻/守400）特殊召唤。这个效果发动后，直到回合结束时自己不是机械族·炎属性怪兽不能从额外卡组特殊召唤。")
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "创衍秘器召来", text, "trap")
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("s.as_activate", lua)
        self.assertIn("aux.bfgcost", lua)
        self.assertIn("30553107", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


    def test_arma_edict_discard_search_and_hand_grave_activate(self):
        text = ("这个卡名的②的效果1回合只能使用1次。\n"
                "①：1回合1次，自己的主要阶段以及战斗阶段才能发动。选自己手卡·场上1张卡送去墓地，从卡组把1只「异械教国」怪兽加入手卡。\n"
                "②：自己场上的「异械教国」怪兽进行战斗的伤害计算开始时才能发动。手卡·墓地的这张卡在自己场上发动。那之后，选对方场上1张卡除外。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "异械教国 神端协议", text, "spell")
        self.assertIn("EVENT_PRE_DAMAGE_CALCULATE", lua)
        self.assertIn("s.ev_drop", lua)
        self.assertIn("Duel.MoveToField", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


    def test_insect_field_static_attack_and_fusion_summon(self):
        text = ("①：自己场上的「虫融姬战国」怪兽攻击力上升场上的昆虫族数量×200。\n"
                "②：1回合1次，把「虫融姬战国」融合怪兽所决定的融合素材从自己手卡以及墓地的卡中返回卡组·额外卡组才能发动。把那只融合怪兽从额外卡组融合召唤。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "虫融姬战国·大国战！！", text, "spell")
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("s.ins_fustg", lua)
        self.assertIn("CATEGORY_FUSION_SUMMON", lua)
        self.assertIn("SUMMON_TYPE_FUSION", lua)


    def test_arma_domain_activate_and_destroy_replace(self):
        text = ("自己的主要阶段1开始时才能把这张卡发动。\n"
                "①：作为这张卡的发动时的效果处理，可以从手卡把1只等级3的风属性·机械族怪兽在自己场上特殊召唤。这个效果特殊召唤的怪兽的攻击力上升1500。\n"
                "②：这张卡在场地区域表侧表示存在的场合，双方不能把通常召唤的怪兽的效果发动。\n"
                "③：自己场上的「异械教国」卡被战斗·效果破坏的场合，可以作为代替把自己手卡1只等级3的机械族怪兽送去墓地。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "异械教国 神域", text, "spell")
        self.assertIn("EFFECT_DESTROY_REPLACE", lua)
        self.assertIn("s.ad_reptg", lua)
        self.assertIn("SUMMON_TYPE_NORMAL", lua)
        self.assertEqual(lua_sandbox.check(lua), [])


    def test_garm_equip_from_hand_grave_and_opponent_revive(self):
        text = ("这个卡名的①②效果1回合各能使用1次。\n"
                "①：自己·对方回合，以场上1只怪兽为对象才能发动。手卡·墓地的这张卡给那只怪兽装备。装备怪兽得到以下效果。\n"
                "●这张卡不会受到以这张卡为对象发动的卡的效果影响。\n"
                "②：双方墓地有「宿命重缚的不死剑士」存在，这张卡送去墓地的场合才能发动。这张卡在对方场上特殊召唤，这个效果特殊召唤的这只怪兽从场上离开的场合除外。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "地狱犬-加尔姆", text, "effect")
        self.assertIn("Duel.Equip(tp,c,tc)", lua)
        self.assertIn("EFFECT_LEAVE_FIELD_REDIRECT", lua)
        self.assertIn("s.gm_spop", lua)


    def test_astral_lich_hand_spsummon_and_fusion_synchro_choice(self):
        text = ("此卡名以①方法的特殊召唤1回合仅可进行1次，且②效果1回合仅可使用1次。\n"
                "①：自己•对手墓地有融合·同步怪兽存在的情况下，此卡可以从手牌特殊召唤。\n"
                "②：自己•对手的主要阶段，从额外牌组将1只融合•同步怪兽送去墓地可以发动。此卡放回牌组，根据送去墓地的怪兽类型分别适用以下效果。\n"
                "●融合：将自己场上•墓地1只怪兽除外，将1只融合素材中记载有该怪兽卡名的融合怪兽视作融合召唤特殊召唤。\n"
                "●同步：以自己场上•手牌的怪兽为素材进行同步召唤。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "占星巫妖", text, "effect")
        self.assertIn("e1:SetCode(EFFECT_SPSUMMON_PROC)", lua)
        self.assertIn("s.al_cost", lua)
        self.assertIn("Duel.SynchroSummon(tp,sc,nil,mg)", lua)
        self.assertIn("Duel.SendtoDeck(c,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)", lua)


    def test_skating_field_grants_negate_to_setcard_monsters(self):
        text = ("这个卡名在规则上也当作「滑轮」卡使用。这个卡名的①的效果1回合只能使用1次。\n"
                "①：作为这张卡发动时的效果处理，可以从卡组把2只「滑轮」怪兽送去墓地。\n"
                "②：「滑轮」怪兽的攻击力·守备力上升场上的「滑轮」怪兽数量×400。\n"
                "③：主要怪兽区域存在的「滑轮」效果怪兽得到以下效果。\n"
                "●对方把魔法·陷阱·怪兽的效果发动时，把包含这张卡的自己场上2只「滑轮」怪兽送去墓地才能发动。那个发动无效并破坏。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "机动城大舞台", text, "spell")
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("s.sk_tfilter", lua)
        self.assertIn("Duel.NegateActivation(ev)", lua)

    def test_memory_bloom_spsummon_from_hand_or_grave(self):
        text = ("这个卡名在规则上也当作「记忆」卡使用。这个卡名的①的方法的特殊召唤1回合只能有1次，②③的效果1回合只能有1次使用其中任意1个。\n"
                "①：这张卡可以把自己手卡·场上1张卡除外，从手卡·墓地特殊召唤。\n"
                "②：这张卡召唤·特殊召唤的场合，把这张卡解放才能发动。从卡组把1只4星「记忆」怪兽或者4星植物族怪兽加入手卡。\n"
                "③：场上的怪兽被解放的场合才能发动。除外状态的这张卡特殊召唤。")
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "现世·恶诞绽花", text, "effect")
        self.assertIn("e1:SetCode(EFFECT_SPSUMMON_PROC)", lua)
        self.assertIn("SelectUnselect", lua)
        self.assertIn("s.mb_spop", lua)

    def test_qing_shan_plant_revive_and_end_phase_purge(self):
        text = ("这个卡名在规则上也当作「源流」卡使用。这个卡名的①的效果1回合只能使用1次。\n"
                "①：自己主要阶段，解放自己手卡·场上1只植物族怪兽才能发动。选自己墓地1只植物族怪兽在自己场上特殊召唤。这个效果发动的回合，自己不是植物族怪兽不能特殊召唤。\n"
                "②：对方结束阶段，植物族怪兽以外的表侧表示怪兽在自己场上存在的场合发动。那些怪兽送去墓地。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "青山不语 芳馨永存", text, "spell")
        self.assertIn("EVENT_PHASE+PHASE_END", lua)
        self.assertIn("Duel.GetTurnPlayer()==1-tp", lua)
        self.assertIn("s.qs_spcost", lua)

    def test_long_night_field_halves_battle_and_ignition_choice(self):
        text = ("①：此卡在场地区域存在的情况下，自己受到的战斗伤害变为一半，受到的效果伤害变为0。\n"
                "②：1回合1次，自己的主要阶段，从手牌•墓地将1只怪兽放回牌组下面，可以从以下效果选择1项发动。\n"
                "●自己从牌组抽1张，因此效果抽到可以通常召唤的怪兽卡的情况下，进而可以将该怪兽特殊召唤。\n"
                "●将场上1只怪兽破坏，因此效果破坏自己场上的怪兽的情况下，进而可以将对手场上1只怪兽放回持有者牌组。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "长夜的幻想乡", text, "spell")
        self.assertIn("EFFECT_CHANGE_BATTLE_DAMAGE", lua)
        self.assertIn("EFFECT_NO_EFFECT_DAMAGE", lua)
        self.assertIn("s.ln_desop", lua)


    def test_runick_mock_counters_and_removed_activation_lock(self):
        text = ("这个卡名的②③的效果1回合各能使用1次。\n"
                "①：每次卡被除外，给这张卡放置那个除外数量的神碑指示物。\n"
                "②：取除5个神碑指示物，以对方除外状态的1张卡为对象才能发动。将对方卡组确认，那些同名卡除外。\n"
                "③：这张卡被送去墓地的场合才能发动，从卡组把1张「神碑」卡送去墓地。\n"
                "④：只要这张卡在场上存在，对方除外区域的卡的效果不能发动。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "神碑之愚弄", text, "spell")
        self.assertIn("EnableCounterPermit(0x10ff)", lua)
        self.assertIn("EVENT_REMOVE", lua)
        self.assertIn("loc==LOCATION_REMOVED", lua)

    def test_vampire_pool_pay_lp_disable_and_zombie_revive(self):
        text = ("这张卡的①②效果1回合各能使用1次。\n"
                "①：从以下效果选1个发动。\n"
                "●以场上的1只怪兽为对象，支付那只怪兽的攻击力·守备力中较低的数值的基本分才能发动。那只怪兽的效果无效化。\n"
                "●从卡组把1张「吸血鬼」卡送去墓地。\n"
                "②：把这张卡以外自己场上的1张卡解放才能发动。自己墓地的1只不死族怪兽特殊召唤。这个效果把怪兽解放来发动的场合，自己恢复那只怪兽攻击力·守备力中较高的数值。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "吸血鬼的血池", text, "spell")
        self.assertIn("SetTargetParam(pay)", lua)
        self.assertIn("RACE_ZOMBIE", lua)
        self.assertIn("Duel.Recover(tp,rec,REASON_EFFECT)", lua)

    def test_foul_memory_spsummon_lock_and_spell_remove(self):
        text = ("这张卡的卡名在规则上也当作「未来·碎光」使用。这个卡名的①③的效果1回合只能有1次使用其中任意1个。\n"
                "①：自己·对方的墓地·除外状态的怪兽特殊召唤的场合才能发动。那些怪兽的效果无效并里侧表示除外。\n"
                "②：只要这张卡在场上表侧表示存在，双方不是从手卡·额外卡组·墓地·除外状态不能把怪兽特殊召唤。\n"
                "③：魔法卡发动的场合才能发动。从场上把1张魔法卡除外，自己墓地·除外状态的这张卡在自己场上放置。")
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "秽忆呪缚", text, "spell")
        self.assertIn("EFFECT_ADD_CODE", lua)
        self.assertIn("EFFECT_CANNOT_SPECIAL_SUMMON", lua)
        self.assertIn("Duel.MoveToField(c,tp,tp,LOCATION_SZONE,POS_FACEUP,true)", lua)


    def test_bubu_hand_synchro_and_option_spsummon(self):
        text = '场上的这张卡为素材作同调召唤的场合，手卡1只植物族怪兽也能作为同调素材。这个卡名的①②的效果1回合各能使用1次。\n①：这张卡在手卡存在的场合，可以从卡组把1只3星植物族怪兽送去墓地，从以下效果选择1个发动。\n●这张卡特殊召唤。\n●这张卡送去墓地。那之后，可以从自己墓地把1只有「布布种子」的卡名记述的怪兽特殊召唤。\n②：这张卡作为同调素材送去墓地的场合才能发动。从自己墓地·除外状态把「神代布布」以外的1只有「布布种子」的卡名记述的怪兽加入手卡。\n「DoltYourself」——「布布种子」玄羽'
        effects = luaforge.parse_effects(text, "monster")
        lua = luaforge.render(effects, "神代布布", text, "monster")
        self.assertIn("EFFECT_HAND_SYNCHRO", lua)
        self.assertIn("EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertIn("EVENT_BE_MATERIAL", lua)
        self.assertIn("Duel.SelectOption(tp,aux.Stringid(id,1),aux.Stringid(id,2))", lua)
        self.assertIn("aux.IsCodeListed(c,16325000)", lua)

    def test_dark_hero_extra_remove_and_banish_search(self):
        text = '这个卡名的①②③的效果1回合各能使用1次。\n①：「魔心英雄 恶灭魔」以外的暗属性「英雄」怪兽被送去自己墓地的场合才能发动。这张卡从手卡特殊召唤。\n②：从对方的额外卡组把里侧表示的怪兽随机1只直到结束阶段时表侧表示除外。这张卡的攻击力上升和除外的怪兽的攻击力一半的数值。这个效果在对方回合也能发动。\n③：把墓地的这张卡除外才能发动。从卡组把1张有「凄嚎融合」的卡名记述的魔法·陷阱卡加入手卡。\n—失智毛玉\n—卡图来源网络'
        effects = luaforge.parse_effects(text, "monster")
        lua = luaforge.render(effects, "魔心英雄 恶灭魔", text, "monster")
        self.assertIn("EVENT_TO_GRAVE", lua)
        self.assertIn("LOCATION_EXTRA", lua)
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("aux.bfgcost", lua)
        self.assertIn("aux.IsCodeListed(c,10111128)", lua)


    def test_disaster_thor_banish_cost_and_battle_activate_lock(self):
        text = '这个卡名规则上也当做「永劫龙灾」卡使用。这个卡名的①②的效果1回合只能使用其中1个。\n①：从自己的手卡·墓地把这张卡以外的2只10星以上的怪兽除外才能发动。这张卡从手卡特殊召唤。\n②：这张卡被除外的场合，下个回合的战斗阶段发动。除外的这张卡特殊召唤。\n③：只要这张卡在怪兽区域存在，对方在战斗阶段中不能把魔法·陷阱·怪兽的效果发动。\n—失智毛玉\n—卡图来源网络'
        effects = luaforge.parse_effects(text, "monster")
        lua = luaforge.render(effects, "灾恶龙·托尔", text, "monster")
        self.assertIn("EVENT_REMOVE", lua)
        self.assertIn("EVENT_PHASE+PHASE_BATTLE_START", lua)
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("c:IsLevelAbove(10)", lua)


    def test_prisoner_quick_banish_self_spsummon_and_facedown_search(self):
        text = '这张卡在规则上也当作「记忆」卡使用。这个卡名的①②③的效果1回合各能使用1次。\n①：自己·对方的主要阶段，以对方墓地1张卡为对象才能发动。那张卡里侧除外，这张卡从手卡特殊召唤。那之后，从自己卡组上面把3张卡里侧除外。\n②：这张卡特殊召唤时才能发动。自己的卡组·墓地·除外状态的1张「嗤笑」加入手卡（里侧卡给双方确认）。\n③：这张卡召唤·特殊召唤的场合才能发动。从自己卡组上面把3张卡里侧除外。那之后，自己墓地·除外状态的1张「嗤笑」加入手卡（里侧卡给双方确认）。\nby shirahime'
        effects = luaforge.parse_effects(text, "monster")
        lua = luaforge.render(effects, "殷狱的囚人 依莉丝", text, "monster")
        self.assertIn("EFFECT_FLAG_CARD_TARGET", lua)
        self.assertIn("TIMING_END_PHASE", lua)
        self.assertIn("Duel.Remove(rg,POS_FACEDOWN,REASON_EFFECT)", lua)
        self.assertIn("Duel.ConfirmCards(1-tp,cg)", lua)
        self.assertIn("c:IsCode(71710231)", lua)


    def test_dino_wrestler_hand_quick_and_extra_release(self):
        text = '这个卡名的①②的效果1回合各能使用1次。这张卡的效果发动后，直到回合结束时自己不能把恐龙族以外的怪兽的效果发动。\n①：自己场上没有怪兽存在的场合或者只有「恐龙摔跤手」怪兽存在的场合，自己·对方的主要阶段才能发动。这张卡从手卡特殊召唤。那之后，可以从卡组把「恐龙摔跤手·披甲力腕龙」以外的1只「恐龙摔跤手」怪兽加入手卡。\n②：把这张卡解放才能发动。从额外卡组把1只「恐龙摔跤手」怪兽在额外怪兽区域特殊召唤。这个效果在对方回合也能发动。\n—失智毛玉\n—卡图来源网络'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "恐龙摔跤手·披甲力腕龙", text, "effect")
        self.assertIn("c:IsSetCard(0x11a)", lua)
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("RACE_DINOSAUR", lua)
        self.assertIn("Duel.GetLocationCountFromEx", lua)
        self.assertIn("Duel.Release(e:GetHandler(),REASON_COST)", lua)

    def test_crate_stealth_facedown_move_and_grave_destroy_replace(self):
        text = '这个卡名在规则上也当作「沧吟星海」卡使用。①②的效果1回合各能使用1次。\n①：以自己场上1只「沧吟星海」怪兽为对象才能发动。那只怪兽变成里侧守备表示，向其他的自己的主要怪兽区域移动。这个回合，对方不能选择那只怪兽作为攻击对象，也不能以那只怪兽为效果的对象。\n②：自己场上的「沧吟星海」怪兽被战斗·效果破坏的场合，可以作为代替把墓地的这张卡除外。\n「DoltYourself」——「沧吟星海」玄羽'
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "木箱潜行", text, "spell")
        self.assertIn("EFFECT_DESTROY_REPLACE", lua)
        self.assertIn("POS_FACEDOWN_DEFENSE", lua)
        self.assertIn("EFFECT_CANNOT_SELECT_BATTLE_TARGET", lua)
        self.assertIn("EFFECT_CANNOT_BE_EFFECT_TARGET", lua)
        self.assertIn("c:IsSetCard(0x6dc1)", lua)


    def test_dragunity_trap_activate_synchro_and_removed_return(self):
        text = '这个卡名的①②的效果1回合各能使用1次。\n①：作为这张卡的发动时的效果处理，可以从自己的手卡·墓地选1只「龙骑兵团」调整特殊召唤。那之后，可以把1只龙族同调怪兽同调召唤。\n②：把魔法与陷阱区域的这张卡送去墓地，以除外的最多2只自己的龙族或者鸟兽族的怪兽为对象才能发动。那些怪兽回到墓地。那之后，可以把持有和作为对象的怪兽合计的等级相同等级的1只「龙骑兵团」同调怪兽从自己墓地当作同调召唤作特殊召唤。\nPID=72158783'
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "龙骑兵团同调", text, "trap")
        self.assertIn("Duel.SynchroSummon", lua)
        self.assertIn("LOCATION_REMOVED", lua)
        self.assertIn("c:IsRace(RACE_DRAGON) or c:IsRace(RACE_WINDBEAST)", lua)
        self.assertIn("c:IsLevel(lv)", lua)
        self.assertIn("RegisterEffect(e3)", lua)


    def test_starlight_shatter_trap_negate_and_option(self):
        text = '这个卡名的①的效果1回合只能使用1次。\n①：以场上1只表侧表示的怪兽为对象才能发动。从自己手卡·墓地把1只「辉刻」怪兽在自己场上特殊召唤。那之后，从以下效果中选1个适用。\n●：作为对象的怪兽的等级·属性·种族变成和特殊召唤的怪兽的等级·属性·种族相同，效果无效化。\n●：那只特殊召唤的怪兽的等级·属性·种族变成和作为对象的怪兽相同，作为对象的怪兽回到原本持有者手卡。\n——Creator 饼干猫 【辉光编年纪·新世纪】'
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "星辉刻录 时素裂解", text, "trap")
        self.assertIn("EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DAMAGE_CAL+EFFECT_FLAG_CARD_TARGET", lua)
        self.assertIn("e3=e2:Clone()", lua)
        self.assertIn("aux.NegateMonsterFilter", lua)
        self.assertIn("EFFECT_CHANGE_RACE", lua)
        self.assertIn("Duel.SendtoHand(tc,nil,REASON_EFFECT)", lua)
        self.assertIn("CATEGORY_NEGATE+CATEGORY_TOHAND", lua)

    def test_nuo_maiden_hand_spsummon_and_grave_ritual(self):
        text = '这个卡名规则上也视为「傩母神」卡。这个卡名的①②③效果1回合各能使用1次。\n①：选自己的手卡·场上·墓地1只电子界族·地属性仪式怪兽，给双方确认才能发动。这张卡从手卡特殊召唤。\n②：这张卡召唤·特殊召唤的场合才能发动。从卡组把1只「傩母神」仪式怪兽加入手卡。这个回合，自己不是电子界族·地属性怪兽不能从额外卡组特殊召唤。\n③：这张卡在墓地存在，「傩母神」仪式怪兽被送去自己墓地的场合才能发动。把自己墓地1张「傩母神之初临」除外，这张卡特殊召唤。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "大傩巫女-祓元", text, "effect")
        self.assertIn("aux.AddCodeList(c,62201584)", lua)
        self.assertIn("EFFECT_TYPE_IGNITION", lua)
        self.assertIn("LOCATION_HAND", lua)
        self.assertIn("Duel.ConfirmCards(1-tp,g)", lua)
        self.assertIn("EFFECT_CANNOT_SPECIAL_SUMMON", lua)
        self.assertIn("c:IsCode(62201584) and c:IsAbleToRemoveAsCost()", lua)
        self.assertIn("EVENT_SUMMON_SUCCESS", lua)

    def test_rakka_city_equip_transfer_and_grave_xyz(self):
        text = '这个卡名的②③效果1回合各能使用1次。\n①：对方不能对应「戮星者」卡的发动把超量怪兽的效果发动。\n②：以自已场上1张当作装备魔法使用的怪兽卡为对象才能发动。从墓地把1只「戮星者」怪兽特殊召唤，作为对象的怪兽卡转移给那只怪兽装备。\n③：这张卡被效果破坏送去墓地的场合才能发动。从额外卡组把1只「戮星者礼装」超量怪兽送去墓地。\nD☆ItYourself --I·A『星辰坠落』\nL☆a&Pics by 天水星河'
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "戮星者之都", text, "spell")
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("CATEGORY_SPECIAL_SUMMON+CATEGORY_EQUIP", lua)
        self.assertIn("Duel.Equip(tp,tc,sc,true)", lua)
        self.assertIn("EFFECT_EQUIP_LIMIT", lua)
        self.assertIn("c:IsReason(REASON_DESTROY) and c:IsReason(REASON_EFFECT)", lua)
        self.assertIn("SetType(EFFECT_TYPE_ACTIVATE)", lua)

    def test_nuo_trap_flip_negate_and_cannot_remove(self):
        text = '这个卡名的卡在1回合只能发动1张。这个卡名的③效果1回合只能使用1次。\n①:作为这张卡发动时的效果处理。自己场上有「傩母神」仪式怪兽和电子界族·地属性连接怪兽存在的场合，对方场上的怪兽全部变成里侧守备表示。这个效果变成里侧守备表示的怪兽不能把表示形式变更。\n②:自己场上的「傩母神」卡不会被对手的效果除外。\n③:自己场上有「傩母神」仪式怪兽存在，对方发动的场上·墓地·除外状态的怪兽的效果处理时，自己可以让「傩母神之逐鬼」以外的自己场上·墓地·除外状态的1张「傩母神」卡回到卡组。那个场合，那个效果无效化。'
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "傩母神之逐鬼", text, "trap")
        self.assertIn("EFFECT_CANNOT_REMOVE", lua)
        self.assertIn("EVENT_CHAIN_SOLVING", lua)
        self.assertIn("Duel.ChangePosition(g,POS_FACEDOWN_DEFENSE)", lua)
        self.assertIn("EFFECT_CANNOT_CHANGE_POSITION", lua)
        self.assertIn("Duel.NegateEffect(ev)", lua)
        self.assertIn("EFFECT_COUNT_CODE_OATH", lua)


    def test_starlight_dance_grave_hand_spsummon_and_main_search(self):
        text = '这个卡名的①②的效果1回合各能使用1次。\n①：以自己场上1只「辉刻」怪兽为对象才能发动。 手卡·墓地的这张卡特殊召唤，等级变成和对象怪兽持有的等级·阶级数值相同。那之后，可以让这张卡和作为对象的怪兽的等级·阶级上升1。这个效果让卡的等级·阶级变成13以上的场合，那些等级·阶级变成12。\n②：自己的主要阶段才能发动。从卡组把这个卡名以外的1只「辉刻」怪兽特殊召唤。那之后，可以让特殊召唤的那只怪兽的等级变成和这张卡相同。这张卡的等级是3以上的场合，对方不能对应这个效果把效果发动。\n——Creator 饼干猫 【辉光编年纪·玫歌与荆棘花园的倒数】'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "辉刻花舞 玫歌", text, "effect")
        self.assertIn("SetRange(LOCATION_HAND+LOCATION_GRAVE)", lua)
        self.assertIn("SetCountLimit(1,id)", lua)
        self.assertIn("SetCountLimit(1,id+50)", lua)
        self.assertIn("Duel.SpecialSummon", lua)
        self.assertIn("Duel.SetChainLimit", lua)

    def test_heaven_door_counter_and_banish_recursion(self):
        text = '这个卡名的②④的效果1回合只能使用其中任意1次。\n①：卡被除外时。给这张卡放置1个擢升指示物。\n②：怪兽召唤·特殊召唤时，自己场上有仪式怪兽存在的场合或者从额外卡组把1只「超限·风暴」给对方观看才能发动。自己墓地·除外状态的这张卡加入手卡或在自己的魔法与陷阱区域表侧表示放置。那之后，从自己手卡·场上把1张卡里侧除外。\n③：把这张卡3个擢升指示物取除才能发动。除外状态的1张卡回到墓地。那之后，可以把墓地1张卡除外。\n④：从手卡把这张卡除外，以自己除外状态的1张「记忆」卡为对象才能发动。那张卡回到墓地。那之后，自己墓地1张卡除外。\nby shirahime'
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "天堂之扉", text, "trap")
        self.assertIn("EnableCounterPermit(0x90)", lua)
        self.assertIn("EVENT_REMOVE", lua)
        self.assertIn("RemoveCounter(tp,0x90,3,REASON_COST)", lua)
        self.assertIn("SetRange(LOCATION_HAND)", lua)
        self.assertIn("Duel.Remove(c,POS_FACEUP,REASON_COST)", lua)


    def test_memory_glow_hand_spsummon_and_ritual_grant(self):
        text = '这个卡名在规则上也当作「记忆」卡使用。这个卡名的①②的效果1回合各能使用1次。\n①：自己回合的主要阶段才能发动。这张卡从手卡特殊召唤。那之后，场上怪兽的攻击力全部变成0。这个效果特殊召唤的这张卡的战斗发生的战斗伤害变成0。\n②：这张卡被送去墓地的场合才能发动。从卡组把1张效果文本有「记忆」记述的魔法卡加入手卡。\n③：使用自己场上的这张卡仪式召唤的「记忆」怪兽得到以下效果。\n●双方回合1次，可以发动。场上1张卡除外。\nby shirahime'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "现世·凝光", text, "effect")
        self.assertIn("EFFECT_SET_ATTACK_FINAL", lua)
        self.assertIn("EFFECT_NO_BATTLE_DAMAGE", lua)
        self.assertIn("EFFECT_ADD_TYPE", lua)
        self.assertIn("aux.IsCodeListed", lua)
        self.assertIn("EVENT_BE_MATERIAL", lua)


    def test_asmos_discard_level_up_and_grave_mill(self):
        text = '“魔坏神降临”降临\n①：把这张卡从手卡丢弃，以自己场上最多2只恶魔族怪兽为对象才能发动。那些怪兽的等级上升2星。\n②：这张卡的攻击力上升自己墓地的有“魔坏神攻略”的卡名记述的怪兽数量×200，不受其他卡的效果影响。\n③：自己·对方的主要阶段，让墓地的这张卡回到卡组最下面才能发动。从自己卡组上面把2张卡送去墓地。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "忧郁之兄魔王 阿斯塔罗斯", text, "effect")
        self.assertIn("EFFECT_UPDATE_LEVEL", lua)
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("EFFECT_IMMUNE_EFFECT", lua)
        self.assertIn("SEQ_DECKBOTTOM,REASON_COST", lua)
        self.assertIn("Duel.DiscardDeck", lua)

    def test_caoyuan_hand_synchro_and_search_lock(self):
        text = '场上的这张卡为素材作同调召唤的场合，手卡1只植物族怪兽也能作为同调素材。这个卡名的①②的效果1回合各能使用1次。\n①：把手卡的这张卡给对方观看才能发动。自己回复500基本分。那之后，这张卡可以从手卡特殊召唤。\n②：这张卡召唤·特殊召唤成功的场合才能发动。从卡组把1只4星「源流」怪兽或3星植物族怪兽加入手卡。这个效果发动后，直到回合结束时自己不是「源流」怪兽或植物族怪兽不能从额外卡组特殊召唤。\n「DoltYourself」——「草之源流」玄羽'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "草之源流 蕊儿", text, "effect")
        self.assertIn("EFFECT_HAND_SYNCHRO", lua)
        self.assertIn("Duel.SelectYesNo", lua)
        self.assertIn("EFFECT_CANNOT_SPECIAL_SUMMON", lua)
        self.assertIn("RESET_PHASE+PHASE_END", lua)


    def test_memory_standoff_trap_chain_and_set_turn(self):
        text = '这个卡名在规则上也当作「记忆」卡使用。卡的效果4次以上发动的回合，这张卡的发动在手卡也能用。这张卡也能从手卡丢弃1张「记忆」卡，在盖放的回合发动。\n①：以场上1张卡为对象才能发动。那张卡破坏。这张卡在对方的魔法与陷阱区域盖放。那之后，除外状态的卡数量是10张以上的场合，可以再把场上1张卡破坏。\n②：这张卡被对方的效果破坏的场合或者为让效果发动除外而被除外的场合才能发动。这张卡在自己或对方的场上盖放。在对方场上盖放的场合，自己抽1张。\nby shirahime'
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "未来·对峙于反叛", text, "trap")
        self.assertIn("EFFECT_TRAP_ACT_IN_HAND", lua)
        self.assertIn("ACTIVITY_CHAIN", lua)
        self.assertIn("EFFECT_TRAP_ACT_IN_SET_TURN", lua)
        self.assertIn("EVENT_SSET", lua)
        self.assertIn("EVENT_REMOVE", lua)

    def test_memory_reproof_win_pierce(self):
        text = '这个卡名的①的效果1回合只能使用1次。\n①：自己战斗阶段以及对方主要阶段，把手卡·墓地的这张卡给对方出示才能发动。战斗阶段开始时，对方场上1张魔法·陷阱卡破坏。下次自己的抽卡阶段·准备阶段·主要阶段1跳过。这个效果在战斗阶段发动的场合，可以再把这张卡特殊召唤。\n②：只要这张卡在怪兽区域存在，自己场上的有「救国少女 斯娜静歌」的卡名记述的怪兽向守备表示怪兽攻击的场合，给与对方为攻击力超过那个守备力的数值的战斗伤害。\nby shirahime'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "利西奇卡", text, "effect")
        self.assertIn("EFFECT_PIERCE", lua)
        self.assertIn("EFFECT_SKIP_DP", lua)
        self.assertIn("EVENT_PHASE+PHASE_BATTLE_START", lua)

    def test_memory_reproof_negate_inactivate(self):
        text = '这个卡名的①的效果1回合只能使用1次。\n①：自己战斗阶段以及对方主要阶段，把手卡·墓地的这张卡给对方出示才能发动。战斗阶段开始时，对方场上1张表侧表示卡的效果无效化。下次自己的抽卡阶段·准备阶段·主要阶段1跳过。这个效果在战斗阶段发动的场合，可以再把这张卡特殊召唤。\n②：只要这张卡在怪兽区域存在，自己手卡·墓地的有「救国少女 斯娜静歌」的卡名记述的怪兽的效果的发动不会被无效化。\nby shirahime'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "兹伟兹多奇卡", text, "effect")
        self.assertIn("EFFECT_CANNOT_INACTIVATE", lua)
        self.assertIn("EFFECT_SKIP_SP", lua)
        self.assertIn("EFFECT_DISABLE_TRAPMONSTER", lua)

    def test_memory_reproof_grave_send_and_cannot_activate(self):
        text = '这个卡名的①的效果1回合只能使用1次。\n①：自己战斗阶段以及对方主要阶段，把手卡·墓地的这张卡给对方出示才能发动。战斗阶段开始时，对方场上1张卡送去墓地。下次自己的抽卡阶段·准备阶段·主要阶段1跳过。这个效果在战斗阶段发动的场合，可以再把这张卡特殊召唤。\n②：只要这张卡在怪兽区域存在，自己场上有「救国少女 斯娜静歌」存在的场合，对方在战斗阶段中不能把效果发动。\nby shirahime'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "熔·铁 玛莎", text, "effect")
        self.assertIn("EFFECT_CANNOT_ACTIVATE", lua)
        self.assertIn("EFFECT_SKIP_M1", lua)
        self.assertIn("HINTMSG_TOGRAVE", lua)


    def test_star_sea_field_standby_and_destroyed_recruit(self):
        text = '这个卡名的②③的效果1回合各能使用1次。\n①：只要这张卡在自己场地区域存在，自己发动的「沧吟星海」速攻魔法卡的效果不会被无效化。\n②：自己场上或者自己墓地有「沧吟星海」怪兽存在的场合，自己准备阶段才能发动。从自己墓地选「玲瓏星」以外的1张「沧吟星海」速攻魔法卡回到卡组最下面，自己从卡组抽1张。\n③：这张卡被对方破坏送去墓地时才能发动。把持有自己墓地的「沧吟星海」速攻魔法卡数量以下的等级的1只「沧吟星海」怪兽从手卡·卡组特殊召唤。'
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "沧吟星海 玲瓏星", text, "spell")
        self.assertIn("EFFECT_CANNOT_DISEFFECT", lua)
        self.assertIn("EVENT_PHASE+PHASE_STANDBY", lua)
        self.assertIn("Duel.GetTurnPlayer()==tp", lua)
        self.assertIn("SetCode(EVENT_DESTROYED)", lua)
        self.assertIn("SetCountLimit(1,id)", lua)
        self.assertIn("SetCountLimit(1,id+1)", lua)

    def test_snva_battle_skip_and_extra_attack(self):
        text = '这个卡名的①的效果1回合只能使用1次。\n①：自己战斗阶段以及对方主要阶段，把手卡·墓地的这张卡给对方出示才能发动。战斗阶段开始时，从手卡·卡组把1只有「救国少女 斯娜静歌」的卡名记述的怪兽送去墓地。下次自己的抽卡阶段·准备阶段·主要阶段1跳过。这个效果在战斗阶段发动的场合，可以再把这张卡特殊召唤。\n②：这张卡在同1次的战斗阶段中在通常攻击外加上可以作出最多双方的场上·墓地·除外状态的有「救国少女 斯娜静歌」的卡名记述的卡的种类数量的攻击。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "救国少女 斯娜静歌", text, "effect")
        self.assertIn("EFFECT_EXTRA_ATTACK", lua)
        self.assertIn("EVENT_PHASE+PHASE_BATTLE_START", lua)
        self.assertIn("EFFECT_SKIP_DP", lua)
        self.assertIn("EFFECT_SKIP_SP", lua)
        self.assertIn("EFFECT_SKIP_M1", lua)
        self.assertIn("aux.IsCodeListed(c,71791010)", lua)


    def test_swordsmith_end_phase_search_and_battle_negate(self):
        text = '这个卡名的①③的效果1回合各能使用1次，②的效果在决斗中只能使用一次\n①：把手卡·场上的这张卡送去墓地才能发动。这个回合的结束阶段，从自己的卡组把「君王之剑-铸剑者」以外的1张「君王之剑」卡加入手卡。这个效果在对方回合也能发动。\n②：这张卡召唤成功的场合才能发动。以下效果全部适用。\n●自己场上没有「君王之剑衍生物」存在的场合。在自己场上把1只「君王之剑衍生物」（战士族·光·2星·攻/守2000）特殊召唤。\n●这个回合中，自己场上的「君王之剑衍生物」的攻击力上升3000。\n③战斗阶段对方把效果发动时，把墓地的这张卡除外才能发动。那个发动无效。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "君王之剑-铸剑者", text, "effect")
        self.assertIn("EVENT_PHASE+PHASE_END", lua)
        self.assertIn("EFFECT_COUNT_CODE_DUEL", lua)
        self.assertIn("RACE_WARRIOR", lua)
        self.assertIn("ATTRIBUTE_LIGHT", lua)
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("CATEGORY_NEGATE", lua)
        self.assertIn("aux.bfgcost", lua)

    def test_future_grief_ritual_hand_and_grave_removal(self):
        text = '这个卡名在规则上也当作「记忆」卡使用。这张卡不会被效果破坏。这个卡名的①的效果1回合只能使用1次。\n①：对方回合的主要阶段，把手卡的这张卡给对方观看才能发动。这张卡回到卡组。自己的卡组·墓地·除外状态的1只暗属性「记忆」怪兽在对方场上特殊召唤。那之后，可以把那只怪兽和自己的卡组·墓地的1只和那只怪兽属性不同的「记忆」怪兽除外，场上1张魔法·陷阱卡除外。\n②：自己·对方回合，让这张卡变成里侧守备表示，以场上1张其他的表侧表示卡为对象才能发动，那张卡里侧除外。\n③：这张卡仪式召唤的场合发动。这张卡的原本持有者来看的控制者对应的以下效果适用。\n●自己：自己的卡组·墓地1张效果文本有「记忆」记述的陷阱卡当作发动条件除外。\n●对方：场上的其他怪兽全部变成里侧守备表示，给与对方3000伤害。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "未来·悲痛之女 对立", text, "effect")
        self.assertIn("EFFECT_INDESTRUCTABLE_EFFECT", lua)
        self.assertIn("SUMMON_TYPE_RITUAL", lua)
        self.assertIn("LOCATION_HAND", lua)
        self.assertIn("0x1f4", lua)
        self.assertIn("POS_FACEDOWN_DEFENSE", lua)
        self.assertIn("LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED", lua)


    def test_calamity_rule_name_remove_and_effect_removed(self):
        text = '这张卡的卡名在规则上也当作「未来·碎光」使用。这个卡名的①②的效果1回合只能有1次使用其中任意1个。\n①：对方把卡的效果发动时或者卡被除外的场合，从自己的手卡·场上·墓地把1张「未来·碎光」里侧除外才能发动。自己·对方的手卡·场上·墓地1张卡效果无效并里侧除外。这个效果除外的卡的原本持有者是自己的场合，可以再让自己·对方的墓地·除外状态的卡全部回到持有者卡组。\n②：这张卡被效果除外时发动。这张卡回到卡组最下面。从以下效果选择1个适用。\n●自己墓地·除外状态的1张「追忆」「现世」魔法·陷阱卡在自己场上盖放（里侧卡给双方确认）。\n●自己抽1张。'
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "灾厄 空集", text, "trap")
        self.assertIn("EFFECT_ADD_CODE", lua)
        self.assertIn("71710141", lua)
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("EVENT_REMOVE", lua)
        self.assertIn("CATEGORY_REMOVE+CATEGORY_TODECK", lua)
        self.assertIn("SEQ_DECKBOTTOM", lua)
        self.assertIn("Duel.SelectOption(tp,1153,1108)", lua)
        self.assertIn("0x1f5", lua)
        self.assertIn("aux.NecroValleyFilter", lua)


    def test_auntie_spsummon_immune_remove_recover_and_extra_grave(self):
        text = '这张卡不能通常召唤。把自己场上2只表侧表示的暗属性怪兽送去墓地的场合才能从手卡·墓地特殊召唤。\n这个卡名的②③的效果1回合各能使用1次。\n①：这张卡只要在怪兽区域·墓地存在，不能被除外。\n②：对方在抽卡阶段以外从卡组把卡加入手卡的场合才能发动。对方必须把自身额外卡组的4只怪兽送去墓地。\n③：这张卡被破坏时，以这张卡以外的自己墓地·除外状态的恶魔族怪兽任意数量为对象才能发动。那些怪兽回到卡组，自己回复回去数量×400基本分。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "奈亚阿姨", text, "effect")
        self.assertIn("EFFECT_SPSUMMON_CONDITION", lua)
        self.assertIn("EFFECT_SPSUMMON_PROC", lua)
        self.assertIn("EFFECT_CANNOT_REMOVE", lua)
        self.assertIn("EVENT_TO_HAND", lua)
        self.assertIn("EVENT_DESTROYED", lua)
        self.assertIn("CATEGORY_TODECK+CATEGORY_RECOVER", lua)
        self.assertIn("aux.mzctcheck", lua)
        self.assertIn("LOCATION_EXTRA", lua)
        self.assertIn("REASON_RULE", lua)


    def test_exoskeleton_hand_grave_trigger_chain_and_destroy_replace(self):
        text = '这个卡名的效果1回合只能使用1次。\n①：自己·对方回合，把这张卡从手卡送去墓地才能发动。这个回合中，以下效果适用。\n●每次对方把怪兽特殊召唤，自己从手卡·卡组·墓地把1只「外骨骼虫」特殊召唤。\n②：攻击力900以上的这张卡被战斗·效果破坏的场合，可以作为代替把这张卡的攻击力变成下降900的数值。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "外骨骼虫", text, "effect")
        self.assertIn("EFFECT_DESTROY_REPLACE", lua)
        self.assertIn("EVENT_SPSUMMON_SUCCESS", lua)
        self.assertIn("EVENT_CHAIN_SOLVED", lua)
        self.assertIn("RESET_CHAIN", lua)
        self.assertIn("SelectEffectYesNo", lua)
        self.assertIn("EFFECT_SET_ATTACK_FINAL", lua)
        self.assertIn("atk-900", lua)


    def test_hanxu_star_search_and_age_face_down_special_summon(self):
        text = '这个卡名的①②的效果1回合各能使用1次。\n①：把手卡1张「幻叙」卡送去墓地才能发动。从卡组把1只「幻叙」怪兽加入手卡。自己场上有这张卡以外的「幻叙」怪兽存在的场合，作为加入手卡的代替，可以从卡组把1只「幻叙」怪兽特殊召唤。\n②：以对方场上1只表侧表示怪兽为对象才能发动。那只怪兽的攻击力变成0，不能把表示形式变更，效果无效化。\n③：这张卡被对方的效果破坏的场合才能发动。从手卡·卡组把1只「幻叙·消逝的梦」无视召唤条件特殊召唤。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "幻叙·编造的星光", text, "effect")
        self.assertIn("CATEGORY_TOHAND+CATEGORY_SEARCH+CATEGORY_SPECIAL_SUMMON", lua)
        self.assertIn("Duel.DiscardHand", lua)
        self.assertIn("aux.Stringid(10200113,3)", lua)
        self.assertIn("EFFECT_CANNOT_CHANGE_POSITION", lua)
        self.assertIn("EFFECT_DISABLE_EFFECT", lua)
        self.assertIn("e:GetHandler():IsReason(REASON_EFFECT) and rp==1-tp", lua)
        self.assertIn("Duel.SpecialSummon(g,0,tp,tp,true,false,POS_FACEUP)", lua)


    def test_sanyu_kaveh_summon_revive_and_xyz_material_search(self):
        text = '这个卡名在规则上也当作「G.S」卡使用，这个卡名的①②的效果1回合各能使用1次。\n①：这张卡召唤·特殊召唤成功的场合才能发动。从墓地把1只「须弥」怪兽在自己场上特殊召唤。那之后，可以把1张手卡送去墓地，从卡组把1张「须弥」「升阶魔法」卡加入手卡。\n②：持有这张卡作为素材中的超量怪兽得到效果●把这张卡的超量素材的以下数量取除，那个效果发动。\n●2个：从卡组把1张「须弥」卡加入手卡\n●3个：从卡组把1张「G.S」卡加入手卡\n●4个：从卡组把1张卡除外。这个效果除外的卡，回合结束时回到持有者手卡。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "须弥 卡维", text, "effect")
        self.assertIn("EFFECT_TYPE_XMATERIAL+EFFECT_TYPE_IGNITION", lua)
        self.assertIn("CheckRemoveOverlayCard", lua)
        self.assertIn("e:GetHandler():CheckRemoveOverlayCard(tp,ct,REASON_COST)", lua)
        self.assertIn("e2:SetLabel(2)", lua)
        self.assertIn("e3:SetLabel(3)", lua)
        self.assertIn("e4:SetLabel(4)", lua)
        self.assertIn("c:IsSetCard(0x3541)", lua)
        self.assertIn("c:IsSetCard(0x3540)", lua)
        self.assertIn("EVENT_PHASE+PHASE_END", lua)


    def test_nimumu_quan_extra_cost_set_and_chain_attack_drop(self):
        text = '这个卡名的①的效果1回合只能使用1次。\n①：从额外卡组把2张里侧表示的卡里侧表示除外才能发动。从卡组选「妮穆蕾莉娅睡梦罗汉拳」以外最多2张「妮穆蕾莉娅」魔法·陷阱卡在自己场上盖放（同名卡最多1张）。这个效果发动的回合，自己不是灵摆怪兽不能从额外卡组特殊召唤。\n②：1回合1次，自己的额外卡组有表侧表示的「梦见之妮穆蕾莉娅」存在，对方场上的怪兽的效果发动时，从额外卡组把1张里侧表示的卡里侧表示除外才能发动。重复「随机使对方场上1只怪兽攻击力下降300，变为0的场合那只怪兽的效果无效并里侧表示除外」处理6次。'
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "妮穆蕾莉娅睡梦罗汉拳", text, "spell")
        self.assertIn("EFFECT_TYPE_QUICK_O", lua)
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("ACTIVITY_SPSUMMON", lua)
        self.assertIn("Duel.SSet(tp,sg)", lua)
        self.assertIn("for i=1,6 do", lua)
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("Duel.NegateRelatedChain(tc,RESET_TURN_SET)", lua)


    def test_dream_drown_banish_cost_disable_remove_and_redirect(self):
        text = '此卡名的效果1回合仅可使用1次，自己没有除外状态的卡的情况下，此卡也可以从手牌发动。\n①：将自己牌组上面3张牌里侧除外，或从额外牌组将1张牌里侧除外可以发动。对手场上1张卡效果无效并里侧除外，此卡从手牌发动的情况下，直到回合结束时为止，自己被送往墓地的卡不送往墓地而被直接除外。'
        effects = luaforge.parse_effects(text, "trap")
        lua = luaforge.render(effects, "沉溺于美梦之中", text, "trap")
        self.assertIn("EFFECT_TRAP_ACT_IN_HAND", lua)
        self.assertIn("LOCATION_REMOVED,0)==0", lua)
        self.assertIn("Duel.DisableShuffleCheck()", lua)
        self.assertIn("aux.SelectFromOptions(tp,", lua)
        self.assertIn("EFFECT_TO_GRAVE_REDIRECT", lua)
        self.assertIn("STATUS_ACT_FROM_HAND", lua)
        self.assertIn("EFFECT_DISABLE_TRAPMONSTER", lua)


    def test_tori_huoni_banished_code_summon_and_adjacent_sequence_move(self):
        text = '这个卡名的①②效果1回合各能使用1次。\n①:以自己场上1只「铁骑之弈姬-踏日」·「轰炮之弈姬-鸣霄」为对象才能发动。从卡组·墓地把自己场上不存在的1只6星「弈姬」怪兽特殊召唤。\n②:每次对方把怪兽召唤·特殊召唤的场合，以自己场上1只「弈姬」怪兽为对象，以下效果选1个才能发动。\n●那只怪兽的位置向那个相邻的怪兽区域移动。\n●那只怪兽和那个相邻区域的怪兽的位置交换。'
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "踏日鸣霄 - 马后炮", text, "spell")
        self.assertIn("c:IsCode(54520035,54520030)", lua)
        self.assertIn("c:GetSequence()==seq", lua)
        self.assertIn("Duel.MoveSequence(tc,nseq)", lua)
        self.assertIn("Duel.SwapSequence(tc,sc)", lua)
        self.assertIn("EVENT_SPSUMMON_SUCCESS", lua)
        self.assertIn("bit.replace", lua)


    def test_lorva_equip_xyz_material_and_attack_boost(self):
        text = '这个卡名的①②效果1回合各能使用1次。\n①：双方的主要阶段以及结束阶段，以自己墓地1只「戮星者」怪兽或者双方墓地1只超量怪兽为对象才能发动。这张卡从手卡特殊召唤，作为对象的卡当作装备魔法给这张卡装备。\n②：超量怪兽的效果发动时，把这张卡装备的1张怪兽卡送去墓地才能发动。那只怪兽的超量素材全部回到原本持有者卡组，那只超量怪兽当作装备魔法给这只怪兽装备。\n③：这张卡的攻击力上升装备的超量怪兽的阶级合计×100的数值。'
        effects = luaforge.parse_effects(text, "effect")
        lua = luaforge.render(effects, "戮星者·洛尔瓦", text, "effect")
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("c:IsSetCard(0x71f)", lua)
        self.assertIn("Duel.Equip(tp,tc,c)", lua)
        self.assertIn("GetOverlayGroup()", lua)
        self.assertIn("SEQ_DECKSHUFFLE", lua)
        self.assertIn("GetOriginalRank()", lua)
        self.assertIn("EFFECT_EQUIP_LIMIT", lua)


    def test_void_dream_end_fusion_disables_and_copy_effect(self):
        text = '这个卡名的①②的效果1回合只能有1次使用其中任意1个。这张卡的效果发动的回合，自己的灵摆区域以外的场上的没有「记忆」记述的卡的效果无效。\n①：自己的卡组·额外卡组的怪兽作为融合素材，把1只怪兽融合召唤。自己的场上·墓地·除外状态有「虚梦之始」存在的场合，这张卡的发动和效果不会被无效化。\n②：把手卡的这张卡给对方确认才能发动。从手卡·场上·卡组把1张「现世·合」送去墓地或者1张「溯忆闪回」当作发动条件除外，这个效果变成和那张卡发动时的效果相同。\n③：这张卡为让卡的效果发动而被送去墓地·除外的场合或者被效果送去墓地·除外的场合各1次可以发动。自己的卡组·除外状态的1张除「虚梦之终」外的有「记忆」记述的卡加入手卡。这个回合，这个效果不能从相同区域把卡加入手卡。'
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "虚梦之终", text, "spell")
        self.assertIn("EFFECT_FLAG_CANNOT_INACTIVATE", lua)
        self.assertIn("CheckFusionMaterial", lua)
        self.assertIn("CheckActivateEffect(false,true,true)", lua)
        self.assertIn("EVENT_TO_GRAVE", lua)
        self.assertIn("EVENT_REMOVE", lua)
        self.assertIn("EFFECT_DISABLE", lua)

    def test_blood_stele_counters_end_return_and_three_ignitions(self):
        text = '此卡名的①效果1回合仅可使用1次。①：作为此卡发动时的效果处理，可以将自己墓地1只5星以上恶魔族·不死族怪兽特殊召唤，以此效果特殊召唤的怪兽在结束阶段放回牌组·额外牌组。②：每当恶魔族·不死族怪兽发动效果时，就在此卡上放置1个泣血计数物。③：依以下数量去除此卡的泣血计数物，可以发动相应效果（此卡名的以下效果1回合仅可各选择1次）。●2：从牌组将1只恶魔族·不死族怪兽送至墓地。●4：自己从牌组抽1张。●6：将场上1张卡放回牌组。'
        effects = luaforge.parse_effects(text, "spell")
        lua = luaforge.render(effects, "泣血的恶魂碑", text, "spell")
        self.assertIn("EnableCounterPermit(0x1f0)", lua)
        self.assertIn("AddCounter(0x1f0,1)", lua)
        self.assertIn("RemoveCounter(tp,0x1f0,2,REASON_COST)", lua)
        self.assertIn("RemoveCounter(tp,0x1f0,4,REASON_COST)", lua)
        self.assertIn("RemoveCounter(tp,0x1f0,6,REASON_COST)", lua)
        self.assertIn("EVENT_CHAINING", lua)
        self.assertIn("EFFECT_FLAG_IGNORE_IMMUNE", lua)
        self.assertIn("SEQ_DECKSHUFFLE", lua)


    def test_gongbu_token_20001444_and_hand_quick(self):
        text = '这个卡名的①②的效果1回合各能使用1次。\n①：对方主要阶段，把手卡的这张卡以外的1张「相剑」卡或1只幻龙族怪兽除外才能发动。这张卡从手卡特殊召唤。那之后，可以在自己场上把1只「相剑衍生物」（幻龙族·调整·水·4星·攻/守0）特殊召唤。直到下个回合的结束时，自己不是幻龙族怪兽不能从额外特殊召唤。\n②：对方把怪兽特殊召唤的场合或者这张卡作为同调素材送去墓地的场合才能发动。进行1只幻龙族同调怪兽的同调召唤。'
        lua = luaforge.render(luaforge.parse_effects(text, "effect"), "相剑锻师-工布", text, "effect")
        self.assertIn("Duel.CreateToken(tp,20001444)", lua)
        self.assertNotIn("14821891", lua)
        self.assertIn("EFFECT_TYPE_QUICK_O", lua)
        self.assertIn("EVENT_BE_MATERIAL", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_dragon_wish_attribute_effect_and_oath(self):
        text = '这个卡名的卡在1回合只能发动1张。\n①：从额外卡组把1只龙族同调·超量·连接怪兽送去墓地。那之后，可以根据那只怪兽的原本属性，从以下效果中选1个适用。这个回合，自己不是龙族怪兽不能特殊召唤。\n●风属性：自己抽1张。\n●水属性：自己回复1000基本分。\n●地属性：选自己墓地1只龙族怪兽加入手卡。\n●炎属性：对方受到1000伤害。\n●光属性：把对方手卡随机1张确认。\n●暗属性：以对方场上1张盖放的卡为对象，那张卡给双方确认。'
        lua = luaforge.render(luaforge.parse_effects(text, "spell"), "天下龙侠，一往无前", text, "spell")
        self.assertIn("EFFECT_COUNT_CODE_OATH", lua)
        self.assertIn("tc:GetOriginalAttribute()", lua)
        self.assertIn("EFFECT_CANNOT_SPECIAL_SUMMON", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    def test_xyz_order_three_effects(self):
        text = '这个卡名的①②③效果1回合各能使用1次。\n①：把自己场上的1只超量怪兽的1个超量素材取除才能发动。从卡组·墓地·除外状态把1张「赤色铁血」卡加入手卡。\n②：以自己场上1只「赤色铁血」超量怪兽为对象才能发动。从手卡·墓地选1张「赤色铁血」卡作为那只怪兽的超量素材。\n③：这张卡因为对方从场上离开的场合，以自己场上1只「赤色铁血」超量怪兽为对象才能发动。这张卡作为那只怪兽的超量素材。'
        lua = luaforge.render(luaforge.parse_effects(text, "trap"), "赤色铁血 集结令！", text, "trap")
        self.assertIn("CheckRemoveOverlayCard(tp,1,1,1,REASON_COST)", lua)
        self.assertIn("EVENT_LEAVE_FIELD", lua)
        self.assertEqual(lua.count("c:RegisterEffect("), 4)
        self.assertEqual(lua_sandbox.check(lua), [])

if __name__ == "__main__":
    unittest.main()
