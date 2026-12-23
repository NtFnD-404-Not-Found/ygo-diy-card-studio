# -*- coding: utf-8 -*-
import unittest
from _data_guard import HAS_REF_DATA, HAS_POOL_DATA

import luaforge
import lua_sandbox


class TokenSummonTest(unittest.TestCase):
    def render(self, text, kind="spell"):
        return luaforge.render(luaforge.parse_effects(text), "测试卡", text, kind)

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_create_token_with_card_text_stats(self):
        text = "①：在自己场上把1只「魔王衍生物」（恶魔族·地·1星·攻/守100）特殊召唤。"
        lua = self.render(text)
        self.assertIn("Duel.CreateToken(tp,13510001)", lua)
        self.assertIn("TYPES_TOKEN_MONSTER,100,100,1,RACE_FIEND,ATTRIBUTE_EARTH,POS_FACEUP)", lua)
        self.assertIn("CATEGORY_TOKEN", lua)
        self.assertNotIn("Duel.SelectMatchingCard", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_create_token_with_explicit_attack_position(self):
        text = "①：在自己场上把1只「魔王衍生物」（恶魔族·地·1星·攻/守100）攻击表示特殊召唤。"
        lua = self.render(text)
        self.assertIn("TYPES_TOKEN_MONSTER,100,100,1,RACE_FIEND,ATTRIBUTE_EARTH,POS_FACEUP_ATTACK", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_create_multiple_tokens_after_targeted_action(self):
        text = ("以对方场上1只表侧表示怪兽为对象才能发动。那只怪兽破坏。那之后，"
                "在自己场上把2只「深海舰队飞机衍生物」（机械族·水·2星·攻/守800）守备表示特殊召唤。")
        lua = self.render(text)
        self.assertIn("Duel.CreateToken(tp,16340085)", lua)
        self.assertIn("for j=1,2 do", lua)
        self.assertIn("TYPES_TOKEN_MONSTER,800,800,2,RACE_MACHINE,ATTRIBUTE_WATER,POS_FACEUP_DEFENSE", lua)
        self.assertIn("Duel.GetFirstTarget()", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_token_group_attack_boost_is_not_activation_requirement(self):
        text = ("这个回合，自己场上的通常怪兽不会被效果破坏。那之后，以下效果全部适用。"
                "●自己场上没有「君王之剑衍生物」存在的场合。在自己场上把1只「君王之剑衍生物」"
                "（战士族·光·2星·攻/守2000）特殊召唤。"
                "●这个回合中，自己场上的「君王之剑衍生物」的攻击力上升2000。"
                "●自己回复1200基本分。")
        lua = self.render(text)
        # 发动条件只看特召衍生物是否可能，不要求衍生物已经存在；
        # 「自己场上没有「X」存在的场合」作为处理内条件，只在特召前检查
        check_line = next(line for line in lua.splitlines() if "if chk==0 then return" in line)
        self.assertNotIn("IsExistingMatchingCard", check_line)
        self.assertIn("if not Duel.IsExistingMatchingCard(function(c) return c:IsCode(86868604)", lua)
        # 攻击力上升对己方场上全部同名衍生物生效，不弹选卡
        self.assertIn("Duel.GetMatchingGroup(", lua)
        self.assertIn("for tc in aux.Next(g) do", lua)
        self.assertNotIn("SelectMatchingCard", lua)
        self.assertIn("EFFECT_UPDATE_ATTACK", lua)
        self.assertIn("SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)", lua)
        self.assertIn("Duel.Recover(tp,1200,REASON_EFFECT)", lua)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_token_followup_select_attack_all_and_pierce(self):
        text = ("以下效果全部适用。"
                "●自己场上没有「君王之剑衍生物」存在的场合。在自己场上把1只「君王之剑衍生物」"
                "（战士族·光·2星·攻/守2000）特殊召唤。"
                "●这个回合中，自己场上的「君王之剑衍生物」的攻击力上升1600。"
                "那之后，选自己场上1只「君王之剑衍生物」，这个回合，那只怪兽可以向对方怪兽各作一次攻击。")
        lua = self.render(text)
        self.assertIn("Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_FACEUP)", lua)
        self.assertIn("EFFECT_ATTACK_ALL", lua)
        self.assertIn("tks:RegisterEffect", lua)
        self.assertEqual(lua_sandbox.check(lua), [])
        text2 = ("以下效果全部适用。"
                 "●自己场上没有「君王之剑衍生物」存在的场合。在自己场上把1只「君王之剑衍生物」"
                 "（战士族·光·2星·攻/守2000）特殊召唤。"
                 "●这个回合中，自己场上的「君王之剑衍生物」的攻击力上升1800。"
                 "那之后，选自己场上1只「君王之剑衍生物」，这个回合，那只怪兽向守备表示怪兽攻击的场合，"
                 "给与对方为攻击力超过那个守备力的数值的战斗伤害。对方不能把那只怪兽作为效果的对象。")
        lua2 = self.render(text2)
        self.assertIn("EFFECT_PIERCE", lua2)
        self.assertIn("EFFECT_CANNOT_BE_EFFECT_TARGET", lua2)
        self.assertIn("aux.tgoval", lua2)
        self.assertIn("GetFlagEffect(id)", lua2)
        self.assertEqual(lua_sandbox.check(lua2), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_equip_self_token_and_lost_equip_trigger(self):
        text = ("①：在自己场上把1只「魔王衍生物」（恶魔族·地·1星·攻/守100）特殊召唤，把这张卡装备。"
                "②：装备怪兽被解放让这张卡被送去墓地的场合才能发动。自己抽1张。")
        lua = self.render(text)
        # ① 把这张卡自身装备给刚特召的衍生物，并注册装备限制
        self.assertIn("Duel.Equip(tp,ec,tc)", lua)
        self.assertIn("EFFECT_EQUIP_LIMIT", lua)
        # ① 的发动条件只有衍生物特召前提，不要求场上已有可选卡或能抽卡
        check1 = lua.split("function s.tg1", 1)[1].splitlines()[1]
        self.assertNotIn("IsExistingMatchingCard", check1)
        self.assertNotIn("IsPlayerCanDraw", check1)
        # ② 是独立的装备失对象送墓触发，而不是并入 ① 的发动效果
        self.assertIn("EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", lua)
        self.assertIn("SetCode(EVENT_TO_GRAVE)", lua)
        self.assertIn("GetPreviousEquipTarget()", lua)
        self.assertIn("REASON_LOST_TARGET", lua)
        self.assertIn("REASON_RELEASE", lua)
        self.assertIn("SetCode(EVENT_FREE_CHAIN)", lua)
        self.assertIn("Duel.Draw(tp,1,REASON_EFFECT)", lua)
        self.assertEqual(lua.count("SetType(EFFECT_TYPE_ACTIVATE)"), 1)
        self.assertEqual(lua_sandbox.check(lua), [])

    @unittest.skipUnless(HAS_REF_DATA, "缺少本地参考语料数据库或 520-strings.conf（见 README 外部数据文件）")
    def test_multi_choice_spell_selects_option_in_target_with_token_db_fields(self):
        text = ("①：可以从以下效果选择1个发动。"
                "●在自己场上把1只「魔王衍生物」（恶魔族·地·1星·攻/守100）特殊召唤。"
                "●自己场上有「魔王衍生物」存在的场合才能发动。从自己的卡组·墓地把有「魔王衍生物」"
                "的衍生物名记述的、1只风属性怪兽或者雷族怪兽特殊召唤。")
        lua = self.render(text)
        # 选项在 target 阶段（CHAINED 之前）用 SelectOption 选择
        tg, op = lua.split("function s.tg1", 1)[1].split("function s.op1", 1)
        self.assertIn("Duel.SelectOption(tp,table.unpack(ops))", tg)
        self.assertIn("e:SetLabel(cands[sel+1] or 0)", tg)
        self.assertNotIn("Duel.SelectOption", op)
        self.assertIn("local op=e:GetLabel()", op)
        # 多选项文本清洗掉衍生物参数后，从卡库回退取到 100/100/1/恶魔族/地
        self.assertIn("TYPES_TOKEN_MONSTER,100,100,1,RACE_FIEND,ATTRIBUTE_EARTH,POS_FACEUP", tg)
        # 属性/种族没有写反
        self.assertIn("c:IsAttribute(ATTRIBUTE_WIND) or c:IsRace(RACE_THUNDER)", tg)
        self.assertIn("Duel.CreateToken(tp,13510001)", op)
        self.assertEqual(lua_sandbox.check(lua), [])


if __name__ == "__main__":
    unittest.main()
