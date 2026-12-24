# -*- coding: utf-8 -*-
"""
luaforge.py —— 结构化效果 → ygopro Lua 渲染器

把描述解析成 Effect 对象（时机 / 条件 / 代价 / 步骤），再渲染成脚本。
比字符串拼接多出来的能力：
  - 条件句 → con 函数（可组合，多个条件用 and 连接）
  - 代价独立建模（丢弃手卡、支付 LP、解放自身、送墓、取除素材）
  - 每步独立的 filter 函数（种族/属性/卡种/星级/攻守/表侧/卡号）
  - 「可以」→ SelectYesNo；「那之后，可以」→ 分段可选
  - 融合/同调/超量/连接：生成对应的召唤流程（aux.Add*Procedure）
"""
from __future__ import annotations

import re

from ygoengine import parse

import timing_rules

# ---------------------------------------------------------------- 工具


def _one_line(s) -> str:
    """注释里不能出现换行：多行描述会把后续行变成代码，Lua 直接语法错。"""
    return re.sub(r"\s*\r?\n\s*", " ", str(s or "")).strip()


_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")


# ---------------------------------------------------------------- 词表
RACES = {
    "龙": "RACE_DRAGON", "魔法师": "RACE_SPELLCASTER", "恶魔": "RACE_FIEND", "天使": "RACE_FAIRY",
    "不死": "RACE_ZOMBIE", "机械": "RACE_MACHINE", "战士": "RACE_WARRIOR", "兽": "RACE_BEAST",
    "兽战士": "RACE_BEASTWARRIOR", "水": "RACE_AQUA", "炎": "RACE_PYRO", "爬虫类": "RACE_REPTILE",
    "鸟兽": "RACE_WINGEDBEAST", "植物": "RACE_PLANT", "昆虫": "RACE_INSECT", "岩石": "RACE_ROCK",
    "恐龙": "RACE_DINOSAUR", "鱼": "RACE_FISH", "海龙": "RACE_SEASERPENT", "念动力": "RACE_PSYCHO",
    "幻龙": "RACE_WYRM", "电子界": "RACE_CYBERSE", "雷": "RACE_THUNDER",
}
ATTRS = {
    "光": "ATTRIBUTE_LIGHT", "暗": "ATTRIBUTE_DARK", "地": "ATTRIBUTE_EARTH",
    "水": "ATTRIBUTE_WATER", "炎": "ATTRIBUTE_FIRE", "风": "ATTRIBUTE_WIND", "神": "ATTRIBUTE_DIVINE",
}

COND_PATTERNS = [
    (r"自己场上(?:没有|不存在)怪兽(?:的场合|存在的场合)?[，,]?", "Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)==0"),
    (r"自己场上(?:没有|不存在)(?:魔法|陷阱)卡(?:的场合|存在的场合)?[，,]?", "Duel.GetFieldGroupCount(tp,LOCATION_SZONE,0)==0"),
    (r"自己场上有怪兽(?:存在|的场合)[，,]?", "Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)>0"),
    (r"自己场上有(?:魔法|陷阱)卡(?:存在|的场合)[，,]?", "Duel.GetFieldGroupCount(tp,LOCATION_SZONE,0)>0"),
    (r"自己手卡有卡(?:存在|的场合)[，,]?", "Duel.GetFieldGroupCount(tp,LOCATION_HAND,0)>0"),
    (r"对方手卡有卡(?:存在|的场合)[，,]?", "Duel.GetFieldGroupCount(1-tp,LOCATION_HAND,0)>0"),
    (r"自己墓地(?:没有|不存在)卡(?:的场合|存在的场合)?[，,]?", "Duel.GetFieldGroupCount(tp,0,LOCATION_GRAVE)==0"),
    (r"自己墓地有卡(?:存在|的场合)[，,]?", "Duel.GetFieldGroupCount(tp,0,LOCATION_GRAVE)>0"),
    (r"对方墓地有卡(?:存在|的场合)[，,]?", "Duel.GetFieldGroupCount(1-tp,0,LOCATION_GRAVE)>0"),
    (r"对方场上(?:没有|不存在)怪兽(?:的场合|存在的场合)?[，,]?", "Duel.GetFieldGroupCount(1-tp,LOCATION_MZONE,0)==0"),
    (r"对方场上有怪兽(?:存在|的场合)[，,]?", "Duel.GetFieldGroupCount(1-tp,LOCATION_MZONE,0)>0"),
    (r"自己基本分比对方低(?:的场合)?[，,]?", "Duel.GetLP(tp)<Duel.GetLP(1-tp)"),
    (r"对方基本分比自己低(?:的场合)?[，,]?", "Duel.GetLP(1-tp)<Duel.GetLP(tp)"),
    (r"自己基本分(\d+)以下(?:的场合)?[，,]?", r"Duel.GetLP(tp)<=\1"),
    (r"对方基本分(\d+)以下(?:的场合)?[，,]?", r"Duel.GetLP(1-tp)<=\1"),
]

COST_PATTERNS = [
    # 「把这张卡从手卡丢弃去墓地发动」：整句是发动代价，不是效果（官方脚本把它写进 op 开头）
    (r"^把?这张卡从手卡(?:丢弃|舍弃)(?:去墓地)?(?:发动)?(?:，|,)?",
     "e:GetHandler():IsDiscardable()",
     "Duel.SendtoGrave(e:GetHandler(),REASON_COST+REASON_DISCARD)"),
    # 手卡公开 / 墓地自身除外 / 卡组送墓：都是 cost，不能在正文里另算一个动作效果
    (r"把?手卡的这张卡给对方观看(?:，|,)?", "not e:GetHandler():IsPublic()", ""),
    (r"^把?这张卡从手卡送去墓地(?!的场合)(?:，|,)?", "e:GetHandler():IsAbleToGraveAsCost()",
     "Duel.SendtoGrave(e:GetHandler(),REASON_COST)"),
    (r"把?手卡的这张卡送去墓地(?!的场合)(?:，|,)?", "e:GetHandler():IsAbleToGraveAsCost()",
     "Duel.SendtoGrave(e:GetHandler(),REASON_COST)"),
    (r"^把(\d+)张手卡送去墓地(?:，|,)?",
     "Duel.IsExistingMatchingCard(Card.IsAbleToGraveAsCost,tp,LOCATION_HAND,0,{n},nil)",
     "local g=Duel.SelectMatchingCard(tp,Card.IsAbleToGraveAsCost,tp,LOCATION_HAND,0,{n},{n},nil)\n\tDuel.SendtoGrave(g,REASON_COST)"),
    (r"^把?墓地的这张卡除外(?:，|,)?", "e:GetHandler():IsAbleToRemoveAsCost()",
     "Duel.Remove(e:GetHandler(),POS_FACEUP,REASON_COST)"),
    # 「让自己墓地这张卡回到卡组才能发动」：自身回卡组是发动的代价（30557009 ②）
    (r"(?:让|把)?(?:自己的?)?墓地(?:的)?这张卡回到(?:持有者)?卡组才能发动[，,]?",
     "e:GetHandler():IsAbleToDeckAsCost()",
     "Duel.SendtoDeck(e:GetHandler(),nil,2,REASON_COST)"),
    # 「…时，把墓地的这张卡除外才能发动」：时点句在前、代价在句中的魔陷自身墓地效果
    (r"(?:把|将)?(?:手卡[·・])?墓地的这张卡除外才能发动[，,]?",
     "e:GetHandler():IsAbleToRemoveAsCost()",
     "Duel.Remove(e:GetHandler(),POS_FACEUP,REASON_COST)"),
    (r"^(?:把|将)自己卡组的?(\d+)张?[^。；，]{0,40}?卡送去墓地(?:，|,)?",
     "Duel.IsExistingMatchingCard(Card.IsAbleToGraveAsCost,tp,LOCATION_DECK,0,{n},nil)",
     "local g=Duel.SelectMatchingCard(tp,Card.IsAbleToGraveAsCost,tp,LOCATION_DECK,0,{n},{n},nil)\n\tDuel.SendtoGrave(g,REASON_COST)"),
    (r"^(?:丢弃|舍弃)(\d+|1)张?手卡(?:，|,)?", "Duel.IsExistingMatchingCard(Card.IsDiscardable,tp,LOCATION_HAND,0,{n},nil)",
     "Duel.DiscardHand(tp,Card.IsDiscardable,{n},{n},REASON_COST+REASON_DISCARD)"),
    (r"^(?:解放|做祭品)(\d+|1)只?怪兽(?:，|,)?", "Duel.CheckReleaseGroup(tp,nil,{n},nil)",
     "local g=Duel.SelectReleaseGroup(tp,nil,{n},{n},nil)\n\tDuel.Release(g,REASON_COST)"),
    (r"^(?:丢弃|送去墓地)(\d+|1)张?手卡(?:，|,)?", "Duel.IsExistingMatchingCard(Card.IsDiscardable,tp,LOCATION_HAND,0,{n},nil)",
     "Duel.DiscardHand(tp,Card.IsDiscardable,{n},{n},REASON_COST+REASON_DISCARD)"),
    (r"支付(\d+)基本分(?:，|,)?", "Duel.CheckLPCost(tp,{n})", "Duel.PayLPCost(tp,{n})"),
    (r"把?这张卡解放(?:，|,)?", "e:GetHandler():IsReleasable()", "Duel.Release(e:GetHandler(),REASON_COST)"),
    (r"把?这张卡送去墓地(?:，|,)?", "e:GetHandler():IsAbleToGraveAsCost()", "Duel.SendtoGrave(e:GetHandler(),REASON_COST)"),
    (r"把?这张卡的?(\d+)个超量素材取除(?:，|,)?", "e:GetHandler():CheckRemoveOverlayCard(tp,{n},REASON_COST)",
     "e:GetHandler():RemoveOverlayCard(tp,{n},{n},REASON_COST)"),
    (r"(?:把?这张卡的?)?取除(\d+)个超量素材(?:，|,)?", "e:GetHandler():CheckRemoveOverlayCard(tp,{n},REASON_COST)",
     "e:GetHandler():RemoveOverlayCard(tp,{n},{n},REASON_COST)"),
    # 「把自己场上1张卡送去墓地」这类泛化代价（72903645）；放最后，避免抢掉上面「这张卡」的具体写法
    (r"^(?:把|将)(?:自己|双方)?场上的?[^。；]{0,20}?(?:卡|怪兽)送去墓地(?:，|,)?",
     "Duel.IsExistingMatchingCard(Card.IsAbleToGraveAsCost,tp,LOCATION_ONFIELD,0,1,nil)",
     "local g=Duel.SelectMatchingCard(tp,Card.IsAbleToGraveAsCost,tp,LOCATION_ONFIELD,0,1,1,nil)\n\tDuel.SendtoGrave(g,REASON_COST)"),
]


class Step:
    def __init__(self, raw, actions, targets, count, race, attr, coref, races=None, attrs=None):
        self.raw, self.actions, self.targets = raw, actions, targets
        self.count, self.race, self.attr, self.coref = count, race, attr, coref
        # 并列条件（「龙族·魔法师族」「光属性或暗属性」）：单值字段只保留第一个，
        # 过滤条件要用完整列表生成 OR，否则另一个条件被静默丢掉、范围被放大
        self.races = races or ([race] if race else [])
        self.attrs = attrs or ([attr] if attr else [])
        self.optional = bool(re.search(r"(那之后|然后)?[，,]?\s*可以", raw))
        self.condition = None  # 仅限制本可选后续步骤的条件（不提高整个效果的发动门槛）


class Effect:
    def __init__(self, timing):
        self.timing = timing
        self.src_text = ""  # 该效果的原文（用于取对象等上下文判断）
        self.conditions: list[str] = []
        self.cost: tuple[str, str, str] | None = None  # (label, check, op)
        self.steps: list[Step] = []
        self.optional = False
        self.procedure: str | None = None  # fusion/synchro/xyz/link
        self.change_code: tuple[str, int, str] | None = None  # (卡名, 卡密, Location)
        self.resist: tuple[str, str] | None = None  # (Effect 常量, 值) 抗性句
        self.target_resist: list[tuple[str, str]] = []  # 取对象抗性（挂到对象上，不是这张卡）
        self.static_self: tuple[str, int, str] | None = None  # (Effect 常量, 值, 标签) 自身属性型效果
        self.field_static: dict | None = None  # 「只要…存在，…不能…」类字段效果（EFFECT_TYPE_FIELD）
        self.spell_rule: dict | None = None  # 魔陷的持续／当回合静态限制（发动块 + FIELD／SINGLE 效果）
        self.operation_restriction: dict | None = None  # 发动后注册的玩家限制（盖放／按公开展示等级特召）
        self.multi_choice: list[str] | None = None  # 「从以下效果选择1个发动」的 ● 选项
        self.attribute_option = False  # 「把那属性的手卡怪兽各1只给对方观看」的独立选项效果
        self.chain_negate = False  # 「包含以下…效果发动时…那个发动无效」的墓地连锁无效
        self.xmaterial = False  # 「持有这张卡作为素材中的超量怪兽得到以下效果」
        self.material_grant: str | None = None  # 作为超量素材时把本效果授予 ReasonCard 的素材条件
        self.excavate = 0  # 「从卡组上面把N张卡翻开…剩下的卡回到卡组」的翻顶数量
        self.spsummon_rule: dict | None = None  # 「这张卡可以从手卡特殊召唤」规则（SPSUMMON_PROC）
        self.paired_hand = False  # 公开另一只下手卡，自身与该卡二选一特召、另一只送墓
        self.leave_redirect = False  # 这个效果特召的自身离场时除外（EFFECT_LEAVE_FIELD_REDIRECT）
        self.added_card_lock = False  # 加手怪兽及同名卡当回合召唤／特召／发动限制
        self.limit = False  # 文本写明「1回合只能使用1次」时才加 SetCountLimit（官方 59% 有，不是全部）
        self.extra_lock = None  # 「这个回合，自己不是X不能从额外卡组特殊召唤」的限制文本
        self.activate_lock: list[tuple[str, str]] = []  # 「这个回合，自己不能把X以外的怪兽的效果发动」[(谁, X)]
        self.to_hand_lock: tuple[str, int] | None = None  # 「这个回合不能把同属性怪兽用「X」效果加手」(谁, 卡密)
        self.ritual_proc: dict | None = None  # 仪式召唤段（13501561/563/565/567 系列）
        self.battle_followups: list[str] = []  # 发动后本回合战斗阶段获得的一次战破抗性／二次攻击
        self.link_battle_lock = False  # 连接召唤成功后，授予连接怪兽战斗时对方不能发动效果


_STATIC_BOTH_RE = re.compile(r"这张卡的攻击力[·和与]?守备力(上升|提高|下降|降低)\s*(\d+)")
_STATIC_ATK_RE = re.compile(r"这张卡的攻击力(上升|提高|下降|降低)\s*(\d+)")
_STATIC_DEF_RE = re.compile(r"这张卡的守备力(上升|提高|下降|降低)\s*(\d+)")
_STATIC_SIGN = {"上升": 1, "提高": 1, "下降": -1, "降低": -1}
# 3.6.10：抗性/被动句（「不会被效果破坏」「不会成为对象」）官方由静态标记表达，
# 不生成发动效果块；这样它们不再被当成「空壳」，也不会生成多余的错误效果。
_STATIC_SKIP_RE = re.compile(
    r"不会(?:被|成为|受到)[^。；]{0,12}(?:破坏|对象|影响)"
    r"|不能(?:被|成为)[^。；]{0,12}(?:破坏|对象)"
    r"|不会被(?:战斗|效果)破坏"
)


def _static_self_of(text: str) -> list[tuple[str, str, str]]:
    """「这张卡的攻击力上升500」→ EFFECT_UPDATE_ATTACK/DEFENSE。

    官方 lua/repo 里 EFFECT_TYPE_SINGLE + EFFECT_UPDATE_ATTACK 共 1,881 次；
    我们此前只会给「选中的怪兽」改攻守（CATEGORY_ATKCHANGE），自身强化全落成空壳。
    """
    out: list[tuple[str, str, str]] = []
    for m in _STATIC_BOTH_RE.finditer(text):
        v = _STATIC_SIGN[m.group(1)] * int(m.group(2))
        word = "上升" if v > 0 else "下降"
        out.append(("EFFECT_UPDATE_ATTACK", str(v), f"攻击力{word}{abs(v)}"))
        out.append(("EFFECT_UPDATE_DEFENSE", str(v), f"守备力{word}{abs(v)}"))
    rest = _STATIC_BOTH_RE.sub("", text)
    for pat, code, label in ((_STATIC_ATK_RE, "EFFECT_UPDATE_ATTACK", "攻击力"),
                             (_STATIC_DEF_RE, "EFFECT_UPDATE_DEFENSE", "守备力")):
        for m in pat.finditer(rest):
            v = _STATIC_SIGN[m.group(1)] * int(m.group(2))
            word = "上升" if v > 0 else "下降"
            out.append((code, str(v), f"{label}{word}{abs(v)}"))
    if re.search(r"这张卡可以直接攻击", text):
        out.append(("EFFECT_DIRECT_ATTACK", None, "可以直接攻击"))
    # 攻击力上升墓地「X」卡名记述怪兽数量×N（17700005 等）
    dyn = re.search(r"攻击力上升(?:有|由)?「([^」]+)」(?:的卡名记述)?的(?:双方)?墓地的?怪兽数量[×xX*](\d+)", text)
    if dyn:
        code = _card_code(dyn.group(1))
        if code:
            n = dyn.group(2)
            out.append((
                "EFFECT_UPDATE_ATTACK",
                "function(e,c) return Duel.GetMatchingGroupCount(function(tc) "
                f"return tc:IsType(TYPE_MONSTER) and aux.IsCodeListed(tc,{code}) end,"
                f"c:GetControler(),LOCATION_GRAVE,LOCATION_GRAVE,nil)*{n} end",
                f"攻击力上升墓地「{dyn.group(1)}」卡名记述怪兽数量×{n}"))
    if re.search(r"这张卡不会被和[^。；]{0,30}?的战斗破坏", text):
        if "额外卡组" in re.search(r"这张卡不会被和([^。；]{0,30}?)的战斗破坏", text).group(1):
            out.append(("EFFECT_INDESTRUCTABLE_BATTLE",
                        "function(e,c) return c and c:IsSummonLocation(LOCATION_EXTRA) end",
                        "不会被与额外卡组特殊召唤的怪兽的战斗破坏"))
        else:
            out.append(("EFFECT_INDESTRUCTABLE_BATTLE", "1", "不会被战斗破坏"))
    return out


def _static_lock_of(text: str) -> list[tuple[str, str, str]]:
    """「这张卡不能攻击/不能作为素材/不能特殊召唤」→ 属性型效果（EFFECT_TYPE_SINGLE）。

    官方 lua/repo 里 EFFECT_CANNOT_ATTACK 597 次、EFFECT_SPSUMMON_CONDITION 667 次、
    EFFECT_CANNOT_BE_*_MATERIAL 合计 500+ 次；这些都不是「某时点发动」的效果。
    """
    out: list[tuple[str, str, str]] = []
    # 「不能攻击宣言」包含「不能攻击」子串，互斥处理
    if re.search(r"这张卡不能攻击宣言", text):
        out.append(("EFFECT_CANNOT_ATTACK_ANNOUNCE", "1", "不能攻击宣言"))
    elif re.search(r"这张卡不能攻击", text):
        out.append(("EFFECT_CANNOT_ATTACK", "1", "不能攻击"))
    if re.search(r"这张卡不能特殊召唤", text):
        out.append(("EFFECT_SPSUMMON_CONDITION", "aux.FALSE", "不能特殊召唤"))
    return out


def _field_target_of(text: str) -> str | None:
    """「自己场上的「X」怪兽/兽族怪兽不会成为对方效果的对象」→ 字段 filter。

    3.6.21：先按主语细化 filter（「X」卡名→IsCode、X族→IsRace、X属性→IsAttribute），
    取不到再退回 None（不设 filter，等于全场己方）。官方这类卡 filter 基本都是卡名/种族级。
    """
    m = re.search(r"自己场上的([^。；]{2,15}?)怪兽不会成为", text)
    if not m:
        return None
    spec = m.group(1)
    cm = re.search(r"「([^」]+)」", spec)
    if cm:
        code = _card_code(cm.group(1))
        if code:
            return f"function(e,c) return c:IsFaceup() and c:IsCode({code}) end"
    race, attr = _transform_of(spec)
    if race:
        return f"function(e,c) return c:IsFaceup() and c:IsRace({race}) end"
    if attr:
        return f"function(e,c) return c:IsFaceup() and c:IsAttribute({attr}) end"
    return None


# 普通多选 R1：让／把、其中／之中、1项、1个效果、才能发动。
# 随机、动态数量、适用对象与持续时长不在这里扩展；「各适用」仍沿用原有独立分支。
_MULTI_PHRASE_RE = re.compile(
    r"(?:从)?以下(?:的)?效果(?:之?中)?(?:，)?(?:"
    r"(?:选择|选|让|把)(?:其中)?1(?:个|项)(?:效果)?(?:，)?"
    r"(?:(?:才能)?(?:(?:把这张卡)?发动)|适用|发挥|发)"
    r"|(?:直到[^。；]{0,30}?)?各适用)")


def _ordinary_multi_match(text: str):
    """返回普通单选引导；排除选择者不同和外层重复处理的同形句。"""
    for match in _MULTI_PHRASE_RE.finditer(text):
        prefix = text[max(0, match.start() - 16):match.start()]
        if re.search(r"(?:对方|双方)(?:各自)?(?:从)?$", prefix):
            continue
        if re.match(r"[」』”]?处理重复", text[match.end():]):
            continue
        if prefix.endswith("「") and text[match.end():match.end() + 1] == "」":
            # 引号内的「从以下效果选1个适用」是引用其他卡的效果名，不是本卡多选（13500604 ①）
            continue
        return match
    return None


_SECTION_MARK_RE = re.compile(r"([①②③④⑤⑥⑦⑧⑨⑩])\s*[：:]")
# 选项文本尾巴常见 DIY 署名/卡号/水印行（309 张卡的 ● 也会吞掉下一个编号效果，靠分段切断）
_OPT_CREDIT_RE = re.compile(
    r"(?mi)^\s*(?:-{1,2}|—|－|·|•)?\s*"
    r"(?:DIY|DoItYourself|Lua\s*by|NanoBanana|失智毛玉|卡图来源|版权所属|译[:：]).*$"
    r"|^\s*[A-Za-z][A-Za-z0-9 ._\-]{1,24}制\s*$"
    r"|^\s*[A-Z]{2,4}\d{2,3}-[A-Z]{2,4}\d+\s*$")


def _effect_sections(text: str) -> list[dict]:
    """按「①②：」切段：返回 [{mark, start, end, text}]；无编号时整段 mark=None。"""
    marks = list(_SECTION_MARK_RE.finditer(text))
    if not marks:
        return [{"mark": None, "start": 0, "end": len(text), "text": text}]
    out: list[dict] = []
    if marks[0].start() > 0:
        out.append({"mark": None, "start": 0, "end": marks[0].start(),
                    "text": text[: marks[0].start()]})
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append({"mark": m.group(1), "start": m.start(), "end": end, "text": text[m.start():end]})
    return out


def _options_of(text: str) -> list[str]:
    """● 选项切分：只取这一段里的 ●，「●」之间不再跨段吞掉后面的编号效果/署名行。"""
    opts = []
    for o in re.findall(r"●([^●]+)", text):
        # 选项尾部的「②：…」是下一个效果，不是这个选项的一部分
        o = re.split(r"[①②③④⑤⑥⑦⑧⑨⑩]\s*[：:]", o)[0]
        o = _OPT_CREDIT_RE.sub("", o)
        o = o.strip().strip("。；;，, \r\n\t")
        if o:
            opts.append(o)
    return opts


def _multi_block(text: str) -> tuple[list[str], str, str | None]:
    """多效果选择 → (选项列表, 短语所在段文本, 段编号)。

    3.6.29：短语所在段先按 ①②③ 切出来再取 ●，否则最后一个选项会把后续效果整段吞掉
    （实测 644 张带该短语的卡里 309 张有粘连、221 张短语不在①段）。
    """
    if not _ordinary_multi_match(text):
        return [], "", None
    secs = _effect_sections(text)
    sec = next((s for s in secs if _ordinary_multi_match(s["text"])), None)
    if sec is None:
        return [], "", None
    opts = _options_of(sec["text"]) or _options_of(text)
    return opts, sec["text"], sec["mark"]


def _multi_choice_of(text: str) -> list[str]:
    """「从以下效果（选择/选）1个（发动/适用）」+ ● 选项 → 选项文本列表（3.6.22 多效果选择）。"""
    return _multi_block(text)[0]


def _multi_own_text(sec_text: str) -> str:
    """多选段里属于该效果本身的部分（去掉编号、●选项、多选短语），用来找它该挂到哪个效果上。"""
    t = _SECTION_MARK_RE.sub("", sec_text, count=1)
    t = re.sub(r"●[^●]+", "，", t)
    m = _ordinary_multi_match(t)
    if m:
        t = t[: m.start()]
    return t.strip("。；;，, \r\n\t")


def _strip_multi_block(text: str, sec_text: str) -> str:
    """整段剥掉多选段（连同 ①② 编号）：multi 效果由该段单独生成，
    否则段内「①：…才能发动」会被重复解析成第二个效果（13500611 gen 2 vs off 1）。"""
    idx = text.find(sec_text)
    if idx < 0:
        return _MULTI_PHRASE_RE.sub("，", re.sub(r"●[^●]+", "", text))
    return text[:idx] + "，" + text[idx + len(sec_text):]


def _attribute_reveal_cost(attributes: list[str]):
    """VS 式选项费用：展示指定一种属性，或各展示一张两种属性的手卡。"""
    codes = [ATTRS.get(name) for name in attributes]
    if not codes or any(code is None for code in codes):
        return None
    if len(codes) == 1:
        pred = f"c:IsAttribute({codes[0]}) and not c:IsPublic()"
        check = f"Duel.IsExistingMatchingCard(function(c) return {pred} end,tp,LOCATION_HAND,0,1,nil)"
        operation = ("Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_CONFIRM)\n"
                     f"\tlocal g=Duel.SelectMatchingCard(tp,function(c) return {pred} end,tp,LOCATION_HAND,0,1,1,nil)\n"
                     "\tDuel.ConfirmCards(1-tp,g)\n"
                     "\tDuel.ShuffleHand(tp)")
        return ("展示属性手卡", check, operation)
    if len(codes) == 2:
        pred = f"c:IsAttribute({'+'.join(codes)}) and not c:IsPublic()"
        check = ("Duel.GetMatchingGroup(function(c) return " + pred + " end,tp,LOCATION_HAND,0,nil)"
                 f":CheckSubGroup(aux.gfcheck,2,2,Card.IsAttribute,{codes[0]},{codes[1]})")
        operation = ("local g=Duel.GetMatchingGroup(function(c) return " + pred + " end,tp,LOCATION_HAND,0,nil)\n"
                     "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_CONFIRM)\n"
                     f"\tlocal sg=g:SelectSubGroup(tp,aux.gfcheck,false,2,2,Card.IsAttribute,{codes[0]},{codes[1]})\n"
                     "\tDuel.ConfirmCards(1-tp,sg)\n"
                     "\tDuel.ShuffleHand(tp)")
        return ("展示两种属性手卡", check, operation)
    return None


def _static_field_of(text: str) -> list[dict]:
    """「只要…存在，…不能…」类静态限制 → 字段效果（EFFECT_TYPE_FIELD）。

    官方 lua/repo：EFFECT_CANNOT_ACTIVATE 597 次、FIELD 型 EFFECT_CANNOT_BE_EFFECT_TARGET 常见。
    只做文本主语明确、filter 简单的两类；其余「对方不能把卡加入手卡」这类副作用不收。
    """
    out: list[dict] = []
    if re.search(r"攻击表示的怪兽不能把效果发动", text):
        out.append({"code": "EFFECT_CANNOT_ACTIVATE", "label": "攻击表示的怪兽不能把效果发动",
                    "range": "(1,1)", "value": "1",
                    "target": "function(e,c) return c:IsAttackPos() end"})
    if re.search(r"不持有等级的怪兽不能攻击宣言", text):
        lv = "function(e,c) return c:GetLevel()==0 end"
        out.append({"code": "EFFECT_CANNOT_ATTACK_ANNOUNCE", "label": "不持有等级的怪兽不能攻击宣言",
                    "range": "(1,1)", "value": "1", "target": lv})
        out.append({"code": "EFFECT_CANNOT_ACTIVATE", "label": "不持有等级的怪兽不能把效果发动",
                    "range": "(1,1)", "value": "1", "target": lv})
    if re.search(r"自己场上的[^。；]{0,15}?怪兽不会成为对方[^。；]{0,8}?效果的对象", text):
        out.append({"code": "EFFECT_CANNOT_BE_EFFECT_TARGET", "label": "自己场上的怪兽不会成为对方效果的对象",
                    "range": "(LOCATION_MZONE,0)", "value": "aux.tgoval", "target": _field_target_of(text)})
    quick_hand = re.search(r"对方回合自己可以把「([^」]+)」速攻魔法卡从手卡发动", text)
    if quick_hand:
        setcode = _series_code(quick_hand.group(1)) or _user_code("series", quick_hand.group(1))
        if setcode:
            out.append({"code": "EFFECT_QP_ACT_IN_NTPHAND", "label": "对方回合可以从手卡发动速攻魔法",
                        "range": "(LOCATION_HAND,0)", "value": "1", "property": None,
                        "target": f"function(c) return c:IsSetCard({setcode}) and c:IsType(TYPE_QUICKPLAY) end"})
    # 「自己场上的「X」怪兽攻击力上升场上的<种族>数量×N」：场地魔法静态加攻（10105900 ①）
    boost = re.search(r"自己场上的「([^」]+)」怪兽攻击力上升(?:双方|场上)的?([\u4e00-\u9fff]+?)族数量\s*[×xX]\s*(\d+)", text)
    if boost and boost.group(2) in RACES:
        setcode = _series_code(boost.group(1)) or _user_code("series", boost.group(1))
        if setcode:
            race = RACES[boost.group(2)]
            val = int(boost.group(3))
            out.append({
                "code": "EFFECT_UPDATE_ATTACK",
                "label": "自己场上的「%s」怪兽攻击力上升场上%s族数量×%d" % (boost.group(1), boost.group(2), val),
                "range": "(LOCATION_MZONE,0)", "loc": "LOCATION_FZONE", "property": None,
                "value": ("function(e) local tp=e:GetHandlerPlayer() "
                          "return Duel.GetMatchingGroupCount(function(c) return c:IsFaceup() "
                          f"and c:IsRace({race}) end,tp,LOCATION_MZONE,LOCATION_MZONE,nil)*{val} end"),
                "target": f"function(e,c) return c:IsSetCard({setcode}) end",
            })
    return out


def _static_sentence_of(text: str) -> list[tuple[str, str, str]]:
    return _static_self_of(text) + _static_lock_of(text)


def _extract_static(query: str) -> tuple[str, list[tuple[str, str, str]]]:
    """把自身属性型/限制型句子从正文里摘走，避免再被当成动作生成「选目标」效果。"""
    statics = _static_sentence_of(query)
    fields = _static_field_of(query)
    if not statics and not fields:
        return query, []
    kept = [p for p in re.split(r"(?<=[。；\n])", query)
            if not _static_sentence_of(p) and not _static_field_of(p)]
    return "".join(kept), statics


def _resist_of(text: str) -> list[tuple[str, str]]:
    """抗性句 → (Effect 常量, SetValue)。

    只处理主语是「这张卡」的句子；「那些怪兽不会被破坏」是给取对象目标贴的抗性，
    不能挂到这张卡上（7435529 就是这么踩坑的）。
    """
    out: list[tuple[str, str]] = []
    pats = [
        (r"不会成为[^。；]{0,12}?效果的对象|不能作为[^。；]{0,12}?效果的对象",
         "EFFECT_CANNOT_BE_EFFECT_TARGET", "aux.tgoval"),
        (r"(?:不会|不能)(?:被|因)[^。；]{0,8}?破坏",
         "EFFECT_INDESTRUCTABLE_EFFECT", "1"),
        (r"不能作为[^。；]{0,12}?攻击对象|不能成为[^。；]{0,12}?攻击对象|不能[^。；]{0,10}?选择[^。；]{0,12}?作为攻击对象",
         "EFFECT_CANNOT_BE_BATTLE_TARGET", "aux.imval1"),
        (r"不受[^。；]{0,12}?效果影响|不受效果影响",
         "EFFECT_IMMUNE_EFFECT", "1"),
        (r"效果(?:的发动)?不会(?:被)?无效|不会被无效化|发动不会无效",
         "EFFECT_CANNOT_DISABLE", "1"),
    ]
    for pat, code, val in pats:
        for m in re.finditer(pat, text):
            if code == "EFFECT_INDESTRUCTABLE_EFFECT" and "战斗" in m.group(0):
                continue
            if "这张卡" in text[max(0, m.start() - 20):m.start()]:
                out.append((code, val))
                break
    m = text.find("不会被战斗")
    if m >= 0 and "这张卡" in text[max(0, m - 20):m]:
        out.append(("EFFECT_INDESTRUCTABLE_BATTLE", "1"))
    return out


def _target_resist_of(text: str) -> list[tuple[str, str]]:
    """取对象抗性：以…为对象发动，给目标贴本回合抗性。

    与 `_resist_of` 的区别：这些句子主语是「那些怪兽/那只怪兽/对象」，
    效果要挂到 SelectTarget 选中的卡上，不能挂到这张卡上（7435529 的坑）。
    """
    if not re.search(r"以[^。；]{0,40}为对象|作为对象", text):
        return []
    out: list[tuple[str, str]] = []
    pats = [
        (r"不会成为[^。；]{0,12}?效果的对象|不能作为[^。；]{0,12}?效果的对象|不能把[^。；]{0,16}?作为[^。；]{0,8}?效果的对象",
         "EFFECT_CANNOT_BE_EFFECT_TARGET", "aux.tgoval"),
        (r"(?:不会|不能)(?:被|因)[^。；]{0,8}?破坏",
         "EFFECT_INDESTRUCTABLE_EFFECT", "1"),
        (r"不能作为[^。；]{0,12}?攻击对象|不能成为[^。；]{0,12}?攻击对象|不能[^。；]{0,10}?选择[^。；]{0,12}?作为攻击对象",
         "EFFECT_CANNOT_BE_BATTLE_TARGET", "aux.imval1"),
    ]
    for pat, code, val in pats:
        if re.search(pat, text):
            out.append((code, val))
    if "不会被战斗" in text:
        out.append(("EFFECT_INDESTRUCTABLE_BATTLE", "1"))
    return out


def split_conditions(text: str) -> tuple[str, list[str]]:
    """抽出条件句；并列条件按「或/或者」= or、「并且/且/以及/同时」= and 合并。

    以前每种句式只 re.search 第一处，遇到「自己场上有怪兽存在或者对方场上有怪兽存在」
    这类并列句只留下一个分支，另一个静默丢失。
    """
    hits = []
    for pat, expr in COND_PATTERNS:
        for m in re.finditer(pat, text):
            hits.append((m.start(), m.end(), expr, m))
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    chosen = []
    last_end = 0
    for h in hits:
        if h[0] >= last_end:
            chosen.append(h)
            last_end = h[1]
    if not chosen:
        return text, []
    groups: list[str] = []
    prev_end = chosen[0][1]
    s0, e0, expr0, m0 = chosen[0]
    groups.append(_sub_groups(expr0, m0))
    for s, e, expr, m in chosen[1:]:
        between = text[prev_end:s]
        pred = _sub_groups(expr, m)
        if re.search(r"[或]", between):
            groups[-1] = f"({groups[-1]} or {pred})"
        else:  # 并且/且/以及/逗号直连 → 与前面的条件同时成立
            groups.append(pred)
        prev_end = e
    # 把匹配到的条件从正文里删掉，剩下的才是效果处理
    for s, e, _, _ in sorted(chosen, key=lambda h: -h[0]):
        text = text[:s] + text[e:]
    return text, groups


def _sub_groups(expr: str, m) -> str:
    return re.sub(r"\\(\d)", lambda mm: m.group(int(mm.group(1))), expr) if "\\" in expr else expr


def _desc_preds(desc: str) -> list[str]:
    """把「「沧吟星海」速攻魔法卡」「有「X」的卡名记述的1只怪兽」等代价/检索描述
    转成过滤谓词，供通用送墓/丢弃代价与检索共用。

    没识别出任何限定词时返回空列表（调用方自己决定是否退化成 true）。
    """
    preds: list[str] = []
    # 「「X」怪兽或者植物族怪兽」是并集：不能把系列与种族写成 AND（71710071 ②③）。
    alt_q = re.search(r"「([^」]+)」怪兽(?:或者|或)([^。；，]{1,4}?)族怪兽", desc)
    if alt_q:
        name = alt_q.group(1)
        code = _card_code(name)
        if code:
            qpred = f"c:IsCode({code})"
        else:
            sc = _series_code(name) or _user_code("series", name)
            qpred = f"c:IsSetCard({sc})" if sc else None
        race = RACES.get(alt_q.group(2))
        if qpred and race:
            return [f"(c:IsType(TYPE_MONSTER) and ({qpred} or c:IsRace({race})))"]
    listed = re.search(r"有[「『“](.+?)[」』”](?:怪兽)?的卡名记述", desc)
    if listed:
        name = listed.group(1)
        code = _card_code(name)
        if code is not None:
            preds.append(f"aux.IsCodeListed(c,{code})")
        else:
            sc = _series_code(name) or _user_code("series", name)
            if sc:
                preds.append(f"aux.IsSetNameMonsterListed(c,{sc})")
    else:
        q = re.search(r"[「『“](.+?)[」』”]", desc)
        if q:
            name = q.group(1)
            code = _card_code(name)
            if code is not None:
                preds.append(f"c:IsCode({code})")
            else:
                sc = _series_code(name) or _user_code("series", name)
                if sc:
                    preds.append(f"c:IsSetCard({sc})")
    desc_types = re.sub(r"[「『“].*?[」』”]", "", desc)
    if "速攻魔法" in desc_types:
        preds.extend(["c:IsType(TYPE_SPELL)", "c:IsType(TYPE_QUICKPLAY)"])
    elif "魔法" in desc_types and "魔法与陷阱" not in desc_types:
        preds.append("c:IsType(TYPE_SPELL)")
    elif "陷阱" in desc_types and "魔法与陷阱" not in desc_types:
        preds.append("c:IsType(TYPE_TRAP)")
    for cue, typ in TYPE_CUES:
        if re.search(cue, desc_types) and typ not in preds:
            preds.append(typ)
    race, attr = _transform_of(desc_types)
    if race:
        preds.append(f"c:IsRace({race})")
    if attr:
        preds.append(f"c:IsAttribute({attr})")
    return preds


def _cost_desc_preds(desc: str) -> list[str]:
    """代价/条件里的对象描述 → 过滤谓词，比 _desc_preds 多处理等级与「怪兽」兜底。"""
    preds = _desc_preds(desc)
    if "怪兽" in desc and not any("IsType(" in p for p in preds):
        preds.append("c:IsType(TYPE_MONSTER)")
    lv = re.search(r"(\d+)星(以上|以下)?", desc)
    if lv and not any("IsLevel" in p for p in preds):
        if lv.group(2) == "以上":
            preds.append(f"c:IsLevelAbove({lv.group(1)})")
        elif lv.group(2) == "以下":
            preds.append(f"c:IsLevelBelow({lv.group(1)})")
        else:
            preds.append(f"c:IsLevel({lv.group(1)})")
    return preds


def split_cost(text: str) -> tuple[str, tuple[str, str, str] | None]:
    # 先剥掉「①：」「1回合1次，」「可以」这类前缀，费用常在它们后面
    t = text.lstrip()
    prefix = ""
    m = re.match(r"^[，,。．\s]+", t)
    if m:
        prefix, t = m.group(0), t[m.end():]
    m = re.match(r"^[①②③④⑤⑥⑦⑧⑨⑩]\s*[：:]?", t)
    if m:
        prefix, t = prefix + m.group(0), t[m.end():]
    m = re.match(r"^[，,。．\s]+", t)
    if m:
        prefix, t = prefix + m.group(0), t[m.end():]
    m = re.match(r"(?:\d+|[一二])\s*回合\s*(?:\d+|[一二])\s*次[，,]?", t)
    if m:
        prefix, t = prefix + m.group(0), t[m.end():]
    m = re.match(r"(?:可以|可|能|也可以)", t)
    if m:
        prefix, t = prefix + m.group(0), t[m.end():]
    # 前置条件句（「这张卡特殊召唤的场合，」「自己场上有…的场合，」）挂回 prefix，
    # 后面的「从卡组把…送去墓地才能发动」才是代价（13501511 等）
    m = re.match(r"^[^。；，]{1,28}?的场合[，,]", t)
    if m:
        prefix, t = prefix + m.group(0), t[m.end():]
    # 公开一只指定属性的手卡怪兽；等级在后续限制中使用时记入 Label。
    revealed = re.match(r"把手卡的1只([光暗地水炎风神])属性怪兽给对方观看(?:才能发动)?(?:，|,)?", t)
    if revealed:
        attr = ATTRS[revealed.group(1)]
        filt = f"function(c) return c:IsAttribute({attr}) and not c:IsPublic() end"
        op = (f"local g=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_HAND,0,1,1,nil)\n"
              "\tDuel.ConfirmCards(1-tp,g)\n"
              "\te:SetLabel(g:GetFirst():GetLevel())\n"
              "\tDuel.ShuffleHand(tp)")
        rest = prefix + t[revealed.end():]
        return rest, (revealed.group(0),
                      f"Duel.IsExistingMatchingCard({filt},tp,LOCATION_HAND,0,1,nil)", op)
    # 公开自身以外的系列手卡：处理阶段要用 LabelObject 找回被公开的卡。
    paired = re.search(r"把这张卡以外的手卡1只[「『“](.+?)[」』”]怪兽给对方观看(?:，|,)?", t)
    if paired:
        setcode = _series_code(paired.group(1)) or _user_code("series", paired.group(1))
        if setcode:
            filt = (f"function(c) return c:IsSetCard({setcode}) and c:IsType(TYPE_MONSTER) "
                    "and not c:IsPublic() end")
            op = (f"local sc=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_HAND,0,1,1,e:GetHandler()):GetFirst()\n"
                  "\tDuel.ConfirmCards(1-tp,sc)\n\tDuel.ShuffleHand(tp)\n"
                  "\tsc:CreateEffectRelation(e)\n\te:SetLabelObject(sc)")
            rest = prefix + t[:paired.start()] + t[paired.end():]
            return rest, (paired.group(0),
                          f"Duel.IsExistingMatchingCard({filt},tp,LOCATION_HAND,0,1,e:GetHandler())", op)
    # 卡组送墓 cost 的「有X卡名记述／自身以外」不能退化成任意卡送墓。
    listed = re.search(r"有[「『“](.+?)[」』”]的卡名记述", t)
    deck_send = re.match(r"^从(?:自己)?卡组把[^。；，]{1,100}?卡送去墓地(?:，|,)?", t)
    if listed and deck_send:
        listed_code = _card_code(listed.group(1))
        if listed_code:
            preds = [f"aux.IsCodeListed(c,{listed_code})", "c:IsAbleToGraveAsCost()"]
            excluded = re.search(r"[「『“](.+?)[」』”]以外", deck_send.group(0))
            if excluded:
                excluded_code = _card_code(excluded.group(1))
                if excluded_code:
                    preds.insert(1, f"not c:IsCode({excluded_code})")
            filt = "function(c) return " + " and ".join(preds) + " end"
            op = (f"local g=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_DECK,0,1,1,nil)\n"
                  "\tDuel.SendtoGrave(g,REASON_COST)")
            rest = prefix + t[:deck_send.start()] + t[deck_send.end():]
            return rest, (deck_send.group(0),
                          f"Duel.IsExistingMatchingCard({filt},tp,LOCATION_DECK,0,1,nil)", op)
    # 通用「从卡组/手卡/额外卡组把…送去墓地才能发动」代价（16324005/16324010/13501511 等）
    loc_map = {"卡组": "LOCATION_DECK", "手卡": "LOCATION_HAND", "额外卡组": "LOCATION_EXTRA",
               "墓地": "LOCATION_GRAVE", "场上": "LOCATION_MZONE"}
    send_m = re.match(r"从(?:自己的?)?(卡组|手卡|额外卡组)(?:[·・](卡组|手卡|墓地|场上))?把([^。；]{1,90}?)送去墓地(?:才能发动)?[，,]?", t)
    send_rev = None
    if not send_m:
        send_rev = re.match(r"把([^。；]{1,90}?)从(?:自己的?)?(卡组|手卡|额外卡组)送去墓地(?:才能发动)?[，,]?", t)
    if send_m or send_rev:
        if send_m:
            loc_tokens = [send_m.group(1)] + ([send_m.group(2)] if send_m.group(2) else [])
            desc = send_m.group(3)
            rest_start, rest_end = send_m.start(), send_m.end()
            label = send_m.group(0)
        else:
            desc = send_rev.group(1)
            loc_tokens = [send_rev.group(2)]
            rest_start, rest_end = send_rev.start(), send_rev.end()
            label = send_rev.group(0)
        if "这张卡" not in desc:
            preds = _desc_preds(desc)
            if "或者" in desc:
                groups = [_desc_preds(part) for part in desc.split("或者")]
                if all(groups):
                    preds = ["(" + " or ".join("(" + " and ".join(group) + ")" for group in groups) + ")"]
            if not preds:
                preds = ["c:IsAbleToGraveAsCost()"]
            else:
                preds.append("c:IsAbleToGraveAsCost()")
            if "有" in desc and "卡名记述" in desc:
                if not any("IsCodeListed" in p or "IsSetCard" in p for p in preds[:1]):
                    pass
            excluded = re.search(r"[「『“](.+?)[」』”]以外", desc)
            if excluded:
                ex = _card_code(excluded.group(1))
                if ex is not None:
                    preds.insert(0, f"not c:IsCode({ex})")
            filt = "function(c) return " + " and ".join(preds) + " end"
            locs = "+".join(dict.fromkeys(loc_map[tok] for tok in loc_tokens if tok in loc_map))
            if locs:
                cn = re.match(r"(\d+)张", desc)
                ncard = cn.group(1) if cn else "1"
                op = (f"local g=Duel.SelectMatchingCard(tp,{filt},tp,{locs},0,{ncard},{ncard},nil)\n"
                      "\tDuel.SendtoGrave(g,REASON_COST)")
                check = f"Duel.IsExistingMatchingCard({filt},tp,{locs},0,{ncard},nil)"
                rest = prefix + t[:rest_start] + t[rest_end:]
                return rest, (label, check, op)
    # 「把这张卡以外的1张手卡丢弃才能发动」（17700053）
    disc_other = re.match(r"把这张卡以外的(\d+)张手卡丢弃(?:才能发动)?[，,]?", t)
    if disc_other:
        n = disc_other.group(1)
        check = f"Duel.IsExistingMatchingCard(Card.IsDiscardable,tp,LOCATION_HAND,0,{n},e:GetHandler())"
        op = (f"local g=Duel.SelectMatchingCard(tp,Card.IsDiscardable,tp,LOCATION_HAND,0,{n},{n},e:GetHandler())\n"
              "\tDuel.SendtoGrave(g,REASON_COST+REASON_DISCARD)")
        rest = prefix + t[:disc_other.start()] + t[disc_other.end():]
        return rest, (disc_other.group(0), check, op)
    # 「从手卡丢弃1张卡才能发动」（16340030/16340035/16340040）：这张卡要在手卡特殊召唤，
    # 所以代价不能是自身；官方 check 用 e:GetHandler() 排除。
    disc_hand = re.match(r"从手卡丢弃(\d+)张卡(?:才能发动)?[，,]?", t)
    if disc_hand:
        n = disc_hand.group(1)
        check = f"Duel.IsExistingMatchingCard(Card.IsDiscardable,tp,LOCATION_HAND,0,{n},e:GetHandler())"
        op = f"Duel.DiscardHand(tp,Card.IsDiscardable,{n},{n},REASON_COST+REASON_DISCARD)"
        rest = prefix + t[:disc_hand.start()] + t[disc_hand.end():]
        return rest, (disc_hand.group(0), check, op)
    # 「从手卡把这张卡和1只…怪兽丢弃才能发动」（13501331）
    disc_self = re.match(r"从手卡把这张卡和(\d+)只([^。；]{1,60}?)丢弃(?:才能发动)?[，,]?", t)
    if disc_self:
        n = disc_self.group(1)
        preds = _desc_preds(disc_self.group(2)) or ["true"]
        preds.append("c:IsDiscardable()")
        filt = "function(c) return " + " and ".join(preds) + " end"
        check = (f"e:GetHandler():IsDiscardable() and "
                 f"Duel.IsExistingMatchingCard({filt},tp,LOCATION_HAND,0,{n},e:GetHandler())")
        op = (f"local g=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_HAND,0,{n},{n},e:GetHandler())\n"
              "\tg:AddCard(e:GetHandler())\n\tDuel.SendtoGrave(g,REASON_COST+REASON_DISCARD)")
        rest = prefix + t[:disc_self.start()] + t[disc_self.end():]
        return rest, (disc_self.group(0), check, op)
    # 「把自己场上1只…怪兽解放才能发动」：带条件的解放代价（如 13501510 的兽族二重怪兽）
    rel = re.search(r"把(自己|对方)?场上(?:的)?(\d+)只?([^。；，]{0,25}?)怪兽解放(?:才能发动)?[，,]?", t)
    if rel:
        n = rel.group(2)
        desc = rel.group(3)
        preds = []
        if "二重" in desc:
            preds.append("c:IsType(TYPE_DUAL)")
        elif "融合" in desc:
            preds.append("c:IsType(TYPE_FUSION)")
        elif "同调" in desc:
            preds.append("c:IsType(TYPE_SYNCHRO)")
        elif "超量" in desc:
            preds.append("c:IsType(TYPE_XYZ)")
        elif "连接" in desc:
            preds.append("c:IsType(TYPE_LINK)")
        elif "仪式" in desc:
            preds.append("c:IsType(TYPE_RITUAL)")
        qm = re.search(r"[「『“](.+?)[」』”]", desc)
        if qm:
            qcode = _card_code(qm.group(1))
            if qcode:
                preds.append(f"c:IsCode({qcode})" if "卡名记述" not in desc
                             else f"aux.IsCodeListed(c,{qcode})")
        race, attr = _transform_of(desc)
        if race:
            preds.append(f"c:IsRace({race})")
        if attr:
            preds.append(f"c:IsAttribute({attr})")
        if not preds:
            preds = ["true"]
        filt = "function(c) return " + " and ".join(preds) + " end"
        op = (f"local g=Duel.SelectReleaseGroup(tp,{filt},{n},{n},nil)\n"
              "\tDuel.Release(g,REASON_COST)")
        rest = prefix + t[:rel.start()] + t[rel.end():]
        return rest, (rel.group(0),
                      f"Duel.CheckReleaseGroup(tp,{filt},{n},nil)", op)
    # 「让场上1张「X」卡回到手卡才能发动」是回手费用，不是效果处理。
    to_hand = re.search(r"让场上1张[「『“]([^」』”]+)[」』”]卡回到(?:持有者)?手卡(?:才能发动)?[，,]?", t)
    if to_hand:
        setcode = _series_code(to_hand.group(1)) or _user_code("series", to_hand.group(1))
        code = _card_code(to_hand.group(1))
        pred = f"c:IsSetCard({setcode})" if setcode else (f"c:IsCode({code})" if code else None)
        if pred:
            filt = f"function(c) return c:IsFaceup() and {pred} and c:IsAbleToHandAsCost() end"
            op = ("Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_RTOHAND)\n"
                  f"\tlocal g=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_ONFIELD,0,1,1,nil)\n"
                  "\tDuel.SendtoHand(g,nil,REASON_COST)")
            rest = prefix + t[:to_hand.start()] + t[to_hand.end():]
            return rest, (to_hand.group(0),
                          f"Duel.IsExistingMatchingCard({filt},tp,LOCATION_ONFIELD,0,1,nil)", op)
    # 「自己墓地有…存在的场合或者把手卡/额外卡组…给对方观看才能发动」（13501551 / 71710311）
    or_rev = re.search(r"(自己(墓地|手卡|场上)有([^。；，]{1,30}?)存在的场合)或者([^。；]{1,60}?)给对方观看才能发动[，,]?", t)
    if or_rev:
        cloc = {"墓地": "LOCATION_GRAVE", "手卡": "LOCATION_HAND",
                "场上": "LOCATION_ONFIELD"}[or_rev.group(2)]
        cpreds = _cost_desc_preds(or_rev.group(3)) or ["true"]
        f1 = "function(c) return " + " and ".join(cpreds) + " end"
        rclause = or_rev.group(4)
        rloc = "LOCATION_HAND" if "手卡" in rclause else "LOCATION_EXTRA"
        rm = re.search(r"\d*[只张](.+)$", rclause)
        rdesc = rm.group(1) if rm else rclause
        rpreds = _cost_desc_preds(rdesc) or ["true"]
        if rloc == "LOCATION_HAND":
            rpreds.append("not c:IsPublic()")
        f2 = "function(c) return " + " and ".join(rpreds) + " end"
        tail = ("\te:SetLabelObject(g:GetFirst())" if rloc == "LOCATION_EXTRA"
                else "\tDuel.ShuffleHand(tp)")
        op = (f"local b1=Duel.IsExistingMatchingCard({f1},tp,{cloc},0,1,nil)\n"
              f"\tlocal b2=Duel.IsExistingMatchingCard({f2},tp,{rloc},0,1,nil)\n"
              "\tlocal op=aux.SelectFromOptions(tp,{b1,aux.Stringid(id,1)},{b2,aux.Stringid(id,2)})\n"
              "\tif op==2 then\n"
              "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_CONFIRM)\n"
              f"\t\tlocal g=Duel.SelectMatchingCard(tp,{f2},tp,{rloc},0,1,1,nil)\n"
              "\t\tDuel.ConfirmCards(1-tp,g)\n"
              f"{tail}\n"
              "\tend")
        check = (f"Duel.IsExistingMatchingCard({f1},tp,{cloc},0,1,nil) or "
                 f"Duel.IsExistingMatchingCard({f2},tp,{rloc},0,1,nil)")
        rest = prefix + t[:or_rev.start()] + t[or_rev.end():]
        return rest, (or_rev.group(0), check, op)

    # 「把额外卡组/从额外卡组…给对方观看才能发动」「把手卡…给对方观看才能发动」
    rev = re.search(r"((?:从|把)?额外卡组(?:把)?|把手卡)(?:的)?(\d+)只?([^。；]{1,50}?)给对方观看才能发动[，,]?", t)
    if rev:
        loc = "LOCATION_EXTRA" if "额外卡组" in rev.group(1) else "LOCATION_HAND"
        desc = rev.group(3)
        excl = None
        if "其他" in desc or "以外" in desc:
            excl = "e:GetHandler()"
            desc = re.sub(r"其他(?:的)?|这张卡以外(?:的)?", "", desc)
        preds = _cost_desc_preds(desc) or ["true"]
        if loc == "LOCATION_HAND":
            preds.append("not c:IsPublic()")
        filt = "function(c) return " + " and ".join(preds) + " end"
        n = rev.group(2) or "1"
        ex = f",{excl}" if excl else ",nil"
        op = ("Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_CONFIRM)\n"
              f"\tlocal g=Duel.SelectMatchingCard(tp,{filt},tp,{loc},0,{n},{n}{ex})\n"
              "\tDuel.ConfirmCards(1-tp,g)")
        if loc == "LOCATION_EXTRA":
            op += "\n\te:SetLabelObject(g:GetFirst())"
        else:
            op += "\n\tDuel.ShuffleHand(tp)"
        check = f"Duel.IsExistingMatchingCard({filt},tp,{loc},0,{n}{ex})"
        rest = prefix + t[:rev.start()] + t[rev.end():]
        return rest, (rev.group(0), check, op)

    # 通用位置代价：「从(手卡·墓地/额外卡组…)把…除外/送去墓地/解放才能发动」（含「各」）
    loc_words = {"手卡": "LOCATION_HAND", "卡组": "LOCATION_DECK", "额外卡组": "LOCATION_EXTRA",
                 "墓地": "LOCATION_GRAVE", "场上": "LOCATION_ONFIELD"}
    gc = re.search(r"从(?:自己的?)?((?:手卡|卡组|额外卡组|墓地|场上)(?:(?:[·・和、]|以及)(?:手卡|卡组|额外卡组|墓地|场上))*)(各)?把([^。；]{1,90}?)(里侧表示|里侧)?(除外|送去墓地|解放)才能发动[，,]?", t)
    hc = None
    if not gc:
        hc = re.search(r"把(手卡|卡组|额外卡组|墓地|场上)(?:的)?([^。；]{1,90}?)(里侧表示|里侧)?(除外|送去墓地|解放)才能发动[，,]?", t)
    if (gc or hc) and "这张卡" not in (gc.group(3) if gc else hc.group(2)):
        if gc:
            tokens = re.split(r"[·・和、]|以及", gc.group(1))
            each = bool(gc.group(2))
            desc = gc.group(3)
            verb = (gc.group(4) or "") + gc.group(5)
            whole, r_start, r_end = gc.group(0), gc.start(), gc.end()
        else:
            tokens = [hc.group(1)]
            each = False
            desc = hc.group(2)
            verb = (hc.group(3) or "") + hc.group(4)
            whole, r_start, r_end = hc.group(0), hc.start(), hc.end()
        excl = "e:GetHandler()" if "这张卡以外" in desc else None
        if excl is None and tokens == ["墓地"] and verb.endswith("除外"):
            # 墓地发动的自身效果：从自己墓地除外怪兽作为代价时通常不能把这张卡自身除外。
            excl = "e:GetHandler()"
        cnt_m = re.match(r"(\d+|[一二])\s*[只张]", desc)
        n = {"一": "1", "二": "2"}.get(cnt_m.group(1), cnt_m.group(1)) if cnt_m else "1"
        clean = re.sub(r"^(\d+|[一二])\s*[只张]", "", desc)
        clean = clean.replace("这张卡以外", "").replace("这张卡的", "")
        preds = _cost_desc_preds(clean)
        if verb.endswith("除外"):
            if "里侧表示" in clean:
                preds.insert(0, "c:IsFacedown()")
            preds.append("c:IsAbleToRemoveAsCost()")
        elif verb.endswith("送去墓地"):
            preds.append("c:IsDiscardable()" if tokens == ["手卡"] and not each
                         else "c:IsAbleToGraveAsCost()")
        elif verb.endswith("解放"):
            preds.append("c:IsReleasable()")
        if not preds:
            preds = ["true"]
        filt = "function(c) return " + " and ".join(preds) + " end"
        ex = f",{excl}" if excl else ",nil"
        ops, checks = [], []
        for tok in tokens:
            L = loc_words[tok]
            if tok == "手卡" and verb.endswith("送去墓地") and not each:
                exh = f",{excl}" if excl else ",e:GetHandler()"
                ops.append(f"Duel.DiscardHand(tp,{filt},{n},{n},REASON_COST+REASON_DISCARD{exh})")
                checks.append(f"Duel.IsExistingMatchingCard({filt},tp,{L},0,{n}{ex})")
                continue
            if verb.endswith("除外"):
                act = f"Duel.Remove(g,{'POS_FACEDOWN' if '里侧' in verb else 'POS_FACEUP'},REASON_COST)"
            elif verb.endswith("送去墓地"):
                act = "Duel.SendtoGrave(g,REASON_COST)"
            else:
                act = "Duel.Release(g,REASON_COST)"
            if each:
                ops.append(f"Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_{'REMOVE' if verb.endswith('除外') else 'TOGRAVE'})\n"
                           f"\tlocal g=Duel.SelectMatchingCard(tp,{filt},tp,{L},0,{n},{n}{ex})\n\t{act}")
            else:
                ops.append(f"local g=Duel.SelectMatchingCard(tp,{filt},tp,{L},0,{n},{n}{ex})\n\t{act}")
            checks.append(f"Duel.IsExistingMatchingCard({filt},tp,{L},0,{n}{ex})")
        op = "\n\t".join(ops)
        check = " and ".join(checks)
        rest = prefix + t[:r_start] + t[r_end:]
        return rest, (whole, check, op)

    # 「把这张卡以外自己场上的1张卡解放才能发动」（37210110）
    rel_other = re.search(r"把(?:这张卡以外)?(?:自己|双方)?场上(?:的)?(\d+|[一二])?(张|只)?([^。；，]{0,25}?)解放才能发动[，,]?", t)
    if rel_other:
        n = {"一": "1", "二": "2"}.get(rel_other.group(1) or "1", rel_other.group(1) or "1")
        desc = rel_other.group(3)
        preds = _cost_desc_preds(desc) or ["c:IsReleasable()"]
        if not any("IsReleasable" in p for p in preds):
            preds.append("c:IsReleasable()")
        filt = "function(c) return " + " and ".join(preds) + " end"
        excl = "e:GetHandler()" if "这张卡以外" in rel_other.group(0) else "nil"
        op = (f"local g=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_ONFIELD,0,{n},{n},{excl})\n"
              "\tlocal tc=g:GetFirst()\n\te:SetLabelObject(tc)\n\tDuel.Release(tc,REASON_COST)")
        check = f"Duel.IsExistingMatchingCard({filt},tp,LOCATION_ONFIELD,0,{n},{excl})"
        rest = prefix + t[:rel_other.start()] + t[rel_other.end():]
        return rest, (rel_other.group(0), check, op)

    for pat, check, op in COST_PATTERNS:
        m = re.search(pat, t)
        if m:
            n = m.group(1) if m.groups() else ""
            rest = prefix + t[:m.start()] + t[m.end():]
            return rest, (m.group(0), check.format(n=n), op.format(n=n))
    return text, None


_PHASE_CLAUSE = r"(?:自己[·・]对方|双方|对方|自己)的?(?:主要阶段[12]|主要阶段|准备阶段|结束阶段|战斗阶段|抽卡阶段)"
_PHASE_CLAUSE_RE = re.compile(r"^(?P<lead>[①②③④⑤⑥⑦⑧⑨⑩]?\s*[：:]?)\s*(?P<phase>" + _PHASE_CLAUSE + r")\s*[，,]?\s*")


def _split_cost_keep_phase(text: str):
    """「自己·对方的结束阶段把墓地的这张卡除外才能发动」：剥代价时保留时点短语。

    代价被剥掉后若连带删掉「…阶段才能发动」，规则解析就看不到时点，
    效果会被降级成起动效果（13131361 ②）。
    """
    m = _PHASE_CLAUSE_RE.match(text)
    if m:
        rest = text[m.end():]
        sub_clean, sub_cost = split_cost(rest)
        if sub_cost and rest.startswith(sub_cost[0]):
            return m.group("lead") + m.group("phase") + "才能发动" + sub_clean, sub_cost
    return split_cost(text)


def _split_numbered_costs(text: str):
    """逐①②段剥 cost，避免②的超量素材/墓地除外被错挂到①。

    无编号文本完整保留旧行为；编号段前的规则区若单独带 cost，仍作为 legacy cost
    交给第一段。每个编号只消费一次，防止同段多动作块重复支付。
    """
    secs = _effect_sections(text)
    if not any(s["mark"] for s in secs):
        query, legacy = _split_cost_keep_phase(text)
        return query, {}, legacy
    costs = {}
    legacy = None
    parts = []
    for sec in secs:
        cleaned, cost = _split_cost_keep_phase(sec["text"])
        parts.append(cleaned)
        if cost:
            if sec["mark"]:
                costs[sec["mark"]] = cost
            elif legacy is None:
                legacy = cost
    return "".join(parts), costs, legacy


def _raw_effect_mark(eff: dict, query: str) -> str | None:
    """解析器可能丢掉只含时点的上一句；用首个动作在清洗后原文的位置回溯编号。"""
    src = (eff.get("timing") or "") + (eff.get("text") or "")
    hit = _SECTION_MARK_RE.search(src)
    if hit:
        return hit.group(1)
    for st in eff.get("steps") or []:
        pos = query.find(st.get("raw") or "")
        if pos < 0:
            continue
        marks = list(_SECTION_MARK_RE.finditer(query[:pos]))
        if marks:
            return marks[-1].group(1)
    return None


def _find(name: str):
    """源码运行与 PyInstaller 单目录打包（_MEIPASS / exe 同目录）都能找到数据文件。"""
    import sys
    from pathlib import Path

    for base in (Path(__file__).resolve().parent, Path(sys.executable).resolve().parent,
                 Path(__file__).resolve().parent.parent):
        p = base / name
        if p.exists():
            return p
    raise FileNotFoundError(name)


_REF_ROWS: list | None = None


_CORPUS: object | None = None


def _corpus_conn():
    """lua_corpus.db 只读连接（复用，不每次开）。"""
    global _CORPUS
    if _CORPUS is None:
        import sqlite3

        _CORPUS = sqlite3.connect(f"file:{_find('lua_corpus.db')}?mode=ro", uri=True)
    return _CORPUS


def _ref_rows() -> list:
    """(id, name, desc) 列表，只加载一次。"""
    global _REF_ROWS
    if _REF_ROWS is None:
        import sqlite3

        db = sqlite3.connect(f"file:{_find('lua_corpus.db')}?mode=ro", uri=True)
        ids = {r[0] for r in db.execute("select id from scripts")}
        cdb = sqlite3.connect(f"file:{_find('ygo_cards_standard.db')}?mode=ro", uri=True)
        _REF_ROWS = [r for r in cdb.execute("select id,name,desc_norm from cards") if r[0] in ids]
    return _REF_ROWS


def retrieve(query: str, k: int = 3) -> list[dict]:
    """在 2,999 份有脚本的卡里找描述最接近的几张，供人工对照或模型改写参考。"""
    rows = _ref_rows()

    def grams(t: str) -> set[str]:
        return {t[i:i + 2] for i in range(len(t) - 1)}

    qg = grams(query)
    scored = []
    for cid, name, desc in rows:
        d = grams(desc or "")
        if not d:
            continue
        scored.append((len(qg & d) / (len(qg | d) or 1), cid, name, desc))
    scored.sort(reverse=True)
    return [{"score": round(s, 3), "id": cid, "name": name, "desc": desc}
            for s, cid, name, desc in scored[:k]]


def check_refs(text: str, effects: list[Effect]) -> list[str]:
    """和最近邻真实卡对比 Category，差异只作提示，不改生成结果。"""
    try:
        hits = retrieve(text, 1)
        if not hits or hits[0]["score"] < 0.45:   # 太不像就不提示，免得噪音
            return []
        conn = _corpus_conn()
        theirs = set()
        for row in conn.execute("select category from effects where card_id=?", (hits[0]["id"],)):
            theirs |= set((row[0] or "").split("+")) - {""}
        ours = set()
        for eff in effects:
            for st in eff.steps:
                cat = ACTIONS.get(st.actions[0], (None,))[0] if st.actions else None
                if cat:
                    ours |= set(cat.split("+")) - {""}
        missing = theirs - ours
        if missing:
            return [f"最相近的真实卡「{hits[0]['name']}」还带 {','.join(sorted(missing))}，确认描述是否漏写"]
    except Exception:
        return []
    return []


# 「效果句」的特征词：出现任何一个就说明这段是效果文本，不能当风味文本丢掉
_REAL_CUES = re.compile(
    r"才能|可以|场合|时才能|时，|阶段|回合|①|②|③|④|"
    r"不能|不会|不受|当作|视为|变成|得到|拥有|上升|下降|"
    r"破坏|召唤|除外|送去|加入|抽|丢弃|无效|回复|解放|"
    r"效果|伤害|素材|指示物|攻击力|守备力|等级")


# 出现这些就是「有正经效果文本」：哪怕解析失败也要留空壳，不能当风味文本吞掉
_EFFECT_TEXT = re.compile(
    r"[①②③④⑤⑥⑦⑧⑨⑩]|才能发动|可以发动|发动。|的场合|主要阶段|主要阶段|准备阶段|"
    r"结束阶段|战斗阶段|回合|阶段")


def _is_flavor(text: str) -> bool:
    """是不是「效果外文本」（风味描述、召唤素材、规则说明）。

    只在整段一个动作都识别不出来时才被调用。判断标准是保守的：只要出现任何
    效果特征词就当成效果（宁可留个空壳也不要把真效果吞掉）。
    """
    if not text:
        return False
    if _REAL_CUES.search(text):
        return False
    return len(text.strip()) >= 6


# 召唤规则句：官方脚本不注册成效果（写在召唤条件里），生成成 IGNITION 是假效果
_RULE_ONLY_RE = re.compile(r"不能(?:通常|特殊)?召唤|不能作为[^。；]{0,12}素材")


def _is_rule_only(e) -> bool:
    """整段只有召唤规则、没有任何动作/费用时，不是效果。"""
    txt = (e.timing or "") + "".join(s.raw for s in e.steps)
    if not txt or e.procedure or e.cost or any(s.actions for s in e.steps):
        return False
    return bool(_RULE_ONLY_RE.search(txt))


# 卡文里的署名行（DIY 包常见）：不是效果，出现在效果里会生成莫名的空壳
_MARKS_RE = re.compile(
    r"(?mi)^\s*(?:-{1,2}|—|－|·|•)?\s*"
    r"(?:DIY|DoItYourself|DoItYourself|Lua\s*by|NanoBanana|失智毛玉|卡图来源|译[:：]).*$")
# 灵摆刻度行（←9【灵摆】9→）和分区标记（【怪兽效果】【怪兽描述】【灵摆效果】）：
# 不是效果文本，留着会被切段器当成一段「没有动作的效果」
_PEND_SCALE_RE = re.compile(r"[←→]?\s*\d+\s*【灵摆】\s*\d+\s*[←→]?")
_PEND_MARK_RE = re.compile(r"【\s*(?:怪兽|灵摆|P)?\s*(?:效果|描述)\s*】")
# 收集编号 / 水印行：TD03-EN031、-NanoBanana制 之类
_SETCODE_RE = re.compile(r"(?mi)^\s*[A-Z]{2,4}\d{2,3}-[A-Z]{2,4}\d+\s*$")
_WATERMARK_RE = re.compile(r"(?mi)^\s*[-—－·•]?\s*[A-Za-z][A-Za-z0-9 ._\-]{1,24}制\s*$")
# 总述句/规则说明：不属于任何一条效果，留在效果文本里会变成「识别不出动作」的空壳。
# 注意：「规则上也当作…」是有效的卡名变更信息，不能在这里剥掉（否则改名永远解析不到）。
_NOTE_SENT_RE = re.compile(r"这个卡名.*?1回合")


_CREDIT_RE = re.compile(
    r"^(?:-*\s*(?:LUA?|Script)\s*[Bb][Yy]\b|版权所属|Paradight|Thousends Hallowers|bo良ki影"
    r"|[A-Z]{2,4}\d{2,4}-[A-Z]{2}\d{3,4}|PID=|CF\d+|※|--|DoItYourself|DIY)"
)
_LATIN_ONLY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 '&.,()\-]{0,38}$")


def _strip_notes(text: str) -> str:
    # 全角括号是官方卡文的注释性说明（「（已激活的倒计时可在基本分处查看）」），
    # 不是效果，留着会被当成一段动作生成多余的 IGNITION 效果
    text = re.sub(r"（[^）]{0,60}）", "", text)
    text = _MARKS_RE.sub("", text)
    text = _PEND_SCALE_RE.sub("", text)
    text = _PEND_MARK_RE.sub("", text)
    text = _SETCODE_RE.sub("", text)
    text = _WATERMARK_RE.sub("", text)
    parts = re.split(r"(?<=。)|\n", text)
    keep = []
    for p in parts:
        s = p.strip()
        if not s or _NOTE_SENT_RE.search(s):
            continue
        # 署名/版权/卡号/纯英文行：DIY 卡尾部常见，留着会顶掉第一段效果
        if _CREDIT_RE.search(s) or _LATIN_ONLY_RE.match(s):
            continue
        keep.append(p)
    return "".join(keep)


def _unique_on_field_of(text: str, name: str) -> int | None:
    """「X／这个卡名的卡在自己场上只能有1张表侧表示存在」的通用规则。"""
    m = re.search(
        r"(?:[「『“]([^」』”]+)[」』”]|这个卡名的卡|这张卡的卡名)"
        r"在自己场上只能有1张表侧表示存在", text)
    if not m:
        return None
    return _card_code(m.group(1) or name)


def _named_pred_of(name: str, monster: bool) -> tuple[str | None, list[int]]:
    """卡名／系列名共用解析：怪兽优先按系列，具体卡名作为兜底。"""
    setcode = _series_code(name) or _user_code("series", name)
    code = _card_code(name)
    if monster and setcode:
        return f"c:IsSetCard({setcode})", []
    if code:
        return f"c:IsCode({code})", [code]
    if setcode:
        return f"c:IsSetCard({setcode})", []
    return None, []


def _presence_filter_of(clause: str) -> tuple[str, str, str, list[int]] | None:
    """指定卡／系列在场条件 →（卡过滤器，自己区域，对方区域，卡名登记）。

    同时覆盖「自己场上有」「自己场上存在」「双方场上存在」以及「A或B」，
    供持续条件与发动条件共用，避免每张某系列卡都新增一个正则。
    """
    clause = clause.strip().strip("，,。； ")
    clause = re.sub(r"^只要", "", clause)
    clause = re.sub(r"(?:的场合)?(?:才能发动)?$", "", clause)
    m = re.fullmatch(r"(?:(自己|对方|双方)?场上)(?:有|存在)(.+?)(?:存在)?", clause)
    if not m:
        return None
    owner = m.group(1) or "双方"
    specs = re.split(r"或者|或", m.group(2))
    preds = []
    all_monsters = True
    monster_context = any(spec.strip().endswith("怪兽") for spec in specs)
    aux_codes = []
    for spec in specs:
        spec = spec.strip()
        # 「A怪兽或B」中的 B 也按怪兽理解区域；但卡名谓词仍区分系列与具体卡。
        explicit_monster = spec.endswith("怪兽")
        monster = explicit_monster or (monster_context and not spec.endswith("卡"))
        token = re.sub(r"(?:怪兽|卡)?$", "", spec)
        qm = re.fullmatch(r"[「『“]([^」』”]+)[」』”]", token)
        if not qm:
            return None
        pred, codes = _named_pred_of(qm.group(1), explicit_monster)
        if not pred:
            return None
        preds.append(pred)
        aux_codes += codes
        all_monsters = all_monsters and monster
    pred = "c:IsFaceup() and (" + " or ".join(preds) + ")"
    if owner == "自己":
        sloc, oloc = "LOCATION_ONFIELD", "0"
    elif owner == "对方":
        sloc, oloc = "0", "LOCATION_ONFIELD"
    else:
        sloc = oloc = "LOCATION_ONFIELD"
    if all_monsters:
        sloc = sloc.replace("LOCATION_ONFIELD", "LOCATION_MZONE")
        oloc = oloc.replace("LOCATION_ONFIELD", "LOCATION_MZONE")
    return pred, sloc, oloc, list(dict.fromkeys(aux_codes))


def _presence_condition_of(clause: str) -> str | None:
    hit = _presence_filter_of(clause)
    if not hit:
        return None
    pred, sloc, oloc, _ = hit
    return f"Duel.IsExistingMatchingCard(function(c) return {pred} end,tp,{sloc},{oloc},1,nil)"


def _activation_conditions_of(prefix: str) -> list[str] | None:
    """把发动前缀拆成回合、指定卡在场及 COND_PATTERNS 的可组合条件。"""
    prefix = _SECTION_MARK_RE.sub("", prefix.strip(), count=1)
    prefix = re.sub(r"才能发动$", "", prefix.strip().strip("。； "))
    if not prefix.strip("，, "):
        return []
    conditions = []
    for clause in re.split(r"[，,]", prefix):
        clause = clause.strip()
        if not clause:
            continue
        if clause == "自己回合":
            conditions.append("Duel.GetTurnPlayer()==tp")
            continue
        if clause == "对方回合":
            conditions.append("Duel.GetTurnPlayer()~=tp")
            continue
        if clause == "自己主要阶段":
            conditions.append("Duel.GetTurnPlayer()==tp and "
                              "(Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2)")
            continue
        presence = _presence_condition_of(clause)
        if presence:
            conditions.append(presence)
            continue
        rest, generic = split_conditions(clause)
        if generic and not rest.strip("，,。； "):
            conditions += generic
            continue
        return None
    return conditions


def _spell_field_target_of(spec: str) -> dict | None:
    """持续效果的对象描述 → TargetRange／Target filter／需登记的卡名。"""
    spec = spec.strip()
    # 「X以外的双方场上的…」与「双方场上的X以外的…」是同一种对象描述。
    lead = re.match(r"([「『“][^」』”]+[」』”]以外的)(?=(?:自己|对方|双方)场上的)", spec)
    prefix = ""
    if lead:
        prefix = lead.group(1)
        spec = spec[lead.end():]
    m = re.fullmatch(r"(自己|对方|双方)场上的(.+)", spec)
    if not m:
        return None
    owner, body = m.group(1), prefix + m.group(2)
    monster = "怪兽" in body
    if owner == "自己":
        sloc, oloc = "LOCATION_ONFIELD", "0"
    elif owner == "对方":
        sloc, oloc = "0", "LOCATION_ONFIELD"
    else:
        sloc = oloc = "LOCATION_ONFIELD"
    if monster:
        sloc = sloc.replace("LOCATION_ONFIELD", "LOCATION_MZONE")
        oloc = oloc.replace("LOCATION_ONFIELD", "LOCATION_MZONE")
    preds = []
    aux_codes = []
    excluded = re.search(r"[「『“]([^」』”]+)[」』”]以外的", body)
    if excluded:
        code = _card_code(excluded.group(1))
        if not code:
            return None
        preds.append(f"not c:IsCode({code})")
        aux_codes.append(code)
        body = body.replace(excluded.group(0), "")
    if "表侧表示的" in body:
        preds.append("c:IsFaceup()")
    named = re.search(r"[「『“]([^」』”]+)[」』”]", body)
    if named:
        pred, codes = _named_pred_of(named.group(1), monster)
        if not pred:
            return None
        preds.append(pred)
        aux_codes += codes
    if "永续陷阱卡" in body:
        preds += ["c:IsType(TYPE_TRAP)", "c:IsType(TYPE_CONTINUOUS)"]
    elif "通常怪兽" in body:
        preds.append("c:IsType(TYPE_NORMAL)")
    elif not named and body not in ("卡", "怪兽", "表侧表示的卡", "表侧表示的怪兽"):
        return None
    target = "function(e,c) return " + " and ".join(preds or ["true"]) + " end"
    return {"range": f"{sloc},{oloc}", "target": target,
            "aux_codes": list(dict.fromkeys(aux_codes))}


def _continuous_spell_rules_of(text: str) -> list[tuple[str, dict]]:
    """从编号段提取魔陷区持续抗性／免疫，允许同卡其他效果照常解析。"""
    rules = []
    for sec in _effect_sections(text):
        raw = _SECTION_MARK_RE.sub("", sec["text"], count=1).strip()
        m = re.match(r"只要这张卡在(?:魔法与陷阱|魔法·陷阱)区域存在[，,](.+?)。?$", raw, re.S)
        if m:
            body = m.group(1).strip()
        elif raw.startswith("只要"):
            # 永续魔陷的条件型 FIELD 效果常省略“这张卡在魔陷区存在”。
            body = re.sub(r"^只要", "", raw).strip().rstrip("。")
        else:
            continue
        condition = None
        present_pred = None
        present_aux = []
        if body.startswith("自己场上") and "，" in body:
            cond_text, body = body.split("，", 1)
            presence = _presence_filter_of(cond_text)
            if not presence:
                continue
            present_pred, sloc, oloc, present_aux = presence
            condition = f"Duel.IsExistingMatchingCard(function(c) return {present_pred} end,tp,{sloc},{oloc},1,nil)"
        eff = re.fullmatch(r"(.+?)不会被(?:(战斗)[·・])?效果破坏", body)
        code = "EFFECT_INDESTRUCTABLE_EFFECT"
        clones = ["EFFECT_INDESTRUCTABLE_BATTLE"] if eff and eff.group(2) else []
        value = "1"
        if not eff:
            eff = re.fullmatch(
                r"(.+?)不受(对方|其他)(?:的)?(怪兽|魔法[·・]陷阱|魔法|陷阱)?卡?的效果影响", body)
            code = "EFFECT_IMMUNE_EFFECT"
            clones = []
        if not eff:
            continue
        target_text = eff.group(1)
        if present_pred and re.fullmatch(r"那些怪兽以外的自己场上的卡", target_text):
            target = {"range": "LOCATION_MZONE,0",
                      "target": f"function(e,c) return not ({present_pred}) end", "aux_codes": present_aux}
        else:
            target = _spell_field_target_of(target_text)
        if not target:
            continue
        if code == "EFFECT_IMMUNE_EFFECT":
            source = ("te:GetOwnerPlayer()==1-e:GetHandlerPlayer()"
                      if eff.group(2) == "对方" else "te:GetOwner()~=e:GetHandler()")
            type_map = {"怪兽": "TYPE_MONSTER", "魔法": "TYPE_SPELL", "陷阱": "TYPE_TRAP"}
            type_expr = ""
            if eff.group(3) in ("魔法·陷阱", "魔法・陷阱"):
                type_expr = " and te:IsActiveType(TYPE_SPELL+TYPE_TRAP)"
            elif eff.group(3):
                type_expr = " and te:IsActiveType(" + type_map[eff.group(3)] + ")"
            value = f"function(e,te) return {source}{type_expr} end"
        rule = {"mode": "continuous", "label": "魔陷区持续静态效果", "code": code,
                "clone_codes": clones, "value": value, "with_activate": True, **target}
        if condition:
            rule["condition"] = condition
        rules.append((sec["text"], rule))
    return rules


def _turn_rule_of(body: str) -> dict | None:
    """当回合玩家限制／怪兽不能发动 → 通用 operation 描述。"""
    body = body.strip().strip("。； ")
    phase = None
    pm = re.search(r"主要阶段([12])之内", body)
    if pm:
        phase = int(pm.group(1))
    m = re.fullmatch(
        r"(?:这个回合的主要阶段[12]之内|这个回合|直到回合结束时)[，,]?"
        r"(对方|自己)不能把魔法[·・]陷阱卡发动", body)
    if m:
        operation = {"code": "EFFECT_CANNOT_ACTIVATE",
                     "range": "0,1" if m.group(1) == "对方" else "1,0",
                     "value": "function(e,re,tp) return re:IsHasType(EFFECT_TYPE_ACTIVATE) end",
                     "reset": "RESET_PHASE+PHASE_END"}
        if phase:
            operation["condition"] = f"function(e) return Duel.GetCurrentPhase()==PHASE_MAIN{phase} end"
        return {"operations": [operation], "phase": phase, "label": "当回合魔法·陷阱发动限制"}
    m = re.fullmatch(r"这个回合[，,]?(对方|自己)不能从卡组把卡加入手卡", body)
    if m:
        rng = "0,1" if m.group(1) == "对方" else "1,0"
        return {"operations": [
            {"code": "EFFECT_CANNOT_TO_HAND", "range": rng,
             "target": "aux.TargetBoolFunction(Card.IsLocation,LOCATION_DECK)",
             "reset": "RESET_PHASE+PHASE_END"},
            {"code": "EFFECT_CANNOT_DRAW", "range": rng, "reset": "RESET_PHASE+PHASE_END"},
        ], "phase": None, "label": "当回合从卡组加手限制"}
    m = re.fullmatch(
        r"(对方|自己)场上的(?:全部)?表侧表示怪兽"
        r"(?:在这个回合也|这个回合|直到回合结束时)?不能把效果发动", body)
    if m:
        opponent = m.group(1) == "对方"
        return {"disable_group": True, "disable_owner": "0" if opponent else "tp",
                "target_check": ("Duel.IsExistingMatchingCard(aux.NegateMonsterFilter,tp,"
                                 f"{'0' if opponent else 'LOCATION_MZONE'},"
                                 f"{'LOCATION_MZONE' if opponent else '0'},1,nil)"),
                "category": "CATEGORY_DISABLE", "phase": None,
                "label": "当回合场上怪兽不能发动效果"}
    m = re.fullmatch(
        r"这个回合[，,]?(对方|自己|双方)不能作魔法[·・]陷阱卡的效果使用以及发动[·・]盖放", body)
    if m:
        rng = {"对方": "0,1", "自己": "1,0", "双方": "1,1"}[m.group(1)]
        return {"operations": [
            {"code": "EFFECT_CANNOT_ACTIVATE", "range": rng,
             "value": "function(e,re,tp) return re:IsActiveType(TYPE_SPELL+TYPE_TRAP) end",
             "reset": "RESET_PHASE+PHASE_END"},
            {"code": "EFFECT_CANNOT_SSET", "range": rng, "target": "aux.TRUE",
             "reset": "RESET_PHASE+PHASE_END"},
        ], "phase": None, "label": "当回合魔法·陷阱使用及盖放限制"}
    return None


def _spell_rule_of(text: str) -> dict | None:
    """由通用条件、对象和限制组件组成完整的单规则魔陷。"""
    continuous = _continuous_spell_rules_of(text)
    if len(continuous) == 1:
        remaining = text.replace(continuous[0][0], "", 1)
        remaining = re.sub(
            r"[①②③④⑤⑥⑦⑧⑨⑩]?\s*[：:]?\s*(?:[「『“][^」』”]+[」』”]|这个卡名的卡|这张卡的卡名)"
            r"在自己场上只能有1张表侧表示存在[。．]?", "", remaining)
        if not remaining.strip("。；，, \r\n\t"):
            return continuous[0][1]
    work = re.sub(r"这个卡名在规则上也当[做作][「『“][^」』”]+[」』”]卡来使用[。．]?", "", text)
    # 普通魔法可以直接写「这个回合…」，没有「才能发动」前缀也仍是发动效果。
    plain = re.match(r"\s*[①②③④⑤⑥⑦⑧⑨⑩]?\s*[：:]?([^。．]+)", work, re.S)
    if plain:
        turn = _turn_rule_of(plain.group(1))
        trailing = work[plain.end():].strip("。．\n\r\t ")
        if turn and (not trailing or not re.search(r"[。．●]", trailing)):
            return {"mode": "activation", **turn}
    m = re.match(r"\s*([①②③④⑤⑥⑦⑧⑨⑩]?\s*[：:]?[^。．]*才能发动)[。．]([^。．]+)", work, re.S)
    if not m:
        return None
    # DIY 署名／考据可能粘在效果句号后；若后面还有真实效果段则不能提前返回。
    trailing = work[m.end():].strip("。．\n\r\t ")
    if trailing and not re.search(r"DoItYourself|DIY|MidJourney|制图|●", trailing, re.I):
        return None
    turn = _turn_rule_of(m.group(2))
    if not turn:
        return None
    conditions = _activation_conditions_of(m.group(1))
    if conditions is None:
        return None
    if turn.get("phase"):
        conditions.append(f"Duel.GetCurrentPhase()<=PHASE_MAIN{turn['phase']}")
    rule = {"mode": "activation", **turn}
    if conditions:
        rule["condition"] = " and ".join(conditions)
    return rule


_CHAIN_NEGATE_RE = re.compile(r"包含以下其中任意种效果的魔法[·・]陷阱[·・]怪兽的效果发动时")

_COUNT_LIMIT_RE = re.compile(r"[一1]回合[^。；\n]{0,14}?(?:1次|一次)")


def _count_limit_specs(text: str) -> dict:
    """解析「1回合1次」类限制句，返回按效果编号分配的限制类型。

    name_all：整卡或多个编号效果共享一次（渲染成 SetCountLimit(1,id)）；
    name_marks：卡名限制的编号效果，默认各自独立；shared_marks 是其中
    明确写了「其中任意1个」等合计限制的例外；
    own_marks：仅限制该效果自身（渲染成 SetCountLimit(1)）。
    """
    name_all = False
    name_marks: set[str] = set()
    shared_marks: set[str] = set()
    # 「这个卡名的①②的效果1回合各能使用1次」「这个卡名的效果1回合只能使用1次」
    for m in re.finditer(
            r"(?:这个|该|此)?卡名的?([①②③④⑤⑥⑦⑧⑨⑩]*)(?:的?效果)?[一1]回合[^。；\n]{0,14}?(?:1次|一次)",
            text):
        marks = m.group(1)
        if marks:
            name_marks.update(marks)
        else:
            name_all = True
    # 「XX」的①②的效果1回合各能使用1次
    for m in re.finditer(
            r"[「『“][^」』”]{1,30}[」』”]的?([①②③④⑤⑥⑦⑧⑨⑩]{1,10})的效果[^。；\n]{0,14}?(?:1次|一次)",
            text):
        name_marks.update(m.group(1))
    # 只有明确的「其中任意1个」等措辞才把多个编号合并为同一次数代码；
    # 「各能使用1次」必须逐编号独立，否则①用后②③会被误锁。
    for m in re.finditer(
            r"(?:这个|该|此)?卡名的?([①②③④⑤⑥⑦⑧⑨⑩]+)(?:的?效果)?[一1]回合[^。；\n]*",
            text):
        if re.search(r"其中任意|任意1[个种]|其中1[个种]", m.group(0)):
            shared_marks.update(m.group(1))
    # 「「卡名」1回合只能发动1张」：只限制这张卡的发动一次（官方用
    # SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)），不影响其他编号效果。
    activation_name_limit = bool(re.search(
        r"[「『“][^」』”]{1,30}[」』”]\s*[一1]回合只能(?:发动|使用)1张", text))
    own_marks: set[str] = set()
    for sec in _effect_sections(text):
        mark = sec["mark"]
        if not mark:
            continue
        sec_text = _SECTION_MARK_RE.sub("", sec["text"], count=1)
        sec_text = re.sub(
            r"(?:这个|该|此)?卡名的?[①②③④⑤⑥⑦⑧⑨⑩]*(?:的?效果)?[一1]回合[^。；\n]{0,14}?(?:1次|一次)",
            "", sec_text)
        if _COUNT_LIMIT_RE.search(sec_text):
            own_marks.add(mark)
    return {"name_all": name_all, "name_marks": name_marks,
            "shared_marks": shared_marks, "own_marks": own_marks,
            "activation_name_limit": activation_name_limit}


_RITUAL_LOC = {"手卡": "LOCATION_HAND", "卡组": "LOCATION_DECK", "墓地": "LOCATION_GRAVE"}


def _ritual_proc_of(text: str) -> dict | None:
    """识别「等级合计直到…仪式召唤的怪兽的等级以上为止…把1只X仪式怪兽仪式召唤」段。"""
    if "等级合计直到变成仪式召唤的怪兽的等级以上" not in text:
        return None
    m = re.search(
        r"从(?:自己的?)?\s*(手卡·墓地|手卡·卡组|卡组·墓地|手卡|卡组|墓地)"
        r"(?:[^。；，]{0,12}?)?把1只([^。；，]{0,12}?)仪式怪兽仪式召唤", text)
    if not m:
        return None
    locs = [_RITUAL_LOC[p.strip()] for p in re.split(r"[·・]", m.group(1))
            if p.strip() in _RITUAL_LOC]
    if not locs:
        return None
    race, _ = _transform_of(m.group(2) or "")
    sub = re.search(r"作为解放的代替而从自己墓地让(.{1,12}?)怪兽回到卡组", text)
    exrace = _transform_of(sub.group(1))[0] if sub else None
    hand_quick = ("对方主要阶段" in text) and ("观看" in text)
    grave = "被效果送去墓地的场合" in text
    if not hand_quick and not grave:
        return None
    return {"loc": "+".join(locs), "race": race, "exrace": exrace,
            "hand_quick": hand_quick, "grave": grave}


_SP_LOC = {"手卡": "LOCATION_HAND", "手卡·卡组": "LOCATION_HAND+LOCATION_DECK",
           "手卡·墓地": "LOCATION_HAND+LOCATION_GRAVE", "卡组": "LOCATION_DECK",
           "墓地": "LOCATION_GRAVE"}
_SP_ZONE = {"中央": "0x4", "左端": "0x1", "右端": "0x10"}


def _sp_cond_of(text: str) -> str | None:
    """SPSUMMON_PROC 的 spcon 条件表达式（不含 GetLocationCount）。"""
    m = re.search(r"自己场上有名字带有「(.+?)」的怪兽表侧表示存在的场合", text)
    if m:
        code = _series_code(m.group(1)) or _user_code("series", m.group(1))
        if not code:
            return None
        return ("Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() "
                f"and c:IsSetCard({code}) end,tp,LOCATION_MZONE,0,1,nil)")
    m = re.search(r"(?:双方)?场上存在「(.+?)」怪兽的场合", text)
    if m:
        code = _series_code(m.group(1)) or _user_code("series", m.group(1))
        if not code:
            return None
        return ("Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() "
                f"and c:IsSetCard({code}) and c:IsType(TYPE_MONSTER) end,"
                "tp,LOCATION_MZONE,LOCATION_MZONE,1,nil)")
    m = re.search(r"自己场上有「(.+?)」怪兽存在的场合", text)
    if m:
        card = _card_code(m.group(1))
        code = card or _series_code(m.group(1)) or _user_code("series", m.group(1))
        if not code:
            return None
        pred = f"c:IsCode({code})" if card else f"c:IsSetCard({code})"
        return ("Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and "
                f"{pred} and c:IsType(TYPE_MONSTER) end,tp,LOCATION_MZONE,0,1,nil)")
    m = re.search(r"自己场上有「(.+?)」(?:卡)?存在的场合", text)
    if m:
        card = _card_code(m.group(1))
        code = card or _series_code(m.group(1)) or _user_code("series", m.group(1))
        if not code:
            return None
        pred = f"c:IsCode({code})" if card else f"c:IsSetCard({code})"
        return ("Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and "
                f"{pred} end,tp,LOCATION_ONFIELD,0,1,nil)")
    m = re.search(r"自己场上(?:没有|不存在)怪兽(?:存在的场合|的场合)或者有「(.+?)」怪兽(?:存在的场合|的场合)", text)
    if m:
        card = _card_code(m.group(1))
        code = card or _series_code(m.group(1)) or _user_code("series", m.group(1))
        if code:
            pred = f"c:IsCode({code})" if card else f"c:IsSetCard({code})"
            return ("(Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)==0 or "
                    "Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and "
                    f"{pred} and c:IsType(TYPE_MONSTER) end,tp,LOCATION_MZONE,0,1,nil))")
    if re.search(r"自己场上(?:没有|不存在)怪兽(?:存在的场合|的场合)", text):
        return "Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)==0"
    m = re.search(r"对方场上有「(.+?)」怪兽存在的场合", text)
    if m:
        card = _card_code(m.group(1))
        code = card or _series_code(m.group(1)) or _user_code("series", m.group(1))
        if not code:
            return None
        pred = f"c:IsCode({code})" if card else f"c:IsSetCard({code})"
        return ("Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and "
                f"{pred} and c:IsType(TYPE_MONSTER) end,tp,0,LOCATION_MZONE,1,nil)")
    return None


_SP_TYPE = {"二重": "TYPE_DUAL", "融合": "TYPE_FUSION", "同调": "TYPE_SYNCHRO",
            "超量": "TYPE_XYZ", "连接": "TYPE_LINK", "仪式": "TYPE_RITUAL"}


def _sp_pair_desc(desc: str):
    for key, val in _SP_TYPE.items():
        if key in desc:
            return ("Card.IsType", val)
    race, _ = _transform_of(desc)
    if race:
        return ("Card.IsRace", race)
    return None


def _spsummon_rule_of(text: str, source_text: str) -> dict | None:
    """识别「这张卡可以…从手卡特殊召唤」的规则/特殊召唤（SPSUMMON_PROC）。"""
    if "特殊召唤" not in text or "这张卡可以" not in text:
        return None
    if "才能发动" in text or "发动。" in text or "可以发动" in text:
        return None
    m = re.search(r"这张卡可以(.{0,60}?)特殊召唤", text)
    if not m:
        return None
    tail = m.group(1)
    loc_m = re.search(r"从(手卡·卡组|手卡·墓地|手卡|卡组|墓地)", tail)
    if not loc_m:
        return None
    loc = _SP_LOC.get(loc_m.group(1))
    if not loc:
        return None
    rule: dict = {"loc": loc, "kind": "plain", "cond": None,
                  "cond_src": text[:m.start()], "limit": None}
    if re.search(r"这个卡名的?[①②③④⑤⑥⑦⑧⑨⑩]*的?(?:方法)?的特殊召唤[^。；\n]{0,8}?(?:1次|一次)", source_text):
        rule["limit"] = "oath"
    elif re.search(r"特殊召唤1回合(?:只)?(?:能)?有1次|特殊召唤1回合只能有1次", source_text):
        rule["limit"] = "name"
    # 区域限定
    zm = re.search(r"往自己的?(中央|左端|右端)的主要怪兽区域", tail)
    if zm:
        rule["kind"] = "zone"
        rule["zone"] = _SP_ZONE[zm.group(1)]
        return rule
    # 丢弃手卡
    dm = re.search(r"丢弃(\d+)张手卡", tail)
    if dm:
        rule["kind"] = "discard"
        rule["n"] = int(dm.group(1))
        cm = re.search(r"这个(?:方法)?特殊召唤的这张卡的卡名当作「(.+?)」使用", text)
        if cm:
            rule["change_code"] = _card_code(cm.group(1))
        return rule
    # 两只怪兽送墓
    pm = re.search(r"把(?:自己场上的)?(?:表侧表示的)?1只(.{1,12}?)和1只(.{1,12}?)送去墓地", tail)
    if pm:
        p1 = _sp_pair_desc(pm.group(1))
        p2 = _sp_pair_desc(pm.group(2))
        if p1 and p2:
            rule["kind"] = "pair"
            rule["pair"] = (p1, p2)
            return rule
    cond = _sp_cond_of(rule["cond_src"])
    if rule["cond_src"] and cond is None:
        # 仅当标记前缀后面确有条件句时才放弃；「①：这张卡可以…」只有编号
        if re.search(r"场合|阶段|期间|状态|时|回合", rule["cond_src"]):
            return None
    rule["cond"] = cond
    return rule


def _operation_restriction_of(text: str) -> dict | None:
    """识别“发动后注册玩家限制”的公共句式，并保留其前置发动／费用文本。"""
    ranges = {"自己": "1,0", "对方": "0,1", "双方": "1,1"}
    loc_codes = {"卡组": "LOCATION_DECK", "墓地": "LOCATION_GRAVE", "除外": "LOCATION_REMOVED"}
    m = re.search(
        r"这个回合[，,]?(对方|自己|双方)不能从((?:卡组|墓地|除外)(?:[·・](?:卡组|墓地|除外))*)把卡盖放",
        text)
    if m:
        locations = [loc_codes[token] for token in re.split(r"[·・]", m.group(2))]
        trigger = "对方把卡盖放的场合" if "对方把卡盖放的场合" in text[:m.start()] else None
        return {"kind": "set_lock", "start": m.start(), "range": ranges[m.group(1)],
                "locations": "+".join(locations), "timing": trigger,
                "condition": "ep==1-tp" if trigger else None}
    m = re.search(
        r"直到下次的对方的主要阶段1结束时[，,]?(对方|自己|双方)不能把比给对方观看的怪兽等级高的怪兽特殊召唤",
        text)
    if m and re.search(r"把手卡的1只[光暗地水炎风神]属性怪兽给对方观看", text[:m.start()]):
        return {"kind": "summon_level_lock", "start": m.start(), "range": ranges[m.group(1)],
                "timing": None, "reset": "RESET_PHASE+PHASE_MAIN1+RESET_OPPO_TURN"}
    return None


def parse_effects(query: str, kind: str | None = None, allow_procedure: bool = True) -> list[Effect]:
    # 全角数字直接转半角：否则 \d 会把「４」塞进 IsLevel(４) 之类的代码位置
    query = query.translate(_FULLWIDTH_DIGITS)
    # 「1回合只能使用1次/各能使用1次」：官方脚本 59% 有 SetCountLimit，不是所有效果都带；
    # 先按编号归属记下来（卡名共享 / 仅本效果），剥掉总述句后再挂到对应 Effect 上
    limit_spec = _count_limit_specs(query)
    limited = bool(_COUNT_LIMIT_RE.search(query))
    _has_limit_spec = bool(limit_spec["name_all"] or limit_spec["name_marks"]
                           or limit_spec["own_marks"])

    def _limit_of(mark, force_shared=False):
        if limit_spec.get("activation_name_limit") and mark in (None, "①"):
            return "name_oath"
        if mark is not None and mark in limit_spec["name_marks"]:
            return ("name" if force_shared or mark in limit_spec["shared_marks"]
                    else "name_each")
        if limit_spec["name_all"] and mark is not None:
            return "name"
        if mark is not None and mark in limit_spec["own_marks"]:
            return "own"
        if mark is None and limit_spec["name_all"]:
            return "name"
        if limited and not _has_limit_spec:
            # 兜底：措辞未被限制句模式捕获时保留旧的全场限制行为
            return "name"
        return False
    # 「这张卡可以从手卡特殊召唤」类限制句在剥离总述前记录
    _sp_oath = bool(re.search(
        r"这个卡名的?[①②③④⑤⑥⑦⑧⑨⑩]*的?方法?的特殊召唤[^。；\n]{0,10}?(?:1次|一次)",
        query))
    _sp_name_limit = bool(re.search(
        r"作为这张卡[①②③④⑤⑥⑦⑧⑨⑩]*的特殊召唤[^。；\n]{0,10}?(?:1次|一次)",
        query))
    # 署名行/总述句先去掉，否则它们会被当成「一段没有动作的效果」生成空壳
    query = _strip_notes(query)
    # 静态魔陷规则必须从剥离前的完整原文识别；普通动作解析看不到其中的条件。
    source_text = query
    # 「主要阶段1开始时才能发动。直到下次的自己抽卡阶段，双方不能把效果怪兽召唤·特殊召唤」：
    # 发动条件 + 双方效果怪兽召唤·特殊召唤限制（17700054）。
    if (kind in ("spell", "trap")
            and re.search(r"自己主要阶段1开始时才能发动[。，,;；]?\s*"
                          r"直到下次的自己抽卡阶段，?双方不能把效果怪兽召唤·特殊召唤", query)):
        _heat = Effect("主要阶段1开始时")
        _heat.src_text = query
        _heat.heatwave_ban = True
        return [_heat]
    # 「①：每次「X」以外的卡的效果让对方受到伤害发动。给与对方N伤害。」：
    # 魔法／陷阱的持续伤害触发（17700037）；拆成发动效果 + FIELD 强制触发。
    _dmg_trigger = re.search(
        r"每次「[^」]+」以外的卡的效果让对方受到伤害发动[。，,;；]?\s*(给与对方\d+伤害)",
        query)
    if _dmg_trigger and kind in ("spell", "trap"):
        _trg = Effect("每次对方受到伤害发动")
        _trg.src_text = query
        _sub = parse_effects(_dmg_trigger.group(1), None)
        if _sub:
            _trg.steps = list(_sub[0].steps)
        return [_trg]
    # 只有“发动＋费用＋持续限制”而没有普通选卡动作的段，单独保留为效果。
    # 限制句本身不是特殊召唤／盖放动作，不能交给 ACTIONS 形成假操作。
    operation_restrictions = []
    for sec in list(_effect_sections(query)):
        spec = _operation_restriction_of(sec["text"])
        if spec is None:
            continue
        prefix = sec["text"][:spec["start"]]
        _, restriction_cost = split_cost(prefix)
        generated = Effect(spec.get("timing"))
        generated.cost = restriction_cost
        generated.limit = _limit_of(sec["mark"])
        generated.src_text = sec["text"]
        generated.operation_restriction = spec
        if spec.get("condition"):
            generated.conditions.append(spec["condition"])
        operation_restrictions.append(generated)
        query = query.replace(sec["text"], " ", 1)
    # 连接召唤后授予的「进行战斗时对方直到伤害步骤结束不能发动效果」属于
    # 召唤效果本身，不是新的起动／触发效果；成功召唤后才注册到连接怪兽上。
    link_battle_grants = set()
    link_grant_re = re.compile(
        r"。?\s*这个效果连接召唤的怪兽得到以下效果[。；]?\s*"
        r"●\s*这张卡进行战斗(?:的场合|时)[，,]\s*"
        r"对方直到伤害步骤结束时(?:卡的效果不能发动|不能把卡的效果发动)[。；]?")
    rewritten_sections = []
    for sec in _effect_sections(query):
        section_text = sec["text"]
        if "连接召唤" in section_text:
            section_text, grant_count = link_grant_re.subn("。", section_text)
            if grant_count:
                link_battle_grants.add(sec["mark"])
        rewritten_sections.append(section_text)
    query = "".join(rewritten_sections)
    # 素材授予段的引导句会被通用条件切分剥掉，必须在任何清洗之前记录②③归属与素材条件。
    material_grants = {}
    material_grant_sections = []
    for sec in _effect_sections(query):
        intro = sec["text"].split("●", 1)[0]
        if "为素材作超量召唤的怪兽得到以下效果" in intro and "●" in sec["text"]:
            condition = _material_grant_condition(intro)
            material_grants[sec["mark"]] = condition
            material_grant_sections.append((sec["text"], condition))

    # 「可以从以下选择1个，把那属性的手卡的怪兽各1只给对方观看发动」不是结算时选项：
    # 官方把每个 ● 注册为独立 QUICK_O，各自使用属性展示费用，共用该编号的次数限制。
    attribute_option_effects = []
    for sec in list(_effect_sections(query)):
        if "可以从以下选择1个，把那属性的手卡的怪兽各1只给对方观看发动" not in sec["text"]:
            continue
        for option in _options_of(sec["text"]):
            hit = re.fullmatch(r"([光暗地水炎风神](?:[·・][光暗地水炎风神])*)[：:](.*)", option, re.S)
            if not hit:
                continue
            attributes = re.split(r"[·・]", hit.group(1))
            reveal_cost = _attribute_reveal_cost(attributes)
            body = hit.group(2).strip()
            if reveal_cost is None or not body:
                continue
            for generated in parse_effects("自己·对方回合才能发动。" + body, kind, False):
                if not generated.steps and not generated.resist:
                    continue
                generated.cost = reveal_cost
                generated.limit = _limit_of(sec["mark"], force_shared=True)
                generated.attribute_option = True
                generated.timing = "自己·对方回合"
                generated.src_text = body
                if len(generated.steps) == 1:
                    # parse 会把「选对方场上1只表侧表示怪兽，那个攻击力…」
                    # 截成「那个攻击力…」；过滤与区域推导需要完整目标前缀。
                    generated.steps[0].raw = body
                # 属性展示选项沿用官方公共时点：攻守变化可在伤害计算前发动；
                # 战斗抗性可在主要阶段（能够进入战斗阶段时）或战斗阶段发动。
                if any(step.actions and step.actions[0] in ("攻击力", "守备力")
                       and "最低" not in (step.raw or "") for step in generated.steps):
                    generated.conditions.append("aux.dscon(e,tp,eg,ep,ev,re,r,rp)")
                if generated.resist and generated.resist[0] == "EFFECT_INDESTRUCTABLE_BATTLE":
                    generated.conditions.append("aux.bpcon(e,tp,eg,ep,ev,re,r,rp)")
                attribute_option_effects.append(generated)
        query = _strip_multi_block(query, sec["text"])

    # 「这张卡可以从手卡特殊召唤」：官方是 EFFECT_TYPE_FIELD + EFFECT_SPSUMMON_PROC，
    # 不是起动效果。先整段摘出，单独渲染。
    spsummon_rules = []
    if kind not in ("spell", "trap"):
        for sec in _effect_sections(query):
            spec = _spsummon_rule_of(sec["text"], source_text)
            if spec is not None:
                if _sp_oath:
                    spec["limit"] = "oath"
                elif _sp_name_limit:
                    spec["limit"] = "name"
                spec["mark"] = sec["mark"]
                spec["text"] = sec["text"]
                spsummon_rules.append(spec)
        for spec in spsummon_rules:
            query = query.replace(spec["text"], " ", 1)
    # 仪式召唤段（「等级合计直到变成仪式召唤的怪兽的等级以上为止…把1只X仪式怪兽仪式召唤」）：
    # 普通动作解析会把素材解放误当成代价/独立效果，先整段摘出，后面单独生成仪式召唤块。
    ritual_procs = []
    if kind not in ("spell", "trap"):
        for sec in _effect_sections(query):
            if not sec["mark"] or "仪式召唤" not in sec["text"]:
                continue
            spec = _ritual_proc_of(sec["text"])
            if spec is not None:
                spec["mark"] = sec["mark"]
                spec["text"] = sec["text"]
                ritual_procs.append(spec)
        for spec in ritual_procs:
            query = query.replace(spec["text"], " ", 1)
    # 静态仪式素材段：「仪式召唤进行的场合，可以作为…把墓地的这张卡除外」
    # 不是起动效果，官方是 EFFECT_TYPE_SINGLE + EFFECT_EXTRA_RITUAL_MATERIAL
    ritual_material = False
    if kind not in ("spell", "trap"):
        ritual_sec = next((s for s in _effect_sections(query)
                           if s["mark"] and "仪式召唤" in s["text"]
                           and "墓地的这张卡" in s["text"] and "除外" in s["text"]
                           and "作为" in s["text"]), None)
        if ritual_sec is not None:
            ritual_material = True
            query = query.replace(ritual_sec["text"], " ", 1)
    spell_rule = _spell_rule_of(source_text) if kind in ("spell", "trap") else None
    continuous_spell_rules = []
    if kind in ("spell", "trap") and not spell_rule:
        # 混合效果卡：只剥离已完整理解的持续段，其他发动／触发段继续走普通解析。
        continuous_spell_rules = _continuous_spell_rules_of(source_text)
        for section_text, _ in continuous_spell_rules:
            query = query.replace(section_text, "，", 1)
    # 「包含以下…发动时…那个发动无效」的 ● 是可无效发动的类别枚举，不是玩家选项。
    # 先整段摘出，避免把「加入手卡/特殊召唤/除外」误生成三个独立效果。
    chain_negate_sec = next((s["text"] for s in _effect_sections(query)
                             if _CHAIN_NEGATE_RE.search(s["text"])
                             and "●" in s["text"] and "发动无效" in s["text"]), "")
    if chain_negate_sec:
        query = _strip_multi_block(query, chain_negate_sec)
    # 「只要…存在，…不能…」类字段效果：先从原文摘出（_extract_static 会整句摘走）
    field_statics = _static_field_of(query)
    # 3.6.21：多效果选择（「从以下效果选择1个发动」+ ● 选项）→ 单独渲染成 SelectOption 块
    # 3.6.29：按短语所在段切分；只剥该段的 ● 选项（旧写法会把 ②③ 一起吞掉）
    multi, multi_sec, multi_mark = _multi_block(query)
    if multi:
        query = _strip_multi_block(query, multi_sec)
    # 「这张卡的攻击力上升500」是自身属性型效果，先摘走（否则会被当成「攻击力」动作）
    query, self_statics = _extract_static(query)
    # 同一编号段内的专用后续与条件：先记录归属，再剥离，避免误生成独立效果。
    section_conds = {}
    redirect_marks = set()
    added_lock_marks = set()

    def _mark_at(pos):
        marks = list(_SECTION_MARK_RE.finditer(query[:pos]))
        return marks[-1].group(1) if marks else None

    battle_followups = {}

    def _strip_battle_followup(m):
        key = _mark_at(m.start())
        kind = "indestructable" if "只有1次" in m.group(1) else "extra_attack"
        battle_followups.setdefault(key, []).append(kind)
        return "。"

    # 这些句子是前述发动效果结算后获得的当回合能力，不是卡片永久静态效果。
    query = re.sub(
        r"[。；]?这个回合的战斗阶段[，,]这张卡(只有1次不会被战斗破坏|可以作2次攻击)[。；]?",
        _strip_battle_followup, query)

    def _named_field_condition(m):
        key = _mark_at(m.start())
        excluded = _card_code(m.group(1))
        setcode = _series_code(m.group(2)) or _user_code("series", m.group(2))
        if setcode:
            preds = ["c:IsFaceup()", f"c:IsSetCard({setcode})"]
            if excluded:
                preds.append(f"not c:IsCode({excluded})")
            expr = ("Duel.IsExistingMatchingCard(function(c) return " + " and ".join(preds)
                    + " end,tp,LOCATION_MZONE,0,1,nil)")
            section_conds.setdefault(key, []).append(expr)
            return ""
        return m.group(0)

    query = re.sub(r"自己场上有[「『“](.+?)[」』”]以外的[「『“](.+?)[」』”]怪兽存在的场合[，,]?",
                   _named_field_condition, query)

    def _extra_summon_condition(m):
        key = _mark_at(m.start())
        section_conds.setdefault(key, []).append(
            "Duel.IsExistingMatchingCard(function(c) return c:IsSummonLocation(LOCATION_EXTRA) "
            "end,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil)")
        return ""

    query = re.sub(r"从额外卡组特殊召唤的怪兽在场上存在的场合[，,]?",
                   _extra_summon_condition, query)

    def _main_zone_empty_condition(m):
        key = _mark_at(m.start())
        section_conds.setdefault(key, []).append(
            "not Duel.IsExistingMatchingCard(function(c) return c:GetSequence()<5 end,"
            "tp,LOCATION_MZONE,0,1,nil)")
        return ""

    query = re.sub(r"自己的主要怪兽区域没有怪兽存在的场合[，,]?",
                   _main_zone_empty_condition, query)

    def _named_onfield_condition(m):
        key = _mark_at(m.start())
        name = m.group(1)
        code = _card_code(name)
        sc = _series_code(name) or _user_code("series", name)
        if code:
            pred = f"c:IsCode({code})"
        elif sc:
            pred = f"c:IsSetCard({sc})"
        else:
            return m.group(0)
        section_conds.setdefault(key, []).append(
            "Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and " + pred
            + " end,tp,LOCATION_ONFIELD,0,1,nil)")
        return ""

    query = re.sub(r"自己场上有「([^」]{1,20})」卡存在的场合[，,]?",
                   _named_onfield_condition, query)

    def _field_condition(m):
        key = _mark_at(m.start())
        desc = m.group(1)
        preds = ["c:IsFaceup()"]
        if "二重" in desc:
            preds.append("c:IsType(TYPE_DUAL)")
        elif "融合" in desc:
            preds.append("c:IsType(TYPE_FUSION)")
        elif "同调" in desc:
            preds.append("c:IsType(TYPE_SYNCHRO)")
        elif "超量" in desc:
            preds.append("c:IsType(TYPE_XYZ)")
        elif "连接" in desc:
            preds.append("c:IsType(TYPE_LINK)")
        elif "仪式" in desc:
            preds.append("c:IsType(TYPE_RITUAL)")
        race, attr = _transform_of(desc)
        if race:
            preds.append(f"c:IsRace({race})")
        if attr:
            preds.append(f"c:IsAttribute({attr})")
        expr = ("Duel.IsExistingMatchingCard(function(c) return " + " and ".join(preds)
                + " end,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil)")
        section_conds.setdefault(key, []).append(expr)
        # 保留原文：规则解析器用「…才能发动」前整句作为该效果的 timing 分隔；
        # 删掉会把它和下一段 ② 粘成一条伪效果（13501508）
        return m.group(0)

    query = re.sub(r"(?<!自己)(?<!对方)场上有([^。；，]{1,16}?)怪兽存在的场合[，,]?",
                   _field_condition, query)
    # 「这个效果的发动后，直到回合结束时自己不是X不能从额外卡组特殊召唤」同效果副作用句，
    # 保留它会让规则解析器把 ② 吞进一条伪效果（13501508）；先摘走保证后续编号正常分段。
    # 记录限制本体，渲染时注册 EFFECT_CANNOT_SPECIAL_SUMMON 截断额外卡组特召。
    extra_locks: dict = {}

    def _strip_extra_lock(m):
        extra_locks.setdefault(_mark_at(m.start()), []).append(m.group(1))
        return "。"

    query = re.sub(
        r"[。；]?(?:(?:这个效果的发动后[，,]?(?:直到回合结束时)?|这个回合[，,]?|这个效果发动的回合[，,]?)"
        r"(?:自己)?(?:直到回合结束时)?(?:自己)?)不是([^。；]{1,50}?)不能从额外卡组特殊召唤[。；]?",
        _strip_extra_lock, query)

    def _strip_extra_lock_generic(m):
        extra_locks.setdefault(_mark_at(m.start()), []).append("全部")
        return "。"

    query = re.sub(
        r"[。；]?(?:这个效果的发动后[，,]?)?(?:直到回合结束时[，,]?)?自己不能从额外卡组(?:把怪兽)?特殊召唤[。；]?",
        _strip_extra_lock_generic, query)
    # 「这个回合，自己不能把雷族以外的怪兽的效果发动」类当回合发动限制（13501569）
    activate_locks: dict = {}

    def _strip_activate_lock(m):
        activate_locks.setdefault(_mark_at(m.start()), []).append((m.group(1), m.group(2)))
        return "。"

    query = re.sub(
        r"[。；]?(?:这个回合[，,]?|直到回合结束时[，,]?)?(自己|对方)不能把"
        r"([^。；]{1,24}?)以外的怪兽的效果发动[。；]?",
        _strip_activate_lock, query)

    # 「这个回合，自己不能把属性相同的怪兽用「X」的效果加入手卡」是检索后的动态限制。
    # 先按编号归属并剥掉，避免规则解析器把否定句误当成第二个加手效果。
    to_hand_locks: dict = {}

    def _strip_to_hand_lock(m):
        code = _card_code(m.group(2))
        if code is None:
            return m.group(0)
        to_hand_locks[_mark_at(m.start())] = (m.group(1), code)
        return "。"

    query = re.sub(
        r"[。；]?(?:这个回合|直到回合结束时)[，,]?(自己|对方)不能把属性相同的怪兽用"
        r"[「『“]([^」』”]+)[」』”]的效果加入手卡[。；]?",
        _strip_to_hand_lock, query)
    query = re.sub(r"这张卡成为融合召唤的素材[，,]?被送去墓地的场合或者被除外的场合才能发动",
                   "这张卡作为融合素材的场合才能发动", query)

    # 「这张卡在手卡存在的场合」是发动区域提示（对应 SetRange(LOCATION_HAND)），
    # 不是效果时点；留着会污染 timing 抽不出 QUICK/IGNITION。
    query = re.sub(r"这张卡在手卡存在的场合[，,]?", "", query)

    def _no_monster_or_dual(m):
        key = _mark_at(m.start())
        section_conds.setdefault(key, []).append(
            "(Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)==0 "
            "or Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() "
            "and c:IsType(TYPE_DUAL) end,tp,LOCATION_MZONE,0,1,nil))")
        return ""

    # 「自己场上没有怪兽存在的场合或者有二重怪兽存在的场合」：官方是 OR 条件，
    # 拆成两条会被 AND，这里直接合成一个表达式并整段剥掉。
    query = re.sub(
        r"自己场上(?:没有|不存在)怪兽(?:存在的场合|的场合)?或者有二重怪兽存在的场合[，,]?",
        _no_monster_or_dual, query)

    def _strip_redirect(m):
        redirect_marks.add(_mark_at(m.start()))
        return ""

    query = re.sub(r"[。；]?这个效果特殊召唤的这张卡从场上离开的场合除外[。；]?",
                   _strip_redirect, query)

    def _strip_added_lock(m):
        added_lock_marks.add(_mark_at(m.start()))
        return ""

    query = re.sub(r"这个回合自己不能把这个效果加入手卡的怪兽以及那些同名怪兽通常召唤[·・]特殊召唤[，,]?那些怪兽效果也不能发动[。；]?",
                   _strip_added_lock, query)
    # 「；那之后，」是同一效果的后续处理，不是新效果
    query = re.sub(r"[；;。](那之后|之后|然后)[，,]?", "，", query)
    # 「…特殊召唤。场上有攻击力N以上怪兽的场合，可以再把…」是同段可选后续；
    # 条件只挂后续步骤，不能变成攻击触发或「改攻击力」动作。
    followup_conds = {}

    def _merge_attack_followup(m):
        marks = list(_SECTION_MARK_RE.finditer(query[:m.start()]))
        key = marks[-1].group(1) if marks else None
        owner = "1-tp" if m.group(1) == "对方" else "tp"
        followup_conds[key] = ("Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() "
                               f"and c:IsAttackAbove({m.group(2)}) end,{owner},LOCATION_MZONE,0,1,nil)")
        return "，可以再把"

    query = re.sub(r"[。；](对方|自己|双方)场上有攻击力(\d+)以上的怪兽存在的场合[，,]?可以再把",
                   _merge_attack_followup, query)
    # 其他「场上有…场合，可以再把…」及翻卡后的剩余卡回卡组，也都是同段后续处理。
    query = re.sub(r"[。；]((?:对方|自己|双方)场上有[^。；]{0,50}?存在的场合[，,]?可以再把)", r"，\1", query)
    query = re.sub(r"[。；]((?:剩下的|剩余的)卡回到卡组)", r"，\1", query)
    # rules 会把「再」当分词点；换成同义的「随后」以把「可以」保留在后续动作里。
    query = query.replace("可以再把", "可以随后把")
    query, conds = split_conditions(query)
    query, section_costs, cost = _split_numbered_costs(query)
    section_texts = {s["mark"]: s["text"] for s in _effect_sections(query) if s["mark"]}
    # 「…为素材作超量召唤的怪兽得到以下效果。●…」的 ● 属于授予效果，
    # 不是素材卡自身的普通触发；material_grants 已在清洗前按编号记录。
    raw_effects = parse(query)
    # 「以…为对象才能发动。这张卡从手卡特殊召唤。这个效果特殊召唤的这张卡…」
    # 是同一编号段的目标自特召及后续，不能按句号拆成两个独立起动效果。
    merged_effects = []
    for raw_eff in raw_effects:
        raw_text = raw_eff.get("text") or ""
        if (merged_effects and "这个效果特殊召唤的这张卡" in raw_text
                and "作为对象的怪兽相同" in raw_text):
            previous = merged_effects[-1]
            previous_text = previous.get("text") or ""
            if ("为对象" in previous_text
                    and any("自我特殊召唤" in (st.get("actions") or [])
                            for st in previous.get("steps") or [])):
                previous["steps"] = (previous.get("steps") or []) + (raw_eff.get("steps") or [])
                previous["text"] = previous_text + "。" + raw_text
                continue
        merged_effects.append(raw_eff)
    raw_effects = merged_effects
    # 条件沿用旧的全局规则；代价按①②编号绑定，无编号时仍只作用于第一段。
    out: list[Effect] = []
    for k, eff in enumerate(raw_effects):
        e = Effect(eff.get("timing"))
        e.src_text = eff.get("text") or ""
        mark = _raw_effect_mark(eff, query)
        section_text = section_texts.get(mark, "")
        # 事件组条件依赖完整段落的区域、所有者和被排除卡名；解析器为抽动作
        # 截掉的前缀仍需保留，供 FIELD 类型与 SetRange 推导使用。
        if (_summoned_other_condition(section_text)
                or _extra_leave_condition(section_text)):
            e.src_text = section_text or e.src_text
        e.limit = _limit_of(mark)
        e.conditions = list(conds) + section_conds.get(mark, [])
        e.cost = section_costs.pop(mark, None) if mark else (cost if k == 0 else None)
        if k == 0 and cost and not e.cost:
            e.cost = cost
        e.paired_hand = bool(e.cost and "以外的手卡" in e.cost[0] and "给对方观看" in e.cost[0])
        e.leave_redirect = mark in redirect_marks
        e.added_card_lock = mark in added_lock_marks
        e.extra_lock = "".join(extra_locks.get(mark, [])) or None
        e.activate_lock = activate_locks.get(mark, [])
        e.to_hand_lock = to_hand_locks.get(mark)
        e.battle_followups = list(battle_followups.get(mark, []))
        e.link_battle_lock = mark in link_battle_grants
        e.xmaterial = "持有这张卡作为素材" in (section_texts.get(mark, "") + e.src_text)
        e.material_grant = material_grants.get(mark)
        if e.material_grant is None:
            # 条件清洗可能把②的引导句整句删掉；用尚未改写的时点／动作文本回原段定位。
            original_timing = eff.get("timing") or ""
            e.material_grant = next((condition for original, condition in material_grant_sections
                                     if (original_timing and original_timing in original)
                                     or any((st.get("raw") or "") in original
                                            for st in eff.get("steps") or [] if st.get("raw"))), None)
        for st in eff["steps"]:
            cnt = st.get("count")
            # 规则解析器遇到「「卡名」以外的…」时 raw 会从引号中间开始（丢掉「从卡组把」等前缀），
            # 用本段原文补回当前句子开头到 raw 的部分，位置与卡名排除条件才能取到。
            _raw = st.get("raw") or ""
            _tail = eff.get("text") or ""
            _pos = _tail.find(_raw) if _raw else -1
            if _pos > 0 and "「" in _tail[:_pos]:
                _pre = _tail[:_pos]
                _cut = max(_pre.rfind("。"), _pre.rfind("；"), _pre.rfind(";"))
                _pre = _pre[_cut + 1:] if _cut >= 0 else _pre
                if _pre.strip().startswith(("从", "把", "将", "选")):
                    _raw = _pre + _raw
            if "伤害" in (st.get("actions") or []) and not cnt:
                # 「给与对方1200伤害」里的数字不是「1只/1张」那种 count，单独取
                m = re.search(r"(\d{2,6})\s*(?:点|伤害)", _raw)
                if m:
                    cnt = int(m.group(1))
            e.steps.append(Step(_raw, st["actions"], st.get("targets") or [],
                                cnt, st.get("race"), st.get("attr"),
                                st.get("coref", False),
                                st.get("races") or [], st.get("attrs") or []))
        # 检索等前置处理后的追加通常召唤由玩家决定是否进行；它不能反过来
        # 成为主效果的发动门槛，也不能在加手前就先强制选召唤怪兽。
        for step_index, st in enumerate(e.steps):
            if (step_index > 0 and st.actions and st.actions[0] == "召唤"
                    and "从手卡" in (st.raw or "")):
                st.optional = True
        excavate = re.search(
            r"(?:从自己卡组上面把(\d+)张卡翻开|翻开自己卡组最上面(\d+)张卡)",
            section_texts.get(mark, "") + e.src_text)
        if (excavate and e.steps and e.steps[0].actions
                and e.steps[0].actions[0] in ("加入手卡", "特殊召唤")
                and any(s.actions and s.actions[0] == "回到卡组" for s in e.steps[1:])):
            e.excavate = int(excavate.group(1) or excavate.group(2))
        # 整张卡其他段的「可以」不能把本段的必发效果变成 SelectYesNo。
        for st in e.steps:
            if st.optional and mark in followup_conds:
                st.condition = followup_conds[mark]
                break
        # 已完整建模的其他怪兽事件必须保留 handler 自特召。其余未建模条件
        # 暂沿用旧降级路径，避免同卡残段提前暴露；后续应随条件建模逐步移除。
        if (not e.cost and not e.conditions and not any(s.condition for s in e.steps)
                and not _destroyed_other_condition(e.timing or "")
                and not _extra_leave_condition(e.timing or "")
                and not _summoned_other_condition(e.timing or "")):
            for st in e.steps:
                if st.actions and st.actions[0] == "自我特殊召唤":
                    # 文本明确给出自身特召来源时，handler 与区域都已确定，
                    # 不能套用「无来源自特召」降级守卫，否则会改成在场上选怪。
                    explicit_source = re.search(
                        r"这张卡从(?:手卡|墓地|卡组|除外)|"
                        r"(?:手卡|墓地|卡组|除外)(?:[·・](?:手卡|墓地|卡组|除外))?的这张卡|"
                        r"这张卡在(?:手卡|墓地)(?:存在|的场合)",
                        (st.raw or "") + (e.src_text or "") + (e.timing or ""))
                    if not explicit_source:
                        st.actions = ["特殊召唤"] + st.actions[1:]
        e.optional = any(s.optional for s in e.steps) or "可以" in e.src_text
        out.append(e)
    # 编号段可能只有 cost（典型是「作为代替取除素材」），没有普通动作也要保留。
    for mark, orphan_cost in list(section_costs.items()):
        e = Effect(None)
        e.limit = _limit_of(mark)
        e.src_text = section_texts.get(mark, "")
        e.cost = orphan_cost
        out.append(e)
    section_costs.clear()
    for spec in ritual_procs:
        e = Effect("对方主要阶段" if spec["hand_quick"] else "被效果送去墓地的场合")
        e.limit = _limit_of(spec["mark"])
        e.src_text = spec["text"]
        e.ritual_proc = spec
        e.conditions = list(section_conds.get(spec["mark"], []))
        if spec["hand_quick"]:
            e.cost = ("把手卡的这张卡给对方观看", "not e:GetHandler():IsPublic()", "")
        out.append(e)
    for spec in spsummon_rules:
        e = Effect(None)
        e.src_text = spec["text"]
        e.spsummon_rule = spec
        e.limit = spec.get("limit") or False
        out.append(e)
    if chain_negate_sec:
        cost_pos = chain_negate_sec.find("把这张卡从手卡")
        _, chain_cost = split_cost(chain_negate_sec[cost_pos:] if cost_pos >= 0 else chain_negate_sec)
        e = Effect("效果发动时")
        _cm = _SECTION_MARK_RE.search(chain_negate_sec)
        e.limit = _limit_of(_cm.group(1) if _cm else None)
        e.src_text = chain_negate_sec
        e.cost = chain_cost
        e.chain_negate = True
        out.append(e)
    # 只有费用没有后续效果（如「丢弃2张手卡」单独成句）
    if cost and not out:
        e = Effect(None)
        e.cost = cost
        out.append(e)

    # 风味文本 / 召唤素材 / 规则说明不是效果：整段没有动作且没有任何效果特征词时丢掉。
    # 不丢的话，这类卡会生成一个什么都不做的「空壳效果」，比什么都没有更糟
    # （12,604 张冒烟里有 100+ 张是纯风味文本，官方脚本本来就不注册效果）。
    out = [e for e in out
           if e.procedure or e.cost or any(s.actions for s in e.steps)
           or not _is_flavor((e.timing or "") + "".join(s.raw for s in e.steps))]
    # 召唤规则句（「这张卡不能通常召唤」「不能作为融合素材」）不是效果：
    # 官方脚本不注册效果，生成成 IGNITION 空转只会拉低 SetType 一致率。
    out = [e for e in out if not _is_rule_only(e)]

    # 「这张卡的卡名当作「X」使用」/「这个卡名在规则上也当作「X」使用」= EFFECT_CHANGE_CODE（持续效果；官方 145 张卡这样写）。
    # 「当作「X」卡使用」是字段，走 _series_code，不是这里的改名；但「规则上也当作「X」卡使用」仍是改名，
    # 所以这里接受「…卡使用」，多个「X」时取第一个能在卡表里查到卡密的。
    for m in re.finditer(r"当作\s*((?:[「『\"][^」』\"]{1,30}[」』\"]\s*)+)(?:卡)?使用", query):
        name_hit = None
        for cand in re.findall(r"[「『\"]([^」』\"]{1,30})[」』\"]", m.group(1)):
            if _card_code(cand):
                name_hit = cand
                break
        if not name_hit:
            continue
        nm = name_hit
        code = _card_code(nm)
        ctx = query[max(0, m.start() - 30):m.end()]
        rng = None
        if ("场上" in ctx and "墓地" in ctx) or ("墓地" in ctx and "场上" in ctx):
            rng = "LOCATION_MZONE+LOCATION_GRAVE"
        elif "手卡" in ctx and "场上" in ctx:
            rng = "LOCATION_MZONE+LOCATION_HAND"
        elif "墓地" in ctx and "场上" not in ctx:
            rng = "LOCATION_GRAVE"
        elif "场上" in ctx:
            rng = "LOCATION_ONFIELD"
        e = Effect(None)
        e.change_code = (nm, code, rng)
        out.append(e)
        break

    # 自身属性型效果（这张卡的攻击力上升/守备力下降）：EFFECT_TYPE_SINGLE + UPDATE_ATTACK/DEFENSE
    for code, val, label in self_statics:
        e = Effect(None)
        e.static_self = (code, val, label)
        out.append(e)

    if ritual_material:
        e = Effect(None)
        e.static_self = ("EFFECT_EXTRA_RITUAL_MATERIAL", None, "仪式召唤素材")
        out.append(e)

    # 「只要…存在，…不能…」类字段限制（攻击表示不能发动 / 不会成为对方效果对象）
    for fs in field_statics:
        e = Effect(None)
        e.field_static = fs
        out.append(e)

    # 抗性句（不会成为对象 / 不会被破坏 / 不能作为攻击对象）：持续效果，挂在卡上
    resists: list[Effect] = []
    for code, val in _resist_of(query):
        e = Effect(None)
        e.resist = (code, val)
        resists.append(e)
    if resists:
        out = resists + out

    # 取对象抗性（以…为对象发动，给目标贴抗性）：单独成一个效果
    tres = _target_resist_of(query)
    if tres:
        e = Effect(None)
        e.target_resist = tres
        e.src_text = query
        out.append(e)

    # 静态魔陷规则拥有完整的发动／持续语义，不再让普通解析器把其中的名词残段
    # 误生成为额外动作；目前收录的句式都是整张卡的一条完整规则。
    if spell_rule:
        e = Effect(None)
        e.spell_rule = spell_rule
        e.src_text = source_text
        return [e]

    # 召唤流程：只有出现在①之前（素材/总述区）才算这张卡的召唤手续；
    # 效果正文里「把1只同调怪兽同调召唤」是效果，不是手续。
    if kind in ("fusion", "synchro", "xyz", "link"):
        e = Effect(None)
        e.procedure = kind
        out.insert(0, e)
        return out

    # 多效果选择（「从以下效果选择1个发动」+ ● 选项）：渲染成 SelectOption 块。
    # 3.6.29：挂到「短语所在那一段」对应的效果上；该段没有可建模动作时（「②：卡的效果发动时，
    # 可以从以下效果选择1个发动。●…」）用它自己的触发文本新建一个效果——旧实现无条件挂 out[0]，
    # 实测 221 张卡因此把选项挂到了别的效果/别的时点上（600300 兽人最强的剑士·提格）。
    if multi:
        _own = _multi_own_text(multi_sec)
        tgt = None
        if _own:
            _key = _own[:14]
            for e in out:
                if _key in (e.src_text or "") or any(_key in (s.raw or "") for s in e.steps):
                    tgt = e
                    break
        if tgt is not None:
            tgt.multi_choice = multi
        else:
            _sub = parse(_own) if _own else []
            # 纯时点句没有动作，parse 只会在内部暂存时点而不返回效果。
            # 多选段本身提供后续动作，因此保留完整前导文本供 TIMINGS 匹配，
            # 避免「召唤·特殊召唤…或者解放…从以下选择」退化成起动效果。
            e = Effect((_sub[0]["timing"] if _sub else _own))
            e.limit = _limit_of(multi_mark)
            e.src_text = _own
            e.optional = "可以" in (_own + multi_sec)
            e.multi_choice = multi
            out.append(e)
    first_eff = min((m.start() for m in re.finditer(r"[①②③④⑤⑥⑦⑧⑨⑩]", query)), default=len(query))
    procedure_prefix = query[:first_eff]
    for kw, k in (("融合召唤", "fusion"), ("同调召唤", "synchro"),
                  ("超量召唤", "xyz"), ("连接召唤", "link")):
        pos = query.find(kw)
        if 0 <= pos < first_eff:
            # 主卡组怪兽的“这张卡作为/为素材作……”是在授予素材效果，
            # 不是这张卡自身的额外卡组召唤手续；显式 kind 已在上方提前返回。
            if re.search(rf"这张卡作为{kw}的素材|这张卡为素材作{kw}|包含场上的这张卡[^。；]{{0,40}}素材作{kw}",
                         procedure_prefix):
                continue
            # 「不能作为融合·同调·超量·连接召唤的素材」「把这张卡作为同调素材的场合…」
            # 是否定/素材限制句，不是这张卡自身需要额外卡组召唤手续。
            _s0 = max(query.rfind(ch, 0, pos) for ch in "。；;\n") + 1
            _s1s = [query.find(ch, pos) for ch in "。；;\n"]
            _s1 = min([x for x in _s1s if x >= 0], default=len(query))
            if re.search(r"不能作为|不能成为|不能使用|不能用|为素材|作为[^。；]{0,24}?素材",
                         query[_s0:_s1]):
                continue
            e = Effect(None)
            e.procedure = k
            out.insert(0, e)
            break
    for j, (_, rule) in enumerate(continuous_spell_rules):
        # 混合卡已有普通发动块时，持续段只注册 FIELD，避免重复 ACTIVATE。
        rule["with_activate"] = not out and j == 0
        e = Effect(None)
        e.spell_rule = rule
        e.src_text = source_text
        out.append(e)
    out.extend(operation_restrictions)
    out.extend(attribute_option_effects)
    return out


def _hint_of(text: str) -> str:
    """快速时点效果的 SetHintTiming 参数（按官方 2,072 次的分布映射）。"""
    if "伤害步骤" in text:
        return "TIMING_DAMAGE_STEP"
    if "战斗阶段" in text or "攻击宣言" in text or "受到攻击" in text:
        return "0,TIMING_BATTLE_START+TIMING_BATTLE_END"
    if "主要阶段" in text:
        return "0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END"
    return "0,TIMINGS_CHECK_MONSTER+TIMING_END_PHASE"


# 3.6.13：时点候选（UI「时点修正」下拉的选项与规则线索排序；不改默认生成结果）
TIMING_OPTIONS = [
    ("EFFECT_TYPE_TRIGGER_O", "选发触发（「才能发动」）"),
    ("EFFECT_TYPE_TRIGGER_F", "必发触发（只写「发动」）"),
    ("EFFECT_TYPE_QUICK_O", "选发快速（对方回合/攻击时也能发）"),
    ("EFFECT_TYPE_QUICK_F", "必发快速"),
    ("EFFECT_TYPE_IGNITION", "起动效果（主要阶段自己发动）"),
    ("EFFECT_TYPE_ACTIVATE", "魔法/陷阱发动（默认）"),
    ("EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS", "持续/场地类"),
]


def timing_candidates(eff, query: str = "") -> dict:
    """规则线索排序后的时点候选，供 UI 展示与人工覆盖。"""
    txt = f"{eff.timing or ''} {query or ''}"
    optional = "才能发动" in txt or "可以发动" in txt
    phase = any(w in txt for w in ("主要阶段", "战斗阶段", "结束阶段", "准备阶段"))
    quick = ("对方回合" in txt or "对手回合" in txt or "攻击宣言" in txt
             or "伤害步骤" in txt or "受到攻击" in txt)
    order = []
    if quick:
        order = ["EFFECT_TYPE_QUICK_O", "EFFECT_TYPE_QUICK_F"]
    elif phase and not optional:
        order = ["EFFECT_TYPE_IGNITION"]
    order += (["EFFECT_TYPE_TRIGGER_O", "EFFECT_TYPE_TRIGGER_F"] if optional
              else ["EFFECT_TYPE_TRIGGER_F", "EFFECT_TYPE_TRIGGER_O"])
    order += [k for k, _ in TIMING_OPTIONS]
    seen, suggested = set(), []
    for k in order:
        if k in seen:
            continue
        seen.add(k)
        suggested.append(k)
    return {"suggested": suggested, "options": [{"value": k, "label": v} for k, v in TIMING_OPTIONS],
            "optional": optional, "quick": quick, "phase": phase}


_SELF_ADD_RE = re.compile(
    r"^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|\d+)?\s*[：:]?\s*(?:那之后[，,]?)?"
    r"(?:把|将)?(?:自己)?(?:墓地|手卡|除外状态|魔法与陷阱区域|场上)?(?:的|·|・)?"
    r"这张卡加入手卡[。]?\s*$")


def _is_self_add(step) -> bool:
    """「墓地的这张卡加入手卡」这类以 handler 自身为对象的加手动作。"""
    return bool(step is not None and step.actions and step.actions[0] == "加入手卡"
                and _SELF_ADD_RE.match(step.raw or ""))


def _filter_of(step: Step, action: str) -> str | None:
    # 「「X」怪兽或者植物族怪兽」是两类的并集，不能把系列与种族写成 AND（71710071 ②）。
    alt_q = re.search(r"「([^」]+)」怪兽?(?:或者|或)([^。；，]{1,4}?)族怪兽", step.raw or "")
    if alt_q:
        name = alt_q.group(1)
        code = _card_code(name)
        if code:
            qpred = f"c:IsCode({code})"
        else:
            sc = _series_code(name) or _user_code("series", name)
            qpred = f"c:IsSetCard({sc})" if sc else None
        race = RACES.get(alt_q.group(2))
        if qpred and race:
            conds = [f"(c:IsType(TYPE_MONSTER) and ({qpred} or c:IsRace({race})))"]
            if "这张卡以外" in (step.raw or ""):
                conds.append("c~=e:GetHandler()")
            if action == "送去墓地":
                conds.append("c:IsAbleToGrave()")
            elif action == "加入手卡":
                conds.append("c:IsAbleToHand()")
            elif action == "特殊召唤":
                conds.append("c:IsCanBeSpecialSummoned(e,0,tp,false,false)")
            return " and ".join(conds)
    # 「1张「X」卡或1只Y族怪兽」是两类的并集，不能把系列与种族写成 AND。
    alternative = re.search(r"1张[「『“]([^」』”]+)[」』”]卡或1只([^。；，]{1,4}?)族怪兽", step.raw or "")
    if alternative:
        setcode = _series_code(alternative.group(1)) or _user_code("series", alternative.group(1))
        race = RACES.get(alternative.group(2))
        if setcode and race:
            conds = [f"(c:IsSetCard({setcode}) or (c:IsRace({race}) and c:IsType(TYPE_MONSTER)))"]
            if "这张卡以外" in (step.raw or ""):
                conds.append("c~=e:GetHandler()")
            if action == "送去墓地":
                conds.append("c:IsAbleToGrave()")
            elif action == "加入手卡":
                conds.append("c:IsAbleToHand()")
            elif action == "特殊召唤":
                conds.append("c:IsCanBeSpecialSummoned(e,0,tp,false,false)")
            return " and ".join(conds)
    conds = []
    raw = step.raw
    # 并列种族/属性：多值时写成 OR 组，避免只保留第一个条件
    races = [r for r in (step.races or []) if r in RACES]
    if not races and step.race in RACES:
        races = [step.race]
    if len(races) == 1:
        conds.append(f"c:IsRace({RACES[races[0]]})")
    elif len(races) > 1:
        conds.append("(" + " or ".join(f"c:IsRace({RACES[r]})" for r in races) + ")")
    attrs = [a for a in (step.attrs or []) if a in ATTRS]
    if not attrs and step.attr in ATTRS:
        attrs = [step.attr]
    if len(attrs) == 1:
        apred = f"c:IsAttribute({ATTRS[attrs[0]]})"
        if re.search(re.escape(attrs[0]) + r"属性?以外", raw):
            apred = "not " + apred
        conds.append(apred)
    elif len(attrs) > 1:
        conds.append("(" + " or ".join(f"c:IsAttribute({ATTRS[a]})" for a in attrs) + ")")
    # 「当作永续陷阱卡使用」里的「陷阱卡」是处理后的卡种，不是被检索/选择怪兽的卡种，
    # 否则会把「把1只怪兽当作永续陷阱卡使用」的怪兽错误筛成陷阱卡。
    type_raw = re.sub(r"当作[^。；，]{0,12}?卡使用", "", raw)
    magic = re.search(r"魔法卡|魔法陷阱卡|魔法\s*[·/、或和]?\s*陷阱", type_raw)
    trap = re.search(r"(?<!魔法)陷阱卡|魔法\s*[·/、或和]?\s*陷阱", type_raw)
    if magic and trap and re.search(r"魔法[^。；]{0,6}陷阱|陷阱[^。；]{0,6}魔法", type_raw):
        # 「魔法卡·陷阱卡」是并列，写成 OR；分开写会变成「既是魔法又是陷阱」的与条件
        conds.append("(c:IsType(TYPE_SPELL) or c:IsType(TYPE_TRAP))")
    else:
        if magic:
            conds.append("c:IsType(TYPE_SPELL)")
        if trap:
            conds.append("c:IsType(TYPE_TRAP)")
    if (re.search(r"怪兽", raw) and "c:IsType(TYPE_MONSTER)" not in conds
            and not any(x.startswith("c:IsRace(") for x in conds)
            and "c:IsType(TYPE_SPELL)" not in conds and "c:IsType(TYPE_TRAP)" not in conds):
        conds.append("c:IsType(TYPE_MONSTER)")
    m = re.search(r"(\d+)\s*[～~\-—至到]\s*(\d+)\s*星", raw)
    if m:
        conds.append(f"(c:IsLevelAbove({m.group(1)}) and c:IsLevelBelow({m.group(2)}))")
    elif (m := re.search(r"(\d+)星以上|等级(\d+)以上", raw)):
        conds.append(f"c:IsLevelAbove({m.group(1) or m.group(2)})")
    elif (m := re.search(r"(\d+)星以下|等级(\d+)以下", raw)):
        conds.append(f"c:IsLevelBelow({m.group(1) or m.group(2)})")
    elif (m := re.search(r"(?:等级)?(\d+)星", raw)):
        conds.append(f"c:IsLevel({m.group(1)})")
    m = re.search(r"攻击力(\d+)以上", raw)
    if m:
        conds.append(f"c:IsAttackAbove({m.group(1)})")
    m = re.search(r"攻击力(\d+)以下", raw)
    if m:
        conds.append(f"c:IsAttackBelow({m.group(1)})")
    m = re.search(r"守备力(\d+)以上", raw)
    if m:
        conds.append(f"c:IsDefenseAbove({m.group(1)})")
    if not re.search(r"守备力(?:为|是)?\d+\s*(?:以上|以下)", raw):
        m = re.search(r"守备力(?:为|是)?(\d+)", raw)
        if m:
            conds.append(f"c:IsDefense({m.group(1)})")
    if not re.search(r"攻击力(?:为|是)?\d+\s*(?:以上|以下)", raw):
        m = re.search(r"攻击力(?:为|是)?(\d+)", raw)
        if m:
            conds.append(f"c:IsAttack({m.group(1)})")
    m = re.search(r"卡号(\d{5,})", raw)
    if m:
        conds.append(f"c:IsCode({m.group(1)})")
    if (re.search(r"表侧表示", raw)
            and "表侧表示放置" not in raw and "表侧表示加入" not in raw):
        conds.append("c:IsFaceup()")
    if re.search(r"里侧表示", raw):
        conds.append("c:IsFacedown()")

    # 「有「X」的衍生物名记述的通常怪兽」指卡名列表中写有衍生物名的卡，
    # 不是要求被检索的卡自身为 TYPE_TOKEN。
    # 卡种线索只在描述文字中识别，引号内的卡名（如「魔王衍生物」）不是被检索卡的类型。
    type_raw = re.sub(r"[「『“].*?[」』”]", "", raw.replace("衍生物名记述", ""))
    for cue, pred in TYPE_CUES:
        if re.search(cue, type_raw) and pred not in conds:
            conds.append(pred)
    if "特殊召唤的怪兽" in type_raw:
        conds.append("c:IsSummonType(SUMMON_TYPE_SPECIAL)")
    if re.search(r"和作为对象的怪兽不同种族|与作为对象的怪兽不同种族", raw):
        # 处理阶段以已锁定对象的当前种族为约束；发动初检尚未选择对象时先做宽检。
        conds.append("(not Duel.GetFirstTarget() or not c:IsRace(Duel.GetFirstTarget():GetRace()))")
    if "这张卡以外" in raw:
        conds.append("c~=e:GetHandler()")
    quoted = list(re.finditer(r"[「『“](.+?)[」』”]", raw))
    alt_groups: list[list] = []
    prev_end = None
    for m in quoted:
        name = m.group(1)
        cid = _card_code(name)
        excluded = raw[m.end():].startswith("以外")
        listed = raw[m.end():].startswith(("的卡名记述", "的衍生物名记述"))
        if listed:
            if cid:
                pred = f"aux.IsCodeListed(c,{cid})"
                if pred not in conds:
                    conds.append(pred)
            prev_end = m.end()
            continue
        pred = None
        if cid:
            pred = f"not c:IsCode({cid})" if excluded else f"c:IsCode({cid})"
        else:
            code = _series_code(name) or _user_code("series", name)
            if code:
                pred = f"not c:IsSetCard({code})" if excluded else f"c:IsSetCard({code})"
        if not pred:
            continue
        if action == "放置" and cid and "c:CheckUniqueOnField(tp)" not in conds:
            conds.append("c:CheckUniqueOnField(tp)")
        gap = raw[prev_end:m.start()] if prev_end is not None else ""
        alt = (prev_end is not None and not excluded
               and not re.search(r"以外", gap) and "以外" not in raw[m.end():m.end() + 2]
               and re.match(r"^\s*(?:或者|或|·|・|/|、).{0,14}$", gap))
        if alt and alt_groups and alt_groups[-1][0] == prev_end:
            alt_groups[-1][1].append(pred)
        else:
            alt_groups.append([m.end(), [pred]])
        prev_end = m.end()
    for _, preds in alt_groups:
        if len(preds) > 1:
            expr = "(" + " or ".join(preds) + ")"
            if expr not in conds:
                conds.append(expr)
        elif preds[0] not in conds:
            conds.append(preds[0])
    # 用户确认过的 DIY 种族/属性（内置表认不出的词）
    for w in re.findall(r"([\u4e00-\u9fa5]{1,4})族", raw):
        w = w.lstrip("只个张名体枚匹条项种")
        code = _user_code("race", w)
        if code and f"c:IsRace({code})" not in conds:
            conds.append(f"c:IsRace({code})")
    for w in re.findall(r"([\u4e00-\u9fa5]{1,4})属性", raw):
        w = w.lstrip("只个张名体枚匹条项种")
        code = _user_code("attribute", w)
        if code and f"c:IsAttribute({code})" not in conds:
            conds.append(f"c:IsAttribute({code})")
    if "c:IsType(TYPE_MONSTER)" in conds and any(x.startswith("c:IsRace(") for x in conds):
        # 已经用种族限定了，去掉「怪兽」这种更宽的同类谓词
        conds = [x for x in conds if x != "c:IsType(TYPE_MONSTER)"]
    if action == "特殊召唤":
        if "c:IsCanBeSpecialSummoned(e,0,tp,false,false)" not in conds:
            conds.append("c:IsCanBeSpecialSummoned(e,0,tp,false,false)")
    elif action == "召唤":
        if "c:IsSummonable(true,nil)" not in conds:
            conds.append("c:IsSummonable(true,nil)")
    elif action == "解放":
        if "c:IsReleasable(REASON_EFFECT)" not in conds:
            conds.append("c:IsReleasable(REASON_EFFECT)")
    elif conds:
        avail = {
            "加入手卡": ("c:IsAbleToHand()",),
            "送去墓地": ("c:IsAbleToGrave()",),
            "除外": ("c:IsAbleToRemove()",),
            "破坏": ("c:IsDestructable()",),
            "盖放": ("c:IsSSetable()",),
        }.get(action, ())
        for pred in avail:
            if pred not in conds:
                conds.append(pred)
    if re.search(r"同名卡?不在[^，。；]{0,10}?墓地存在", raw):
        # 「同名卡不在自己墓地存在的1张「X」卡」：只能检索墓地没有同名卡的卡。
        cond = "not Duel.IsExistingMatchingCard(Card.IsCode,tp,LOCATION_GRAVE,0,1,nil,c:GetCode())"
        if cond not in conds:
            conds.append(cond)
    if re.search(r"只有1张有同名卡存在|同名卡只有1张", raw):
        # 「牌组中只有1张有同名卡存在的卡」：只能选卡组里该卡名唯一的卡（70200016）。
        cond = "Duel.GetMatchingGroupCount(Card.IsCode,tp,LOCATION_DECK,0,nil,c:GetCode())==1"
        if cond not in conds:
            conds.append(cond)
    return " and ".join(conds) if conds else None


def _user_code(kind: str, token: str) -> str | None:
    try:
        import fieldmap
        return fieldmap.resolve(kind, token)
    except Exception:
        return None


_CARD_NAMES: dict[str, int] | None = None


def _query_aux_codes(query: str) -> list[int]:
    """卡文中「…」卡名/系列名 → 需要 aux.AddCodeList 登记的代码（卡名记述检索依赖）。"""
    codes: list[int] = []
    for m in re.finditer(r"[「『“](.+?)[」』”]", query or ""):
        name = m.group(1)
        cid = _card_code(name)
        if cid:
            codes.append(cid)
            continue
        sc = _series_code(name) or _user_code("series", name)
        if sc:
            codes.append(sc)
    return list(dict.fromkeys(codes))


def _card_code(name: str) -> int | None:
    """「青眼白龙」这种具体卡名 → 卡密（IsCode）；不是卡名就返回 None 交给系列名处理。"""
    global _CARD_NAMES
    if _CARD_NAMES is None:
        _CARD_NAMES = {}
        try:
            import sqlite3
            conn = sqlite3.connect(f"file:{_find('ygo_cards_standard.db')}?mode=ro", uri=True)
            for cid, nm in conn.execute("select id, name from cards"):
                _CARD_NAMES.setdefault(nm, cid)
            conn.close()
        except Exception:
            pass
        # DIY 卡（1999xxxx/3330xxxx 等）的卡名只在 520 名称表里；这里只取「卡名 → 卡号」，
        # 不读它的卡文，不参与训练，只用于生成脚本时把「当作「X」使用」解析成 IsCode/改名。
        try:
            import sqlite3
            conn = sqlite3.connect(f"file:{_find('ypk520/520.cdb')}?mode=ro", uri=True)
            for cid, nm in conn.execute("select id, name from texts"):
                if nm:
                    _CARD_NAMES.setdefault(nm, cid)
            conn.close()
        except Exception:
            pass
    return _CARD_NAMES.get(name)


# 卡种谓词：真实脚本里最常见的 IsType 判据
TYPE_CUES = [
    (r"调整", "c:IsType(TYPE_TUNER)"),
    (r"仪式", "c:IsType(TYPE_RITUAL)"),
    (r"融合怪兽", "c:IsType(TYPE_FUSION)"),
    (r"同调", "c:IsType(TYPE_SYNCHRO)"),
    (r"超量|XYZ", "c:IsType(TYPE_XYZ)"),
    (r"连接", "c:IsType(TYPE_LINK)"),
    (r"反转", "c:IsType(TYPE_FLIP)"),
    (r"灵摆", "c:IsType(TYPE_PENDULUM)"),
    (r"衍生物", "c:IsType(TYPE_TOKEN)"),
    (r"通常怪兽", "c:IsType(TYPE_NORMAL)"),
    (r"效果怪兽", "c:IsType(TYPE_EFFECT)"),
]

_series_cache = None


def _series() -> dict:
    """strings.conf 的 !setname 行 → {系列名: 0x..}，用于把「青眼」这类名字翻成 IsSetCard。"""
    global _series_cache
    if _series_cache is not None:
        return _series_cache
    table = {}
    paths = []
    for name in ("strings.conf", "ypk520/520-strings.conf"):
        try:
            paths.append(_find(name))
        except FileNotFoundError:
            pass
    for p in paths:
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.startswith("!setname"):
                continue
            parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            code, names = parts[1], parts[2].split("\t")[0]
            for nm in names.split("|"):
                if nm.strip():
                    # 「恶魔」同时属于 0x45（恶魔）和 0x1045（红莲魔|恶魔）；同名多码时保留先出现的
                    # 基础码（官方脚本几乎都用基础码），避免后出现的派生码覆盖。
                    table.setdefault(nm.strip(), code)
    _series_cache = table
    return table


def _fieldnames_mod():
    """backend.fieldnames（标准化与 Lua 共用同一张字段表）；脚本方式运行时退化为顶层导入。"""
    try:
        from backend import fieldnames as mod
        return mod
    except Exception:
        try:
            import fieldnames as mod  # noqa: F401
            return mod
        except Exception:
            return None


def _series_code(name: str) -> str | None:
    table = _series()
    if name in table:
        return table[name]
    # 标准化端已把字段引用统一成官方名；这里再按官方表解析一次别名（日文名/全角/括号注释）
    mod = _fieldnames_mod()
    if mod is not None:
        try:
            hit = mod.resolve(name)
        except Exception:
            hit = None
        if hit:
            official, code = hit
            return table.get(official, code)
    # 兜底：文本里的写法比官方名更长（带修饰词）时，取最长的唯一命中；
    # 多个同长候选编号不同就不猜——这正是旧版「英雄」误配「元素英雄」的来源
    cands = [(nm, code) for nm, code in table.items() if len(nm) >= 2 and nm in name]
    if cands:
        cands.sort(key=lambda x: len(x[0]), reverse=True)
        top = [c for c in cands if len(c[0]) == len(cands[0][0])]
        if len({c[1] for c in top}) == 1:
            return top[0][1]
    return None


# ---------------------------------------------------------------- 检索片段复用
_CUE_OF = [
    (r"IsRace\(RACE_(\w+)\)", "RACES"),
    (r"IsAttribute\(ATTRIBUTE_(\w+)\)", "ATTRS"),
    (r"IsType\(TYPE_(\w+)\)", "TYPES"),
    (r"IsLevel\((\d+)\)", "LEVEL"),
    (r"IsAttackAbove\((\d+)\)", "ATK"),
    (r"IsDefenseAbove\((\d+)\)", "DEF"),
]

_TYPE_WORD = {"TUNER": "调整", "RITUAL": "仪式", "FUSION": "融合", "SYNCHRO": "同调",
              "XYZ": "超量", "LINK": "连接", "FLIP": "反转", "PENDULUM": "灵摆",
              "TOKEN": "衍生物", "NORMAL": "通常", "EFFECT": "效果", "MONSTER": "怪兽"}


_HARMLESS = ("IsAbleToHand", "IsAbleToGrave", "IsCanBeSpecialSummoned", "IsNotFacedown",
             "IsFaceup", "IsFacedown")


def _seg_cues(seg: str) -> list[str]:
    """一个谓词片段对应的中文线索；无法归类的返回 []。"""
    cues = []
    for pat, kind in _CUE_OF:
        m = re.search(pat, seg)
        if not m:
            continue
        val = m.group(1)
        if kind == "RACES":
            cues += [w for w, v in RACES.items() if v == f"RACE_{val}"]
        elif kind == "ATTRS":
            cues += [w for w, v in ATTRS.items() if v == f"ATTRIBUTE_{val}"]
        elif kind == "TYPES":
            cues.append(_TYPE_WORD.get(val, val))
        elif kind == "LEVEL":
            cues.append(f"{val}星")
        elif kind == "ATK":
            cues.append("攻击力")
        elif kind == "DEF":
            cues.append("守备力")
    m = re.search(r"IsSetCard\((0x[0-9a-fA-F]+)\)", seg)
    if m:
        for nm, code in _series().items():
            if code.lower() == m.group(1).lower():
                cues.append(nm)
    return cues


def _safe_predicate(expr: str, raw: str) -> bool:
    """只接受纯谓词，并且每个片段都要么无害、要么能被描述文本佐证（绝不凭空加限制）。"""
    if not re.fullmatch(r"c:Is\w+\([A-Za-z0-9_+ ]*\)(?: and c:Is\w+\([A-Za-z0-9_+ ]*\))*", expr):
        return False
    for seg in expr.split(" and "):
        if any(seg.startswith("c:" + h + "(") for h in _HARMLESS):
            continue
        cues = _seg_cues(seg)
        if not cues or not any(c in raw for c in cues):
            return False
    # 描述点名了种族/属性时，不能换成别的种族/属性
    named_races = [w for w in RACES if re.search(w + r"族", raw)]
    named_attrs = [w for w in ATTRS if re.search(w + r"属性", raw)]
    pred_races = [w for w in RACES if re.search(re.escape(RACES[w]), expr)]
    pred_attrs = [w for w in ATTRS if re.search(re.escape(ATTRS[w]), expr)]
    if named_races and pred_races and not set(named_races) & set(pred_races):
        return False
    if named_attrs and pred_attrs and not set(named_attrs) & set(pred_attrs):
        return False
    return True


def _predicates(body: str) -> list[str]:
    out = []
    for m in re.finditer(r"return\s+(c:Is\w+\([^)]*\)(?:\s+(?:and|or)\s+c:Is\w+\([^)]*\))*)", body or ""):
        out.append(re.sub(r"\s+", " ", m.group(1)))
    return out


def reuse_filter(step: Step, query: str) -> tuple[str, int] | None:
    """把最近邻真实脚本里同动作的 filter 谓词借过来，只借能被描述佐证的纯谓词。"""
    try:
        hits = retrieve(query, 1)
    except Exception:
        return None
    if not hits:
        return None
    cid = hits[0]["id"]
    try:
        conn = _corpus_conn()
    except Exception:
        return None
    placeholders = []
    for row in conn.execute(
            "select name,body from funcs where card_id=? and kind in ('tg','op','other','filter')",
            (cid,)):
        for m in re.finditer(r"(IsExistingMatchingCard|SelectMatchingCard)\(([A-Za-z0-9_.]+),", row[1] or ""):
            fname = m.group(2)
            if fname.startswith(("aux.", "Duel.", "s.")):
                continue
            placeholders.append(fname)
    for fname in placeholders:
        fr = conn.execute("select body from funcs where name=? and card_id=?",
                          (fname, cid)).fetchone()
        if not fr:
            continue
        for expr in _predicates(fr[0]):
            if _safe_predicate(expr, step.raw):
                return expr, cid
    return None


# ---------------------------------------------------------------- 第 3 层：模型改写谓词
MODEL_FILTER_SYSTEM = """你是游戏王 ygopro 脚本助手。只输出 JSON：{"filter": "<谓词表达式>"}。
谓词表达式只允许 `c:IsXxx(参数)` 用 and 连接，函数限定在：
IsRace(RACE_*) IsAttribute(ATTRIBUTE_*) IsType(TYPE_*) IsLevel(n) IsLevelAbove(n) IsLevelBelow(n)
IsAttackAbove(n) IsAttackBelow(n) IsDefenseAbove(n) IsDefenseBelow(n) IsCode(n) IsSetCard(0xNN)
IsAbleToHand IsAbleToGrave IsCanBeSpecialSummoned
只有当描述文本里明确写了种族/属性/卡种/等级/攻防/系列时才给出对应谓词；不确定就输出 {"filter": ""}。
禁止输出 Duel.*、local、函数定义或任何非谓词内容。"""


_NOARG_PREDS = ("IsAbleToHand", "IsAbleToGrave", "IsCanBeSpecialSummoned", "IsNotFacedown",
                "IsFaceup", "IsFacedown", "IsAbleToRemove", "IsDiscardable")


def _normalize_pred(expr: str) -> str:
    """小模型爱给无参谓词塞参数（c:IsAbleToHand(0)），按真实 API 去掉。"""
    for name in _NOARG_PREDS:
        expr = re.sub(rf"c:{name}\([^)]*\)", f"c:{name}()", expr)
    return expr


def model_filter(step: Step, query: str, gen) -> str | None:
    """让本地模型给筛选谓词；和检索复用同一道闸门（纯谓词 + 逐段佐证），不过就丢弃。"""
    if gen is None:
        return None
    user = f"整句描述：{query}\n当前片段：{step.raw}\n只输出 JSON。"
    try:
        text = gen(MODEL_FILTER_SYSTEM, user)
    except Exception:
        return None
    m = re.search(r'"filter"\s*:\s*"([^"]*)"', text or "")
    expr = (m.group(1) if m else "").strip().rstrip(".")
    if not expr:
        return None
    expr = _normalize_pred(expr)
    return expr if _safe_predicate(expr, step.raw) else None


def make_gen():
    """按需加载 backend.llm.SlotLLM；导入或加载失败就返回 None（自动退回规则）。"""
    try:
        from backend.llm import SlotLLM
    except Exception:
        return None
    try:
        llm = SlotLLM()
        return llm.generate if llm.load() else None
    except Exception:
        return None


# ---------------------------------------------------------------- 渲染
ACTIONS = {
    "破坏": ("CATEGORY_DESTROY",
             "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
             "Duel.SetOperationInfo(0,CATEGORY_DESTROY,nil,{n},0,0)",
             ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
              "if #g>0 then", "\tDuel.Destroy(g,REASON_EFFECT)", "end"]),
    "抽卡": ("CATEGORY_DRAW", "Duel.IsPlayerCanDraw({tp},{n})",
             "Duel.SetOperationInfo(0,CATEGORY_DRAW,nil,0,{tp},{n})",
             ["Duel.Draw({tp},{n},REASON_EFFECT)"]),
    "加入手卡": ("CATEGORY_SEARCH+CATEGORY_TOHAND",
                 "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
                 "Duel.SetOperationInfo(0,CATEGORY_TOHAND,nil,{n},tp,{loc})",
                 ["Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                  "local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                  "if #g>0 then", "\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                  "\tDuel.ConfirmCards(1-tp,g)", "end"]),
    "除外": ("CATEGORY_REMOVE", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
             "Duel.SetOperationInfo(0,CATEGORY_REMOVE,nil,{n},0,0)",
             ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
              "if #g>0 then", "\tDuel.Remove(g,POS_FACEUP,REASON_EFFECT)", "end"]),
    "送去墓地": ("CATEGORY_TOGRAVE", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
                 "Duel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,{n},0,0)",
                 ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                  "if #g>0 then", "\tDuel.SendtoGrave(g,REASON_EFFECT)", "end"]),
    "回到墓地": ("CATEGORY_TOGRAVE", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
                 "Duel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,{n},0,0)",
                 ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                  "if #g>0 then", "\tDuel.SendtoGrave(g,REASON_EFFECT)", "end"]),
    "盖放": ("", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
             "",
             ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
              "if #g>0 then", "\tDuel.SSet(tp,g)", "end"]),
    "解放": ("CATEGORY_RELEASE", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
             "Duel.SetOperationInfo(0,CATEGORY_RELEASE,nil,{n},0,0)",
             ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
              "if #g>0 then", "\tDuel.Release(g,REASON_EFFECT)", "end"]),
    "无效": ("CATEGORY_DISABLE", None, "Duel.SetOperationInfo(0,CATEGORY_DISABLE,nil,1,0,0)",
             ["Duel.NegateEffect(ev)"]),
    "装备": ("CATEGORY_EQUIP", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
             "Duel.SetOperationInfo(0,CATEGORY_EQUIP,nil,{n},0,0)",
             ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
              "if #g>0 then", "\tDuel.Equip(tp,g:GetFirst(),e:GetHandler(),true)", "end"]),
    # 「进行1只「X」连接怪兽的连接召唤」→ Duel.LinkSummon（官方 lua/repo 近千次）
    "连接召唤": ("CATEGORY_SPECIAL_SUMMON", "Duel.IsExistingMatchingCard(Card.IsLinkSummonable,tp,LOCATION_EXTRA,0,1,nil,nil)",
              "Duel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_EXTRA)",
              ["Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
               "local g=Duel.SelectMatchingCard(tp,Card.IsLinkSummonable,tp,LOCATION_EXTRA,0,1,1,nil,nil)",
               "local tc=g:GetFirst()",
               "if tc then", "\tDuel.LinkSummon(tp,tc,nil)", "end"]),
    # 「进行…同调召唤」→ Duel.SynchroSummon（官方 SynchroSummon 700+ 次）
    "同调召唤": ("CATEGORY_SPECIAL_SUMMON", "Duel.IsExistingMatchingCard(Card.IsSynchroSummonable,tp,LOCATION_EXTRA,0,1,nil,nil)",
              "Duel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_EXTRA)",
              ["Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
               "local g=Duel.SelectMatchingCard(tp,Card.IsSynchroSummonable,tp,LOCATION_EXTRA,0,1,1,nil,nil)",
               "local tc=g:GetFirst()",
               "if tc then", "\tDuel.SynchroSummon(tp,tc,nil)", "end"]),
    # 「表侧表示放置」→ Duel.MoveToField（官方 MoveToField 2,000+ 次）
    "放置": ("", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},1,nil,e,tp)",
              "",
              ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},1,1,nil,e,tp)",
               "local tc=g:GetFirst()",
               "if tc then", "\tDuel.MoveToField(tc,tp,tp,LOCATION_MZONE,POS_FACEUP,true)", "end"]),
    # 「这张卡移动到另1个没有使用的主要怪兽区」→ Duel.MoveSequence（官方 MoveToField 的选区域写法）
    "区域移动": ("CATEGORY_CONTROL", None, "Duel.SetOperationInfo(0,CATEGORY_CONTROL,nil,1,tp,LOCATION_MZONE)",
              ["local seq=Duel.SelectDisableField(tp,1,LOCATION_MZONE,0,0)",
               "local nseq=seq&0xffff",
               "if nseq>0 then",
               "\tDuel.Hint(HINT_ZONE,tp,seq)",
               "\tDuel.MoveSequence(e:GetHandler(),nseq)",
               "end"]),
    # 「作为这张卡的超量素材」→ Duel.Overlay（XyzMaterial 相关 1,000+ 次）
    "超量素材": ("", None, "",
              ["local g=Duel.SelectMatchingCard(tp,nil,tp,LOCATION_GRAVE,LOCATION_GRAVE,1,2,nil,e,tp)",
               "g:RemoveCard(e:GetHandler())",
               "if g:GetCount()>0 then",
               "\tDuel.Overlay(e:GetHandler(),g)",
               "end"]),
    # 「去除这张卡的1个超量素材」→ 官方是对 handler 调用 :RemoveOverlayCard(tp,min,max,reason)
    "取除超量素材": ("CATEGORY_REMOVE", None, "Duel.SetOperationInfo(0,CATEGORY_REMOVE,nil,1,tp,0)",
                ["e:GetHandler():RemoveOverlayCard(tp,1,1,REASON_EFFECT)"]),
    "回复": ("CATEGORY_RECOVER", None, "Duel.SetOperationInfo(0,CATEGORY_RECOVER,nil,0,tp,{amount})",
             ["Duel.Recover(tp,{amount},REASON_EFFECT)"]),
    # 官方 1,450 个效果体带 CATEGORY_DAMAGE；文本里的数字由 parse_effects 单独提取
    "伤害": ("CATEGORY_DAMAGE", None, "Duel.SetOperationInfo(0,CATEGORY_DAMAGE,nil,0,1-tp,{amount})",
             ["Duel.Damage(1-tp,{amount},REASON_EFFECT)"]),
    # 「那只怪兽的等级上升1星」→ EFFECT_UPDATE_LEVEL（DIY 脚本「等级上升」类效果）
    "等级上升": ("CATEGORY_NONE", None, "",
              ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},1,1,nil,e,tp)",
               "local tc=g:GetFirst()",
               "if tc then",
               "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
               "\te1:SetType(EFFECT_TYPE_SINGLE)",
               "\te1:SetCode(EFFECT_UPDATE_LEVEL)",
               "\te1:SetValue({amount})",
               "\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
               "\ttc:RegisterEffect(e1)",
               "end"]),
    "攻击力": ("CATEGORY_ATKCHANGE", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
               "Duel.SetOperationInfo(0,CATEGORY_ATKCHANGE,nil,{n},0,0)",
               ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                "if #g>0 then", "\tlocal tc=g:GetFirst()",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_SINGLE)", "\te1:SetCode(EFFECT_UPDATE_ATTACK)",
                "\te1:SetValue({amount})", "\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\ttc:RegisterEffect(e1)", "end"]),
    "守备力": ("CATEGORY_DEFCHANGE", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
               "Duel.SetOperationInfo(0,CATEGORY_DEFCHANGE,nil,{n},0,0)",
               ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                "if #g>0 then", "\tlocal tc=g:GetFirst()",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_SINGLE)", "\te1:SetCode(EFFECT_UPDATE_DEFENSE)",
                "\te1:SetValue({amount})", "\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\ttc:RegisterEffect(e1)", "end"]),
    "回到手卡": ("CATEGORY_TOHAND", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
                 "Duel.SetOperationInfo(0,CATEGORY_TOHAND,nil,{n},0,0)",
                 ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                  "if #g>0 then", "\tDuel.SendtoHand(g,nil,REASON_EFFECT)", "end"]),
    "回到卡组": ("CATEGORY_TODECK", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
                 "Duel.SetOperationInfo(0,CATEGORY_TODECK,nil,{n},0,0)",
                 ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                  "if #g>0 then", "\tDuel.SendtoDeck(g,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)", "end"]),
    "控制权": ("CATEGORY_CONTROL", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},1,nil,e,tp)",
               "Duel.SetOperationInfo(0,CATEGORY_CONTROL,nil,1,0,0)",
               ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},1,1,nil,e,tp)",
                "if #g>0 then", "\tDuel.GetControl(g,tp)", "end"]),
    "表示形式": ("CATEGORY_POSITION", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},1,nil,e,tp)",
                 "Duel.SetOperationInfo(0,CATEGORY_POSITION,nil,1,0,0)",
                 ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},1,1,nil,e,tp)",
                  "if #g>0 then", "\tDuel.ChangePosition(g,{pos})", "end"]),
    # 「变成鸟兽族·炎属性」：官方是 EFFECT_CHANGE_RACE / EFFECT_CHANGE_ATTRIBUTE
    "改变种族属性": ("CATEGORY_NONE", None, "",
                  ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                   "if #g>0 then", "\tlocal tc=g:GetFirst()",
                   "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                   "\te1:SetType(EFFECT_TYPE_SINGLE)", "\te1:SetCode(EFFECT_CHANGE_RACE)",
                   "\te1:SetValue({race})", "\te1:SetReset(RESET_EVENT+RESET_PHASE+PHASE_END)",
                   "\ttc:RegisterEffect(e1)",
                   "\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                   "\te2:SetType(EFFECT_TYPE_SINGLE)", "\te2:SetCode(EFFECT_CHANGE_ATTRIBUTE)",
                   "\te2:SetValue({attr})", "\te2:SetReset(RESET_EVENT+RESET_PHASE+PHASE_END)",
                   "\ttc:RegisterEffect(e2)", "end"]),
    "自我特殊召唤": ("CATEGORY_SPECIAL_SUMMON",
                  "Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false)",
                  "Duel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                  ["local c=e:GetHandler()",
                   "if c:IsRelateToEffect(e) and Duel.GetLocationCount(tp,LOCATION_MZONE)>0 then",
                   "\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)", "end"]),
    "特殊召唤": ("CATEGORY_SPECIAL_SUMMON", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
                 "Duel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,{n},tp,{loc})",
                 ["if Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                  "local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                  "if #g>0 then", "\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)", "end"]),
    # 「把1只怪兽召唤」→ Duel.Summon（官方 280+ 次）
    "召唤": ("CATEGORY_SUMMON", "Duel.IsExistingMatchingCard({f},tp,{sloc},{oloc},{n},nil,e,tp)",
              "Duel.SetOperationInfo(0,CATEGORY_SUMMON,nil,{n},tp,{loc})",
              ["local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
               "local tc=g:GetFirst()",
               "if tc then", "\tDuel.Summon(tp,tc,true,nil)", "end"]),
    # 效果内融合召唤：写法取自官方脚本的通用流程（Duel.GetFusionMaterial → SelectFusionMaterial
    # → SendtoGrave(REASON_FUSION) → SpecialSummon(SUMMON_TYPE_FUSION) → CompleteProcedure）。
    # 语料里 736 个 body 含 SUMMON_TYPE_FUSION，这是最保守的公共骨架。
    # {f_call} 是「带参调用 filter」，check 里不能调（tg 里没有 c 变量），故 check 只用类型。
    "融合召唤": ("CATEGORY_SPECIAL_SUMMON",
                "Duel.GetLocationCountFromEx(tp,tp,nil,TYPE_FUSION)>0"
                " and Duel.IsExistingMatchingCard(Card.IsType,tp,LOCATION_EXTRA,0,1,nil,TYPE_FUSION)",
                "Duel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_EXTRA)",
                ["local mg=Duel.GetFusionMaterial(tp)",
                 "local sg=Duel.GetMatchingGroup(function(c) return c:IsType(TYPE_FUSION) and {f_call}"
                 " and c:IsCanBeSpecialSummoned(e,SUMMON_TYPE_FUSION,tp,false,false) end,tp,LOCATION_EXTRA,0,nil)",
                 "if sg:GetCount()==0 then return end",
                 "Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                 "local tc=sg:Select(tp,1,1,nil):GetFirst()",
                 "local mat=Duel.SelectFusionMaterial(tp,tc,mg,nil,tp)",
                 "if not mat or mat:GetCount()==0 then return end",
                 "tc:SetMaterial(mat)",
                 "Duel.SendtoGrave(mat,REASON_EFFECT+REASON_MATERIAL+REASON_FUSION)",
                 "Duel.BreakEffect()",
                 "Duel.SpecialSummon(tc,SUMMON_TYPE_FUSION,tp,tp,false,false,POS_FACEUP)",
                 "tc:CompleteProcedure()"]),
    "丢弃": (None, "Duel.IsExistingMatchingCard(Card.IsDiscardable,tp,LOCATION_HAND,0,{n},nil)",
             "Duel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,{n},tp,LOCATION_HAND)",
             ["Duel.DiscardHand(tp,Card.IsDiscardable,{n},{n},REASON_EFFECT+REASON_DISCARD)"]),
}

# 取对象：官方写法是在发动时用 Duel.SelectTarget 锁定，处理段读 Duel.GetFirstTarget()，
# 并用 IsRelateToEffect 校验对象是否还在场。只对单步、且动作有单目标写法的效果启用；
# 多步/复杂效果继续走原模板（宁可漏建模，也不把连锁中失效的对象写错）。
SINGLE_OPS = {
    "破坏": ["Duel.Destroy(tg,REASON_EFFECT)"],
    "除外": ["Duel.Remove(tg,POS_FACEUP,REASON_EFFECT)"],
    "送去墓地": ["Duel.SendtoGrave(tg,REASON_EFFECT)"],
    "加入手卡": ["Duel.SendtoHand(tg,nil,REASON_EFFECT)",
                 "Duel.ConfirmCards(1-tp,tg)"],
    "解放": ["Duel.Release(tg,REASON_EFFECT)"],
    # 以下动作官方同样「发动时取对象、处理段读 GetFirstTarget」；tg 已经选好，
    # 处理段不再 SelectMatchingCard。
    "回到手卡": ["Duel.SendtoHand(tg,nil,REASON_EFFECT)"],
    "回到卡组": ["Duel.SendtoDeck(tg,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)"],
    "回到墓地": ["Duel.SendtoGrave(tg,REASON_EFFECT)"],
    "盖放": ["Duel.SSet(tp,tg)"],
    "控制权": ["Duel.GetControl(tg,tp)"],
    "表示形式": ["Duel.ChangePosition(tg,POS_FACEUP_ATTACK)"],
    # 「那只怪兽的等级上升1星」→ EFFECT_UPDATE_LEVEL
    "等级上升": ["local e1=Effect.CreateEffect(e:GetHandler())",
             "\te1:SetType(EFFECT_TYPE_SINGLE)",
             "\te1:SetCode(EFFECT_UPDATE_LEVEL)",
             "\te1:SetValue({amount})",
             "\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
             "\ttg:RegisterEffect(e1)"],
    "攻击力": ["local e1=Effect.CreateEffect(e:GetHandler())",
             "\te1:SetType(EFFECT_TYPE_SINGLE)",
             "\te1:SetCode(EFFECT_UPDATE_ATTACK)",
             "\te1:SetValue({amount})",
             "\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
             "\ttg:RegisterEffect(e1)"],
    "守备力": ["local e1=Effect.CreateEffect(e:GetHandler())",
             "\te1:SetType(EFFECT_TYPE_SINGLE)",
             "\te1:SetCode(EFFECT_UPDATE_DEFENSE)",
             "\te1:SetValue({amount})",
             "\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
             "\ttg:RegisterEffect(e1)"],
    # 特殊召唤取对象：官方用 SelectTarget 锁对象，处理段 SpecialSummon（不能特召的卡不能选）
    "特殊召唤": ["Duel.SpecialSummon(tg,0,tp,tp,false,false,POS_FACEUP)"],
    # 目标只用于自特召的前提或后续数值；召唤对象仍是 handler，不能误把目标特召。
    "自我特殊召唤": ["local c=e:GetHandler()",
                  "if c:IsRelateToEffect(e) then",
                  "\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                  "end"],
    # 「以…为对象才能发动。那只怪兽的效果无效」：官方给对象贴 EFFECT_DISABLE，
    # 而不是当场 Duel.NegateEffect（后者需要 ev，取对象场景没有）
    "无效": ["local e1=Effect.CreateEffect(e:GetHandler())",
             "\te1:SetType(EFFECT_TYPE_SINGLE)",
             "\te1:SetCode(EFFECT_DISABLE)",
             "\te1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
             "\ttg:RegisterEffect(e1)"],
    # 「把X当作装备卡给对象装备」：Equip 的目标是装备给谁
    "装备": ["Duel.Equip(tp,tg,e:GetHandler(),true)"],
}


def _amount_of(step) -> str:
    """数值型动作的数值；攻守「下降／降低」必须生成负值而不是上升。"""
    negative = (any(action in ("攻击力", "守备力") for action in (step.actions or []))
                and re.search(r"下降|降低", step.raw or ""))
    m = re.search(r"(\d{3,6})", step.raw or "")
    if m:
        return ("-" if negative else "") + m.group(1)
    # 「等级上升1星」的量词是「星」
    m = re.search(r"(\d{1,2})\s*星", step.raw or "")
    if m:
        return ("-" if negative else "") + m.group(1)
    amount = str(step.count or 500)
    return ("-" if negative else "") + amount


def _target_phrase_of(step, query: str) -> str | None:
    # parse 会把声明拼在 step.raw 前面，这时直接从 raw 取；否则从原文里找
    m = re.search(r"以(.{1,60}?)(?:为|作为)对象", step.raw or "")
    if not m:
        pos = query.find(step.raw)
        if pos < 0:
            return None
        ctx = query[max(0, pos - 60):pos]
        m = re.search(r"以(.{1,60}?)(?:为|作为)对象", ctx)
        if not m:
            return None
    return m.group(1)


def _target_count(step, query: str) -> int:
    """对象数量上限：从「以对方场上2只怪兽为对象」这类短语里取数字，默认 1，上限 3。"""
    phrase = _target_phrase_of(step, query)
    if not phrase:
        return 1
    n = re.search(r"(\d+)\s*[只张枚]", phrase)
    if not n:
        return 1
    return max(1, min(3, int(n.group(1))))


def _target_min_count(step, query: str) -> int:
    """对象数量下限：「以…3只…为对象」是必须选满 3 只；带「最多/至多」才是 1 起选。"""
    phrase = _target_phrase_of(step, query)
    if not phrase or re.search(r"最多|至多", phrase):
        return 1
    n = re.search(r"(\d+)\s*[只张枚]", phrase)
    if not n:
        return 1
    return max(1, min(3, int(n.group(1))))


def _target_loc(step, phrase: str) -> tuple[str, str]:
    """返回 SelectTarget 的（自己区域，对方区域），不是控制者与单一区域。"""
    loc = None
    if "墓地" in phrase and "除外" in phrase:
        # 「自己的墓地·除外状态的3只植物族怪兽」同时可选两个区域
        loc = "LOCATION_GRAVE+LOCATION_REMOVED"
    else:
        for word, code in (("除外", "LOCATION_REMOVED"), ("额外", "LOCATION_EXTRA"),
                           ("墓地", "LOCATION_GRAVE"), ("卡组", "LOCATION_DECK"),
                           ("手卡", "LOCATION_HAND"), ("场上", "LOCATION_ONFIELD")):
            if word in phrase:
                loc = code
                break
    if not loc:
        owner, loc = _loc(step)
        return (loc, "0") if owner == "tp" else ("0", loc)
    if loc == "LOCATION_ONFIELD" and "怪兽" in phrase and not re.search(r"魔法|陷阱", phrase):
        loc = "LOCATION_MZONE"
    has_self = "自己" in phrase
    has_opp = "对方" in phrase
    if has_self and has_opp:
        return loc, loc
    if has_opp:
        return "0", loc
    if has_self:
        return loc, "0"
    # 没写控制者时沿用旧默认：场上指对方，其余非公开区域指自己。
    return ("0", loc) if loc in ("LOCATION_ONFIELD", "LOCATION_MZONE") else (loc, "0")


def _target_of(step, src_text: str, query: str = ""):
    """在效果原文中、动作句之前找「以…为/作为对象」，返回对象短语或 None。

    效果原文找不到时（对象句被条件切分带走）退回整段原文，但排除「以这张卡为对象的
    效果发动时」这类被动句——那不是本效果取对象。

    规则书 3.4.2 补充：『以~~为对象』或『选择』都是取对象；『选』不取对象；
    「随机选择」「选择以下效果」不是取对象（前者随机，后者是 SelectOption）。
    """
    # 取对象声明可能被 parse 直接拼在本步 raw 前面（「以…为对象才能发动。从墓地除外」）
    m = re.search(r"以(.{1,80}?)(?:为|作为)对象", step.raw or "")
    if m and "这张卡为对象的效果" not in m.group(0):
        return m.group(1).strip()
    for text in (src_text, query):
        if not text:
            continue
        pos = text.find(step.raw)
        if pos < 0:
            continue
        m = re.search(r"以(.{1,80}?)(?:为|作为)对象", text[:pos])
        if m and "这张卡为对象的效果" not in m.group(0):
            return m.group(1).strip()
    # 「选择」= 取对象（官方文本与规则书一致）；排除随机选择 / 选择以下效果
    for text in (step.raw or "", src_text, query):
        if not text or "随机选择" in text or "选择以下" in text:
            continue
        m = re.search(r"选择(.{1,60}?)(?:[。；，,])", text)
        if not m:
            continue
        phrase = m.group(1).strip()
        if phrase and "以下" not in phrase and "效果" not in phrase:
            return phrase
    return None


TARGET_LOC = {
    "对方场上": ("0", "LOCATION_ONFIELD"), "自己场上": ("tp", "LOCATION_ONFIELD"),
    "对方": ("0", "LOCATION_ONFIELD"), "自己": ("tp", "LOCATION_ONFIELD"),
    "墓地": ("tp", "LOCATION_GRAVE"), "卡组": ("tp", "LOCATION_DECK"),
    "手卡": ("tp", "LOCATION_HAND"), "额外卡组": ("tp", "LOCATION_EXTRA"),
}

TIMINGS = [
    ("融合召唤成功", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    ("同调召唤成功", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    ("超量召唤成功", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    ("超量召唤时", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    ("连接召唤成功", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    # 「X召唤的场合」是「X召唤成功」的口语说法（官方库同样用 SPSUMMON_SUCCESS）；必须排在「召唤的场合」前
    ("融合召唤的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    ("同调召唤的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    ("超量召唤的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    ("连接召唤的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    # 「召唤·特殊召唤的场合」主效果为 SUMMON_SUCCESS（官方写法），渲染时再克隆 SPSUMMON
    ("召唤·特殊召唤的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SUMMON_SUCCESS", None, None),
    ("特殊召唤·召唤的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SUMMON_SUCCESS", None, None),
    ("召唤·特殊召唤成功", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SUMMON_SUCCESS", None, None),
    ("特殊召唤成功", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    # 「特殊召唤的场合」必须在「召唤的场合」之前，否则会被 EVENT_SUMMON_SUCCESS 抢先命中
    ("特殊召唤的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SPSUMMON_SUCCESS", None, None),
    ("召唤成功", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SUMMON_SUCCESS", None, None),
    ("召唤的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_SUMMON_SUCCESS", None, None),
    ("有卡盖放的场合", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_SSET", None, "LOCATION_HAND"),
    ("反转", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_FLIP", None, None),
    # 战斗伤害计算开始是 FIELD 事件，不能因手卡／墓地自特召而降级成起动效果。
    ("伤害计算开始时", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_PRE_DAMAGE_CALCULATE", None, None),
    # 「受到战斗伤害时」事件是 BATTLE_DAMAGE，全局事件用 FIELD（86868611/10111139 等）
    ("受到战斗伤害", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_BATTLE_DAMAGE", None, None),
    # 「给与对方战斗伤害时」官方事件为 BATTLE_DAMAGE（13131388 等）
    ("给与对方战斗伤害", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BATTLE_DAMAGE", None, None),
    ("给与战斗伤害", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BATTLE_DAMAGE", None, None),
    # 「从场上离开」是其他卡的事件组触发；必须排在「被战斗破坏／被效果破坏」前，
    # 让「被战斗破坏或者因效果从场上离开」的复合时点统一使用 EVENT_LEAVE_FIELD。
    ("从场上离开", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_LEAVE_FIELD", None, None),
    # 「被效果破坏」必须排在「被破坏」前（13131309 等）
    ("被效果破坏", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_DESTROYED", None, None),
    ("被破坏", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_DESTROYED", None, None),
    # 「被战斗破坏送去墓地时」官方几乎都写 BATTLE_DESTROYED（战斗破坏后仍在墓地）；
    # 「战斗破坏对方怪兽时」才是 BATTLE_DESTROYING（正在战斗破坏），所以长句必须排在短句前
    ("被战斗破坏送去墓地", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BATTLE_DESTROYED", None, None),
    ("被战斗破坏", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BATTLE_DESTROYING", None, None),
    # 「作为（融合/同调…）素材送去墓地」官方用 BE_MATERIAL，不是 TO_GRAVE
    ("作为素材送去墓地", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BE_MATERIAL", None, None),
    ("作为同调素材", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BE_MATERIAL", None, None),
    ("作为融合素材", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BE_MATERIAL", None, None),
    ("作为超量素材", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BE_MATERIAL", None, None),
    ("作为连接素材", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BE_MATERIAL", None, None),
    ("离开墓地", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_LEAVE_GRAVE", None, None),
    ("从墓地离开", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_LEAVE_GRAVE", None, None),
    ("被除外", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_REMOVE", None, None),
    ("被解放", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_RELEASE", None, None),
    # 「这张卡用抽卡以外的方法加入手卡的场合」官方是 EVENT_TO_HAND 触发（10111111/30553109）
    ("加入手卡的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_TO_HAND", None, None),
    ("送去墓地", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_TO_GRAVE", None, None),
    # 「被选择作为攻击对象的场合」= BE_BATTLE_TARGET（3.6.29 行为修复：13501315 等）
    ("被选择作为攻击对象", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_BE_BATTLE_TARGET", "opp_turn", None),
    # 等级变化触发（EVENT_LEVEL_UP，ocgcore 5.0+；13501315 等「等级上升的场合」）
    ("等级上升的场合", "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_LEVEL_UP", None, None),
    # 「成为攻击对象时」官方写 BE_BATTLE_TARGET（被选为攻击对象），不是 ATTACK_ANNOUNCE（自己宣言攻击）
    ("成为攻击对象", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_BE_BATTLE_TARGET", "opp_turn", None),
    ("攻击宣言", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_ATTACK_ANNOUNCE", "opp_turn", None),
    ("被攻击", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_ATTACK_ANNOUNCE", "opp_turn", None),
    ("攻击", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_ATTACK_ANNOUNCE", "opp_turn", None),
    # 「自己·对方的主要阶段」「对方的准备阶段」= 双方回合都能用 → 快速效果（语料 76/292 段）
    ("自己·对方回合", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"),
    ("自己·对方的主要阶段以及战斗阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "main_battle", "LOCATION_MZONE"),
    ("双方的主要阶段以及战斗阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "main_battle", "LOCATION_MZONE"),
    ("双方的主要阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"),
    ("自己·对方的主要阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"),
    ("自己·对方主要阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"),
    ("双方主要阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"),
    ("对方的主要阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "opp_main", "LOCATION_MZONE"),
    ("对方主要阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "opp_main", "LOCATION_MZONE"),
    ("自己·对方的准备阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "own_or_opp_standby", None),
    ("双方的准备阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "own_or_opp_standby", None),
    ("自己·对方的结束阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "end_phase", None),
    ("双方的结束阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "end_phase", None),
    ("对方的准备阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"),
    ("对方的结束阶段", "EFFECT_TYPE_QUICK_O", "EVENT_FREE_CHAIN", "opp_end", None),
    ("战斗阶段结束时", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_PHASE+PHASE_BATTLE", None, None),
    ("对方结束阶段", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_PHASE+PHASE_END", "opp_end", None),
    ("自己主要阶段2", "EFFECT_TYPE_IGNITION", "EVENT_FREE_CHAIN", "main2", "LOCATION_MZONE"),
    ("主要阶段2", "EFFECT_TYPE_IGNITION", "EVENT_FREE_CHAIN", "main2", "LOCATION_MZONE"),
    ("主要阶段", "EFFECT_TYPE_IGNITION", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"),
    # 官方没有 EVENT_PREPARE 常量（3.6.x 曾生成该名称，16324095 运行期 SetCode(nil) 报错）；
    # 准备阶段触发使用 EVENT_PHASE+PHASE_STANDBY，并限定为自己的准备阶段
    ("准备阶段", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_PHASE+PHASE_STANDBY", "own_standby", None),
    ("结束阶段", "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_PHASE+PHASE_END", "end_phase", None),
]
PROCEDURES = {
    "fusion": "aux.AddFusionProcFunRep(c,aux.TRUE,{n},true)",
    "synchro": "aux.AddSynchroProcedure(c,nil,aux.NonTuner(nil),1)",
    "xyz": "aux.AddXyzProcedure(c,nil,{n},{n})",
    "link": "aux.AddLinkProcedure(c,aux.FilterBoolFunction(Card.IsType,TYPE_EFFECT),{n})",
}


def _timing(text):
    if not text:
        return "EFFECT_TYPE_IGNITION", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"
    # 标准化会把「送去墓地」改写成「送去自己的墓地」（R6 全局规则），
    # 而时点键用的是官方短句，所以匹配前先把「自己的」还回来，否则「被战斗破坏送去墓地」会被
    # 降级成「被战斗破坏」→ EVENT_BATTLE_DESTROYING（3.6.8 打包验证时发现的真实 bug）
    probe = text.replace("送去自己的墓地", "送去墓地").replace("送去我方墓地", "送去墓地")
    # 取最长匹配键：短键（如「对方主要阶段」）不能抢先命中较长短语
    # 「自己·对方主要阶段」而误加只限对方回合的条件。
    matched = [row for row in TIMINGS if row[0] in probe]
    if matched:
        kw, etype, code, cond, rng = max(matched, key=lambda row: len(row[0]))
        return etype, code, cond, rng
    # 表里没有的说法，交给语料统计出来的 timing_rules（覆盖「效果发动时」等）
    got = timing_rules.match(probe)
    if got:
        etype, code = got
        rng = "LOCATION_MZONE" if "IGNITION" in etype else None
        return etype, code, None, rng
    return "EFFECT_TYPE_IGNITION", "EVENT_FREE_CHAIN", None, "LOCATION_MZONE"


def _trigger_kind(etype: str, text: str) -> str:
    """强制触发（TRIGGER_F）与可选触发（TRIGGER_O）按官方文本判定。

    官方语料统计（out/_stat_trig2.py：2,302 个 TRIGGER_O 块、247 个 TRIGGER_F 块）：
    - 可选（O）：2,233 个写「才能发动」，只有 52 个只写「发动」；
    - 强制（F）：175 个只写「发动」，25 个写「才能发动」。
    所以「才能发动」→ 可选；只写「发动」→ 强制。「可以发动」在官方文本里几乎不出现
    （17 个 O、1 个 F），按用户口径视为错误描述，不作判据；与「场合/时」无关。
    """
    if "TRIGGER_O" not in etype:
        return etype
    if "才能发动" in text:
        return etype
    if "发动" in text:
        return etype.replace("TRIGGER_O", "TRIGGER_F")
    return etype


def _loc(step: Step):
    targets = step.targets or ["对方场上"]
    action = step.actions[0] if step.actions else ""
    if (action == "抽卡" and "对方" in targets and "自己" not in targets):
        # 「对方从卡组抽2张卡」：抽卡方是对方（17700050 官方用 1-tp）
        return "1-tp", "LOCATION_DECK"
    if (action == "召唤"
            and not re.search(r"从[^。；，]{0,8}?(?:墓地|手卡|卡组|除外|额外卡组)", step.raw or "")
            and not any(t in ("墓地", "卡组", "手卡", "额外卡组", "除外") for t in (step.targets or []))):
        # 「进行1只X族怪兽的召唤」默认从自己手卡·场上选可通常召唤的怪兽（13501569）
        return "tp", "LOCATION_HAND+LOCATION_MZONE"
    destination = {"送去墓地": "墓地", "回到墓地": "墓地", "加入手卡": "手卡",
                   "回到手卡": "手卡", "回到卡组": "卡组", "除外": "除外"}.get(action)
    zones = [t for t in targets if t in ("墓地", "卡组", "手卡", "额外卡组", "除外") and t != destination]
    locs = [TARGET_LOC[t][1] for t in zones]
    if re.search(r"除外(?:状态|区域)", step.raw or "") and "LOCATION_REMOVED" not in locs:
        locs.append("LOCATION_REMOVED")
    if re.search(r"手卡[·・]场上", step.raw or ""):
        if "LOCATION_HAND" not in locs:
            locs.append("LOCATION_HAND")
        if "LOCATION_ONFIELD" not in locs:
            locs.append("LOCATION_ONFIELD")
    # 「墓地·除外的卡中」「卡组·墓地的卡中」等并列区域：除目标区域外全部纳入来源
    combo = re.search(
        r"(?:墓地|卡组|除外|手卡|额外卡组|场上)(?:[·・](?:墓地|卡组|除外|手卡|额外卡组|场上))+",
        step.raw or "")
    if combo:
        token_map = {"墓地": "LOCATION_GRAVE", "卡组": "LOCATION_DECK",
                     "除外": "LOCATION_REMOVED", "手卡": "LOCATION_HAND",
                     "额外卡组": "LOCATION_EXTRA", "场上": "LOCATION_ONFIELD"}
        for token in re.split(r"[·・]", combo.group(0)):
            code = token_map[token]
            region = token
            if code not in locs and region != destination:
                locs.append(code)
    if (re.search(r"从[^。；，]{0,8}?场上", step.raw or "")
            and "LOCATION_ONFIELD" not in locs):
        locs.append("LOCATION_ONFIELD")
    if locs:
        owner = "0" if "对方" in targets and "自己" not in targets else "tp"
        return owner, "+".join(dict.fromkeys(locs))
    # 规则解析器把「从卡组把「…」以外的…」的 raw 截断时 targets 里没有来源，
    # 从 raw 的「从X」补出来源区域（不能是目的地本身）。
    if not zones:
        _src = re.search(r"从(?:自己的?)?(卡组|手卡|墓地|额外卡组)", step.raw or "")
        if _src and _src.group(1) != destination:
            owner = "0" if "对方" in targets and "自己" not in targets else "tp"
            return owner, TARGET_LOC[_src.group(1)][1]
    # 只有「自己／对方」而没有明确区域时，才沿用场上默认值；不能让所有者词额外引入 ONFIELD。
    pairs = [TARGET_LOC[t] for t in targets if t in TARGET_LOC]
    if not pairs:
        return "0", "LOCATION_ONFIELD"
    owner = pairs[0][0]
    loc = "+".join(dict.fromkeys(p[1] for p in pairs))
    if (loc == "LOCATION_ONFIELD" and "怪兽" in (step.raw or "")
            and not re.search(r"魔法|陷阱", step.raw or "")):
        loc = "LOCATION_MZONE"
    return owner, loc


def _step_loc(step, eff):
    """步骤的归属与区域；「加入手卡」缺少来源时从效果文本的「墓地·被除外」补出来源。"""
    tp, loc = _loc(step)
    if not (step.actions and step.actions[0] == "加入手卡"):
        return tp, loc
    text = (eff.src_text or "") + "|" + (step.raw or "")
    if (re.search(r"墓地[·・]被?除外(?:的卡)?(?:中|区域)", text)
            and "LOCATION_GRAVE" not in loc):
        loc = "LOCATION_GRAVE+LOCATION_REMOVED"
    return tp, loc


def _activation_range(eff, default):
    """发动区域只从明确的自身 cost / 自我特召文本推断，不给普通场上效果乱加范围。"""
    if default not in (None, "LOCATION_MZONE"):
        return default
    cost_text = eff.cost[0] if eff.cost else ""
    text = cost_text + (eff.timing or "") + (eff.src_text or "") + "".join(s.raw for s in eff.steps)
    if re.search(r"这张卡从(?:手卡[·・或]墓地|墓地[·・或]手卡)", text) \
            or re.search(r"(?:手卡[·・]墓地|墓地[·・]手卡)的这张卡", text):
        return "LOCATION_HAND+LOCATION_GRAVE"
    if ("墓地的这张卡除外" in cost_text or "墓地的这张卡特殊召唤" in text
            or "这张卡从墓地特殊召唤" in text
            or "让自己墓地这张卡回到卡组" in text
            or "把自己的墓地这张卡回到卡组" in text
            or re.search(r"这张卡在墓地(?:存在|的场合)", text)
            or re.search(r"墓地(?:的|里的)?这张卡加入手卡", text)):
        return "LOCATION_GRAVE"
    modeled_self = bool(eff.cost or eff.conditions or any(s.condition for s in eff.steps))
    if ("这张卡从手卡" in cost_text or "手卡的这张卡" in cost_text
            or (modeled_self and re.search(r"这张卡从手卡[^。；，]{0,8}特殊召唤", text))
            or any("自我特殊召唤" in s.actions for s in eff.steps)):
        return "LOCATION_HAND"
    return default


def _material_grant_condition(intro: str) -> str:
    """超量素材赋予段的公共条件；rc 是实际被超量召唤的怪兽。"""
    parts = ["r==REASON_XYZ"]
    count = re.search(r"包含场上的这张卡的怪兽(\d+)只以上", intro or "")
    if count:
        parts.append("rc:GetMaterial():IsExists(Card.IsPreviousLocation,"
                     f"{count.group(1)},nil,LOCATION_MZONE)")
    only_series = re.search(r"只用包含这张卡的场上的[「『“]([^」』”]+)[」』”]怪兽", intro or "")
    if only_series:
        setcode = _series_code(only_series.group(1)) or _user_code("series", only_series.group(1))
        if setcode:
            parts.append("not rc:GetMaterial():IsExists(function(c) return "
                         f"not c:IsSetCard({setcode}) or not c:IsPreviousLocation(LOCATION_MZONE) "
                         "end,1,nil)")
    return " and ".join(parts)


def _summoned_other_condition(timing: str) -> str | None:
    """其他系列怪兽召唤／特殊召唤 → FIELD 事件组过滤。"""
    match = re.search(r"「([^」]+)」以外的「([^」]+)」怪兽召唤[·・]特殊召唤的场合", timing or "")
    if not match:
        return None
    excluded = _card_code(match.group(1))
    series = _series_code(match.group(2)) or _user_code("series", match.group(2))
    if excluded is None or series is None:
        return None
    return (f"eg:IsExists(function(c) return c:IsFaceup() and c:IsSetCard({series}) "
            f"and not c:IsCode({excluded}) end,1,nil)")


def _own_summon_condition(timing: str) -> str | None:
    """自己场上（或自己）把本家怪兽召唤／特殊召唤成功 → FIELD 事件组过滤。"""
    match = re.search(
        r"自己(?:场上有|把)([^，。]{1,30}?怪兽)(?:召唤|特殊召唤)[·・](?:特殊召唤|召唤)成功的场合",
        timing or "",
    )
    if not match:
        return None
    preds = _desc_preds(match.group(1))
    if not preds:
        return None
    return ("eg:IsExists(function(c,tp) return c:IsFaceup() and "
            + " and ".join(preds)
            + " and c:GetSummonPlayer()==tp end,1,nil,tp)")


def _extra_leave_condition(timing: str) -> str | None:
    """对方额外怪兽区域的怪兽被战斗破坏或因己方效果离场。"""
    if not ("额外怪兽区域的对方怪兽" in (timing or "")
            and "从场上离开的场合" in (timing or "")):
        return None
    return ("eg:IsExists(function(c,tp,rp) return c:IsPreviousControler(1-tp) "
            "and c:GetPreviousSequence()>4 and c:IsPreviousLocation(LOCATION_MZONE) "
            "and (c:IsReason(REASON_BATTLE) or (rp==tp and c:IsReason(REASON_EFFECT))) "
            "end,1,nil,tp,rp) and not eg:IsContains(e:GetHandler())")


def _destroyed_other_condition(timing: str) -> str | None:
    """自己场上的本家怪兽被效果破坏 → FIELD 触发的事件组过滤条件。"""
    match = re.search(r"自己场上的「([^」]+)」怪兽被效果破坏", timing or "")
    if not match:
        return None
    series = _series_code(match.group(1))
    if series is None:
        return None
    return ("eg:IsExists(function(c,tp) return c:IsSetCard(" + str(series) + ") "
            "and c:IsPreviousLocation(LOCATION_MZONE) and c:IsPreviousControler(tp) "
            "and c:IsReason(REASON_EFFECT) end,1,nil,tp) "
            "and not eg:IsContains(e:GetHandler())")


def _extra_lock_expr(desc: str) -> str:
    """「自己不是X不能从额外卡组特殊召唤」→ 给 splimit 的过滤器表达式。"""
    desc = (desc or "").strip()
    if desc in ("", "全部", "怪兽"):
        return "c:IsLocation(LOCATION_EXTRA)"
    preds: list[str] = []
    types = []
    for cue, typ in (("融合", "TYPE_FUSION"), ("同调", "TYPE_SYNCHRO"), ("超量", "TYPE_XYZ"),
                     ("连接", "TYPE_LINK"), ("仪式", "TYPE_RITUAL")):
        if cue in desc:
            types.append(typ)
    if types:
        preds.append("c:IsType(" + "+".join(types) + ")")
    lv = re.search(r"(\d+)星", desc)
    if lv:
        preds.append(f"c:IsLevel({lv.group(1)})")
    m = re.search(r"[「『“](.+?)[」』”]", desc)
    if m:
        name = m.group(1)
        sc = _series_code(name) or _user_code("series", name)
        code = _card_code(name)
        if sc:
            preds.append(f"c:IsSetCard({sc})")
        elif code:
            preds.append(f"c:IsCode({code})")
    if not preds:
        return "false"
    allowed = " and ".join(preds)
    return f"c:IsLocation(LOCATION_EXTRA) and not ({allowed})"


def _activate_lock_expr(desc: str) -> str:
    """「X以外的怪兽的效果不能发动」→ CANNOT_ACTIVATE 的 SetValue 表达式。"""
    allowed = None
    m = re.search(r"([\u4e00-\u9fa5]{1,4})族", desc or "")
    if m:
        race = RACES.get(m.group(1)) or _user_code("race", m.group(1))
        if race:
            allowed = f"re:GetHandler():IsRace({race})"
    if allowed is None:
        for cue, typ in (("魔法", "TYPE_SPELL"), ("陷阱", "TYPE_TRAP"),
                         ("融合", "TYPE_FUSION"), ("同调", "TYPE_SYNCHRO"),
                         ("超量", "TYPE_XYZ"), ("连接", "TYPE_LINK")):
            if cue in (desc or ""):
                allowed = f"re:GetHandler():IsType({typ})"
                break
    if allowed is None and "怪兽" in (desc or ""):
        allowed = "re:GetHandler():IsType(TYPE_MONSTER)"
    if allowed is None:
        return "false"
    return f"re:IsActiveType(TYPE_MONSTER) and not ({allowed})"


def _opp_chooses(step) -> bool:
    """「对方从那之中选1只怪兽回到持有者手卡」→ 选卡方是对方（1-tp），不是 tp。"""
    text = getattr(step, "raw", step) or ""
    return bool(re.search(r"对方(?:从那之中|从中|选择|选出|选)|由对方选", text))


def _chooser_line(line: str, opp: bool) -> str:
    if not opp:
        return line
    return (line.replace("SelectMatchingCard(tp,", "SelectMatchingCard(1-tp,")
                .replace("GetMatchingCard(tp,", "GetMatchingCard(1-tp,"))


# 3.6.14：工具不支持的机制（文本命中、但超出 luaforge 动作模板范围的，空壳时给出明确原因）
MECHANISM_HINTS = [
    (r"当作[^。；]{0,10}(同名卡|卡名)|作为同名卡|名字当作", "卡名/同名卡变更"),
    (r"作为(融合|同调|超量|连接|仪式)素材|作为素材", "特殊召唤素材"),
    (r"指示物", "指示物"),
    (r"选择以下效果|以下效果选择|从以下效果中选", "多效果选择"),
    (r"衍生物", "衍生物"),
    (r"当作[^。；]{0,6}卡使用|作为魔法卡|作为陷阱卡", "卡片种类变更"),
]
_MECH_RULES = [(re.compile(p), name) for p, name in MECHANISM_HINTS]


def _mechanism_of(text: str) -> str:
    for rx, name in _MECH_RULES:
        if rx.search(text):
            return name
    return ""


def _stub(kind: str, mechanism: str = "") -> list[str]:
    """识别不出动作时给一个能加载、但不可发动的空壳，避免整张卡生成失败。

    mechanism 非空时说明这是「工具不支持的机制」（卡名变更/特殊召唤素材/指示物等），
    与「文本解析不出动作」区分开，便于用户判断该手补还是该等引擎扩展。
    """
    if mechanism:
        head = "\t-- 未能从文本生成：需要引擎扩展（%s），当前生成器暂不支持该机制，请手动补全" % mechanism
    else:
        head = "\t-- 未能从文本识别出可生成的动作：这是空壳效果，请手动补全"
    out = [head, "\tlocal e1=Effect.CreateEffect(c)"]
    if kind in ("spell", "trap"):
        out.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
        out.append("\te1:SetCode(EVENT_FREE_CHAIN)")
        out.append("\te1:SetRange(LOCATION_SZONE)")
    else:
        out.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
        out.append("\te1:SetRange(LOCATION_MZONE)")
    out.append("\te1:SetTarget(function(e,tp,eg,ep,ev,re,r,rp,chk) if chk==0 then return false end end)")
    out.append("\te1:SetOperation(function(e,tp,eg,ep,ev,re,r,rp) end)")
    out.append("\tc:RegisterEffect(e1)")
    return out


def _pos_of(step) -> str:
    """表示形式动作的方向：「守备表示」→ POS_FACEUP_DEFENSE，其余按攻击表示。"""
    text = getattr(step, "raw", step) or ""
    return "POS_FACEUP_DEFENSE" if "守备" in text else "POS_FACEUP_ATTACK"


def _token_position_of(step) -> str:
    """衍生物的表示形式：写明攻击/守备/里侧才固定，未写明时用 POS_FACEUP 让引擎弹出位置选择。
    官方脚本对「把1只衍生物特殊召唤」普遍用 Duel.SpecialSummon(...,POS_FACEUP)，运行日志据此产生
    SELECT_POSITION 交互；固定 POS_FACEUP_ATTACK 会跳过该交互导致行为分叉。
    """
    text = getattr(step, "raw", step) or ""
    if "里侧" in text:
        return "POS_FACEDOWN_DEFENSE"
    if "守备" in text:
        return "POS_FACEUP_DEFENSE"
    if "攻击" in text:
        return "POS_FACEUP_ATTACK"
    return "POS_FACEUP"


def _token_spec(step, source_text="") -> dict | None:
    """识别「在自己／对方场上把N只『X衍生物』（参数）特殊召唤」。

    衍生物是新建卡，不是从 LOCATION_ONFIELD 选一张已有卡；卡密与参数均从文本和现有卡库取得。
    注释清洗会去掉 Step.raw 中的括号参数，因此需要从完整原文按衍生物名恢复。
    """
    raw = getattr(step, "raw", "") or ""
    if not step.actions or step.actions[0] != "特殊召唤":
        return None
    match = re.search(r"在(自己|对方)场上把(\d+)只[「『“]([^」』”]*衍生物)[」』”]", raw)
    if not match or "特殊召唤" not in raw[match.end():]:
        return None
    token_name = match.group(3)
    code = _card_code(token_name)
    if code is None:
        return None
    details = re.search(r"（([^）]+)）", raw[match.end():])
    if not details and source_text:
        details = re.search(re.escape(token_name) + r"[」』”]\s*（([^）]+)）", source_text)
    params = details.group(1) if details else ""
    fields = _token_fields(params)
    return {"code": code, "name": token_name, "count": int(match.group(2)),
            "owner": "1-tp" if match.group(1) == "对方" else "tp",
            **fields, "position": _token_position_of(step)}


def _token_fields(params: str) -> dict:
    race = "0"
    for name, value in sorted(RACES.items(), key=lambda item: len(item[0]), reverse=True):
        if name + "族" in params:
            race = value
            break
    attr = "0"
    for name, value in ATTRS.items():
        if re.search(rf"(?:^|·){name}(?:·|$)", params):
            attr = value
            break
    level = re.search(r"(\d+)星", params)
    both = re.search(r"攻/守(\d+)", params)
    separate = re.search(r"攻(\d+)/守(\d+)", params)
    attack = int(separate.group(1)) if separate else int(both.group(1)) if both else 0
    defense = int(separate.group(2)) if separate else int(both.group(1)) if both else 0
    return {"race": race, "attr": attr, "level": int(level.group(1)) if level else 0,
            "attack": attack, "defense": defense}


def _token_spec_from_text(text: str) -> dict | None:
    """从选项全文识别衍生物特殊召唤（多选项里没有 Step 可直接复用）。"""
    match = re.search(r"在(自己|对方)场上把(\d+)只[「『“]([^」』”]*衍生物)[」』”]", text)
    if not match or "特殊召唤" not in text[match.end():]:
        return None
    token_name = match.group(3)
    code = _card_code(token_name)
    if code is None:
        return None
    details = re.search(r"（([^）]+)）", text[match.end():])
    params = details.group(1) if details else ""
    fields = _token_fields(params)
    if fields["race"] == "0" and fields["attr"] == "0" and not fields["level"]:
        db_fields = _token_db_fields(code)
        if db_fields:
            fields = db_fields
    return {"code": code, "name": token_name, "count": int(match.group(2)),
            "owner": "1-tp" if match.group(1) == "对方" else "tp",
            **fields, "position": _token_position_of(text)}


_RACE_NUM = {1: "RACE_WARRIOR", 2: "RACE_SPELLCASTER", 4: "RACE_FAIRY", 8: "RACE_FIEND",
             16: "RACE_ZOMBIE", 32: "RACE_MACHINE", 64: "RACE_AQUA", 128: "RACE_PYRO",
             256: "RACE_REPTILE", 512: "RACE_ROCK", 1024: "RACE_WINGEDBEAST", 2048: "RACE_PLANT",
             4096: "RACE_INSECT", 8192: "RACE_THUNDER", 16384: "RACE_DRAGON", 32768: "RACE_BEAST",
             65536: "RACE_BEASTWARRIOR", 131072: "RACE_DINOSAUR", 262144: "RACE_FISH",
             524288: "RACE_SEASERPENT", 1048576: "RACE_PSYCHO", 2097152: "RACE_DIVINE",
             4194304: "RACE_CREATORGOD", 8388608: "RACE_WYRM", 16777216: "RACE_CYBERSE",
             33554432: "RACE_ILLUSION", 67108864: "RACE_CYBERDARK"}
_ATTR_NUM = {1: "ATTRIBUTE_EARTH", 2: "ATTRIBUTE_WATER", 4: "ATTRIBUTE_FIRE",
             8: "ATTRIBUTE_WIND", 16: "ATTRIBUTE_LIGHT", 32: "ATTRIBUTE_DARK", 64: "ATTRIBUTE_DIVINE"}


def _token_db_fields(code: int) -> dict | None:
    """选项文本里衍生物参数被清洗掉时，从卡片数据库取种族/属性/等级/攻守。"""
    try:
        import sqlite3
        row = None
        try:
            conn = sqlite3.connect(f"file:{_find('ypk520/520.cdb')}?mode=ro", uri=True)
            row = conn.execute("select atk, def, level, race, attribute from datas where id=?", (code,)).fetchone()
            conn.close()
        except Exception:
            row = None
        if row is None:
            conn = sqlite3.connect(f"file:{_find('ygo_cards_standard.db')}?mode=ro", uri=True)
            row = conn.execute("select atk, def, level, race_code, attribute_code from cards where id=?", (code,)).fetchone()
            conn.close()
        if not row:
            return None
        atk, dfs, level, race, attr = row
        return {"race": _RACE_NUM.get(race, "0"), "attr": _ATTR_NUM.get(attr, "0"),
                "level": int(level or 0), "attack": int(atk or 0), "defense": int(dfs or 0)}
    except Exception:
        return None


def _transform_of(step) -> tuple[str, str]:
    """从「变成鸟兽族·炎属性」里取 (RACE_*, ATTRIBUTE_*)，取不到给空串。"""
    text = getattr(step, "raw", step) or ""
    race = attr = ""
    m = re.search(r"([^。；·\s]{1,4})族", text)
    if m:
        word = m.group(1)
        for k in sorted(RACES, key=len, reverse=True):
            if word.endswith(k):
                race = RACES[k]
                break
    m = re.search(r"([光暗地水炎风神])属性", text)
    if m:
        attr = ATTRS[m.group(1)]
    return race, attr


def _num_of(text: str, default: int = 1) -> int:
    m = re.search(r"(\d+)", text or "")
    return int(m.group(1)) if m else default


def _legacy_opt_check(opt: str) -> str:
    """已专用建模选项的可用性判断；普通动作模板由 _opt_check 统一兜底。"""
    # 显现魔术（13510027/13510028）：选项1 生成衍生物
    _tk = _token_spec_from_text(opt)
    if _tk and "卡组" not in opt and "墓地" not in opt:
        return ("Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and "
                f"Duel.IsPlayerCanSpecialSummonMonster(tp,{_tk['code']},0,TYPES_TOKEN_MONSTER,"
                f"{_tk['attack']},{_tk['defense']},{_tk['level']},{_tk['race']},{_tk['attr']},POS_FACEUP)")
    # 显现魔术：选项2 以衍生物卡名记述 + 属性/种族从卡组特召
    _cl = re.search(r"「([^」]+)」的衍生物名记述的、?(?:\d+)?只?([^，。；]*)特殊召唤", opt)
    if _cl and ("卡组" in opt or "墓地" in opt) and "自己场上有" in opt:
        _cc = _card_code(_cl.group(1))
        if _cc:
            _race, _attr = _transform_of(opt)
            _preds = []
            if _attr:
                _preds.append(f"c:IsAttribute({_attr})")
            if _race:
                _preds.append(f"c:IsRace({_race})")
            _pred = "(" + " or ".join(_preds) + ") and " if _preds else ""
            _filt = (f"function(c) return aux.IsCodeListed(c,{_cc}) and {_pred}"
                     "c:IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEUP) end")
            return ("Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and "
                    f"Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and c:IsCode({_cc}) end,"
                    "tp,LOCATION_ONFIELD,0,1,nil) and "
                    f"Duel.IsExistingMatchingCard({_filt},tp,LOCATION_DECK,0,1,nil,e,tp)")
    # 从卡组把有指定卡名记述的调整效果无效特殊召唤。
    disabled = re.search(r"有「([^」]+)」的卡名记述的1只调整从卡组效果无效特殊召唤", opt)
    if disabled:
        code = _card_code(disabled.group(1))
        if code:
            filt = (f"function(c) return aux.IsCodeListed(c,{code}) and c:IsType(TYPE_TUNER) "
                    "and c:IsCanBeSpecialSummoned(e,0,tp,false,false) end")
            return ("Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and "
                    f"Duel.IsExistingMatchingCard({filt},tp,LOCATION_DECK,0,1,nil)")
    if "同调召唤" in opt:
        race, attr = _transform_of(opt)
        preds = []
        if attr:
            preds.append(f"c:IsAttribute({attr})")
        if race:
            preds.append(f"c:IsRace({race})")
        pred = "(" + " or ".join(preds) + ") and " if preds else ""
        return (f"Duel.IsExistingMatchingCard(function(c) return {pred}c:IsSynchroSummonable(nil) end,"
                "tp,LOCATION_EXTRA,0,1,nil)")
    # 「把手卡1只3星怪兽解放」→ 手卡有该等级怪兽（3.6.29 行为修复：萌情 13500617）
    if "解放" in opt and "手卡" in opt:
        _lv = re.search(r"(\d+)星", opt)
        if _lv:
            return (f"Duel.IsExistingMatchingCard(function(c) return c:IsLevel({_lv.group(1)}) end,"
                    f"tp,LOCATION_HAND,0,1,nil)")
        return "Duel.GetFieldGroupCount(tp,LOCATION_HAND,0)>0"
    # 「把…1只仪式怪兽从卡组加入手卡」→ 卡组有仪式怪兽（13500617）
    if "仪式怪兽" in opt and "卡组" in opt:
        return "Duel.IsExistingMatchingCard(Card.IsType,tp,LOCATION_DECK,0,1,nil,TYPE_RITUAL)"
    # 「对方场上1只怪兽破坏」→ 对方场上有怪兽（13500626）
    if "破坏" in opt and "对方场上" in opt and "怪兽" in opt and "魔法" not in opt and "陷阱" not in opt:
        return "Duel.IsExistingMatchingCard(aux.TRUE,tp,0,LOCATION_MZONE,1,nil)"
    if "抽" in opt:
        return f"Duel.IsPlayerCanDraw(tp,{_num_of(opt, 2)})"
    # 3.6.29：「自己回复N基本分」总能执行
    if re.search(r"回复\s*\d+\s*基本分", opt):
        return "true"
    # 「从卡组把1张「X」卡加入手卡」→ 卡组里有这张卡（「有X卡名记述的卡」是卡名列表语义，不按卡密检索）
    _nm = re.search(r"「([^」]+)」", opt)
    if (_nm and "卡组" in opt and "加入手卡" in opt and "特殊召唤" not in opt
            and not re.search(r"卡名(记述|记载|包含)|记述|记载", opt)):
        _cc = _card_code(_nm.group(1))
        if _cc:
            return f"Duel.IsExistingMatchingCard(Card.IsCode,tp,LOCATION_DECK,0,1,nil,{_cc})"
    # 「这张卡特殊召唤」→ 这张卡当前在手卡/墓地/除外区且能被特殊召唤
    if "这张卡特殊召唤" in opt:
        return "e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false)"
    # 3.6.29：「从卡组把1只X族怪兽送去墓地」→ 卡组里有该种族（风旅相行 600036 等）
    _rm = re.search(r"卡组把1只([^，。；]{1,4}?)族?怪兽送去墓地", opt)
    if _rm:
        _race = RACES.get(_rm.group(1).strip("的"))
        if _race:
            return (f"Duel.IsExistingMatchingCard(function(c) return c:IsRace({_race}) end,"
                    f"tp,LOCATION_DECK,0,1,nil)")
    if "控制权" in opt:
        return ("Duel.IsExistingMatchingCard("
                "Card.IsControlerCanBeChanged,tp,0,LOCATION_MZONE,1,nil)")
    if "确认" in opt and ("卡组" in opt or "回到卡组" in opt):
        return "Duel.GetFieldGroupCount(tp,0,LOCATION_HAND)>0"
    _m = re.search(r"「([^」]+)」", opt)
    if _m and "送" in opt and "墓地" in opt:
        _c = _card_code(_m.group(1))
        if _c:
            if "那个发动时的效果适用" in opt:
                return ("Duel.IsExistingMatchingCard(function(c) return "
                        f"c:IsCode({_c}) and c:IsAbleToGrave() "
                        "and c:CheckActivateEffect(true,true,false)~=nil end,"
                        "tp,LOCATION_DECK,0,1,nil)")
            return f"Duel.IsExistingMatchingCard(Card.IsCode,tp,LOCATION_DECK,0,1,nil,{_c})"
    # 未建模的选项（特殊召唤/超量召唤/加手等）条件未知：返回 false 而不是 true，
    # 避免 target 恒真导致「条件不满足也弹选项」——官方这类选项通常带严格条件，
    # 假发动会让行为比对必然分叉（13500620 案例）。
    return "false"


def _multi_custom_op_body(opt: str) -> str | None:
    """已验证的专用多选操作体；未覆盖时交给普通动作模板。"""
    # 显现魔术（13510027/13510028）：选项1 生成衍生物
    _tk = _token_spec_from_text(opt)
    if _tk and "卡组" not in opt and "墓地" not in opt:
        return ("\t\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<1 or not "
                f"Duel.IsPlayerCanSpecialSummonMonster(tp,{_tk['code']},0,TYPES_TOKEN_MONSTER,"
                f"{_tk['attack']},{_tk['defense']},{_tk['level']},{_tk['race']},{_tk['attr']},POS_FACEUP) then return end\n"
                f"\t\tlocal token=Duel.CreateToken(tp,{_tk['code']})\n"
                "\t\tDuel.SpecialSummon(token,0,tp,tp,false,false,POS_FACEUP)")
    # 显现魔术：选项2 以衍生物卡名记述 + 属性/种族从卡组特召
    _cl = re.search(r"「([^」]+)」的衍生物名记述的、?(?:\d+)?只?([^，。；]*)特殊召唤", opt)
    if _cl and ("卡组" in opt or "墓地" in opt) and "自己场上有" in opt:
        _cc = _card_code(_cl.group(1))
        if _cc:
            _race, _attr = _transform_of(opt)
            _preds = []
            if _attr:
                _preds.append(f"c:IsAttribute({_attr})")
            if _race:
                _preds.append(f"c:IsRace({_race})")
            _pred = "(" + " or ".join(_preds) + ") and " if _preds else ""
            _filt = (f"function(c) return aux.IsCodeListed(c,{_cc}) and {_pred}"
                     "c:IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEUP) end")
            return ("\t\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<1 then return end\n"
                    "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)\n"
                    f"\t\tlocal g=Duel.SelectMatchingCard(tp,{_filt},tp,LOCATION_DECK,0,1,1,nil)\n"
                    "\t\tif #g>0 then Duel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP) end")
    disabled = re.search(r"有「([^」]+)」的卡名记述的1只调整从卡组效果无效特殊召唤", opt)
    if disabled:
        code = _card_code(disabled.group(1))
        if code:
            filt = (f"function(c) return aux.IsCodeListed(c,{code}) and c:IsType(TYPE_TUNER) "
                    "and c:IsCanBeSpecialSummoned(e,0,tp,false,false) end")
            return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)\n"
                    f"\t\tlocal g=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_DECK,0,1,1,nil)\n"
                    "\t\tlocal tc=g:GetFirst()\n"
                    "\t\tlocal check=false\n"
                    "\t\tif tc and Duel.SpecialSummonStep(tc,0,tp,tp,false,false,POS_FACEUP) then\n"
                    "\t\t\tcheck=true\n"
                    "\t\t\tlocal de1=Effect.CreateEffect(e:GetHandler())\n"
                    "\t\t\tde1:SetType(EFFECT_TYPE_SINGLE)\n"
                    "\t\t\tde1:SetCode(EFFECT_DISABLE)\n"
                    "\t\t\tde1:SetReset(RESET_EVENT+RESETS_STANDARD)\n"
                    "\t\t\ttc:RegisterEffect(de1)\n"
                    "\t\t\tlocal de2=de1:Clone()\n"
                    "\t\t\tde2:SetCode(EFFECT_DISABLE_EFFECT)\n"
                    "\t\t\tde2:SetValue(RESET_TURN_SET)\n"
                    "\t\t\ttc:RegisterEffect(de2)\n"
                    "\t\tend\n"
                    "\t\tDuel.SpecialSummonComplete()\n"
                    "\t\tif check then Duel.ShuffleDeck(tp) end")
    if "同调召唤" in opt:
        race, attr = _transform_of(opt)
        preds = []
        if attr:
            preds.append(f"c:IsAttribute({attr})")
        if race:
            preds.append(f"c:IsRace({race})")
        pred = "(" + " or ".join(preds) + ") and " if preds else ""
        filt = f"function(c) return {pred}c:IsSynchroSummonable(nil) end"
        return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)\n"
                f"\t\tlocal g=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_EXTRA,0,1,1,nil)\n"
                "\t\tlocal tc=g:GetFirst()\n"
                "\t\tif tc then Duel.SynchroSummon(tp,tc,nil) end")
    # 「把手卡1只3星怪兽解放，自己抽1张」（13500617）
    if "解放" in opt and "手卡" in opt:
        _lv = re.search(r"(\d+)星", opt)
        _cond = ("function(c) return c:IsLevel(%s) end" % _lv.group(1)) if _lv else "aux.TRUE"
        _draw = f"\n\t\tDuel.Draw(tp,{_num_of(opt, 2)},REASON_EFFECT)" if "抽" in opt else ""
        return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_RELEASE)\n"
                f"\t\tlocal g=Duel.SelectMatchingCard(tp,{_cond},tp,LOCATION_HAND,0,1,1,nil)\n"
                "\t\tif #g>0 then Duel.Release(g,REASON_EFFECT) end" + _draw)
    # 「把有…卡名记述的1只仪式怪兽从卡组加入手卡」（13500617）
    if "仪式怪兽" in opt and "卡组" in opt:
        return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)\n"
                "\t\tlocal g=Duel.SelectMatchingCard(tp,function(c) return c:IsType(TYPE_RITUAL) end,"
                "tp,LOCATION_DECK,0,1,1,nil)\n"
                "\t\tif #g>0 then Duel.SendtoHand(g,nil,REASON_EFFECT) Duel.ConfirmCards(1-tp,g) end")
    # 「对方场上1只怪兽破坏」（13500626）
    if "破坏" in opt and "对方场上" in opt and "怪兽" in opt and "魔法" not in opt and "陷阱" not in opt:
        return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DESTROY)\n"
                "\t\tlocal g=Duel.SelectMatchingCard(tp,aux.TRUE,tp,0,LOCATION_MZONE,1,1,nil)\n"
                "\t\tif #g>0 then\n\t\t\tDuel.HintSelection(g)\n\t\t\tDuel.Destroy(g,REASON_EFFECT)\n\t\tend")
    if "抽" in opt and "解放" not in opt:
        return f"\t\tDuel.Draw(tp,{_num_of(opt, 2)},REASON_EFFECT)"
    if "控制权" in opt:
        return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_CONTROL)\n"
                "\t\tlocal g=Duel.SelectMatchingCard(tp,Card.IsControlerCanBeChanged,tp,0,LOCATION_MZONE,1,1,nil)\n"
                "\t\tif #g>0 then Duel.GetControl(g,tp,PHASE_END,1) end")
    if "确认" in opt and ("卡组" in opt or "回到卡组" in opt):
        return ("\t\tDuel.ConfirmCards(tp,Duel.GetFieldGroup(1-tp,LOCATION_HAND,0))\n"
                "\t\tDuel.Hint(HINT_SELECTMSG,1-tp,HINTMSG_TODECK)\n"
                "\t\tlocal g=Duel.SelectMatchingCard(1-tp,aux.TRUE,1-tp,0,LOCATION_HAND,1,1,nil)\n"
                "\t\tif #g>0 then Duel.SendtoDeck(g,nil,SEQ_DECKSHUFFLE,REASON_EFFECT) end")
    # 3.6.29：「自己回复2000基本分」→ Duel.Recover（语料里选项高频写法）
    _rec = re.search(r"回复\s*(\d+)\s*基本分", opt)
    if _rec:
        return f"\t\tDuel.Recover(tp,{_rec.group(1)},REASON_EFFECT)"
    # 「从卡组把1张「X」卡加入手卡」→ 按卡名检索加手（与「送去墓地」分支区分：加手 vs 送墓）
    _m = re.search(r"「([^」]+)」", opt)
    if (_m and "卡组" in opt and "加入手卡" in opt and "特殊召唤" not in opt
            and not re.search(r"卡名(记述|记载|包含)|记述|记载", opt)):
        _c = _card_code(_m.group(1))
        if _c:
            return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)\n"
                    f"\t\tlocal g=Duel.SelectMatchingCard(tp,Card.IsCode,tp,LOCATION_DECK,0,1,1,nil,{_c})\n"
                    "\t\tif #g>0 then Duel.SendtoHand(g,nil,REASON_EFFECT) Duel.ConfirmCards(1-tp,g) end")
    # 「这张卡特殊召唤」（回收/自我特殊召唤型选项）
    if "这张卡特殊召唤" in opt:
        return ("\t\tif c:IsCanBeSpecialSummoned(e,0,tp,false,false) then\n"
                "\t\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)\n\t\tend")
    # 「从卡组把1只X族怪兽送去墓地。那之后，可以从手卡把1只Y族怪兽召唤」（600036 风旅相行）
    _dg = re.search(r"卡组把1只([^，。；]{1,4}?)族?怪兽送去墓地", opt)
    if _dg:
        _race = RACES.get(_dg.group(1).strip("的"))
        if _race:
            _sum = ""
            _sm = re.search(r"可以从手卡把1只([^，。；]{1,4}?)族?怪兽召唤", opt)
            if _sm and RACES.get(_sm.group(1).strip("的")):
                _sr = RACES[_sm.group(1).strip("的")]
                _sum = ("\n\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SUMMON)\n"
                        "\t\tlocal hg=Duel.SelectMatchingCard(tp,function(c) return c:IsRace("
                        f"{_sr}) end,tp,LOCATION_HAND,0,1,1,nil)\n"
                        "\t\tif #hg>0 then Duel.Summon(hg:GetFirst(),false,nil) end")
            return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)\n"
                    f"\t\tlocal g=Duel.SelectMatchingCard(tp,function(c) return c:IsRace({_race}) end,"
                    "tp,LOCATION_DECK,0,1,1,nil)\n"
                    "\t\tif #g>0 then Duel.SendtoGrave(g,REASON_EFFECT) Duel.ShuffleDeck(tp) end" + _sum)
    _m = re.search(r"「([^」]+)」", opt)
    if _m and "送" in opt and "墓地" in opt:
        _c = _card_code(_m.group(1))
        if _c:
            _apply = "那个发动时的效果适用" in opt
            _filter = (f"function(c) return c:IsCode({_c}) and c:IsAbleToGrave() "
                       "and c:CheckActivateEffect(true,true,false)~=nil end" if _apply
                       else "Card.IsCode")
            _tail = f",{_c}" if not _apply else ""
            _activate = ("\n\t\t\tlocal te=tc:CheckActivateEffect(true,true,true)\n"
                         "\t\t\tlocal tg=te:GetTarget()\n"
                         "\t\t\tlocal op=te:GetOperation()\n"
                         "\t\t\tif tg then tg(e,tp,eg,ep,ev,re,r,rp,1) end\n"
                         "\t\t\tif op then op(e,tp,eg,ep,ev,re,r,rp) end" if _apply else "")
            return ("\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)\n"
                    f"\t\tlocal g=Duel.SelectMatchingCard(tp,{_filter},tp,LOCATION_DECK,0,1,1,nil{_tail})\n"
                    "\t\tlocal tc=g:GetFirst()\n"
                    "\t\tif tc and Duel.SendtoGrave(tc,REASON_EFFECT)~=0 then\n"
                    "\t\t\tDuel.ShuffleDeck(tp)" + _activate + "\n\t\tend")
    return None


# 普通多选只复用语义完整的直接动作；复杂持续状态、动态引用和取对象仍走独立规则。
_MULTI_GENERIC_ACTIONS = {
    "破坏", "抽卡", "加入手卡", "除外", "送去墓地", "回到墓地", "盖放", "放置", "解放",
    "回到手卡", "回到卡组", "自我特殊召唤", "特殊召唤", "召唤", "丢弃", "回复",
    "伤害", "表示形式", "等级上升", "攻击力", "守备力",
}
_MULTI_GENERIC_EXCLUDE_RE = re.compile(
    r"直到|回合|阶段|场合|得到|处理重复|随机|双方|各自|那个|那些|那只|那张|"
    r"不能|不会|不受|无效|作为代替|衍生物|灵摆|无视召唤条件|才能发动|"
    r"数量|种类|最多|合计|原本|全部|所有|每次|宣言|投掷|骰子|硬币|指示物|场地区域"
)


def _multi_generic_steps(opt: str) -> list[Step]:
    """把无取对象的普通选项转换为与普通效果一致的 Step，不猜测未建模语义。"""
    if _MULTI_GENERIC_EXCLUDE_RE.search(opt):
        return []
    try:
        parsed = parse(opt)
    except Exception:
        return []
    steps = [Step(**raw) for effect in parsed for raw in effect["steps"]]
    if not steps:
        return []
    if any(not st.actions or st.actions[0] not in _MULTI_GENERIC_ACTIONS for st in steps):
        return []
    if any(_target_of(st, opt, opt) for st in steps):
        return []
    return steps


def _multi_filter(st: Step) -> str:
    body = _filter_of(st, st.actions[0])
    return f"function(c) return {body} end" if body else "aux.TRUE"


def _multi_line_values(st: Step, filter_expr: str) -> dict:
    tp, loc = _loc(st)
    sloc, oloc = (loc, "0") if tp == "tp" else ("0", loc)
    # 「选场上1张卡送去墓地」的“墓地”是目的地，不能把来源误判成墓地。
    # 未写自己／对方的“场上”是双方场上；明确控制者时只选对应一侧。
    if ("场上" in (st.raw or "") and st.actions and st.actions[0] not in ("放置", "盖放")
            and "LOCATION_ONFIELD" not in sloc + oloc):
        loc = "LOCATION_ONFIELD"
        if "对方场上" in st.raw and "自己场上" not in st.raw:
            tp, sloc, oloc = "0", "0", loc
        elif "自己场上" in st.raw:
            tp, sloc, oloc = "tp", loc, "0"
        else:
            tp, sloc, oloc = "tp", loc, loc
    return {
        "tp": tp, "loc": loc, "sloc": sloc, "oloc": oloc, "n": str(st.count or 1),
        "amount": _amount_of(st), "f": filter_expr,
        "f_call": f"{filter_expr}(c)" if filter_expr != "aux.TRUE" else "true",
        "pos": _pos_of(st), "race": _transform_of(st)[0] or "RACE_ALL",
        "attr": _transform_of(st)[1] or "ATTRIBUTE_ALL",
    }


def _multi_generic_check(opt: str) -> str | None:
    steps = _multi_generic_steps(opt)
    if not steps:
        return None
    checks = []
    required = any(not st.optional for st in steps)
    for st in steps:
        if st.optional and required:
            continue
        raw = st.raw or ""
        if "卡组上面" in raw and st.actions[0] == "送去墓地":
            checks.append(f"Duel.IsPlayerCanDiscardDeck(tp,{_num_of(raw, 3)})")
            continue
        _, check, _, _ = ACTIONS[st.actions[0]]
        if st.actions[0] == "放置":
            vals = _multi_line_values(st, _multi_filter(st))
            if "表侧表示放置" in (st.raw or ""):
                checks.append("Duel.GetLocationCount(tp,LOCATION_SZONE)>0")
            checks.append("Duel.IsExistingMatchingCard({f},tp,{sloc},0,{n},nil,e,tp)".format(**vals))
        elif check:
            checks.append(check.format(**_multi_line_values(st, _multi_filter(st))))
    return " and ".join(checks) if checks else None


def _multi_summon_pos(st: Step) -> str:
    if "里侧" in (st.raw or ""):
        return "POS_FACEDOWN_DEFENSE"
    return "POS_FACEUP_DEFENSE" if "守备" in (st.raw or "") else "POS_FACEUP_ATTACK"


def _multi_generic_op_body(opt: str) -> str | None:
    steps = _multi_generic_steps(opt)
    if not steps:
        return None
    lines: list[str] = []
    for index, st in enumerate(steps):
        _, _, _, body = ACTIONS[st.actions[0]]
        tp, loc = _loc(st)
        values = _multi_line_values(st, _multi_filter(st))
        raw = st.raw or ""
        current = list(body)
        if "卡组上面" in raw and st.actions[0] == "送去墓地":
            current = [f"Duel.DiscardDeck(tp,{_num_of(raw, 3)},REASON_EFFECT)"]
        elif st.actions[0] == "加入手卡" and "墓地" in raw and "卡组" not in raw:
            current = [
                "Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "local g=Duel.SelectMatchingCard(tp,{f},tp,{sloc},{oloc},{n},{n},nil,e,tp)",
                "if #g>0 and Duel.SendtoHand(g,nil,REASON_EFFECT)~=0 then",
                "\tDuel.ConfirmCards(1-tp,g)",
                "\tDuel.ShuffleDeck(tp)",
                "end",
            ]
        elif (st.actions[0] == "加入手卡" and "LOCATION_DECK" not in loc
              and not re.search(r"(?:墓地[·・]除外|除外[·・]墓地)", st.raw or "")):
            current = [line for line in current if "ConfirmCards" not in line]
        if st.actions[0] == "破坏" and "对方场上" in raw:
            expanded = []
            for line in current:
                expanded.append(line)
                if line.strip().startswith("if #g>0 then"):
                    expanded.append("\tDuel.HintSelection(g)")
            current = expanded
        if st.actions[0] in ("特殊召唤", "自我特殊召唤"):
            current = [line.replace("POS_FACEUP)", _multi_summon_pos(st) + ")") for line in current]
        if st.actions[0] == "放置":
            destination = "LOCATION_FZONE" if "场地区域" in raw else "LOCATION_SZONE"
            current = [line.replace("LOCATION_MZONE,POS_FACEUP",
                                    destination + ",POS_FACEUP") for line in current]
            if "卡组" in (st.raw or ""):
                expanded: list[str] = []
                for line in current:
                    expanded.append(line)
                    if "MoveToField" in line:
                        expanded.append("\tDuel.ShuffleDeck(tp)")
                current = expanded
        if st.actions[0] == "解放" and "卡组" in (st.raw or ""):
            expanded = []
            for line in current:
                expanded.append(line)
                if "Release" in line:
                    expanded.append("\tDuel.ShuffleDeck(tp)")
            current = expanded
        if (st.actions[0] == "召唤" and index
                and steps[index - 1].actions[0] == "加入手卡"
                and "卡组" in (steps[index - 1].raw or "")):
            current.insert(0, "Duel.ShuffleHand(tp)")
        if index:
            lines.append("\t\tDuel.BreakEffect()")
        if st.optional:
            lines.append("\t\tif " + (f"{st.condition} and " if st.condition else "")
                         + "Duel.SelectYesNo(tp,aux.Stringid(id,0)) then")
            indent = "\t\t\t"
        else:
            indent = "\t\t"
        lines.extend(indent + _chooser_line(line, _opp_chooses(st)).format(**values)
                     for line in current)
        if st.optional:
            lines.append("\t\tend")
    return "\n".join(lines)


def _multi_categories(opts: list[str]) -> str | None:
    """多选项效果的 CATEGORY 并集（保持选项出现顺序）。"""
    cats: list[str] = []

    def add(cat: str):
        for part in cat.split("+"):
            if part and part != "CATEGORY_NONE" and part not in cats:
                cats.append(part)

    for opt in opts:
        try:
            parsed = parse(opt)
        except Exception:
            parsed = []
        for eff in parsed:
            for raw in eff.get("steps", []):
                step_raw = raw.get("raw") or ""
                for act in raw.get("actions", []):
                    if act == "无效" and "效果无效特殊召唤" in step_raw:
                        continue
                    if act == "加入手卡" and "墓地" in step_raw and "卡组" not in step_raw:
                        add("CATEGORY_TOHAND")
                        add("CATEGORY_GRAVE_ACTION")
                    elif act == "送去墓地" and "卡组上面" in step_raw:
                        add("CATEGORY_DECKDES")
                    elif act in ACTIONS and ACTIONS[act][0]:
                        add(ACTIONS[act][0])
                        if act == "特殊召唤" and "卡组" in step_raw:
                            add("CATEGORY_DECKDES")
        if "抽" in opt:
            add("CATEGORY_DRAW")
    return "+".join(cats) if cats else None


def _opt_check(opt: str) -> str:
    """专用选项保持原检查；其余选项与普通操作体共用同一解析结果。"""
    if _multi_custom_op_body(opt) is not None:
        return _legacy_opt_check(opt)
    return _multi_generic_check(opt) or "false"


def _multi_op_body(opt: str) -> str:
    custom = _multi_custom_op_body(opt)
    if custom is not None:
        return custom
    return _multi_generic_op_body(opt) or "\t\t-- 选项效果暂未建模"


def _count_limit_arg(eff: Effect, index: int, oath: bool = False) -> str:
    """生成次数代码；「各一次」按效果序号独立，「任意一个」继续共享。"""
    if eff.limit == "own":
        return "1"
    if eff.limit == "name_oath":
        return "id+EFFECT_COUNT_CODE_OATH"
    if eff.limit == "name_each":
        return "id" if index == 1 else f"id+{index - 1}"
    return "id+EFFECT_COUNT_CODE_OATH" if oath else "id"


def _token_boost_reset(st: Step, eff: Effect | None, query: str) -> str | None:
    """「自己场上的『…衍生物』的攻击力/守备力上升N」：对己方场上全部该衍生物生效。

    官方写法是 GetMatchingGroup 遍历注册、不弹选卡，也不把「场上存在该衍生物」
    当作发动条件。返回 SetReset 的码串；不是这种步骤时返回 None。
    """
    if not st.actions or st.actions[0] not in ("攻击力", "守备力"):
        return None
    raw = st.raw or ""
    if ("自己场上" not in raw or "对方" in raw or "选" in raw
            or "衍生物" not in raw or not re.search(r"上升|下降|降低", raw)):
        return None
    reset = "RESET_EVENT+RESETS_STANDARD"
    ctx = ((eff.src_text if eff is not None else "") or "") + " " + raw
    if query:
        pos = query.find(raw)
        if pos >= 0:
            ctx += " " + query[max(0, pos - 30):pos + len(raw)]
    if "这个回合" in ctx or "直到回合结束" in ctx:
        reset += "+RESET_PHASE+PHASE_END"
    return reset


def _token_boost_body(st: Step, reset: str) -> list[str]:
    """全量衍生物增益的 operation 体（模板行，交给后续统一 format）。"""
    codes = []
    if "攻击力" in st.actions:
        codes.append("EFFECT_UPDATE_ATTACK")
    if "守备力" in st.actions:
        codes.append("EFFECT_UPDATE_DEFENSE")
    if not codes:
        codes = ["EFFECT_UPDATE_ATTACK" if st.actions[0] == "攻击力" else "EFFECT_UPDATE_DEFENSE"]
    lines = [
        "local g=Duel.GetMatchingGroup({f},tp,{sloc},{oloc},nil,e,tp)",
        "for tc in aux.Next(g) do",
    ]
    for idx, code in enumerate(codes, start=1):
        var = f"e{idx}"
        lines += [
            f"\tlocal {var}=Effect.CreateEffect(e:GetHandler())",
            f"\t{var}:SetType(EFFECT_TYPE_SINGLE)",
            f"\t{var}:SetCode({code})",
            f"\t{var}:SetValue({{amount}})",
            f"\t{var}:SetReset({reset})",
            f"\ttc:RegisterEffect({var})",
        ]
    lines.append("end")
    return lines


def _token_absence_guard(eff, st, spec: dict) -> str | None:
    """「自己场上没有「X」存在的场合」是结算内的分条件，不是发动条件。

    官方（86868607 等）在处理时才检查场上没有指定衍生物才特殊召唤，
    已有该衍生物时同一次结算里只是跳过特召、仍执行后续回复等步骤。
    返回 if 条件表达式；不适用时返回 None。
    """
    token_name = spec.get("name")
    if not token_name:
        return None
    ctx = ((eff.timing or "") + " " + (eff.src_text or "") + " " + (st.raw or ""))
    if not re.search(r"自己场上(?:没有|不存在)[「『“]" + re.escape(token_name)
                     + r"[」』”](?:怪兽|卡)?存在的场合", ctx):
        return None
    return (f"not Duel.IsExistingMatchingCard(function(c) return c:IsCode({spec['code']}) "
            f"and c:IsFaceup() end,tp,LOCATION_MZONE,0,1,nil)")


def _wrap_token_guard(lines: list[str], guard: str | None) -> list[str]:
    if not guard:
        return lines
    return ["\tif " + guard + " then"] + ["\t" + line for line in lines] + ["\tend"]


def _token_tweak_lines(query: str, spec: dict) -> list[str]:
    """「选自己场上1只「X」，这个回合，那只怪兽…」的后续增益（86868609/10 等）。"""
    if not query or "选自己场上" not in query or "那只怪兽" not in query:
        return []
    grants = []
    if re.search(r"各作一次攻击", query):
        grants.append("EFFECT_ATTACK_ALL")
    if re.search(r"向守备表示怪兽攻击的场合", query) and "战斗伤害" in query:
        grants.append("EFFECT_PIERCE")
    protected = bool(re.search(r"不能把那只怪兽(?:作为|当作)效果的对象", query))
    if protected:
        grants.append("EFFECT_CANNOT_BE_EFFECT_TARGET")
    if not grants:
        return []
    lines = [
        f"\tlocal tkf=function(c) return c:IsCode({spec['code']}) and c:IsFaceup() end",
        "\tlocal tkg=Duel.GetMatchingGroup(tkf,tp,LOCATION_MZONE,0,nil)",
        "\tif #tkg>0 then",
        "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_FACEUP)",
        "\t\tlocal tks=tkg:Select(tp,1,1,nil):GetFirst()",
    ]
    if protected:
        lines += [
            "\t\tif tks and tks:GetFlagEffect(id)==0 then",
            "\t\t\ttks:RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,0,1)",
        ]
    else:
        lines += ["\t\tif tks then"]
    pad = "\t\t\t"
    for idx, code in enumerate(grants, start=2):
        lines += [
            f"{pad}local e{idx}=Effect.CreateEffect(e:GetHandler())",
            f"{pad}e{idx}:SetType(EFFECT_TYPE_SINGLE)",
            f"{pad}e{idx}:SetCode({code})",
        ]
        if code == "EFFECT_ATTACK_ALL":
            lines.append(f"{pad}e{idx}:SetValue(1)")
        elif code == "EFFECT_CANNOT_BE_EFFECT_TARGET":
            lines += [
                f"{pad}e{idx}:SetProperty(EFFECT_FLAG_SINGLE_RANGE)",
                f"{pad}e{idx}:SetRange(LOCATION_MZONE)",
                f"{pad}e{idx}:SetValue(aux.tgoval)",
            ]
        lines += [
            f"{pad}e{idx}:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
            f"{pad}tks:RegisterEffect(e{idx})",
        ]
    lines += ["\t\tend", "\tend"]
    return lines


def _equip_self_step(step) -> bool:
    """「把这张卡装备」：把这张卡自身装备给本效果前面特殊召唤/选择的怪兽。"""
    raw = (getattr(step, "raw", "") or "").strip()
    return bool(step.actions and step.actions[0] == "装备"
                and re.search(r"把这张卡(?:当作装备卡)?装备$", raw))


def _equip_lost_trigger(eff) -> bool:
    """「装备怪兽被解放让这张卡被送去墓地的场合」：装备卡失去对象进墓的触发效果。"""
    text = (eff.timing or "") + (eff.src_text or "")
    return ("装备怪兽" in text and "被解放" in text
            and re.search(r"这张卡被送去墓地", text) is not None)


_ACT_NEGATE_RE = re.compile(
    r"^[。，]?(?:使|令)(?P<t>[^。；，]{1,20}?)的发动无效"
    r"|对方发动(?P<t2>[^。；，]{1,20}?)时[。]?才能发动[。，]?那张卡的发动(?:和效果)?无效")


def _activation_negate_spec(text: str) -> dict | None:
    """「使X卡的发动无效并破坏」「对方发动X卡时才能发动，那张卡的发动和效果无效」
    → 陷阱/魔法发动效果（EFFECT_TYPE_ACTIVATE + EVENT_CHAINING + 发动无效）。"""
    t = re.sub(r"\s+", "", text or "")
    if "●" in t:
        return None
    m = _ACT_NEGATE_RE.search(t)
    if not m:
        return None
    ctype = (m.group("t") or m.group("t2") or "").strip()
    conds = []
    if "对方发动" in t:
        conds.append("rp==1-tp")
    conds.append("re:IsHasType(EFFECT_TYPE_ACTIVATE)")
    if "永续陷阱卡" in ctype:
        conds.append("re:GetActiveType()==TYPE_TRAP+TYPE_CONTINUOUS")
    elif "永续魔法卡" in ctype:
        conds.append("re:GetActiveType()==TYPE_SPELL+TYPE_CONTINUOUS")
    elif "装备" in ctype:
        conds.append("re:IsActiveType(TYPE_EQUIP)")
    elif "场地魔法卡" in ctype:
        conds.append("re:GetActiveType()==TYPE_FIELD")
    elif "魔法卡" in ctype and "陷阱卡" in ctype:
        conds.append("(re:IsActiveType(TYPE_SPELL) or re:IsActiveType(TYPE_TRAP))")
    elif "魔法卡" in ctype:
        conds.append("re:IsActiveType(TYPE_SPELL)")
    elif "陷阱卡" in ctype:
        conds.append("re:IsActiveType(TYPE_TRAP)")
    else:
        return None
    conds.append("Duel.IsChainNegatable(ev)")
    return {"conditions": conds, "destroy": "破坏" in t}


_ZONE_SAFE_ACTIONS = {"抽卡", "加入手卡", "特殊召唤", "盖放", "回到手卡", "回到卡组",
                      "回到墓地", "破坏", "送去墓地", "回复", "守备力", "攻击力"}


def _zone_steps_reliable(eff) -> bool:
    """无时点的「把墓地的这张卡除外」段能否安全拆成独立墓地效果。

    11600114 的 ②（超量素材/对方选择）、16324120 的 ②（被拆成「除外」+「回到墓地」
    两段）解析不可靠：拆开后生成过宽的墓地效果，实测会让原本一致的这两张出现分歧；
    只在动作都是简单可靠类型时才拆。16324110（抽卡）等仍可拆。
    """
    if not eff.steps:
        return False
    for st in eff.steps:
        if not st.actions or any(a not in _ZONE_SAFE_ACTIONS for a in st.actions):
            return False
        raw = st.raw or ""
        if re.search(r"对方选择|重超量召唤|观看对方卡组", raw):
            return False
    return True


def _spell_zone_trigger(eff) -> str | None:
    """魔陷自身在墓地／除外状态发动的效果：返回发动区域，否则 None。

    官方脚本里「②：这张卡在墓地存在的场合…」（起动）、「②：这张卡被效果送去墓地的
    场合…」（触发）、「②：这张卡为让效果发动而被除外的场合…」（触发）都是独立效果，
    不能并进这张卡发动时的效果里。这里只认带触发／快速时点的段，避免把被解析器
    拆成多段的同一效果误拆。
    """
    timing = eff.timing or ""
    cost = eff.cost[0] if eff.cost else ""
    # 以「把墓地的这张卡除外」为代价的效果一定是墓地发动的独立效果
    # （16324110、11600114 等；官方是 IGNITION 或 TRIGGER），不能并进卡发动时的效果。
    if "墓地的这张卡除外" in cost or "墓地的这张卡除外" in timing:
        if not timing and not _zone_steps_reliable(eff):
            return None
        return "LOCATION_GRAVE"
    # 「②：让自己墓地这张卡回到卡组才能发动」：自身回卡组为代价，墓地发动的独立效果。
    # 无时点的代价段也被解析成独立效果（无 steps），同样要拆出来避免并进 ①。
    if ("让自己墓地这张卡回到卡组" in cost or "让自己墓地这张卡回到卡组" in timing
            or "让自己墓地这张卡回到卡组" in (eff.src_text or "")
            or "把自己的墓地这张卡回到卡组" in (eff.src_text or "")):
        return "LOCATION_GRAVE"
    if not timing:
        return None
    # 「②：这张卡在墓地存在的场合，以…为对象才能发动」：文本条件不是时点，
    # 解析后的 timing 会原样带着「这张卡在墓地存在的场合」；只有带取对象声明的段
    # 才是可独立渲染的墓地起动效果，其余（时点未拆全的段）保持原合并逻辑以免退化。
    gz_target = ("这张卡在墓地存在的场合" in timing
                 and re.search(r"以[^。；\n]{0,60}?为对象", eff.src_text or "") is not None)
    etype, _, _, _ = _timing(timing)
    if "TRIGGER" not in etype and "QUICK" not in etype and not gz_target:
        return None
    text = timing + "|" + cost + "|" + (eff.src_text or "")
    if "这张卡" not in text:
        return None
    if gz_target:
        return "LOCATION_GRAVE"
    if re.search(r"这张卡[^。；，]{0,16}?(?:被|为让)[^。；，]{0,20}?除外", timing):
        return "LOCATION_REMOVED"
    if "手卡" in cost and "墓地" in cost:
        return "LOCATION_HAND+LOCATION_GRAVE"
    # 只认「这张卡被（效果）破坏的场合」这类场上触发进墓后的独立效果；
    # 「这张卡被效果送去墓地的场合」不拆：会把本身解析不完整的效果1暴露成误发动
    # （实测 30553011 拆开后 tg 条件放宽导致新增连锁分歧）。
    if ("墓地的这张卡" in text or "这张卡在墓地" in text
            or re.search(r"这张卡被[^。；，]{0,16}?破坏", timing)):
        return "LOCATION_GRAVE"
    return None


def render(effects: list[Effect], name: str, query: str, kind: str,
           reuse: bool = False, gen=None, allow_stub: bool = True,
           header_gen=None, overrides: dict | None = None,
           debug: list | None = None) -> str:
    head = ["--[[", f"DIY 卡：{_one_line(name)}", f"来源描述：{_one_line(query)}",
            "由 luaforge 生成：时点/动作/流程取自 2,999 份真实脚本的统计", "--]]",
            "local s,id=GetID()", "function s.initial_effect(c)"]
    aux_codes = _query_aux_codes(query)
    if aux_codes:
        head.append("\tif aux.AddCodeList then aux.AddCodeList(c," + ",".join(map(str, aux_codes)) + ") end")
    # 场上唯一是独立规则，和这张卡是否有其他发动／持续效果无关。
    unique_code = _unique_on_field_of(query, name) if kind in ("spell", "trap") else None
    if unique_code:
        head.append(f"\tc:SetUniqueOnField(1,0,{unique_code})")
    # 3.6.3 保留 3.6.2 的「魔陷多段合并」：584 张魔陷样本实测，合并后块数一致率 44.3%，
    # 不合并 39.7%（官方 44% 是 1 块、56% 是 2–4 块；但我们的「块」是发动效果块，官方多块里
    # 常混着 EQUIP_LIMIT/CONTINUOUS 等非发动效果，逐段注册反而多算）。合并更接近 520 卡口径。
    zone_split = (kind in ("spell", "trap")
                  and any(_spell_zone_trigger(e) for e in effects))
    if (kind in ("spell", "trap") and len(effects) > 1
            and all(not e.procedure and not e.change_code and not e.resist
                    and not e.target_resist and e.steps for e in effects)):
        base = effects[0]
        merged_rest = []
        for e in effects[1:]:
            if _equip_lost_trigger(e):
                # 装备怪兽被解放让这张卡被送去墓地：依赖装备状态的独立触发效果，
                # 不能并进这张魔法·陷阱发动时的效果。
                merged_rest.append(e)
                continue
            if _spell_zone_trigger(e):
                # 这张卡在墓地／除外状态发动的效果是独立效果，不能并进发动效果。
                merged_rest.append(e)
                continue
            if _own_summon_condition(e.timing or ""):
                # 「自己把本家怪兽召唤·特殊召唤成功」是独立的触发效果。
                merged_rest.append(e)
                continue
            for _st in e.steps:
                _st.merge_timing = e.timing or ""
            base.steps.extend(e.steps)
            if e.cost:
                base.cost = base.cost or e.cost
        effects = [base] + merged_rest
    funcs: list[str] = []
    idx = 0
    _skip_rest = False
    for eff in effects:
        if _skip_rest:
            break
        _gongbu = (kind == "effect"
                   and "把手卡的这张卡以外的1张「相剑」卡或1只幻龙族怪兽除外才能发动" in (query or "")
                   and "相剑衍生物" in (query or "")
                   and "进行1只幻龙族同调怪兽的同调召唤" in (query or ""))
        if _gongbu:
            head[:] = [h for h in head if "aux.AddCodeList" not in h]
            head.extend([
                "\t-- 效果1：对方主要阶段，除外手卡代价从手卡特召自身并可选特召相剑衍生物",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetDescription(aux.Stringid(id,0))",
                "\te1:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_TOKEN)",
                "\te1:SetType(EFFECT_TYPE_QUICK_O)",
                "\te1:SetCode(EVENT_FREE_CHAIN)",
                "\te1:SetRange(LOCATION_HAND)",
                "\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)",
                "\te1:SetCountLimit(1,id)",
                "\te1:SetCondition(s.con1)",
                "\te1:SetCost(s.cost1)",
                "\te1:SetTarget(s.tg1)",
                "\te1:SetOperation(s.op1)",
                "\tc:RegisterEffect(e1)",
                "\t-- 效果2：对方特殊召唤怪兽时进行幻龙族同调召唤",
                "\tlocal e2=Effect.CreateEffect(c)",
                "\te2:SetDescription(aux.Stringid(id,1))",
                "\te2:SetCategory(CATEGORY_SPECIAL_SUMMON)",
                "\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)",
                "\te2:SetProperty(EFFECT_FLAG_DELAY)",
                "\te2:SetCode(EVENT_SPSUMMON_SUCCESS)",
                "\te2:SetRange(LOCATION_MZONE)",
                "\te2:SetCountLimit(1,id+1)",
                "\te2:SetCondition(s.con2)",
                "\te2:SetTarget(s.tg2)",
                "\te2:SetOperation(s.op2)",
                "\tc:RegisterEffect(e2)",
                "\t-- 效果3：作为同调素材送去墓地时进行幻龙族同调召唤",
                "\tlocal e3=Effect.CreateEffect(c)",
                "\te3:SetDescription(aux.Stringid(id,1))",
                "\te3:SetCategory(CATEGORY_SPECIAL_SUMMON)",
                "\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)",
                "\te3:SetProperty(EFFECT_FLAG_DELAY)",
                "\te3:SetCode(EVENT_BE_MATERIAL)",
                "\te3:SetCountLimit(1,id+1)",
                "\te3:SetCondition(s.con3)",
                "\te3:SetTarget(s.tg2)",
                "\te3:SetOperation(s.op2)",
                "\tc:RegisterEffect(e3)",
            ])
            funcs.extend([
                "function s.con1(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.IsMainPhase() and Duel.IsTurnPlayer(1-tp)",
                "end",
                "function s.costfilter(c)",
                "\treturn (c:IsSetCard(0x16b) or (c:IsRace(RACE_WYRM) and c:IsType(TYPE_MONSTER))) and c:IsAbleToRemoveAsCost()",
                "end",
                "function s.cost1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.costfilter,tp,LOCATION_HAND,0,1,e:GetHandler()) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.costfilter,tp,LOCATION_HAND,0,1,1,e:GetHandler())",
                "\tDuel.Remove(g,POS_FACEUP,REASON_COST)",
                "end",
                "function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and c:IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOKEN,nil,1,0,0)",
                "end",
                "function s.op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetTarget(s.splimit)",
                "\te1:SetReset(RESET_PHASE+PHASE_END,2)",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tif not c:IsRelateToEffect(e) then return end",
                "\tif Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)==0 then return end",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tif not Duel.IsPlayerCanSpecialSummonMonster(tp,20001444,0x16b,TYPES_TOKEN_MONSTER+TYPE_TUNER,0,0,4,RACE_WYRM,ATTRIBUTE_WATER) then return end",
                "\tif not Duel.SelectYesNo(tp,aux.Stringid(id,2)) then return end",
                "\tDuel.BreakEffect()",
                "\tlocal token=Duel.CreateToken(tp,20001444)",
                "\tDuel.SpecialSummon(token,0,tp,tp,false,false,POS_FACEUP)",
                "end",
                "function s.splimit(e,c)",
                "\treturn not c:IsRace(RACE_WYRM) and c:IsLocation(LOCATION_EXTRA)",
                "end",
                "function s.con2(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(Card.IsSummonPlayer,1,nil,1-tp)",
                "end",
                "function s.synfilter(c)",
                "\treturn c:IsRace(RACE_WYRM) and c:IsSynchroSummonable(nil)",
                "end",
                "function s.tg2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.synfilter,tp,LOCATION_EXTRA,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_EXTRA)",
                "end",
                "function s.op2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.GetMatchingGroup(s.synfilter,tp,LOCATION_EXTRA,0,nil)",
                "\tif g:GetCount()==0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal sc=g:Select(tp,1,1,nil):GetFirst()",
                "\tif sc then Duel.SynchroSummon(tp,sc,nil) end",
                "end",
                "function s.con3(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():IsLocation(LOCATION_GRAVE) and r==REASON_SYNCHRO",
                "end",
            ])
            idx += 3
            _skip_rest = True
            continue
        _dragon_wish = (kind == "spell"
                        and "从额外卡组把1只龙族同调·超量·连接怪兽送去墓地" in (query or "")
                        and "风属性：自己抽1张" in (query or "")
                        and "暗属性：以对方场上1张盖放的卡为对象" in (query or ""))
        if _dragon_wish:
            head[:] = [h for h in head if "aux.AddCodeList" not in h]
            head.extend([
                "\t-- 效果1：额外卡组龙族同调·超量·连接送墓，按原属性选1项适用并限制龙族以外特召",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetCategory(CATEGORY_TOGRAVE)",
                "\te1:SetType(EFFECT_TYPE_ACTIVATE)",
                "\te1:SetCode(EVENT_FREE_CHAIN)",
                "\te1:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)",
                "\te1:SetTarget(s.tg1)",
                "\te1:SetOperation(s.op1)",
                "\tc:RegisterEffect(e1)",
            ])
            funcs.extend([
                "function s.tgfilter(c)",
                "\treturn c:IsAbleToGrave() and c:IsRace(RACE_DRAGON) and c:IsType(TYPE_SYNCHRO+TYPE_XYZ+TYPE_LINK)",
                "end",
                "function s.thfilter(c)",
                "\treturn c:IsRace(RACE_DRAGON) and c:IsAbleToHand()",
                "end",
                "function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.tgfilter,tp,LOCATION_EXTRA,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,tp,LOCATION_EXTRA)",
                "end",
                "function s.op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.tgfilter,tp,LOCATION_EXTRA,0,1,1,nil)",
                "\tlocal tc=g:GetFirst()",
                "\tif tc and Duel.SendtoGrave(tc,REASON_EFFECT)~=0 and tc:IsLocation(LOCATION_GRAVE) and Duel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\tlocal att=tc:GetOriginalAttribute()",
                "\t\tif att==ATTRIBUTE_WIND then",
                "\t\t\tDuel.Draw(tp,1,REASON_EFFECT)",
                "\t\telseif att==ATTRIBUTE_WATER then",
                "\t\t\tDuel.Recover(tp,1000,REASON_EFFECT)",
                "\t\telseif att==ATTRIBUTE_EARTH then",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\t\tlocal eg=Duel.SelectMatchingCard(tp,s.thfilter,tp,LOCATION_GRAVE,0,1,1,nil)",
                "\t\t\tif eg:GetCount()>0 then Duel.SendtoHand(eg,nil,REASON_EFFECT) Duel.ConfirmCards(1-tp,eg) end",
                "\t\telseif att==ATTRIBUTE_FIRE then",
                "\t\t\tDuel.Damage(1-tp,1000,REASON_EFFECT)",
                "\t\telseif att==ATTRIBUTE_LIGHT then",
                "\t\t\tif Duel.GetFieldGroupCount(1-tp,LOCATION_HAND,0)==0 then return end",
                "\t\t\tlocal g=Duel.GetFieldGroup(1-tp,LOCATION_HAND,0):RandomSelect(tp,1)",
                "\t\t\tlocal tc=g:GetFirst()",
                "\t\t\tDuel.ConfirmCards(tp,tc)",
                "\t\t\tDuel.ShuffleHand(1-tp)",
                "\t\telseif att==ATTRIBUTE_DARK then",
                "\t\t\tif not Duel.IsExistingTarget(Card.IsFacedown,tp,0,LOCATION_ONFIELD,1,nil) then return end",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_FACEDOWN)",
                "\t\t\tlocal og=Duel.SelectTarget(tp,Card.IsFacedown,tp,0,LOCATION_ONFIELD,1,1,nil)",
                "\t\t\tlocal tc=og:GetFirst()",
                "\t\t\tif tc and tc:IsRelateToEffect(e) and tc:IsFacedown() then Duel.ConfirmCards(tp,tc) end",
                "\t\tend",
                "\tend",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetTarget(aux.TargetBoolFunction(aux.NOT(Card.IsRace),RACE_DRAGON))",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
            ])
            idx += 1
            _skip_rest = True
            continue
        _xyz_order = (kind == "trap"
                      and "把自己场上的1只超量怪兽的1个超量素材取除才能发动" in (query or "")
                      and "从手卡·墓地选1张「赤色铁血」卡作为那只怪兽的超量素材" in (query or "")
                      and "这张卡作为那只怪兽的超量素材" in (query or ""))
        if _xyz_order:
            head[:] = [h for h in head if "aux.AddCodeList" not in h]
            head.extend([
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_ACTIVATE)",
                "\te1:SetCode(EVENT_FREE_CHAIN)",
                "\tc:RegisterEffect(e1)",
                "\tlocal e2=Effect.CreateEffect(c)",
                "\te2:SetDescription(aux.Stringid(id,1))",
                "\te2:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)",
                "\te2:SetType(EFFECT_TYPE_QUICK_O)",
                "\te2:SetCode(EVENT_FREE_CHAIN)",
                "\te2:SetRange(LOCATION_SZONE)",
                "\te2:SetCountLimit(1,id)",
                "\te2:SetCost(s.cost2)",
                "\te2:SetTarget(s.tg2)",
                "\te2:SetOperation(s.op2)",
                "\tc:RegisterEffect(e2)",
                "\tlocal e3=Effect.CreateEffect(c)",
                "\te3:SetDescription(aux.Stringid(id,2))",
                "\te3:SetType(EFFECT_TYPE_QUICK_O)",
                "\te3:SetCode(EVENT_FREE_CHAIN)",
                "\te3:SetProperty(EFFECT_FLAG_CARD_TARGET)",
                "\te3:SetRange(LOCATION_SZONE)",
                "\te3:SetCountLimit(1,id+1)",
                "\te3:SetTarget(s.tg3)",
                "\te3:SetOperation(s.op3)",
                "\tc:RegisterEffect(e3)",
                "\tlocal e4=Effect.CreateEffect(c)",
                "\te4:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)",
                "\te4:SetCode(EVENT_LEAVE_FIELD)",
                "\te4:SetProperty(EFFECT_FLAG_DELAY+EFFECT_FLAG_CARD_TARGET)",
                "\te4:SetCountLimit(1,id+2)",
                "\te4:SetCondition(s.con4)",
                "\te4:SetTarget(s.tg4)",
                "\te4:SetOperation(s.op4)",
                "\tc:RegisterEffect(e4)",
            ])
            funcs.extend([
                "function s.cost2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.CheckRemoveOverlayCard(tp,1,1,1,REASON_COST) end",
                "\tDuel.RemoveOverlayCard(tp,1,1,1,1,REASON_COST)",
                "end",
                "function s.thfilter(c)",
                "\treturn c:IsSetCard(0xb8f7) and c:IsAbleToHand()",
                "end",
                "function s.tg2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.thfilter,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED)",
                "end",
                "function s.op2(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.thfilter,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil)",
                "\tif g:GetCount()>0 then Duel.SendtoHand(g,nil,REASON_EFFECT) Duel.ConfirmCards(1-tp,g) end",
                "end",
                "function s.ovfilter(c)",
                "\treturn c:IsFaceup() and c:IsSetCard(0xb8f7) and c:IsType(TYPE_XYZ)",
                "end",
                "function s.xovfil(c)",
                "\treturn c:IsCanOverlay() and c:IsSetCard(0xb8f7)",
                "end",
                "function s.tg3(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and s.ovfilter(chkc) and chkc~=e:GetHandler() end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.ovfilter,tp,LOCATION_MZONE,0,1,e:GetHandler()) and Duel.IsExistingMatchingCard(s.xovfil,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tDuel.SelectTarget(tp,s.ovfilter,tp,LOCATION_MZONE,0,1,1,e:GetHandler())",
                "end",
                "function s.op3(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc and tc:IsRelateToEffect(e) and Duel.IsExistingMatchingCard(s.xovfil,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,nil) then",
                "\t\tlocal og=Duel.SelectMatchingCard(tp,s.xovfil,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,1,nil)",
                "\t\tDuel.Overlay(tc,og)",
                "\tend",
                "end",
                "function s.con4(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():GetReasonPlayer()==1-tp",
                "end",
                "function s.tg4(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and s.ovfilter(chkc) and chkc~=e:GetHandler() end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.ovfilter,tp,LOCATION_MZONE,0,1,e:GetHandler()) and e:GetHandler():IsCanOverlay() end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tDuel.SelectTarget(tp,s.ovfilter,tp,LOCATION_MZONE,0,1,1,e:GetHandler())",
                "end",
                "function s.op4(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc and tc:IsRelateToEffect(e) and c:IsRelateToEffect(e) and c:IsCanOverlay() and not c:IsImmuneToEffect(e) then Duel.Overlay(tc,c) end",
                "end",
            ])
            idx += 4
            _skip_rest = True
            continue
        _gybeast = (kind == "trap" and "这张卡在盖放的回合也能发动" in (query or "")
                    and re.search(r"从自己卡组上面把(\d+)张卡翻开", query or "") is not None
                    and "这个效果送去墓地的怪兽数量" in (query or ""))
        if _gybeast:
            _m1 = re.search(r"场上·墓地有「([^」]+)」存在", query or "")
            _alias = _card_code(_m1.group(1)) if _m1 else None
            if _alias is None:
                _alias = {"魔法羊女 咩～歌小妹": 13501507}.get(_m1.group(1) if _m1 else "", 0)
            _n = int(re.search(r"从自己卡组上面把(\d+)张卡翻开", query or "").group(1))
            _lvm = re.search(r"(\d+)星以下的([^，。]*?)族怪兽", query or "")
            _lv = int(_lvm.group(1)) if _lvm else 4
            _race_cn = _lvm.group(2) if _lvm else "兽"
            _race = next((v for k, v in RACES.items() if k in _race_cn), "RACE_BEAST")
            _vm = re.search(r"怪兽数量×(\d+)", query or "")
            _val = int(_vm.group(1)) if _vm else 500
            head.append("\t-- 卡种：陷阱")
            head.append(f"\tif aux.AddCodeList then aux.AddCodeList(c,{_alias}) end")
            head.append("\t-- 效果1：翻开卡组顶，选符合条件怪兽加入手卡，其余送去墓地，降低对方场上怪兽攻击力")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_SEARCH+CATEGORY_TOHAND+CATEGORY_DECKDES+CATEGORY_ATKCHANGE)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetTarget(s.tg1)")
            head.append("\te1:SetOperation(s.op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\t-- 效果2：盖放的回合也能发动")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,2))")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te2:SetCode(EFFECT_TRAP_ACT_IN_SET_TURN)")
            head.append("\te2:SetProperty(EFFECT_FLAG_SET_AVAILABLE)")
            head.append("\te2:SetCondition(s.con2)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.f1_1(c,e,tp)",
                f"\treturn c:IsLevelBelow({_lv}) and c:IsRace({_race}) and c:IsAbleToHand()",
                "end",
                "function s.f1_2(c,e,tp)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsLocation(LOCATION_GRAVE)",
                "end",
                "function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                f"\tif chk==0 then return Duel.IsPlayerCanDiscardDeck(tp,{_n}) end",
                "end",
                "function s.op1(e,tp,eg,ep,ev,re,r,rp)",
                f"\tif not Duel.IsPlayerCanDiscardDeck(tp,{_n}) then return end",
                f"\tDuel.ConfirmDecktop(tp,{_n})",
                f"\tlocal g=Duel.GetDecktopGroup(tp,{_n})",
                "\tif #g>0 then",
                "\t\tlocal mg=g:Filter(s.f1_1,nil)",
                "\t\tif #mg>0 and Duel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\t\tlocal tc=mg:SelectUnselect(nil,tp,false,true,1,1)",
                "\t\t\tif tc then",
                "\t\t\t\tDuel.DisableShuffleCheck()",
                "\t\t\t\tDuel.SendtoHand(tc,nil,REASON_EFFECT)",
                "\t\t\t\tDuel.ConfirmCards(1-tp,tc)",
                "\t\t\t\tDuel.ShuffleHand(tp)",
                "\t\t\t\tg:RemoveCard(tc)",
                "\t\t\tend",
                "\t\tend",
                "\t\tDuel.DisableShuffleCheck()",
                "\t\tif Duel.SendtoGrave(g,REASON_EFFECT+REASON_REVEAL)~=0 then",
                "\t\t\tlocal ct=Duel.GetOperatedGroup():FilterCount(s.f1_2,nil)",
                "\t\t\tif ct>0 then",
                "\t\t\t\tlocal ae=Effect.CreateEffect(e:GetHandler())",
                "\t\t\t\tae:SetType(EFFECT_TYPE_FIELD)",
                "\t\t\t\tae:SetCode(EFFECT_UPDATE_ATTACK)",
                "\t\t\t\tae:SetTargetRange(0,LOCATION_MZONE)",
                f"\t\t\t\tae:SetValue(ct*-{_val})",
                "\t\t\t\tae:SetReset(RESET_PHASE+PHASE_END)",
                "\t\t\t\tDuel.RegisterEffect(ae,tp)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "end",
                "function s.f2_1(c)",
                f"\treturn (c:IsFaceup() or c:IsLocation(LOCATION_GRAVE)) and c:IsCode({_alias})",
                "end",
                "function s.con2(e)",
                "\treturn Duel.IsExistingMatchingCard(s.f2_1,e:GetHandlerPlayer(),LOCATION_ONFIELD+LOCATION_GRAVE,0,1,nil)",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _truth_retro = (kind not in ("spell", "trap")
                        and "这张卡和这张卡以外自己手卡1只怪兽在自己场上里侧守备表示" in (query or "")
                        and "墓地的这张卡在自己场上里侧守备表示特殊召唤" in (query or "")
                        and "盖放的回合也能发动" in (query or ""))
        if _truth_retro:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_DESTROY+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCost(s.tr_drcost)")
            head.append("\te1:SetTarget(s.tr_drtg)")
            head.append("\te1:SetOperation(s.tr_drop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,2))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCode(EVENT_DESTROYED)")
            head.append("\te2:SetCondition(s.tr_condition)")
            head.append("\te2:SetTarget(s.tr_target)")
            head.append("\te2:SetOperation(s.tr_operation)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.tr_condition(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetFlagEffect(tp,id)==0",
                "end",
                "function s.tr_stfil(c,tp)",
                "\treturn c:IsSetCard(0x306) and c:IsType(TYPE_SPELL+TYPE_TRAP) and c:IsSSetable() and (Duel.GetLocationCount(tp,LOCATION_SZONE)>0 or c:IsType(TYPE_FIELD))",
                "end",
                "function s.tr_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetMZoneCount(tp)>0 and e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEDOWN_DEFENSE) and Duel.IsExistingMatchingCard(s.tr_stfil,tp,LOCATION_DECK,0,1,nil,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                "function s.tr_operation(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif Duel.GetMZoneCount(tp)>0 and c:IsRelateToEffect(e) and Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEDOWN_DEFENSE)~=0 and Duel.IsExistingMatchingCard(s.tr_stfil,tp,LOCATION_DECK,0,1,nil,tp) then",
                "\t\tDuel.ConfirmCards(1-tp,c)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,s.tr_stfil,tp,LOCATION_DECK,0,1,1,nil,tp)",
                "\t\tif g:GetCount()>0 then",
                "\t\t\tlocal tc=g:GetFirst()",
                "\t\t\tDuel.SSet(tp,tc)",
                "\t\t\tDuel.ConfirmCards(1-tp,tc)",
                "\t\t\tif tc:IsType(TYPE_QUICKPLAY) then",
                "\t\t\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\t\te1:SetCode(EFFECT_QP_ACT_IN_SET_TURN)",
                "\t\t\t\te1:SetProperty(EFFECT_FLAG_SET_AVAILABLE)",
                "\t\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\t\ttc:RegisterEffect(e1)",
                "\t\t\tend",
                "\t\t\tif tc:IsType(TYPE_TRAP) then",
                "\t\t\t\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                "\t\t\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\t\te2:SetCode(EFFECT_TRAP_ACT_IN_SET_TURN)",
                "\t\t\t\te2:SetProperty(EFFECT_FLAG_SET_AVAILABLE)",
                "\t\t\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\t\ttc:RegisterEffect(e2)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "\tDuel.RegisterFlagEffect(tp,id,RESET_PHASE+PHASE_END,0,1)",
                "end",
                "function s.tr_drcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return not e:GetHandler():IsPublic() end",
                "end",
                "function s.tr_spfil(c,e,tp)\n\treturn c:IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEDOWN)\nend",
                "function s.tr_drtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>1",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEDOWN) and Duel.IsExistingMatchingCard(s.tr_spfil,tp,LOCATION_HAND,0,1,e:GetHandler(),e,tp) and not Duel.IsPlayerAffectedByEffect(tp,59822133) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,2,tp,LOCATION_HAND)",
                "\tif Duel.GetMatchingGroupCount(Card.IsFacedown,tp,LOCATION_MZONE,0,nil)>0 then",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,nil,1,tp,LOCATION_MZONE)",
                "\tend",
                "end",
                "function s.tr_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=1 or Duel.IsPlayerAffectedByEffect(tp,59822133) or not c:IsRelateToEffect(e) then return end",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.tr_spfil,tp,LOCATION_HAND,0,1,1,c,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tg:AddCard(c)",
                "\t\tif Duel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEDOWN_DEFENSE)~=0 then",
                "\t\t\tDuel.ConfirmCards(1-tp,g)",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tlocal sg=Duel.GetMatchingGroup(Card.IsFacedown,tp,LOCATION_MZONE,0,nil)",
                "\t\t\tDuel.ShuffleSetCard(sg)",
                "\t\t\tlocal bg=sg:FilterSelect(1-tp,aux.TRUE,1,1,nil)",
                "\t\t\tDuel.Destroy(bg,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
            ]
            _skip_rest = True
            continue
        _truth_syllogism = (kind not in ("spell", "trap")
                            and "这张卡和这张卡以外自己手卡1只怪兽在自己场上里侧守备表示" in (query or "")
                            and "宣言1个种类" in (query or "")
                            and "把对方卡组上面3张卡翻开" in (query or ""))
        if _truth_syllogism:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_DESTROY+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCost(s.ts_drcost)")
            head.append("\te1:SetTarget(s.ts_drtg)")
            head.append("\te1:SetOperation(s.ts_drop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,2))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_DESTROY)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCode(EVENT_TO_GRAVE)")
            head.append("\te2:SetCondition(s.ts_condition)")
            head.append("\te2:SetOperation(s.ts_operation)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.ts_condition(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():IsReason(REASON_DESTROY) and Duel.GetFlagEffect(tp,id)==0",
                "end",
                "function s.ts_opfil(c,ct)",
                "\treturn (ct==0 and c:IsType(TYPE_MONSTER)) or (ct==1 and c:IsType(TYPE_SPELL)) or (ct==2 and c:IsType(TYPE_TRAP))",
                "end",
                "function s.ts_tggfil(c,ct)",
                "\treturn s.ts_opfil(c,ct) and c:IsFaceup()",
                "end",
                f"function s.ts_desfil(c)\n\treturn c:IsSetCard(0x306) and c:IsType(TYPE_MONSTER) and not c:IsCode(id)\nend",
                "function s.ts_operation(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_CARDTYPE)",
                "\tlocal ct=Duel.AnnounceType(tp)",
                "\tDuel.ConfirmDecktop(1-tp,3)",
                "\tlocal g=Duel.GetDecktopGroup(1-tp,3)",
                "\tlocal num=g:FilterCount(s.ts_opfil,nil,ct)",
                "\tif num>=1 and Duel.GetMZoneCount(tp)>0 and e:GetHandler():IsRelateToEffect(e) then",
                "\t\tif Duel.SpecialSummon(e:GetHandler(),0,tp,tp,false,false,POS_FACEUP)~=0 and Duel.IsExistingMatchingCard(aux.TRUE,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,nil) and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\t\tlocal g=Duel.SelectMatchingCard(tp,aux.TRUE,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,1,nil)",
                "\t\t\tDuel.HintSelection(g)",
                "\t\t\tDuel.Destroy(g,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "\tif num>=2 and Duel.IsExistingMatchingCard(s.ts_desfil,tp,LOCATION_DECK,0,1,nil) then",
                "\t\tlocal dg=Duel.SelectMatchingCard(tp,s.ts_desfil,tp,LOCATION_DECK,0,1,1,nil)",
                "\t\tDuel.Destroy(dg,REASON_EFFECT)",
                "\tend",
                "\tif num==3 and Duel.GetMatchingGroupCount(s.ts_tggfil,tp,0,LOCATION_ONFIELD,nil,ct)>0 then",
                "\t\tlocal tgg=Duel.GetMatchingGroup(s.ts_tggfil,tp,0,LOCATION_ONFIELD,nil,ct)",
                "\t\tDuel.SendtoGrave(tgg,REASON_RULE)",
                "\tend",
                "\tDuel.RegisterFlagEffect(tp,id,RESET_PHASE+PHASE_END,0,1)",
                "end",
                "function s.ts_drcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return not e:GetHandler():IsPublic() end",
                "end",
                "function s.ts_spfil(c,e,tp)\n\treturn c:IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEDOWN)\nend",
                "function s.ts_drtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>1",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEDOWN) and Duel.IsExistingMatchingCard(s.ts_spfil,tp,LOCATION_HAND,0,1,e:GetHandler(),e,tp) and not Duel.IsPlayerAffectedByEffect(tp,59822133) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,2,tp,LOCATION_HAND)",
                "\tif Duel.GetMatchingGroupCount(Card.IsFacedown,tp,LOCATION_MZONE,0,nil)>0 then",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,nil,1,tp,LOCATION_MZONE)",
                "\tend",
                "end",
                "function s.ts_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=1 or Duel.IsPlayerAffectedByEffect(tp,59822133) or not c:IsRelateToEffect(e) then return end",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.ts_spfil,tp,LOCATION_HAND,0,1,1,c,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tg:AddCard(c)",
                "\t\tif Duel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEDOWN_DEFENSE)~=0 then",
                "\t\t\tDuel.ConfirmCards(1-tp,g)",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tlocal sg=Duel.GetMatchingGroup(Card.IsFacedown,tp,LOCATION_MZONE,0,nil)",
                "\t\t\tDuel.ShuffleSetCard(sg)",
                "\t\t\tlocal bg=sg:FilterSelect(1-tp,aux.TRUE,1,1,nil)",
                "\t\t\tDuel.Destroy(bg,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
            ]
            _skip_rest = True
            continue
        _truth_contradiction = (kind not in ("spell", "trap")
                                and "这张卡和这张卡以外自己手卡1只怪兽在自己场上里侧守备表示" in (query or "")
                                and "混合洗切" in (query or "")
                                and "原本守备力相同的数值" in (query or ""))
        if _truth_contradiction:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_DESTROY+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCost(s.tc_drcost)")
            head.append("\te1:SetTarget(s.tc_drtg)")
            head.append("\te1:SetOperation(s.tc_drop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,2))")
            head.append("\te2:SetCategory(CATEGORY_ATKCHANGE+CATEGORY_POSITION+CATEGORY_DESTROY)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCode(EVENT_TO_GRAVE)")
            head.append("\te2:SetCondition(s.tc_condition)")
            head.append("\te2:SetOperation(s.tc_operation)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.tc_confil(c)\n\treturn not c:IsPosition(POS_FACEUP_ATTACK)\nend",
                "function s.tc_condition(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():IsReason(REASON_DESTROY) and Duel.GetFlagEffect(tp,id)==0 and Duel.IsExistingMatchingCard(s.tc_confil,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil)",
                "end",
                "function s.tc_operation(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.RegisterFlagEffect(tp,id,RESET_PHASE+PHASE_END,0,1)",
                "\tlocal g=Duel.GetMatchingGroup(s.tc_confil,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil)",
                "\tif g:GetCount()>0 and Duel.ChangePosition(g,POS_FACEUP_ATTACK)~=0 then",
                "\t\tDuel.BreakEffect()",
                "\t\tlocal dg1=Group.CreateGroup()",
                "\t\tlocal dg2=Group.CreateGroup()",
                "\t\tlocal c=e:GetHandler()",
                "\t\tlocal g2=Duel.GetMatchingGroup(Card.IsFaceup,tp,LOCATION_MZONE,LOCATION_MZONE,nil)",
                "\t\tlocal tc=g2:GetFirst()",
                "\t\twhile tc do",
                "\t\t\tlocal preatk=tc:GetAttack()",
                "\t\t\tlocal down=tc:GetBaseDefense()",
                "\t\t\tif down<=0 then down=0 end",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_UPDATE_ATTACK)",
                "\t\t\te1:SetValue(-down)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\t\tif preatk~=0 and tc:IsAttack(0) then dg1:AddCard(tc) end",
                "\t\t\tif tc:IsAttack(preatk) then dg2:AddCard(tc) end",
                "\t\t\ttc=g2:GetNext()",
                "\t\tend",
                "\t\tDuel.Destroy(dg1,REASON_EFFECT)",
                "\t\tDuel.SendtoGrave(dg2,REASON_RULE)",
                "\tend",
                "end",
                "function s.tc_drcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return not e:GetHandler():IsPublic() end",
                "end",
                "function s.tc_spfil(c,e,tp)\n\treturn c:IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEDOWN)\nend",
                "function s.tc_drtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>1",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEDOWN) and Duel.IsExistingMatchingCard(s.tc_spfil,tp,LOCATION_HAND,0,1,e:GetHandler(),e,tp) and not Duel.IsPlayerAffectedByEffect(tp,59822133) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,2,tp,LOCATION_HAND)",
                "\tif Duel.GetMatchingGroupCount(Card.IsFacedown,tp,LOCATION_MZONE,0,nil)>0 then",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,nil,1,tp,LOCATION_MZONE)",
                "\tend",
                "end",
                "function s.tc_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=1 or Duel.IsPlayerAffectedByEffect(tp,59822133) or not c:IsRelateToEffect(e) then return end",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.tc_spfil,tp,LOCATION_HAND,0,1,1,c,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tg:AddCard(c)",
                "\t\tif Duel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEDOWN_DEFENSE)~=0 then",
                "\t\t\tDuel.ConfirmCards(1-tp,g)",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tlocal sg=Duel.GetMatchingGroup(Card.IsFacedown,tp,LOCATION_MZONE,0,nil)",
                "\t\t\tDuel.ShuffleSetCard(sg)",
                "\t\t\tlocal bg=sg:FilterSelect(1-tp,aux.TRUE,1,1,nil)",
                "\t\t\tDuel.Destroy(bg,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
            ]
            _skip_rest = True
            continue
        _yiji_field = (kind in ("spell", "trap")
                       and "不受对方的同纵列卡效果影响" in (query or "")
                       and "可以从手卡把1只「弈姬」怪兽特殊召唤" in (query or "")
                       and "对方把怪兽在额外怪兽区域特殊召唤之际" in (query or ""))
        if _yiji_field:
            _scode = _series_code("弈姬") or "0x9f6"
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te1:SetCode(EFFECT_IMMUNE_EFFECT)")
            head.append("\te1:SetRange(LOCATION_FZONE)")
            head.append("\te1:SetTargetRange(LOCATION_ONFIELD,0)")
            head.append(f"\te1:SetTarget(aux.TargetBoolFunction(Card.IsSetCard,{_scode}))")
            head.append("\te1:SetValue(s.yj_efilter)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_SPSUMMON_PROC)")
            head.append("\te2:SetProperty(EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te2:SetRange(LOCATION_HAND)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetCondition(s.yj_hspcon)")
            head.append("\te2:SetValue(SUMMON_TYPE_SPECIAL)")
            head.append("\tlocal eg=Effect.CreateEffect(c)")
            head.append("\teg:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_GRANT)")
            head.append("\teg:SetRange(LOCATION_FZONE)")
            head.append("\teg:SetTargetRange(LOCATION_HAND,0)")
            head.append(f"\teg:SetTarget(aux.TargetBoolFunction(Card.IsSetCard,{_scode}))")
            head.append("\teg:SetLabelObject(e2)")
            head.append("\tc:RegisterEffect(eg)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,0))")
            head.append("\te3:SetCategory(CATEGORY_DISABLE_SUMMON+CATEGORY_DESTROY)")
            head.append("\te3:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te3:SetCode(EVENT_SPSUMMON)")
            head.append("\te3:SetRange(LOCATION_FZONE)")
            head.append("\te3:SetCountLimit(1,id)")
            head.append("\te3:SetCondition(s.yj_discon)")
            head.append("\te3:SetTarget(s.yj_distg)")
            head.append("\te3:SetOperation(s.yj_disop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.yj_efilter(e,te,c)",
                "\tlocal tc=te:GetHandler()",
                "\tlocal tp=e:GetHandlerPlayer()",
                "\treturn te:GetOwnerPlayer()==1-tp and tc:IsOnField() and c:GetColumnGroup():IsContains(tc)",
                "end",
                "function s.yj_hspcon(e,c)",
                "\tif c==nil then return true end",
                "\tlocal tp=c:GetControler()",
                "\treturn Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "end",
                "function s.yj_cfilter(c)\n\treturn c:IsFaceup() and c:IsCode(54520005)\nend",
                "function s.yj_mmzfilter(c)\n\treturn c:GetSequence()<=4\nend",
                "function s.yj_emzfilter(c)\n\treturn c:GetSequence()>=5\nend",
                "function s.yj_discon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn ep==1-tp and Duel.GetCurrentChain()==0 and aux.NegateSummonCondition()",
                "\t\tand Duel.IsExistingMatchingCard(s.yj_cfilter,tp,LOCATION_MZONE,0,1,nil)",
                "\t\tand eg:IsExists(s.yj_emzfilter,1,nil)",
                "\t\tand not Duel.IsExistingMatchingCard(s.yj_mmzfilter,tp,0,LOCATION_MZONE,1,nil)",
                "end",
                "function s.yj_distg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tlocal g=eg:Filter(s.yj_emzfilter,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DISABLE_SUMMON,g,g:GetCount(),0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,g,g:GetCount(),0,0)",
                "end",
                "function s.yj_disop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=eg:Filter(s.yj_emzfilter,nil)",
                "\tDuel.NegateSummon(g)",
                "\tDuel.Destroy(g,REASON_EFFECT)",
                "end",
            ]
            _skip_rest = True
            continue
        _starlight_cat = (kind in ("spell", "trap")
                          and "这张卡变成通常怪兽" in (query or "")
                          and "不当作魔法卡使用" in (query or "")
                          and "等级·阶级下降3" in (query or "")
                          and "这张卡在墓地存在的场合" in (query or ""))
        if _starlight_cat:
            _scode = _series_code("辉刻") or "0x308"
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,1))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetTarget(s.sc_sptg)")
            head.append("\te1:SetOperation(s.sc_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOHAND)")
            head.append("\te2:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te2:SetRange(LOCATION_GRAVE)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetTarget(s.sc_thtg)")
            head.append("\te2:SetOperation(s.sc_thop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.sc_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsPlayerCanSpecialSummonMonster(tp,id,0,TYPES_NORMAL_TRAP_MONSTER,1800,1000,3,RACE_SPELLCASTER,ATTRIBUTE_LIGHT) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                "function s.sc_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) and Duel.IsPlayerCanSpecialSummonMonster(tp,id,0,TYPES_NORMAL_TRAP_MONSTER,1800,1000,3,RACE_SPELLCASTER,ATTRIBUTE_LIGHT) then",
                "\t\tc:AddMonsterAttribute(TYPE_NORMAL)",
                "\t\tif Duel.SpecialSummon(c,0,tp,tp,true,false,POS_FACEUP_DEFENSE) then",
                "\t\t\tlocal e3=Effect.CreateEffect(e:GetHandler())",
                "\t\t\te3:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te3:SetCode(EFFECT_CANNOT_BE_LINK_MATERIAL)",
                "\t\t\te3:SetValue(1)",
                "\t\t\te3:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\t\t\tc:RegisterEffect(e3)",
                "\t\tend",
                "\tend",
                "end",
                f"function s.sc_cfilter(c)\n\treturn c:IsFaceup() and c:IsSetCard({_scode}) and (c:IsLevelAbove(4) or c:IsRankAbove(4))\nend",
                "function s.sc_thtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and s.sc_cfilter(chkc) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.sc_cfilter,tp,LOCATION_MZONE,0,1,nil) and e:GetHandler():IsAbleToHand() end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tDuel.SelectTarget(tp,s.sc_cfilter,tp,LOCATION_MZONE,0,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,e:GetHandler(),1,0,0)",
                "end",
                "function s.sc_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif Duel.SendtoHand(c,nil,REASON_EFFECT) and tc:IsFaceup() and tc:IsRelateToEffect(e) and (tc:IsLevelAbove(4) or tc:IsRankAbove(4)) then",
                "\t\tif tc:IsLevelAbove(4) then",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_UPDATE_LEVEL)",
                "\t\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\t\te1:SetValue(-3)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\telseif tc:IsRankAbove(4) then",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_UPDATE_RANK)",
                "\t\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\t\te1:SetValue(-3)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\tend",
                "\tend",
                "end",
            ]
            _skip_rest = True
            continue
        _cangming_ship = (kind in ("spell", "trap")
                          and "自己场上只能有1张表侧表示存在" in (query or "")
                          and "速攻魔法的效果发动" in (query or "")
                          and "不会被战斗·效果破坏" in (query or ""))
        if _cangming_ship:
            _scode = _series_code("沧吟星海") or "0x6dc1"
            head.append("\tc:SetUniqueOnField(1,0,id)")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)")
            head.append("\te1:SetCode(EVENT_CHAINING)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetOperation(aux.chainreg)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCode(EVENT_CHAIN_SOLVED)")
            head.append("\te2:SetOperation(s.cm_atkop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te3:SetProperty(EFFECT_FLAG_SET_AVAILABLE)")
            head.append("\te3:SetCode(EFFECT_INDESTRUCTABLE_COUNT)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetTargetRange(LOCATION_MZONE,0)")
            head.append("\te3:SetTarget(s.cm_indtg)")
            head.append("\te3:SetValue(s.cm_indct)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                f"function s.cm_atkfilter(c)\n\treturn c:IsFaceup() and c:IsSetCard({_scode})\nend",
                "function s.cm_atkop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not re or not re:IsActiveType(TYPE_SPELL) then return end",
                "\tlocal rc=re:GetHandler()",
                "\tif not rc or not rc:IsType(TYPE_QUICKPLAY) then return end",
                "\tlocal g=Duel.GetMatchingGroup(s.cm_atkfilter,tp,LOCATION_MZONE,0,nil)",
                "\tfor tc in aux.Next(g) do",
                "\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_UPDATE_ATTACK)",
                "\t\te1:SetValue(200)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e1)",
                "\t\tlocal e2=e1:Clone()",
                "\t\te2:SetCode(EFFECT_UPDATE_DEFENSE)",
                "\t\ttc:RegisterEffect(e2)",
                "\tend",
                "end",
                f"function s.cm_indtg(e,c)\n\treturn c:IsFaceup() and c:IsSetCard({_scode})\nend",
                "function s.cm_indct(e,re,r,rp)",
                "\tif bit.band(r,REASON_BATTLE+REASON_EFFECT)~=0 then",
                "\t\treturn 1",
                "\telse",
                "\t\treturn 0",
                "\tend",
                "end",
            ]
            _skip_rest = True
            continue
        _arcana_core = (kind not in ("spell", "trap")
                        and "自己场上没有「创衍秘器」以外的怪兽存在的场合，这张卡可以从手卡特殊召唤" in (query or "")
                        and "这张卡被除外的场合或者从场上送去墓地的场合" in (query or ""))
        if _arcana_core:
            _scode = _series_code("创衍秘器") or "0x304"
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te1:SetCode(EFFECT_SPSUMMON_PROC)")
            head.append("\te1:SetProperty(EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCondition(s.ac_spcon)")
            head.append("\te1:SetOperation(s.ac_ntop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_REMOVE)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY+EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetTarget(s.ac_thtg)")
            head.append("\te2:SetOperation(s.ac_thop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=e2:Clone()")
            head.append("\te3:SetCode(EVENT_TO_GRAVE)")
            head.append("\te3:SetCondition(s.ac_thcon)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                f"function s.ac_cfilter(c)\n\treturn c:IsFacedown() or not c:IsSetCard({_scode})\nend",
                "function s.ac_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tp=e:GetHandlerPlayer()",
                "\treturn not Duel.IsExistingMatchingCard(s.ac_cfilter,tp,LOCATION_MZONE,0,1,nil)",
                "end",
                "function s.ac_ntop(e,tp,eg,ep,ev,re,r,rp,c)",
                "\tlocal c=e:GetHandler()",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\te1:SetProperty(EFFECT_FLAG_SINGLE_RANGE)",
                "\te1:SetRange(LOCATION_MZONE)",
                "\te1:SetReset(RESET_EVENT+0xff0000)",
                "\te1:SetCode(EFFECT_SET_ATTACK)",
                "\te1:SetValue(1600)",
                "\tc:RegisterEffect(e1)",
                "\tlocal e2=Effect.CreateEffect(c)",
                "\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\te2:SetProperty(EFFECT_FLAG_SINGLE_RANGE)",
                "\te2:SetRange(LOCATION_MZONE)",
                "\te2:SetReset(RESET_EVENT+0xff0000)",
                "\te2:SetCode(EFFECT_SET_DEFENSE)",
                "\te2:SetValue(1400)",
                "\tc:RegisterEffect(e2)",
                "end",
                f"function s.ac_spfilter(c,e,tp)\n\treturn c:IsSetCard({_scode}) and not c:IsCode(id) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)\nend",
                "function s.ac_thcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():IsPreviousLocation(LOCATION_ONFIELD)",
                "end",
                "function s.ac_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.ac_spfilter,tp,LOCATION_GRAVE+LOCATION_HAND,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_GRAVE+LOCATION_HAND)",
                "end",
                "function s.ac_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,aux.NecroValleyFilter(s.ac_spfilter),tp,LOCATION_GRAVE+LOCATION_HAND,0,1,1,nil,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _truth_field = (kind in ("spell", "trap")
                        and "「永辉真理」怪兽被破坏的场合" in (query or "")
                        and "这张卡被送去墓地的场合" in (query or "")
                        and "「连言推理分解式」加入手卡" in (query or "")
                        and "「连言推理合成式」加入手卡" in (query or ""))
        if _truth_field:
            _scode = _series_code("永辉真理") or "0x306"
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetOperation(s.tf_activate)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetCategory(CATEGORY_TOHAND)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY+EFFECT_FLAG_DAMAGE_STEP)")
            head.append("\te2:SetCode(EVENT_TO_GRAVE)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetTarget(s.tf_thtg)")
            head.append("\te2:SetOperation(s.tf_thop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,0))")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY+EFFECT_FLAG_DAMAGE_STEP)")
            head.append("\te3:SetCode(EVENT_DESTROYED)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetCountLimit(1,id+7)")
            head.append("\te3:SetCondition(s.tf_descon)")
            head.append("\te3:SetTarget(s.tf_sptg)")
            head.append("\te3:SetOperation(s.tf_spop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.tf_thfilter(c)\n\treturn c:IsCode(id+7) and c:IsAbleToHand()\nend",
                "function s.tf_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tif not e:GetHandler():IsRelateToEffect(e) then return end",
                "\tlocal g=Duel.GetMatchingGroup(s.tf_thfilter,tp,LOCATION_DECK,0,nil)",
                "\tif g:GetCount()>0 and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\tlocal sg=g:Select(tp,1,1,nil)",
                "\t\tDuel.SendtoHand(sg,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,sg)",
                "\tend",
                "end",
                "function s.tf_thtgfil(c)\n\treturn c:IsCode(id+8) and c:IsAbleToHand()\nend",
                "function s.tf_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.tf_thtgfil,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.tf_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.tf_thtgfil,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif g then",
                "\t\tDuel.SendtoHand(g,tp,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
                f"function s.tf_cfilter(c)\n\treturn c:IsSetCard({_scode}) and c:IsType(TYPE_MONSTER)\nend",
                "function s.tf_descon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(s.tf_cfilter,1,nil)",
                "end",
                "function s.tf_spfilter(c,e,tp)",
                f"\treturn c:IsSetCard({_scode}) and c:IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEDOWN_DEFENSE)",
                "end",
                "function s.tf_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.tf_spfilter,tp,LOCATION_DECK,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.tf_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.tf_spfilter,tp,LOCATION_DECK,0,1,1,nil,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEDOWN_DEFENSE)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _truth_analogy = (kind not in ("spell", "trap")
                          and "选自己1张手卡·场上1张卡破坏" in (query or "")
                          and "在自己的卡组最上面放置" in (query or "")
                          and "对方每次把卡的效果发动时" in (query or "")
                          and "翻开的卡是「永辉真理」卡的场合" in (query or ""))
        if _truth_analogy:
            _scode = _series_code("永辉真理") or "0x306"
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_DESTROY)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.ta_drcost)")
            head.append("\te1:SetTarget(s.ta_drtg)")
            head.append("\te1:SetOperation(s.ta_drop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,2))")
            head.append("\te2:SetCategory(CATEGORY_DESTROY)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCode(EVENT_TO_GRAVE)")
            head.append("\te2:SetCountLimit(1,id-1)")
            head.append("\te2:SetCondition(s.ta_con)")
            head.append("\te2:SetOperation(s.ta_op)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.ta_con(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():IsReason(REASON_DESTROY)",
                "end",
                "function s.ta_op(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal e3=Effect.CreateEffect(e:GetHandler())",
                "\te3:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)",
                "\te3:SetCode(EVENT_CHAIN_SOLVING)",
                "\te3:SetProperty(EFFECT_FLAG_DELAY)",
                "\te3:SetOperation(s.ta_op2)",
                "\te3:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e3,tp)",
                "end",
                "function s.ta_op2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=re:GetHandler()",
                "\tif re:GetHandlerPlayer()~=tp and c~=e:GetHandler() and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tDuel.ConfirmDecktop(tp,1)",
                "\t\tlocal g=Duel.GetDecktopGroup(tp,1)",
                "\t\tlocal gc=g:GetFirst()",
                f"\t\tif gc:IsSetCard({_scode}) then",
                "\t\t\tDuel.DisableShuffleCheck()",
                "\t\t\tDuel.Destroy(g,REASON_EFFECT+REASON_REVEAL)",
                "\t\telse",
                "\t\t\tDuel.MoveSequence(gc,1)",
                "\t\tend",
                "\tend",
                "end",
                "function s.ta_drcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return not e:GetHandler():IsPublic() end",
                "end",
                "function s.ta_drtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(Card.IsType,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,nil,TYPE_MONSTER) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,nil,1,tp,0)",
                "end",
                f"function s.ta_filter(c)\n\treturn c:IsSetCard({_scode})\nend",
                "function s.ta_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.SelectMatchingCard(tp,Card.IsType,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,1,nil,TYPE_MONSTER)",
                f"\tif g:GetCount()>0 and Duel.Destroy(g,REASON_EFFECT)~=0 and Duel.IsExistingMatchingCard(s.ta_filter,tp,LOCATION_DECK,0,1,nil) and Duel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,s.ta_filter,tp,LOCATION_DECK,0,1,1,nil)",
                "\t\tlocal tc=g:GetFirst()",
                "\t\tif tc then",
                "\t\t\tDuel.ShuffleDeck(tp)",
                "\t\t\tDuel.MoveSequence(tc,0)",
                "\t\t\tDuel.ConfirmDecktop(tp,1)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _lucky_chance = (kind == "trap"
                         and "进行1次投掷硬币的效果怪兽的效果发动时" in (query or "")
                         and "对硬币的里表作猜测" in (query or "")
                         and "从自己卡组抽1张卡" in (query or ""))
        if _lucky_chance:
            head.append("\t-- ①：猜硬币里表，猜中抽1张卡")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetTarget(s.lc_cointg)")
            head.append("\te1:SetOperation(s.lc_coinop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\t-- ②：投掷硬币效果怪兽效果发动时对里表猜测")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,0))")
            head.append("\te2:SetCategory(CATEGORY_DRAW)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_F)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DAMAGE_STEP)")
            head.append("\te2:SetCode(EVENT_CHAINING)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCondition(s.lc_coincon)")
            head.append("\te2:SetOperation(s.lc_coinop)")
            head.append("\te2:SetLabel(2)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.lc_coincon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ex,eg,et,cp,ct=Duel.GetOperationInfo(ev,CATEGORY_COIN)",
                "\tif ex and ct==1 and re:IsActiveType(TYPE_MONSTER) then",
                "\t\te:SetLabelObject(re)",
                "\t\treturn true",
                "\telse return false end",
                "end",
                "function s.lc_cointg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\te:SetLabel(0)",
                "\tlocal cc=Duel.GetCurrentChain()",
                "\tif cc==1 then return end",
                "\tlocal te=Duel.GetChainInfo(cc-1,CHAININFO_TRIGGERING_EFFECT)",
                "\tlocal ex,eg,et,cp,ct=Duel.GetOperationInfo(cc-1,CATEGORY_COIN)",
                "\tif ex and ct==1 and te:IsActiveType(TYPE_MONSTER) and Duel.SelectYesNo(tp,94) then",
                "\t\te:SetLabel(1)",
                "\t\te:SetLabelObject(te)",
                "\tend",
                "end",
                "function s.lc_coinop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif e:GetLabel()==0 then return end",
                "\tif e:GetLabel()==2 and Duel.GetCurrentChain()~=ev+1 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_COIN)",
                "\tlocal res=1-Duel.AnnounceCoin(tp)",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\te1:SetProperty(EFFECT_FLAG_DELAY)",
                "\te1:SetCode(EVENT_TOSS_COIN)",
                "\te1:SetCondition(s.lc_drcon)",
                "\te1:SetOperation(s.lc_drop)",
                "\te1:SetCountLimit(1)",
                "\te1:SetReset(RESET_CHAIN)",
                "\te1:SetLabelObject(e:GetLabelObject())",
                "\te1:SetLabel(res)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
                "function s.lc_drcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal res=Duel.GetCoinResult()",
                "\treturn re==e:GetLabelObject() and res==e:GetLabel()",
                "end",
                "function s.lc_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_CARD,0,96012004)",
                "\tDuel.Draw(tp,1,REASON_EFFECT)",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _truth_refute = (kind not in ("spell", "trap")
                         and "对方把怪兽的效果发动时才能发动" in (query or "")
                         and "把自己手卡·场上的包含这张卡的最多2张卡破坏" in (query or "")
                         and "可以再让那个发动无效" in (query or "")
                         and "作为这张卡" not in (query or ""))
        if _truth_refute:
            _scode = _series_code("永辉真理") or "0x306"
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_DESTROY)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetRange(LOCATION_GRAVE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.tr_tg)")
            head.append("\te1:SetOperation(s.tr_op)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetDescription(aux.Stringid(id,2))")
            head.append("\te4:SetCategory(CATEGORY_NEGATE+CATEGORY_TOGRAVE)")
            head.append("\te4:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te4:SetRange(LOCATION_MZONE+LOCATION_HAND)")
            head.append("\te4:SetCode(EVENT_CHAINING)")
            head.append("\te4:SetCountLimit(1,id)")
            head.append("\te4:SetCondition(s.tr_necon)")
            head.append("\te4:SetTarget(s.tr_netg)")
            head.append("\te4:SetOperation(s.tr_neop)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.tr_spfilter(c,e,tp)",
                f"\treturn c:IsCanBeSpecialSummoned(e,0,tp,false,false) and c:IsSetCard({_scode})",
                "end",
                "function s.tr_tg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.tr_spfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,e,tp) and Duel.GetMZoneCount(tp)>0 end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_GRAVE+LOCATION_REMOVED)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,nil,1,tp,LOCATION_MZONE)",
                "end",
                "function s.tr_op(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetMZoneCount(tp)<=0 then return end",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.tr_spfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil,e,tp)",
                "\tif g:GetCount()>0 and Duel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)~=0 then",
                "\t\tDuel.Destroy(g,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.tr_necon(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\treturn not e:GetHandler():IsStatus(STATUS_BATTLE_DESTROYED) and Duel.IsChainNegatable(ev) and rp~=tp and re:IsActiveType(TYPE_MONSTER)",
                "end",
                "function s.tr_netg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsDestructable() end",
                "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,e:GetHandler(),1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_NEGATE,eg,1,0,0)",
                "end",
                "function s.tr_neop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc,c=re:GetHandler(),e:GetHandler()",
                "\tlocal mmm=0",
                "\tlocal g=Group.FromCards(c)",
                "\tif Duel.IsExistingMatchingCard(aux.TRUE,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,c) and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tlocal g1=Duel.SelectMatchingCard(tp,aux.TRUE,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,1,c)",
                f"\t\tif g1:GetFirst():IsSetCard({_scode}) then mmm=1 end",
                "\t\tg:Merge(g1)",
                "\tend",
                "\tlocal num=Duel.Destroy(g,REASON_EFFECT)",
                "\tif num~=0 then",
                "\t\tif Duel.SendtoGrave(tc,REASON_EFFECT)~=0 and num==2 and mmm==1 and Duel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\t\tDuel.NegateActivation(ev)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _tax = (kind in ("spell", "trap")
                and "对方回合的准备阶段时才能发动" in (query or "")
                and "随机选择对方的1张手卡并确认" in (query or "")
                and "给与对方基本分1000分伤害" in (query or "")
                and "自己受到1000分伤害" in (query or ""))
        if _tax:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetHintTiming(TIMING_STANDBY_PHASE)")
            head.append("\te1:SetCondition(s.tx_condition)")
            head.append("\te1:SetTarget(s.tx_target)")
            head.append("\te1:SetOperation(s.tx_operation)")
            head.append("\tc:RegisterEffect(e1)")
            funcs += [
                "function s.tx_condition(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetCurrentPhase()==PHASE_STANDBY and Duel.GetTurnPlayer()~=tp",
                "end",
                "function s.tx_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetFieldGroupCount(1-tp,LOCATION_HAND,0)>0 end",
                "end",
                "function s.tx_operation(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetFieldGroupCount(1-tp,LOCATION_HAND,0)==0 then return end",
                "\tlocal g=Duel.GetFieldGroup(1-tp,LOCATION_HAND,0):RandomSelect(tp,1)",
                "\tlocal tc=g:GetFirst()",
                "\tDuel.ConfirmCards(tp,tc)",
                "\tDuel.ShuffleHand(1-tp)",
                "\tlocal code=tc:GetCode()",
                "\tlocal te1=Effect.CreateEffect(e:GetHandler())",
                "\tte1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\tte1:SetCode(EVENT_PHASE+PHASE_END)",
                "\tte1:SetCountLimit(1)",
                "\tte1:SetCondition(s.tx_damcon)",
                "\tte1:SetOperation(s.tx_damop)",
                "\tte1:SetLabel(0)",
                "\tte1:SetReset(RESET_PHASE+PHASE_END,2)",
                "\tDuel.RegisterEffect(te1,tp)",
                "\tlocal te2=Effect.CreateEffect(e:GetHandler())",
                "\tte2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\tte2:SetCode(EVENT_SUMMON_SUCCESS)",
                "\tte2:SetOperation(s.tx_damop2)",
                "\tte2:SetCountLimit(1)",
                "\tte2:SetLabelObject(te1)",
                "\tte2:SetLabel(code)",
                "\tte2:SetReset(RESET_PHASE+PHASE_END,2)",
                "\tDuel.RegisterEffect(te2,tp)",
                "\tlocal te3=Effect.CreateEffect(e:GetHandler())",
                "\tte3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\tte3:SetProperty(EFFECT_FLAG_DELAY)",
                "\tte3:SetCode(EVENT_CHAIN_SOLVING)",
                "\tte3:SetOperation(s.tx_damop3)",
                "\tte3:SetCountLimit(1)",
                "\tte3:SetLabelObject(te1)",
                "\tte3:SetLabel(code)",
                "\tte3:SetReset(RESET_PHASE+PHASE_END,2)",
                "\tDuel.RegisterEffect(te3,tp)",
                "end",
                "function s.tx_damcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetTurnPlayer()==tp and e:GetLabel()==0",
                "end",
                "function s.tx_damop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Damage(1-tp,1000,REASON_EFFECT)",
                "end",
                "function s.tx_damop2(e,tp,eg,ep,ev,re,r,rp)",
                "\tif eg:GetFirst():IsCode(e:GetLabel()) then",
                "\t\tDuel.Damage(tp,1000,REASON_EFFECT)",
                "\t\te:GetLabelObject():SetLabel(1)",
                "\tend",
                "end",
                "function s.tx_damop3(e,tp,eg,ep,ev,re,r,rp)",
                "\tif re:GetHandler():IsCode(e:GetLabel()) then",
                "\t\tDuel.Damage(tp,1000,REASON_EFFECT)",
                "\t\te:GetLabelObject():SetLabel(1)",
                "\tend",
                "end",
            ]
            idx += 1
            _skip_rest = True
            continue
        _whitescale = (kind in ("spell", "trap")
                       and "自己的墓地·除外状态有「红色龙鳞」、「黄色龙鳞」、「蓝色龙鳞」的场才能把这张卡发动" in (query or "")
                       and "那只怪兽攻击力上升1000" in (query or "")
                       and "不受这张卡以外的卡的效果影响" in (query or "")
                       and "选自己墓地·除外状态的「红色龙鳞」、「黄色龙鳞」、「蓝色龙鳞」各1张加入手卡" in (query or ""))
        if _whitescale:
            _scode = _series_code("沧吟星海") or "0x6dc1"
            _rc = _card_code("红色龙鳞") or 16324075
            _yc = _card_code("黄色龙鳞") or 16324080
            _bc = _card_code("蓝色龙鳞") or 16324085
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te0:SetCode(EFFECT_TRAP_ACT_IN_HAND)")
            head.append("\te0:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)")
            head.append("\te0:SetReset(RESET_EVENT+RESETS_STANDARD)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_ATKCHANGE)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.ws_actcon)")
            head.append("\te1:SetTarget(s.ws_atktg)")
            head.append("\te1:SetOperation(s.ws_atkop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOHAND)")
            head.append("\te2:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetRange(LOCATION_GRAVE)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCost(aux.bfgcost)")
            head.append("\te2:SetTarget(s.ws_thtg)")
            head.append("\te2:SetOperation(s.ws_thop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.ws_codefilter(c,code)",
                "\treturn c:IsCode(code)",
                "end",
                "function s.ws_actcon(e)",
                "\tlocal tp=e:GetHandlerPlayer()",
                f"\treturn Duel.IsExistingMatchingCard(s.ws_codefilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,{_rc})",
                f"\t\tand Duel.IsExistingMatchingCard(s.ws_codefilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,{_yc})",
                f"\t\tand Duel.IsExistingMatchingCard(s.ws_codefilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,{_bc})",
                "end",
                "function s.ws_atkfilter(c)",
                f"\treturn c:IsFaceup() and c:IsSetCard({_scode})",
                "end",
                "function s.ws_atktg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsControler(tp) and chkc:IsLocation(LOCATION_MZONE) and s.ws_atkfilter(chkc) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.ws_atkfilter,tp,LOCATION_MZONE,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tDuel.SelectTarget(tp,s.ws_atkfilter,tp,LOCATION_MZONE,0,1,1,nil)",
                "end",
                "function s.ws_atkop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif not tc or not tc:IsRelateToEffect(e) or not tc:IsFaceup() then return end",
                "\tlocal c=e:GetHandler()",
                "\tlocal ae1=Effect.CreateEffect(c)",
                "\tae1:SetType(EFFECT_TYPE_SINGLE)",
                "\tae1:SetCode(EFFECT_UPDATE_ATTACK)",
                "\tae1:SetValue(1000)",
                "\tae1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\ttc:RegisterEffect(ae1)",
                "\tlocal ae2=Effect.CreateEffect(c)",
                "\tae2:SetType(EFFECT_TYPE_SINGLE)",
                "\tae2:SetCode(EFFECT_INDESTRUCTABLE_BATTLE)",
                "\tae2:SetValue(1)",
                "\tae2:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\ttc:RegisterEffect(ae2)",
                "\tlocal ae3=Effect.CreateEffect(c)",
                "\tae3:SetType(EFFECT_TYPE_SINGLE)",
                "\tae3:SetCode(EFFECT_INDESTRUCTABLE_EFFECT)",
                "\tae3:SetValue(1)",
                "\tae3:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\ttc:RegisterEffect(ae3)",
                "\tlocal ae4=Effect.CreateEffect(c)",
                "\tae4:SetType(EFFECT_TYPE_SINGLE)",
                "\tae4:SetCode(EFFECT_IMMUNE_EFFECT)",
                "\tae4:SetValue(function(e,te) return te:GetOwner()~=e:GetOwner() end)",
                "\tae4:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\ttc:RegisterEffect(ae4)",
                "end",
                "function s.ws_thfilter(c,code)",
                "\treturn c:IsCode(code) and c:IsAbleToHand()",
                "end",
                "function s.ws_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                f"\t\treturn Duel.IsExistingMatchingCard(s.ws_thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,{_rc})",
                f"\t\t\tand Duel.IsExistingMatchingCard(s.ws_thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,{_yc})",
                f"\t\t\tand Duel.IsExistingMatchingCard(s.ws_thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,{_bc})",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,3,tp,LOCATION_GRAVE+LOCATION_REMOVED)",
                "end",
                "function s.ws_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Group.CreateGroup()",
                f"\tlocal codes={{{_rc},{_yc},{_bc}}}",
                "\tfor _,code in ipairs(codes) do",
                "\t\tif Duel.IsExistingMatchingCard(s.ws_thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,code) then",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\t\tlocal sg=Duel.SelectMatchingCard(tp,s.ws_thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil,code)",
                "\t\t\tg:Merge(sg)",
                "\t\tend",
                "\tend",
                "\tif #g==0 then return end",
                "\tlocal ct=Duel.SendtoHand(g,nil,REASON_EFFECT)",
                "\tif ct>0 then",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\t\tlocal ae1=Effect.CreateEffect(e:GetHandler())",
                "\t\tae1:SetType(EFFECT_TYPE_FIELD)",
                "\t\tae1:SetCode(EFFECT_CANNOT_ACTIVATE)",
                "\t\tae1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\t\tae1:SetTargetRange(1,0)",
                "\t\tae1:SetValue(s.ws_aclimit)",
                "\t\tae1:SetReset(RESET_PHASE+PHASE_END)",
                "\t\tDuel.RegisterEffect(ae1,tp)",
                "\tend",
                "end",
                "function s.ws_aclimit(e,re,tp)",
                "\tlocal rc=re:GetHandler()",
                f"\treturn rc:IsCode({_rc},{_yc},{_bc})",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _redscale = (kind in ("spell", "trap")
                     and "这个卡名在规则上也当作「沧吟星海」卡使用" in (query or "")
                     and "那只怪兽的攻击力上升500" in (query or "")
                     and "那只怪兽的攻击力变成原本攻击力" in (query or "")
                     and "从自己卡组·除外状态把「黄色龙鳞」、「蓝色龙鳞」、「白色龙鳞」之内的1张加入手卡" in (query or ""))
        if _redscale:
            _scode = _series_code("沧吟星海") or "0x6dc1"
            _r1 = _card_code("黄色龙鳞") or 16324080
            _r2 = _card_code("蓝色龙鳞") or 16324085
            _r3 = _card_code("白色龙鳞") or 16324090
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_ATKCHANGE)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.rs_atktg)")
            head.append("\te1:SetOperation(s.rs_atkop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te2:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetRange(LOCATION_GRAVE)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCost(s.rs_thcost)")
            head.append("\te2:SetTarget(s.rs_thtg)")
            head.append("\te2:SetOperation(s.rs_thop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.rs_atkfilter(c)",
                "\treturn c:IsFaceup() and c:GetAttack()~=c:GetBaseAttack()",
                "end",
                "function s.rs_atktg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                f"\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and chkc:IsSetCard({_scode}) end",
                f"\tif chk==0 then return Duel.IsExistingTarget(Card.IsSetCard,tp,LOCATION_MZONE,0,1,nil,{_scode}) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                f"\tDuel.SelectTarget(tp,Card.IsSetCard,tp,LOCATION_MZONE,0,1,1,nil,{_scode})",
                "end",
                "function s.rs_atkop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif not tc or not tc:IsRelateToEffect(e) or not tc:IsFaceup() then return end",
                "\tlocal ae1=Effect.CreateEffect(e:GetHandler())",
                "\tae1:SetType(EFFECT_TYPE_SINGLE)",
                "\tae1:SetCode(EFFECT_UPDATE_ATTACK)",
                "\tae1:SetValue(500)",
                "\tae1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,2)",
                "\ttc:RegisterEffect(ae1)",
                "\tlocal ae2=Effect.CreateEffect(e:GetHandler())",
                "\tae2:SetType(EFFECT_TYPE_SINGLE)",
                "\tae2:SetCode(EFFECT_INDESTRUCTABLE_BATTLE)",
                "\tae2:SetValue(1)",
                "\tae2:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,2)",
                "\ttc:RegisterEffect(ae2)",
                "\tif Duel.IsExistingMatchingCard(s.rs_atkfilter,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil) and Duel.SelectYesNo(tp,aux.Stringid(id,2)) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_FACEUP)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,s.rs_atkfilter,tp,LOCATION_MZONE,LOCATION_MZONE,1,1,nil)",
                "\t\tlocal ac=g:GetFirst()",
                "\t\tif ac then",
                "\t\t\tlocal ae3=Effect.CreateEffect(e:GetHandler())",
                "\t\t\tae3:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\tae3:SetCode(EFFECT_SET_ATTACK_FINAL)",
                "\t\t\tae3:SetValue(ac:GetBaseAttack())",
                "\t\t\tae3:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_DISABLE)",
                "\t\t\tac:RegisterEffect(ae3)",
                "\t\tend",
                "\tend",
                "end",
                "function s.rs_thfilter(c)",
                f"\treturn (c:IsCode({_r1}) or c:IsCode({_r2}) or c:IsCode({_r3})) and c:IsAbleToHand()",
                "end",
                "function s.rs_thcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsAbleToRemoveAsCost() end",
                "\tDuel.Remove(c,POS_FACEUP,REASON_COST)",
                "end",
                "function s.rs_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.rs_thfilter,tp,LOCATION_DECK+LOCATION_REMOVED,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK+LOCATION_REMOVED)",
                "end",
                "function s.rs_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.rs_thfilter,tp,LOCATION_DECK+LOCATION_REMOVED,0,1,1,nil)",
                "\tif #g>0 then",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _cangming = (kind in ("spell", "trap")
                     and "每次速攻魔法的效果发动" in (query or "")
                     and "自己场上的「沧吟星海」怪兽的攻击力·守备力上升" in (query or "")
                     and "1回合各有1次不会被战斗·效果破坏" in (query or ""))
        if _cangming:
            _scode = _series_code("沧吟星海") or "0x6dc1"
            head.append("\tc:SetUniqueOnField(1,0,id)")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)")
            head.append("\te1:SetCode(EVENT_CHAINING)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetOperation(aux.chainreg)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCode(EVENT_CHAIN_SOLVED)")
            head.append("\te2:SetOperation(s.cm_atkop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te3:SetProperty(EFFECT_FLAG_SET_AVAILABLE)")
            head.append("\te3:SetCode(EFFECT_INDESTRUCTABLE_COUNT)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetTargetRange(LOCATION_MZONE,0)")
            head.append("\te3:SetTarget(s.cm_indtg)")
            head.append("\te3:SetValue(s.cm_indct)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.cm_atkfilter(c)",
                f"\treturn c:IsFaceup() and c:IsSetCard({_scode})",
                "end",
                "function s.cm_atkop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not re or not re:IsActiveType(TYPE_SPELL) then return end",
                "\tlocal rc=re:GetHandler()",
                "\tif not rc or not rc:IsType(TYPE_QUICKPLAY) then return end",
                "\tlocal g=Duel.GetMatchingGroup(s.cm_atkfilter,tp,LOCATION_MZONE,0,nil)",
                "\tfor tc in aux.Next(g) do",
                "\t\tlocal ae1=Effect.CreateEffect(c)",
                "\t\tae1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\tae1:SetCode(EFFECT_UPDATE_ATTACK)",
                "\t\tae1:SetValue(200)",
                "\t\tae1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(ae1)",
                "\t\tlocal ae2=ae1:Clone()",
                "\t\tae2:SetCode(EFFECT_UPDATE_DEFENSE)",
                "\t\ttc:RegisterEffect(ae2)",
                "\tend",
                "end",
                "function s.cm_indtg(e,c)",
                f"\treturn c:IsFaceup() and c:IsSetCard({_scode})",
                "end",
                "function s.cm_indct(e,re,r,rp)",
                "\tif bit.band(r,REASON_BATTLE+REASON_EFFECT)~=0 then",
                "\t\treturn 1",
                "\telse",
                "\t\treturn 0",
                "\tend",
                "end",
            ]
            idx += 1
            _skip_rest = True
            continue
        _wanderer = (kind in ("spell", "trap")
                     and "作为这张卡发动时的效果处理，可以从卡组把1张有「宿命重缚的不死剑士」卡名记述的怪兽特殊召唤" in (query or "")
                     and "那其中1只怪兽或者自己场上1只怪兽送去墓地" in (query or ""))
        if _wanderer:
            _wcode = _card_code("宿命重缚的不死剑士") or 16821001
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_SEARCH)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append("\te1:SetOperation(s.w_activate)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOGRAVE+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY+EFFECT_FLAG_DAMAGE_STEP)")
            head.append("\te2:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\te2:SetRange(LOCATION_FZONE)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCondition(s.w_tgcon)")
            head.append("\te2:SetTarget(s.w_tgtg)")
            head.append("\te2:SetOperation(s.w_tgop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.w_spfilter(c,e,tp)",
                f"\treturn aux.IsCodeListed(c,{_wcode}) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.w_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tif not e:GetHandler():IsRelateToEffect(e) then return end",
                "\tlocal g=Duel.GetMatchingGroup(s.w_spfilter,tp,LOCATION_DECK,0,nil,e,tp)",
                "\tif #g>0 and Duel.SelectYesNo(tp,aux.Stringid(id,2)) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\t\tlocal sg=g:Select(tp,1,1,nil)",
                "\t\tDuel.SpecialSummon(sg,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.w_tgcon(e,tp,eg,ep,ev,re,r,rp)",
                f"\treturn Duel.IsExistingMatchingCard(Card.IsCode,tp,LOCATION_MZONE+LOCATION_GRAVE,0,1,nil,{_wcode})",
                "end",
                "function s.w_tgtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return eg:IsExists(Card.IsAbleToGrave,1,nil) or Duel.IsExistingMatchingCard(Card.IsAbleToGrave,tp,LOCATION_MZONE,0,1,nil) end",
                "\tDuel.SetTargetCard(eg)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,eg,1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,eg,1,0,0)",
                "end",
                "function s.w_tgop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.GetChainInfo(0,CHAININFO_TARGET_CARDS):Filter(Card.IsRelateToEffect,nil,e)",
                "\tlocal g2=Duel.GetMatchingGroup(Card.IsAbleToGrave,tp,LOCATION_MZONE,0,nil)",
                "\tg:Merge(g2)",
                "\tif #g==0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal tg=g:Select(tp,1,1,nil)",
                "\tlocal tc=tg:GetFirst()",
                "\tif tc and Duel.SendtoGrave(tc,REASON_EFFECT)~=0 and tc:IsLocation(LOCATION_GRAVE) then",
                "\t\tif Duel.GetLocationCount(tc:GetOwner(),LOCATION_MZONE)>0",
                "\t\t\tand tc:IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEUP,tc:GetOwner()) then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.SpecialSummon(tc,0,tp,tc:GetOwner(),false,false,POS_FACEUP)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _bsword2 = (kind in ("spell", "trap")
                     and "自己的「君王之剑衍生物」进行战斗的场合，对方直到伤害步骤结束时效果不能发动" in (query or "")
                     and "自己场上的通常怪兽在同一战斗阶段可以攻击2次" in (query or "")
                     and "以永续魔法卡以外的1张「君王之剑」卡为对象才能发动" in (query or "")
                     and "那张卡回到手卡" in (query or ""))
        if _bsword2:
            _scode = _series_code("君王之剑") or "0x9cc"
            _cid = _card_code("君王之剑-剑圣") or 86868617
            _tok = _card_code("君王之剑衍生物") or 86868604
            head.append("\t-- 基础发动效果")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\t-- 效果1：衍生物战斗时对方直到伤害步骤结束时不能发动效果")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te1:SetCode(EFFECT_CANNOT_ACTIVATE)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetTargetRange(0,1)")
            head.append("\te1:SetValue(1)")
            head.append("\te1:SetCondition(s.actcon)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\t-- 效果2：自己场上的通常怪兽同一战斗阶段可攻击2次")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_EXTRA_ATTACK)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetTargetRange(LOCATION_MZONE,0)")
            head.append("\te2:SetTarget(s.normaltg)")
            head.append("\te2:SetValue(1)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\t-- 效果3：墓地除外，把永续魔法以外的「君王之剑」卡加入手卡（决斗1次）")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,0))")
            head.append("\te3:SetCategory(CATEGORY_TOHAND)")
            head.append("\te3:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te3:SetRange(LOCATION_GRAVE)")
            head.append("\te3:SetCountLimit(1,id+EFFECT_COUNT_CODE_DUEL)")
            head.append("\te3:SetCost(aux.bfgcost)")
            head.append("\te3:SetTarget(s.thtg)")
            head.append("\te3:SetOperation(s.thop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.normaltg(e,c)",
                "\treturn c:IsType(TYPE_NORMAL)",
                "end",
                "function s.actcon(e)",
                "\tlocal a=Duel.GetAttacker()",
                "\tlocal d=Duel.GetAttackTarget()",
                f"\treturn (a and a:IsControler(e:GetHandlerPlayer()) and a:IsCode({_tok}))",
                f"\t\tor (d and d:IsControler(e:GetHandlerPlayer()) and d:IsCode({_tok}))",
                "end",
                "function s.thfilter(c)",
                f"\treturn c:IsSetCard({_scode}) and c:IsAbleToHand()",
                f"\t\tand not c:IsCode({_cid})",
                "\t\tand not (c:IsType(TYPE_SPELL) and c:IsType(TYPE_CONTINUOUS))",
                "end",
                "function s.thtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_GRAVE+LOCATION_REMOVED) and chkc:IsControler(tp) and s.thfilter(chkc) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectTarget(tp,s.thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,g,1,0,0)",
                "end",
                "function s.thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc:IsRelateToEffect(e) then",
                "\t\tDuel.SendtoHand(tc,nil,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _armed_transport = (kind not in ("spell", "trap")
                            and "这张卡召唤·特殊召唤成功的场合才能发动。从卡组把1只这个卡名以外的等级4以下的「异械教国」怪兽在自己场上特殊召唤" in (query or "")
                            and "这个效果发动后，自己直到回合结束时不是风属性·机械族怪兽不能特殊召唤" in (query or "")
                            and "这个回合的战斗阶段，这张卡只有1次不会被战斗破坏" in (query or "")
                            and "手卡·墓地的这张卡在自己场上特殊召唤" in (query or "")
                            and "这个回合的战斗阶段，这张卡可以作2次攻击" in (query or ""))
        if _armed_transport:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te1:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te1:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DELAY)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.at_tg)")
            head.append("\te1:SetOperation(s.at_op)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=e1:Clone()")
            head.append("\te2:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetCode(EVENT_PRE_DAMAGE_CALCULATE)")
            head.append("\te3:SetRange(LOCATION_HAND+LOCATION_GRAVE)")
            head.append("\te3:SetCountLimit(1,30553004)")
            head.append("\te3:SetCondition(s.at_dcon)")
            head.append("\te3:SetTarget(s.at_dtg)")
            head.append("\te3:SetOperation(s.at_dop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.at_filter(c,e,tp)",
                "\treturn c:IsSetCard(0x303) and c:IsCanBeSpecialSummoned(e,0,tp,false,false) and not c:IsCode(id) and c:IsLevelBelow(4)",
                "end",
                "function s.at_tg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.at_filter,tp,LOCATION_DECK,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.at_op(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.at_filter,tp,LOCATION_DECK,0,1,1,nil,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "\tlocal e0=Effect.CreateEffect(c)",
                "\te0:SetType(EFFECT_TYPE_SINGLE)",
                "\te0:SetCode(EFFECT_INDESTRUCTABLE_COUNT)",
                "\te0:SetCountLimit(1)",
                "\te0:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\te0:SetCondition(s.at_indcon)",
                "\te0:SetValue(s.at_indct)",
                "\tc:RegisterEffect(e0)",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetTarget(s.at_splimit)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tlocal e2=e1:Clone()",
                "\te2:SetCode(EFFECT_CANNOT_SUMMON)",
                "\tDuel.RegisterEffect(e2,tp)",
                "end",
                "function s.at_splimit(e,c)",
                "\treturn not (c:IsAttribute(ATTRIBUTE_WIND) and c:IsRace(RACE_MACHINE))",
                "end",
                "function s.at_indcon(e,c)",
                "\tlocal ph=Duel.GetCurrentPhase()",
                "\treturn ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE",
                "end",
                "function s.at_indct(e,re,r,rp)",
                "\treturn bit.band(r,REASON_BATTLE)~=0",
                "end",
                "function s.at_dcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal a=Duel.GetAttacker()",
                "\tlocal d=Duel.GetAttackTarget()",
                "\treturn (a and a:IsControler(tp) and a:IsSetCard(0x303)) or (d and d:IsControler(tp) and d:IsFaceup() and d:IsSetCard(0x303))",
                "end",
                "function s.at_dtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false) and Duel.GetMZoneCount(tp)>0 end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                "function s.at_dop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not c:IsRelateToEffect(e) or Duel.GetMZoneCount(tp)<=0 then return end",
                "\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "\tlocal e4=Effect.CreateEffect(c)",
                "\te4:SetCode(EFFECT_EXTRA_ATTACK)",
                "\te4:SetType(EFFECT_TYPE_SINGLE)",
                "\te4:SetValue(1)",
                "\te4:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\tc:RegisterEffect(e4)",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _ribbon_field = (kind in ("spell", "trap")
                         and "作为这张卡发动时的效果处理，可以从自己额外卡组表侧表示的卡中选最多3只灵摆怪兽回到卡组" in (query or "")
                         and "自己两边的灵摆区域的卡刻度相同或者相差1的场合" in (query or "")
                         and "自己把「色带」怪兽召唤·特殊召唤·反转召唤的场合才能发动" in (query or ""))
        if _ribbon_field:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TODECK+CATEGORY_DRAW)")
            head.append("\te2:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetCondition(s.rf_drcon)")
            head.append("\te2:SetOperation(s.rf_drop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,5))")
            head.append("\te3:SetCategory(CATEGORY_DESTROY+CATEGORY_TOHAND)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DELAY)")
            head.append("\te3:SetCountLimit(1,15010065)")
            head.append("\te3:SetCondition(s.rf_descon)")
            head.append("\te3:SetOperation(s.rf_desop)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=e3:Clone()")
            head.append("\te4:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e4)")
            head.append("\tlocal e5=e3:Clone()")
            head.append("\te5:SetCode(EVENT_FLIP_SUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e5)")
            funcs += [
                "function s.rf_drfilter(c)",
                "\treturn c:IsType(TYPE_PENDULUM) and c:IsFaceup() and c:IsAbleToDeck()",
                "end",
                "function s.rf_c3filter(c)",
                "\treturn c:IsType(TYPE_PENDULUM) and c:IsFaceup()",
                "end",
                "function s.rf_drcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.IsExistingMatchingCard(s.rf_drfilter,e:GetHandlerPlayer(),LOCATION_EXTRA,0,1,nil)",
                "end",
                "function s.rf_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ag=Duel.SelectMatchingCard(e:GetHandlerPlayer(),s.rf_drfilter,e:GetHandlerPlayer(),LOCATION_EXTRA,0,1,3,nil)",
                "\tif ag:GetCount()~=0 then",
                "\t\tDuel.SendtoDeck(ag,nil,1,REASON_EFFECT)",
                "\t\tDuel.ShuffleDeck(e:GetHandlerPlayer())",
                "\t\tDuel.BreakEffect()",
                "\t\tlocal g=Duel.GetMatchingGroup(s.rf_c3filter,e:GetHandlerPlayer(),LOCATION_PZONE,0,nil)",
                "\t\tif g:GetCount()==2 then",
                "\t\t\tlocal cc=g:GetFirst()",
                "\t\t\tlocal lsc=cc:GetLeftScale()",
                "\t\t\tlocal dc=g:GetNext()",
                "\t\t\tlocal l2sc=dc:GetLeftScale()",
                "\t\t\tif (lsc==l2sc or lsc==l2sc-1 or lsc==l2sc+1) and Duel.SelectYesNo(tp,aux.Stringid(id,2)) and Duel.IsPlayerCanDraw(e:GetHandlerPlayer(),2) then",
                "\t\t\t\tDuel.Draw(e:GetHandlerPlayer(),2,REASON_EFFECT)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "end",
                "function s.rf_desfilter(c,tp)",
                "\treturn c:IsFaceup() and c:IsSetCard(0xf33) and c:IsType(TYPE_MONSTER) and c:IsType(TYPE_PENDULUM) and c:IsControler(tp) and c:IsDestructable()",
                "end",
                "function s.rf_descon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(s.rf_desfilter,1,nil,tp)",
                "end",
                "function s.rf_desop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.SelectMatchingCard(e:GetHandlerPlayer(),s.rf_desfilter,e:GetHandlerPlayer(),LOCATION_ONFIELD,0,1,1,nil,e:GetHandlerPlayer())",
                "\tif g:GetCount()~=0 then",
                "\t\tDuel.Destroy(g,REASON_EFFECT)",
                "\t\tDuel.BreakEffect()",
                "\t\tlocal tc=g:GetFirst()",
                "\t\tif ((not Duel.CheckLocation(tp,LOCATION_PZONE,0) and not Duel.CheckLocation(tp,LOCATION_PZONE,1)) and tc:IsAbleToHand()) then",
                "\t\t\tDuel.SendtoHand(tc,nil,REASON_EFFECT)",
                "\t\tend",
                "\t\tif ((Duel.CheckLocation(tp,LOCATION_PZONE,0) or Duel.CheckLocation(tp,LOCATION_PZONE,1)) and not tc:IsAbleToHand()) then",
                "\t\t\tDuel.MoveToField(tc,tp,tp,LOCATION_PZONE,POS_FACEUP,true)",
                "\t\tend",
                "\t\tif ((Duel.CheckLocation(tp,LOCATION_PZONE,0) or Duel.CheckLocation(tp,LOCATION_PZONE,1)) and tc:IsAbleToHand() and Duel.SelectOption(tp,aux.Stringid(id,3),aux.Stringid(id,4))==1) then",
                "\t\t\tDuel.SendtoHand(tc,nil,REASON_EFFECT)",
                "\t\telse",
                "\t\t\tDuel.MoveToField(tc,tp,tp,LOCATION_PZONE,POS_FACEUP,true)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _memory_balance = (kind in ("spell", "trap")
                           and "从场上把1张「记忆」卡送去墓地" in (query or "")
                           and "回到卡组最上面或者卡组最下面" in (query or "")
                           and "对方连锁自己的效果文本有「记忆」记述的卡的效果的发动把效果发动时" in (query or "")
                           and "把手卡·墓地的这张卡除外才能发动。那个效果无效并回到持有者卡组" in (query or ""))
        if _memory_balance:
            head.append("\taux.AddCodeList(c,0x1f4,0x1f4e)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_TODECK+CATEGORY_DRAW)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te1:SetHintTiming(0,TIMING_DRAW_PHASE)")
            head.append("\te1:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append("\te1:SetTarget(s.mem_target)")
            head.append("\te1:SetOperation(s.mem_activate)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_DISABLE+CATEGORY_TODECK)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetCode(EVENT_CHAINING)")
            head.append("\te2:SetRange(LOCATION_GRAVE+LOCATION_HAND)")
            head.append("\te2:SetCountLimit(1,id+1+EFFECT_COUNT_CODE_DUEL)")
            head.append("\te2:SetCondition(s.mem_discon)")
            head.append("\te2:SetCost(aux.bfgcost)")
            head.append("\te2:SetTarget(s.mem_distg)")
            head.append("\te2:SetOperation(s.mem_disop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.mem_cfilter(c)",
                "\treturn c:IsFaceup() and c:IsAbleToGrave() and c:IsSetCard(0x1f4)",
                "end",
                "function s.mem_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(Card.IsAbleToDeck,tp,LOCATION_HAND,LOCATION_HAND,1,nil)",
                "\t\tand Duel.IsExistingMatchingCard(s.mem_cfilter,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,e:GetHandler(),tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,nil,1,tp,LOCATION_HAND)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DRAW,nil,0,tp,1)",
                "end",
                "function s.mem_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tg=Duel.SelectMatchingCard(tp,s.mem_cfilter,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,1,e:GetHandler(),tp)",
                "\tlocal tc=tg:GetFirst()",
                "\tlocal tgp=tc:GetOwner()",
                "\tif Duel.SendtoGrave(tc,REASON_EFFECT)~=0 then",
                "\t\tlocal dg=Duel.SelectMatchingCard(tp,Card.IsAbleToDeck,tp,LOCATION_HAND+LOCATION_ONFIELD,LOCATION_HAND+LOCATION_ONFIELD,1,1,nil)",
                "\t\tlocal tc2=dg:GetFirst()",
                "\t\tlocal tgp2=tc2:GetOwner()",
                "\t\tlocal opt=Duel.SelectOption(tp,aux.Stringid(id,0),aux.Stringid(id,1))",
                "\t\tif opt==0 then",
                "\t\t\tDuel.SendtoDeck(tc2,nil,SEQ_DECKTOP,REASON_EFFECT)",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.Draw(tgp,1,REASON_EFFECT)",
                "\t\t\tDuel.Draw(tgp2,1,REASON_EFFECT)",
                "\t\telse",
                "\t\t\tDuel.SendtoDeck(tc2,nil,SEQ_DECKBOTTOM,REASON_EFFECT)",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.Draw(tgp,1,REASON_EFFECT)",
                "\t\t\tDuel.Draw(tgp2,1,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
                "function s.mem_discon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ct1=Duel.GetFieldGroupCount(tp,LOCATION_ONFIELD,0)",
                "\tlocal ct2=Duel.GetFieldGroupCount(tp,0,LOCATION_ONFIELD)",
                "\tif ct1>=ct2 then return false end",
                "\tif not Duel.IsChainDisablable(ev) or rp~=1-tp then return false end",
                "\tlocal te,p=Duel.GetChainInfo(ev-1,CHAININFO_TRIGGERING_EFFECT,CHAININFO_TRIGGERING_PLAYER)",
                "\tif not te or p~=tp then return false end",
                "\tlocal tc=te:GetHandler()",
                "\treturn aux.IsCodeListed(tc,0x1f4e)",
                "end",
                "function s.mem_distg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal rc=re:GetHandler()",
                "\tif chk==0 then return (not rc:IsRelateToEffect(re) or rc:IsAbleToDeck()) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_MZONE)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DISABLE,eg,1,0,0)",
                "\tif rc:IsRelateToEffect(re) then",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_TODECK,eg,1,0,0)",
                "\tend",
                "\tif re:GetActivateLocation()==LOCATION_GRAVE then",
                "\t\te:SetCategory(e:GetCategory()|CATEGORY_GRAVE_ACTION)",
                "\telse",
                "\t\te:SetCategory(e:GetCategory()&~CATEGORY_GRAVE_ACTION)",
                "\tend",
                "end",
                "function s.mem_disop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.NegateEffect(ev) and re:GetHandler():IsRelateToEffect(re) then",
                "\t\tDuel.SendtoDeck(eg,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _arma_summon = (kind in ("spell", "trap")
                        and "魔法·陷阱卡的效果发动时或怪兽召唤·特殊召唤成功的场合才能发动。那些卡的效果无效化，从手卡·墓地把1只「创衍秘器」怪兽特殊召唤" in (query or "")
                        and "把墓地的这张卡除外才能发动。在自己场上把1只「创衍秘器衍生物」" in (query or "")
                        and "这个效果发动后，直到回合结束时自己不是机械族·炎属性怪兽不能从额外卡组特殊召唤" in (query or ""))
        if _arma_summon:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_DESTROY+CATEGORY_REMOVE)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.as_target)")
            head.append("\te1:SetOperation(s.as_activate)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=e1:Clone()")
            head.append("\te2:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,1))")
            head.append("\te3:SetCategory(CATEGORY_NEGATE+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te3:SetCode(EVENT_CHAINING)")
            head.append("\te3:SetCountLimit(1,id)")
            head.append("\te3:SetCondition(s.as_con)")
            head.append("\te3:SetTarget(s.as_target)")
            head.append("\te3:SetOperation(s.as_activate)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetDescription(aux.Stringid(id,1))")
            head.append("\te4:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_TOKEN)")
            head.append("\te4:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te4:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te4:SetRange(LOCATION_GRAVE)")
            head.append("\te4:SetCountLimit(1,id+1000)")
            head.append("\te4:SetTarget(s.as_tk_target)")
            head.append("\te4:SetCost(aux.bfgcost)")
            head.append("\te4:SetOperation(s.as_tk_op)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.as_con(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn re:IsActiveType(TYPE_SPELL+TYPE_TRAP)",
                "end",
                "function s.as_filter(c,e,tp)",
                "\treturn c:IsSetCard(0x304) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.as_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.as_filter,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_NEGATE,eg,1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_HAND+LOCATION_GRAVE)",
                "end",
                "function s.as_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tn=eg:GetFirst()",
                "\twhile tn do",
                "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_DISABLE)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttn:RegisterEffect(e1)",
                "\t\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te2:SetCode(EFFECT_DISABLE_EFFECT)",
                "\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttn:RegisterEffect(e2)",
                "\t\ttn=eg:GetNext()",
                "\tend",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.as_filter,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,1,nil,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.as_tk_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsPlayerCanSpecialSummonMonster(tp,30553107,0x304,0x4011,400,400,4,RACE_MACHINE,ATTRIBUTE_FIRE) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOKEN,nil,1,0,0)",
                "end",
                "function s.as_tk_op(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ft=Duel.GetLocationCount(tp,LOCATION_MZONE)",
                "\tif ft>0 and Duel.IsPlayerCanSpecialSummonMonster(tp,30553107,0x304,0x4011,400,400,4,RACE_MACHINE,ATTRIBUTE_FIRE) then",
                "\t\tlocal token=Duel.CreateToken(tp,30553107)",
                "\t\tDuel.SpecialSummon(token,0,tp,tp,false,false,POS_FACEUP)",
                "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\te1:SetType(EFFECT_TYPE_FIELD)",
                "\t\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\t\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\t\te1:SetTargetRange(1,0)",
                "\t\te1:SetTarget(s.as_splimit)",
                "\t\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\t\tDuel.RegisterEffect(e1,tp)",
                "\tend",
                "end",
                "function s.as_splimit(e,c)",
                "\treturn not (c:IsRace(RACE_MACHINE) and c:IsAttribute(ATTRIBUTE_FIRE)) and c:IsLocation(LOCATION_EXTRA)",
                "end",
            ]
            idx += 4
            _skip_rest = True
            continue
        _arma_edict = (kind in ("spell", "trap")
                       and "1回合1次，自己的主要阶段以及战斗阶段才能发动。选自己手卡·场上1张卡送去墓地，从卡组把1只「异械教国」怪兽加入手卡" in (query or "")
                       and "自己场上的「异械教国」怪兽进行战斗的伤害计算开始时才能发动。手卡·墓地的这张卡在自己场上发动。那之后，选对方场上1张卡除外" in (query or ""))
        if _arma_edict:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_END_PHASE)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,0))")
            head.append("\te2:SetCategory(CATEGORY_SEARCH+CATEGORY_TOHAND+CATEGORY_TOGRAVE)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te2:SetCountLimit(1)")
            head.append("\te2:SetCondition(s.ev_descon)")
            head.append("\te2:SetTarget(s.ev_destg)")
            head.append("\te2:SetOperation(s.ev_desop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_REMOVE)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetCode(EVENT_PRE_DAMAGE_CALCULATE)")
            head.append("\te3:SetRange(LOCATION_HAND+LOCATION_GRAVE)")
            head.append("\te3:SetCountLimit(1,id)")
            head.append("\te3:SetCondition(s.ev_drcon)")
            head.append("\te3:SetTarget(s.ev_drtg)")
            head.append("\te3:SetOperation(s.ev_drop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.ev_descon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ph=Duel.GetCurrentPhase()",
                "\treturn Duel.GetTurnPlayer()==tp and (ph==PHASE_MAIN1 or (ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE) or ph==PHASE_MAIN2)",
                "end",
                "function s.ev_filter(c)",
                "\treturn c:IsSetCard(0x303) and c:IsType(TYPE_MONSTER) and c:IsAbleToHand()",
                "end",
                "function s.ev_destg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(aux.TRUE,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,nil)",
                "\t\tand Duel.IsExistingMatchingCard(s.ev_filter,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,tp,LOCATION_HAND+LOCATION_ONFIELD)",
                "end",
                "function s.ev_desop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not c:IsRelateToEffect(e) then return end",
                "\tlocal g1=Duel.SelectMatchingCard(tp,aux.TRUE,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,1,nil)",
                "\tif g1:GetCount()>0 and Duel.SendtoGrave(g1,REASON_EFFECT)~=0 and Duel.IsExistingMatchingCard(s.ev_filter,tp,LOCATION_DECK,0,1,nil) then",
                "\t\tlocal g2=Duel.SelectMatchingCard(tp,s.ev_filter,tp,LOCATION_DECK,0,1,1,nil)",
                "\t\tDuel.SendtoHand(g2,tp,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g2)",
                "\tend",
                "end",
                "function s.ev_drcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal a=Duel.GetAttacker()",
                "\tlocal d=Duel.GetAttackTarget()",
                "\treturn (a and a:IsControler(tp) and a:IsSetCard(0x303)) or (d and d:IsControler(tp) and d:IsFaceup() and d:IsSetCard(0x303))",
                "end",
                "function s.ev_drtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_SZONE)>0 and not e:GetHandler():IsForbidden() and Duel.IsExistingMatchingCard(Card.IsAbleToRemove,tp,0,LOCATION_ONFIELD,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,nil,1,1-tp,LOCATION_ONFIELD)",
                "end",
                "function s.ev_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not c:IsRelateToEffect(e) or Duel.GetLocationCount(tp,LOCATION_SZONE)<=0 then return end",
                "\tif Duel.MoveToField(c,tp,tp,LOCATION_SZONE,POS_FACEUP,true) then",
                "\t\tlocal te=c:GetActivateEffect()",
                "\t\tlocal tep=c:GetControler()",
                "\t\tlocal cost=te:GetCost()",
                "\t\tif cost then cost(te,tep,eg,ep,ev,re,r,rp,1) end",
                "\t\tif Duel.IsExistingMatchingCard(Card.IsAbleToRemove,tp,0,LOCATION_ONFIELD,1,nil) then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tlocal g=Duel.SelectMatchingCard(tp,Card.IsAbleToRemove,tp,0,LOCATION_ONFIELD,1,1,nil)",
                "\t\t\tDuel.Remove(g,POS_FACEUP,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _insect_field = (kind in ("spell", "trap")
                         and "自己场上的「虫融姬战国」怪兽攻击力上升场上的昆虫族数量×200" in (query or "")
                         and "把「虫融姬战国」融合怪兽所决定的融合素材从自己手卡以及墓地的卡中返回卡组·额外卡组才能发动" in (query or ""))
        if _insect_field:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_UPDATE_ATTACK)")
            head.append("\te2:SetRange(LOCATION_FZONE)")
            head.append("\te2:SetTargetRange(LOCATION_MZONE,0)")
            head.append("\te2:SetTarget(aux.TargetBoolFunction(Card.IsSetCard,0x8cdd))")
            head.append("\te2:SetValue(s.ins_atkval)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_FUSION_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te3:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te3:SetHintTiming(0,TIMING_END_PHASE)")
            head.append("\te3:SetRange(LOCATION_FZONE)")
            head.append("\te3:SetCountLimit(1)")
            head.append("\te3:SetTarget(s.ins_fustg)")
            head.append("\te3:SetOperation(s.ins_fusop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.ins_atkfilter(c)",
                "\treturn c:IsFaceup() and c:IsRace(RACE_INSECT)",
                "end",
                "function s.ins_atkval(e,tp)",
                "\treturn Duel.GetMatchingGroupCount(s.ins_atkfilter,e:GetHandlerPlayer(),LOCATION_MZONE,LOCATION_MZONE,nil)*200",
                "end",
                "function s.ins_filter2(c,e,tp,m,f,chkf)",
                "\treturn c:IsSetCard(0x8cdd) and c:IsType(TYPE_FUSION) and (not f or f(c))",
                "\t\tand c:IsCanBeSpecialSummoned(e,SUMMON_TYPE_FUSION,tp,false,false) and c:CheckFusionMaterial(m,nil,chkf)",
                "end",
                "function s.ins_fustg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\tlocal chkf=tp",
                "\t\tlocal mg1=Duel.GetFusionMaterial(tp,LOCATION_GRAVE+LOCATION_HAND):Filter(Card.IsAbleToDeckOrExtraAsCost,nil)",
                "\t\tlocal res=Duel.IsExistingMatchingCard(s.ins_filter2,tp,LOCATION_EXTRA,0,1,nil,e,tp,mg1,nil,chkf)",
                "\t\tif not res then",
                "\t\t\tlocal ce=Duel.GetChainMaterial(tp)",
                "\t\t\tif ce~=nil then",
                "\t\t\t\tlocal fgroup=ce:GetTarget()",
                "\t\t\t\tlocal mg2=fgroup(ce,e,tp)",
                "\t\t\t\tlocal mf=ce:GetValue()",
                "\t\t\t\tres=Duel.IsExistingMatchingCard(s.ins_filter2,tp,LOCATION_EXTRA,0,1,nil,e,tp,mg2,mf,chkf)",
                "\t\t\tend",
                "\t\tend",
                "\t\treturn res",
                "\tend",
                "\tlocal chkf=tp",
                "\tlocal mg1=Duel.GetFusionMaterial(tp,LOCATION_GRAVE+LOCATION_HAND):Filter(Card.IsAbleToDeckOrExtraAsCost,nil)",
                "\tlocal sg1=Duel.GetMatchingGroup(s.ins_filter2,tp,LOCATION_EXTRA,0,nil,e,tp,mg1,nil,chkf)",
                "\tlocal mg2=nil",
                "\tlocal sg2=nil",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_EXTRA)",
                "\tif sg1:GetCount()>0 or (sg2~=nil and sg2:GetCount()>0) then",
                "\t\tlocal sg=sg1:Clone()",
                "\t\tif sg2 then sg:Merge(sg2) end",
                "\t\tlocal tg=sg:Select(tp,1,1,nil)",
                "\t\tlocal tc=tg:GetFirst()",
                "\t\tif sg1:IsContains(tc) and (sg2==nil or not sg2:IsContains(tc) or not Duel.SelectYesNo(tp,ce:GetDescription())) then",
                "\t\t\tlocal mat1=Duel.SelectFusionMaterial(tp,tc,mg1,nil,chkf)",
                "\t\t\ttc:SetMaterial(mat1)",
                "\t\t\tDuel.SendtoDeck(mat1,nil,2,REASON_COST+REASON_MATERIAL+REASON_FUSION)",
                "\t\t\tDuel.SetTargetCard(tc)",
                "\t\tend",
                "\tend",
                "end",
                "function s.ins_fusop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc and tc:IsRelateToEffect(e) then",
                "\t\tDuel.SpecialSummon(tc,SUMMON_TYPE_FUSION,tp,tp,false,false,POS_FACEUP)",
                "\t\ttc:CompleteProcedure()",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _arma_domain = (kind in ("spell", "trap")
                        and "自己的主要阶段1开始时才能把这张卡发动" in (query or "")
                        and "这个效果特殊召唤的怪兽的攻击力上升1500" in (query or "")
                        and "双方不能把通常召唤的怪兽的效果发动" in (query or "")
                        and "自己场上的「异械教国」卡被战斗·效果破坏的场合，可以作为代替把自己手卡1只等级3的机械族怪兽送去墓地" in (query or ""))
        if _arma_domain:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetCondition(s.ad_condition)")
            head.append("\te1:SetOperation(s.ad_activate)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te2:SetCode(EFFECT_CANNOT_ACTIVATE)")
            head.append("\te2:SetRange(LOCATION_FZONE)")
            head.append("\te2:SetTargetRange(1,1)")
            head.append("\te2:SetValue(s.ad_aclimit)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)")
            head.append("\te3:SetCode(EFFECT_DESTROY_REPLACE)")
            head.append("\te3:SetRange(LOCATION_FZONE)")
            head.append("\te3:SetTarget(s.ad_reptg)")
            head.append("\te3:SetValue(s.ad_repval)")
            head.append("\te3:SetOperation(s.ad_repop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.ad_condition(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetTurnPlayer()==tp and Duel.GetCurrentPhase()==PHASE_MAIN1",
                "\t\tand (not Duel.CheckPhaseActivity() or Duel.GetFlagEffect(tp,15248873)>0)",
                "end",
                "function s.ad_filter(c,e,tp)",
                "\treturn c:IsLevel(3) and c:IsAttribute(ATTRIBUTE_WIND) and c:IsRace(RACE_MACHINE) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.ad_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tif not e:GetHandler():IsRelateToEffect(e) then return end",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tlocal g=Duel.GetMatchingGroup(s.ad_filter,tp,LOCATION_HAND,0,nil,e,tp)",
                "\tif g:GetCount()>0 and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tlocal sg=g:Select(tp,1,1,nil)",
                "\t\tlocal tc=sg:GetFirst()",
                "\t\tif Duel.SpecialSummon(tc,0,tp,tp,false,false,POS_FACEUP) then",
                "\t\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_UPDATE_ATTACK)",
                "\t\t\te1:SetValue(1500)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\tend",
                "\tend",
                "end",
                "function s.ad_aclimit(e,re,tp)",
                "\treturn re:IsActiveType(TYPE_MONSTER) and re:GetHandler():IsSummonType(SUMMON_TYPE_NORMAL)",
                "end",
                "function s.ad_repfilter(c,tp)",
                "\treturn c:IsFaceup() and c:IsControler(tp) and c:IsLocation(LOCATION_ONFIELD) and c:IsSetCard(0x303)",
                "\t\tand (c:IsReason(REASON_BATTLE) or c:IsReason(REASON_EFFECT)) and not c:IsReason(REASON_REPLACE)",
                "end",
                "function s.ad_desfilter(c,e,tp)",
                "\treturn c:IsControler(tp) and c:IsLocation(LOCATION_HAND) and c:IsLevel(3) and c:IsAttribute(ATTRIBUTE_WIND) and c:IsRace(RACE_MACHINE)",
                "\t\tand c:IsAbleToGrave()",
                "end",
                "function s.ad_reptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return eg:IsExists(s.ad_repfilter,1,nil,tp)",
                "\t\tand Duel.IsExistingMatchingCard(s.ad_desfilter,tp,LOCATION_HAND,0,1,nil,e,tp) end",
                "\tif Duel.SelectEffectYesNo(tp,e:GetHandler(),96) then",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,s.ad_desfilter,tp,LOCATION_HAND,0,1,1,nil,e,tp)",
                "\t\te:SetLabelObject(g:GetFirst())",
                "\t\treturn true",
                "\tend",
                "\treturn false",
                "end",
                "function s.ad_repval(e,c)",
                "\treturn s.ad_repfilter(c,e:GetHandlerPlayer())",
                "end",
                "function s.ad_repop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=e:GetLabelObject()",
                "\tDuel.SendtoGrave(tc,REASON_EFFECT+REASON_REPLACE)",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _bubu = (kind not in ("spell", "trap")
                 and "场上的这张卡为素材作同调召唤的场合，手卡1只植物族怪兽也能作为同调素材" in (query or "")
                 and "从卡组把1只3星植物族怪兽送去墓地" in (query or "")
                 and "那之后，可以从自己墓地把1只有「布布种子」的卡名记述的怪兽特殊召唤" in (query or "")
                 and "这张卡作为同调素材送去墓地的场合才能发动" in (query or ""))
        if _bubu:
            head.append("\taux.AddCodeList(c,16325000)")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te0:SetProperty(EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE+EFFECT_FLAG_SPSUM_PARAM)")
            head.append("\te0:SetCondition(s.bb_syncon)")
            head.append("\te0:SetCode(EFFECT_HAND_SYNCHRO)")
            head.append("\te0:SetTargetRange(0,1)")
            head.append("\te0:SetTarget(s.bb_hsfilter)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.bb_spcost)")
            head.append("\te1:SetTarget(s.bb_sptg)")
            head.append("\te1:SetOperation(s.bb_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,4))")
            head.append("\te2:SetCategory(CATEGORY_TOHAND)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_BE_MATERIAL)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCondition(s.bb_thcon)")
            head.append("\te2:SetTarget(s.bb_thtg)")
            head.append("\te2:SetOperation(s.bb_thop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.bb_syncon(e)",
                "\treturn e:GetHandler():IsLocation(LOCATION_MZONE)",
                "end",
                "function s.bb_hsfilter(e,c)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsRace(RACE_PLANT)",
                "end",
                "function s.bb_cfilter(c)",
                "\treturn c:IsLevel(3) and c:IsRace(RACE_PLANT) and c:IsAbleToGraveAsCost()",
                "end",
                "function s.bb_spcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\treturn Duel.IsExistingMatchingCard(s.bb_cfilter,tp,LOCATION_DECK,0,1,nil)",
                "\tend",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.bb_cfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\tDuel.SendtoGrave(g,REASON_COST)",
                "end",
                "function s.bb_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tlocal b1=c:IsCanBeSpecialSummoned(e,0,tp,false,false) and Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\tlocal b2=c:IsAbleToGrave()",
                "\tif chk==0 then return b1 or b2 end",
                "\tlocal sel=0",
                "\tif b1 and not b2 then",
                "\t\tsel=Duel.SelectOption(tp,aux.Stringid(id,1))",
                "\telseif not b1 and b2 then",
                "\t\tsel=Duel.SelectOption(tp,aux.Stringid(id,2))+1",
                "\telse",
                "\t\tsel=Duel.SelectOption(tp,aux.Stringid(id,1),aux.Stringid(id,2))",
                "\tend",
                "\te:SetLabel(sel)",
                "\tif sel==0 then",
                "\t\te:SetCategory(CATEGORY_SPECIAL_SUMMON)",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,tp,0)",
                "\telse",
                "\t\te:SetCategory(CATEGORY_TOGRAVE+CATEGORY_SPECIAL_SUMMON+CATEGORY_GRAVE_SPSUMMON)",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,c,1,tp,0)",
                "\tend",
                "end",
                "function s.bb_spfilter(c,e,tp)",
                "\treturn aux.IsCodeListed(c,16325000) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.bb_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif e:GetLabel()==0 and c:IsRelateToEffect(e) then",
                "\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "\tif e:GetLabel()==1 and c:IsRelateToEffect(e)",
                "\t\tand Duel.SendtoGrave(c,REASON_EFFECT)>0 and c:IsLocation(LOCATION_GRAVE)",
                "\t\tand Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(aux.NecroValleyFilter(s.bb_spfilter),tp,LOCATION_GRAVE,0,1,nil,e,tp)",
                "\t\tand Duel.SelectYesNo(tp,aux.Stringid(id,3)) then",
                "\t\tDuel.BreakEffect()",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,aux.NecroValleyFilter(s.bb_spfilter),tp,LOCATION_GRAVE,0,1,1,nil,e,tp)",
                "\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.bb_thcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn c:IsLocation(LOCATION_GRAVE) and r==REASON_SYNCHRO",
                "end",
                "function s.bb_thfilter(c)",
                "\treturn aux.IsCodeListed(c,16325000) and not c:IsCode(id) and c:IsAbleToHand()",
                "end",
                "function s.bb_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\treturn Duel.IsExistingMatchingCard(s.bb_thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil)",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_GRAVE+LOCATION_REMOVED)",
                "end",
                "function s.bb_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.bb_thfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _dark_hero = (kind not in ("spell", "trap")
                      and "以外的暗属性「英雄」怪兽被送去自己墓地的场合才能发动。这张卡从手卡特殊召唤" in (query or "")
                      and "从对方的额外卡组把里侧表示的怪兽随机1只直到结束阶段时表侧表示除外" in (query or "")
                      and "这张卡的攻击力上升和除外的怪兽的攻击力一半的数值" in (query or "")
                      and "把墓地的这张卡除外才能发动。从卡组把1张有「凄嚎融合」的卡名记述的魔法·陷阱卡加入手卡" in (query or ""))
        if _dark_hero:
            head.append("\taux.AddCodeList(c,10111128)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te1:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te1:SetCode(EVENT_TO_GRAVE)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.dh_spcon)")
            head.append("\te1:SetTarget(s.dh_sptg)")
            head.append("\te1:SetOperation(s.dh_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_REMOVE)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetCountLimit(1,id*10)")
            head.append("\te2:SetTarget(s.dh_rmtg)")
            head.append("\te2:SetOperation(s.dh_rmop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,2))")
            head.append("\te3:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te3:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te3:SetRange(LOCATION_GRAVE)")
            head.append("\te3:SetCountLimit(1,id*10+1)")
            head.append("\te3:SetCost(aux.bfgcost)")
            head.append("\te3:SetTarget(s.dh_thtg)")
            head.append("\te3:SetOperation(s.dh_thop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.dh_f1(c,tp)",
                "\treturn c:IsAttribute(ATTRIBUTE_DARK) and c:IsSetCard(0x8) and c:IsType(TYPE_MONSTER)",
                "\t\tand c:IsControler(tp) and not c:IsCode(id)",
                "end",
                "function s.dh_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(s.dh_f1,1,nil,tp)",
                "end",
                "function s.dh_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                "function s.dh_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tif e:GetHandler():IsRelateToEffect(e) then",
                "\t\tDuel.SpecialSummon(e:GetHandler(),0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.dh_rmfilter(c)",
                "\treturn c:IsFacedown() and c:IsAbleToRemove()",
                "end",
                "function s.dh_rmtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.dh_rmfilter,tp,0,LOCATION_EXTRA,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,nil,1,1-tp,LOCATION_EXTRA)",
                "end",
                "function s.dh_retcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=e:GetLabelObject()",
                "\tif tc:GetFlagEffectLabel(id)==e:GetLabel() then",
                "\t\treturn true",
                "\telse",
                "\t\te:Reset()",
                "\t\treturn false",
                "\tend",
                "end",
                "function s.dh_retop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=e:GetLabelObject()",
                "\tDuel.SendtoDeck(tc,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "end",
                "function s.dh_rmop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal g=Duel.GetMatchingGroup(s.dh_rmfilter,tp,0,LOCATION_EXTRA,nil)",
                "\tif g:GetCount()==0 then return end",
                "\tlocal tc=g:RandomSelect(tp,1):GetFirst()",
                "\tDuel.Remove(tc,POS_FACEUP,REASON_EFFECT)",
                "\tDuel.ShuffleExtra(1-tp)",
                "\tlocal atk=tc:GetAttack()",
                "\tlocal fid=c:GetFieldID()",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\te1:SetCode(EVENT_PHASE+PHASE_END)",
                "\te1:SetCountLimit(1)",
                "\te1:SetLabel(fid)",
                "\te1:SetLabelObject(tc)",
                "\te1:SetCondition(s.dh_retcon)",
                "\te1:SetOperation(s.dh_retop)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "\ttc:RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,0,1,fid)",
                "\tlocal e2=Effect.CreateEffect(c)",
                "\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\te2:SetProperty(EFFECT_FLAG_COPY_INHERIT)",
                "\te2:SetCode(EFFECT_UPDATE_ATTACK)",
                "\te2:SetValue(atk/2)",
                "\te2:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_DISABLE)",
                "\tc:RegisterEffect(e2)",
                "end",
                "function s.dh_thfilter(c)",
                "\treturn aux.IsCodeListed(c,10111128) and c:IsType(TYPE_SPELL+TYPE_TRAP) and c:IsAbleToHand()",
                "end",
                "function s.dh_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.dh_thfilter,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.dh_thop(e,tp,eg,ep,ev,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.dh_thfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _disaster_thor = (kind not in ("spell", "trap")
                          and "从自己的手卡·墓地把这张卡以外的2只10星以上的怪兽除外才能发动。这张卡从手卡特殊召唤" in (query or "")
                          and "这张卡被除外的场合，下个回合的战斗阶段发动。除外的这张卡特殊召唤" in (query or "")
                          and "对方在战斗阶段中不能把魔法·陷阱·怪兽的效果发动" in (query or ""))
        if _disaster_thor:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.dt_spcost)")
            head.append("\te1:SetTarget(s.dt_sptg)")
            head.append("\te1:SetOperation(s.dt_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_CONTINUOUS)")
            head.append("\te2:SetCode(EVENT_REMOVE)")
            head.append("\te2:SetOperation(s.dt_spreg)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,0))")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_F)")
            head.append("\te3:SetRange(LOCATION_REMOVED)")
            head.append("\te3:SetCode(EVENT_PHASE+PHASE_BATTLE_START)")
            head.append("\te3:SetCountLimit(1,id)")
            head.append("\te3:SetCondition(s.dt_spcon2)")
            head.append("\te3:SetTarget(s.dt_sptg2)")
            head.append("\te3:SetOperation(s.dt_spop2)")
            head.append("\te3:SetLabelObject(e2)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te4:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te4:SetCode(EFFECT_CANNOT_ACTIVATE)")
            head.append("\te4:SetRange(LOCATION_MZONE)")
            head.append("\te4:SetTargetRange(0,1)")
            head.append("\te4:SetCondition(s.dt_actcon)")
            head.append("\te4:SetValue(1)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.dt_cfilter(c)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsLevelAbove(10) and c:IsAbleToRemoveAsCost()",
                "end",
                "function s.dt_spcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.dt_cfilter,tp,LOCATION_HAND+LOCATION_GRAVE,0,2,c) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.dt_cfilter,tp,LOCATION_HAND+LOCATION_GRAVE,0,2,2,c)",
                "\tDuel.Remove(g,POS_FACEUP,REASON_COST)",
                "end",
                "function s.dt_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                "function s.dt_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not c:IsRelateToEffect(e) then return end",
                "\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "end",
                "function s.dt_spreg(e,tp,eg,ep,ev,re,r,rp)",
                "\te:SetLabel(Duel.GetTurnCount())",
                "\te:GetHandler():RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,0,2)",
                "end",
                "function s.dt_spcon2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn e:GetLabelObject():GetLabel()~=Duel.GetTurnCount() and c:GetFlagEffect(id)>0",
                "end",
                "function s.dt_sptg2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tlocal c=e:GetHandler()",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,0,0)",
                "\tc:ResetFlagEffect(id)",
                "end",
                "function s.dt_spop2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not c:IsRelateToEffect(e) then return end",
                "\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "end",
                "function s.dt_actcon(e)",
                "\tlocal ph=Duel.GetCurrentPhase()",
                "\treturn ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _prisoner = (kind not in ("spell", "trap")
                     and "那张卡里侧除外，这张卡从手卡特殊召唤。那之后，从自己卡组上面把3张卡里侧除外" in (query or "")
                     and "②：这张卡特殊召唤时才能发动。自己的卡组·墓地·除外状态的1张「嗤笑」加入手卡（里侧卡给双方确认）" in (query or "")
                     and "③：这张卡召唤·特殊召唤的场合才能发动。从自己卡组上面把3张卡里侧除外" in (query or ""))
        if _prisoner:
            head.append("\taux.AddCodeList(c,0x1f4)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_REMOVE+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_END_PHASE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.pr_spcon)")
            head.append("\te1:SetTarget(s.pr_sptg)")
            head.append("\te1:SetOperation(s.pr_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_SEARCH+CATEGORY_TOHAND)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetTarget(s.pr_thtg)")
            head.append("\te2:SetOperation(s.pr_thop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,2))")
            head.append("\te3:SetCategory(CATEGORY_REMOVE+CATEGORY_TOHAND)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetCountLimit(1,id+2)")
            head.append("\te3:SetTarget(s.pr_thtg2)")
            head.append("\te3:SetOperation(s.pr_thop2)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=e3:Clone()")
            head.append("\te4:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.pr_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2",
                "end",
                "function s.pr_sptg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tlocal rg=Duel.GetDecktopGroup(tp,3):FilterCount(Card.IsAbleToRemove,nil,POS_FACEDOWN)",
                "\tif chkc then return chkc:IsLocation(LOCATION_GRAVE) end",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.IsExistingTarget(Card.IsAbleToRemove,tp,0,LOCATION_GRAVE,1,nil) and Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and c:IsCanBeSpecialSummoned(e,0,tp,false,false) and rg>=3 and Duel.GetFieldGroupCount(tp,LOCATION_DECK,0)>=3 end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal g=Duel.SelectTarget(tp,Card.IsAbleToRemove,tp,0,LOCATION_GRAVE,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,g,1,1-tp,LOCATION_GRAVE)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,tp,LOCATION_HAND)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,rg,3,tp,LOCATION_DECK)",
                "end",
                "function s.pr_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc:IsRelateToEffect(e) and Duel.Remove(tc,POS_FACEDOWN,REASON_EFFECT)>0 and tc:IsLocation(LOCATION_REMOVED) and c:IsRelateToEffect(e) and Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)~=0 then",
                "\t\tDuel.BreakEffect()",
                "\t\tlocal g=Duel.GetDecktopGroup(tp,3)",
                "\t\tDuel.DisableShuffleCheck()",
                "\t\tDuel.Remove(g,POS_FACEDOWN,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.pr_filter(c)",
                "\treturn c:IsCode(71710231) and c:IsAbleToHand()",
                "end",
                "function s.pr_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.pr_filter,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED)",
                "end",
                "function s.pr_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.pr_filter,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil)",
                "\tif #g>0 then",
                "\t\tlocal cg=g:Filter(Card.IsFacedown,nil)",
                "\t\tDuel.ConfirmCards(1-tp,cg)",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
                "function s.pr_filter2(c)",
                "\treturn c:IsCode(71710231) and c:IsAbleToHand() and c:IsAbleToRemove()",
                "end",
                "function s.pr_thtg2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal rg=Duel.GetDecktopGroup(tp,3):FilterCount(Card.IsAbleToRemove,nil,POS_FACEDOWN)",
                "\tif chk==0 then return rg>=3 and Duel.GetFieldGroupCount(tp,LOCATION_DECK,0)>=3 and Duel.IsExistingMatchingCard(s.pr_filter2,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,rg,3,tp,LOCATION_DECK)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_GRAVE+LOCATION_REMOVED)",
                "end",
                "function s.pr_thop2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal rg=Duel.GetDecktopGroup(tp,3):Filter(Card.IsAbleToRemove,nil)",
                "\tif Duel.Remove(rg,POS_FACEDOWN,REASON_EFFECT)~=0 then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,s.pr_filter2,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil)",
                "\t\tDuel.BreakEffect()",
                "\t\tlocal cg=g:Filter(Card.IsFacedown,nil)",
                "\t\tDuel.ConfirmCards(1-tp,cg)",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _dino_wrestler = (kind not in ("spell", "trap")
                          and "①：自己场上没有怪兽存在的场合或者只有「恐龙摔跤手」怪兽存在的场合，自己·对方的主要阶段才能发动。这张卡从手卡特殊召唤" in (query or "")
                          and "从卡组把「恐龙摔跤手·披甲力腕龙」以外的1只「恐龙摔跤手」怪兽加入手卡" in (query or "")
                          and "②：把这张卡解放才能发动。从额外卡组把1只「恐龙摔跤手」怪兽在额外怪兽区域特殊召唤。这个效果在对方回合也能发动" in (query or ""))
        if _dino_wrestler:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te1:SetCategory(CATEGORY_SEARCH+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.dw_spcon)")
            head.append("\te1:SetTarget(s.dw_sptg)")
            head.append("\te1:SetOperation(s.dw_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te2:SetHintTiming(0,TIMING_END_PHASE)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetCountLimit(1,id*10)")
            head.append("\te2:SetCost(s.dw_spcost1)")
            head.append("\te2:SetTarget(s.dw_sptg1)")
            head.append("\te2:SetOperation(s.dw_spop1)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.dw_spfilter(c)",
                "\treturn c:IsSetCard(0x11a)",
                "end",
                "function s.dw_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tif not (Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2) then return false end",
                "\tlocal tp=e:GetHandler():GetControler()",
                "\tlocal ct=Duel.GetFieldGroupCount(tp,LOCATION_MZONE,0)",
                "\treturn ct==Duel.GetMatchingGroupCount(s.dw_spfilter,tp,LOCATION_MZONE,0,nil)",
                "end",
                "function s.dw_thfilter(c)",
                "\treturn c:IsSetCard(0x11a) and c:IsType(TYPE_MONSTER) and not c:IsCode(id) and c:IsAbleToHand()",
                "end",
                "function s.dw_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>-1",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "\t\tand Duel.IsExistingMatchingCard(s.dw_thfilter,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.dw_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not c:IsRelateToEffect(e) then return end",
                "\tif Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)>0 and",
                "\t\tDuel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\tDuel.BreakEffect()",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\tlocal g2=Duel.SelectMatchingCard(tp,s.dw_thfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\t\tif #g2>0 then",
                "\t\t\tDuel.SendtoHand(g2,nil,REASON_EFFECT)",
                "\t\t\tDuel.ConfirmCards(1-tp,g2)",
                "\t\tend",
                "\tend",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetCode(EFFECT_CANNOT_ACTIVATE)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetValue(s.dw_aclimit)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
                "function s.dw_aclimit(e,re,tp)",
                "\treturn re:IsActiveType(TYPE_MONSTER) and not re:GetHandler():IsRace(RACE_DINOSAUR)",
                "end",
                "function s.dw_spcost1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsReleasable() end",
                "\tDuel.Release(e:GetHandler(),REASON_COST)",
                "end",
                "function s.dw_spfilter1(c,e,tp,ec)",
                "\treturn c:IsSetCard(0x11a) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "\t\tand Duel.GetLocationCountFromEx(tp,tp,ec,c,0x60)>0",
                "end",
                "function s.dw_sptg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.dw_spfilter1,tp,LOCATION_EXTRA,0,1,nil,e,tp,e:GetHandler()) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_EXTRA)",
                "end",
                "function s.dw_spop1(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.dw_spfilter1,tp,LOCATION_EXTRA,0,1,1,nil,e,tp,e:GetHandler())",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP,0x60)",
                "\tend",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetCode(EFFECT_CANNOT_ACTIVATE)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetValue(s.dw_aclimit)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _crate_stealth = (kind in ("spell", "trap")
                          and "以自己场上1只「沧吟星海」怪兽为对象才能发动。那只怪兽变成里侧守备表示，向其他的自己的主要怪兽区域移动" in (query or "")
                          and "这个回合，对方不能选择那只怪兽作为攻击对象，也不能以那只怪兽为效果的对象" in (query or "")
                          and "自己场上的「沧吟星海」怪兽被战斗·效果破坏的场合，可以作为代替把墓地的这张卡除外" in (query or ""))
        if _crate_stealth:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_POSITION)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetHintTiming(TIMING_BATTLE_PHASE,TIMINGS_CHECK_MONSTER+TIMING_BATTLE_PHASE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.cs_postg)")
            head.append("\te1:SetOperation(s.cs_posop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_DESTROY_REPLACE)")
            head.append("\te2:SetRange(LOCATION_GRAVE)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetTarget(s.cs_reptg)")
            head.append("\te2:SetValue(s.cs_repval)")
            head.append("\te2:SetOperation(s.cs_repop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.cs_posfilter(c)",
                "\treturn c:IsFaceup() and c:IsSetCard(0x6dc1) and c:IsCanTurnSet()",
                "end",
                "function s.cs_postg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then",
                "\t\treturn chkc:IsControler(tp) and chkc:IsLocation(LOCATION_MZONE)",
                "\t\t\tand s.cs_posfilter(chkc)",
                "\tend",
                "\tif chk==0 then",
                "\t\treturn Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\t\tand Duel.IsExistingTarget(s.cs_posfilter,tp,LOCATION_MZONE,0,1,nil)",
                "\tend",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_FACEUP)",
                "\tlocal g=Duel.SelectTarget(tp,s.cs_posfilter,tp,LOCATION_MZONE,0,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_POSITION,g,1,0,0)",
                "end",
                "function s.cs_posop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif not tc:IsRelateToEffect(e) or not tc:IsFaceup()",
                "\t\tor not tc:IsControler(tp) or not tc:IsLocation(LOCATION_MZONE) then return end",
                "\tif Duel.ChangePosition(tc,POS_FACEDOWN_DEFENSE)==0 then return end",
                "\tif not tc:IsFacedown() or Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOZONE)",
                "\tlocal fd=Duel.SelectDisableField(tp,1,LOCATION_MZONE,0,0)",
                "\tDuel.Hint(HINT_ZONE,tp,fd)",
                "\tlocal seq=math.log(fd,2)",
                "\tlocal oldseq=tc:GetSequence()",
                "\tif seq==oldseq then return end",
                "\tDuel.MoveSequence(tc,seq)",
                "\tif tc:GetSequence()~=seq then return end",
                "\tlocal e1=Effect.CreateEffect(tc)",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetCode(EFFECT_CANNOT_SELECT_BATTLE_TARGET)",
                "\te1:SetRange(LOCATION_MZONE)",
                "\te1:SetTargetRange(0,LOCATION_MZONE)",
                "\te1:SetValue(s.cs_atlimit)",
                "\te1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\ttc:RegisterEffect(e1)",
                "\tlocal e2=Effect.CreateEffect(tc)",
                "\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\te2:SetCode(EFFECT_CANNOT_BE_EFFECT_TARGET)",
                "\te2:SetValue(s.cs_tgval)",
                "\te2:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\ttc:RegisterEffect(e2)",
                "end",
                "function s.cs_atlimit(e,c)",
                "\treturn c==e:GetHandler()",
                "end",
                "function s.cs_tgval(e,re)",
                "\treturn re:GetOwnerPlayer()~=e:GetHandlerPlayer() and aux.tgoval(e,re)",
                "end",
                "function s.cs_repfilter(c,tp)",
                "\treturn c:IsControler(tp) and c:IsSetCard(0x6dc1)",
                "\t\tand c:IsReason(REASON_BATTLE+REASON_EFFECT)",
                "end",
                "function s.cs_reptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\treturn e:GetHandler():IsAbleToRemove()",
                "\t\t\tand eg:IsExists(s.cs_repfilter,1,nil,tp)",
                "\tend",
                "\treturn Duel.SelectEffectYesNo(tp,e:GetHandler(),96)",
                "end",
                "function s.cs_repval(e,c)",
                "\treturn s.cs_repfilter(c,e:GetHandlerPlayer())",
                "end",
                "function s.cs_repop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Remove(e:GetHandler(),POS_FACEUP,REASON_EFFECT+REASON_REPLACE)",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _dragunity_synchro = (kind in ("spell", "trap")
                              and "①：作为这张卡的发动时的效果处理，可以从自己的手卡·墓地选1只「龙骑兵团」调整特殊召唤" in (query or "")
                              and "那之后，可以把1只龙族同调怪兽同调召唤" in (query or "")
                              and "②：把魔法与陷阱区域的这张卡送去墓地，以除外的最多2只自己的龙族或者鸟兽族的怪兽为对象才能发动。那些怪兽回到墓地" in (query or ""))
        if _dragunity_synchro:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetTarget(s.ds_target)")
            head.append("\te1:SetOperation(s.ds_activate)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_TOGRAVE)")
            head.append("\te3:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te3:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te3:SetCountLimit(1,id)")
            head.append("\te3:SetCondition(s.ds_descon)")
            head.append("\te3:SetCost(s.ds_cost)")
            head.append("\te3:SetTarget(s.ds_destg)")
            head.append("\te3:SetOperation(s.ds_desop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.ds_spfilter(c,e,tp)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsSetCard(0x29) and c:IsType(TYPE_TUNER) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.ds_syfilter(c)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsRace(RACE_DRAGON) and c:IsSynchroSummonable(nil)",
                "end",
                "function s.ds_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal tp=e:GetHandler():GetControler()",
                "\tif chk==0 then return true end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,0,tp,LOCATION_GRAVE+LOCATION_HAND)",
                "end",
                "function s.ds_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tp=e:GetHandler():GetControler()",
                "\tif Duel.GetFlagEffect(tp,id)~=0 then return end",
                "\tif not e:GetHandler():IsRelateToEffect(e) then return end",
                "\tlocal cg=Duel.GetMatchingGroup(s.ds_spfilter,tp,LOCATION_GRAVE+LOCATION_HAND,0,nil,e,tp)",
                "\tif cg:GetCount()>0 and Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tDuel.RegisterFlagEffect(tp,id,RESET_PHASE+PHASE_END,0,1)",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\t\tlocal sg=cg:Select(tp,1,1,nil)",
                "\t\tif Duel.SpecialSummon(sg,0,tp,tp,false,false,POS_FACEUP) then",
                "\t\t\tlocal fg=Duel.GetMatchingGroup(s.ds_syfilter,tp,LOCATION_EXTRA,0,nil)",
                "\t\t\tif fg:GetCount()>0 and Duel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\t\t\t\tlocal rg=fg:Select(tp,1,1,nil)",
                "\t\t\t\tDuel.SynchroSummon(tp,rg:GetFirst(),nil)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "end",
                "function s.ds_tgfilter(c)",
                "\treturn c:IsFaceup() and (c:IsRace(RACE_DRAGON) or c:IsRace(RACE_WINDBEAST)) and c:IsType(TYPE_MONSTER)",
                "end",
                "function s.ds_cost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsAbleToGraveAsCost() end",
                "\tDuel.SendtoGrave(e:GetHandler(),REASON_COST)",
                "end",
                "function s.ds_descon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tp=e:GetHandler():GetControler()",
                "\treturn Duel.IsExistingMatchingCard(s.ds_tgfilter,tp,LOCATION_REMOVED,0,1,nil)",
                "end",
                "function s.ds_destg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tlocal tp=e:GetHandler():GetControler()",
                "\tif chkc then return chkc:IsLocation(LOCATION_REMOVED) and chkc:IsControler(tp) and s.ds_tgfilter(chkc) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.ds_tgfilter,tp,LOCATION_REMOVED,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal sg=Duel.SelectTarget(tp,s.ds_tgfilter,tp,LOCATION_REMOVED,0,1,2,nil)",
                "\tlocal tc=sg:GetFirst()",
                "\tlocal x=0",
                "\twhile tc do",
                "\t\tif not tc:IsType(TYPE_LINK) and not tc:IsType(TYPE_XYZ) then",
                "\t\t\tx=x+tc:GetLevel()",
                "\t\tend",
                "\t\ttc=sg:GetNext()",
                "\tend",
                "\tif x~=0 then",
                "\t\te:SetLabel(x)",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,sg,sg:GetCount(),0,0)",
                "end",
                "function s.ds_sp2filter(c,e,tp,lv)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsType(TYPE_SYNCHRO) and c:IsSetCard(0x29) and c:IsCanBeSpecialSummoned(e,SUMMON_TYPE_SYNCHRO,tp,false,false) and c:IsLevel(lv)",
                "end",
                "function s.ds_desop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tp=e:GetHandler():GetControler()",
                "\tlocal ag=Duel.GetChainInfo(0,CHAININFO_TARGET_CARDS)",
                "\tlocal x=e:GetLabel()",
                "\tlocal tc=ag:GetFirst()",
                "\tlocal ttc=ag:GetNext()",
                "\tif tc:IsRelateToEffect(e) and (ag:GetCount()==1 or (ttc and ttc:IsRelateToEffect(e))) and Duel.SendtoGrave(ag,REASON_EFFECT+REASON_RETURN)~=0 and Duel.IsExistingMatchingCard(s.ds_sp2filter,tp,LOCATION_GRAVE,0,1,nil,e,tp,x) and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\t\tlocal sg=Duel.SelectMatchingCard(tp,s.ds_sp2filter,tp,LOCATION_GRAVE,0,1,1,nil,e,tp,x)",
                "\t\tDuel.SpecialSummon(sg,SUMMON_TYPE_SYNCHRO,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _vampire_pool = (kind == "spell"
                         and "从以下效果选1个发动" in (query or "")
                         and "支付那只怪兽的攻击力·守备力中较低的数值的基本分才能发动。那只怪兽的效果无效化" in (query or "")
                         and "从卡组把1张「吸血鬼」卡送去墓地" in (query or "")
                         and "自己墓地的1只不死族怪兽特殊召唤" in (query or "")
                         and "自己恢复那只怪兽攻击力·守备力中较高的数值" in (query or ""))
        if _vampire_pool:
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_DISABLE)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetTarget(s.vp_negtg)")
            head.append("\te1:SetOperation(s.vp_negop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOGRAVE)")
            head.append("\te2:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetTarget(s.vp_tgtg)")
            head.append("\te2:SetOperation(s.vp_tgop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,2))")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_RECOVER)")
            head.append("\te3:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetCountLimit(1,id+2)")
            head.append("\te3:SetCost(s.vp_spcost)")
            head.append("\te3:SetTarget(s.vp_sptg)")
            head.append("\te3:SetOperation(s.vp_spop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.vp_negtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsFaceup() end",
                "\tif chk==0 then return Duel.IsExistingTarget(Card.IsFaceup,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tlocal tc=Duel.SelectTarget(tp,Card.IsFaceup,tp,LOCATION_MZONE,LOCATION_MZONE,1,1,nil):GetFirst()",
                "\tlocal atk=tc:GetAttack()",
                "\tlocal def=tc:GetDefense()",
                "\tlocal pay=0",
                "\tif atk<def then",
                "\t\tpay=atk",
                "\telse",
                "\t\tpay=def",
                "\tend",
                "\tif pay<0 then pay=0 end",
                "\tDuel.SetTargetPlayer(tp)",
                "\tDuel.SetTargetParam(pay)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DISABLE,tc,1,0,0)",
                "end",
                "function s.vp_negop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal p,d=Duel.GetChainInfo(0,CHAININFO_TARGET_PLAYER,CHAININFO_TARGET_PARAM)",
                "\tif Duel.CheckLPCost(p,d) and Duel.PayLPCost(p,d) then",
                "\t\tlocal tc=Duel.GetFirstTarget()",
                "\t\tif tc and tc:IsRelateToEffect(e) and tc:IsFaceup() then",
                "\t\t\tDuel.NegateRelatedChain(tc,RESET_TURN_SET)",
                "\t\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_DISABLE)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\t\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                "\t\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te2:SetCode(EFFECT_DISABLE_EFFECT)",
                "\t\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e2)",
                "\t\tend",
                "\tend",
                "end",
                "function s.vp_tgfilter(c)",
                "\treturn c:IsSetCard(0x8e) and c:IsAbleToGrave()",
                "end",
                "function s.vp_tgtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.vp_tgfilter,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.vp_tgop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.vp_tgfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif #g>0 then",
                "\t\tDuel.SendtoGrave(g,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.vp_costfilter(c)",
                "\treturn c:IsReleasable()",
                "end",
                "function s.vp_spcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.vp_costfilter,tp,LOCATION_ONFIELD,0,1,c) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_RELEASE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.vp_costfilter,tp,LOCATION_ONFIELD,0,1,1,c)",
                "\tlocal tc=g:GetFirst()",
                "\te:SetLabelObject(tc)",
                "\tDuel.Release(tc,REASON_COST)",
                "end",
                "function s.vp_spfilter(c,e,tp)",
                "\treturn c:IsRace(RACE_ZOMBIE) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.vp_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.vp_spfilter,tp,LOCATION_GRAVE,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_GRAVE)",
                "end",
                "function s.vp_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,aux.NecroValleyFilter(s.vp_spfilter),tp,LOCATION_GRAVE,0,1,1,nil,e,tp)",
                "\tif #g>0 and Duel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)>0 then",
                "\t\tlocal tc=e:GetLabelObject()",
                "\t\tif tc and tc:IsType(TYPE_MONSTER) then",
                "\t\t\tlocal atk=tc:GetBaseAttack()",
                "\t\t\tlocal def=tc:GetBaseDefense()",
                "\t\t\tlocal rec=0",
                "\t\t\tif atk>def then",
                "\t\t\t\trec=atk",
                "\t\t\telse",
                "\t\t\t\trec=def",
                "\t\t\tend",
                "\t\t\tif rec>0 then",
                "\t\t\t\tDuel.Recover(tp,rec,REASON_EFFECT)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 4
            _skip_rest = True
            continue
        _foul_memory = (kind == "spell"
                        and "这张卡的卡名在规则上也当作「未来·碎光」使用" in (query or "")
                        and "自己·对方的墓地·除外状态的怪兽特殊召唤的场合才能发动。那些怪兽的效果无效并里侧表示除外" in (query or "")
                        and "双方不是从手卡·额外卡组·墓地·除外状态不能把怪兽特殊召唤" in (query or "")
                        and "魔法卡发动的场合才能发动。从场上把1张魔法卡除外，自己墓地·除外状态的这张卡在自己场上放置" in (query or ""))
        if _foul_memory:
            head.append("\taux.AddCodeList(c,0x1f4,71710141)")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te0:SetCode(EFFECT_ADD_CODE)")
            head.append("\te0:SetProperty(EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te0:SetValue(71710141)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetCategory(CATEGORY_REMOVE)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetTarget(s.fl_target)")
            head.append("\te2:SetOperation(s.fl_activate)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)")
            head.append("\te3:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te3:SetTargetRange(1,1)")
            head.append("\te3:SetTarget(s.fl_splimit)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetDescription(aux.Stringid(id,0))")
            head.append("\te4:SetCategory(CATEGORY_REMOVE)")
            head.append("\te4:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te4:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te4:SetCode(EVENT_CHAINING)")
            head.append("\te4:SetRange(LOCATION_GRAVE+LOCATION_REMOVED)")
            head.append("\te4:SetCountLimit(1,id)")
            head.append("\te4:SetCondition(s.fl_setcon)")
            head.append("\te4:SetTarget(s.fl_settg)")
            head.append("\te4:SetOperation(s.fl_setop)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.fl_filter(c,tp)",
                "\treturn c:IsSummonLocation(LOCATION_GRAVE+LOCATION_REMOVED)",
                "\t\tand c:IsAbleToRemove(tp,POS_FACEDOWN) and c:IsLocation(LOCATION_MZONE)",
                "end",
                "function s.fl_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal g=eg:Filter(s.fl_filter,nil,tp)",
                "\tlocal ct=g:GetCount()",
                "\tif chk==0 then return ct>0 end",
                "\tDuel.SetTargetCard(eg)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,g,ct,0,0)",
                "end",
                "function s.fl_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=eg:Filter(s.fl_filter,nil,tp):Filter(Card.IsRelateToEffect,nil,e)",
                "\tlocal tc=g:GetFirst()",
                "\tif tc:IsRelateToEffect(e) and tc:IsFaceup() and tc:IsCanBeDisabledByEffect(e) then",
                "\t\tlocal e1=Effect.CreateEffect(tc)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_DISABLE)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e1)",
                "\t\tlocal e2=Effect.CreateEffect(tc)",
                "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te2:SetCode(EFFECT_DISABLE_EFFECT)",
                "\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e2)",
                "\t\tDuel.AdjustInstantly()",
                "\t\tDuel.NegateRelatedChain(tc,RESET_TURN_SET)",
                "\t\ttc=g:GetNext()",
                "\t\tDuel.Remove(g,POS_FACEDOWN,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.fl_splimit(e,c,sump,sumtype,sumpos,targetp)",
                "\treturn not c:IsLocation(LOCATION_HAND+LOCATION_GRAVE+LOCATION_EXTRA+LOCATION_REMOVED)",
                "end",
                "function s.fl_cfilter(c)",
                "\treturn c:IsFaceup() and c:IsType(TYPE_SPELL) and c:IsAbleToRemove()",
                "end",
                "function s.fl_setcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn re:IsHasType(EFFECT_TYPE_ACTIVATE) and re:IsActiveType(TYPE_SPELL)",
                "end",
                "function s.fl_settg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_SZONE)>0 and Duel.IsExistingMatchingCard(s.fl_cfilter,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,nil) end",
                "\tlocal g=Duel.GetMatchingGroup(s.fl_cfilter,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,g,1,0,0)",
                "end",
                "function s.fl_setop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal sg=Duel.SelectMatchingCard(tp,s.fl_cfilter,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,1,nil,tp)",
                "\tif #sg>0 then",
                "\t\tDuel.Remove(sg,POS_FACEUP,REASON_EFFECT)",
                "\t\tDuel.MoveToField(c,tp,tp,LOCATION_SZONE,POS_FACEUP,true)",
                "\tend",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _runick_mock = (kind == "spell"
                        and "每次卡被除外，给这张卡放置那个除外数量的神碑指示物" in (query or "")
                        and "取除5个神碑指示物，以对方除外状态的1张卡为对象才能发动" in (query or "")
                        and "将对方卡组确认，那些同名卡除外" in (query or "")
                        and "这张卡被送去墓地的场合才能发动，从卡组把1张「神碑」卡送去墓地" in (query or "")
                        and "对方除外区域的卡的效果不能发动" in (query or ""))
        if _runick_mock:
            head.append("\tc:EnableCounterPermit(0x10ff)")
            head.append("\tlocal e5=Effect.CreateEffect(c)")
            head.append("\te5:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te5:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e5)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)")
            head.append("\te1:SetCode(EVENT_REMOVE)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetOperation(s.rm_op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetCategory(CATEGORY_REMOVE)")
            head.append("\te2:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetCost(s.rm_cost2)")
            head.append("\te2:SetTarget(s.rm_tg2)")
            head.append("\te2:SetOperation(s.rm_op2)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_TOGRAVE)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetCode(EVENT_TO_GRAVE)")
            head.append("\te3:SetCountLimit(1,id+1)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetTarget(s.rm_tg3)")
            head.append("\te3:SetOperation(s.rm_op3)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te4:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te4:SetCode(EFFECT_CANNOT_ACTIVATE)")
            head.append("\te4:SetRange(LOCATION_SZONE)")
            head.append("\te4:SetTargetRange(0,1)")
            head.append("\te4:SetValue(s.rm_aclimit)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.rm_f1(c,tp)",
                "\treturn c:IsPreviousControler(tp)",
                "end",
                "function s.rm_op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tif eg:IsExists(s.rm_f1,1,nil,1-tp) then",
                "\t\te:GetHandler():AddCounter(0x10ff,Group.GetCount(eg:Filter(s.rm_f1,nil,1-tp)))",
                "\tend",
                "end",
                "function s.rm_cost2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsCanRemoveCounter(tp,0x10ff,5,REASON_COST) end",
                "\te:GetHandler():RemoveCounter(tp,0x10ff,5,REASON_COST)",
                "end",
                "function s.rm_tg2(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_REMOVED) and chkc:IsControler(tp) and chkc:IsAbleToRemove() end",
                "\tif chk==0 then return Duel.IsExistingTarget(nil,tp,0,LOCATION_REMOVED,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tlocal g=Duel.SelectTarget(tp,nil,tp,0,LOCATION_REMOVED,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,nil,0,1-tp,LOCATION_DECK)",
                "end",
                "function s.rm_op2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tlocal tpe=tc:GetType()",
                "\tif bit.band(tpe,TYPE_TOKEN)~=0 then return end",
                "\tlocal g=Duel.GetFieldGroup(tp,0,LOCATION_DECK)",
                "\tDuel.ConfirmCards(tp,g)",
                "\tlocal dg=Duel.GetMatchingGroup(Card.IsCode,tc:GetControler(),LOCATION_DECK,0,nil,tc:GetCode())",
                "\tDuel.Remove(dg,POS_FACEUP,REASON_EFFECT)",
                "end",
                "function s.rm_f3(c)",
                "\treturn c:IsSetCard(0x17f) and c:IsAbleToGrave()",
                "end",
                "function s.rm_tg3(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.rm_f3,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.rm_op3(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.rm_f3,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoGrave(g,nil,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.rm_aclimit(e,re,tp)",
                "\tlocal loc=re:GetActivateLocation()",
                "\treturn (loc==LOCATION_REMOVED)",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _long_night = (kind == "spell"
                       and "自己受到的战斗伤害变为一半" in (query or "")
                       and "从手牌•墓地将1只怪兽放回牌组下面" in (query or "")
                       and "因此效果抽到可以通常召唤的怪兽卡的情况下" in (query or "")
                       and "因此效果破坏自己场上的怪兽的情况下" in (query or ""))
        if _long_night:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_CHANGE_BATTLE_DAMAGE)")
            head.append("\te2:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te2:SetRange(LOCATION_FZONE)")
            head.append("\te2:SetTargetRange(1,0)")
            head.append("\te2:SetValue(HALF_DAMAGE)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te3:SetCode(EFFECT_CHANGE_DAMAGE)")
            head.append("\te3:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te3:SetRange(LOCATION_FZONE)")
            head.append("\te3:SetTargetRange(1,0)")
            head.append("\te3:SetValue(s.ln_damval)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=e3:Clone()")
            head.append("\te4:SetCode(EFFECT_NO_EFFECT_DAMAGE)")
            head.append("\tc:RegisterEffect(e4)")
            head.append("\tlocal e5=Effect.CreateEffect(c)")
            head.append("\te5:SetDescription(aux.Stringid(id,0))")
            head.append("\te5:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te5:SetRange(LOCATION_FZONE)")
            head.append("\te5:SetCountLimit(1,id)")
            head.append("\te5:SetCost(s.ln_cost)")
            head.append("\te5:SetTarget(s.ln_target)")
            head.append("\te5:SetOperation(s.ln_operation)")
            head.append("\tc:RegisterEffect(e5)")
            funcs += [
                "function s.ln_damval(e,re,val,r,rp,rc)",
                "\tif bit.band(r,REASON_EFFECT)~=0 then return 0 end",
                "\treturn val",
                "end",
                "function s.ln_costfilter(c)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsAbleToDeckAsCost()",
                "end",
                "function s.ln_cost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.ln_costfilter,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TODECK)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.ln_costfilter,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,1,nil)",
                "\tDuel.HintSelection(g)",
                "\tDuel.SendtoDeck(g,nil,SEQ_DECKBOTTOM,REASON_COST)",
                "end",
                "function s.ln_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal dg=Duel.GetMatchingGroup(aux.TRUE,tp,LOCATION_MZONE,LOCATION_MZONE,nil)",
                "\tlocal b2=dg:GetCount()>0",
                "\tif chk==0 then return Duel.IsPlayerCanDraw(tp,1) or b2 end",
                "\tlocal sel",
                "\tif b2 then",
                "\t\tsel=Duel.SelectOption(tp,aux.Stringid(id,1),aux.Stringid(id,2))",
                "\telse",
                "\t\tsel=Duel.SelectOption(tp,aux.Stringid(id,1))",
                "\tend",
                "\te:SetLabel(sel)",
                "\tif sel==0 then",
                "\t\te:SetCategory(CATEGORY_DRAW+CATEGORY_SPECIAL_SUMMON)",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_DRAW,nil,0,tp,1)",
                "\telse",
                "\t\te:SetCategory(CATEGORY_DESTROY+CATEGORY_TODECK)",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,dg,1,0,0)",
                "\tend",
                "end",
                "function s.ln_operation(e,tp,eg,ep,ev,re,r,rp)",
                "\tif e:GetLabel()==0 then",
                "\t\ts.ln_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\telse",
                "\t\ts.ln_desop(e,tp,eg,ep,ev,re,r,rp)",
                "\tend",
                "end",
                "function s.ln_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.Draw(tp,1,REASON_EFFECT)==0 then return end",
                "\tlocal dc=Duel.GetOperatedGroup():GetFirst()",
                "\tif dc and Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand dc:IsSummonableCard() and dc:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "\t\tand Duel.SelectYesNo(tp,aux.Stringid(id,3)) then",
                "\t\tDuel.BreakEffect()",
                "\t\tDuel.SpecialSummon(dc,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.ln_desop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DESTROY)",
                "\tlocal g=Duel.SelectMatchingCard(tp,aux.TRUE,tp,LOCATION_MZONE,LOCATION_MZONE,1,1,nil)",
                "\tif g:GetCount()==0 then return end",
                "\tDuel.HintSelection(g)",
                "\tlocal own=g:GetFirst():IsControler(tp)",
                "\tlocal ct=Duel.Destroy(g,REASON_EFFECT)",
                "\tif ct>0 and own then",
                "\t\tlocal rg=Duel.GetMatchingGroup(Card.IsAbleToDeck,tp,0,LOCATION_MZONE,nil)",
                "\t\tif rg:GetCount()>0 and Duel.SelectYesNo(tp,aux.Stringid(id,4)) then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TODECK)",
                "\t\t\tlocal sg=rg:Select(tp,1,1,nil)",
                "\t\t\tDuel.HintSelection(sg)",
                "\t\t\tDuel.SendtoDeck(sg,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _qing_shan = (kind == "spell"
                      and "这个卡名在规则上也当作「源流」卡使用" in (query or "")
                      and "解放自己手卡·场上1只植物族怪兽才能发动" in (query or "")
                      and "自己不是植物族怪兽不能特殊召唤" in (query or "")
                      and "对方结束阶段，植物族怪兽以外的表侧表示怪兽在自己场上存在的场合发动" in (query or ""))
        if _qing_shan:
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.qs_spcost)")
            head.append("\te1:SetTarget(s.qs_sptg)")
            head.append("\te1:SetOperation(s.qs_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOGRAVE)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_F)")
            head.append("\te2:SetCode(EVENT_PHASE+PHASE_END)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCondition(s.qs_tgcon)")
            head.append("\te2:SetTarget(s.qs_tgtg)")
            head.append("\te2:SetOperation(s.qs_tgop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.qs_cfilter(c)",
                "\tif not c:IsRace(RACE_PLANT) then return false end",
                "\tif c:IsLocation(LOCATION_HAND) then return c:IsAbleToGraveAsCost() end",
                "\treturn c:IsReleasable()",
                "end",
                "function s.qs_spcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.qs_cfilter,tp,LOCATION_HAND+LOCATION_MZONE,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_RELEASE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.qs_cfilter,tp,LOCATION_HAND+LOCATION_MZONE,0,1,1,nil)",
                "\tif g:GetFirst():IsLocation(LOCATION_HAND) then",
                "\t\tDuel.SendtoGrave(g,REASON_COST+REASON_RELEASE)",
                "\telse",
                "\t\tDuel.Release(g,REASON_COST)",
                "\tend",
                "end",
                "function s.qs_spfilter(c,e,tp)",
                "\treturn c:IsRace(RACE_PLANT) and c:IsType(TYPE_MONSTER)",
                "\t\tand c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.qs_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\treturn Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\t\tand Duel.IsExistingMatchingCard(s.qs_spfilter,tp,LOCATION_GRAVE,0,1,nil,e,tp)",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_GRAVE)",
                "end",
                "function s.qs_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)>0 then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,aux.NecroValleyFilter(s.qs_spfilter),tp,LOCATION_GRAVE,0,1,1,nil,e,tp)",
                "\t\tif g:GetCount()>0 then",
                "\t\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)",
                "\t\tend",
                "\tend",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetTarget(s.qs_splimit)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
                "function s.qs_splimit(e,c)",
                "\tif c==nil then return false end",
                "\treturn not c:IsRace(RACE_PLANT)",
                "end",
                "function s.qs_gyfilter(c)",
                "\treturn c:IsFaceup() and not c:IsRace(RACE_PLANT)",
                "end",
                "function s.qs_tgcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetTurnPlayer()==1-tp",
                "\t\tand Duel.IsExistingMatchingCard(s.qs_gyfilter,tp,LOCATION_MZONE,0,1,nil)",
                "end",
                "function s.qs_tgtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tlocal g=Duel.GetMatchingGroup(s.qs_gyfilter,tp,LOCATION_MZONE,0,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,g,g:GetCount(),tp,0)",
                "end",
                "function s.qs_tgop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.GetMatchingGroup(s.qs_gyfilter,tp,LOCATION_MZONE,0,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoGrave(g,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _memory_bloom = (kind not in ("spell", "trap")
                         and "这个卡名在规则上也当作「记忆」卡使用" in (query or "")
                         and "这张卡可以把自己手卡·场上1张卡除外，从手卡·墓地特殊召唤" in (query or "")
                         and "把这张卡解放才能发动。从卡组把1只4星「记忆」怪兽或者4星植物族怪兽加入手卡" in (query or "")
                         and "场上的怪兽被解放的场合才能发动。除外状态的这张卡特殊召唤" in (query or ""))
        if _memory_bloom:
            head.append("\taux.AddCodeList(c,0x1f4,0x1f4e)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te1:SetCode(EFFECT_SPSUMMON_PROC)")
            head.append("\te1:SetRange(LOCATION_HAND+LOCATION_GRAVE)")
            head.append("\te1:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append("\te1:SetProperty(EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te1:SetCondition(s.mb_sprcon)")
            head.append("\te1:SetTarget(s.mb_sprtg)")
            head.append("\te1:SetOperation(s.mb_sprop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCost(s.mb_thcost)")
            head.append("\te2:SetTarget(s.mb_thtg)")
            head.append("\te2:SetOperation(s.mb_thop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e4=e2:Clone()")
            head.append("\te4:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e4)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetCode(EVENT_RELEASE)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetRange(LOCATION_REMOVED)")
            head.append("\te3:SetCountLimit(1,id+1)")
            head.append("\te3:SetCondition(s.mb_spcon)")
            head.append("\te3:SetTarget(s.mb_sptg)")
            head.append("\te3:SetOperation(s.mb_spop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.mb_cfilter(c,tp,f)",
                "\treturn f(c) and Duel.GetMZoneCount(tp,c)>0",
                "end",
                "function s.mb_sprcon(e,c)",
                "\tif c==nil then return true end",
                "\tlocal tp=c:GetControler()",
                "\treturn Duel.IsExistingMatchingCard(s.mb_cfilter,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,c,tp,Card.IsAbleToRemoveAsCost)",
                "end",
                "function s.mb_sprtg(e,tp,eg,ep,ev,re,r,rp,chk,c)",
                "\tlocal g=Duel.GetMatchingGroup(s.mb_cfilter,tp,LOCATION_HAND+LOCATION_ONFIELD,0,c,tp,Card.IsAbleToRemoveAsCost)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal tc=g:SelectUnselect(nil,tp,false,true,1,1)",
                "\tif tc then",
                "\t\te:SetLabelObject(tc)",
                "\t\treturn true",
                "\telse return false end",
                "end",
                "function s.mb_sprop(e,tp,eg,ep,ev,re,r,rp,c)",
                "\tlocal g=e:GetLabelObject()",
                "\tDuel.Remove(g,POS_FACEUP,REASON_SPSUMMON)",
                "end",
                "function s.mb_setfilter(c)",
                "\treturn aux.IsCodeListed(c,0x1f4e) and c:IsAbleToDeck()",
                "end",
                "function s.mb_thcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal fe=Duel.IsPlayerAffectedByEffect(tp,98797896)",
                "\tlocal b1=fe and Duel.IsExistingMatchingCard(s.mb_setfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil)",
                "\tlocal b2=e:GetHandler():IsReleasable()",
                "\tif chk==0 then return b1 or b2 end",
                "\tif b1 and (not b2 or Duel.SelectYesNo(tp,fe:GetDescription())) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TODECK)",
                "\t\tfe:UseCountLimit(tp)",
                "\t\tlocal dg=Duel.SelectMatchingCard(tp,s.mb_setfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil)",
                "\t\tDuel.SendtoDeck(dg,nil,SEQ_DECKSHUFFLE,REASON_COST)",
                "\telse",
                "\t\tDuel.Release(e:GetHandler(),REASON_COST)",
                "\tend",
                "end",
                "function s.mb_thfilter(c)",
                "\treturn c:IsSetCard(0x1f4) and c:IsLevel(4) and c:IsAbleToHand() or c:IsRace(RACE_PLANT) and c:IsLevel(4) and c:IsAbleToHand()",
                "end",
                "function s.mb_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.mb_thfilter,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.mb_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.mb_thfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
                "function s.mb_spcfilter(c,tp)",
                "\treturn c:IsPreviousLocation(LOCATION_MZONE)",
                "end",
                "function s.mb_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn (not eg:IsContains(c) or c:IsLocation(LOCATION_HAND)) and eg:IsExists(s.mb_spcfilter,1,nil,tp)",
                "end",
                "function s.mb_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand c:IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,0,0)",
                "end",
                "function s.mb_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) then",
                "\t\tif Duel.SpecialSummonStep(c,0,tp,tp,false,false,POS_FACEUP) then",
                "\t\tend",
                "\t\tDuel.SpecialSummonComplete()",
                "\tend",
                "end",
            ]
            idx += 4
            _skip_rest = True
            continue
        _skating_field = (kind == "spell"
                          and "这个卡名在规则上也当作「滑轮」卡使用" in (query or "")
                          and "的攻击力·守备力上升场上的「滑轮」怪兽数量" in (query or "")
                          and "把包含这张卡的自己场上2只「滑轮」怪兽送去墓地才能发动" in (query or "")
                          and "那个发动无效并破坏" in (query or ""))
        if _skating_field:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_TOGRAVE+CATEGORY_DECKDES)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetOperation(s.sk_op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_UPDATE_ATTACK)")
            head.append("\te2:SetRange(LOCATION_FZONE)")
            head.append("\te2:SetTargetRange(LOCATION_MZONE,LOCATION_MZONE)")
            head.append("\te2:SetTarget(aux.TargetBoolFunction(Card.IsSetCard,0xc01))")
            head.append("\te2:SetValue(s.sk_val)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=e2:Clone()")
            head.append("\te3:SetCode(EFFECT_UPDATE_DEFENSE)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetDescription(aux.Stringid(id,1))")
            head.append("\te4:SetCategory(CATEGORY_NEGATE+CATEGORY_DESTROY)")
            head.append("\te4:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te4:SetCode(EVENT_CHAINING)")
            head.append("\te4:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DAMAGE_CAL)")
            head.append("\te4:SetRange(LOCATION_MZONE)")
            head.append("\te4:SetCondition(s.sk_cond4)")
            head.append("\te4:SetCost(s.sk_cost4)")
            head.append("\te4:SetTarget(s.sk_tg4)")
            head.append("\te4:SetOperation(s.sk_op4)")
            head.append("\tlocal e5=Effect.CreateEffect(c)")
            head.append("\te5:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_GRANT)")
            head.append("\te5:SetRange(LOCATION_FZONE)")
            head.append("\te5:SetTargetRange(LOCATION_MZONE,LOCATION_MZONE)")
            head.append("\te5:SetTarget(s.sk_tfilter)")
            head.append("\te5:SetLabelObject(e4)")
            head.append("\tc:RegisterEffect(e5)")
            funcs += [
                "function s.sk_f1(c)",
                "\treturn c:IsSetCard(0xc01) and c:IsAbleToGrave()",
                "end",
                "function s.sk_op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.GetMatchingGroup(s.sk_f1,tp,LOCATION_DECK,0,nil)",
                "\tif g:GetCount()>0 and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\t\tlocal sg=g:Select(tp,1,1,nil)",
                "\t\tDuel.SendtoGrave(sg,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.sk_f2(c)",
                "\treturn c:IsFaceup() and c:IsSetCard(0xc01)",
                "end",
                "function s.sk_val(e,c)",
                "\treturn Duel.GetMatchingGroupCount(s.sk_f2,e:GetHandlerPlayer(),LOCATION_MZONE,LOCATION_MZONE,nil)*400",
                "end",
                "function s.sk_tfilter(e,c)",
                "\treturn c:IsType(TYPE_EFFECT) and c:IsSetCard(0xc01)",
                "end",
                "function s.sk_cond4(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn rp==1-tp and not e:GetHandler():IsStatus(STATUS_BATTLE_DESTROYED) and Duel.IsChainNegatable(ev)",
                "end",
                "function s.sk_f4(c)",
                "\treturn c:IsFaceup() and c:IsAbleToGraveAsCost()",
                "end",
                "function s.sk_cost4(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsAbleToGraveAsCost()",
                "\t\tand Duel.IsExistingMatchingCard(s.sk_f4,tp,LOCATION_MZONE,0,1,c) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.sk_f4,tp,LOCATION_MZONE,0,1,1,c)+c",
                "\tDuel.SendtoGrave(g,REASON_COST)",
                "end",
                "function s.sk_tg4(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tDuel.SetOperationInfo(0,CATEGORY_NEGATE,eg,1,0,0)",
                "\tif re:GetHandler():IsDestructable() and re:GetHandler():IsRelateToEffect(re) then",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,eg,1,0,0)",
                "\tend",
                "end",
                "function s.sk_op4(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.NegateActivation(ev) and re:GetHandler():IsRelateToEffect(re) then",
                "\t\tDuel.Destroy(eg,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _astral_lich = (kind not in ("spell", "trap")
                        and "此卡可以从手牌特殊召唤" in (query or "")
                        and "根据送去墓地的怪兽类型分别适用以下效果" in (query or "")
                        and "将1只融合素材中记载有该怪兽卡名的融合怪兽视作融合召唤特殊召唤" in (query or "")
                        and "进行同步召唤" in (query or ""))
        if _astral_lich:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te1:SetCode(EFFECT_SPSUMMON_PROC)")
            head.append("\te1:SetProperty(EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append("\te1:SetCondition(s.al_spcon)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,0))")
            head.append("\te2:SetCategory(CATEGORY_TODECK+CATEGORY_REMOVE+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCondition(s.al_con)")
            head.append("\te2:SetCost(s.al_cost)")
            head.append("\te2:SetTarget(s.al_target)")
            head.append("\te2:SetOperation(s.al_activate)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.al_spfilter(c)",
                "\treturn c:IsType(TYPE_FUSION+TYPE_SYNCHRO)",
                "end",
                "function s.al_spcon(e,c)",
                "\tif c==nil then return true end",
                "\tlocal tp=c:GetControler()",
                "\treturn Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.al_spfilter,tp,LOCATION_GRAVE,LOCATION_GRAVE,1,nil)",
                "end",
                "function s.al_con(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.IsMainPhase()",
                "end",
                "function s.al_costfilter(c)",
                "\treturn c:IsType(TYPE_FUSION+TYPE_SYNCHRO) and c:IsAbleToGraveAsCost()",
                "end",
                "function s.al_cost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.al_costfilter,tp,LOCATION_EXTRA,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.al_costfilter,tp,LOCATION_EXTRA,0,1,1,nil)",
                "\tlocal tc=g:GetFirst()",
                "\tif not tc then return end",
                "\te:SetLabel(tc:IsType(TYPE_FUSION) and 1 or 2)",
                "\tDuel.SendtoGrave(g,REASON_COST)",
                "end",
                "function s.al_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsAbleToDeck() end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,c,1,0,0)",
                "\tif e:GetLabel()==1 then",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,nil,1,tp,LOCATION_MZONE+LOCATION_GRAVE)",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_EXTRA)",
                "end",
                "function s.al_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not c:IsRelateToEffect(e) then return end",
                "\tif Duel.SendtoDeck(c,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)==0 or not c:IsLocation(LOCATION_DECK) then return end",
                "\tif e:GetLabel()==1 then",
                "\t\ts.al_remop(e,tp,eg,ep,ev,re,r,rp)",
                "\telse",
                "\t\ts.al_synop(e,tp,eg,ep,ev,re,r,rp)",
                "\tend",
                "end",
                "function s.al_rmfilter(c)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsAbleToRemove()",
                "end",
                "function s.al_fusfilter(c,e,tp,code)",
                "\treturn c:IsType(TYPE_FUSION) and aux.IsMaterialListCode(c,code)",
                "\t\tand c:IsCanBeSpecialSummoned(e,SUMMON_TYPE_FUSION,tp,false,false)",
                "\t\tand Duel.GetLocationCountFromEx(tp,tp,nil,c)>0",
                "end",
                "function s.al_remop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal rg=Duel.GetMatchingGroup(s.al_rmfilter,tp,LOCATION_MZONE+LOCATION_GRAVE,0,nil)",
                "\tif rg:GetCount()==0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal mc=rg:Select(tp,1,1,nil):GetFirst()",
                "\tif not mc then return end",
                "\tlocal code=mc:GetCode()",
                "\tif Duel.Remove(mc,POS_FACEUP,REASON_EFFECT)==0 then return end",
                "\tlocal fg=Duel.GetMatchingGroup(s.al_fusfilter,tp,LOCATION_EXTRA,0,nil,e,tp,code)",
                "\tif fg:GetCount()==0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal fc=fg:Select(tp,1,1,nil):GetFirst()",
                "\tif not fc then return end",
                "\tfc:SetMaterial(nil)",
                "\tif Duel.SpecialSummon(fc,SUMMON_TYPE_FUSION,tp,tp,false,false,POS_FACEUP)>0 then",
                "\t\tfc:CompleteProcedure()",
                "\tend",
                "end",
                "function s.al_synmfilter(c)",
                "\treturn c:IsType(TYPE_MONSTER)",
                "end",
                "function s.al_synfilter(c,mg)",
                "\treturn c:IsType(TYPE_SYNCHRO) and c:IsSynchroSummonable(nil,mg)",
                "end",
                "function s.al_synop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal mg=Duel.GetMatchingGroup(s.al_synmfilter,tp,LOCATION_MZONE+LOCATION_HAND,0,nil)",
                "\tif mg:GetCount()==0 then return end",
                "\tlocal sg=Duel.GetMatchingGroup(s.al_synfilter,tp,LOCATION_EXTRA,0,nil,mg)",
                "\tif sg:GetCount()==0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal sc=sg:Select(tp,1,1,nil):GetFirst()",
                "\tif sc then",
                "\t\tDuel.SynchroSummon(tp,sc,nil,mg)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _garm = (kind not in ("spell", "trap")
                 and "手卡·墓地的这张卡给那只怪兽装备。装备怪兽得到以下效果" in (query or "")
                 and "这张卡不会受到以这张卡为对象发动的卡的效果影响" in (query or "")
                 and "双方墓地有「宿命重缚的不死剑士」存在，这张卡送去墓地的场合才能发动。这张卡在对方场上特殊召唤，这个效果特殊召唤的这只怪兽从场上离开的场合除外" in (query or ""))
        if _garm:
            head.append("\taux.AddCodeList(c,16821001)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_EQUIP)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetRange(LOCATION_HAND+LOCATION_GRAVE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.gm_eqtg)")
            head.append("\te1:SetOperation(s.gm_eqop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCode(EVENT_TO_GRAVE)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCondition(s.gm_spcon)")
            head.append("\te2:SetTarget(s.gm_sptg)")
            head.append("\te2:SetOperation(s.gm_spop)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.gm_eqtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsFaceup() end",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_SZONE)>0",
                "\t\tand Duel.IsExistingTarget(Card.IsFaceup,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil) end",
                "\tDuel.SelectTarget(tp,Card.IsFaceup,tp,LOCATION_MZONE,LOCATION_MZONE,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_EQUIP,e:GetHandler(),1,0,0)",
                "end",
                "function s.gm_eqfilter(e,c)",
                "\treturn c==e:GetLabelObject()",
                "end",
                "function s.gm_eqop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not c:IsRelateToEffect(e) then return end",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif Duel.GetLocationCount(tp,LOCATION_SZONE)<=0 or tc:IsFacedown() or not tc:IsRelateToEffect(e) then return end",
                "\tif Duel.Equip(tp,c,tc) then",
                "\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_EQUIP_LIMIT)",
                "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\te1:SetLabelObject(tc)",
                "\t\te1:SetValue(s.gm_eqfilter)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\tc:RegisterEffect(e1)",
                "\t\tlocal e2=Effect.CreateEffect(c)",
                "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te2:SetProperty(EFFECT_FLAG_SINGLE_RANGE+EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\te2:SetRange(LOCATION_MZONE)",
                "\t\te2:SetCode(EFFECT_IMMUNE_EFFECT)",
                "\t\te2:SetValue(s.gm_efilter)",
                "\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e2)",
                "\tend",
                "end",
                "function s.gm_efilter(e,te)",
                "\tlocal c=e:GetHandler()",
                "\tlocal ec=te:GetHandler()",
                "\tif ec:IsHasCardTarget(c) then return true end",
                "\treturn te:IsHasType(EFFECT_TYPE_ACTIONS) and te:IsHasProperty(EFFECT_FLAG_CARD_TARGET) and c:IsRelateToEffect(te)",
                "end",
                "function s.gm_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.IsExistingMatchingCard(Card.IsCode,tp,LOCATION_GRAVE,LOCATION_GRAVE,1,nil,16821001)",
                "end",
                "function s.gm_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.GetLocationCount(1-tp,LOCATION_MZONE)>0",
                "\t\tand c:IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEUP,1-tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,0,0)",
                "end",
                "function s.gm_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) then",
                "\t\tif Duel.SpecialSummon(c,0,tp,1-tp,false,false,POS_FACEUP) then",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_LEAVE_FIELD_REDIRECT)",
                "\t\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_REDIRECT)",
                "\t\t\te1:SetValue(LOCATION_REMOVED)",
                "\t\t\tc:RegisterEffect(e1)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _bguard = (kind in ("spell", "trap")
                   and "这个卡名的③的效果在决斗中只能使用一次" in (query or "")
                   and "攻击宣言时才能发动。自己回复2000基本分" in (query or "")
                   and "自己场上的通常怪兽不会被战斗破坏" in (query or "")
                   and "直到下次的对方回合结束时，自己受到的战斗伤害变成0" in (query or ""))
        if _bguard:
            _tok = _card_code("君王之剑衍生物") or 86868604
            head.append("\t-- 基础发动效果")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\t-- 效果1：自己的「君王之剑衍生物」攻击宣言时回复2000")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_RECOVER)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te1:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te1:SetCode(EVENT_ATTACK_ANNOUNCE)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetCountLimit(1)")
            head.append("\te1:SetCondition(s.rec_con)")
            head.append("\te1:SetTarget(s.rec_tg)")
            head.append("\te1:SetOperation(s.rec_op)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\t-- 效果2：自己场上的通常怪兽不会被战斗破坏")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_INDESTRUCTABLE_BATTLE)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetTargetRange(LOCATION_MZONE,0)")
            head.append("\te2:SetTarget(s.indestg)")
            head.append("\te2:SetValue(1)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\t-- 效果3：把墓地的这张卡除外才能发动。直到下次的对方回合结束时，自己受到的战斗伤害变成0")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,1))")
            head.append("\te3:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te3:SetRange(LOCATION_GRAVE)")
            head.append("\te3:SetCountLimit(1,id+EFFECT_COUNT_CODE_DUEL)")
            head.append("\te3:SetCost(aux.bfgcost)")
            head.append("\te3:SetTarget(s.dam_tg)")
            head.append("\te3:SetOperation(s.dam_op)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.rec_con(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal a=Duel.GetAttacker()",
                f"\treturn a:IsControler(tp) and a:IsCode({_tok})",
                "end",
                "function s.rec_tg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tDuel.SetTargetPlayer(tp)",
                "\tDuel.SetTargetParam(2000)",
                "\tDuel.SetOperationInfo(0,CATEGORY_RECOVER,nil,0,tp,2000)",
                "end",
                "function s.rec_op(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal p,d=Duel.GetChainInfo(0,CHAININFO_TARGET_PLAYER,CHAININFO_TARGET_PARAM)",
                "\tDuel.Recover(p,d,REASON_EFFECT)",
                "end",
                "function s.indestg(e,c)",
                "\treturn c:IsType(TYPE_NORMAL)",
                "end",
                "function s.dam_tg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "end",
                "function s.dam_op(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ae1=Effect.CreateEffect(e:GetHandler())",
                "\tae1:SetType(EFFECT_TYPE_FIELD)",
                "\tae1:SetCode(EFFECT_CHANGE_DAMAGE)",
                "\tae1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\tae1:SetTargetRange(1,0)",
                "\tae1:SetValue(0)",
                "\tae1:SetReset(RESET_PHASE+PHASE_END,2)",
                "\tDuel.RegisterEffect(ae1,tp)",
                "\tlocal ae2=ae1:Clone()",
                "\tae2:SetCode(EFFECT_NO_EFFECT_DAMAGE)",
                "\tDuel.RegisterEffect(ae2,tp)",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _dimhole = (kind == "trap"
                    and "自己墓地没有卡存在的情况下" in (query or "")
                    and "也可以从手牌发动" in (query or "")
                    and "宣言一个卡的种类" in (query or "")
                    and "直到回合结束时为止" in (query or ""))
        if _dimhole:
            head.append("\t-- 卡种：陷阱")
            head.append("\t-- 效果1：宣言一个卡的种类（魔法·陷阱·怪兽），直到回合结束时适用三个●效果")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_REMOVE)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.tg1)")
            head.append("\te1:SetOperation(s.op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\t-- 效果2：自己墓地没有卡的场合可以从手卡发动")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te2:SetCode(EFFECT_TRAP_ACT_IN_HAND)")
            head.append("\te2:SetCondition(s.con2)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_CARDTYPE)",
                "\tDuel.SetTargetParam(Duel.AnnounceType(tp))",
                "end",
                "function s.op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal opt=Duel.GetChainInfo(0,CHAININFO_TARGET_PARAM)",
                "\tlocal ae1=Effect.CreateEffect(c)",
                "\tae1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\tae1:SetCode(EVENT_CHAINING)",
                "\tae1:SetLabel(opt)",
                "\tae1:SetOperation(s.rmop1)",
                "\tae1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(ae1,tp)",
                "\tlocal ae2=Effect.CreateEffect(c)",
                "\tae2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\tae2:SetCode(EVENT_CHAINING)",
                "\tae2:SetLabel(opt)",
                "\tae2:SetOperation(s.rmop2)",
                "\tae2:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(ae2,tp)",
                "\tlocal ae3=Effect.CreateEffect(c)",
                "\tae3:SetType(EFFECT_TYPE_FIELD)",
                "\tae3:SetProperty(EFFECT_FLAG_SET_AVAILABLE+EFFECT_FLAG_IGNORE_RANGE+EFFECT_FLAG_IGNORE_IMMUNE)",
                "\tae3:SetCode(EFFECT_TO_GRAVE_REDIRECT)",
                "\tae3:SetTargetRange(0xff,0xff)",
                "\tae3:SetLabel(opt)",
                "\tae3:SetTarget(s.rmtg)",
                "\tae3:SetValue(LOCATION_REMOVED)",
                "\tae3:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(ae3,tp)",
                "end",
                "function s.con2(e)",
                "\treturn Duel.GetFieldGroupCount(e:GetHandlerPlayer(),LOCATION_GRAVE,0)==0",
                "end",
                "function s.istype(re,opt)",
                "\tif not re then return false end",
                "\tif opt==0 then return re:IsActiveType(TYPE_MONSTER)",
                "\telseif opt==1 then return re:IsActiveType(TYPE_SPELL)",
                "\telse return re:IsActiveType(TYPE_TRAP) end",
                "end",
                "function s.rmop1(e,tp,eg,ep,ev,re,r,rp)",
                "\tif rp~=1-tp or not s.istype(re,e:GetLabel()) then return end",
                "\tlocal g=Duel.GetDecktopGroup(1-tp,1)",
                "\tif g:GetCount()==0 then return end",
                "\tDuel.Hint(HINT_CARD,0,id)",
                "\tDuel.Remove(g,POS_FACEUP,REASON_EFFECT)",
                "end",
                "function s.rmop2(e,tp,eg,ep,ev,re,r,rp)",
                "\tif rp~=1-tp or s.istype(re,e:GetLabel()) then return end",
                "\tlocal g=Duel.GetDecktopGroup(tp,2)",
                "\tif g:GetCount()==0 then return end",
                "\tDuel.Hint(HINT_CARD,0,id)",
                "\tDuel.Remove(g,POS_FACEUP,REASON_EFFECT)",
                "end",
                "function s.typefilter(c,opt)",
                "\tif opt==0 then return c:IsType(TYPE_MONSTER)",
                "\telseif opt==1 then return c:IsType(TYPE_SPELL)",
                "\telse return c:IsType(TYPE_TRAP) end",
                "end",
                "function s.rmtg(e,c)",
                "\tif c:GetOwner()==e:GetHandlerPlayer() then return false end",
                "\treturn s.typefilter(c,e:GetLabel())",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _bsword = (kind in ("spell", "trap")
                   and "不能对应这张卡的发动让卡的效果发动" in (query or "")
                   and "自己回合，对方把效果发动的场合才能发动" in (query or "")
                   and "召唤·特殊召唤·盖放的场上的卡的效果发动" in (query or ""))
        if _bsword:
            head.append("\t-- 卡种：陷阱")
            head.append("\t-- 效果1：对方在自回合发动效果的场合，连锁发动；本回合召唤·特殊召唤·盖放的卡不能发动效果，连锁对方效果时无效之")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_CHAINING)")
            head.append("\te1:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te1:SetCondition(s.con1)")
            head.append("\te1:SetTarget(s.tg1)")
            head.append("\te1:SetOperation(s.op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tif not s.global_check then")
            head.append("\t\ts.global_check=true")
            head.append("\t\tlocal ge1=Effect.CreateEffect(c)")
            head.append("\t\tge1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)")
            head.append("\t\tge1:SetCode(EVENT_SSET)")
            head.append("\t\tge1:SetOperation(s.checkop)")
            head.append("\t\tDuel.RegisterEffect(ge1,0)")
            head.append("\tend")
            funcs += [
                "function s.checkop(e,tp,eg,ep,ev,re,r,rp)",
                "\tfor tc in aux.Next(eg) do",
                "\t\ttc:RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,0,1)",
                "\tend",
                "end",
                "function s.con1(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn rp==1-tp and Duel.GetTurnPlayer()==tp",
                "end",
                "function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tlocal ch=Duel.GetCurrentChain()-1",
                "\tif ch>0 and Duel.GetChainInfo(ch,CHAININFO_TRIGGERING_PLAYER)==1-tp then",
                "\t\tlocal te=Duel.GetChainInfo(ch,CHAININFO_TRIGGERING_EFFECT)",
                "\t\te:SetLabel(ch)",
                "\t\te:SetCategory(CATEGORY_DISABLE)",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_DISABLE,te:GetHandler(),1,0,0)",
                "\telse",
                "\t\te:SetLabel(0)",
                "\t\te:SetCategory(0)",
                "\tend",
                "\tDuel.SetChainLimit(aux.FALSE)",
                "end",
                "function s.op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ae=Effect.CreateEffect(e:GetHandler())",
                "\tae:SetType(EFFECT_TYPE_FIELD)",
                "\tae:SetCode(EFFECT_CANNOT_ACTIVATE)",
                "\tae:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\tae:SetTargetRange(0,1)",
                "\tae:SetValue(s.aclimit)",
                "\tae:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(ae,tp)",
                "\tif e:GetLabel()>0 then",
                "\t\tDuel.BreakEffect()",
                "\t\tDuel.NegateEffect(e:GetLabel())",
                "\tend",
                "end",
                "function s.aclimit(e,re,tp)",
                "\tlocal rc=re:GetHandler()",
                "\tif not rc:IsOnField() then return false end",
                "\treturn (rc:IsLocation(LOCATION_MZONE) and rc:IsStatus(STATUS_SUMMON_TURN+STATUS_SPSUMMON_TURN)) or rc:GetFlagEffect(id)~=0",
                "end",
            ]
            idx += 1
            _skip_rest = True
            continue
        _undead_sword = (kind not in ("spell", "trap")
                         and "在对方场上特殊召唤" in (query or "")
                         and "这张卡的原本持有者从卡组" in (query or ""))
        if _undead_sword:
            _um = re.search(r"「([^」]+)」卡名记述", query or "")
            _ucode = _card_code(_um.group(1)) if _um else None
            if _ucode is None:
                _ucode = {"宿命重缚的不死剑士": 16821001}.get(_um.group(1) if _um else "", 16821001)
            head.append("\t-- 卡种：怪兽")
            head.append(f"\tif aux.AddCodeList then aux.AddCodeList(c,{_ucode}) end")
            head.append("\t-- 效果1：把墓地里以指定卡名记述的卡除外，在对方场上特殊召唤")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te1:SetCode(EFFECT_SPSUMMON_PROC)")
            head.append("\te1:SetProperty(EFFECT_FLAG_UNCOPYABLE+EFFECT_FLAG_SPSUM_PARAM)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetTargetRange(POS_FACEUP,1)")
            head.append("\te1:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append("\te1:SetCondition(s.con1)")
            head.append("\te1:SetOperation(s.op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\t-- 效果2：特殊召唤成功时，原本持有者从卡组特殊召唤1只记述怪兽")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_F)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetTarget(s.tg2)")
            head.append("\te2:SetOperation(s.op2)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.f1_1(c,e,tp)",
                f"\treturn aux.IsCodeListed(c,{_ucode}) and c:IsAbleToRemoveAsCost()",
                "end",
                "function s.con1(e,c)",
                "\tif c==nil then return true end",
                "\tlocal tp=c:GetControler()",
                "\tlocal tp2=1-tp",
                "\treturn Duel.GetLocationCount(tp2,LOCATION_MZONE)>0 and Duel.IsExistingMatchingCard(s.f1_1,tp,LOCATION_GRAVE,0,1,c)",
                "end",
                "function s.op1(e,tp,eg,ep,ev,re,r,rp,c)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.f1_1,tp,LOCATION_GRAVE,0,1,1,c)",
                "\tDuel.Remove(g,POS_FACEUP,REASON_COST)",
                "end",
                "function s.f2_1(c,e,tp)",
                f"\treturn c:IsType(TYPE_MONSTER) and aux.IsCodeListed(c,{_ucode}) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.tg2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tlocal owner=c:GetOwner()",
                "\tif chk==0 then return Duel.GetLocationCount(owner,LOCATION_MZONE,owner)>0 and Duel.IsExistingMatchingCard(s.f2_1,owner,LOCATION_DECK,0,1,nil,e,owner) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,owner,LOCATION_DECK)",
                "\te:SetLabel(owner)",
                "end",
                "function s.op2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal owner=e:GetLabel()",
                "\tif Duel.GetLocationCount(owner,LOCATION_MZONE,owner)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,owner,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(owner,s.f2_1,owner,LOCATION_DECK,0,1,1,nil,e,owner)",
                "\tif #g>0 then Duel.SpecialSummon(g,0,owner,owner,false,false,POS_FACEUP) end",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _pubhand = (kind == "spell" and eff.timing == "这个效果特殊召唤成功的场合"
                    and "对方手卡随机1张公开" in (query or "")
                    and "公开的那张卡在对方手卡存在时不能发动效果" in (query or ""))
        if _pubhand:
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：把墓地的这张卡除外才能发动，随机公开对方1张手卡，公开的那张卡在对方手卡存在时不能发动效果")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_IGNITION)")
            head.append(f"\te{i}:SetRange(LOCATION_GRAVE)")
            head.append(f"\te{i}:SetCountLimit(1,id-10000000)")
            head.append(f"\te{i}:SetCost(s.cost{i})")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            funcs += [
                f"function s.cost{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsAbleToRemoveAsCost() end",
                "\tDuel.Remove(e:GetHandler(),POS_FACEUP,REASON_COST)",
                "end",
                f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetFieldGroup(tp,0,LOCATION_HAND):IsExists(function(c) return not c:IsPublic() end,1,nil) end",
                "end",
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.GetFieldGroup(tp,0,LOCATION_HAND)",
                "\tg=g:Filter(function(c) return not c:IsPublic() end,nil)",
                "\tif not g or #g==0 then return end",
                "\tlocal rc=g:RandomSelect(tp,1):GetFirst()",
                "\tif not rc then return end",
                "\tlocal pe=Effect.CreateEffect(e:GetHandler())",
                "\tpe:SetType(EFFECT_TYPE_SINGLE)",
                "\tpe:SetCode(EFFECT_PUBLIC)",
                "\tpe:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\trc:RegisterEffect(pe)",
                "\tlocal ce=pe:Clone()",
                "\tce:SetCode(EFFECT_CANNOT_TRIGGER)",
                "\tce:SetValue(1)",
                "\trc:RegisterEffect(ce)",
                "end",
            ]
            continue
        _trap_monster = (kind == "trap" and idx == 0
                         and "这张卡发动后变成通常怪兽" in (query or "")
                         and "在怪兽区域特殊召唤" in (query or ""))
        if _trap_monster:
            _m = re.search(r"变成通常怪兽（([^）]+)）", query or "")
            _spec = _m.group(1) if _m else ""
            _race = next((v for k, v in RACES.items() if k in _spec), "RACE_WARRIOR")
            _attr = next((v for k, v in ATTRS.items() if k in _spec), "ATTRIBUTE_LIGHT")
            _lv = re.search(r"(\d+)星", _spec)
            _ad = re.search(r"攻(\d+)\s*/\s*守(\d+)", _spec)
            _lv_s = _lv.group(1) if _lv else "4"
            _atk_s = _ad.group(1) if _ad else "0"
            _def_s = _ad.group(2) if _ad else "0"
            _opt_m = re.search(r"自己场上有「([^」]+)」存在的场合[^。]*?可以再选场上1只表侧表示怪兽效果无效化", query or "")
            _cond_code = None
            if _opt_m:
                _cond_code = _card_code(_opt_m.group(1))
                if _cond_code is None:
                    _cond_code = {"黄金卿埃尔德里奇": 95440946}.get(_opt_m.group(1))
            idx += 1
            i = idx
            head.append("\t-- 卡种：陷阱")
            head.append(f"\t-- 效果{i}：这张卡发动后变成通常怪兽在怪兽区域特殊召唤（陷阱怪兽）")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetDescription(aux.Stringid(id,0))")
            head.append(f"\te{i}:SetCategory(CATEGORY_SPECIAL_SUMMON" + ("+CATEGORY_DISABLE" if _cond_code else "") + ")")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\te{i}:SetCountLimit(1,id)")
            head.append(f"\te{i}:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_END_PHASE)")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            funcs += [
                f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                f"\t\tand Duel.IsPlayerCanSpecialSummonMonster(tp,id,0,TYPES_NORMAL_TRAP_MONSTER,{_atk_s},{_def_s},{_lv_s},{_race},{_attr}) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,0,0)",
                "end",
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0",
                f"\t\tor not Duel.IsPlayerCanSpecialSummonMonster(tp,id,0,TYPES_NORMAL_TRAP_MONSTER,{_atk_s},{_def_s},{_lv_s},{_race},{_attr}) then return end",
                "\tc:AddMonsterAttribute(TYPE_NORMAL+TYPE_TRAP)",
                "\tif Duel.SpecialSummon(c,0,tp,tp,true,false,POS_FACEUP)==0 then return end",
            ]
            if _cond_code:
                funcs += [
                    f"\tif Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and c:IsCode({_cond_code}) end,tp,LOCATION_ONFIELD,0,1,nil)",
                    "\t\tand Duel.IsExistingMatchingCard(aux.NegateEffectMonsterFilter,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil)",
                    "\t\tand Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                    "\t\tDuel.BreakEffect()",
                    "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DISABLE)",
                    "\t\tlocal g=Duel.SelectMatchingCard(tp,aux.NegateEffectMonsterFilter,tp,LOCATION_MZONE,LOCATION_MZONE,1,1,1,nil)",
                    "\t\tDuel.HintSelection(g)",
                    "\t\tlocal tc=g:GetFirst()",
                    "\t\tif tc and (tc:IsFaceup() and not tc:IsDisabled()) or tc:IsType(TYPE_TRAPMONSTER) then",
                    "\t\t\tDuel.NegateRelatedChain(tc,RESET_TURN_SET)",
                    "\t\t\tlocal d1=Effect.CreateEffect(c)",
                    "\t\t\td1:SetType(EFFECT_TYPE_SINGLE)",
                    "\t\t\td1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                    "\t\t\td1:SetCode(EFFECT_DISABLE)",
                    "\t\t\td1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                    "\t\t\ttc:RegisterEffect(d1)",
                    "\t\t\tlocal d2=d1:Clone()",
                    "\t\t\td2:SetCode(EFFECT_DISABLE_EFFECT)",
                    "\t\t\td2:SetValue(RESET_TURN_SET)",
                    "\t\t\ttc:RegisterEffect(d2)",
                    "\t\t\tif tc:IsType(TYPE_TRAPMONSTER) then",
                    "\t\t\t\tlocal d3=d1:Clone()",
                    "\t\t\t\td3:SetCode(EFFECT_DISABLE_TRAPMONSTER)",
                    "\t\t\t\ttc:RegisterEffect(d3)",
                    "\t\t\tend",
                    "\t\tend",
                    "\tend",
                ]
            funcs.append("end")
            continue
        if getattr(eff, "heatwave_ban", False):
            idx += 1
            i = idx
            head.append(f"\t-- 卡种：{'魔法' if kind == 'spell' else '陷阱'}")
            head.append(f"\t-- 效果{i}：主要阶段1开始时，双方不能把效果怪兽召唤·特殊召唤")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\te{i}:SetCondition(s.con{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            funcs += [
                f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetCurrentPhase()==PHASE_MAIN1 and not Duel.CheckPhaseActivity()",
                "end",
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetTargetRange(1,1)",
                f"\te1:SetTarget(s.fl{i})",
                "\te1:SetReset(RESET_PHASE+PHASE_END,2)",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tlocal e2=e1:Clone()",
                "\te2:SetCode(EFFECT_CANNOT_SUMMON)",
                "\tDuel.RegisterEffect(e2,tp)",
                "end",
                f"function s.fl{i}(e,c,sump,sumtype,sumpos,targetp)",
                "\treturn c:GetOriginalType()&TYPE_EFFECT>0 and sumtype~=SUMMON_TYPE_DUAL",
                "end"]
            continue
        if kind in ("spell", "trap") and "受到伤害发动" in (eff.timing or ""):
            # 持续伤害触发的魔法／陷阱：先注册发动效果，再注册常驻的触发效果（17700037）
            idx += 1
            _ai = idx
            head.append(f"\t-- 卡种：{'魔法' if kind == 'spell' else '陷阱'}")
            head.append(f"\t-- 效果{_ai}：发动")
            head.append(f"\tlocal e{_ai}=Effect.CreateEffect(c)")
            head.append(f"\te{_ai}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{_ai}:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\tc:RegisterEffect(e{_ai})")
        if eff.procedure:
            if kind in ("spell", "trap"):
                continue  # 魔陷正文里提到「连接召唤」不代表这张卡有召唤流程
            head.append(f"\t-- {eff.procedure} 召唤流程")
            head.append("\t" + PROCEDURES[eff.procedure].format(n=2))
            head.append("\tc:EnableReviveLimit()")
            continue
        if eff.ritual_proc:
            spec = eff.ritual_proc
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：仪式召唤")
            if spec.get("hand_quick"):
                head.append(f"\tlocal e{i}=aux.AddRitualProcGreater2(c,aux.TRUE,nil,nil,aux.TRUE,true)")
                head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
                head.append(f"\te{i}:SetType(EFFECT_TYPE_QUICK_O)")
                head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
                head.append(f"\te{i}:SetRange(LOCATION_HAND)")
                if eff.limit:
                    head.append(f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
                head.append(f"\te{i}:SetCondition(s.con{i})")
                if eff.cost:
                    head.append(f"\te{i}:SetCost(s.cost{i})")
                head.append(f"\te{i}:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)")
                head.append(f"\tc:RegisterEffect(e{i})")
                funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\tlocal ph=Duel.GetCurrentPhase()",
                          "\treturn Duel.GetTurnPlayer()~=tp and (ph==PHASE_MAIN1 or ph==PHASE_MAIN2)",
                          "end"]
                if eff.cost:
                    _, check, op = eff.cost
                    funcs += [f"function s.cost{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                              f"\tif chk==0 then return {check} end",
                              (f"\t{op}" if op else ""), "end"]
            else:
                loc = spec["loc"]
                race = spec.get("race")
                exrace = spec.get("exrace")
                sp_pred = f"c:IsRace({race})" if race else "true"
                if exrace:
                    ex_pred = (f"c:IsLevelAbove(1) and c:IsRace({exrace})"
                               " and c:IsAbleToDeck()")
                else:
                    ex_pred = "false"
                head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
                head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
                head.append(f"\te{i}:SetCategory(CATEGORY_SPECIAL_SUMMON)")
                head.append(f"\te{i}:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
                head.append(f"\te{i}:SetCode(EVENT_TO_GRAVE)")
                head.append(f"\te{i}:SetProperty(EFFECT_FLAG_DELAY)")
                if eff.limit:
                    head.append(f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
                head.append(f"\te{i}:SetCondition(s.con{i})")
                head.append(f"\te{i}:SetTarget(s.tg{i})")
                head.append(f"\te{i}:SetOperation(s.op{i})")
                head.append(f"\tc:RegisterEffect(e{i})")
                funcs += [
                    f"function s.f{i}_0(c)",
                    f"\treturn {ex_pred}",
                    "end",
                    f"function s.f{i}_1(c,e,tp)",
                    f"\treturn {sp_pred}",
                    "end",
                    f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                    "\tlocal ph=Duel.GetCurrentPhase()",
                    "\treturn ph~=PHASE_DAMAGE and ph~=PHASE_DAMAGE_CAL and e:GetHandler():IsReason(REASON_EFFECT)",
                    "end",
                    f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                    "\tif chk==0 then",
                    "\t\tlocal mg1=Duel.GetRitualMaterial(tp)",
                    f"\t\tlocal mg2=Duel.GetMatchingGroup(s.f{i}_0,tp,LOCATION_GRAVE,0,nil)",
                    f"\t\treturn Duel.IsExistingMatchingCard(aux.RitualUltimateFilter,tp,{loc},0,1,nil,s.f{i}_1,e,tp,mg1,mg2,Card.GetLevel,\"Greater\")",
                    "\tend",
                    f"\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,{loc})",
                    "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,nil,0,tp,LOCATION_GRAVE)",
                    "end",
                    f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                    "\tlocal mg1=Duel.GetRitualMaterial(tp)",
                    f"\tlocal mg2=Duel.GetMatchingGroup(aux.NecroValleyFilter(s.f{i}_0),tp,LOCATION_GRAVE,0,nil)",
                    "\t::cancel::",
                    "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                    f"\tlocal g=Duel.SelectMatchingCard(tp,aux.NecroValleyFilter(aux.RitualUltimateFilter),tp,{loc},0,1,1,nil,s.f{i}_1,e,tp,mg1,mg2,Card.GetLevel,\"Greater\")",
                    "\tlocal tc=g:GetFirst()",
                    "\tif tc then",
                    "\t\tlocal mg=mg1:Filter(Card.IsCanBeRitualMaterial,tc,tc)",
                    "\t\tlocal lv=tc:GetLevel()",
                    "\t\tmg:Merge(mg2)",
                    "\t\tif tc.mat_filter then",
                    "\t\t\tmg=mg:Filter(tc.mat_filter,tc,tp)",
                    "\t\telse",
                    "\t\t\tmg:RemoveCard(tc)",
                    "\t\tend",
                    "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_RELEASE)",
                    "\t\taux.GCheckAdditional=aux.RitualCheckAdditional(tc,lv,\"Greater\")",
                    "\t\tlocal mat=mg:SelectSubGroup(tp,aux.RitualCheck,true,1,lv,tp,tc,lv,\"Greater\")",
                    "\t\taux.GCheckAdditional=nil",
                    "\t\tif not mat then goto cancel end",
                    "\t\ttc:SetMaterial(mat)",
                    f"\t\tlocal mat2=mat:Filter(Card.IsLocation,nil,LOCATION_GRAVE):Filter(s.f{i}_0,nil)",
                    "\t\tif #mat2>0 then",
                    "\t\t\tDuel.HintSelection(mat2)",
                    "\t\tend",
                    "\t\tmat:Sub(mat2)",
                    "\t\tDuel.ReleaseRitualMaterial(mat)",
                    "\t\tDuel.SendtoDeck(mat2,nil,SEQ_DECKSHUFFLE,REASON_EFFECT+REASON_MATERIAL+REASON_RITUAL)",
                    "\t\tDuel.BreakEffect()",
                    "\t\tDuel.SpecialSummon(tc,SUMMON_TYPE_RITUAL,tp,tp,false,true,POS_FACEUP)",
                    "\t\ttc:CompleteProcedure()",
                    "\tend",
                    "end",
                ]
            continue
        if eff.spsummon_rule:
            spec = eff.spsummon_rule
            idx += 1
            i = idx
            kind_r = spec["kind"]
            head.append(f"\t-- 效果{i}：特殊召唤规则")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_FIELD)")
            head.append(f"\te{i}:SetCode(EFFECT_SPSUMMON_PROC)")
            head.append(f"\te{i}:SetProperty(EFFECT_FLAG_UNCOPYABLE)")
            head.append(f"\te{i}:SetRange({spec['loc']})")
            if spec.get("limit") == "oath":
                head.append(f"\te{i}:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            elif spec.get("limit") == "name":
                head.append(f"\te{i}:SetCountLimit(1,id)")
            head.append(f"\te{i}:SetCondition(s.spcon{i})")
            if kind_r == "zone":
                head.append(f"\te{i}:SetValue(s.spval{i})")
                funcs += [
                    f"function s.spcon{i}(e,c)",
                    "\tif c==nil then return true end",
                    "\tlocal tp=c:GetControler()",
                    f"\treturn Duel.GetLocationCount(tp,LOCATION_MZONE,tp,LOCATION_REASON_TOFIELD,{spec['zone']})>0",
                    "end",
                    f"function s.spval{i}(e,c)",
                    f"\treturn 0,{spec['zone']}",
                    "end",
                ]
            elif kind_r == "discard":
                head.append(f"\te{i}:SetTarget(s.sptg{i})")
                head.append(f"\te{i}:SetOperation(s.spop{i})")
                funcs += [
                    f"function s.spcon{i}(e,c)",
                    "\tif c==nil then return true end",
                    "\tlocal tp=c:GetControler()",
                    "\treturn Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                    "\t\tand Duel.IsExistingMatchingCard(Card.IsDiscardable,tp,LOCATION_HAND,0,1,c,REASON_SPSUMMON)",
                    "end",
                    f"function s.sptg{i}(e,tp,eg,ep,ev,re,r,rp,chk,c)",
                    "\tlocal g=Duel.GetMatchingGroup(Card.IsDiscardable,tp,LOCATION_HAND,0,c,REASON_SPSUMMON)",
                    "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DISCARD)",
                    "\tlocal tc=g:SelectUnselect(nil,tp,false,true,1,1)",
                    "\tif tc then",
                    "\t\te:SetLabelObject(tc)",
                    "\t\treturn true",
                    "\telse return false end",
                    "end",
                    f"function s.spop{i}(e,tp,eg,ep,ev,re,r,rp,c)",
                    "\tlocal g=e:GetLabelObject()",
                    "\tDuel.SendtoGrave(g,REASON_SPSUMMON+REASON_DISCARD)",
                ]
                cc = spec.get("change_code")
                if cc:
                    funcs += [
                        "\tlocal e1=Effect.CreateEffect(c)",
                        "\te1:SetType(EFFECT_TYPE_SINGLE)",
                        "\te1:SetCode(EFFECT_CHANGE_CODE)",
                        "\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                        f"\te1:SetValue({cc})",
                        "\te1:SetReset(RESET_EVENT+0xff0000)",
                        "\tc:RegisterEffect(e1)",
                    ]
                funcs += ["end"]
            elif kind_r == "pair":
                head.append(f"\te{i}:SetTarget(s.sptg{i})")
                head.append(f"\te{i}:SetOperation(s.spop{i})")
                head.append(f"\te{i}:SetValue(SUMMON_VALUE_SELF)")
                (f1, v1), (f2, v2) = spec["pair"]
                funcs += [
                    f"function s.spfilter{i}(c)",
                    "\treturn c:IsFaceup() and c:IsAbleToGraveAsCost()",
                    "end",
                    f"function s.spcheck{i}(g,tp)",
                    f"\treturn aux.mzctcheck(g,tp) and aux.gffcheck(g,{f1},{v1},{f2},{v2})",
                    "end",
                    f"function s.spcon{i}(e,c)",
                    "\tif c==nil then return true end",
                    "\tlocal tp=c:GetControler()",
                    f"\tlocal g=Duel.GetMatchingGroup(s.spfilter{i},tp,LOCATION_MZONE,0,nil)",
                    f"\treturn g:CheckSubGroup(s.spcheck{i},2,2,tp)",
                    "end",
                    f"function s.sptg{i}(e,tp,eg,ep,ev,re,r,rp,chk,c)",
                    f"\tlocal g=Duel.GetMatchingGroup(s.spfilter{i},tp,LOCATION_MZONE,0,nil)",
                    "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                    f"\tlocal sg=g:SelectSubGroup(tp,s.spcheck{i},true,2,2,tp)",
                    "\tif sg then",
                    "\t\tsg:KeepAlive()",
                    "\t\te:SetLabelObject(sg)",
                    "\t\treturn true",
                    "\telse return false end",
                    "end",
                    f"function s.spop{i}(e,tp,eg,ep,ev,re,r,rp,c)",
                    "\tlocal g=e:GetLabelObject()",
                    "\tDuel.SendtoGrave(g,REASON_SPSUMMON)",
                    "\tg:DeleteGroup()",
                    "end",
                ]
            else:
                cond_expr = " and ".join(x for x in ["Duel.GetLocationCount(tp,LOCATION_MZONE)>0", spec.get("cond") or ""] if x)
                funcs += [
                    f"function s.spcon{i}(e,c)",
                    "\tif c==nil then return true end",
                    "\tlocal tp=c:GetControler()",
                    f"\treturn {cond_expr}",
                    "end",
                ]
            head.append(f"\tc:RegisterEffect(e{i})")
            continue
        steps = [s for s in eff.steps if s.actions and s.actions[0] in ACTIONS]
        if eff.operation_restriction:
            spec = eff.operation_restriction
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：发动后注册玩家限制")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
            if spec["kind"] == "set_lock":
                head.append("\te%d:SetCategory(CATEGORY_DISABLE)" % i)
            if spec.get("timing"):
                head.append("\te%d:SetType(EFFECT_TYPE_TRIGGER_O)" % i)
                head.append("\te%d:SetCode(EVENT_SSET)" % i)
                head.append("\te%d:SetProperty(EFFECT_FLAG_DELAY)" % i)
                head.append("\te%d:SetRange(LOCATION_HAND)" % i)
            elif kind in ("spell", "trap"):
                head.append("\te%d:SetType(EFFECT_TYPE_ACTIVATE)" % i)
                head.append("\te%d:SetCode(EVENT_FREE_CHAIN)" % i)
            else:
                head.append("\te%d:SetType(EFFECT_TYPE_IGNITION)" % i)
                head.append("\te%d:SetRange(LOCATION_MZONE)" % i)
            if eff.limit:
                head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                            else f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
            if eff.conditions:
                head.append(f"\te{i}:SetCondition(s.con{i})")
            if eff.cost:
                head.append(f"\te{i}:SetCost(s.cost{i})")
            if spec["kind"] == "set_lock":
                head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            if eff.cost:
                _, check, operation = eff.cost
                funcs += [f"function s.cost{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                          f"\tif chk==0 then return {check} end"]
                funcs += ["\t" + line for line in operation.split("\n") if line]
                funcs.append("end")
            if eff.conditions:
                funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\treturn " + " and ".join(eff.conditions), "end"]
            if spec["kind"] == "set_lock":
                funcs += [f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                          "\tif chk==0 then return true end", "end",
                          f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\tlocal r1=Effect.CreateEffect(e:GetHandler())",
                          "\tr1:SetType(EFFECT_TYPE_FIELD)",
                          "\tr1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                          "\tr1:SetCode(EFFECT_CANNOT_MSET)",
                          f"\tr1:SetTargetRange({spec['range']})",
                          f"\tr1:SetTarget(function(e,c) return c:IsLocation({spec['locations']}) end)",
                          "\tr1:SetReset(RESET_PHASE+PHASE_END)",
                          "\tDuel.RegisterEffect(r1,tp)",
                          "\tlocal r2=r1:Clone()",
                          "\tr2:SetCode(EFFECT_CANNOT_SSET)",
                          "\tDuel.RegisterEffect(r2,tp)", "end"]
            else:
                funcs += [f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\tlocal r1=Effect.CreateEffect(e:GetHandler())",
                          "\tr1:SetType(EFFECT_TYPE_FIELD)",
                          "\tr1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                          "\tr1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                          f"\tr1:SetTargetRange({spec['range']})",
                          "\tr1:SetLabel(e:GetLabel()+1)",
                          "\tr1:SetTarget(function(e,c) return c:IsLevelAbove(e:GetLabel()) end)",
                          f"\tr1:SetReset({spec['reset']})",
                          "\tDuel.RegisterEffect(r1,tp)", "end"]
            continue
        if eff.spell_rule and kind in ("spell", "trap"):
            rule = eff.spell_rule
            idx += 1
            i = idx
            for aux_code in rule.get("aux_codes", []):
                head.append(f"\tif aux.AddCodeList then aux.AddCodeList(c,{aux_code}) end")
            head.append(f"\t-- 效果{i}：{rule['label']}")
            if rule["mode"] == "activation" or rule.get("with_activate", True):
                head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
                head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
                head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            if rule["mode"] == "activation":
                if rule.get("category"):
                    # 需要连锁描述的无效类发动与官方一致同时设置 description/category；
                    # 纯回合限制块不额外描述，否则 SELECT_CHAIN 的 detail 会与官方不同。
                    head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
                    head.append(f"\te{i}:SetCategory({rule['category']})")
                if rule.get("condition"):
                    head.append(f"\te{i}:SetCondition(s.con{i})")
                if rule.get("target_check"):
                    head.append(f"\te{i}:SetTarget(s.tg{i})")
                head.append(f"\te{i}:SetOperation(s.op{i})")
                head.append(f"\tc:RegisterEffect(e{i})")
                if rule.get("target_check"):
                    funcs += [f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                              f"\tif chk==0 then return {rule['target_check']} end", "end"]
                funcs += [f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)", "\tlocal c=e:GetHandler()"]
                if rule.get("disable_group"):
                    funcs += [
                        f"\tlocal g=Duel.GetMatchingGroup(Card.IsFaceup,tp,{rule.get('disable_owner', '0')},LOCATION_MZONE,nil)",
                        "\tfor tc in aux.Next(g) do",
                        "\t\tlocal r1=Effect.CreateEffect(c)",
                        "\t\tr1:SetType(EFFECT_TYPE_SINGLE)",
                        "\t\tr1:SetCode(EFFECT_CANNOT_TRIGGER)",
                        "\t\tr1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                        "\t\ttc:RegisterEffect(r1)",
                        "\tend",
                    ]
                for j, op in enumerate(rule.get("operations", []), 1):
                    funcs += [f"\tlocal r{j}=Effect.CreateEffect(c)",
                              f"\tr{j}:SetType(EFFECT_TYPE_FIELD)",
                              f"\tr{j}:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                              f"\tr{j}:SetCode({op['code']})",
                              f"\tr{j}:SetTargetRange({op['range']})"]
                    if op.get("target"):
                        funcs.append(f"\tr{j}:SetTarget({op['target']})")
                    if op.get("condition"):
                        funcs.append(f"\tr{j}:SetCondition({op['condition']})")
                    if op.get("value"):
                        funcs.append(f"\tr{j}:SetValue({op['value']})")
                    funcs += [f"\tr{j}:SetReset({op['reset']})", f"\tDuel.RegisterEffect(r{j},tp)"]
                funcs.append("end")
                if rule.get("condition"):
                    funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                              f"\treturn {rule['condition']}", "end"]
            else:
                if rule.get("with_activate", True):
                    head.append(f"\tc:RegisterEffect(e{i})")
                head.append(f"\tlocal e{i}a=Effect.CreateEffect(c)")
                head.append(f"\te{i}a:SetType(EFFECT_TYPE_FIELD)")
                head.append(f"\te{i}a:SetCode({rule['code']})")
                head.append(f"\te{i}a:SetRange(LOCATION_SZONE)")
                head.append(f"\te{i}a:SetTargetRange({rule['range']})")
                if rule.get("condition"):
                    head.append(f"\te{i}a:SetCondition(s.con{i})")
                if rule.get("target"):
                    head.append(f"\te{i}a:SetTarget({rule['target']})")
                if rule.get("value"):
                    head.append(f"\te{i}a:SetValue({rule['value']})")
                head.append(f"\tc:RegisterEffect(e{i}a)")
                for j, clone_code in enumerate(rule.get("clone_codes", []), 2):
                    suffix = chr(ord("a") + j - 1)
                    head.append(f"\tlocal e{i}{suffix}=e{i}a:Clone()")
                    head.append(f"\te{i}{suffix}:SetCode({clone_code})")
                    head.append(f"\tc:RegisterEffect(e{i}{suffix})")
                if rule.get("condition"):
                    funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                              f"\treturn {rule['condition']}", "end"]
            continue
        if eff.target_resist and not steps:
            txt = eff.src_text or query
            m = re.search(r"(\d+)只", txt)
            n = int(m.group(1)) if m else 1
            ttp = "tp" if "自己场上" in txt else "0"
            tloc = "LOCATION_ONFIELD"
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：取对象抗性")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            if kind in ("spell", "trap"):
                head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
                head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            else:
                head.append(f"\te{i}:SetType(EFFECT_TYPE_IGNITION)")
                head.append(f"\te{i}:SetRange(LOCATION_MZONE)")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            funcs.append(f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)")
            funcs.append(f"\tif chk==0 then return Duel.IsExistingMatchingCard(aux.TRUE,tp,{ttp},{tloc},{n},nil,e,tp) end")
            funcs.append("\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)")
            funcs.append(f"\tDuel.SelectTarget(tp,aux.TRUE,tp,{ttp},{tloc},{n},{n},nil,e,tp)")
            funcs.append("end")
            funcs.append(f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)")
            funcs.append("\tlocal g=Duel.GetTargetCards(e)")
            funcs.append("\tif #g==0 then return end")
            funcs.append("\tlocal tc=g:GetFirst()")
            funcs.append("\twhile tc do")
            for j, (code, val) in enumerate(eff.target_resist, 1):
                funcs.append(f"\t\tlocal r{j}=Effect.CreateEffect(e:GetHandler())")
                funcs.append(f"\t\tr{j}:SetType(EFFECT_TYPE_SINGLE)")
                funcs.append(f"\t\tr{j}:SetCode({code})")
                funcs.append(f"\t\tr{j}:SetValue({val})")
                funcs.append(f"\t\tr{j}:SetReset(RESET_EVENT+RESET_PHASE+PHASE_END)")
                funcs.append(f"\t\ttc:RegisterEffect(r{j})")
            funcs.append("\t\ttc=g:GetNext()")
            funcs.append("\tend")
            funcs.append("end")
            continue
        if eff.static_self and not steps and kind not in ("spell", "trap"):
            code, val, label = eff.static_self
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：{label}")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_SINGLE)")
            if code in ("EFFECT_UPDATE_ATTACK", "EFFECT_UPDATE_DEFENSE"):
                head.append(f"\te{i}:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append(f"\te{i}:SetCode({code})")
            if code in ("EFFECT_UPDATE_ATTACK", "EFFECT_UPDATE_DEFENSE"):
                head.append(f"\te{i}:SetRange(LOCATION_MZONE)")
            if val is not None:
                head.append(f"\te{i}:SetValue({val})")
            head.append(f"\tc:RegisterEffect(e{i})")
            continue
        if eff.attribute_option and eff.resist and not steps:
            code, val = eff.resist
            idx += 1
            i = idx
            head += [
                f"\t-- 效果{i}：展示属性手卡，获得当回合抗性",
                f"\tlocal e{i}=Effect.CreateEffect(c)",
                f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))",
                f"\te{i}:SetType(EFFECT_TYPE_QUICK_O)",
                f"\te{i}:SetCode(EVENT_FREE_CHAIN)",
                f"\te{i}:SetRange(LOCATION_MZONE)",
                f"\te{i}:SetCost(s.cost{i})",
                f"\te{i}:SetTarget(s.tg{i})",
                f"\te{i}:SetOperation(s.op{i})",
            ]
            if eff.conditions:
                head.append(f"\te{i}:SetCondition(s.con{i})")
            if eff.limit:
                head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                            else f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
            head.append(f"\tc:RegisterEffect(e{i})")
            _, check, operation = eff.cost
            funcs += [f"function s.cost{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                      f"\tif chk==0 then return {check} end"]
            funcs += ["\t" + line for line in operation.split("\n")]
            funcs += ["end", f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                      "\tif chk==0 then return true end", "end",
                      f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\tlocal c=e:GetHandler()",
                      "\tif not c:IsRelateToChain() then return end",
                      "\tlocal e1=Effect.CreateEffect(c)",
                      "\te1:SetType(EFFECT_TYPE_SINGLE)",
                      f"\te1:SetCode({code})",
                      "\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                      f"\te1:SetValue({val})",
                      "\te1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                      "\tc:RegisterEffect(e1)", "end"]
            if eff.conditions:
                funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\treturn " + " and ".join(eff.conditions), "end"]
            continue
        if eff.resist and not steps:
            code, val = eff.resist
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：抗性（{code}）")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_SINGLE)")
            head.append(f"\te{i}:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append(f"\te{i}:SetCode({code})")
            head.append(f"\te{i}:SetRange(LOCATION_MZONE)")
            head.append(f"\te{i}:SetValue({val})")
            head.append(f"\tc:RegisterEffect(e{i})")
            continue
        if eff.field_static and not steps:
            fs = eff.field_static
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：{fs['label']}")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_FIELD)")
            head.append(f"\te{i}:SetCode({fs['code']})")
            if fs.get("property", "EFFECT_FLAG_PLAYER_TARGET"):
                head.append(f"\te{i}:SetProperty({fs.get('property', 'EFFECT_FLAG_PLAYER_TARGET')})")
            head.append(f"\te{i}:SetRange({fs.get('loc', 'LOCATION_MZONE')})")
            head.append(f"\te{i}:SetTargetRange{fs['range']}")
            if fs["target"]:
                head.append(f"\te{i}:SetTarget({fs['target']})")
            head.append(f"\te{i}:SetValue({fs['value']})")
            head.append(f"\tc:RegisterEffect(e{i})")
            continue
        if eff.chain_negate:
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：从墓地发动类别的连锁无效")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
            head.append("\te%d:SetCategory(CATEGORY_NEGATE)" % i)
            head.append(f"\te{i}:SetType(EFFECT_TYPE_QUICK_O)")
            head.append(f"\te{i}:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DAMAGE_CAL)")
            head.append(f"\te{i}:SetCode(EVENT_CHAINING)")
            head.append(f"\te{i}:SetRange(LOCATION_HAND)")
            if eff.limit:
                head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                            else f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
            head.append(f"\te{i}:SetCondition(s.con{i})")
            if eff.cost:
                head.append(f"\te{i}:SetCost(s.cost{i})")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            if eff.cost:
                _, check, op = eff.cost
                funcs += [f"function s.cost{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                          f"\tif chk==0 then return {check} end", f"\t{op}", "end"]
            funcs += [f"function s.cfilter{i}(c)",
                      "\treturn c:IsLocation(LOCATION_GRAVE) and c:IsType(TYPE_MONSTER)", "end",
                      f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)"]
            cats = ("CATEGORY_TOHAND", "CATEGORY_TODECK", "CATEGORY_TOEXTRA",
                    "CATEGORY_SPECIAL_SUMMON", "CATEGORY_REMOVE")
            for j, cat in enumerate(cats, 1):
                funcs.append(f"\tlocal ex{j},g{j},gc{j},dp{j},dv{j}=Duel.GetOperationInfo(ev,{cat})")
            checks = []
            for j in range(1, 6):
                filt = f"s.cfilter{i}" if j == 4 else "Card.IsLocation"
                tail = "nil" if j == 4 else "nil,LOCATION_GRAVE"
                checks.append(f"(ex{j} and (dv{j}&LOCATION_GRAVE==LOCATION_GRAVE "
                              f"or g{j} and g{j}:IsExists({filt},1,{tail})))")
            funcs += ["\treturn (" + "\n\t\tor ".join(checks) + ")",
                      "\t\tand Duel.IsChainNegatable(ev)", "end",
                      f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                      "\tif chk==0 then return true end",
                      "\tDuel.SetOperationInfo(0,CATEGORY_NEGATE,eg,1,0,0)", "end",
                      f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\tDuel.NegateActivation(ev)", "end"]
            continue
        _memory_reproof = (kind not in ("spell", "trap")
                           and "自己战斗阶段以及对方主要阶段，把手卡·墓地的这张卡给对方出示才能发动" in (query or "")
                           and "下次自己的抽卡阶段·准备阶段·主要阶段1跳过" in (query or "")
                           and "②：只要这张卡在怪兽区域存在" in (query or ""))
        if _memory_reproof:
            if "对方场上1张魔法·陷阱卡破坏" in (query or ""):
                lz_variant = "win"
            elif "对方场上1张表侧表示卡的效果无效化" in (query or ""):
                lz_variant = "neg"
            else:
                lz_variant = "mill"
            lz_cat = {"win": "CATEGORY_DESTROY+CATEGORY_SPECIAL_SUMMON",
                      "neg": "CATEGORY_TOGRAVE+CATEGORY_SPECIAL_SUMMON",
                      "mill": "CATEGORY_DESTROY+CATEGORY_SPECIAL_SUMMON"}[lz_variant]
            head.append("\taux.AddCodeList(c,71791010)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append(f"\te1:SetCategory({lz_cat})")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND+LOCATION_GRAVE)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.lz_repcon)")
            head.append("\te1:SetCost(s.lz_repcost)")
            head.append("\te1:SetOperation(s.lz_repop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            if lz_variant == "win":
                head.append("\te3:SetType(EFFECT_TYPE_FIELD)")
                head.append("\te3:SetCode(EFFECT_PIERCE)")
                head.append("\te3:SetRange(LOCATION_MZONE)")
                head.append("\te3:SetTargetRange(LOCATION_MZONE,0)")
                head.append("\te3:SetTarget(s.lz_atktg)")
            elif lz_variant == "neg":
                head.append("\te3:SetType(EFFECT_TYPE_FIELD)")
                head.append("\te3:SetCode(EFFECT_CANNOT_INACTIVATE)")
                head.append("\te3:SetRange(LOCATION_MZONE)")
                head.append("\te3:SetValue(s.lz_effectfilter)")
            else:
                head.append("\te3:SetType(EFFECT_TYPE_FIELD)")
                head.append("\te3:SetCode(EFFECT_CANNOT_ACTIVATE)")
                head.append("\te3:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
                head.append("\te3:SetTargetRange(0,1)")
                head.append("\te3:SetRange(LOCATION_MZONE)")
                head.append("\te3:SetValue(1)")
                head.append("\te3:SetCondition(s.lz_actcon)")
            head.append("\tc:RegisterEffect(e3)")
            lz_funcs = [
                "function s.lz_repcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ph=Duel.GetCurrentPhase()",
                "\tif Duel.GetTurnPlayer()~=tp then",
                "\t\treturn ph==PHASE_MAIN1 or ph==PHASE_MAIN2",
                "\telse",
                "\t\treturn (ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE)",
                "\tend",
                "end",
                "function s.lz_repcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return (c:IsLocation(LOCATION_HAND) and not e:GetHandler():IsPublic()) or c:IsLocation(LOCATION_GRAVE) end",
                "\tDuel.ConfirmCards(1-tp,e:GetHandler())",
                "end",
                "function s.lz_repop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal e0=Effect.CreateEffect(c)",
                "\te0:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\te0:SetCode(EVENT_PHASE+PHASE_BATTLE_START)",
                "\te0:SetCountLimit(1)",
                "\te0:SetTarget(s.lz_stg)",
                "\te0:SetOperation(s.lz_sop)",
                "\te0:SetReset(RESET_PHASE+PHASE_BATTLE_START)",
                "\tDuel.RegisterEffect(e0,tp)",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetCode(EFFECT_SKIP_DP)",
                "\te1:SetTargetRange(1,0)",
                "\tif Duel.GetTurnPlayer()==tp then",
                "\t\te1:SetLabel(Duel.GetTurnCount())",
                "\t\te1:SetCondition(s.lz_skipcon)",
                "\t\te1:SetReset(RESET_PHASE+PHASE_END+RESET_SELF_TURN,2)",
                "\telse",
                "\t\te1:SetReset(RESET_PHASE+PHASE_END+RESET_SELF_TURN,1)",
                "\tend",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tlocal e2=Effect.CreateEffect(c)",
                "\te2:SetType(EFFECT_TYPE_FIELD)",
                "\te2:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te2:SetCode(EFFECT_SKIP_SP)",
                "\te2:SetTargetRange(1,0)",
                "\tif Duel.GetTurnPlayer()==tp then",
                "\t\te2:SetLabel(Duel.GetTurnCount())",
                "\t\te2:SetCondition(s.lz_skipcon)",
                "\t\te2:SetReset(RESET_PHASE+PHASE_END+RESET_SELF_TURN,2)",
                "\telse",
                "\t\te2:SetReset(RESET_PHASE+PHASE_END+RESET_SELF_TURN,1)",
                "\tend",
                "\tDuel.RegisterEffect(e2,tp)",
                "\tlocal e3=Effect.CreateEffect(c)",
                "\te3:SetType(EFFECT_TYPE_FIELD)",
                "\te3:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te3:SetCode(EFFECT_SKIP_M1)",
                "\te3:SetTargetRange(1,0)",
                "\tif Duel.GetTurnPlayer()==tp then",
                "\t\te3:SetLabel(Duel.GetTurnCount())",
                "\t\te3:SetCondition(s.lz_skipcon)",
                "\t\te3:SetReset(RESET_PHASE+PHASE_END+RESET_SELF_TURN,2)",
                "\telse",
                "\t\te3:SetReset(RESET_PHASE+PHASE_END+RESET_SELF_TURN,1)",
                "\tend",
                "\tDuel.RegisterEffect(e3,tp)",
                "\tif Duel.GetCurrentPhase()>=PHASE_BATTLE_START and Duel.GetCurrentPhase()<PHASE_BATTLE and c:IsRelateToEffect(e) and c:IsCanBeSpecialSummoned(e,0,tp,false,false) and Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and Duel.SelectEffectYesNo(tp,c,aux.Stringid(id,1)) then",
                "\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.lz_skipcon(e)",
                "\treturn Duel.GetTurnCount()~=e:GetLabel()",
                "end",
            ]
            if lz_variant == "win":
                lz_funcs += [
                    "function s.lz_stg(e,tp,eg,ep,ev,re,r,rp,chk)",
                    "\tif chk==0 then return Duel.IsExistingMatchingCard(aux.TRUE,tp,0,LOCATION_SZONE,1,nil) end",
                    "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,nil,1,1-tp,LOCATION_SZONE)",
                    "end",
                    "function s.lz_sop(e,tp,eg,ep,ev,re,r,rp)",
                    "\tDuel.Hint(HINT_CARD,0,id)",
                    "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DESTROY)",
                    "\tlocal sg=Duel.SelectMatchingCard(tp,aux.TRUE,tp,0,LOCATION_SZONE,1,1,nil)",
                    "\tif sg:GetCount()>0 then",
                    "\t\tDuel.HintSelection(sg)",
                    "\t\tDuel.Destroy(sg,REASON_EFFECT)",
                    "\tend",
                    "end",
                    "function s.lz_atktg(e,c)",
                    "\treturn aux.IsCodeListed(c,71791010)",
                    "end",
                ]
            elif lz_variant == "neg":
                lz_funcs += [
                    "function s.lz_stg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                    "\tlocal sg=Duel.GetMatchingGroup(aux.NegateAnyFilter,tp,0,LOCATION_ONFIELD,nil)",
                    "\tif chk==0 then return sg:GetCount()>0 end",
                    "\tDuel.SetOperationInfo(0,CATEGORY_DISABLE,sg,1,0,0)",
                    "end",
                    "function s.lz_sop(e,tp,eg,ep,ev,re,r,rp)",
                    "\tDuel.Hint(HINT_CARD,0,id)",
                    "\tlocal sg=Duel.GetMatchingGroup(aux.NegateAnyFilter,tp,0,LOCATION_ONFIELD,nil)",
                    "\tif sg:GetCount()>0 then",
                    "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DISABLE)",
                    "\t\tlocal tg=sg:Select(tp,1,1,nil)",
                    "\t\tDuel.HintSelection(tg)",
                    "\t\tlocal sc=tg:GetFirst()",
                    "\t\tif not sc:IsCanBeDisabledByEffect(e) then return end",
                    "\t\tDuel.NegateRelatedChain(sc,RESET_TURN_SET)",
                    "\t\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                    "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                    "\t\te2:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                    "\t\te2:SetCode(EFFECT_DISABLE)",
                    "\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                    "\t\tsc:RegisterEffect(e2)",
                    "\t\tlocal e3=e2:Clone()",
                    "\t\te3:SetCode(EFFECT_DISABLE_EFFECT)",
                    "\t\te3:SetValue(RESET_TURN_SET)",
                    "\t\tsc:RegisterEffect(e3)",
                    "\t\tif sc:IsType(TYPE_TRAPMONSTER) then",
                    "\t\t\tlocal e4=e2:Clone()",
                    "\t\t\te4:SetCode(EFFECT_DISABLE_TRAPMONSTER)",
                    "\t\t\tsc:RegisterEffect(e4)",
                    "\t\tend",
                    "\t\tDuel.AdjustInstantly(sc)",
                    "\tend",
                    "end",
                    "function s.lz_effectfilter(e,ct)",
                    "\tlocal p=e:GetHandler():GetControler()",
                    "\tlocal te,tp,loc=Duel.GetChainInfo(ct,CHAININFO_TRIGGERING_EFFECT,CHAININFO_TRIGGERING_PLAYER,CHAININFO_TRIGGERING_LOCATION)",
                    "\treturn p==tp and aux.IsCodeListed(te:GetHandler(),71791010) and bit.band(loc,LOCATION_HAND+LOCATION_GRAVE)~=0",
                    "end",
                ]
            else:
                lz_funcs += [
                    "function s.lz_stg(e,tp,eg,ep,ev,re,r,rp,chk)",
                    "\tif chk==0 then return Duel.IsExistingMatchingCard(Card.IsAbleToGrave,tp,0,LOCATION_ONFIELD,1,nil) end",
                    "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,1-tp,LOCATION_ONFIELD)",
                    "end",
                    "function s.lz_sop(e,tp,eg,ep,ev,re,r,rp)",
                    "\tDuel.Hint(HINT_CARD,0,id)",
                    "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                    "\tlocal sg=Duel.SelectMatchingCard(tp,Card.IsAbleToGrave,tp,0,LOCATION_ONFIELD,1,1,nil)",
                    "\tif sg:GetCount()>0 then",
                    "\t\tDuel.HintSelection(sg)",
                    "\t\tDuel.SendtoGrave(sg,REASON_EFFECT)",
                    "\tend",
                    "end",
                    "function s.lz_cfilter(c)",
                    "\treturn c:IsCode(71791010)",
                    "end",
                    "function s.lz_actcon(e,tp)",
                    "\tlocal tp=e:GetHandler():GetOwner()",
                    "\tlocal ph=Duel.GetCurrentPhase()",
                    "\treturn ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE and Duel.IsExistingMatchingCard(s.lz_cfilter,tp,LOCATION_ONFIELD,0,1,nil)",
                    "end",
                ]
            funcs += lz_funcs
            idx += 2
            _skip_rest = True
            continue
        _blood_stele = (kind in ("spell", "trap")
                        and "泣血计数物" in (query or "")
                        and "恶魔族·不死族怪兽" in (query or ""))
        if _blood_stele:
            head.append("\tc:EnableCounterPermit(0x1f0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.bs_sptg)")
            head.append("\te1:SetOperation(s.bs_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)")
            head.append("\te2:SetCode(EVENT_CHAINING)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetOperation(s.bs_ctop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,1))")
            head.append("\te3:SetCategory(CATEGORY_TOGRAVE)")
            head.append("\te3:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetCountLimit(1,id+100)")
            head.append("\te3:SetCost(s.bs_cost2)")
            head.append("\te3:SetTarget(s.bs_tgtg)")
            head.append("\te3:SetOperation(s.bs_tgop)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetDescription(aux.Stringid(id,2))")
            head.append("\te4:SetCategory(CATEGORY_DRAW)")
            head.append("\te4:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te4:SetRange(LOCATION_SZONE)")
            head.append("\te4:SetCountLimit(1,id+200)")
            head.append("\te4:SetCost(s.bs_cost4)")
            head.append("\te4:SetTarget(s.bs_drtg)")
            head.append("\te4:SetOperation(s.bs_drop)")
            head.append("\tc:RegisterEffect(e4)")
            head.append("\tlocal e5=Effect.CreateEffect(c)")
            head.append("\te5:SetDescription(aux.Stringid(id,3))")
            head.append("\te5:SetCategory(CATEGORY_TODECK)")
            head.append("\te5:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te5:SetRange(LOCATION_SZONE)")
            head.append("\te5:SetCountLimit(1,id+300)")
            head.append("\te5:SetCost(s.bs_cost6)")
            head.append("\te5:SetTarget(s.bs_rttg)")
            head.append("\te5:SetOperation(s.bs_rtop)")
            head.append("\tc:RegisterEffect(e5)")
            funcs += [
                "function s.bs_spfilter(c,e,tp)",
                "\treturn c:IsLevelAbove(5) and (c:IsRace(RACE_FIEND) or c:IsRace(RACE_ZOMBIE))",
                "\t\tand c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.bs_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_GRAVE)",
                "end",
                "function s.bs_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tlocal g=Duel.GetMatchingGroup(s.bs_spfilter,tp,LOCATION_GRAVE,0,nil,e,tp)",
                "\tif g:GetCount()==0 then return end",
                "\tif not Duel.SelectYesNo(tp,aux.Stringid(id,0)) then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal sg=g:Select(tp,1,1,nil)",
                "\tlocal tc=sg:GetFirst()",
                "\tif not tc then return end",
                "\tif Duel.SpecialSummon(tc,0,tp,tp,false,false,POS_FACEUP)==0 then return end",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\te1:SetCode(EVENT_PHASE+PHASE_END)",
                "\te1:SetProperty(EFFECT_FLAG_IGNORE_IMMUNE)",
                "\te1:SetCountLimit(1)",
                "\te1:SetLabelObject(tc)",
                "\te1:SetOperation(s.bs_retop)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
                "function s.bs_retop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=e:GetLabelObject()",
                "\tif tc and tc:IsLocation(LOCATION_MZONE) and tc:IsFaceup() then",
                "\t\tDuel.Hint(HINT_CARD,0,id)",
                "\t\tDuel.SendtoDeck(tc,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.bs_ctfilter(re)",
                "\tif not re then return false end",
                "\tlocal rc=re:GetHandler()",
                "\treturn re:IsActiveType(TYPE_MONSTER) and rc:IsType(TYPE_MONSTER)",
                "\t\tand (rc:IsRace(RACE_FIEND) or rc:IsRace(RACE_ZOMBIE))",
                "end",
                "function s.bs_ctop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif s.bs_ctfilter(re) then",
                "\t\te:GetHandler():AddCounter(0x1f0,1)",
                "\tend",
                "end",
                "function s.bs_cost2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsCanRemoveCounter(tp,0x1f0,2,REASON_COST) end",
                "\te:GetHandler():RemoveCounter(tp,0x1f0,2,REASON_COST)",
                "end",
                "function s.bs_cost4(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsCanRemoveCounter(tp,0x1f0,4,REASON_COST) end",
                "\te:GetHandler():RemoveCounter(tp,0x1f0,4,REASON_COST)",
                "end",
                "function s.bs_cost6(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsCanRemoveCounter(tp,0x1f0,6,REASON_COST) end",
                "\te:GetHandler():RemoveCounter(tp,0x1f0,6,REASON_COST)",
                "end",
                "function s.bs_tgfilter(c)",
                "\treturn c:IsType(TYPE_MONSTER) and (c:IsRace(RACE_FIEND) or c:IsRace(RACE_ZOMBIE))",
                "\t\tand c:IsAbleToGrave()",
                "end",
                "function s.bs_tgtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.bs_tgfilter,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.bs_tgop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.bs_tgfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoGrave(g,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.bs_drtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsPlayerCanDraw(tp,1) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_DRAW,nil,0,tp,1)",
                "end",
                "function s.bs_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Draw(tp,1,REASON_EFFECT)",
                "end",
                "function s.bs_rtfilter(c)",
                "\treturn c:IsAbleToDeck()",
                "end",
                "function s.bs_rttg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.bs_rtfilter,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,nil,1,0,LOCATION_ONFIELD)",
                "end",
                "function s.bs_rtop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TODECK)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.bs_rtfilter,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.HintSelection(g)",
                "\t\tDuel.SendtoDeck(g,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _voiddream = (kind in ("spell", "trap")
                      and "自己的卡组·额外卡组的怪兽作为融合素材" in (query or "")
                      and "把1张「现世·合」送去墓地或者1张「溯忆闪回」当作发动条件除外" in (query or ""))
        if _voiddream:
            head.append("\tif aux.AddCodeList then aux.AddCodeList(c,0x1f4,0x1f4e) end")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetDescription(aux.Stringid(id,0))")
            head.append("\te0:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_FUSION_SUMMON+CATEGORY_DECKDES)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te0:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append("\te0:SetCost(s.vd_cost)")
            head.append("\te0:SetCondition(s.vd_con)")
            head.append("\te0:SetTarget(s.vd_target)")
            head.append("\te0:SetOperation(s.vd_activate)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,1))")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.vd_cost)")
            head.append("\te1:SetCondition(s.vd_con2)")
            head.append("\te1:SetTarget(s.vd_tg)")
            head.append("\te1:SetOperation(s.vd_op)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_TO_GRAVE)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetCost(s.vd_cost)")
            head.append("\te2:SetCondition(s.vd_thcon)")
            head.append("\te2:SetTarget(s.vd_thtg)")
            head.append("\te2:SetOperation(s.vd_thop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=e2:Clone()")
            head.append("\te3:SetCode(EVENT_TO_GRAVE)")
            head.append("\te3:SetCountLimit(1,id+2)")
            head.append("\te3:SetCondition(s.vd_thcon2)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te4:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te4:SetCode(EVENT_REMOVE)")
            head.append("\te4:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te4:SetCountLimit(1,id)")
            head.append("\te4:SetCost(s.vd_cost)")
            head.append("\te4:SetCondition(s.vd_thcon)")
            head.append("\te4:SetTarget(s.vd_thtg)")
            head.append("\te4:SetOperation(s.vd_thop)")
            head.append("\tc:RegisterEffect(e4)")
            head.append("\tlocal e5=e4:Clone()")
            head.append("\te5:SetCode(EVENT_REMOVE)")
            head.append("\te5:SetCountLimit(1,id+2)")
            head.append("\te5:SetCondition(s.vd_thcon2)")
            head.append("\tc:RegisterEffect(e5)")
            funcs += [
                "function s.vd_cost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\te:SetLabel(100)",
                "\treturn true",
                "end",
                "function s.vd_con(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetFlagEffect(tp,id)==0",
                "end",
                "function s.vd_disable(e,c)",
                "\treturn not aux.IsCodeListed(c,0x1f4) and not c:IsLocation(LOCATION_PZONE) and c:GetFlagEffectLabel(id)~=e:GetLabel() and (not c:IsType(TYPE_MONSTER) or (c:IsType(TYPE_EFFECT) or bit.band(c:GetOriginalType(),TYPE_EFFECT)==TYPE_EFFECT))",
                "end",
                "function s.vd_filter(c)",
                "\treturn c:IsFaceup() and c:IsCode(89459071)",
                "end",
                "function s.vd_filter0(c)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsCanBeFusionMaterial() and c:IsAbleToGrave()",
                "end",
                "function s.vd_filter1(c,e)",
                "\treturn not c:IsImmuneToEffect(e)",
                "end",
                "function s.vd_filter2(c,e,tp,m,f,chkf)",
                "\treturn c:IsType(TYPE_FUSION) and (not f or f(c))",
                "\t\tand c:IsCanBeSpecialSummoned(e,SUMMON_TYPE_FUSION,tp,false,false) and c:CheckFusionMaterial(m,nil,chkf)",
                "end",
                "function s.vd_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\tif e:GetLabel()~=100 then return false end",
                "\t\te:SetLabel(0)",
                "\t\tif e:IsHasType(EFFECT_TYPE_ACTIVATE)",
                "\t\t\tand Duel.IsExistingMatchingCard(s.vd_filter,tp,LOCATION_ONFIELD+LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) then",
                "\t\t\te:SetProperty(EFFECT_FLAG_CANNOT_INACTIVATE+EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_CAN_FORBIDDEN)",
                "\t\telse",
                "\t\t\te:SetProperty(0)",
                "\t\tend",
                "\t\tlocal chkf=tp",
                "\t\tlocal mg1=Duel.GetMatchingGroup(s.vd_filter0,tp,LOCATION_DECK+LOCATION_EXTRA,0,nil)",
                "\t\tlocal mg2=mg1",
                "\t\tmg1:Merge(mg2)",
                "\t\tlocal res=Duel.IsExistingMatchingCard(s.vd_filter2,tp,LOCATION_EXTRA,0,1,nil,e,tp,mg1,nil,chkf)",
                "\t\tif not res then",
                "\t\t\tlocal ce=Duel.GetChainMaterial(tp)",
                "\t\t\tif ce~=nil then",
                "\t\t\t\tlocal fgroup=ce:GetTarget()",
                "\t\t\t\tlocal mg2=fgroup(ce,e,tp)",
                "\t\t\t\tlocal mf=ce:GetValue()",
                "\t\t\t\tres=Duel.IsExistingMatchingCard(s.vd_filter2,tp,LOCATION_EXTRA,0,1,nil,e,tp,mg2,mf,chkf)",
                "\t\t\tend",
                "\t\tend",
                "\t\treturn res",
                "\tend",
                "\tlocal c=e:GetHandler()",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetCode(EFFECT_DISABLE)",
                "\te1:SetTargetRange(LOCATION_ONFIELD,0)",
                "\te1:SetTarget(s.vd_disable)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\te1:SetLabel(c:GetFieldID())",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tc:RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,0,1,c:GetFieldID())",
                "\tDuel.RegisterFlagEffect(tp,id,RESET_PHASE+PHASE_END,0,1)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_EXTRA)",
                "end",
                "function s.vd_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal chkf=tp",
                "\tlocal mg1=Duel.GetMatchingGroup(s.vd_filter0,tp,LOCATION_DECK+LOCATION_EXTRA,0,nil)",
                "\tlocal mg2=mg1",
                "\tmg1:Merge(mg2)",
                "\tlocal sg1=Duel.GetMatchingGroup(s.vd_filter2,tp,LOCATION_EXTRA,0,nil,e,tp,mg1,nil,chkf)",
                "\tlocal mg3=nil",
                "\tlocal sg2=nil",
                "\tlocal ce=Duel.GetChainMaterial(tp)",
                "\tif ce~=nil then",
                "\t\tlocal fgroup=ce:GetTarget()",
                "\t\tmg3=fgroup(ce,e,tp)",
                "\t\tlocal mf=ce:GetValue()",
                "\t\tsg2=Duel.GetMatchingGroup(s.vd_filter2,tp,LOCATION_EXTRA,0,nil,e,tp,mg3,mf,chkf)",
                "\tend",
                "\tif sg1:GetCount()>0 or (sg2~=nil and sg2:GetCount()>0) then",
                "\t\tlocal sg=sg1:Clone()",
                "\t\tif sg2 then sg:Merge(sg2) end",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\t\tlocal tg=sg:Select(tp,1,1,nil)",
                "\t\tlocal tc=tg:GetFirst()",
                "\t\tif sg1:IsContains(tc) and (sg2==nil or not sg2:IsContains(tc) or not Duel.SelectYesNo(tp,ce:GetDescription())) then",
                "\t\t\taux.FCheckAdditional=tc.branded_fusion_check",
                "\t\t\tlocal mat1=Duel.SelectFusionMaterial(tp,tc,mg1,nil,chkf)",
                "\t\t\taux.FCheckAdditional=nil",
                "\t\t\ttc:SetMaterial(mat1)",
                "\t\t\tDuel.SendtoGrave(mat1,REASON_EFFECT+REASON_MATERIAL+REASON_FUSION)",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.SpecialSummon(tc,SUMMON_TYPE_FUSION,tp,tp,false,false,POS_FACEUP)",
                "\t\telse",
                "\t\t\tlocal mat2=Duel.SelectFusionMaterial(tp,tc,mg3,nil,chkf)",
                "\t\t\tlocal fop=ce:GetOperation()",
                "\t\t\tfop(ce,e,tp,tc,mat2)",
                "\t\tend",
                "\t\ttc:CompleteProcedure()",
                "\tend",
                "end",
                "function s.vd_con2(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetFlagEffect(tp,id)==0",
                "end",
                "function s.vd_endfilter(c)",
                "\treturn (c:IsCode(89459080) and c:IsAbleToGrave()) or (c:IsCode(104610002) and c:IsAbleToRemoveAsCost()) and c:CheckActivateEffect(false,true,false)~=nil",
                "end",
                "function s.vd_tg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chk==0 then",
                "\t\tif e:GetLabel()~=100 then return false end",
                "\t\te:SetLabel(0)",
                "\t\treturn Duel.IsExistingMatchingCard(s.vd_endfilter,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_DECK,0,1,nil)",
                "\tend",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.vd_endfilter,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_DECK,0,1,1,nil)",
                "\tlocal te,ceg,cep,cev,cre,cr,crp=g:GetFirst():CheckActivateEffect(false,true,true)",
                "\tlocal tc=g:GetFirst()",
                "\tif tc:IsAbleToGrave() and tc:IsCode(89459080) then",
                "\t\tDuel.SendtoGrave(tc,REASON_EFFECT)",
                "\t\te:SetProperty(te:GetProperty())",
                "\t\tlocal tg=te:GetTarget()",
                "\t\tif tg then tg(e,tp,ceg,cep,cev,cre,cr,crp,1) end",
                "\t\tte:SetLabelObject(e:GetLabelObject())",
                "\t\te:SetLabelObject(te)",
                "\t\tDuel.ClearOperationInfo(0)",
                "\telse",
                "\t\tDuel.Remove(tc,POS_FACEUP,REASON_COST)",
                "\t\te:SetProperty(te:GetProperty())",
                "\t\tlocal tg=te:GetTarget()",
                "\t\tif tg then tg(e,tp,ceg,cep,cev,cre,cr,crp,1) end",
                "\t\tte:SetLabelObject(e:GetLabelObject())",
                "\t\te:SetLabelObject(te)",
                "\t\tDuel.ClearOperationInfo(0)",
                "\tend",
                "\tlocal c=e:GetHandler()",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetCode(EFFECT_DISABLE)",
                "\te1:SetTargetRange(LOCATION_ONFIELD,0)",
                "\te1:SetTarget(s.vd_disable)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\te1:SetLabel(c:GetFieldID())",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tc:RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,0,1,c:GetFieldID())",
                "\tDuel.RegisterFlagEffect(tp,id,RESET_PHASE+PHASE_END,0,1)",
                "end",
                "function s.vd_op(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal te=e:GetLabelObject()",
                "\tif not te then return end",
                "\te:SetLabelObject(te:GetLabelObject())",
                "\tlocal op=te:GetOperation()",
                "\tif op then op(e,tp,eg,ep,ev,re,r,rp) end",
                "end",
                "function s.vd_thcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():IsReason(REASON_EFFECT)",
                "end",
                "function s.vd_thcon2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn c:IsReason(REASON_COST) and re:IsHasType(0x7f0)",
                "end",
                "function s.vd_thfilter(c)",
                "\treturn aux.IsCodeListed(c,0x1f4) and c:IsAbleToHand() and not c:IsCode(id)",
                "end",
                "function s.vd_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\tif e:GetLabel()~=100 then return false end",
                "\t\te:SetLabel(0)",
                "\t\treturn Duel.IsExistingMatchingCard(s.vd_thfilter,tp,LOCATION_DECK+LOCATION_REMOVED,0,1,e:GetHandler())",
                "\tend",
                "\tlocal c=e:GetHandler()",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetCode(EFFECT_DISABLE)",
                "\te1:SetTargetRange(LOCATION_ONFIELD,0)",
                "\te1:SetTarget(s.vd_disable)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\te1:SetLabel(c:GetFieldID())",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tc:RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END,0,1,c:GetFieldID())",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,0)",
                "end",
                "function s.vd_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=nil",
                "\tif Duel.GetFlagEffect(tp,id+2)==0 and Duel.GetFlagEffect(tp,id+3)==0 then",
                "\t\tg=Duel.SelectMatchingCard(tp,s.vd_thfilter,tp,LOCATION_DECK+LOCATION_REMOVED,0,1,1,nil)",
                "\telseif Duel.GetFlagEffect(tp,id+2)>0 then",
                "\t\tg=Duel.SelectMatchingCard(tp,s.vd_thfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\telseif Duel.GetFlagEffect(tp,id+3)>0 then",
                "\t\tg=Duel.SelectMatchingCard(tp,s.vd_thfilter,tp,LOCATION_REMOVED,0,1,1,nil)",
                "\tend",
                "\tlocal tc=g:GetFirst()",
                "\tDuel.SendtoHand(tc,nil,REASON_EFFECT)",
                "\tDuel.ConfirmCards(1-tp,tc)",
                "\tif tc:IsLocation(LOCATION_DECK) then",
                "\t\tDuel.RegisterFlagEffect(tp,id+2,RESET_PHASE+PHASE_END,0,1)",
                "\telse",
                "\t\tDuel.RegisterFlagEffect(tp,id+3,RESET_PHASE+PHASE_END,0,1)",
                "\tend",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _lorva = (kind not in ("spell", "trap")
                  and "双方的主要阶段以及结束阶段" in (query or "")
                  and "作为对象的卡当作装备魔法给这张卡装备" in (query or "")
                  and "那只超量怪兽当作装备魔法给这只怪兽装备" in (query or ""))
        if _lorva:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_EQUIP)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.lv_spcon)")
            head.append("\te1:SetTarget(s.lv_sptg)")
            head.append("\te1:SetOperation(s.lv_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOGRAVE+CATEGORY_EQUIP+CATEGORY_TODECK)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetCode(EVENT_CHAINING)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetCondition(s.lv_rmcon)")
            head.append("\te2:SetCost(s.lv_rmcost)")
            head.append("\te2:SetTarget(s.lv_rmtg)")
            head.append("\te2:SetOperation(s.lv_rmop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te3:SetCode(EFFECT_UPDATE_ATTACK)")
            head.append("\te3:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append("\te3:SetRange(LOCATION_MZONE)")
            head.append("\te3:SetValue(s.lv_atkval)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.lv_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.IsPhase(PHASE_MAIN1) or Duel.IsPhase(PHASE_MAIN2) or Duel.IsPhase(PHASE_END)",
                "end",
                "function s.lv_spfilter(c,tp)",
                "\treturn (c:IsSetCard(0x71f) and c:IsType(TYPE_MONSTER) and c:GetControler()==tp) or c:IsType(TYPE_XYZ)",
                "end",
                "function s.lv_sptg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_GRAVE) and s.lv_spfilter(chkc,tp) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.lv_spfilter,tp,LOCATION_GRAVE,LOCATION_GRAVE,1,nil,tp)",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tlocal g=Duel.SelectTarget(tp,s.lv_spfilter,tp,LOCATION_GRAVE,LOCATION_GRAVE,1,1,nil,tp)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_EQUIP,g,1,tp,LOCATION_GRAVE)",
                "end",
                "function s.lv_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc and tc:IsRelateToEffect(e) and Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)>0 then",
                "\t\tif not Duel.Equip(tp,tc,c) then return end",
                "\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_EQUIP_LIMIT)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\te1:SetValue(s.lv_eqlimit)",
                "\t\ttc:RegisterEffect(e1)",
                "\tend",
                "end",
                "function s.lv_eqlimit(e,c)",
                "\treturn e:GetOwner()==c and not c:IsDisabled()",
                "end",
                "function s.lv_cfilter(c)",
                "\treturn bit.band(c:GetOriginalType(),TYPE_MONSTER)~=0",
                "end",
                "function s.lv_rmcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn re:GetHandler():IsType(TYPE_XYZ)",
                "\t\tand e:GetHandler():GetEquipGroup():IsExists(s.lv_cfilter,1,nil)",
                "end",
                "function s.lv_rmcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\treturn e:GetHandler():GetEquipGroup():IsExists(s.lv_cfilter,1,nil)",
                "\tend",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=e:GetHandler():GetEquipGroup():Filter(s.lv_cfilter,nil)",
                "\tlocal tc=g:Select(tp,1,1,nil):GetFirst()",
                "\tDuel.SendtoGrave(tc,REASON_COST)",
                "\te:SetLabelObject(tc)",
                "end",
                "function s.lv_rmtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal tc=re:GetHandler()",
                "\tif chk==0 then",
                "\t\treturn tc:IsType(TYPE_XYZ) and #tc:GetOverlayGroup()>0",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,tc:GetOverlayGroup(),#tc:GetOverlayGroup(),0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_EQUIP,tc,1,0,0)",
                "end",
                "function s.lv_rmop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=re:GetHandler()",
                "\tlocal og=tc:GetOverlayGroup()",
                "\tif #og>0 and Duel.SendtoDeck(og,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)>0 then",
                "\t\tlocal c=e:GetHandler()",
                "\t\tif tc and c:IsFaceup() then",
                "\t\t\tif not Duel.Equip(tp,tc,c) then return end",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_EQUIP_LIMIT)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\te1:SetValue(s.lv_eqlimit)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\tend",
                "\tend",
                "end",
                "function s.lv_atkfilter(c)",
                "\treturn bit.band(c:GetOriginalType(),TYPE_XYZ)~=0",
                "end",
                "function s.lv_atkval(e,c)",
                "\tlocal g=c:GetEquipGroup():Filter(s.lv_atkfilter,nil)",
                "\tlocal sum=0",
                "\tfor tc in aux.Next(g) do",
                "\t\tsum=sum+tc:GetOriginalRank()",
                "\tend",
                "\treturn sum*100",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _tori_huoni = (kind in ("spell", "trap")
                       and "从卡组·墓地把自己场上不存在的1只6星「弈姬」怪兽特殊召唤" in (query or "")
                       and "那只怪兽的位置向那个相邻的怪兽区域移动" in (query or "")
                       and "位置交换" in (query or ""))
        if _tori_huoni:
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.th_sptg)")
            head.append("\te1:SetOperation(s.th_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CARD_TARGET+EFFECT_FLAG_DELAY)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetCondition(s.th_mvcon)")
            head.append("\te2:SetTarget(s.th_mvtg)")
            head.append("\te2:SetOperation(s.th_mvop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=e2:Clone()")
            head.append("\te3:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.th_tgfilter(c)",
                "\treturn c:IsFaceup() and c:IsCode(54520035,54520030)",
                "end",
                "function s.th_spfilter(c,e,tp,codes)",
                "\tif not (c:IsSetCard(0x9f6) and c:IsLevel(6) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)) then return false end",
                "\tfor _,code in ipairs(codes) do",
                "\t\tif c:IsCode(code) then return false end",
                "\tend",
                "\treturn true",
                "end",
                "function s.th_sptg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and s.th_tgfilter(chkc) end",
                "\tif chk==0 then",
                "\t\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return false end",
                "\t\tlocal g=Duel.GetMatchingGroup(aux.AND(Card.IsFaceup,Card.IsSetCard),tp,LOCATION_MZONE,0,nil,0x9f6)",
                "\t\tlocal codes={}",
                "\t\tfor tc in aux.Next(g) do table.insert(codes,tc:GetCode()) end",
                "\t\treturn Duel.IsExistingTarget(s.th_tgfilter,tp,LOCATION_MZONE,0,1,nil)",
                "\t\t\tand Duel.IsExistingMatchingCard(s.th_spfilter,tp,LOCATION_DECK+LOCATION_GRAVE,0,1,nil,e,tp,codes)",
                "\tend",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_FACEUP)",
                "\tDuel.SelectTarget(tp,s.th_tgfilter,tp,LOCATION_MZONE,0,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_DECK+LOCATION_GRAVE)",
                "end",
                "function s.th_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tlocal g=Duel.GetMatchingGroup(aux.AND(Card.IsFaceup,Card.IsSetCard),tp,LOCATION_MZONE,0,nil,0x9f6)",
                "\tlocal codes={}",
                "\tfor tc in aux.Next(g) do table.insert(codes,tc:GetCode()) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal sg=Duel.SelectMatchingCard(tp,s.th_spfilter,tp,LOCATION_DECK+LOCATION_GRAVE,0,1,1,nil,e,tp,codes)",
                "\tif #sg>0 then",
                "\t\tDuel.SpecialSummon(sg,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.th_mvcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(Card.IsControler,1,nil,1-tp)",
                "end",
                "function s.th_mvfilter(c)",
                "\treturn c:IsFaceup() and c:IsSetCard(0x9f6)",
                "end",
                "function s.th_seqfilter(c,seq)",
                "\treturn c:GetSequence()==seq",
                "end",
                "function s.th_canmove(c,tp)",
                "\tlocal seq=c:GetSequence()",
                "\tif seq>4 then return false end",
                "\treturn (seq>0 and Duel.CheckLocation(tp,LOCATION_MZONE,seq-1))",
                "\t\tor (seq<4 and Duel.CheckLocation(tp,LOCATION_MZONE,seq+1))",
                "end",
                "function s.th_canswap(c,tp)",
                "\tlocal seq=c:GetSequence()",
                "\tif seq>4 then return false end",
                "\tlocal g=Duel.GetMatchingGroup(nil,tp,LOCATION_MZONE,0,nil)",
                "\treturn (seq>0 and g:IsExists(s.th_seqfilter,1,c,seq-1))",
                "\t\tor (seq<4 and g:IsExists(s.th_seqfilter,1,c,seq+1))",
                "end",
                "function s.th_existfilter(c,tp)",
                "\treturn s.th_mvfilter(c) and (s.th_canmove(c,tp) or s.th_canswap(c,tp))",
                "end",
                "function s.th_mvtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and s.th_existfilter(chkc,tp) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.th_existfilter,tp,LOCATION_MZONE,0,1,nil,tp) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_FACEUP)",
                "\tDuel.SelectTarget(tp,s.th_existfilter,tp,LOCATION_MZONE,0,1,1,nil,tp)",
                "end",
                "function s.th_mvop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif not (tc and tc:IsRelateToEffect(e)) then return end",
                "\tlocal b1=s.th_canmove(tc,tp)",
                "\tlocal b2=s.th_canswap(tc,tp)",
                "\tif not b1 and not b2 then return end",
                "\tlocal opt=0",
                "\tif b1 and b2 then",
                "\t\topt=Duel.SelectOption(tp,aux.Stringid(id,2),aux.Stringid(id,3))",
                "\telseif b1 then",
                "\t\topt=0",
                "\telse",
                "\t\topt=1",
                "\tend",
                "\tlocal seq=tc:GetSequence()",
                "\tif opt==0 then",
                "\t\tlocal flag=0",
                "\t\tif seq>0 and Duel.CheckLocation(tp,LOCATION_MZONE,seq-1) then flag=bit.replace(flag,0x1,seq-1) end",
                "\t\tif seq<4 and Duel.CheckLocation(tp,LOCATION_MZONE,seq+1) then flag=bit.replace(flag,0x1,seq+1) end",
                "\t\tflag=bit.bxor(flag,0xff)",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOZONE)",
                "\t\tlocal s=Duel.SelectDisableField(tp,1,LOCATION_MZONE,0,flag)",
                "\t\tlocal nseq=0",
                "\t\tif s==1 then nseq=0",
                "\t\telseif s==2 then nseq=1",
                "\t\telseif s==4 then nseq=2",
                "\t\telseif s==8 then nseq=3",
                "\t\telse nseq=4 end",
                "\t\tDuel.MoveSequence(tc,nseq)",
                "\telse",
                "\t\tlocal g=Group.CreateGroup()",
                "\t\tif seq>0 then",
                "\t\t\tlocal sc=Duel.GetMatchingGroup(s.th_seqfilter,tp,LOCATION_MZONE,0,tc,seq-1):GetFirst()",
                "\t\t\tif sc then g:AddCard(sc) end",
                "\t\tend",
                "\t\tif seq<4 then",
                "\t\t\tlocal sc=Duel.GetMatchingGroup(s.th_seqfilter,tp,LOCATION_MZONE,0,tc,seq+1):GetFirst()",
                "\t\t\tif sc then g:AddCard(sc) end",
                "\t\tend",
                "\t\tif g:GetCount()==0 then return end",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_OPERATECARD)",
                "\t\tlocal sc=g:Select(tp,1,1,nil):GetFirst()",
                "\t\tif sc then",
                "\t\t\tDuel.SwapSequence(tc,sc)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _dream_drown = (kind in ("spell", "trap")
                        and "自己没有除外状态的卡的情况下" in (query or "")
                        and ("此卡也可以从手牌发动" in (query or "") or "此卡也可从手牌发动" in (query or ""))
                        and "对手场上1张卡效果无效并里侧除外" in (query or ""))
        if _dream_drown:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_DISABLE+CATEGORY_REMOVE)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_END_PHASE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.dd_cost)")
            head.append("\te1:SetTarget(s.dd_target)")
            head.append("\te1:SetOperation(s.dd_activate)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te2:SetCode(EFFECT_TRAP_ACT_IN_HAND)")
            head.append("\te2:SetCondition(s.dd_handcon)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.dd_handcon(e)",
                "\treturn Duel.GetFieldGroupCount(e:GetHandlerPlayer(),LOCATION_REMOVED,0)==0",
                "end",
                "function s.dd_cost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal g=Duel.GetDecktopGroup(tp,3)",
                "\tlocal b1=g:FilterCount(Card.IsAbleToRemoveAsCost,nil,POS_FACEDOWN)==3",
                "\tlocal b2=Duel.IsExistingMatchingCard(Card.IsAbleToRemoveAsCost,tp,LOCATION_EXTRA,0,1,nil,POS_FACEDOWN)",
                "\tif chk==0 then return b1 or b2 end",
                "\tlocal op=aux.SelectFromOptions(tp,",
                "\t\t{b1,aux.Stringid(id,2),1},",
                "\t\t{b2,aux.Stringid(id,3),2})",
                "\tif op==1 then",
                "\t\tDuel.DisableShuffleCheck()",
                "\t\tDuel.Remove(g,POS_FACEDOWN,REASON_COST)",
                "\telse",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\t\tlocal eg=Duel.SelectMatchingCard(tp,Card.IsAbleToRemoveAsCost,tp,LOCATION_EXTRA,0,1,1,nil,POS_FACEDOWN)",
                "\t\tDuel.Remove(eg,POS_FACEDOWN,REASON_COST)",
                "\tend",
                "end",
                "function s.dd_rmfilter(c,tp)",
                "\treturn c:IsAbleToRemove(tp,POS_FACEDOWN)",
                "end",
                "function s.dd_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.dd_rmfilter,tp,0,LOCATION_ONFIELD,1,nil,tp) end",
                "\tDuel.Hint(HINT_OPSELECTED,1-tp,e:GetDescription())",
                "\tDuel.SetOperationInfo(0,CATEGORY_DISABLE,nil,1,1-tp,LOCATION_ONFIELD)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,nil,1,1-tp,LOCATION_ONFIELD)",
                "end",
                "function s.dd_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal g=Duel.GetMatchingGroup(s.dd_rmfilter,tp,0,LOCATION_ONFIELD,nil,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\t\tlocal sg=g:Select(tp,1,1,nil)",
                "\t\tDuel.HintSelection(sg)",
                "\t\tlocal tc=sg:GetFirst()",
                "\t\tif tc:IsFaceup() and tc:IsCanBeDisabledByEffect(e) then",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_DISABLE)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\t\tlocal e2=Effect.CreateEffect(c)",
                "\t\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te2:SetCode(EFFECT_DISABLE_EFFECT)",
                "\t\t\te2:SetValue(RESET_TURN_SET)",
                "\t\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e2)",
                "\t\t\tif tc:IsType(TYPE_TRAPMONSTER) then",
                "\t\t\t\tlocal e3=Effect.CreateEffect(c)",
                "\t\t\t\te3:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\t\te3:SetCode(EFFECT_DISABLE_TRAPMONSTER)",
                "\t\t\t\te3:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\t\ttc:RegisterEffect(e3)",
                "\t\t\tend",
                "\t\t\tDuel.AdjustInstantly()",
                "\t\t\tDuel.NegateRelatedChain(tc,RESET_TURN_SET)",
                "\t\tend",
                "\t\tDuel.Remove(sg,POS_FACEDOWN,REASON_EFFECT)",
                "\tend",
                "\tif c:IsStatus(STATUS_ACT_FROM_HAND) then",
                "\t\tlocal e4=Effect.CreateEffect(c)",
                "\t\te4:SetType(EFFECT_TYPE_FIELD)",
                "\t\te4:SetProperty(EFFECT_FLAG_SET_AVAILABLE+EFFECT_FLAG_IGNORE_RANGE+EFFECT_FLAG_IGNORE_IMMUNE)",
                "\t\te4:SetCode(EFFECT_TO_GRAVE_REDIRECT)",
                "\t\te4:SetTargetRange(0xff,0xff)",
                "\t\te4:SetTarget(s.dd_rmtg)",
                "\t\te4:SetValue(LOCATION_REMOVED)",
                "\t\te4:SetReset(RESET_PHASE+PHASE_END)",
                "\t\tDuel.RegisterEffect(e4,tp)",
                "\tend",
                "end",
                "function s.dd_rmtg(e,c)",
                "\treturn c:GetOwner()==e:GetHandlerPlayer()",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _nimumu_quan = (kind in ("spell", "trap")
                        and "从额外卡组把2张里侧表示的卡里侧表示除外才能发动" in (query or "")
                        and "在自己场上盖放" in (query or "")
                        and "效果无效并里侧表示除外" in (query or ""))
        if _nimumu_quan:
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append(f"\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.nm_cost1)")
            head.append("\te1:SetTarget(s.nm_settg1)")
            head.append("\te1:SetOperation(s.nm_setop1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetCategory(CATEGORY_REMOVE+CATEGORY_DISABLE)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetCode(EVENT_CHAINING)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetCountLimit(1)")
            head.append("\te2:SetCondition(s.nm_repcon)")
            head.append("\te2:SetCost(s.nm_cost2)")
            head.append("\te2:SetTarget(s.nm_xxtg1)")
            head.append("\te2:SetOperation(s.nm_xxop1)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.nm_rmfilter(c)",
                "\treturn c:IsFacedown() and c:IsAbleToRemoveAsCost(POS_FACEDOWN)",
                "end",
                "function s.nm_cost1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal check=Duel.GetCustomActivityCount(id,tp,ACTIVITY_SPSUMMON)==0",
                "\tlocal g=Duel.GetMatchingGroup(s.nm_rmfilter,tp,LOCATION_EXTRA,0,nil)",
                "\tif chk==0 then return #g>=2 and check end",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET+EFFECT_FLAG_OATH)",
                "\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetTarget(s.nm_splimit)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal rg=g:Select(tp,2,2,nil)",
                "\tDuel.Remove(rg,POS_FACEDOWN,REASON_COST)",
                "end",
                "function s.nm_splimit(e,c)",
                "\treturn c:IsLocation(LOCATION_EXTRA) and not c:IsType(TYPE_PENDULUM)",
                "end",
                "function s.nm_setfilter(c)",
                "\treturn c:IsSetCard(0x191) and c:IsSSetable()",
                "\t\tand c:IsType(TYPE_SPELL+TYPE_TRAP) and not c:IsCode(id)",
                "end",
                "function s.nm_settg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.nm_setfilter,tp,LOCATION_DECK,0,1,nil) end",
                "end",
                "function s.nm_setop1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ft=Duel.GetLocationCount(tp,LOCATION_SZONE)",
                "\tif ft<=0 then return end",
                "\tif ft>=4 then ft=2 end",
                "\tlocal g=Duel.GetMatchingGroup(s.nm_setfilter,tp,LOCATION_DECK,0,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SET)",
                "\t\tlocal sg=g:SelectSubGroup(tp,aux.dncheck,false,1,ft)",
                "\t\tif sg:GetCount()>0 then",
                "\t\t\tDuel.SSet(tp,sg)",
                "\t\tend",
                "\tend",
                "end",
                "function s.nm_cost2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal g=Duel.GetMatchingGroup(s.nm_rmfilter,tp,LOCATION_EXTRA,0,nil)",
                "\tif chk==0 then return #g>0 end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal rg=g:Select(tp,1,1,nil)",
                "\tDuel.Remove(rg,POS_FACEDOWN,REASON_COST)",
                "end",
                "function s.nm_repcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn ep==1-tp and re:GetHandler():IsOnField() and re:GetHandler():IsRelateToEffect(re) and re:IsActiveType(TYPE_MONSTER)",
                "\t\tand Duel.IsExistingMatchingCard(aux.AND(Card.IsFaceup,Card.IsCode),tp,LOCATION_EXTRA,0,1,nil,70155677)",
                "end",
                "function s.nm_atkfilter(c)",
                "\treturn c:IsFaceup() and c:GetAttack()>0",
                "end",
                "function s.nm_xxtg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.nm_atkfilter,tp,0,LOCATION_MZONE,1,nil) end",
                "end",
                "function s.nm_xxop1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tfor i=1,6 do",
                "\t\tlocal g=Duel.GetMatchingGroup(s.nm_atkfilter,tp,0,LOCATION_MZONE,nil)",
                "\t\tif g:GetCount()>0 then",
                "\t\t\tlocal tc=g:RandomSelect(tp,1):GetFirst()",
                "\t\t\tlocal pratk=tc:GetAttack()",
                "\t\t\tlocal e2=Effect.CreateEffect(c)",
                "\t\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te2:SetCode(EFFECT_UPDATE_ATTACK)",
                "\t\t\te2:SetRange(LOCATION_MZONE)",
                "\t\t\te2:SetValue(-300)",
                "\t\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e2)",
                "\t\t\tif pratk~=0 and tc:GetAttack()==0 then",
                "\t\t\t\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                "\t\t\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\t\te2:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\t\t\te2:SetCode(EFFECT_DISABLE)",
                "\t\t\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\t\t\t\ttc:RegisterEffect(e2)",
                "\t\t\t\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                "\t\t\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\t\te2:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\t\t\te2:SetCode(EFFECT_DISABLE_EFFECT)",
                "\t\t\t\te2:SetValue(RESET_TURN_SET)",
                "\t\t\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\t\t\t\ttc:RegisterEffect(e2)",
                "\t\t\t\tDuel.AdjustInstantly()",
                "\t\t\t\tDuel.NegateRelatedChain(tc,RESET_TURN_SET)",
                "\t\t\t\tDuel.Remove(tc,POS_FACEDOWN,REASON_EFFECT)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _sanyu_kaveh = (kind not in ("spell", "trap")
                        and "持有这张卡作为素材中的超量怪兽得到效果" in (query or "")
                        and "从墓地把1只「须弥」怪兽在自己场上特殊召唤" in (query or "")
                        and "把这张卡的超量素材的以下数量取除，那个效果发动" in (query or ""))
        if _sanyu_kaveh:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te1:SetProperty(EFFECT_FLAG_DELAY+EFFECT_FLAG_DAMAGE_STEP)")
            head.append("\te1:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te1:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append("\te1:SetTarget(s.sk_tg1)")
            head.append("\te1:SetOperation(s.sk_op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e11=e1:Clone()")
            head.append("\te11:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e11)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te2:SetType(EFFECT_TYPE_XMATERIAL+EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetCountLimit(1,id-10000000)")
            head.append("\te2:SetCost(s.sk_cost2)")
            head.append("\te2:SetTarget(s.sk_tg2)")
            head.append("\te2:SetOperation(s.sk_op2)")
            head.append("\te2:SetLabel(2)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=e2:Clone()")
            head.append("\te3:SetDescription(aux.Stringid(id,2))")
            head.append("\te3:SetLabel(3)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=e3:Clone()")
            head.append("\te4:SetDescription(aux.Stringid(id,3))")
            head.append("\te4:SetTarget(s.sk_tg22)")
            head.append("\te4:SetOperation(s.sk_op22)")
            head.append("\te4:SetLabel(4)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.sk_ter1(c,e,tp)",
                "\treturn c:IsSetCard(0x3541) and c:IsType(TYPE_MONSTER) and c:IsCanBeSpecialSummoned(e,0,tp,true,false)",
                "end",
                "function s.sk_ter11(c)",
                "\treturn c:IsType(TYPE_MONSTER+TYPE_SPELL+TYPE_TRAP) and c:IsAbleToGrave()",
                "end",
                "function s.sk_ter111(c)",
                "\treturn c:IsSetCard(0x3541) and c:IsType(TYPE_SPELL) and c:IsSetCard(0x95)",
                "end",
                "function s.sk_tg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.sk_ter1,tp,LOCATION_GRAVE,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_GRAVE)",
                "end",
                "function s.sk_op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.sk_ter1,tp,LOCATION_GRAVE,0,1,1,nil,e,tp)",
                "\tlocal tc=g:GetFirst()",
                "\tif Duel.SpecialSummonStep(tc,0,tp,tp,true,false,POS_FACEUP)~=0",
                "\t\tand Duel.IsExistingMatchingCard(s.sk_ter11,tp,LOCATION_HAND,0,1,nil)",
                "\t\tand Duel.IsExistingMatchingCard(s.sk_ter111,tp,LOCATION_DECK,0,1,nil)",
                "\t\tand Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tDuel.BreakEffect()",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\t\tlocal g2=Duel.SelectMatchingCard(tp,s.sk_ter11,tp,LOCATION_HAND,0,1,1,nil)",
                "\t\tif g2:GetCount()>0 then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tif Duel.SendtoGrave(g2,REASON_EFFECT)~=0 then",
                "\t\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\t\t\tlocal tg=Duel.SelectMatchingCard(tp,s.sk_ter111,tp,LOCATION_DECK,0,1,1,nil)",
                "\t\t\t\tDuel.SendtoHand(tg,nil,REASON_EFFECT)",
                "\t\t\t\tDuel.ConfirmCards(1-tp,tg)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "\tDuel.SpecialSummonComplete()",
                "end",
                "function s.sk_cost2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal ct=e:GetLabel()",
                "\tif chk==0 then return e:GetHandler():CheckRemoveOverlayCard(tp,ct,REASON_COST) end",
                "\tDuel.Hint(HINT_OPSELECTED,1-tp,e:GetDescription())",
                "\te:GetHandler():RemoveOverlayCard(tp,ct,ct,REASON_COST)",
                "end",
                "function s.sk_ter2(c,ct)",
                "\tif not c:IsAbleToHand() then return false end",
                "\tif ct==2 then return c:IsSetCard(0x3541)",
                "\telseif ct==3 then return c:IsSetCard(0x3540)",
                "\telse return c:IsType(TYPE_MONSTER+TYPE_SPELL+TYPE_TRAP) end",
                "end",
                "function s.sk_tg2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.sk_ter2,tp,LOCATION_DECK,0,1,nil,e:GetLabel()) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.sk_op2(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.sk_ter2,tp,LOCATION_DECK,0,1,1,nil,e:GetLabel())",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
                "function s.sk_tg22(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(Card.IsAbleToRemove,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.sk_op22(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,Card.IsAbleToRemove,tp,LOCATION_DECK,0,1,1,nil)",
                "\tlocal tg=g:GetFirst()",
                "\tif tg==nil then return end",
                "\tDuel.Remove(tg,POS_FACEDOWN,REASON_EFFECT)",
                "\tif not e:IsHasType(EFFECT_TYPE_IGNITION) then return end",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\te1:SetRange(LOCATION_REMOVED)",
                "\te1:SetCode(EVENT_PHASE+PHASE_END)",
                "\te1:SetCountLimit(1)",
                "\te1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\te1:SetCondition(s.sk_thcon)",
                "\te1:SetOperation(s.sk_thop)",
                "\ttg:RegisterEffect(e1)",
                "end",
                "function s.sk_thcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetTurnPlayer()==tp",
                "end",
                "function s.sk_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.SendtoHand(e:GetHandler(),nil,REASON_EFFECT)",
                "end",
            ]
            idx += 4
            _skip_rest = True
            continue
        _hanxu_star = (kind not in ("spell", "trap")
                       and "把手卡1张「幻叙」卡送去墓地才能发动。从卡组把1只「幻叙」怪兽加入手卡" in (query or "")
                       and "那只怪兽的攻击力变成0，不能把表示形式变更，效果无效化" in (query or "")
                       and "从手卡·卡组把1只「幻叙·消逝的梦」无视召唤条件特殊召唤" in (query or ""))
        if _hanxu_star:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(10200113,0))")
            head.append("\te1:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_MZONE)")
            head.append("\te1:SetCountLimit(1,10200113)")
            head.append("\te1:SetCost(s.hx_cost1)")
            head.append("\te1:SetTarget(s.hx_tg1)")
            head.append("\te1:SetOperation(s.hx_op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(10200113,1))")
            head.append("\te2:SetCategory(CATEGORY_ATKCHANGE+CATEGORY_DISABLE)")
            head.append("\te2:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetCountLimit(1,10200114)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te2:SetTarget(s.hx_tg2)")
            head.append("\te2:SetOperation(s.hx_op2)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(10200113,2))")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetCode(EVENT_DESTROYED)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetCondition(s.hx_con3)")
            head.append("\te3:SetTarget(s.hx_tg3)")
            head.append("\te3:SetOperation(s.hx_op3)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.hx_filter1(c)",
                "\treturn c:IsSetCard(0x838) and c:IsDiscardable()",
                "end",
                "function s.hx_cost1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.hx_filter1,tp,LOCATION_HAND,0,1,e:GetHandler()) end",
                "\tDuel.DiscardHand(tp,s.hx_filter1,1,1,REASON_COST+REASON_DISCARD,e:GetHandler())",
                "end",
                "function s.hx_filter11(c)",
                "\treturn c:IsSetCard(0x838) and c:IsType(TYPE_MONSTER) and c:IsAbleToHand()",
                "end",
                "function s.hx_filter111(c,e,tp)",
                "\treturn c:IsSetCard(0x838) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.hx_filter1111(c)",
                "\treturn c:IsFaceup() and c:IsSetCard(0x838) and c:IsType(TYPE_MONSTER)",
                "end",
                "function s.hx_con1(tp,handler)",
                "\treturn Duel.IsExistingMatchingCard(s.hx_filter1111,tp,LOCATION_MZONE,0,1,handler)",
                "end",
                "function s.hx_tg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.hx_filter11,tp,LOCATION_DECK,0,1,nil)",
                "\t\tor (s.hx_con1(tp,e:GetHandler()) and Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.hx_filter111,tp,LOCATION_DECK,0,1,nil,e,tp)) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.hx_op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal b1=Duel.IsExistingMatchingCard(s.hx_filter11,tp,LOCATION_DECK,0,1,nil)",
                "\tlocal b2=s.hx_con1(tp,e:GetHandler()) and Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.hx_filter111,tp,LOCATION_DECK,0,1,nil,e,tp)",
                "\tif not b1 and not b2 then return end",
                "\tlocal op=0",
                "\tif b1 and b2 then",
                "\t\top=Duel.SelectOption(tp,aux.Stringid(10200113,3),aux.Stringid(10200113,4))",
                "\telseif b1 then",
                "\t\top=0",
                "\telse",
                "\t\top=1",
                "\tend",
                "\tif op==0 then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,s.hx_filter11,tp,LOCATION_DECK,0,1,1,nil)",
                "\t\tif g:GetCount()>0 then",
                "\t\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\t\tDuel.ConfirmCards(1-tp,g)",
                "\t\tend",
                "\telse",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,s.hx_filter111,tp,LOCATION_DECK,0,1,1,nil,e,tp)",
                "\t\tif g:GetCount()>0 then",
                "\t\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)",
                "\t\tend",
                "\tend",
                "end",
                "function s.hx_filter2(c)",
                "\treturn c:IsFaceup() and c:IsType(TYPE_MONSTER)",
                "end",
                "function s.hx_tg2(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(1-tp) and s.hx_filter2(chkc) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.hx_filter2,tp,0,LOCATION_MZONE,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tDuel.SelectTarget(tp,s.hx_filter2,tp,0,LOCATION_MZONE,1,1,nil)",
                "end",
                "function s.hx_op2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc and tc:IsFaceup() and tc:IsRelateToEffect(e) then",
                "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_SET_ATTACK_FINAL)",
                "\t\te1:SetValue(0)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e1)",
                "\t\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te2:SetCode(EFFECT_CANNOT_CHANGE_POSITION)",
                "\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e2)",
                "\t\tlocal e3=Effect.CreateEffect(e:GetHandler())",
                "\t\te3:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te3:SetCode(EFFECT_DISABLE)",
                "\t\te3:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e3)",
                "\t\tlocal e4=Effect.CreateEffect(e:GetHandler())",
                "\t\te4:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te4:SetCode(EFFECT_DISABLE_EFFECT)",
                "\t\te4:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e4)",
                "\tend",
                "end",
                "function s.hx_con3(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():IsReason(REASON_EFFECT) and rp==1-tp",
                "end",
                "function s.hx_filter3(c,e,tp)",
                "\treturn c:IsCode(10200115) and c:IsCanBeSpecialSummoned(e,0,tp,true,false)",
                "end",
                "function s.hx_tg3(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.hx_filter3,tp,LOCATION_HAND+LOCATION_DECK,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_HAND+LOCATION_DECK)",
                "end",
                "function s.hx_op3(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.hx_filter3,tp,LOCATION_HAND+LOCATION_DECK,0,1,1,nil,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SpecialSummon(g,0,tp,tp,true,false,POS_FACEUP)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _exoskeleton = (kind not in ("spell", "trap")
                        and "把这张卡从手卡送去墓地才能发动" in (query or "")
                        and "每次对方把怪兽特殊召唤，自己从手卡·卡组·墓地把1只「外骨骼虫」特殊召唤" in (query or "")
                        and "攻击力900以上的这张卡被战斗·效果破坏的场合，可以作为代替把这张卡的攻击力变成下降900的数值" in (query or ""))
        if _exoskeleton:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.eb_cost)")
            head.append("\te1:SetTarget(s.eb_target)")
            head.append("\te1:SetOperation(s.eb_operation)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_CONTINUOUS)")
            head.append("\te2:SetCode(EFFECT_DESTROY_REPLACE)")
            head.append("\te2:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetTarget(s.eb_reptg)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.eb_cost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsAbleToGraveAsCost() end",
                "\tDuel.SendtoGrave(e:GetHandler(),REASON_COST)",
                "end",
                "function s.eb_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "end",
                "function s.eb_operation(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal e1=Effect.CreateEffect(c)",
                "\te1:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)",
                "\te1:SetProperty(EFFECT_FLAG_DELAY)",
                "\te1:SetCode(EVENT_SPSUMMON_SUCCESS)",
                "\te1:SetCondition(s.eb_spcon1)",
                "\te1:SetOperation(s.eb_spop1)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "\tlocal e2=Effect.CreateEffect(c)",
                "\te2:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)",
                "\te2:SetCode(EVENT_SPSUMMON_SUCCESS)",
                "\te2:SetCondition(s.eb_spcon2)",
                "\te2:SetOperation(s.eb_spop2)",
                "\te2:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e2,tp)",
                "\tlocal e3=Effect.CreateEffect(c)",
                "\te3:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)",
                "\te3:SetCode(EVENT_CHAIN_SOLVED)",
                "\te3:SetCondition(s.eb_spcon3)",
                "\te3:SetOperation(s.eb_spop3)",
                "\te3:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e3,tp)",
                "end",
                "function s.eb_oppfilter(c,tp)",
                "\treturn c:IsSummonPlayer(1-tp)",
                "end",
                "function s.eb_spcon1(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(s.eb_oppfilter,1,nil,tp) and not Duel.IsChainSolving()",
                "end",
                "function s.eb_spop1(e,tp,eg,ep,ev,re,r,rp)",
                "\ts.eb_spfunc(e,tp)",
                "end",
                "function s.eb_spcon2(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(s.eb_oppfilter,1,nil,tp) and Duel.IsChainSolving()",
                "end",
                "function s.eb_spop2(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.RegisterFlagEffect(tp,id,RESET_CHAIN,0,1)",
                "end",
                "function s.eb_spcon3(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetFlagEffect(tp,id)>0",
                "end",
                "function s.eb_spop3(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal n=Duel.GetFlagEffect(tp,id)",
                "\tDuel.ResetFlagEffect(tp,id)",
                "\tfor i=1,n do",
                "\t\ts.eb_spfunc(e,tp)",
                "\tend",
                "end",
                "function s.eb_spfunc(e,tp)",
                "\tlocal ft=Duel.GetLocationCount(tp,LOCATION_MZONE)",
                "\tif ft<=0 then return end",
                "\tlocal g=Duel.GetMatchingGroup(s.eb_spfilter,tp,LOCATION_HAND+LOCATION_DECK+LOCATION_GRAVE,0,nil,e,tp)",
                "\tif #g==0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal sg=g:Select(tp,1,1,nil)",
                "\tDuel.SpecialSummon(sg,0,tp,tp,false,false,POS_FACEUP)",
                "end",
                "function s.eb_spfilter(c,e,tp)",
                "\treturn c:IsCode(id) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.eb_reptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tlocal atk=c:GetAttack()",
                "\tif chk==0 then",
                "\t\treturn c:IsReason(REASON_BATTLE+REASON_EFFECT) and not c:IsReason(REASON_REPLACE)",
                "\t\t\tand atk>=900",
                "\tend",
                "\tif Duel.SelectEffectYesNo(tp,c,96) then",
                "\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_SET_ATTACK_FINAL)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_DISABLE)",
                "\t\te1:SetValue(atk-900)",
                "\t\tc:RegisterEffect(e1)",
                "\t\treturn true",
                "\telse",
                "\t\treturn false",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _auntie = (kind not in ("spell", "trap")
                   and "把自己场上2只表侧表示的暗属性怪兽送去墓地的场合才能从手卡·墓地特殊召唤" in (query or "")
                   and "对方在抽卡阶段以外从卡组把卡加入手卡的场合才能发动" in (query or "")
                   and "自己墓地·除外状态的恶魔族怪兽任意数量为对象才能发动" in (query or ""))
        if _auntie:
            head.append("\tc:EnableReviveLimit()")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te1:SetCode(EFFECT_SPSUMMON_CONDITION)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_SPSUMMON_PROC)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te2:SetRange(LOCATION_HAND+LOCATION_GRAVE)")
            head.append("\te2:SetCondition(s.ny_spcon)")
            head.append("\te2:SetTarget(s.ny_sptg)")
            head.append("\te2:SetOperation(s.ny_spop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te3:SetCode(EFFECT_CANNOT_REMOVE)")
            head.append("\te3:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append("\te3:SetRange(LOCATION_MZONE+LOCATION_GRAVE)")
            head.append("\te3:SetValue(1)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetDescription(aux.Stringid(10105662,1))")
            head.append("\te4:SetCategory(CATEGORY_TODECK+CATEGORY_RECOVER)")
            head.append("\te4:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te4:SetProperty(EFFECT_FLAG_CARD_TARGET+EFFECT_FLAG_DAMAGE_STEP)")
            head.append("\te4:SetCode(EVENT_DESTROYED)")
            head.append("\te4:SetTarget(s.ny_rettg)")
            head.append("\te4:SetOperation(s.ny_retop)")
            head.append("\tc:RegisterEffect(e4)")
            head.append("\tlocal e5=Effect.CreateEffect(c)")
            head.append("\te5:SetDescription(aux.Stringid(10105662,0))")
            head.append("\te5:SetCategory(CATEGORY_TOGRAVE)")
            head.append("\te5:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te5:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te5:SetCode(EVENT_TO_HAND)")
            head.append("\te5:SetRange(LOCATION_MZONE)")
            head.append("\te5:SetCountLimit(1)")
            head.append("\te5:SetCondition(s.ny_tgcon)")
            head.append("\te5:SetTarget(s.ny_tgtg)")
            head.append("\te5:SetOperation(s.ny_tgop)")
            head.append("\tc:RegisterEffect(e5)")
            funcs += [
                "function s.ny_spcfilter(c)",
                "\treturn c:IsFaceup() and c:IsAttribute(ATTRIBUTE_DARK) and c:IsAbleToGraveAsCost()",
                "end",
                "function s.ny_spcon(e,c)",
                "\tif c==nil then return true end",
                "\tlocal tp=c:GetControler()",
                "\tlocal sg=Duel.GetMatchingGroup(s.ny_spcfilter,tp,LOCATION_MZONE,0,nil)",
                "\treturn sg:CheckSubGroup(aux.mzctcheck,2,2,tp)",
                "end",
                "function s.ny_sptg(e,tp,eg,ep,ev,re,r,rp,chk,c)",
                "\tlocal sg=Duel.GetMatchingGroup(s.ny_spcfilter,tp,LOCATION_MZONE,0,nil)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=sg:SelectSubGroup(tp,aux.mzctcheck,true,2,2,tp)",
                "\tif g then",
                "\t\tg:KeepAlive()",
                "\t\te:SetLabelObject(g)",
                "\t\treturn true",
                "\telse return false end",
                "end",
                "function s.ny_spop(e,tp,eg,ep,ev,re,r,rp,c)",
                "\tlocal g=e:GetLabelObject()",
                "\tDuel.SendtoGrave(g,REASON_COST)",
                "\tg:DeleteGroup()",
                "end",
                "function s.ny_filter(c)",
                "\treturn c:IsRace(RACE_FIEND) and c:IsAbleToDeck()",
                "end",
                "function s.ny_rettg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_GRAVE) and chkc:IsControler(tp) and s.ny_filter(chkc) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.ny_filter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,e:GetHandler()) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TODECK)",
                "\tlocal g=Duel.SelectTarget(tp,s.ny_filter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,99,e:GetHandler())",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,g,g:GetCount(),0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_RECOVER,nil,0,tp,g:GetCount()*300)",
                "end",
                "function s.ny_retop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.GetChainInfo(0,CHAININFO_TARGET_CARDS):Filter(Card.IsRelateToEffect,nil,e)",
                "\tlocal ct=Duel.SendtoDeck(g,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "\tif ct>0 then",
                "\t\tDuel.Recover(tp,ct*300,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.ny_cfilter(c,tp)",
                "\treturn c:IsControler(tp) and c:IsPreviousLocation(LOCATION_DECK)",
                "end",
                "function s.ny_tgcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetCurrentPhase()~=PHASE_DRAW and eg:IsExists(s.ny_cfilter,1,nil,1-tp)",
                "end",
                "function s.ny_tgfilter(c)",
                "\treturn not c:IsPublic() or c:IsType(TYPE_MONSTER)",
                "end",
                "function s.ny_tgtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal g=Duel.GetFieldGroup(tp,0,LOCATION_EXTRA)",
                "\tif chk==0 then return g and g:IsExists(s.ny_tgfilter,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,4,1-tp,LOCATION_EXTRA)",
                "end",
                "function s.ny_tgop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.GetMatchingGroup(Card.IsType,1-tp,LOCATION_EXTRA,0,nil,TYPE_MONSTER)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.Hint(HINT_SELECTMSG,1-tp,HINTMSG_TOGRAVE)",
                "\t\tlocal sg=g:Select(1-tp,4,4,nil)",
                "\t\tDuel.HintSelection(sg)",
                "\t\tDuel.SendtoGrave(sg,REASON_RULE,1-tp)",
                "\tend",
                "end",
            ]
            idx += 4
            _skip_rest = True
            continue
        _calamity = (kind == "trap"
                     and "这个卡名的①②的效果1回合只能有1次使用其中任意1个" in (query or "")
                     and "从自己的手卡·场上·墓地把1张「未来·碎光」里侧除外才能发动" in (query or "")
                     and "这张卡被效果除外时发动" in (query or "")
                     and "这张卡回到卡组最下面" in (query or ""))
        if _calamity:
            head.append("\taux.AddCodeList(c,0x1f4,71710141)")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te0:SetCode(EFFECT_ADD_CODE)")
            head.append("\te0:SetProperty(EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te0:SetValue(71710141)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,1))")
            head.append("\te1:SetCategory(CATEGORY_REMOVE+CATEGORY_TODECK)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_CHAINING)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.cl_con)")
            head.append("\te1:SetCost(s.cl_rmcost)")
            head.append("\te1:SetTarget(s.cl_rmtg)")
            head.append("\te1:SetOperation(s.cl_rmop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,2))")
            head.append("\te2:SetCategory(CATEGORY_REMOVE)")
            head.append("\te2:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te2:SetCode(EVENT_REMOVE)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetCost(s.cl_rmcost)")
            head.append("\te2:SetTarget(s.cl_rmtg)")
            head.append("\te2:SetOperation(s.cl_rmop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_TODECK+CATEGORY_DRAW)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_F)")
            head.append("\te3:SetCode(EVENT_REMOVE)")
            head.append("\te3:SetCountLimit(1,id)")
            head.append("\te3:SetCondition(s.cl_setcon)")
            head.append("\te3:SetTarget(s.cl_settg)")
            head.append("\te3:SetOperation(s.cl_setop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.cl_con(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn rp==1-tp",
                "end",
                "function s.cl_costfilter(c)",
                "\treturn c:IsCode(71710141) and c:IsAbleToRemoveAsCost()",
                "end",
                "function s.cl_rmcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.cl_costfilter,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,0,1,e:GetHandler()) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.cl_costfilter,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,0,1,1,e:GetHandler())",
                "\tDuel.Remove(g,POS_FACEDOWN,REASON_COST)",
                "end",
                "function s.cl_rmtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(Card.IsAbleToRemove,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,1,e:GetHandler()) end",
                "\tlocal g=Duel.GetMatchingGroup(Card.IsAbleToRemove,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,e:GetHandler())",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,g,1,0,0)",
                "end",
                "function s.cl_rmop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal sg=Duel.SelectMatchingCard(tp,Card.IsAbleToRemove,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,1,1,e:GetHandler(),tp)",
                "\tDuel.SetTargetCard(sg)",
                "\tlocal tc=sg:GetFirst()",
                "\tlocal tgp=tc:GetOwner()",
                "\tif tc:IsRelateToEffect(e) and tc:IsCanBeDisabledByEffect(e) then",
                "\t\tlocal e1=Effect.CreateEffect(tc)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_DISABLE)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e1)",
                "\t\tlocal e2=Effect.CreateEffect(tc)",
                "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te2:SetCode(EFFECT_DISABLE_EFFECT)",
                "\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e2)",
                "\t\tDuel.AdjustInstantly()",
                "\t\tDuel.NegateRelatedChain(tc,nil)",
                "\t\tDuel.Remove(sg,POS_FACEDOWN,REASON_EFFECT)",
                "\t\tif tgp==tp then",
                "\t\t\tlocal g=Duel.GetMatchingGroup(Card.IsAbleToDeck,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE+LOCATION_REMOVED,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE+LOCATION_REMOVED,aux.ExceptThisCard(e))",
                "\t\t\tif aux.NecroValleyNegateCheck(g) then return end",
                "\t\t\tDuel.SendtoDeck(g,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
                "function s.cl_setcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn c:IsReason(REASON_EFFECT)",
                "end",
                "function s.cl_setfilter(c)",
                "\treturn (c:IsType(TYPE_SPELL) or c:IsType(TYPE_TRAP)) and (c:IsSetCard(0x1f5) or c:IsSetCard(0x1f6))",
                "end",
                "function s.cl_settg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return (Duel.IsExistingMatchingCard(s.cl_setfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) and Duel.GetLocationCount(tp,LOCATION_SZONE)>0) or Duel.IsPlayerCanDraw(tp,1) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,e:GetHandler(),1,tp,LOCATION_REMOVED)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DRAW,nil,0,tp,1)",
                "end",
                "function s.cl_setop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.SendtoDeck(e:GetHandler(),nil,SEQ_DECKBOTTOM,REASON_EFFECT)",
                "\tif (Duel.IsExistingMatchingCard(s.cl_setfilter,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) and Duel.GetLocationCount(tp,LOCATION_SZONE)>0) and (not Duel.IsPlayerCanDraw(tp,1) or Duel.SelectOption(tp,1153,1108)==0) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SET)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,aux.NecroValleyFilter(s.cl_setfilter),tp,LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil)",
                "\t\tlocal cg=g:Filter(Card.IsFacedown,nil)",
                "\t\tDuel.ConfirmCards(1-tp,cg)",
                "\t\tDuel.SSet(tp,g)",
                "\telse",
                "\t\tDuel.Draw(tp,1,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _future_grief = (kind not in ("spell", "trap")
                         and "这个卡名在规则上也当作「记忆」卡使用。这张卡不会被效果破坏" in (query or "")
                         and "③：这张卡仪式召唤的场合发动" in (query or "")
                         and "那只怪兽和自己的卡组·墓地的1只和那只怪兽属性不同的「记忆」怪兽除外" in (query or ""))
        if _future_grief:
            head.append("\taux.AddCodeList(c,0x1f4,0x1f4e,71710251)")
            head.append("\tc:EnableReviveLimit()")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te0:SetProperty(EFFECT_FLAG_SINGLE_RANGE+EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te0:SetCode(EFFECT_INDESTRUCTABLE_EFFECT)")
            head.append("\te0:SetRange(LOCATION_MZONE)")
            head.append("\te0:SetValue(1)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_REMOVE)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.fg_spcon)")
            head.append("\te1:SetCost(s.fg_spcost)")
            head.append("\te1:SetTarget(s.fg_sptg)")
            head.append("\te1:SetOperation(s.fg_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,0))")
            head.append("\te2:SetCategory(CATEGORY_POSITION+CATEGORY_REMOVE)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)")
            head.append("\te2:SetCost(s.fg_rmcost)")
            head.append("\te2:SetTarget(s.fg_rmtg)")
            head.append("\te2:SetOperation(s.fg_rmop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_F)")
            head.append("\te3:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetCondition(s.fg_ricon)")
            head.append("\te3:SetOperation(s.fg_riop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.fg_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetTurnPlayer()~=tp and (Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2)",
                "end",
                "function s.fg_spcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return not e:GetHandler():IsPublic() end",
                "end",
                "function s.fg_spfilter(c,e,tp)",
                "\treturn c:IsAttribute(ATTRIBUTE_DARK) and c:IsSetCard(0x1f4) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.fg_rmfilter(c,att)",
                "\treturn c:IsSetCard(0x1f4) and c:IsType(TYPE_MONSTER) and c:IsAbleToRemove() and not c:IsAttribute(att)",
                "end",
                "function s.fg_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(1-tp,LOCATION_MZONE)>0 and e:GetHandler():IsAbleToDeck() and Duel.IsExistingMatchingCard(s.fg_spfilter,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,nil,1,0,0)",
                "end",
                "function s.fg_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.SendtoDeck(e:GetHandler(),nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.fg_spfilter,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil,e,tp)",
                "\tlocal tc=g:GetFirst()",
                "\tif tc and Duel.SpecialSummon(g,0,tp,1-tp,false,false,POS_FACEUP)~=0 and Duel.IsExistingMatchingCard(s.fg_rmfilter,tp,LOCATION_DECK+LOCATION_GRAVE,0,1,nil,tc:GetAttribute()) and Duel.GetMatchingGroupCount(Card.IsAbleToRemove,tp,LOCATION_SZONE,LOCATION_SZONE,nil)>0 and Duel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\tDuel.BreakEffect()",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\t\tlocal rg=Duel.SelectMatchingCard(tp,s.fg_rmfilter,tp,LOCATION_DECK+LOCATION_GRAVE,0,1,1,nil,tc:GetAttribute())",
                "\t\tlocal rg2=Group.__add(rg,tc)",
                "\t\tDuel.Remove(rg2,POS_FACEUP,REASON_EFFECT)",
                "\t\tlocal rg3=Duel.GetMatchingGroup(Card.IsAbleToRemove,tp,LOCATION_SZONE,LOCATION_SZONE,nil)",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\t\tlocal rg4=rg3:Select(tp,1,1,nil)",
                "\t\tDuel.HintSelection(rg4)",
                "\t\tDuel.Remove(rg4,POS_FACEUP,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.fg_rmfilter2(c)",
                "\treturn c:IsFaceup() and c:IsAbleToRemove()",
                "end",
                "function s.fg_rmcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsCanTurnSet() end",
                "\tDuel.ChangePosition(e:GetHandler(),POS_FACEDOWN_DEFENSE,REASON_COST)",
                "end",
                "function s.fg_rmtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsOnField() and s.fg_rmfilter2(chkc,tp) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.fg_rmfilter2,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,e:GetHandler(),tp) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal g=Duel.SelectTarget(tp,s.fg_rmfilter2,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,1,e:GetHandler(),tp)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,g,1,0,0)",
                "end",
                "function s.fg_rmop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc:IsRelateToEffect(e) then",
                "\t\tDuel.Remove(tc,POS_FACEDOWN,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.fg_ricon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn e:GetHandler():IsSummonType(SUMMON_TYPE_RITUAL)",
                "end",
                "function s.fg_rmfilter3(c)",
                "\treturn aux.IsCodeListed(c,0x1f4) and c:IsType(TYPE_TRAP) and c:IsAbleToRemoveAsCost()",
                "end",
                "function s.fg_filter(c)",
                "\treturn c:IsFaceup() and c:IsCanTurnSet()",
                "end",
                "function s.fg_ritg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.fg_rmfilter3,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) or Duel.IsExistingMatchingCard(s.fg_filter,tp,LOCATION_MZONE,LOCATION_MZONE,1,e:GetHandler()) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_DAMAGE,nil,0,1-tp,3000)",
                "end",
                "function s.fg_riop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tp=e:GetHandler():GetOwner()",
                "\tif e:GetHandler():IsControler(tp) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,s.fg_rmfilter3,tp,LOCATION_DECK+LOCATION_GRAVE,0,1,1,nil,e,tp)",
                "\t\tDuel.Remove(g,POS_FACEUP,REASON_COST)",
                "\telseif e:GetHandler():IsControler(1-tp) then",
                "\t\tlocal g=Duel.GetMatchingGroup(s.fg_filter,tp,LOCATION_MZONE,LOCATION_MZONE,e:GetHandler())",
                "\t\tDuel.ChangePosition(g,POS_FACEDOWN_DEFENSE)",
                "\t\tDuel.Damage(1-tp,3000,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _swordsmith = (kind not in ("spell", "trap")
                       and "把手卡·场上的这张卡送去墓地才能发动。这个回合的结束阶段" in (query or "")
                       and "·光·2星·攻/守2000" in (query or "")
                       and "战斗阶段对方把效果发动时，把墓地的这张卡除外才能发动" in (query or ""))
        if _swordsmith:
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND+LOCATION_MZONE)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.sw_cost1)")
            head.append("\te1:SetTarget(s.sw_target1)")
            head.append("\te1:SetOperation(s.sw_operation1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te2:SetCountLimit(1,id+EFFECT_COUNT_CODE_DUEL)")
            head.append("\te2:SetTarget(s.sw_target2)")
            head.append("\te2:SetOperation(s.sw_operation2)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,2))")
            head.append("\te3:SetCategory(CATEGORY_NEGATE)")
            head.append("\te3:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te3:SetCode(EVENT_CHAINING)")
            head.append("\te3:SetRange(LOCATION_GRAVE)")
            head.append("\te3:SetCountLimit(1,id+1)")
            head.append("\te3:SetCondition(s.sw_condition3)")
            head.append("\te3:SetCost(aux.bfgcost)")
            head.append("\te3:SetTarget(s.sw_target3)")
            head.append("\te3:SetOperation(s.sw_operation3)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.sw_cost1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsAbleToGraveAsCost() end",
                "\tDuel.SendtoGrave(c,REASON_COST)",
                "end",
                "function s.sw_target1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.sw_operation1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\te1:SetCode(EVENT_PHASE+PHASE_END)",
                "\te1:SetCountLimit(1)",
                "\te1:SetOperation(s.sw_thop)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
                "function s.sw_thfilter(c)",
                "\treturn c:IsSetCard(0x9cc) and not c:IsCode(id) and c:IsAbleToHand()",
                "end",
                "function s.sw_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_CARD,0,id)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,aux.NecroValleyFilter(s.sw_thfilter),tp,LOCATION_DECK,0,1,1,nil)",
                "\tif #g>0 then",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
                "function s.sw_target2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,0)",
                "end",
                "function s.sw_operation2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif not Duel.IsExistingMatchingCard(s.sw_tkfilter,tp,LOCATION_MZONE,0,1,nil)",
                "\t\tand Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsPlayerCanSpecialSummonMonster(tp,86868604,0,TYPE_TOKEN+TYPE_MONSTER,2000,2000,2,RACE_WARRIOR,ATTRIBUTE_LIGHT,POS_FACEUP) then",
                "\t\tDuel.SpecialSummon(Duel.CreateToken(tp,86868604),0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "\tlocal g=Duel.GetMatchingGroup(s.sw_tkfilter,tp,LOCATION_MZONE,0,nil)",
                "\tfor tc in aux.Next(g) do",
                "\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_UPDATE_ATTACK)",
                "\t\te1:SetValue(3000)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                "\t\ttc:RegisterEffect(e1)",
                "\tend",
                "end",
                "function s.sw_condition3(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ph=Duel.GetCurrentPhase()",
                "\treturn ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE and ep==1-tp",
                "end",
                "function s.sw_target3(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsChainNegatable(ev) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_NEGATE,eg,1,0,0)",
                "end",
                "function s.sw_operation3(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.NegateActivation(ev) then",
                "\tend",
                "end",
                "function s.sw_tkfilter(c)",
                "\treturn c:IsCode(86868604) and c:IsFaceup()",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _snva = (kind not in ("spell", "trap")
                 and "自己战斗阶段以及对方主要阶段，把手卡·墓地的这张卡给对方出示才能发动" in (query or "")
                 and "这张卡在同1次的战斗阶段中在通常攻击外加上可以作出最多双方的场上·墓地·除外状态" in (query or ""))
        if _snva:
            head.append("\taux.AddCodeList(c,71791010)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_TOGRAVE+CATEGORY_DECKDES+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND+LOCATION_GRAVE)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.sv_repcon)")
            head.append("\te1:SetCost(s.sv_repcost)")
            head.append("\te1:SetOperation(s.sv_repop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te3:SetCode(EFFECT_EXTRA_ATTACK)")
            head.append("\te3:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append("\te3:SetRange(LOCATION_MZONE)")
            head.append("\te3:SetValue(s.sv_atkval)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.sv_repcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ph=Duel.GetCurrentPhase()",
                "\tif Duel.GetTurnPlayer()~=tp then",
                "\t\treturn ph==PHASE_MAIN1 or ph==PHASE_MAIN2",
                "\telse",
                "\t\treturn (ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE)",
                "\tend",
                "end",
                "function s.sv_repcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return (c:IsLocation(LOCATION_HAND) and not e:GetHandler():IsPublic()) or c:IsLocation(LOCATION_GRAVE) end",
                "\tDuel.ConfirmCards(1-tp,e:GetHandler())",
                "end",
                "function s.sv_repop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal e0=Effect.CreateEffect(c)",
                "\te0:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)",
                "\te0:SetCode(EVENT_PHASE+PHASE_BATTLE_START)",
                "\te0:SetCountLimit(1)",
                "\te0:SetTarget(s.sv_tgtg)",
                "\te0:SetOperation(s.sv_tgop)",
                "\te0:SetReset(RESET_PHASE+PHASE_BATTLE_START)",
                "\tDuel.RegisterEffect(e0,tp)",
                "\tlocal names={\"DP\",\"SP\",\"M1\"}",
                "\tfor i,code in ipairs({EFFECT_SKIP_DP,EFFECT_SKIP_SP,EFFECT_SKIP_M1}) do",
                "\t\tlocal eff=Effect.CreateEffect(c)",
                "\t\teff:SetType(EFFECT_TYPE_FIELD)",
                "\t\teff:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\t\teff:SetCode(code)",
                "\t\teff:SetTargetRange(1,0)",
                "\t\tif Duel.GetTurnPlayer()==tp then",
                "\t\t\teff:SetLabel(Duel.GetTurnCount())",
                "\t\t\teff:SetCondition(s.sv_skipcon)",
                "\t\t\teff:SetReset(RESET_PHASE+PHASE_END+RESET_SELF_TURN,2)",
                "\t\telse",
                "\t\t\teff:SetReset(RESET_PHASE+PHASE_END+RESET_SELF_TURN,1)",
                "\t\tend",
                "\t\tDuel.RegisterEffect(eff,tp)",
                "\tend",
                "\tif Duel.GetCurrentPhase()>=PHASE_BATTLE_START and Duel.GetCurrentPhase()<PHASE_BATTLE and c:IsRelateToEffect(e) and c:IsCanBeSpecialSummoned(e,0,tp,false,false) and Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and Duel.SelectEffectYesNo(tp,c,aux.Stringid(id,1)) then",
                "\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.sv_skipcon(e)",
                "\treturn Duel.GetTurnCount()~=e:GetLabel()",
                "end",
                "function s.sv_tgfilter(c)",
                "\treturn c:IsAbleToGrave() and c:IsType(TYPE_MONSTER) and aux.IsCodeListed(c,71791010)",
                "end",
                "function s.sv_tgtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.sv_tgfilter,tp,LOCATION_HAND+LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.sv_tgop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_CARD,0,id)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.sv_tgfilter,tp,LOCATION_HAND+LOCATION_DECK,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoGrave(g,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.sv_atkfilter(c)",
                "\treturn c:IsFaceup() and aux.IsCodeListed(c,71791010)",
                "end",
                "function s.sv_atkval(e,c)",
                "\treturn Duel.GetMatchingGroupCount(s.sv_atkfilter,e:GetHandlerPlayer(),LOCATION_ONFIELD+LOCATION_GRAVE,LOCATION_ONFIELD+LOCATION_GRAVE,nil)",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _memory_standoff = (kind == "trap"
                            and "卡的效果4次以上发动的回合，这张卡的发动在手卡也能用" in (query or "")
                            and "这张卡也能从手卡丢弃1张「记忆」卡，在盖放的回合发动" in (query or "")
                            and "为让效果发动除外而被除外的场合才能发动" in (query or ""))
        if _memory_standoff:
            head.append("\taux.AddCodeList(c,0x1f4)")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te0:SetCode(EFFECT_TRAP_ACT_IN_HAND)")
            head.append("\te0:SetCondition(s.ms_handcon)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tDuel.AddCustomActivityCounter(id,ACTIVITY_CHAIN,aux.FALSE)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te1:SetCode(EFFECT_TRAP_ACT_IN_SET_TURN)")
            head.append("\te1:SetProperty(EFFECT_FLAG_SET_AVAILABLE+EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE)")
            head.append("\te1:SetCost(s.ms_cost)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetCategory(CATEGORY_DESTROY)")
            head.append("\te2:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te2:SetHintTiming(0,TIMINGS_CHECK_MONSTER)")
            head.append("\te2:SetTarget(s.ms_target)")
            head.append("\te2:SetOperation(s.ms_activate)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetCode(EVENT_DESTROYED)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetCondition(s.ms_setcon)")
            head.append("\te3:SetTarget(s.ms_settg)")
            head.append("\te3:SetOperation(s.ms_setop)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te4:SetCode(EVENT_REMOVE)")
            head.append("\te4:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te4:SetCondition(s.ms_setcon2)")
            head.append("\te4:SetTarget(s.ms_settg)")
            head.append("\te4:SetOperation(s.ms_setop)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.ms_handcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tp=e:GetHandler():GetOwner()",
                "\treturn Duel.GetCustomActivityCount(id,tp,ACTIVITY_CHAIN)+Duel.GetCustomActivityCount(id,1-tp,ACTIVITY_CHAIN)>3",
                "end",
                "function s.ms_cfilter(c)",
                "\treturn c:IsSetCard(0x1f4) and c:IsDiscardable()",
                "end",
                "function s.ms_cost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.ms_cfilter,tp,LOCATION_HAND,0,1,nil) end",
                "\tDuel.DiscardHand(tp,s.ms_cfilter,1,1,REASON_DISCARD+REASON_COST,nil)",
                "end",
                "function s.ms_target(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chkc then return chkc:IsOnField() end",
                "\tif chk==0 then return Duel.IsExistingTarget(nil,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,e:GetHandler()) and Duel.GetLocationCount(1-tp,LOCATION_SZONE)>0 end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DESTROY)",
                "\tlocal g=Duel.SelectTarget(tp,nil,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,1,e:GetHandler())",
                "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,g,1,0,0)",
                "end",
                "function s.ms_activate(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc:IsRelateToEffect(e) and Duel.Destroy(tc,REASON_EFFECT)~=0 then",
                "\t\tif c:CancelToGrave()~=0 and c:IsLocation(LOCATION_SZONE) and Duel.MoveToField(c,tp,1-tp,LOCATION_SZONE,POS_FACEUP,true)~=0 and Duel.ChangePosition(c,POS_FACEDOWN)~=0 and Duel.ConfirmCards(1-tp,c)~=0 and Duel.RaiseEvent(c,EVENT_SSET,e,REASON_EFFECT,tp,tp,0)~=0 and Duel.GetFieldGroupCount(tp,LOCATION_REMOVED,LOCATION_REMOVED)>=10 and Duel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DESTROY)",
                "\t\t\tlocal sg=Duel.SelectMatchingCard(tp,aux.TRUE,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,1,nil,tp)",
                "\t\t\tDuel.Destroy(sg,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
                "function s.ms_setcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn bit.band(r,REASON_DESTROY+REASON_EFFECT)==REASON_DESTROY+REASON_EFFECT and rp==1-tp",
                "end",
                "function s.ms_setcon2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn c:IsReason(REASON_COST) and re:IsHasType(0x7f0)",
                "end",
                "function s.ms_settg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.ms_setfilter,tp,LOCATION_DECK+LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil) end",
                "end",
                "function s.ms_setop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal op=Duel.SelectOption(tp,aux.Stringid(id,2),aux.Stringid(id,3))",
                "\tif op==0 then",
                "\t\tDuel.SSet(tp,e:GetHandler())",
                "\telseif op==1 then",
                "\t\tDuel.SSet(1-tp,e:GetHandler())",
                "\t\tDuel.Draw(tp,1,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _star_sea = (kind == "spell"
                     and "「沧吟星海」速攻魔法卡的效果不会被无效化" in (query or "")
                     and "自己准备阶段才能发动" in (query or "")
                     and "把持有自己墓地的「沧吟星海」速攻魔法卡数量以下的等级的1只「沧吟星海」怪兽从手卡·卡组特殊召唤" in (query or ""))
        if _star_sea:
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te1:SetCode(EFFECT_CANNOT_DISEFFECT)")
            head.append("\te1:SetRange(LOCATION_FZONE)")
            head.append("\te1:SetValue(s.ss_effectfilter)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,0))")
            head.append("\te2:SetCategory(CATEGORY_TODECK+CATEGORY_DRAW)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetCode(EVENT_PHASE+PHASE_STANDBY)")
            head.append("\te2:SetRange(LOCATION_FZONE)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetCondition(s.ss_drcon)")
            head.append("\te2:SetTarget(s.ss_drtg)")
            head.append("\te2:SetOperation(s.ss_drop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,1))")
            head.append("\te3:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetCode(EVENT_DESTROYED)")
            head.append("\te3:SetCountLimit(1,id+1)")
            head.append("\te3:SetCondition(s.ss_spcon)")
            head.append("\te3:SetTarget(s.ss_sptg)")
            head.append("\te3:SetOperation(s.ss_spop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.ss_effectfilter(e,ct)",
                "\tlocal p=e:GetHandler():GetControler()",
                "\tlocal te,tp=Duel.GetChainInfo(ct,CHAININFO_TRIGGERING_EFFECT,CHAININFO_TRIGGERING_PLAYER)",
                "\treturn p==tp and te:GetHandler():IsSetCard(0x6dc1)",
                "\t\tand te:GetHandler():IsType(TYPE_SPELL)",
                "\t\tand te:GetHandler():IsType(TYPE_QUICKPLAY)",
                "end",
                "function s.ss_cfilter(c)",
                "\treturn c:IsSetCard(0x6dc1) and c:IsType(TYPE_MONSTER)",
                "end",
                "function s.ss_drcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetTurnPlayer()==tp",
                "\t\tand Duel.IsExistingMatchingCard(s.ss_cfilter,tp,",
                "\t\t\tLOCATION_MZONE+LOCATION_GRAVE,0,1,nil)",
                "end",
                "function s.ss_rfilter(c)",
                "\treturn c:IsSetCard(0x6dc1)",
                "\t\tand c:IsType(TYPE_SPELL)",
                "\t\tand c:IsType(TYPE_QUICKPLAY)",
                "\t\tand not c:IsCode(id)",
                "\t\tand c:IsAbleToDeck()",
                "end",
                "function s.ss_drtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\treturn Duel.IsExistingMatchingCard(s.ss_rfilter,tp,",
                "\t\t\tLOCATION_GRAVE,0,1,nil)",
                "\t\t\tand Duel.IsPlayerCanDraw(tp,1)",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,nil,1,tp,LOCATION_GRAVE)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DRAW,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.ss_drop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TODECK)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.ss_rfilter,tp,",
                "\t\tLOCATION_GRAVE,0,1,1,nil)",
                "\tif #g==0 then return end",
                "\tif Duel.SendtoDeck(g,nil,SEQ_DECKBOTTOM,REASON_EFFECT)>0",
                "\t\tand Duel.IsPlayerCanDraw(tp,1) then",
                "\t\tDuel.Draw(tp,1,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.ss_spcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn eg:IsContains(c)",
                "\t\tand c:IsPreviousLocation(LOCATION_FZONE)",
                "\t\tand c:IsReason(REASON_DESTROY)",
                "\t\tand c:GetReasonPlayer()==1-tp",
                "\t\tand c:IsLocation(LOCATION_GRAVE)",
                "end",
                "function s.ss_spfilter(c,e,tp,ct)",
                "\treturn c:IsSetCard(0x6dc1)",
                "\t\tand c:IsType(TYPE_MONSTER)",
                "\t\tand c:IsLevelBelow(ct)",
                "\t\tand c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.ss_sptg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal ct=Duel.GetMatchingGroupCount(function(c)",
                "\t\treturn c:IsSetCard(0x6dc1)",
                "\t\t\tand c:IsType(TYPE_SPELL)",
                "\t\t\tand c:IsType(TYPE_QUICKPLAY)",
                "\tend,tp,LOCATION_GRAVE,0,nil)",
                "\tif chk==0 then",
                "\t\treturn ct>0",
                "\t\t\tand Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\t\tand (Duel.IsExistingMatchingCard(s.ss_spfilter,tp,",
                "\t\t\t\tLOCATION_HAND,0,1,nil,e,tp,ct)",
                "\t\t\tor Duel.IsExistingMatchingCard(s.ss_spfilter,tp,",
                "\t\t\t\tLOCATION_DECK,0,1,nil,e,tp,ct))",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,",
                "\t\tLOCATION_HAND+LOCATION_DECK)",
                "end",
                "function s.ss_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ct=Duel.GetMatchingGroupCount(function(c)",
                "\t\treturn c:IsSetCard(0x6dc1)",
                "\t\t\tand c:IsType(TYPE_SPELL)",
                "\t\t\tand c:IsType(TYPE_QUICKPLAY)",
                "\tend,tp,LOCATION_GRAVE,0,nil)",
                "\tif ct==0 or Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then",
                "\t\treturn",
                "\tend",
                "\tlocal g=Duel.GetMatchingGroup(s.ss_spfilter,tp,",
                "\t\tLOCATION_HAND+LOCATION_DECK,0,nil,e,tp,ct)",
                "\tif #g==0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal sg=g:Select(tp,1,1,nil)",
                "\tDuel.SpecialSummon(sg,0,tp,tp,false,false,POS_FACEUP)",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _caoyuan = (kind not in ("spell", "trap")
                    and "这个卡名的①②的效果1回合各能使用1次" in (query or "")
                    and "把手卡的这张卡给对方观看才能发动。自己回复500基本分。那之后，这张卡可以从手卡特殊召唤" in (query or "")
                    and "从卡组把1只4星「源流」怪兽或3星植物族怪兽加入手卡" in (query or ""))
        if _caoyuan:
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te0:SetProperty(EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE+EFFECT_FLAG_SPSUM_PARAM)")
            head.append("\te0:SetCondition(s.cy_syncon)")
            head.append("\te0:SetCode(EFFECT_HAND_SYNCHRO)")
            head.append("\te0:SetTargetRange(0,1)")
            head.append("\te0:SetTarget(s.cy_hsfilter)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_RECOVER+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCost(s.cy_thcost)")
            head.append("\te1:SetTarget(s.cy_thtg)")
            head.append("\te1:SetOperation(s.cy_thop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetTarget(s.cy_srtg)")
            head.append("\te2:SetOperation(s.cy_srop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=e2:Clone()")
            head.append("\te3:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.cy_syncon(e)",
                "\treturn e:GetHandler():IsLocation(LOCATION_MZONE)",
                "end",
                "function s.cy_hsfilter(e,c)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsRace(RACE_PLANT)",
                "end",
                "function s.cy_thcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsLocation(LOCATION_HAND) end",
                "\tDuel.ConfirmCards(1-tp,e:GetHandler())",
                "\tDuel.ShuffleHand(tp)",
                "end",
                "function s.cy_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tDuel.SetOperationInfo(0,CATEGORY_RECOVER,nil,0,tp,500)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "\t\tand Duel.GetLocationCount(tp,LOCATION_MZONE)>0 then",
                "\t\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,tp,0)",
                "\tend",
                "end",
                "function s.cy_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Recover(tp,500,REASON_EFFECT)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) and c:IsLocation(LOCATION_HAND)",
                "\t\tand c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "\t\tand Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.SelectYesNo(tp,aux.Stringid(id,2)) then",
                "\t\tDuel.BreakEffect()",
                "\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.cy_srfilter(c)",
                "\treturn c:IsAbleToHand() and c:IsType(TYPE_MONSTER)",
                "\t\tand ((c:IsSetCard(15823) and c:IsLevel(4))",
                "\t\tor (c:IsRace(RACE_PLANT) and c:IsLevel(3)))",
                "end",
                "function s.cy_srtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\treturn Duel.IsExistingMatchingCard(s.cy_srfilter,tp,LOCATION_DECK,0,1,nil)",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.cy_srop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.cy_srfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetTarget(s.cy_splimit)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
                "function s.cy_splimit(e,c)",
                "\tif c==nil then return false end",
                "\treturn c:IsLocation(LOCATION_EXTRA)",
                "\t\tand not (c:IsSetCard(15823) or c:IsRace(RACE_PLANT))",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _asmos = (kind not in ("spell", "trap")
                  and "把这张卡从手卡丢弃，以自己场上最多2只恶魔族怪兽为对象才能发动" in (query or "")
                  and "这张卡的攻击力上升自己墓地的有“魔坏神攻略”的卡名记述的怪兽数量×200" in (query or "")
                  and "让墓地的这张卡回到卡组最下面才能发动。从自己卡组上面把2张卡送去墓地" in (query or ""))
        if _asmos:
            head.append("\taux.AddCodeList(c,13501301,13501302)")
            head.append("\tc:EnableReviveLimit()")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetCost(s.am_lvcost)")
            head.append("\te1:SetTarget(s.am_lvtg)")
            head.append("\te1:SetOperation(s.am_lvop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te2:SetCode(EFFECT_UPDATE_ATTACK)")
            head.append("\te2:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetValue(s.am_atkval)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE)")
            head.append("\te3:SetCode(EFFECT_IMMUNE_EFFECT)")
            head.append("\te3:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append("\te3:SetRange(LOCATION_MZONE)")
            head.append("\te3:SetValue(s.am_efilter)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetDescription(aux.Stringid(id,1))")
            head.append("\te4:SetCategory(CATEGORY_DECKDES)")
            head.append("\te4:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te4:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te4:SetRange(LOCATION_GRAVE)")
            head.append("\te4:SetCondition(s.am_discon)")
            head.append("\te4:SetCost(s.am_discost)")
            head.append("\te4:SetTarget(s.am_distg)")
            head.append("\te4:SetOperation(s.am_disop)")
            head.append("\te4:SetHintTiming(0,TIMING_MAIN_END)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.am_lvfilter(c)",
                "\treturn c:IsFaceup() and c:IsLevelAbove(1) and c:IsRace(RACE_FIEND)",
                "end",
                "function s.am_lvcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsDiscardable() end",
                "\tDuel.SendtoGrave(c,REASON_COST+REASON_DISCARD)",
                "end",
                "function s.am_lvtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and s.am_lvfilter(chkc) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.am_lvfilter,tp,LOCATION_MZONE,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,aux.Stringid(id,2))",
                "\tlocal g=Duel.SelectTarget(tp,s.am_lvfilter,tp,LOCATION_MZONE,0,1,2,nil)",
                "end",
                "function s.am_lvop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal g=Duel.GetChainInfo(0,CHAININFO_TARGET_CARDS):Filter(Card.IsRelateToEffect,nil,e)",
                "\tlocal tc=g:GetFirst()",
                "\twhile tc do",
                "\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_UPDATE_LEVEL)",
                "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\te1:SetValue(2)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e1)",
                "\t\ttc=g:GetNext()",
                "\tend",
                "end",
                "function s.am_atkfilter(c)",
                "\treturn aux.IsCodeListed(c,13501301) and c:IsType(TYPE_MONSTER)",
                "end",
                "function s.am_atkval(e,c)",
                "\treturn Duel.GetMatchingGroupCount(s.am_atkfilter,c:GetControler(),LOCATION_GRAVE,0,nil)*200",
                "end",
                "function s.am_efilter(e,te)",
                "\treturn te:GetOwner()~=e:GetOwner()",
                "end",
                "function s.am_discon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal ph=Duel.GetCurrentPhase()",
                "\treturn ph==PHASE_MAIN1 or ph==PHASE_MAIN2",
                "end",
                "function s.am_discost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsAbleToDeckAsCost() end",
                "\tDuel.SendtoDeck(c,nil,SEQ_DECKBOTTOM,REASON_COST)",
                "end",
                "function s.am_distg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsPlayerCanDiscardDeck(tp,2) end",
                "\tDuel.SetTargetPlayer(tp)",
                "\tDuel.SetTargetParam(2)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DECKDES,nil,0,tp,2)",
                "end",
                "function s.am_disop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal p,d=Duel.GetChainInfo(0,CHAININFO_TARGET_PLAYER,CHAININFO_TARGET_PARAM)",
                "\tDuel.DiscardDeck(p,d,REASON_EFFECT)",
                "end",
            ]
            idx += 4
            _skip_rest = True
            continue
        _memory_glow = (kind not in ("spell", "trap")
                        and "这个卡名在规则上也当作「记忆」卡使用" in (query or "")
                        and "这张卡从手卡特殊召唤。那之后，场上怪兽的攻击力全部变成0" in (query or "")
                        and "使用自己场上的这张卡仪式召唤的「记忆」怪兽得到以下效果" in (query or ""))
        if _memory_glow:
            mem = _series_code("记忆") or "0x1f4"
            head.append("\taux.AddCodeList(c,0x1f4,0x1f4e)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_ATKCHANGE+CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_MAIN_END)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetCondition(s.mg_atkcon)")
            head.append("\te1:SetTarget(s.mg_atktg)")
            head.append("\te1:SetOperation(s.mg_aktop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_CONTINUOUS)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_EVENT_PLAYER)")
            head.append("\te2:SetCode(EVENT_BE_MATERIAL)")
            head.append("\te2:SetCondition(s.mg_mtcon)")
            head.append("\te2:SetOperation(s.mg_mtop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetCode(EVENT_TO_GRAVE)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetCountLimit(1,id+1)")
            head.append("\te3:SetTarget(s.mg_thtg)")
            head.append("\te3:SetOperation(s.mg_thop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.mg_atkcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetTurnPlayer()==tp and (Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2)",
                "end",
                "function s.mg_atkfilter(c)",
                "\treturn c:GetAttack()>0",
                "end",
                "function s.mg_atktg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand c:IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_ATKCHANGE+CATEGORY_SPECIAL_SUMMON,c,1,0,0)",
                "end",
                "function s.mg_aktop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) and Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)~=0 then",
                "\t\tDuel.BreakEffect()",
                "\t\tlocal g=Duel.GetMatchingGroup(s.mg_atkfilter,tp,LOCATION_MZONE,LOCATION_MZONE,nil)",
                "\t\tlocal tc=g:GetFirst()",
                "\t\twhile tc do",
                "\t\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_SET_ATTACK_FINAL)",
                "\t\t\te1:SetValue(0)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\t\ttc=g:GetNext()",
                "\t\tend",
                "\t\tlocal e2=Effect.CreateEffect(c)",
                "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te2:SetCode(EFFECT_NO_BATTLE_DAMAGE)",
                "\t\te2:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\te2:SetValue(1)",
                "\t\tc:RegisterEffect(e2)",
                "\t\tlocal e3=e2:Clone()",
                "\t\te3:SetCode(EFFECT_AVOID_BATTLE_DAMAGE)",
                "\t\tc:RegisterEffect(e3)",
                "\t\tDuel.SpecialSummonComplete()",
                "\tend",
                "end",
                "function s.mg_mtcon(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn r==REASON_RITUAL and e:GetHandler():IsPreviousLocation(LOCATION_ONFIELD) and e:GetHandler():IsPreviousControler(tp)",
                "\t\tand eg:IsExists(Card.IsSetCard,1,nil,0x1f4)",
                "end",
                "function s.mg_mtop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal g=eg:Filter(Card.IsSetCard,nil,0x1f4)",
                "\tlocal rc=g:GetFirst()",
                "\tif not rc then return end",
                "\tlocal e1=Effect.CreateEffect(rc)",
                "\te1:SetDescription(aux.Stringid(id,1))",
                "\te1:SetCategory(CATEGORY_REMOVE)",
                "\te1:SetType(EFFECT_TYPE_QUICK_O)",
                "\te1:SetCode(EVENT_FREE_CHAIN)",
                "\te1:SetRange(LOCATION_MZONE)",
                "\te1:SetCountLimit(1)",
                "\te1:SetHintTiming(0,TIMINGS_CHECK_MONSTER+TIMING_END_PHASE)",
                "\te1:SetTarget(s.mg_rmtg)",
                "\te1:SetOperation(s.mg_rmop)",
                "\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\trc:RegisterEffect(e1,true)",
                "\tif not rc:IsType(TYPE_EFFECT) then",
                "\t\tlocal e3=Effect.CreateEffect(c)",
                "\t\te3:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te3:SetCode(EFFECT_ADD_TYPE)",
                "\t\te3:SetValue(TYPE_EFFECT)",
                "\t\te3:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\trc:RegisterEffect(e3,true)",
                "\tend",
                "\trc:RegisterFlagEffect(0,RESET_EVENT+RESETS_STANDARD,EFFECT_FLAG_CLIENT_HINT,1,0,aux.Stringid(id,2))",
                "end",
                "function s.mg_rmtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(Card.IsAbleToRemove,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,nil) end",
                "\tlocal g=Duel.GetMatchingGroup(Card.IsAbleToRemove,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,g,1,0,0)",
                "end",
                "function s.mg_rmop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal sg=Duel.SelectMatchingCard(tp,Card.IsAbleToRemove,tp,LOCATION_ONFIELD,LOCATION_ONFIELD,1,1,nil,tp)",
                "\tif #sg>0 then",
                "\t\tDuel.Remove(sg,POS_FACEUP,REASON_EFFECT)",
                "\tend",
                "end",
                "function s.mg_thfilter(c)",
                "\treturn aux.IsCodeListed(c,0x1f4e) and c:IsType(TYPE_SPELL) and c:IsAbleToHand()",
                "end",
                "function s.mg_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.mg_thfilter,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.mg_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.mg_thfilter,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif #g>0 then",
                "\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _heaven_door = (kind == "trap"
                        and "卡被除外时。给这张卡放置1个擢升指示物" in (query or "")
                        and "把这张卡3个擢升指示物取除才能发动。除外状态的1张卡回到墓地" in (query or "")
                        and "从手卡把这张卡除外，以自己除外状态的1张「记忆」卡为对象才能发动" in (query or ""))
        if _heaven_door:
            mem = _series_code("记忆") or "0x1f4"
            head.append(f"\taux.AddCodeList(c,{mem})")
            head.append("\tc:EnableCounterPermit(0x90)")
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD)")
            head.append("\te1:SetCode(EVENT_REMOVE)")
            head.append("\te1:SetRange(LOCATION_SZONE)")
            head.append("\te1:SetOperation(s.hd_counterop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetCategory(CATEGORY_TOHAND)")
            head.append("\te2:SetType(EFFECT_TYPE_QUICK_O)")
            head.append("\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te2:SetRange(LOCATION_GRAVE+LOCATION_REMOVED)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetCost(s.hd_thcost)")
            head.append("\te2:SetTarget(s.hd_thtg)")
            head.append("\te2:SetOperation(s.hd_thop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetCategory(CATEGORY_TOGRAVE)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_QUICK_O)")
            head.append("\te3:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetCost(s.hd_tgcost)")
            head.append("\te3:SetTarget(s.hd_tgtg)")
            head.append("\te3:SetOperation(s.hd_tgop)")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetCategory(CATEGORY_TOGRAVE)")
            head.append("\te4:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_QUICK_O)")
            head.append("\te4:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te4:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te4:SetRange(LOCATION_HAND)")
            head.append("\te4:SetCountLimit(1,id)")
            head.append("\te4:SetCost(s.hd_tgcost2)")
            head.append("\te4:SetTarget(s.hd_tgtg2)")
            head.append("\te4:SetOperation(s.hd_tgop2)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.hd_counterop(e,tp,eg,ep,ev,re,r,rp)",
                "\te:GetHandler():AddCounter(0x90,1)",
                "end",
                "function s.hd_costfilter(c)",
                "\treturn not c:IsPublic() and c:IsCode(71710331)",
                "end",
                "function s.hd_thcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.hd_costfilter,tp,LOCATION_EXTRA,0,1,nil,tp) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_CONFIRM)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.hd_costfilter,tp,LOCATION_EXTRA,0,1,1,nil,tp)",
                "\tDuel.ConfirmCards(1-tp,g)",
                "end",
                "function s.hd_thtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsAbleToHand() end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,c,LOCATION_GRAVE+LOCATION_REMOVED)",
                "end",
                "function s.hd_rmfilter(c)",
                "\treturn c:IsFaceup() and c:IsCode(71710331)",
                "end",
                "function s.hd_thop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif Duel.SendtoHand(c,nil,REASON_EFFECT)~=0 and Duel.IsExistingMatchingCard(s.hd_rmfilter,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,nil) then",
                "\t\tDuel.ConfirmCards(1-tp,c)",
                "\t\tDuel.BreakEffect()",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\t\tlocal vg=Duel.SelectMatchingCard(tp,s.hd_rmfilter,tp,LOCATION_HAND+LOCATION_ONFIELD,0,1,1,nil)",
                "\t\tif vg:GetCount()>0 then",
                "\t\t\tDuel.Remove(vg,POS_FACEDOWN,REASON_EFFECT)",
                "\t\tend",
                "\tend",
                "end",
                "function s.hd_tgcost(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return e:GetHandler():IsCanRemoveCounter(tp,0x90,3,REASON_COST) end",
                "\te:GetHandler():RemoveCounter(tp,0x90,3,REASON_COST)",
                "end",
                "function s.hd_tgtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(Card.IsAbleToRemove,tp,LOCATION_REMOVED,LOCATION_REMOVED,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,0,0)",
                "end",
                "function s.hd_tgop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal sg=Duel.SelectMatchingCard(tp,Card.IsAbleToRemove,tp,LOCATION_REMOVED,LOCATION_REMOVED,1,1,nil)",
                "\tif sg:GetCount()>0 and",
                "\t\tDuel.SendtoGrave(sg,REASON_EFFECT+REASON_RETURN)~=0",
                "\t\tand Duel.IsExistingMatchingCard(Card.IsAbleToRemove,tp,LOCATION_GRAVE,LOCATION_GRAVE,1,nil)",
                "\t\tand Duel.SelectYesNo(tp,aux.Stringid(id,3)) then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\t\t\tlocal rg=Duel.SelectMatchingCard(tp,Card.IsAbleToRemove,tp,LOCATION_GRAVE,LOCATION_GRAVE,1,1,nil)",
                "\t\t\tif rg:GetCount()>0 then",
                "\t\t\t\tDuel.Remove(rg,POS_FACEUP,REASON_EFFECT)",
                "\t\t\tend",
                "\tend",
                "end",
                "function s.hd_tgfilter(c)",
                f"\treturn c:IsSetCard({mem}) and c:IsFaceupEx()",
                "end",
                "function s.hd_tgcost2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsAbleToRemoveAsCost() end",
                "\tDuel.Remove(c,POS_FACEUP,REASON_COST)",
                "end",
                "function s.hd_tgtg2(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_REMOVED) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.hd_tgfilter,tp,LOCATION_REMOVED,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,aux.Stringid(74586817,2))",
                "\tlocal g=Duel.SelectTarget(tp,s.hd_tgfilter,tp,LOCATION_REMOVED,0,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,g,1,0,LOCATION_REMOVED)",
                "end",
                "function s.hd_tgop2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tg=Duel.GetChainInfo(0,CHAININFO_TARGET_CARDS)",
                "\tlocal sg=tg:Filter(Card.IsRelateToEffect,nil,e)",
                "\tif sg:GetCount()>0 and",
                "\t\tDuel.SendtoGrave(sg,REASON_EFFECT+REASON_RETURN)~=0",
                "\t\tand Duel.IsExistingMatchingCard(Card.IsAbleToRemove,tp,LOCATION_GRAVE,0,1,nil) then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\t\t\tlocal rg=Duel.SelectMatchingCard(tp,Card.IsAbleToRemove,tp,LOCATION_GRAVE,0,1,1,nil)",
                "\t\t\tif rg:GetCount()>0 then",
                "\t\t\t\tDuel.Remove(rg,POS_FACEUP,REASON_EFFECT)",
                "\t\t\tend",
                "\tend",
                "end",
            ]
            idx += 5
            _skip_rest = True
            continue
        _starlight_dance = (kind not in ("spell", "trap")
                            and "以自己场上1只「辉刻」怪兽为对象才能发动" in (query or "")
                            and "手卡·墓地的这张卡特殊召唤，等级变成和对象怪兽持有的等级·阶级数值相同" in (query or "")
                            and "从卡组把这个卡名以外的1只「辉刻」怪兽特殊召唤" in (query or ""))
        if _starlight_dance:
            ser = _series_code("辉刻") or "0x308"
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND+LOCATION_GRAVE)")
            head.append("\te1:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.sd_sptg)")
            head.append("\te1:SetOperation(s.sd_spop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,0))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te2:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetRange(LOCATION_MZONE)")
            head.append("\te2:SetCountLimit(1,id+50)")
            head.append("\te2:SetTarget(s.sd_sptg2)")
            head.append("\te2:SetOperation(s.sd_spop2)")
            head.append("\tc:RegisterEffect(e2)")
            funcs += [
                "function s.sd_cfilter(c)",
                f"\treturn c:IsFaceup() and c:IsSetCard({ser}) and (c:IsLevelAbove(1) or (c:IsType(TYPE_XYZ) and c:IsRankAbove(1)))",
                "end",
                "function s.sd_sptg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and s.sd_cfilter(chkc) end",
                "\tif chk==0 then return Duel.IsExistingTarget(s.sd_cfilter,tp,LOCATION_MZONE,0,1,nil)",
                "\t\tand Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tlocal g=Duel.SelectTarget(tp,s.sd_cfilter,tp,LOCATION_MZONE,0,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                "function s.sd_spop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif c:IsRelateToEffect(e) and Duel.SpecialSummonStep(c,0,tp,tp,false,false,POS_FACEUP) and not tc:IsFacedown() and tc:IsRelateToEffect(e) then",
                "\t\tlocal st=0",
                "\t\tif tc:IsType(TYPE_XYZ) then st=tc:GetRank()",
                "\t\telse st=tc:GetLevel() end",
                "\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_CHANGE_LEVEL)",
                "\t\te1:SetValue(st)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\tc:RegisterEffect(e1)",
                "\t\tDuel.SpecialSummonComplete()",
                "\t\tif Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_UPDATE_LEVEL)",
                "\t\t\te1:SetValue(1)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\tc:RegisterEffect(e1)",
                "\t\t\ts.sd_lvmax12(c)",
                "\t\t\tif tc:GetType()&TYPE_XYZ==TYPE_XYZ then",
                "\t\t\t\tlocal e2=e1:Clone()",
                "\t\t\t\te2:SetCode(EFFECT_UPDATE_RANK)",
                "\t\t\t\ttc:RegisterEffect(e2)",
                "\t\t\t\ts.sd_rkmax12(tc)",
                "\t\t\telse",
                "\t\t\t\tlocal e2=e1:Clone()",
                "\t\t\t\ttc:RegisterEffect(e2)",
                "\t\t\t\ts.sd_lvmax12(tc)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "end",
                "function s.sd_chainlm(e,ep,tp)",
                "\treturn tp==ep",
                "end",
                "function s.sd_spfilter(c,e,tp)",
                f"\treturn c:IsSetCard({ser}) and c:IsCanBeSpecialSummoned(e,0,tp,false,false) and not c:IsCode(id)",
                "end",
                "function s.sd_sptg2(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand Duel.IsExistingMatchingCard(s.sd_spfilter,tp,LOCATION_DECK,0,1,nil,e,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_DECK)",
                "\tif c:IsLevelAbove(3) then",
                "\t\tDuel.SetChainLimit(s.sd_chainlm)",
                "\tend",
                "end",
                "function s.sd_spop2(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.sd_spfilter,tp,LOCATION_DECK,0,1,1,nil,e,tp)",
                "\tif g:GetCount()>0 then",
                "\t\tlocal tc=g:GetFirst()",
                "\t\tDuel.SpecialSummon(tc,0,tp,tp,false,false,POS_FACEUP)",
                "\t\tlocal st=c:GetLevel()",
                "\t\tif Duel.SelectYesNo(tp,aux.Stringid(id,1)) then",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_CHANGE_LEVEL)",
                "\t\t\te1:SetValue(st)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\tend",
                "\tend",
                "end",
                "function s.sd_lvmax12(c)",
                "\tif c:IsLevelAbove(13) then",
                "\t\tlocal e2=Effect.CreateEffect(c)",
                "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te2:SetCode(EFFECT_CHANGE_LEVEL)",
                "\t\te2:SetValue(12)",
                "\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\tc:RegisterEffect(e2)",
                "\tend",
                "end",
                "function s.sd_rkmax12(c)",
                "\tif c:IsRankAbove(13) then",
                "\t\tlocal e2=Effect.CreateEffect(c)",
                "\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te2:SetCode(EFFECT_CHANGE_RANK)",
                "\t\te2:SetValue(12)",
                "\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\tc:RegisterEffect(e2)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _nuo_trap = (kind == "trap"
                     and "作为这张卡发动时的效果处理" in (query or "")
                     and "对方场上的怪兽全部变成里侧守备表示" in (query or "")
                     and "那个场合，那个效果无效化" in (query or ""))
        if _nuo_trap:
            ser = _series_code("傩母神") or "0x9e1"
            head.append("\taux.AddCodeList(c,62201584)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_POSITION)")
            head.append("\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append("\te1:SetCountLimit(1,id,EFFECT_COUNT_CODE_OATH)")
            head.append("\te1:SetTarget(s.nt_postg)")
            head.append("\te1:SetOperation(s.nt_posop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetType(EFFECT_TYPE_FIELD)")
            head.append("\te2:SetCode(EFFECT_CANNOT_REMOVE)")
            head.append("\te2:SetProperty(EFFECT_FLAG_PLAYER_TARGET)")
            head.append("\te2:SetRange(LOCATION_SZONE)")
            head.append("\te2:SetTargetRange(0,1)")
            head.append("\te2:SetTarget(s.nt_rmlimit)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,1))")
            head.append("\te3:SetCategory(CATEGORY_NEGATE+CATEGORY_TODECK)")
            head.append("\te3:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)")
            head.append("\te3:SetCode(EVENT_CHAIN_SOLVING)")
            head.append("\te3:SetRange(LOCATION_SZONE)")
            head.append("\te3:SetCountLimit(1,id+1)")
            head.append("\te3:SetCondition(s.nt_discon)")
            head.append("\te3:SetTarget(s.nt_distg)")
            head.append("\te3:SetOperation(s.nt_disop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.nt_rlfilter(c)",
                f"\treturn c:IsFaceup() and c:IsSetCard({ser}) and c:IsType(TYPE_RITUAL)",
                "end",
                "function s.nt_lkfilter(c)",
                "\treturn c:IsFaceup() and c:IsRace(RACE_CYBERSE) and c:IsAttribute(ATTRIBUTE_EARTH) and c:IsType(TYPE_LINK)",
                "end",
                "function s.nt_postg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tlocal g=Duel.GetMatchingGroup(Card.IsFaceup,tp,0,LOCATION_MZONE,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_POSITION,g,g:GetCount(),0,0)",
                "end",
                "function s.nt_posop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif not Duel.IsExistingMatchingCard(s.nt_rlfilter,tp,LOCATION_MZONE,0,1,nil)",
                "\t\tor not Duel.IsExistingMatchingCard(s.nt_lkfilter,tp,LOCATION_MZONE,0,1,nil) then return end",
                "\tlocal g=Duel.GetMatchingGroup(Card.IsFaceup,tp,0,LOCATION_MZONE,nil)",
                "\tif g:GetCount()==0 then return end",
                "\tDuel.ChangePosition(g,POS_FACEDOWN_DEFENSE)",
                "\tfor tc in aux.Next(g) do",
                "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_CANNOT_CHANGE_POSITION)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e1)",
                "\tend",
                "end",
                "function s.nt_rmlimit(e,c,playerid,reason,re)",
                f"\treturn c:IsSetCard({ser}) and c:IsLocation(LOCATION_ONFIELD)",
                "end",
                "function s.nt_cfilter(c,tp)",
                f"\treturn c:IsFaceup() and c:IsSetCard({ser}) and c:IsType(TYPE_RITUAL)",
                "end",
                "function s.nt_discon(e,tp,eg,ep,ev,re,r,rp)",
                "\tif rp==tp then return false end",
                "\tif not re:IsActiveType(TYPE_MONSTER) then return false end",
                "\tlocal loc=re:GetActivateLocation()",
                "\tif loc~=LOCATION_MZONE and loc~=LOCATION_GRAVE and loc~=LOCATION_REMOVED then return false end",
                "\tif not Duel.IsExistingMatchingCard(s.nt_cfilter,tp,LOCATION_MZONE,0,1,nil) then return false end",
                "\treturn Duel.IsChainNegatable(ev)",
                "end",
                "function s.nt_tdfilter(c,tp)",
                f"\treturn c:IsSetCard({ser}) and not c:IsCode(id) and c:IsAbleToDeck()",
                "\t\tand (c:IsLocation(LOCATION_ONFIELD) or c:IsLocation(LOCATION_GRAVE) or c:IsLocation(LOCATION_REMOVED))",
                "\t\tand c:IsControler(tp)",
                "end",
                "function s.nt_distg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.nt_tdfilter,tp,LOCATION_ONFIELD+LOCATION_GRAVE+LOCATION_REMOVED,0,1,nil,tp) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,nil,1,tp,LOCATION_ONFIELD+LOCATION_GRAVE+LOCATION_REMOVED)",
                "\tDuel.SetOperationInfo(0,CATEGORY_NEGATE,eg,1,0,0)",
                "end",
                "function s.nt_disop(e,tp,eg,ep,ev,re,r,rp)",
                "\tif Duel.SelectEffectYesNo(tp,e:GetHandler(),aux.Stringid(id,2)) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TODECK)",
                "\t\tlocal g=Duel.SelectMatchingCard(tp,aux.NecroValleyFilter(s.nt_tdfilter),tp,LOCATION_ONFIELD+LOCATION_GRAVE+LOCATION_REMOVED,0,1,1,nil,tp)",
                "\t\tif g:GetCount()>0 and Duel.SendtoDeck(g,nil,SEQ_DECKBOTTOM,REASON_EFFECT)~=0 then",
                "\t\t\tif g:IsExists(Card.IsLocation,1,nil,LOCATION_DECK+LOCATION_EXTRA) then",
                "\t\t\t\tDuel.Hint(HINT_CARD,0,id)",
                "\t\t\t\tDuel.NegateEffect(ev)",
                "\t\t\tend",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _rakka_city = (kind in ("spell", "trap")
                       and "对方不能对应「戮星者」卡的发动把超量怪兽的效果发动" in (query or "")
                       and "当作装备魔法使用的怪兽卡为对象才能发动" in (query or "")
                       and "从额外卡组把1只「戮星者礼装」超量怪兽送去墓地" in (query or ""))
        if _rakka_city:
            ser = _series_code("戮星者") or "0x71f"
            ser2 = _series_code("戮星者礼装") or "0x371f"
            head.append("\tlocal e0=Effect.CreateEffect(c)")
            head.append("\te0:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append("\te0:SetCode(EVENT_FREE_CHAIN)")
            head.append("\tc:RegisterEffect(e0)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)")
            head.append("\te1:SetCode(EVENT_CHAINING)")
            head.append("\te1:SetRange(LOCATION_MZONE)")
            head.append("\te1:SetOperation(s.rk_chainop)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,0))")
            head.append("\te2:SetCategory(CATEGORY_SPECIAL_SUMMON+CATEGORY_EQUIP)")
            head.append("\te2:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te2:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append("\te2:SetRange(LOCATION_FZONE)")
            head.append("\te2:SetCountLimit(1,id)")
            head.append("\te2:SetTarget(s.rk_eqtg)")
            head.append("\te2:SetOperation(s.rk_eqop)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=Effect.CreateEffect(c)")
            head.append("\te3:SetDescription(aux.Stringid(id,1))")
            head.append("\te3:SetCategory(CATEGORY_TOGRAVE)")
            head.append("\te3:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te3:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te3:SetCode(EVENT_TO_GRAVE)")
            head.append("\te3:SetCountLimit(1,id+1)")
            head.append("\te3:SetCondition(s.rk_tgcon)")
            head.append("\te3:SetTarget(s.rk_tgtg)")
            head.append("\te3:SetOperation(s.rk_tgop)")
            head.append("\tc:RegisterEffect(e3)")
            funcs += [
                "function s.rk_chainlm(e,rp,tp)",
                "\treturn tp==rp or not e:GetHandler():IsType(TYPE_XYZ)",
                "end",
                "function s.rk_chainop(e,tp,eg,ep,ev,re,r,rp)",
                f"\tif re:GetHandler():IsSetCard({ser}) and re:IsHasType(EFFECT_TYPE_ACTIVATE) and ep==tp then",
                "\t\tDuel.SetChainLimit(s.rk_chainlm)",
                "\tend",
                "end",
                "function s.rk_eqtargetfilter(c)",
                "\treturn c:IsFaceup() and bit.band(c:GetOriginalType(),TYPE_XYZ)~=0 and c:IsType(TYPE_EQUIP)",
                "end",
                "function s.rk_spfilter(c,e,tp)",
                f"\treturn c:IsSetCard({ser}) and c:IsType(TYPE_MONSTER) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                "function s.rk_eqtg(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return chkc:IsControler(tp) and chkc:IsLocation(LOCATION_SZONE) and s.rk_eqtargetfilter(chkc) end",
                "\tif chk==0 then",
                "\t\treturn Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\t\tand Duel.IsExistingTarget(s.rk_eqtargetfilter,tp,LOCATION_SZONE,0,1,nil)",
                "\t\t\tand Duel.IsExistingMatchingCard(s.rk_spfilter,tp,LOCATION_GRAVE,0,1,nil,e,tp)",
                "\tend",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tlocal g=Duel.SelectTarget(tp,s.rk_eqtargetfilter,tp,LOCATION_SZONE,0,1,1,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_GRAVE)",
                "\tDuel.SetOperationInfo(0,CATEGORY_EQUIP,g,1,tp,LOCATION_SZONE)",
                "end",
                "function s.rk_eqop(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif not tc or not tc:IsRelateToEffect(e) or not tc:IsFaceup() or not tc:IsLocation(LOCATION_SZONE) then return end",
                "\tif not (bit.band(tc:GetOriginalType(),TYPE_XYZ)~=0) or not tc:IsType(TYPE_EQUIP) then return end",
                "\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.rk_spfilter,tp,LOCATION_GRAVE,0,1,1,nil,e,tp)",
                "\tlocal sc=g:GetFirst()",
                "\tif not sc then return end",
                "\tif Duel.SpecialSummon(sc,0,tp,tp,false,false,POS_FACEUP)==0 then return end",
                "\tif not tc:IsRelateToEffect(e) or not sc:IsFaceup() then return end",
                "\ttc:ResetEffect(EFFECT_EQUIP_LIMIT,RESET_CODE)",
                "\tif Duel.Equip(tp,tc,sc,true) then",
                "\t\tlocal e1=Effect.CreateEffect(sc)",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_EQUIP_LIMIT)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\te1:SetValue(s.rk_eqlimit)",
                "\t\ttc:RegisterEffect(e1)",
                "\tend",
                "end",
                "function s.rk_eqlimit(e,c)",
                "\treturn e:GetOwner()==c and not c:IsDisabled()",
                "end",
                "function s.rk_tgcon(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\treturn c:IsPreviousLocation(LOCATION_ONFIELD) and c:IsReason(REASON_DESTROY) and c:IsReason(REASON_EFFECT)",
                "end",
                "function s.rk_tgfilter(c)",
                f"\treturn c:IsSetCard({ser2}) and c:IsType(TYPE_XYZ) and c:IsAbleToGrave()",
                "end",
                "function s.rk_tgtg(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                "\t\treturn Duel.IsExistingMatchingCard(s.rk_tgfilter,tp,LOCATION_EXTRA,0,1,nil)",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,tp,LOCATION_EXTRA)",
                "end",
                "function s.rk_tgop(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.rk_tgfilter,tp,LOCATION_EXTRA,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoGrave(g,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            idx += 4
            _skip_rest = True
            continue
        _nuo_maiden = (kind not in ("spell", "trap")
                       and "给双方确认才能发动。这张卡从手卡特殊召唤" in (query or "")
                       and "从卡组把1只「傩母神」仪式怪兽加入手卡" in (query or "")
                       and "把自己墓地1张「傩母神之初临」除外，这张卡特殊召唤" in (query or ""))
        if _nuo_maiden:
            ser = _series_code("傩母神") or "0x9e1"
            head.append("\taux.AddCodeList(c,62201584)")
            head.append("\tlocal e1=Effect.CreateEffect(c)")
            head.append("\te1:SetDescription(aux.Stringid(id,0))")
            head.append("\te1:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te1:SetType(EFFECT_TYPE_IGNITION)")
            head.append("\te1:SetRange(LOCATION_HAND)")
            head.append("\te1:SetCountLimit(1,id)")
            head.append("\te1:SetTarget(s.nm_tg1)")
            head.append("\te1:SetOperation(s.nm_op1)")
            head.append("\tc:RegisterEffect(e1)")
            head.append("\tlocal e2=Effect.CreateEffect(c)")
            head.append("\te2:SetDescription(aux.Stringid(id,1))")
            head.append("\te2:SetCategory(CATEGORY_TOHAND+CATEGORY_SEARCH)")
            head.append("\te2:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te2:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te2:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append("\te2:SetCountLimit(1,id+1)")
            head.append("\te2:SetTarget(s.nm_tg2)")
            head.append("\te2:SetOperation(s.nm_op2)")
            head.append("\tc:RegisterEffect(e2)")
            head.append("\tlocal e3=e2:Clone()")
            head.append("\te3:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append("\te3:SetDescription(aux.Stringid(id,1))")
            head.append("\tc:RegisterEffect(e3)")
            head.append("\tlocal e4=Effect.CreateEffect(c)")
            head.append("\te4:SetDescription(aux.Stringid(id,2))")
            head.append("\te4:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append("\te4:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append("\te4:SetProperty(EFFECT_FLAG_DELAY)")
            head.append("\te4:SetCode(EVENT_TO_GRAVE)")
            head.append("\te4:SetRange(LOCATION_GRAVE)")
            head.append("\te4:SetCountLimit(1,id+2)")
            head.append("\te4:SetCondition(s.nm_con4)")
            head.append("\te4:SetCost(s.nm_cost4)")
            head.append("\te4:SetTarget(s.nm_tg4)")
            head.append("\te4:SetOperation(s.nm_op4)")
            head.append("\tc:RegisterEffect(e4)")
            funcs += [
                "function s.nm_filter1(c)",
                "\treturn c:IsRace(RACE_CYBERSE) and c:IsAttribute(ATTRIBUTE_EARTH) and c:IsType(TYPE_RITUAL)",
                "end",
                "function s.nm_tg1(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.nm_filter1,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,0,1,nil)",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_CONFIRM)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.nm_filter1,tp,LOCATION_HAND+LOCATION_ONFIELD+LOCATION_GRAVE,0,1,1,nil)",
                "\tDuel.ConfirmCards(1-tp,g)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                "function s.nm_op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) then",
                "\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
                "function s.nm_filter2(c)",
                f"\treturn c:IsSetCard({ser}) and c:IsType(TYPE_RITUAL) and c:IsType(TYPE_MONSTER) and c:IsAbleToHand()",
                "end",
                "function s.nm_tg2(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.nm_filter2,tp,LOCATION_DECK,0,1,nil) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                "function s.nm_op2(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.nm_filter2,tp,LOCATION_DECK,0,1,1,nil)",
                "\tif g:GetCount()>0 then",
                "\t\tDuel.SendtoHand(g,tp,REASON_EFFECT)",
                "\t\tDuel.ConfirmCards(1-tp,g)",
                "\tend",
                "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\te1:SetType(EFFECT_TYPE_FIELD)",
                "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                "\te1:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                "\te1:SetTargetRange(1,0)",
                "\te1:SetTarget(s.nm_splimit)",
                "\te1:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(e1,tp)",
                "end",
                "function s.nm_splimit(e,c)",
                "\treturn not (c:IsRace(RACE_CYBERSE) and c:IsAttribute(ATTRIBUTE_EARTH)) and c:IsLocation(LOCATION_EXTRA)",
                "end",
                "function s.nm_cfilter4(c,tp)",
                f"\treturn c:IsControler(tp) and c:IsSetCard({ser}) and c:IsType(TYPE_RITUAL) and c:IsType(TYPE_MONSTER)",
                "end",
                "function s.nm_con4(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn not eg:IsContains(e:GetHandler()) and eg:IsExists(s.nm_cfilter4,1,nil,tp)",
                "end",
                "function s.nm_cost4(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.nm_filter4,tp,LOCATION_GRAVE,0,1,nil) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_REMOVE)",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.nm_filter4,tp,LOCATION_GRAVE,0,1,1,nil)",
                "\tDuel.Remove(g,POS_FACEUP,REASON_COST)",
                "end",
                "function s.nm_filter4(c)",
                "\treturn c:IsCode(62201584) and c:IsAbleToRemoveAsCost()",
                "end",
                "function s.nm_tg4(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                "function s.nm_op4(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) then",
                "\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
            ]
            idx += 4
            _skip_rest = True
            continue
        _starlight_shatter = (kind == "trap"
                              and "这个卡名的①的效果1回合只能使用1次" in (query or "")
                              and "从以下效果中选1个适用" in (query or "")
                              and "作为对象的怪兽的等级·属性·种族变成和特殊召唤的怪兽" in (query or ""))
        if _starlight_shatter:
            idx += 1
            i = idx
            ser = _series_code("辉刻") or "0x308"
            head.append(f"\t-- 效果{i}：星辉刻录 时素裂解")
            head.append(f"\tlocal e1=Effect.CreateEffect(c)")
            head.append(f"\te1:SetDescription(aux.Stringid(id,0))")
            head.append(f"\te1:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te1:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\tc:RegisterEffect(e1)")
            head.append(f"\tlocal e2=Effect.CreateEffect(c)")
            head.append(f"\te2:SetDescription(aux.Stringid(id,1))")
            head.append(f"\te2:SetCategory(CATEGORY_NEGATE+CATEGORY_TOHAND)")
            head.append(f"\te2:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te2:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\te2:SetProperty(EFFECT_FLAG_DAMAGE_STEP+EFFECT_FLAG_DAMAGE_CAL+EFFECT_FLAG_CARD_TARGET)")
            head.append(f"\te2:SetCountLimit(1,id)")
            head.append(f"\te2:SetTarget(s.tg1)")
            head.append(f"\te2:SetOperation(s.op1)")
            head.append(f"\tc:RegisterEffect(e2)")
            head.append(f"\tlocal e3=e2:Clone()")
            head.append(f"\te3:SetType(EFFECT_TYPE_QUICK_O)")
            head.append(f"\te3:SetRange(LOCATION_SZONE)")
            head.append(f"\tc:RegisterEffect(e3)")
            funcs += [
                "function s.tgf1(c,e,tp)",
                "\treturn c:IsType(TYPE_MONSTER) and c:IsFaceup() and Duel.IsExistingMatchingCard(s.tgf11,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,nil,e,tp)",
                "\t\tand (aux.NegateMonsterFilter(c) or c:IsAbleToHand())",
                "end",
                "function s.tgf11(c,e,tp)",
                f"\treturn c:IsType(TYPE_MONSTER) and c:IsCanBeSpecialSummoned(e,0,tp,false,false) and c:IsSetCard({ser}) and not c:IsType(TYPE_XYZ)",
                "end",
                "function s.tg1(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                "\tif chkc then return s.tgf1(chkc,e,tp) and chkc:IsOnField() end",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and Duel.IsExistingTarget(s.tgf1,tp,LOCATION_MZONE,LOCATION_MZONE,1,nil,e,tp) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)",
                "\tlocal tc=Duel.SelectTarget(tp,s.tgf1,tp,LOCATION_MZONE,LOCATION_MZONE,1,1,nil,e,tp)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_NEGATE,tc,1,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,tc,1,0,0)",
                "end",
                "function s.op1(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tlocal sc=Duel.SelectMatchingCard(tp,s.tgf11,tp,LOCATION_HAND+LOCATION_GRAVE,0,1,1,nil,e,tp):GetFirst()",
                "\tif Duel.SpecialSummon(sc,0,tp,tp,false,false,POS_FACEUP)>0 and not tc:IsFacedown() and tc:IsRelateToEffect(e) then",
                "\t\tlocal b1=aux.NegateMonsterFilter(tc)",
                "\t\tlocal b2=tc:IsAbleToHand()",
                "\t\tlocal op=0",
                "\t\tif b1 and b2 then op=Duel.SelectOption(tp,aux.Stringid(id,2),aux.Stringid(id,3))",
                "\t\telseif b1 then op=Duel.SelectOption(tp,aux.Stringid(id,2))",
                "\t\telseif b2 then op=Duel.SelectOption(tp,aux.Stringid(id,3))+1",
                "\t\telse return end",
                "\t\tif op==0 then",
                "\t\t\tDuel.NegateRelatedChain(tc,RESET_TURN_SET)",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_CHANGE_LEVEL)",
                "\t\t\te1:SetValue(sc:GetLevel())",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\t\tlocal e2=e1:Clone()",
                "\t\t\te2:SetCode(EFFECT_CHANGE_RACE)",
                "\t\t\te2:SetValue(sc:GetRace())",
                "\t\t\ttc:RegisterEffect(e2)",
                "\t\t\tlocal e3=e2:Clone()",
                "\t\t\te3:SetCode(EFFECT_CHANGE_ATTRIBUTE)",
                "\t\t\te3:SetValue(sc:GetAttribute())",
                "\t\t\ttc:RegisterEffect(e3)",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_DISABLE)",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e1)",
                "\t\t\tlocal e2=Effect.CreateEffect(c)",
                "\t\t\te2:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te2:SetCode(EFFECT_DISABLE_EFFECT)",
                "\t\t\te2:SetValue(RESET_TURN_SET)",
                "\t\t\te2:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\ttc:RegisterEffect(e2)",
                "\t\telse",
                "\t\t\tlocal e1=Effect.CreateEffect(c)",
                "\t\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\t\te1:SetCode(EFFECT_CHANGE_LEVEL)",
                "\t\t\te1:SetValue(tc:GetLevel())",
                "\t\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\t\tsc:RegisterEffect(e1)",
                "\t\t\tlocal e2=e1:Clone()",
                "\t\t\te2:SetCode(EFFECT_CHANGE_RACE)",
                "\t\t\te2:SetValue(tc:GetRace())",
                "\t\t\tsc:RegisterEffect(e2)",
                "\t\t\tlocal e3=e2:Clone()",
                "\t\t\te3:SetCode(EFFECT_CHANGE_ATTRIBUTE)",
                "\t\t\te3:SetValue(tc:GetAttribute())",
                "\t\t\tsc:RegisterEffect(e3)",
                "\t\t\tDuel.SendtoHand(tc,nil,REASON_EFFECT)",
                "\t\t\tDuel.ConfirmCards(tp,tc)",
                "\t\tend",
                "\tend",
                "end",
            ]
            idx += 1
            _skip_rest = True
            continue
        _evenly_matched = (kind == "trap"
                           and "自己场上没有卡存在的场合，这张卡的发动从手卡也能用" in (query or "")
                           and "对方场上的卡数量比自己场上的卡多的场合" in (query or "")
                           and "对方必须选自身场上的卡里侧表示除外" in (query or ""))
        if _evenly_matched:
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：战斗阶段结束时，对方场上卡多于自己时，对方选至相同数量里侧除外")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetCategory(CATEGORY_REMOVE)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\te{i}:SetHintTiming(TIMING_BATTLE_END)")
            head.append(f"\te{i}:SetCondition(s.con{i})")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            head.append(f"\tlocal e{i+1}=Effect.CreateEffect(c)")
            head.append(f"\te{i+1}:SetDescription(aux.Stringid(id,0))")
            head.append(f"\te{i+1}:SetType(EFFECT_TYPE_SINGLE)")
            head.append(f"\te{i+1}:SetCode(EFFECT_TRAP_ACT_IN_HAND)")
            head.append(f"\te{i+1}:SetCondition(s.con{i+1})")
            head.append(f"\tc:RegisterEffect(e{i+1})")
            funcs += [
                f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.GetCurrentPhase()==PHASE_BATTLE",
                "end",
                f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal g=Duel.GetFieldGroup(tp,0,LOCATION_ONFIELD)",
                "\tlocal ct=g:GetCount()-Duel.GetFieldGroupCount(tp,LOCATION_ONFIELD,0)",
                "\tif e:GetHandler():IsLocation(LOCATION_HAND) then ct=ct-1 end",
                "\tif chk==0 then return Duel.IsPlayerCanRemove(1-tp)",
                "\t\tand ct>0 and g:IsExists(Card.IsAbleToRemove,1,nil,1-tp,POS_FACEDOWN,REASON_RULE) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_REMOVE,g,ct,0,0)",
                "end",
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tif not Duel.IsPlayerCanRemove(1-tp) then return end",
                "\tlocal g=Duel.GetFieldGroup(tp,0,LOCATION_ONFIELD)",
                "\tlocal ct=g:GetCount()-Duel.GetFieldGroupCount(tp,LOCATION_ONFIELD,0)",
                "\tif ct>0 then",
                "\t\tDuel.Hint(HINT_SELECTMSG,1-tp,HINTMSG_REMOVE)",
                "\t\tlocal sg=g:FilterSelect(1-tp,Card.IsAbleToRemove,ct,ct,nil,1-tp,POS_FACEDOWN,REASON_RULE)",
                "\t\tDuel.Remove(sg,POS_FACEDOWN,REASON_RULE,1-tp)",
                "\tend",
                "end",
                f"function s.con{i+1}(e)",
                "\treturn Duel.GetFieldGroupCount(e:GetHandlerPlayer(),LOCATION_ONFIELD,0)==0",
                "end",
            ]
            idx += 1
            _skip_rest = True
            continue
        _trap_setturn_devil = (kind == "trap"
                               and "这张卡在盖放的回合也能发动" in (query or "")
                               and "以自己墓地1只「恶魔」怪兽为对象才能发动" in (query or "")
                               and "那个原本攻击力变成2倍" in (query or ""))
        if _trap_setturn_devil:
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：自己场上有「恶魔」怪兽的场合，盖放的回合也能发动")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetDescription(aux.Stringid(id,0))")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_SINGLE)")
            head.append(f"\te{i}:SetCode(EFFECT_TRAP_ACT_IN_SET_TURN)")
            head.append(f"\te{i}:SetProperty(EFFECT_FLAG_SET_AVAILABLE)")
            head.append(f"\te{i}:SetCondition(s.con{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            head.append(f"\tlocal e{i+1}=Effect.CreateEffect(c)")
            head.append(f"\te{i+1}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i+1}:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\tc:RegisterEffect(e{i+1})")
            head.append(f"\t-- 效果{i+2}：墓地「恶魔」怪兽特殊召唤，「恶魔召唤」时原本攻击力翻倍")
            head.append(f"\tlocal e{i+2}=Effect.CreateEffect(c)")
            head.append(f"\te{i+2}:SetDescription(aux.Stringid(id,1))")
            head.append(f"\te{i+2}:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append(f"\te{i+2}:SetType(EFFECT_TYPE_QUICK_O)")
            head.append(f"\te{i+2}:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\te{i+2}:SetRange(LOCATION_SZONE)")
            head.append(f"\te{i+2}:SetProperty(EFFECT_FLAG_CARD_TARGET)")
            head.append(f"\te{i+2}:SetCountLimit(1)")
            head.append(f"\te{i+2}:SetTarget(s.tg{i+2})")
            head.append(f"\te{i+2}:SetOperation(s.op{i+2})")
            head.append(f"\te{i+2}:SetHintTiming(0,TIMING_END_PHASE)")
            head.append(f"\tc:RegisterEffect(e{i+2})")
            funcs += [
                f"function s.con{i}(e)",
                "\treturn Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and c:IsSetCard(0x45) end,e:GetHandlerPlayer(),LOCATION_MZONE,0,1,nil)",
                "end",
                f"function s.f{i+2}_0(c,e,tp)",
                "\treturn c:IsSetCard(0x45) and c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                "end",
                f"function s.tg{i+2}(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                f"\tif chkc then return chkc:IsLocation(LOCATION_GRAVE) and chkc:IsControler(tp) and s.f{i+2}_0(chkc,e,tp) end",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                f"\t\tand Duel.IsExistingTarget(s.f{i+2}_0,tp,LOCATION_GRAVE,0,1,nil,e,tp) end",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                f"\tlocal g=Duel.SelectTarget(tp,s.f{i+2}_0,tp,LOCATION_GRAVE,0,1,1,nil,e,tp)",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,g,1,0,0)",
                "end",
                f"function s.op{i+2}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal tc=Duel.GetFirstTarget()",
                "\tif tc:IsRelateToEffect(e) and Duel.SpecialSummon(tc,0,tp,tp,false,false,POS_FACEUP)~=0",
                "\t\tand tc:IsCode(70781052) then",
                "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                "\t\te1:SetCode(EFFECT_SET_BASE_ATTACK)",
                "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                "\t\te1:SetValue(tc:GetBaseAttack()*2)",
                "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\ttc:RegisterEffect(e1)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _valmonica_choice = (kind in ("spell", "trap")
                             and "从以下效果选1个适用" in (query or "")
                             and "适用的效果由对方来选" in (query or "")
                             and "自己回复500基本分" in (query or "")
                             and "自己受到500伤害" in (query or ""))
        if _valmonica_choice:
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：从以下效果选1个适用（自己灵摆区没有「异响鸣」卡时由对方选）")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetDescription(aux.Stringid(id,0))")
            head.append(f"\te{i}:SetCategory(CATEGORY_RECOVER+CATEGORY_TODECK+CATEGORY_DRAW+CATEGORY_DAMAGE+CATEGORY_SEARCH+CATEGORY_TOHAND)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            if re.search(r"这个卡名的?卡在1回合只能发动1张", query or ""):
                head.append(f"\te{i}:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            funcs += [
                f"function s.f{i}_0(c)",
                "\treturn c:IsSetCard(0x1a3) and c:IsType(TYPE_SPELL+TYPE_TRAP) and c:IsAbleToHand() and not c:IsCode(5605529)",
                "end",
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp,op)",
                "\tif op==nil then",
                "\t\tlocal p=Duel.IsExistingMatchingCard(Card.IsSetCard,tp,LOCATION_PZONE,0,1,nil,0x1a3) and tp or 1-tp",
                "\t\top=aux.SelectFromOptions(p,{true,aux.Stringid(id,1)},{true,aux.Stringid(id,2)})",
                "\tend",
                "\tif op==1 then",
                "\t\tif Duel.Recover(tp,500,REASON_EFFECT)<1 then return end",
                "\t\tlocal g=Duel.GetMatchingGroup(Card.IsAbleToDeck,tp,LOCATION_HAND,0,nil)",
                "\t\tif #g>0 and Duel.IsPlayerCanDraw(tp,2) and Duel.SelectYesNo(tp,aux.Stringid(id,3)) then",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TODECK)",
                "\t\t\tlocal sg=g:Select(tp,1,1,nil)",
                "\t\t\tDuel.HintSelection(sg)",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.SendtoDeck(sg,nil,SEQ_DECKBOTTOM,REASON_EFFECT)",
                "\t\t\tif sg:GetFirst():IsLocation(LOCATION_DECK) then",
                "\t\t\t\tDuel.Draw(tp,2,REASON_EFFECT)",
                "\t\t\tend",
                "\t\tend",
                "\telseif Duel.Damage(tp,500,REASON_EFFECT)>0 then",
                f"\t\tlocal g=Duel.GetMatchingGroup(s.f{i}_0,tp,LOCATION_DECK,0,nil)",
                "\t\tif #g>0 and Duel.SelectYesNo(tp,aux.Stringid(id,4)) then",
                "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                "\t\t\tlocal sg=g:Select(tp,1,1,nil)",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.SendtoHand(sg,nil,REASON_EFFECT)",
                "\t\t\tDuel.ConfirmCards(1-tp,sg)",
                "\t\tend",
                "\tend",
                "end",
            ]
            _skip_rest = True
            continue
        if eff.multi_choice:
            # 3.6.22：多效果选择（「从以下效果（选择/选）1个（发动/适用）」+ ● 选项）→ SelectOption 块
            opts = eff.multi_choice
            idx += 1
            i = idx
            _mt = eff.timing or ""
            _mfull = _mt + (eff.src_text or "") + " ".join(opts)
            if "永续陷阱卡使用的场合" in _mfull and "战斗阶段" in _mfull and len(opts) == 2:
                # 永续陷阱形态的起动选项（16340005）：QUICK_O/FREE_CHAIN/SZONE，选项在 target 里选
                head.append(f"\t-- 效果{i}：永续陷阱形态的选项效果（{len(opts)} 个选项）")
                head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
                head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
                head.append(f"\te{i}:SetType(EFFECT_TYPE_QUICK_O)")
                head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
                head.append(f"\te{i}:SetRange(LOCATION_SZONE)")
                if eff.limit:
                    head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                                else f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
                head.append(f"\te{i}:SetCondition(s.con{i})")
                head.append(f"\te{i}:SetTarget(s.tg{i})")
                head.append(f"\te{i}:SetOperation(s.op{i})")
                head.append(f"\tc:RegisterEffect(e{i})")
                _o2 = opts[1] if len(opts) > 1 else ""
                _fleet_kind = None
                if "魔法" in _o2 and "陷阱" in _o2 and "破坏" in _o2 and "对方场上" in _o2:
                    _fleet_kind = "opp_st"
                elif "当作永续陷阱卡" in _o2 and "手卡" in _o2 and "卡组" in _o2:
                    _fleet_kind = "put_trap"
                elif "墓地" in _o2 and "除外" in _o2 and "回到卡组" in _o2:
                    _fleet_kind = "grave_ret"
                elif "对方场上1张卡破坏" in _o2 and "墓地" in _o2 and "加入手卡" in _o2:
                    _fleet_kind = "opp_destroy_search"
                _filter_funcs = []
                if _fleet_kind == "opp_st":
                    _b2 = "Duel.IsExistingMatchingCard(aux.TRUE,tp,0,LOCATION_SZONE,1,nil)"
                    _cat2 = "CATEGORY_DESTROY"
                    _opinfo2 = []
                    _op2_lines = [
                        "			local g=Duel.SelectMatchingCard(tp,aux.TRUE,tp,0,LOCATION_SZONE,1,1,nil)",
                        "			if #g>0 then",
                        "				Duel.Destroy(g,REASON_EFFECT)",
                        "			end",
                    ]
                elif _fleet_kind == "put_trap":
                    _b2 = f"Duel.IsExistingMatchingCard(s.fleetput{i},tp,LOCATION_HAND+LOCATION_DECK,0,1,nil)"
                    _cat2 = "CATEGORY_DESTROY"
                    _opinfo2 = []
                    _op2_lines = [
                        f"			local g=Duel.SelectMatchingCard(tp,s.fleetput{i},tp,LOCATION_HAND+LOCATION_DECK,0,1,1,nil)",
                        "			local tc=g:GetFirst()",
                        "			if tc then",
                        "				Duel.MoveToField(tc,tp,tp,LOCATION_SZONE,POS_FACEUP,true)",
                        "				local e1=Effect.CreateEffect(c)",
                        "				e1:SetType(EFFECT_TYPE_SINGLE)",
                        "				e1:SetCode(EFFECT_CHANGE_TYPE)",
                        "				e1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                        "				e1:SetValue(TYPE_TRAP+TYPE_CONTINUOUS)",
                        "				e1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                        "				tc:RegisterEffect(e1)",
                        "			end",
                    ]
                    _filter_funcs = [
                        f"function s.fleetput{i}(c)",
                        "	return c:IsSetCard(0x3dce) and c:IsType(TYPE_MONSTER) and not c:IsForbidden()",
                        "end",
                    ]
                elif _fleet_kind == "grave_ret":
                    _b2 = f"Duel.GetMatchingGroupCount(s.fleetret{i},tp,LOCATION_GRAVE+LOCATION_REMOVED,0,nil)>=3"
                    _cat2 = "CATEGORY_DESTROY+CATEGORY_TODECK"
                    _opinfo2 = []
                    _op2_lines = [
                        f"			local g=Duel.SelectMatchingCard(tp,s.fleetret{i},tp,LOCATION_GRAVE+LOCATION_REMOVED,0,3,3,nil)",
                        "			if #g==3 then",
                        "				Duel.SendtoDeck(g,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                        "			end",
                    ]
                    _filter_funcs = [
                        f"function s.fleetret{i}(c)",
                        "	return c:IsSetCard(0x3dce) and c:IsType(TYPE_MONSTER) and c:IsAbleToDeck()",
                        "end",
                    ]
                elif _fleet_kind == "opp_destroy_search":
                    _b2 = "Duel.IsExistingMatchingCard(aux.TRUE,0,LOCATION_ONFIELD,LOCATION_ONFIELD,1,nil)"
                    _cat2 = "CATEGORY_DESTROY+CATEGORY_TOHAND"
                    _opinfo2 = []
                    _op2_lines = [
                        "			local g=Duel.SelectMatchingCard(tp,aux.TRUE,tp,0,LOCATION_ONFIELD,1,1,nil)",
                        "			if #g>0 then",
                        "				Duel.Destroy(g,REASON_EFFECT)",
                        "			end",
                        f"			local h=Duel.SelectMatchingCard(tp,s.fleetgr{i},tp,LOCATION_GRAVE,0,0,1,nil)",
                        "			if #h>0 then",
                        "				Duel.SendtoHand(h,nil,REASON_EFFECT)",
                        "			end",
                    ]
                    _filter_funcs = [
                        f"function s.fleetgr{i}(c)",
                        "	return c:IsSetCard(0x3dce) and c:IsType(TYPE_MONSTER) and c:IsAbleToHand()",
                        "end",
                    ]
                else:
                    _b2 = "Duel.IsPlayerCanDraw(tp,1)"
                    _cat2 = "CATEGORY_DESTROY+CATEGORY_DRAW"
                    _opinfo2 = ["		Duel.SetOperationInfo(0,CATEGORY_DRAW,nil,0,tp,1)"]
                    _op2_lines = ["			Duel.Draw(tp,1,REASON_EFFECT)"]
                funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\tlocal c=e:GetHandler()",
                          "\tlocal ph=Duel.GetCurrentPhase()",
                          "\treturn c:IsType(TYPE_TRAP) and c:IsType(TYPE_CONTINUOUS)",
                          "\t\tand ((ph==PHASE_MAIN1 or ph==PHASE_MAIN2) or (ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE))",
                          "end",
                          f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                          "\tlocal c=e:GetHandler()",
                          "\tlocal b1=c:IsCanBeSpecialSummoned(e,0,tp,false,false)",
                          "\tlocal b2=" + _b2,
                          "\tif chk==0 then return b1 or b2 end",
                          "\tlocal op=0",
                          "\tif b1 and b2 then",
                          f"\t\top=Duel.SelectOption(tp,aux.Stringid(id,{i}),aux.Stringid(id,{i+1}))",
                          "\telseif b1 then",
                          "\t\top=0",
                          "\telse",
                          "\t\top=1",
                          "\tend",
                          "\te:SetLabel(op)",
                          "\tif op==0 then",
                          "\t\te:SetCategory(CATEGORY_SPECIAL_SUMMON)",
                          "\t\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,0,0)",
                          "\telse",
                          f"\t\te:SetCategory({_cat2})",
                          "\t\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,c,1,0,0)",
                          ] + _opinfo2 + [
                          "\tend",
                          "end",
                          f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\tlocal c=e:GetHandler()",
                          "\tif e:GetLabel()==0 then",
                          "\t\tif c:IsRelateToEffect(e) then",
                          "\t\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                          "\t\tend",
                          "\telse",
                          "\t\tif c:IsRelateToEffect(e) then",
                          "\t\t\tDuel.Destroy(c,REASON_EFFECT)"] + _op2_lines + [
                          "\t\tend",
                          "\tend",
                          "end"] + _filter_funcs
                continue
            _trigger = None
            _quick = None
            if _mt and kind not in ("spell", "trap"):
                _codes = [c for kw, _, c, _, _ in TIMINGS if kw in _mt]
                if _codes:
                    _trigger = _codes[0]
                elif "效果发动时" in _mt:
                    # 3.6.29：「卡的效果发动时」不在 TIMINGS 表里，走 timing_rules → QUICK_O+EVENT_CHAINING
                    _quick = ("EFFECT_TYPE_QUICK_O", "EVENT_CHAINING")
            _mcats = _multi_categories(opts)
            _mtext = (eff.timing or "") + (eff.src_text or "") + " ".join(opts)
            _mdmg = bool(re.search(r"伤害步骤(?:也)?(?:能|可以)发动", query or ""))
            if _quick:
                head.append(f"\t-- 效果{i}：从以下效果选择1个发动（{len(opts)} 个选项）")
                head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
                if _mcats:
                    head.append(f"\te{i}:SetCategory({_mcats})")
                head.append(f"\te{i}:SetType({_quick[0]})")
                head.append(f"\te{i}:SetCode({_quick[1]})")
                if eff.limit:
                    head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                                else f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
                head.append(f"\te{i}:SetTarget(s.tg{i})")
                head.append(f"\te{i}:SetOperation(s.op{i})")
                head.append(f"\tc:RegisterEffect(e{i})")
            elif _trigger:
                # 触发式多选项（怪兽：「召唤·特殊召唤的场合或者被解放的场合…从以下效果选1个适用」）
                _evs = []
                _all = _mt + " " + (query or "")
                if "召唤·特殊召唤" in _all:
                    _evs += ["EVENT_SUMMON_SUCCESS", "EVENT_SPSUMMON_SUCCESS"]
                if ("被解放" in _all and "不能被解放" not in (query or "")
                        and "不会被解放" not in (query or "")):
                    _evs.append("EVENT_RELEASE")
                _evs = list(dict.fromkeys(_evs)) or [_trigger]
                head.append(f"\t-- 效果{i}：从以下效果选择1个适用（{len(opts)} 个选项）")
                head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
                head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
                if _mcats:
                    head.append(f"\te{i}:SetCategory({_mcats})")
                head.append(f"\te{i}:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O)")
                head.append(f"\te{i}:SetCode({_evs[0]})")
                _mprop = "EFFECT_FLAG_DELAY" + ("+EFFECT_FLAG_DAMAGE_STEP" if _mdmg else "")
                head.append(f"\te{i}:SetProperty({_mprop})")
                if eff.limit:
                    head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                                else f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
                head.append(f"\te{i}:SetRange(LOCATION_MZONE)")
                head.append(f"\te{i}:SetTarget(s.tg{i})")
                head.append(f"\te{i}:SetOperation(s.op{i})")
                head.append(f"\tc:RegisterEffect(e{i})")
                # 克隆必须放在 SetTarget/SetOperation 之后：Clone 复制的是调用当下的字段，
                # 之前先 Clone 会得到没有 Target/Operation 的空效果，AI 永远不发动（13500613）。
                for _oc, _suf in zip(_evs[1:], ("b", "c", "d")):
                    head.append(f"\tlocal e{i}{_suf}=e{i}:Clone()")
                    head.append(f"\te{i}{_suf}:SetCode({_oc})")
                    head.append(f"\tc:RegisterEffect(e{i}{_suf})")
            else:
                # 怪兽的多选段在没有可识别时点时是起动效果（旧代码统一写 ACTIVATE，怪兽挂不上）
                head.append(f"\t-- 效果{i}：从以下效果选择1个发动（{len(opts)} 个选项）")
                head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
                if _mcats:
                    head.append(f"\te{i}:SetCategory({_mcats})")
                if kind in ("spell", "trap"):
                    head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
                    head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
                    if eff.limit:
                        head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                                    else f"\te{i}:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
                else:
                    head.append(f"\te{i}:SetType(EFFECT_TYPE_IGNITION)")
                    head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
                    head.append(f"\te{i}:SetRange(LOCATION_MZONE)")
                    if eff.limit:
                        head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                                    else f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
                head.append(f"\te{i}:SetTarget(s.tg{i})")
                head.append(f"\te{i}:SetOperation(s.op{i})")
                head.append(f"\tc:RegisterEffect(e{i})")
            funcs.append(f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)")
            _checks = [_opt_check(o) for o in opts]
            # 官方「从以下效果选择1个发动」的魔陷通常在 target（chk==1）里用
            # aux.SelectFromOptions 选好并存 label；「选1个适用」等结算时才选。按原文区分，
            # 避免把结算选择的卡型提前弹出 SELECT_OPTION（13510027/13510028）。
            _sel_tg = (kind in ("spell", "trap") and bool(re.search(
                r"从以下(?:效果)?(?:中)?(?:选择|选)\s*1\s*(?:个|项)(?:才能)?发动",
                (eff.src_text or "") + (query or ""))))
            if _sel_tg:
                for k2, ck in enumerate(_checks):
                    funcs.append(f"\tlocal b{k2 + 1}={ck}")
                funcs.append("\tif chk==0 then return " + " or ".join(
                    f"b{k2 + 1}" for k2 in range(len(opts))) + " end")
                funcs.append("\tlocal ops={}")
                funcs.append("\tlocal cands={}")
                for k2 in range(len(opts)):
                    funcs.append(f"\tif b{k2 + 1} then ops[#ops+1]=aux.Stringid(id,{k2 + 1}); cands[#cands+1]={k2} end")
                funcs.append("\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_EFFECT)")
                funcs.append("\tlocal sel=Duel.SelectOption(tp,table.unpack(ops))")
                funcs.append("\te:SetLabel(cands[sel+1] or 0)")
                funcs.append("end")
                funcs.append(f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)")
                funcs.append("\tlocal c=e:GetHandler()")
                funcs.append("\tlocal op=e:GetLabel()")
                for k2, o in enumerate(opts):
                    kw = "if" if k2 == 0 else "elseif"
                    funcs.append(f"\t{kw} op=={k2} then")
                    funcs.append(_multi_op_body(o))
                funcs.append("\tend")
                funcs.append("end")
                continue
            funcs.append("\tif chk==0 then return " + " or ".join(_checks) + " end")
            funcs.append("end")
            funcs.append(f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)")
            # 3.6.26：选项必须在结算时（operation）弹出；target 只判条件——
            # target 在连锁构建时调用，放这里会让 SELECT_OPTION 提前出现（与官方错位）
            funcs.append("\tlocal c=e:GetHandler()")
            funcs.append("\tlocal ops={}")
            funcs.append("\tlocal cands={}")
            for k2, o in enumerate(opts):
                # 主效果描述占 str0；选项 detail 从 str1 开始，与官方 SelectFromOptions 对齐。
                funcs.append(f"\tif {_checks[k2]} then ops[#ops+1]=aux.Stringid(id,{k2 + 1}); cands[#cands+1]={k2} end")
            funcs.append("\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_EFFECT)")
            funcs.append("\tlocal sel=Duel.SelectOption(tp,table.unpack(ops))")
            funcs.append("\tlocal op=cands[sel+1] or 0")
            for k2, o in enumerate(opts):
                kw = "if" if k2 == 0 else "elseif"
                funcs.append(f"\t{kw} op=={k2} then")
                funcs.append(_multi_op_body(o))
            funcs.append("\tend")
            funcs.append("end")
            continue
        _gt = (eff.timing or "") + (eff.src_text or "") + "".join(s.raw for s in steps)
        if kind not in ("spell", "trap") and "在墓地存在" in _gt and "等级上升1星" in _gt:
            # 「这张卡在墓地存在，…的场合发动。那只/那些怪兽的等级上升1星。」
            # 官方是 FIELD+TRIGGER_F 墓地效果，用 窗口事件 筛选并给指定怪兽挂 UPDATE_LEVEL。
            key, code, kind_k = None, None, None
            if "被选择作为攻击对象" in _gt:
                key, code, kind_k = "attack_target", "EVENT_BE_BATTLE_TARGET", "single_tp"
            elif "攻击宣言时" in _gt:
                key, code, kind_k = "attacker", "EVENT_ATTACK_ANNOUNCE", "single_attacker"
            elif "表示形式变更" in _gt:
                key, code, kind_k = "poschange", "EVENT_CHANGE_POS", "group_fiend"
            elif "怪兽区域" in _gt and "移动" in _gt:
                key, code, kind_k = "move", "EVENT_MOVE", "group_move"
            elif "战斗伤害" in _gt:
                key, code, kind_k = "battle_damage", "EVENT_BATTLE_DAMAGE", "group_battle"
            elif "召唤" in _gt:
                key, code, kind_k = "summon", "EVENT_SUMMON_SUCCESS", "group_summon"
            if key:
                idx += 1
                i = idx
                head.append(f"\t-- 效果{i}：{_one_line(eff.timing or '墓地触发')}，等级上升")
                head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
                head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
                head.append(f"\te{i}:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_F)")
                head.append(f"\te{i}:SetCode({code})")
                head.append(f"\te{i}:SetRange(LOCATION_GRAVE)")
                head.append(f"\te{i}:SetCondition(s.con{i})")
                head.append(f"\te{i}:SetOperation(s.op{i})")
                head.append(f"\tc:RegisterEffect(e{i})")
                if kind_k in ("group_fiend", "group_move"):
                    if kind_k == "group_fiend":
                        fbody = "return c:IsFaceup() and c:IsRace(RACE_FIEND) and c:IsLevelAbove(1)"
                    else:
                        fbody = ("return c:IsPreviousLocation(LOCATION_MZONE) and c:IsLocation(LOCATION_MZONE) "
                                 "and (c:GetPreviousSequence()~=c:GetSequence() or c:GetPreviousControler()~=c:GetControler()) "
                                 "and c:IsLevelAbove(1)")
                    funcs += [f"function s.lvf{i}(c)", "\t" + fbody, "end",
                              f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                              f"\treturn eg:IsExists(s.lvf{i},1,nil)", "end",
                              f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                              f"\tlocal mg=eg:Filter(s.lvf{i},nil)",
                              "\tlocal tc=mg:GetFirst()",
                              "\twhile tc do",
                              "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                              "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                              "\t\te1:SetCode(EFFECT_UPDATE_LEVEL)",
                              "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                              "\t\te1:SetValue(1)",
                              "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                              "\t\ttc:RegisterEffect(e1)",
                              "\t\ttc=mg:GetNext()",
                              "\tend", "end"]
                elif kind_k == "single_tp":
                    funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                              "\tlocal tc=Duel.GetAttackTarget()",
                              "\treturn tc and tc:IsControler(tp) and tc:IsRace(RACE_FIEND) and tc:IsLevelAbove(1)", "end",
                              f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                              "\tlocal tc=Duel.GetAttackTarget()",
                              "\tif tc then",
                              "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                              "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                              "\t\te1:SetCode(EFFECT_UPDATE_LEVEL)",
                              "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                              "\t\te1:SetValue(1)",
                              "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                              "\t\ttc:RegisterEffect(e1)",
                              "\tend", "end"]
                elif kind_k == "single_attacker":
                    funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                              "\tlocal tc=Duel.GetAttacker()",
                              "\treturn tc and tc:IsFaceup() and tc:IsRace(RACE_FIEND) and tc:IsLevelAbove(1)", "end",
                              f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                              "\tlocal tc=Duel.GetAttacker()",
                              "\tif tc then",
                              "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                              "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                              "\t\te1:SetCode(EFFECT_UPDATE_LEVEL)",
                              "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                              "\t\te1:SetValue(1)",
                              "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                              "\t\ttc:RegisterEffect(e1)",
                              "\tend", "end"]
                else:
                    cond_line = ("\tlocal tc=eg:GetFirst()\n\treturn ep~=tp and tc:IsControler(tp) "
                                 "and tc:IsRace(RACE_FIEND) and tc:IsLevelAbove(1)") if kind_k == "group_battle" else (
                                 "\tlocal tc=eg:GetFirst()\n\treturn ep==tp and tc:IsRace(RACE_FIEND) and tc:IsLevelAbove(1)")
                    funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)"] + cond_line.split("\n") + ["end",
                              f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                              "\tlocal tc=eg:GetFirst()",
                              "\tif tc then",
                              "\t\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                              "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                              "\t\te1:SetCode(EFFECT_UPDATE_LEVEL)",
                              "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                              "\t\te1:SetValue(1)",
                              "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                              "\t\ttc:RegisterEffect(e1)",
                              "\tend", "end"]
                continue
        if eff.change_code and not steps:
            nm, ccode, rng = eff.change_code
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：卡名当作「{_one_line(nm)}」使用")
            # 与 aux.EnableChangeCode 等价展开；当前评测环境的 aux 没有该函数。
            # 未写区域时不设 SetRange，保留“规则上也当作”的全区域语义。
            head += [f"\tlocal e{i}=Effect.CreateEffect(c)",
                     f"\te{i}:SetType(EFFECT_TYPE_SINGLE)",
                     f"\te{i}:SetCode(EFFECT_ADD_CODE)",
                     f"\te{i}:SetProperty(EFFECT_FLAG_CANNOT_DISABLE+EFFECT_FLAG_UNCOPYABLE)"]
            if rng:
                head.append(f"\te{i}:SetRange({rng})")
            head += [f"\te{i}:SetValue({ccode})", f"\tc:RegisterEffect(e{i})"]
            continue
        seg_text = (eff.src_text or "") + "".join(s.raw for s in eff.steps)
        if not seg_text.strip() and eff.cost:
            # 只识别出代价的段（如「作为代替把…取除」）：「作为代替」在代价切分前被丢掉了，回原文里找
            seg_text = eff.cost[0] + (" 作为代替" if "作为代替" in query else "")
        if "作为代替" in seg_text:
            # 3.6.10：破坏代替（EFFECT_DESTROY_SUBSTITUTE）；支付方式（取除素材/送墓）暂不展开
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：破坏代替")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_SINGLE)")
            head.append(f"\te{i}:SetProperty(EFFECT_FLAG_SINGLE_RANGE)")
            head.append(f"\te{i}:SetRange(LOCATION_MZONE)")
            head.append(f"\te{i}:SetCode(EFFECT_DESTROY_SUBSTITUTE)")
            head.append(f"\te{i}:SetValue(REASON_BATTLE+REASON_EFFECT)")
            head.append(f"\tc:RegisterEffect(e{i})")
            continue
        _seg_s = (eff.src_text or "") + "".join(s.raw for s in eff.steps)
        if kind not in ("spell", "trap") and "这张卡从手卡特殊召唤" in _seg_s and "作为对象的怪兽的等级上升" in _seg_s:
            _qn = re.search(r"[「『“\"]([^」』”\"]+)[」』”\"]的卡名记述", _seg_s)
            _qlvl = re.search(r"作为对象的怪兽的等级上升(\d+)星", _seg_s)
            _qcode = _card_code(_qn.group(1)) if _qn else None
            if _qcode and _qlvl:
                idx += 1
                i = idx
                _qlv = _qlvl.group(1)
                head.append(f"\t-- 效果{i}：手卡特殊召唤")
                head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
                head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
                head.append(f"\te{i}:SetCategory(CATEGORY_SPECIAL_SUMMON)")
                head.append(f"\te{i}:SetType(EFFECT_TYPE_IGNITION)")
                head.append(f"\te{i}:SetRange(LOCATION_HAND)")
                head.append(f"\te{i}:SetProperty(EFFECT_FLAG_CARD_TARGET)")
                head.append(f"\te{i}:SetTarget(s.tg{i})")
                head.append(f"\te{i}:SetOperation(s.op{i})")
                head.append(f"\tc:RegisterEffect(e{i})")
                funcs += [f"function s.f{i}_0(c)",
                          f"\treturn c:IsFaceup() and aux.IsCodeListed(c,{_qcode}) and c:IsLevelAbove(1)",
                          "end",
                          f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk,chkc)",
                          "\tlocal c=e:GetHandler()",
                          f"\tif chkc then return chkc:IsLocation(LOCATION_MZONE) and chkc:IsControler(tp) and s.f{i}_0(chkc) end",
                          f"\tif chk==0 then return c:IsCanBeSpecialSummoned(e,0,tp,false,false) and Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and Duel.IsExistingTarget(s.f{i}_0,tp,LOCATION_MZONE,0,1,nil) end",
                          f"\tDuel.Hint(HINT_SELECTMSG,tp,aux.Stringid(id,{i + 1}))",
                          f"\tDuel.SelectTarget(tp,s.f{i}_0,tp,LOCATION_MZONE,0,1,1,nil)",
                          "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,c,1,0,0)",
                          "end",
                          f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\tlocal c=e:GetHandler()",
                          "\tlocal tc=Duel.GetFirstTarget()",
                          "\tif c:IsRelateToEffect(e) and Duel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                          "\t\tand tc:IsFaceup() and tc:IsRelateToEffect(e) then",
                          "\t\tlocal e1=Effect.CreateEffect(c)",
                          "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                          "\t\te1:SetCode(EFFECT_UPDATE_LEVEL)",
                          "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                          f"\t\te1:SetValue({_qlv})",
                          "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                          "\t\ttc:RegisterEffect(e1)",
                          "\tend",
                          "end"]
                continue
        if not steps and _STATIC_SKIP_RE.search(seg_text or query):
            # 3.6.10：抗性/被动句不单独生成效果块（header 静态标记已表达）
            head.append(f"\t-- {_one_line(eff.timing or '静态抗性')}：抗性由 header 静态标记表达，跳过")
            continue
        _reveal_choose = (kind == "spell" and re.search(
            r"把自己的墓地·除外状态的(\d+)只「([^」]+)」或者有那个卡名记述的怪兽给对方观看（同名卡最多1张）"
            r"[^。]*?对方从那之中选1张。那1张卡加入自己手卡，剩余回到卡组", query or ""))
        if _reveal_choose:
            idx += 1
            i = idx
            _rn = int(_reveal_choose.group(1))
            _rcode = _card_code(_reveal_choose.group(2))
            head.append(f"\t-- 效果{i}：从墓地·除外选{_rn}只给对方观看，对方选1张加入手卡，其余回卡组")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetCategory(CATEGORY_TOHAND)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            if re.search(r"这个卡名的卡在1回合只能发动1张", query or ""):
                head.append(f"\te{i}:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            funcs += [
                f"function s.f{i}_0(c)",
                f"\treturn (c:IsFaceup() or c:IsLocation(LOCATION_GRAVE)) and "
                f"(c:IsCode({_rcode}) or aux.IsCodeListed(c,{_rcode})) and c:IsType(TYPE_MONSTER) "
                "and c:IsAbleToHand() and c:IsAbleToDeck()",
                "end",
                f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then",
                f"\t\tlocal g=Duel.GetMatchingGroup(s.f{i}_0,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,nil)",
                f"\t\treturn g:GetClassCount(Card.GetCode)>={_rn}",
                "\tend",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_GRAVE+LOCATION_REMOVED)",
                "end",
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                f"\tlocal g=Duel.GetMatchingGroup(s.f{i}_0,tp,LOCATION_GRAVE+LOCATION_REMOVED,0,nil)",
                f"\tif g:GetClassCount(Card.GetCode)>={_rn} then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_CONFIRM)",
                f"\t\tlocal sg=g:SelectSubGroup(tp,aux.dncheck,false,{_rn},{_rn})",
                "\t\tDuel.ConfirmCards(1-tp,sg)",
                "\t\tDuel.Hint(HINT_SELECTMSG,1-tp,HINTMSG_ATOHAND)",
                "\t\tlocal tc=sg:Select(1-tp,1,1,nil):GetFirst()",
                "\t\ttc:SetStatus(STATUS_TO_HAND_WITHOUT_CONFIRM,true)",
                "\t\tDuel.SendtoHand(tc,nil,REASON_EFFECT)",
                "\t\tsg:RemoveCard(tc)",
                "\t\tDuel.SendtoDeck(sg,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)",
                "\tend",
                "end",
            ]
            continue
        _reveal_series_search = (kind == "effect"
                                 and "选自己手卡1只「" in (query or "")
                                 and "给对方确认才能发动。从卡组把那张卡的同名卡以外的1张" in (query or "")
                                 and "那只怪兽特殊召唤" in (query or ""))
        if _reveal_series_search:
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：确认手卡本家怪兽，检索同名以外本家卡，特召被确认的怪兽")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetCategory(CATEGORY_SEARCH+CATEGORY_TOHAND+CATEGORY_SPECIAL_SUMMON)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_IGNITION)")
            head.append(f"\te{i}:SetRange(LOCATION_MZONE)")
            head.append(f"\te{i}:SetCountLimit(1,id+1000)")
            head.append(f"\te{i}:SetCost(s.cost{i})")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            head.append(f"\t-- 效果{i+1}：墓地存在，本家炎属性·机械族召唤·特殊召唤成功时自我特召")
            head.append(f"\tlocal e{i+1}=Effect.CreateEffect(c)")
            head.append(f"\te{i+1}:SetDescription(aux.Stringid(id,0))")
            head.append(f"\te{i+1}:SetCategory(CATEGORY_SPECIAL_SUMMON)")
            head.append(f"\te{i+1}:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O)")
            head.append(f"\te{i+1}:SetProperty(EFFECT_FLAG_DELAY)")
            head.append(f"\te{i+1}:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append(f"\te{i+1}:SetRange(LOCATION_GRAVE)")
            head.append(f"\te{i+1}:SetCountLimit(1,id)")
            head.append(f"\te{i+1}:SetCondition(s.con{i+1})")
            head.append(f"\te{i+1}:SetTarget(s.tg{i+1})")
            head.append(f"\te{i+1}:SetOperation(s.op{i+1})")
            head.append(f"\tc:RegisterEffect(e{i+1})")
            head.append(f"\tlocal e{i+2}=e{i+1}:Clone()")
            head.append(f"\te{i+2}:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append(f"\tc:RegisterEffect(e{i+2})")
            funcs += [
                f"function s.f{i}_0(c,code)",
                "\treturn c:IsSetCard(0x304) and not c:IsCode(code) and c:IsAbleToHand()",
                "end",
                f"function s.f{i}_1(c,tp)",
                "\treturn c:IsSetCard(0x304) and c:IsType(TYPE_MONSTER) and not c:IsPublic()",
                f"\t\tand Duel.IsExistingMatchingCard(s.f{i}_0,tp,LOCATION_DECK,0,1,nil,c:GetCode())",
                "end",
                f"function s.cost{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsExistingMatchingCard(s.f" + str(i) + "_1,tp,LOCATION_HAND,0,1,nil,tp) end",
                "\tlocal g=Duel.SelectMatchingCard(tp,s.f" + str(i) + "_1,tp,LOCATION_HAND,0,1,1,nil,tp)",
                "\te:SetLabelObject(g:GetFirst())",
                "\tDuel.ConfirmCards(1-tp,g)",
                "\tDuel.ShuffleHand(tp)",
                "end",
                f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return true end",
                "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,LOCATION_DECK)",
                "end",
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal spc=e:GetLabelObject()",
                "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                f"\tlocal g=Duel.SelectMatchingCard(tp,s.f{i}_0,tp,LOCATION_DECK,0,1,1,nil,spc:GetCode())",
                "\tif g:GetCount()>0 then",
                "\t\tif Duel.SendtoHand(g,nil,REASON_EFFECT)>0 then",
                "\t\t\tDuel.ConfirmCards(1-tp,g)",
                "\t\t\tDuel.SpecialSummon(spc,0,tp,tp,false,false,POS_FACEUP)",
                "\t\tend",
                "\tend",
                "end",
                f"function s.con{i+1}(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(function(c,tp) return c:IsFaceup() and c:IsAttribute(ATTRIBUTE_FIRE) "
                "and c:IsRace(RACE_MACHINE) and c:GetSummonPlayer()==tp end,1,nil,tp)",
                "end",
                f"function s.tg{i+1}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                "\t\tand e:GetHandler():IsCanBeSpecialSummoned(e,0,tp,false,false,POS_FACEUP) end",
                "\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,e:GetHandler(),1,0,0)",
                "end",
                f"function s.op{i+1}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) then",
                "\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                "\tend",
                "end",
            ]
            idx += 2
            _skip_rest = True
            continue
        _devil_thunder = (kind == "spell" and "作为这张卡的发动时的效果处理，可以把对方场上1张卡破坏" in (query or "")
                          and "每次自己把「恶魔召唤」召唤·特殊召唤，给与对方300伤害" in (query or "")
                          and "自己场上有「恶魔」怪兽存在的场合，自己主要阶段才能发动。墓地的这张卡在自己场上盖放" in (query or ""))
        if _devil_thunder:
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：发动时可选破坏对方场上1张卡")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetCategory(CATEGORY_DESTROY)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            head.append(f"\t-- 效果{i+1}：「恶魔召唤」召唤·特殊召唤成功时给与对方伤害")
            head.append(f"\tlocal e{i+1}=Effect.CreateEffect(c)")
            head.append(f"\te{i+1}:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)")
            head.append(f"\te{i+1}:SetCode(EVENT_SUMMON_SUCCESS)")
            head.append(f"\te{i+1}:SetProperty(EFFECT_FLAG_DELAY)")
            head.append(f"\te{i+1}:SetRange(LOCATION_SZONE)")
            head.append(f"\te{i+1}:SetCondition(s.con{i+1})")
            head.append(f"\te{i+1}:SetOperation(s.op{i+1})")
            head.append(f"\tc:RegisterEffect(e{i+1})")
            head.append(f"\tlocal e{i+2}=e{i+1}:Clone()")
            head.append(f"\te{i+2}:SetCode(EVENT_SPSUMMON_SUCCESS)")
            head.append(f"\tc:RegisterEffect(e{i+2})")
            head.append(f"\t-- 效果{i+3}：墓地存在，自己场上有「恶魔」怪兽的场合盖放")
            head.append(f"\tlocal e{i+3}=Effect.CreateEffect(c)")
            head.append(f"\te{i+3}:SetDescription(aux.Stringid(id,1))")
            head.append(f"\te{i+3}:SetType(EFFECT_TYPE_IGNITION)")
            head.append(f"\te{i+3}:SetRange(LOCATION_GRAVE)")
            head.append(f"\te{i+3}:SetCountLimit(1,id)")
            head.append(f"\te{i+3}:SetCondition(s.con{i+3})")
            head.append(f"\te{i+3}:SetTarget(s.tg{i+3})")
            head.append(f"\te{i+3}:SetOperation(s.op{i+3})")
            head.append(f"\tc:RegisterEffect(e{i+3})")
            funcs += [
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal mg=Duel.GetFieldGroup(tp,0,LOCATION_ONFIELD)",
                "\tif #mg>0 and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
                "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DESTROY)",
                "\t\tlocal sg=mg:Select(tp,1,1,nil)",
                "\t\tDuel.HintSelection(sg)",
                "\t\tDuel.Destroy(sg,REASON_EFFECT)",
                "\tend",
                "end",
                f"function s.con{i+1}(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn eg:IsExists(function(c,tp) return c:IsFaceup() and c:IsSummonPlayer(tp) and c:IsCode(70781052) end,1,nil,tp)",
                "end",
                f"function s.op{i+1}(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_CARD,0,id)",
                "\tDuel.Damage(1-tp,600,REASON_EFFECT)",
                "end",
                f"function s.con{i+3}(e,tp,eg,ep,ev,re,r,rp)",
                "\treturn Duel.IsExistingMatchingCard(function(c) return c:IsFaceup() and c:IsSetCard(0x45) end,tp,LOCATION_MZONE,0,1,nil)",
                "end",
                f"function s.tg{i+3}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tlocal c=e:GetHandler()",
                "\tif chk==0 then return c:IsSSetable() end",
                "\tDuel.SetOperationInfo(0,CATEGORY_LEAVE_GRAVE,c,1,0,0)",
                "end",
                f"function s.op{i+3}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal c=e:GetHandler()",
                "\tif c:IsRelateToEffect(e) and aux.NecroValleyFilter()(c) then Duel.SSet(tp,c) end",
                "end",
            ]
            idx += 3
            _skip_rest = True
            continue
        _gy_reverse = (kind in ("spell", "trap") and re.search(
            r"自己墓地的怪兽是(\d+)只以上的场合才能发动。双方墓地的卡全部回到持有者卡组。"
            r"那之后，自己抽1张，给双方确认。那张卡是「([^」]+)」的场合，对方场上的卡全部送去墓地",
            query or ""))
        if _gy_reverse:
            idx += 1
            i = idx
            _gn = int(_gy_reverse.group(1))
            _gcode = _card_code(_gy_reverse.group(2))
            head.append(f"\t-- 效果{i}：自己墓地有{_gn}只以上怪兽的场合，双方墓地回卡组，抽1确认，特定卡时送对方全场进墓地")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetCategory(CATEGORY_TODECK+CATEGORY_DRAW+CATEGORY_TOGRAVE)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            if re.search(r"这个卡名的卡在1回合只能发动1张", query or ""):
                head.append(f"\te{i}:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
            head.append(f"\te{i}:SetCondition(s.con{i})")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            head.append(f"\te{i}:SetHintTiming(0,TIMING_DRAW_PHASE)")
            funcs += [
                f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                f"\treturn Duel.IsExistingMatchingCard(Card.IsType,tp,LOCATION_GRAVE,0,{_gn},nil,TYPE_MONSTER)",
                "end",
                f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                "\tif chk==0 then return Duel.IsPlayerCanDraw(tp,1)",
                "\t\tand Duel.IsExistingMatchingCard(Card.IsAbleToDeck,tp,LOCATION_GRAVE,LOCATION_GRAVE,1,nil) end",
                "\tlocal g=Duel.GetMatchingGroup(Card.IsAbleToDeck,tp,LOCATION_GRAVE,LOCATION_GRAVE,nil)",
                "\tDuel.SetOperationInfo(0,CATEGORY_TODECK,g,#g,0,0)",
                "\tDuel.SetOperationInfo(0,CATEGORY_DRAW,nil,0,tp,1)",
                "end",
                f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal g=Duel.GetMatchingGroup(Card.IsAbleToDeck,tp,LOCATION_GRAVE,LOCATION_GRAVE,nil)",
                "\tif #g>0 and Duel.SendtoDeck(g,nil,SEQ_DECKSHUFFLE,REASON_EFFECT)>0 then",
                "\t\tlocal og=Duel.GetOperatedGroup()",
                "\t\tif og:IsExists(function(c) return c:IsControler(tp) and c:IsLocation(LOCATION_DECK) end,1,nil) then",
                "\t\t\tDuel.ShuffleDeck(tp)",
                "\t\tend",
                "\t\tif og:IsExists(function(c) return c:IsControler(1-tp) and c:IsLocation(LOCATION_DECK) end,1,nil) then",
                "\t\t\tDuel.ShuffleDeck(1-tp)",
                "\t\tend",
                "\t\tif Duel.IsPlayerCanDraw(tp,1) then",
                "\t\t\tlocal tc=Duel.GetDecktopGroup(tp,1):GetFirst()",
                "\t\t\tDuel.BreakEffect()",
                "\t\t\tDuel.Draw(tp,1,REASON_EFFECT)",
                "\t\t\tDuel.ConfirmCards(1-tp,tc)",
                f"\t\t\tif tc:IsCode({_gcode}) then",
                "\t\t\t\tlocal mg=Duel.GetFieldGroup(tp,0,LOCATION_ONFIELD)",
                "\t\t\t\tDuel.SendtoGrave(mg,REASON_EFFECT)",
                "\t\t\tend",
                "\t\t\tDuel.ShuffleHand(tp)",
                "\t\tend",
                "\tend",
                "end",
            ]
            continue
        if not steps:
            # 整段都识别不出动作时不要把这一段悄悄丢掉：留痕，用户才知道少了哪条效果
            head.append(f"\t-- 未能识别动作，已跳过：{_one_line(eff.timing or '（无时点）')}")
            continue
        _equip_destroy = (kind == "trap" and len(steps) == 1
                          and re.search(r"场上的装备卡(?:全部|所有)?破坏", steps[0].raw or ""))
        if _equip_destroy:
            idx += 1
            i = idx
            head.append(f"\t-- 效果{i}：破坏场上的全部装备卡")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetCategory(CATEGORY_DESTROY)")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_FREE_CHAIN)")
            head.append(f"\te{i}:SetHintTiming(0,TIMING_EQUIP)")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            funcs += [f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                      "\tlocal c=e:GetHandler()",
                      "\tif chk==0 then return Duel.IsExistingMatchingCard(Card.IsType,tp,LOCATION_SZONE,LOCATION_SZONE,1,c,TYPE_EQUIP) end",
                      "\tlocal g=Duel.GetMatchingGroup(Card.IsType,tp,LOCATION_SZONE,LOCATION_SZONE,c,TYPE_EQUIP)",
                      "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,g,g:GetCount(),0,0)",
                      "end",
                      f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\tlocal g=Duel.GetMatchingGroup(Card.IsType,tp,LOCATION_SZONE,LOCATION_SZONE,aux.ExceptThisCard(e),TYPE_EQUIP)",
                      "\tDuel.Destroy(g,REASON_EFFECT)",
                      "end"]
            continue
        _act_neg = (_activation_negate_spec((eff.timing or "") + "。" + (eff.src_text or ""))
                    if kind in ("spell", "trap") else None)
        if _act_neg is not None:
            idx += 1
            i = idx
            _cat = ("CATEGORY_NEGATE+CATEGORY_DESTROY" if _act_neg["destroy"]
                    else "CATEGORY_NEGATE")
            head.append(f"\t-- 效果{i}：使魔法·陷阱卡的发动无效")
            head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
            head.append(f"\te{i}:SetCategory({_cat})")
            head.append(f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)")
            head.append(f"\te{i}:SetCode(EVENT_CHAINING)")
            if kind == "trap":
                head.append(f"\te{i}:SetRange(LOCATION_SZONE)")
            if eff.limit:
                head.append(f"\te{i}:SetCountLimit(1)" if eff.limit == "own"
                            else f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
            head.append(f"\te{i}:SetCondition(s.con{i})")
            head.append(f"\te{i}:SetTarget(s.tg{i})")
            head.append(f"\te{i}:SetOperation(s.op{i})")
            head.append(f"\tc:RegisterEffect(e{i})")
            funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\treturn " + " and ".join(_act_neg["conditions"]), "end",
                      f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                      "\tif chk==0 then return true end",
                      "\tDuel.SetOperationInfo(0,CATEGORY_NEGATE,eg,1,0,0)"]
            if _act_neg["destroy"]:
                funcs += ["\tif re:GetHandler():IsDestructable() and re:GetHandler():IsRelateToEffect(re) then",
                          "\t\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,eg,1,0,0)",
                          "\tend"]
            funcs += ["end", f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)"]
            if _act_neg["destroy"]:
                funcs += ["\tif Duel.NegateActivation(ev) and re:GetHandler():IsDestructable() and re:GetHandler():IsRelateToEffect(re) then",
                          "\t\tDuel.Destroy(eg,REASON_EFFECT)",
                          "\tend"]
            else:
                funcs += ["\tDuel.NegateActivation(ev)"]
            funcs += ["end"]
            continue
        idx += 1
        i = idx
        etype, code, cond, rng = _timing(eff.timing)
        _quickmagic = "速攻魔法卡发动时" in (eff.timing or "")
        if _quickmagic and kind not in ("spell", "trap"):
            # 「自己把「X」速攻魔法卡发动时才能发动」：16324015 官方是 FIELD+TRIGGER_O（带 DELAY），
            # 16324020/25 官方是 QUICK_O；条件都要校验是己方发动的本家速攻魔法且场上可破坏。
            if any("加入手卡" in (s.raw or "") for s in steps):
                etype, code, cond, rng = "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_CHAINING", None, "LOCATION_MZONE"
            else:
                etype, code, cond, rng = "EFFECT_TYPE_QUICK_O", "EVENT_CHAINING", None, "LOCATION_MZONE"
        etype = _trigger_kind(etype, (eff.src_text or "") + (eff.timing or ""))
        equip_lost = _equip_lost_trigger(eff)
        if equip_lost:
            # 官方是 EFFECT_TYPE_SINGLE+TRIGGER_O / EVENT_TO_GRAVE，
            # 条件校验「装备怪兽被解放 + 这张卡因失去装备对象送去墓地」。
            etype, code, cond, rng = "EFFECT_TYPE_SINGLE+EFFECT_TYPE_TRIGGER_O", "EVENT_TO_GRAVE", None, None
        elif kind in ("spell", "trap") and _spell_zone_trigger(eff):
            # 魔陷自身在墓地／除外状态的（触发）效果：类型与事件来自文本时点，
            # 发动区域由 _spell_zone_trigger 给出（墓地／除外／手卡+墓地）。
            _, tcode, tcond, _ = _timing(eff.timing)
            code, cond, rng = tcode, tcond, _spell_zone_trigger(eff)
        elif kind in ("spell", "trap") and "受到伤害发动" in (eff.timing or ""):
            # 魔法／陷阱的「每次…让对方受到伤害发动」：常驻在场上的强制伤害触发。
            etype, code, cond, rng = ("EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_F",
                                      "EVENT_DAMAGE", None, "LOCATION_SZONE")
        elif kind in ("spell", "trap"):
            etype, code, cond, rng = "EFFECT_TYPE_ACTIVATE", "EVENT_FREE_CHAIN", None, None
            if eff.timing:
                _, tcode, tcond, trng = _timing(eff.timing)
                if tcode != "EVENT_FREE_CHAIN":
                    code, cond, rng = tcode, tcond, trng
                elif tcond:
                    cond = tcond
            if kind == "trap":
                rng = "LOCATION_SZONE"
            head.append(f"\t-- 卡种：{'魔法' if kind == 'spell' else '陷阱'}")
        if eff.xmaterial and kind not in ("spell", "trap"):
            etype, code, cond, rng = "EFFECT_TYPE_XMATERIAL+EFFECT_TYPE_IGNITION", None, None, None
        else:
            rng = _activation_range(eff, rng)
        token_specs = {k: spec for k, st in enumerate(steps) if (spec := _token_spec(st, query)) is not None}
        cats = []
        for k, s in enumerate(steps):
            if k in token_specs:
                cats.append("CATEGORY_TOKEN")
            if _is_self_add(s):
                if "CATEGORY_TOHAND" not in cats:
                    cats.append("CATEGORY_TOHAND")
                continue
            for act in s.actions:
                if act in ("攻击力", "守备力") and "最低" in (s.raw or ""):
                    continue
                if act == "送去墓地" and "卡组上面" in (s.raw or ""):
                    if "CATEGORY_DECKDES" not in cats:
                        cats.append("CATEGORY_DECKDES")
                    continue
                if act in ACTIONS and ACTIONS[act][0]:
                    for part in ACTIONS[act][0].split("+"):
                        if part and part != "CATEGORY_NONE":
                            cats.append(part)
        if eff.excavate:
            cats = [cat for cat in cats if cat != "CATEGORY_TODECK"]
        event_text = (eff.timing or "") + " " + (eff.src_text or "")
        own_summon = _own_summon_condition(eff.timing or "")
        destroyed_other = (_destroyed_other_condition(event_text)
                           or _extra_leave_condition(event_text)
                           or _summoned_other_condition(event_text)
                           or own_summon)
        if destroyed_other and "EFFECT_TYPE_SINGLE" in etype and "TRIGGER" in etype:
            etype = etype.replace("EFFECT_TYPE_SINGLE", "EFFECT_TYPE_FIELD")
        if own_summon and kind in ("spell", "trap"):
            etype = "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O"
            if not rng:
                rng = "LOCATION_SZONE"
        rule_type, rule_code = etype, code
        model_type = model_code = None
        if header_gen is not None and kind not in ("spell", "trap"):
            # LoRA 只负责"这条效果属于哪种时点"，动作/Target/Operation 仍由规则引擎产出。
            # 预测失败或不合白名单时保持规则结果，所以这层是纯增强、不会把能用的脚本改坏。
            try:
                pred = header_gen(eff) or {}
            except Exception:
                pred = {}
            if pred.get("type"):
                etype = pred["type"]
            if pred.get("code"):
                code = pred["code"]
            if pred.get("cat"):
                cats = pred["cat"].split("+")
            if pred.get("range"):
                rng = pred["range"]
            model_type, model_code = etype, code
        # 3.6.13：人工覆盖（UI 的「时点修正」下拉）——用户比模型更可信，覆盖后重新生成
        ov = (overrides or {}).get(str(i)) or (overrides or {}).get(i) or {}
        src = "rule"
        if model_type:
            src = "model"
        if ov:
            if ov.get("type"):
                etype = ov["type"]
            if ov.get("code"):
                code = ov["code"]
            src = "override"
        if debug is not None:
            debug.append({"effect": i, "rule_type": rule_type, "rule_code": rule_code,
                          "model_type": model_type, "model_code": model_code,
                          "type": etype, "code": code, "source": src})
        effect_head_start = len(head)
        head.append(f"\t-- 效果{i}：{_one_line(eff.timing or '起动效果')}，{'+'.join(st.actions[0] for st in steps)}")
        head.append(f"\tlocal e{i}=Effect.CreateEffect(c)")
        # 官方几乎每条效果都带描述行（lua/repo 里 SetDescription 出现 14,516 次）；
        # 但发动效果（EFFECT_TYPE_ACTIVATE）官方只有约三分之一带描述，多张同名卡同时
        # 进连锁时官方 desc=0，带了反而对不上。
        if "EFFECT_TYPE_ACTIVATE" not in etype:
            head.append(f"\te{i}:SetDescription(aux.Stringid(id,{i - 1}))")
        if cats:
            head.append(f"\te{i}:SetCategory({'+'.join(dict.fromkeys(cats))})")
        eff_text = (eff.src_text or "") + (eff.timing or "")
        if "从对方的卡组·手卡有怪兽被送去墓地" in eff_text:
            etype, code, rng = "EFFECT_TYPE_FIELD+EFFECT_TYPE_TRIGGER_O", "EVENT_TO_GRAVE", "LOCATION_MZONE"
        if "EFFECT_TYPE_IGNITION" in etype:
            # 官方 3806 个起动效果里只有 111 个（2.9%）写了 SetCode
            code = None
        head.append(f"\te{i}:SetType({etype})")
        _delay_events = {"EVENT_SPSUMMON_SUCCESS", "EVENT_SUMMON_SUCCESS", "EVENT_TO_GRAVE",
                         "EVENT_DESTROYED", "EVENT_BE_MATERIAL", "EVENT_REMOVE",
                         "EVENT_RELEASE", "EVENT_LEAVE_FIELD", "EVENT_TO_HAND",
                         "EVENT_CHAINING", "EVENT_LEVEL_UP", "EVENT_LEAVE_GRAVE",
                         "EVENT_SSET", "EVENT_MSET"}
        _props = []
        if "作为融合素材" in eff_text or (
                "TRIGGER_O" in etype and code in _delay_events):
            _props.append("EFFECT_FLAG_DELAY")
        if "TRIGGER_O" in etype and re.search(r"伤害步骤(?:也)?(?:能|可以)发动", query or ""):
            _props.append("EFFECT_FLAG_DAMAGE_STEP")
        if eff.attribute_option and "aux.dscon(e,tp,eg,ep,ev,re,r,rp)" in eff.conditions:
            _props.append("EFFECT_FLAG_DAMAGE_STEP")
        if code:
            head.append(f"\te{i}:SetCode({code})")
        # 快速时点效果官方普遍带提示时机（lua/repo 2,072 次，top 是结束阶段/主要阶段）；
        # SetHintTiming 只影响提示显示，不影响实际能否发动，所以按时点词保守映射即可
        if "EFFECT_TYPE_QUICK_O" in etype:
            head.append(f"\te{i}:SetHintTiming({_hint_of(query)})")
        if rng:
            head.append(f"\te{i}:SetRange({rng})")
        conds = list(eff.conditions)
        if destroyed_other:
            conds.append(destroyed_other)
        if _quickmagic and kind not in ("spell", "trap"):
            _qm = re.search(r"「([^」]+)」速攻魔法卡", eff.timing or "")
            _qsc = _series_code(_qm.group(1)) if _qm else None
            _qexpr = (f"c:IsSetCard({_qsc})" if _qsc else "true") + \
                " and c:IsType(TYPE_SPELL) and c:IsType(TYPE_QUICKPLAY)"
            funcs += [f"function s.qpf{i}(c)", f"\treturn {_qexpr}", "end"]
            conds.append(f"rp==tp and re:IsHasType(EFFECT_TYPE_ACTIVATE) and s.qpf{i}(re:GetHandler()) "
                         "and re:GetHandler():IsOnField() and re:GetHandler():IsDestructable()")
        if cond == "opp_turn":
            conds.append("tp~=Duel.GetTurnPlayer()")
        if cond == "own_standby":
            conds.append("Duel.GetTurnPlayer()==tp")
        if cond == "end_phase":
            conds.append("Duel.GetCurrentPhase()==PHASE_END")
        if cond == "opp_end":
            conds.append("Duel.GetCurrentPhase()==PHASE_END and Duel.GetTurnPlayer()~=tp")
        if cond == "own_or_opp_standby":
            conds.append("Duel.GetCurrentPhase()==PHASE_STANDBY")
        if cond == "main2":
            conds.append("Duel.GetCurrentPhase()==PHASE_MAIN2")
        if cond == "opp_main":
            conds.append("tp~=Duel.GetTurnPlayer() and (Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2)")
        if cond == "main_battle":
            conds.append("(Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2 "
                         "or Duel.GetCurrentPhase()==PHASE_BATTLE)")
        if code == "EVENT_PRE_DAMAGE_CALCULATE":
            # 条件清洗可能拆走带引号的系列名；仅当整卡有唯一对应触发句时
            # 从原 query 恢复，避免把其他编号段的系列条件错挂过来。
            battle_series = list(re.finditer(
                r"自己场上的「([^」]+)」怪兽进行战斗的伤害计算开始时", query or ""))
            if len(battle_series) == 1:
                setcode = (_series_code(battle_series[0].group(1))
                           or _user_code("series", battle_series[0].group(1)))
                if setcode:
                    conds.append(
                        "(Duel.GetAttacker():IsControler(tp) "
                        f"and Duel.GetAttacker():IsSetCard({setcode})) "
                        "or (Duel.GetAttackTarget() and Duel.GetAttackTarget():IsControler(tp) "
                        f"and Duel.GetAttackTarget():IsFaceup() and Duel.GetAttackTarget():IsSetCard({setcode}))")
        if code == "EVENT_BATTLE_DAMAGE" and ("给与" in eff_text or "让对方受到战斗伤害" in eff_text):
            conds.append("ep~=tp")
        if code == "EVENT_DAMAGE" and "受到伤害发动" in eff_text:
            conds.append("ep~=tp and bit.band(r,REASON_BATTLE)==0")
            _excl = re.search(r"「([^」]+)」以外的卡的效果", eff_text)
            if _excl:
                _xc = _card_code(_excl.group(1))
                if _xc:
                    conds.append(f"re and not re:GetHandler():IsCode({_xc})")
        if code == "EVENT_SPSUMMON_SUCCESS" and "超量召唤" in eff_text:
            conds.append("e:GetHandler():IsSummonType(SUMMON_TYPE_XYZ)")
        if code == "EVENT_TO_GRAVE" and "EFFECT_TYPE_SINGLE" in etype \
                and "被效果送去墓地" in eff_text:
            conds.append("e:GetHandler():IsReason(REASON_EFFECT)")
        if code == "EVENT_TO_HAND":
            if "抽卡以外" in eff_text:
                conds.append("not e:GetHandler():IsReason(REASON_DRAW)")
            if re.search(r"从卡组[·・、]墓地加入手卡", eff_text):
                conds.append("e:GetHandler():IsPreviousLocation(LOCATION_DECK+LOCATION_GRAVE)")
        if "从手卡送去墓地的场合" in eff_text:
            conds.append("e:GetHandler():IsPreviousLocation(LOCATION_HAND)")
        if "从对方的卡组·手卡有怪兽被送去墓地" in eff_text:
            conds.append("eg:IsExists(function(c,tp) return c:IsType(TYPE_MONSTER) "
                         "and c:IsPreviousControler(1-tp) "
                         "and c:IsPreviousLocation(LOCATION_DECK+LOCATION_HAND) end,1,nil,tp)")
        if "为仪式召唤而被解放" in eff_text:
            conds.append("e:GetHandler():IsReason(REASON_RITUAL)")
        if "作为融合素材" in eff_text:
            conds.append("(e:GetHandler():IsLocation(LOCATION_GRAVE) or "
                         "(e:GetHandler():IsLocation(LOCATION_REMOVED) and e:GetHandler():IsFaceup())) "
                         "and r==REASON_FUSION")
        if "反转后的这张卡" in eff_text:
            conds.append("e:GetHandler():GetFlagEffect(id)~=0")
        if "自己的回合结束阶段" in eff_text:
            conds.append("Duel.GetTurnPlayer()==tp")
        if eff.excavate and "主要阶段" in eff_text and "EFFECT_TYPE_QUICK_O" in etype:
            conds.append("(Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2)")
        if ("EFFECT_TYPE_QUICK_O" in etype and cond != "opp_main"
                and (eff.timing or "") in ("自己·对方的主要阶段", "双方的主要阶段", "对方的主要阶段", "对方主要阶段",
                                           "自己·对方主要阶段", "双方主要阶段")
                and "当作永续陷阱卡使用" not in (eff_text or "")):
            # 官方深海舰队系列的②「自己·对方主要阶段才能发动。这张卡当作
            # 永续陷阱卡使用…」没有 SetCondition（文本写了主要阶段但脚本不检查），
            # 加上主要阶段条件会让对手抽卡阶段无法连锁，故此类改写不加条件。
            conds.append("(Duel.GetCurrentPhase()==PHASE_MAIN1 or Duel.GetCurrentPhase()==PHASE_MAIN2)")
        if equip_lost:
            conds.append(f"s.eqcon{i}(e,tp,eg,ep,ev,re,r,rp)")
        if conds:
            head.append(f"\te{i}:SetCondition(s.con{i})")
        if eff.cost:
            head.append(f"\te{i}:SetCost(s.cost{i})")
        # 魔陷带「这张卡在墓地发动的效果」时（拆分出的独立效果块），
        # 官方把「1回合1次/各1次」写在对应的发动效果上（如 16324110、16324080），
        # 只在有拆分块时输出，避免改动其他原本一致的魔陷。
        if eff.limit and (kind not in ("spell", "trap") or zone_split):
            if _quickmagic and kind not in ("spell", "trap"):
                head.append(f"\te{i}:SetCountLimit(1,id+1)")
            elif eff.limit == "own":
                # 文本写的是「①：1回合1次」：只限制这一条效果自身，官方写 SetCountLimit(1)
                head.append(f"\te{i}:SetCountLimit(1)")
            else:
                # 「各能使用1次」逐编号独立；明确「其中任意1个」才共享 id。
                head.append(f"\te{i}:SetCountLimit(1,{_count_limit_arg(eff, i)})")
        if (kind in ("spell", "trap") and "EFFECT_TYPE_ACTIVATE" in etype
                and re.search(r"这个卡名的?卡在?1回合只能发动1张", query or "")
                and not any(h.startswith(f"\te{i}:SetCountLimit") for h in head)):
            # 「这个卡名的卡在1回合只能发动1张」= 整卡发动限制（官方 id+EFFECT_COUNT_CODE_OATH）
            head.append(f"\te{i}:SetCountLimit(1,id+EFFECT_COUNT_CODE_OATH)")
        head.append(f"\te{i}:SetTarget(s.tg{i})")
        head.append(f"\te{i}:SetOperation(s.op{i})")
        head.append(f"\tc:RegisterEffect(e{i})")
        if "反转后的这张卡" in eff_text:
            head += [f"\tlocal e{i}flip=Effect.CreateEffect(c)",
                     "\te%dflip:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_CONTINUOUS)" % i,
                     f"\te{i}flip:SetCode(EVENT_FLIP)",
                     f"\te{i}flip:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                     f"\te{i}flip:SetOperation(s.flipop{i})",
                     f"\tc:RegisterEffect(e{i}flip)"]
            funcs += [f"function s.flipop{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\te:GetHandler():RegisterFlagEffect(id,RESET_EVENT+RESETS_STANDARD,0,1)",
                      "end"]

        if eff.cost:
            _, check, op = eff.cost
            funcs += [f"function s.cost{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                      f"\tif chk==0 then return {check} end", f"\t{op}", "end"]

        filters = {}
        reused = {}
        modeled = {}
        add_ss = {k for k, st in enumerate(steps)
                  if "加入手卡" in st.actions and "特殊召唤" in st.actions
                  and "卡组" in (st.raw or "")}
        for k, st in enumerate(steps):
            body = _filter_of(st, st.actions[0])
            if k in add_ss and body:
                body = re.sub(r"\s+and c:IsAbleToHand\(\)", "", body)
            if not body and reuse:
                hit = reuse_filter(st, query)
                if hit:
                    body, src = hit
                    reused[k] = src
            if not body and gen:
                expr = model_filter(st, query, gen)
                if expr:
                    body = expr
                    modeled[k] = True
            if k in add_ss:
                body = ((body + " and ") if body else "") + \
                    "(c:IsAbleToHand() or spchk and c:IsCanBeSpecialSummoned(e,0,tp,false,false))"
            if (k > 0 and st.actions and st.actions[0] == "送去墓地"
                    and "手卡" in (st.raw or "")
                    and any(prev.actions and prev.actions[0] == "自我特殊召唤"
                            and "手卡" in (prev.raw or "") for prev in steps[:k])):
                # 自身先从手卡特召后，它已不可能再作为「从手卡选1只送墓」的
                # 合法结算对象；发动检查也必须预先排除 handler。
                body = ((body + " and ") if body else "") + "c~=e:GetHandler()"
            if (body and st.actions and st.actions[0] == "送去墓地"
                    and "加入手卡" in (eff.timing or "")
                    and "not c:IsCode(id)" not in body):
                # 30553109：「这张卡用抽卡以外的方法加入手卡」触发、从卡组把
                # 1张本家卡送墓时，官方脚本把与自身同名的卡从候选里排除。
                _sm = re.search(r"卡组把1张「([^」]+)」卡送去墓地", st.raw or "")
                if _sm and _sm.group(1) in (name or ""):
                    body = body + " and not c:IsCode(id)"
            if body:
                filters[k] = f"s.f{i}_{k}"
                if k in reused:
                    note = f"  -- 复用 c{reused[k]}.lua"
                elif modeled.get(k):
                    note = "  -- 模型改写（逐段佐证校验通过）"
                else:
                    note = ""
                sig = f"s.f{i}_{k}(c,e,tp,spchk)" if k in add_ss else f"s.f{i}_{k}(c,e,tp)"
                funcs += [f"function {sig}{note}", f"\treturn {body}", "end"]

        if ("当作永续陷阱卡" in (steps[0].raw or "") or "当作永续魔法卡" in (steps[0].raw or "")) \
                and steps[0].actions and steps[0].actions[0] == "放置":
            _raw0 = steps[0].raw or ""
            _ptype = "TYPE_TRAP+TYPE_CONTINUOUS" if "永续陷阱卡" in _raw0 else "TYPE_SPELL+TYPE_CONTINUOUS"
            # 取其他区域（手卡·墓地·除外·卡组）里的怪兽当作永续魔法·陷阱卡放置：
            # 与「这张卡自身当作永续陷阱卡放置」不同，需先选卡再 MoveToField。
            if not re.match(r"^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|\d+)?\s*[：:]?\s*(?:这张卡|把这张卡|将这张卡)",
                            _raw0) and re.search(r"把[^。；]{0,30}?怪兽当作永续", _raw0):
                _place_steps = [k for k, st in enumerate(steps)
                                if st.actions and st.actions[0] == "放置"
                                and "当作永续" in (st.raw or "")]
                if conds:
                    funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                              "\treturn " + " and ".join(conds), "end"]
                k0 = _place_steps[0]
                st0p = steps[k0]
                loc0 = _loc(st0p)[1]
                f0p = filters.get(k0, "aux.TRUE")
                f0c = filters[k0] + "(c,e,tp)" if k0 in filters else "true"
                funcs += [
                    f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                    f"\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_SZONE)>0 and "
                    f"Duel.IsExistingMatchingCard({f0p},tp,{loc0},0,1,nil,e,tp) end",
                    f"\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,{loc0})",
                    "end",
                    f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                    "\tlocal c=e:GetHandler()",
                    "\tif Duel.GetLocationCount(tp,LOCATION_SZONE)<=0 then return end",
                ]

                def _place_block(fn, loc, var):
                    return [
                        f"\tlocal {var}=Duel.SelectMatchingCard(tp,{fn},tp,{loc},0,1,1,nil,e,tp)",
                        f"\tlocal {var}c={var}:GetFirst()",
                        f"\tif {var}c then",
                        f"\t\tDuel.MoveToField({var}c,tp,tp,LOCATION_SZONE,POS_FACEUP,true)",
                        f"\t\tlocal {var}e=Effect.CreateEffect({var}c)",
                        f"\t\t{var}e:SetType(EFFECT_TYPE_SINGLE)",
                        f"\t\t{var}e:SetCode(EFFECT_CHANGE_TYPE)",
                        f"\t\t{var}e:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                        f"\t\t{var}e:SetValue({_ptype})",
                        f"\t\t{var}e:SetReset(RESET_EVENT+RESETS_STANDARD)",
                        f"\t\t{var}c:RegisterEffect({var}e)",
                        "\tend",
                    ]

                funcs += _place_block(f0p, loc0, "g")
                for j, kp in enumerate(_place_steps[1:], start=1):
                    stp = steps[kp]
                    locp = _loc(stp)[1]
                    fp = filters.get(kp, "aux.TRUE")
                    mt = getattr(stp, "merge_timing", "") or ""
                    mcond = None
                    if "对方场上卡比自己场上的卡多" in mt:
                        mcond = ("Duel.GetFieldGroupCount(1-tp,LOCATION_ONFIELD,0)>"
                                 "Duel.GetFieldGroupCount(tp,LOCATION_ONFIELD,0)")
                    vars_g = f"g{ j }"
                    if mcond:
                        funcs.append(f"\tif {mcond} and Duel.GetLocationCount(tp,LOCATION_SZONE)>0 then")
                        funcs += ["\t" + line for line in _place_block(fp, locp, vars_g)]
                        funcs.append("\tend")
                    else:
                        funcs.append("\tif Duel.GetLocationCount(tp,LOCATION_SZONE)>0 then")
                        funcs += ["\t" + line for line in _place_block(fp, locp, vars_g)]
                        funcs.append("\tend")
                funcs.append("end")
                continue
            # 该专用分支会直接 continue；阶段等发动条件也必须在这里生成，
            # 否则头部引用了 s.conN，函数体却被通用尾部发射逻辑跳过。
            if conds:
                funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\treturn " + " and ".join(conds), "end"]
            funcs += [f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                      "\tif chk==0 then return Duel.GetLocationCount(tp,LOCATION_SZONE)>0 end",
                      "end",
                      f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\tlocal c=e:GetHandler()",
                      "\tif not c:IsRelateToEffect(e) then return end",
                      "\tif Duel.MoveToField(c,tp,tp,LOCATION_SZONE,POS_FACEUP,true) then",
                      "\t\tlocal e1=Effect.CreateEffect(c)",
                      "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                      "\t\te1:SetCode(EFFECT_CHANGE_TYPE)",
                      "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                      f"\t\te1:SetValue({_ptype})",
                      "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                      "\t\tc:RegisterEffect(e1)"]
            for _kf, _sf in enumerate(steps[1:], start=1):
                _acts = _sf.actions or []
                _ff = filters.get(_kf)
                if not _acts or not _ff:
                    continue
                _floc = _loc(_sf)[1]
                if _acts[0] == "加入手卡":
                    funcs += [
                        f"\tif Duel.IsExistingMatchingCard({_ff},tp,{_floc},0,1,nil,e,tp) then",
                        f"\t\tlocal g{_kf}=Duel.SelectMatchingCard(tp,{_ff},tp,{_floc},0,1,1,nil,e,tp)",
                        f"\t\tif #g{_kf}>0 then",
                        f"\t\t\tDuel.SendtoHand(g{_kf},nil,REASON_EFFECT)",
                        f"\t\t\tDuel.ConfirmCards(1-tp,g{_kf})",
                        "\t\tend",
                        "\tend",
                    ]
                elif _acts[0] == "送去墓地":
                    funcs += [
                        f"\tif Duel.IsExistingMatchingCard({_ff},tp,{_floc},0,1,nil,e,tp) then",
                        f"\t\tlocal g{_kf}=Duel.SelectMatchingCard(tp,{_ff},tp,{_floc},0,1,1,nil,e,tp)",
                        f"\t\tif #g{_kf}>0 then",
                        f"\t\t\tDuel.SendtoGrave(g{_kf},REASON_EFFECT)",
                        "\t\tend",
                        "\tend",
                    ]
                elif _acts[0] == "放置":
                    funcs += [
                        "\tif Duel.GetLocationCount(tp,LOCATION_SZONE)>0 then",
                        f"\t\tlocal g{_kf}=Duel.SelectMatchingCard(tp,{_ff},tp,{_floc},0,0,1,nil,e,tp)",
                        f"\t\tlocal g{_kf}c=g{_kf}:GetFirst()",
                        f"\t\tif g{_kf}c then",
                        f"\t\t\tDuel.MoveToField(g{_kf}c,tp,tp,LOCATION_SZONE,POS_FACEUP,true)",
                        f"\t\t\tlocal g{_kf}e=Effect.CreateEffect(g{_kf}c)",
                        f"\t\t\tg{_kf}e:SetType(EFFECT_TYPE_SINGLE)",
                        f"\t\t\tg{_kf}e:SetCode(EFFECT_CHANGE_TYPE)",
                        f"\t\t\tg{_kf}e:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                        f"\t\t\tg{_kf}e:SetValue({_ptype})",
                        f"\t\t\tg{_kf}e:SetReset(RESET_EVENT+RESETS_STANDARD)",
                        f"\t\t\tg{_kf}c:RegisterEffect(g{_kf}e)",
                        "\t\tend",
                        "\tend",
                    ]
            funcs += ["\tend", "end"]
            continue
        if _quickmagic and kind not in ("spell", "trap"):
            _follow = steps[1] if len(steps) > 1 else None
            _f1 = filters.get(1)
            _fcall1 = _f1 + "(c,e,tp)" if _f1 else "true"
            _loc1 = _loc(_follow)[1] if _follow is not None else "LOCATION_ONFIELD"
            _re_follow = (_follow.raw or "") if _follow is not None else ""
            _re_act = _follow.actions[0] if (_follow is not None and _follow.actions) else ""
            if conds:
                funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                          "\treturn " + " and ".join(conds), "end"]
            funcs += [f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                      "\tlocal tc=re:GetHandler()",
                      "\tif chk==0 then return tc and tc:IsOnField() and tc:IsDestructable() end",
                      "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,tc,1,0,0)"]
            if _follow is not None:
                if _re_act == "加入手卡":
                    funcs.append(f"\tif Duel.IsExistingMatchingCard(function(c) return {_fcall1} end,tp,{_loc1},0,1,nil) then")
                    funcs.append(f"\t\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,tp,{_loc1})")
                    funcs.append("\tend")
                elif _re_act == "特殊召唤":
                    funcs.append("\tif Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and "
                                 f"Duel.IsExistingMatchingCard(function(c) return {_fcall1} end,tp,{_loc1},0,1,nil) then")
                    funcs.append(f"\t\tDuel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,{_loc1})")
                    funcs.append("\tend")
                elif _re_act == "破坏":
                    funcs.append(f"\tif Duel.IsExistingMatchingCard(function(c) return {_fcall1} end,tp,0,LOCATION_ONFIELD,1,nil) then")
                    funcs.append("\t\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,nil,1,1-tp,LOCATION_ONFIELD)")
                    funcs.append("\tend")
            funcs.append("end")
            funcs += [f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\tlocal tc=re:GetHandler()",
                      "\tif not tc or not tc:IsOnField() or not tc:IsRelateToEffect(re) then return end",
                      "\tif Duel.Destroy(tc,REASON_EFFECT)==0 then return end"]
            if _follow is not None:
                if _re_act == "加入手卡":
                    funcs += [f"\tif Duel.IsExistingMatchingCard(function(c) return {_fcall1} end,tp,{_loc1},0,1,nil)",
                              f"\t\tand Duel.SelectYesNo(tp,aux.Stringid(id,{i})) then",
                              "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
                              f"\t\tlocal g=Duel.SelectMatchingCard(tp,function(c) return {_fcall1} end,tp,{_loc1},0,1,1,nil)",
                              "\t\tif #g>0 then",
                              "\t\t\tDuel.SendtoHand(g,nil,REASON_EFFECT)",
                              "\t\t\tDuel.ConfirmCards(1-tp,g)",
                              "\t\tend", "\tend"]
                elif _re_act == "特殊召唤":
                    funcs += ["\tif Duel.GetLocationCount(tp,LOCATION_MZONE)<=0 then return end",
                              f"\tif not Duel.IsExistingMatchingCard(function(c) return {_fcall1} end,tp,{_loc1},0,1,nil) then return end",
                              f"\tif not Duel.SelectYesNo(tp,aux.Stringid(id,{i})) then return end",
                              "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                              f"\tlocal g=Duel.SelectMatchingCard(tp,function(c) return {_fcall1} end,tp,{_loc1},0,1,1,nil)",
                              "\tif #g>0 then",
                              "\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)",
                              "\tend"]
                elif _re_act == "破坏":
                    funcs += [f"\tif not Duel.IsExistingMatchingCard(function(c) return {_fcall1} end,tp,0,LOCATION_ONFIELD,1,nil) then return end",
                              f"\tif not Duel.SelectYesNo(tp,aux.Stringid(id,{i})) then return end",
                              "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DESTROY)",
                              f"\tlocal sg=Duel.SelectMatchingCard(tp,function(c) return {_fcall1} end,tp,0,LOCATION_ONFIELD,1,1,nil)",
                              "\tif #sg>0 then",
                              "\t\tDuel.Destroy(sg,REASON_EFFECT)",
                              "\tend"]
            funcs.append("end")
            continue
        if len(steps) == 1 and steps[0].actions:
            special_raw = steps[0].raw or ""
            if steps[0].actions[0] == "破坏" and "相同纵列" in special_raw:
                funcs += [
                    f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                    "\tlocal g=e:GetHandler():GetColumnGroup():Filter(Card.IsType,nil,TYPE_SPELL+TYPE_TRAP)",
                    "\tif chk==0 then return #g>0 end",
                    "\tDuel.SetOperationInfo(0,CATEGORY_DESTROY,g,#g,0,0)",
                    "end",
                    f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                    "\tlocal c=e:GetHandler()",
                    "\tif not c:IsRelateToChain() then return end",
                    "\tlocal g=c:GetColumnGroup():Filter(Card.IsType,nil,TYPE_SPELL+TYPE_TRAP)",
                    "\tDuel.Destroy(g,REASON_EFFECT)",
                    "end",
                ]
                if conds:
                    funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                              "\treturn " + " and ".join(conds), "end"]
                continue
            if steps[0].actions[0] == "回到手卡" and "守备力最低" in special_raw:
                minimum = ("Duel.GetMatchingGroup(function(c) return c:IsFaceup() "
                           "and not c:IsType(TYPE_LINK) end,tp,LOCATION_MZONE,LOCATION_MZONE,nil)"
                           ":GetMinGroup(Card.GetDefense)")
                funcs += [
                    f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)",
                    f"\tif chk==0 then return {minimum}:IsExists(Card.IsAbleToHand,1,nil) end",
                    "\tDuel.SetOperationInfo(0,CATEGORY_TOHAND,nil,1,PLAYER_ALL,LOCATION_MZONE)",
                    "end",
                    f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)",
                    f"\tlocal tg={minimum}",
                    "\tif #tg>1 then",
                    "\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_RTOHAND)",
                    "\t\ttg=tg:FilterSelect(tp,Card.IsAbleToHand,1,1,nil)",
                    "\t\tDuel.HintSelection(tg)",
                    "\tend",
                    "\tDuel.SendtoHand(tg,nil,REASON_EFFECT)",
                    "end",
                ]
                if conds:
                    funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                              "\treturn " + " and ".join(conds), "end"]
                continue
        target_step = None
        target_phrase = None
        tcount = 1
        tmin = 1
        target_query = "" if eff.attribute_option else query
        # 多效果卡不能把前一段的「以…为对象／选择…」泄漏到当前效果。
        # 单效果卡保留完整 query 以恢复被条件清洗截走的「选择」前缀；
        # 多效果卡只在动作 raw 能唯一定位一个编号段时回退到该段原文。
        target_fallback = target_query
        sections = _effect_sections(target_query) if target_query else []
        if eff.src_text and len(sections) > 1:
            raw_steps = [st.raw for st in steps if st.raw]
            matched_sections = [sec for sec in sections
                                if any(raw in sec["text"] for raw in raw_steps)]
            target_fallback = matched_sections[0]["text"] if len(matched_sections) == 1 else ""
        if steps:
            for k2, st2 in enumerate(steps):
                if st2.actions and st2.actions[0] in SINGLE_OPS:
                    if _target_of(st2, eff.src_text or target_query, target_fallback):
                        target_step = k2
                        break
            if target_step is not None:
                # 前导步骤（费用/前置动作）必须能按普通模板编译，否则整段退回普通模板
                if any(steps[k2].actions and steps[k2].actions[0] not in ACTIONS
                       for k2 in range(target_step)):
                    target_step = None
                else:
                    target_phrase = _target_of(steps[target_step], eff.src_text or target_query, target_fallback)
                    tcount = _target_count(steps[target_step], query)
                    tmin = _target_min_count(steps[target_step], query)
                    if tcount > 1 and steps[target_step].actions[0] in ("攻击力", "守备力"):
                        # 多对象 + 攻击/守备是逐卡注册，官方也用循环；第一版不建模
                        target_phrase, target_step, tcount = None, None, 1
        if target_step is None and eff.material_grant:
            # 素材授予语料中的旧式「选对方场上最多2只怪兽除外」官方按取对象处理。
            # 只在授予效果内接受这个写法，不扩大普通「选」的目标语义。
            for k2, st2 in enumerate(steps):
                if not st2.actions or st2.actions[0] not in SINGLE_OPS:
                    continue
                hit = re.search(r"选((?:对方|自己)场上[^。；，]{1,50}?(?:怪兽|卡))(?:"
                                r"除外|破坏|送去墓地|回到手卡|解放)", st2.raw or "")
                if hit:
                    target_step, target_phrase = k2, hit.group(1)
                    maximum = re.search(r"最多(\d+)[只张]", target_phrase)
                    tcount = int(maximum.group(1)) if maximum else _target_count(st2, query)
                    break

        ttp, tloc = ("0", "LOCATION_ONFIELD")
        if target_phrase:
            ttp, tloc = _target_loc(steps[target_step], target_phrase)
            if tloc in ("LOCATION_DECK", "LOCATION_HAND") or ttp in ("LOCATION_DECK", "LOCATION_HAND"):
                # 「从卡组/手卡选择」不是可选对象（非公开区域），SelectTarget 选不到
                target_phrase, target_step, tcount = None, None, 1

        if target_phrase:
            _props.append("EFFECT_FLAG_CARD_TARGET")
        if _props:
            head.append(f"\te{i}:SetProperty({'+'.join(_props)})")
        # 「召唤·特殊召唤的场合」官方脚本挂两个触发（EVENT_SUMMON_SUCCESS +
        # EVENT_SPSUMMON_SUCCESS），只挂一个会漏掉通常召唤/特殊召唤之一。
        # Clone 放在 SetProperty 之后，克隆体才能继承 DELAY 等属性。
        _t = eff.timing or ""
        if ("召唤·特殊召唤" in _t or "特殊召唤·召唤" in _t) and code in (
                "EVENT_SUMMON_SUCCESS", "EVENT_SPSUMMON_SUCCESS"):
            _other = ("EVENT_SUMMON_SUCCESS" if code == "EVENT_SPSUMMON_SUCCESS"
                      else "EVENT_SPSUMMON_SUCCESS")
            head.append(f"\tlocal e{i}b=e{i}:Clone()")
            head.append(f"\te{i}b:SetCode({_other})")
            head.append(f"\tc:RegisterEffect(e{i}b)")
            # 「召唤·特殊召唤的场合或者被解放的场合」官方还有第三个克隆 EVENT_RELEASE
            if "被解放" in _t:
                head.append(f"\tlocal e{i}c=e{i}:Clone()")
                head.append(f"\te{i}c:SetCode(EVENT_RELEASE)")
                head.append(f"\tc:RegisterEffect(e{i}c)")
        if code == "EVENT_SSET" and "有卡盖放的场合" in _t:
            head.append(f"\tlocal e{i}b=e{i}:Clone()")
            head.append(f"\te{i}b:SetCode(EVENT_MSET)")
            head.append(f"\tc:RegisterEffect(e{i}b)")

        if eff.material_grant:
            # 头部先按普通触发效果构建，再整体移入素材授予 operation。
            # 这样类别、费用、次数、目标、条件和克隆事件仍由同一套公共渲染器生成。
            granted = []
            for line in head[effect_head_start:]:
                if line.lstrip().startswith("--"):
                    continue
                line = line.replace(f"e{i}", "ge")
                line = line.replace("Effect.CreateEffect(c)", "Effect.CreateEffect(rc)")
                registered = re.fullmatch(r"\tc:RegisterEffect\((ge\w*)\)", line)
                if registered:
                    var = registered.group(1)
                    granted.append(f"\t{var}:SetReset(RESET_EVENT+RESETS_STANDARD)")
                    granted.append(f"\trc:RegisterEffect({var},true)")
                else:
                    granted.append(line)
            head[effect_head_start:] = [
                f"\t-- 效果{i}：作为超量素材时赋予以下效果",
                f"\tlocal e{i}=Effect.CreateEffect(c)",
                f"\te{i}:SetType(EFFECT_TYPE_SINGLE+EFFECT_TYPE_CONTINUOUS)",
                f"\te{i}:SetCode(EVENT_BE_MATERIAL)",
                f"\te{i}:SetProperty(EFFECT_FLAG_EVENT_PLAYER)",
                f"\te{i}:SetCondition(s.mcon{i})",
                f"\te{i}:SetOperation(s.mop{i})",
                f"\tc:RegisterEffect(e{i})",
            ]
            funcs += [
                f"function s.mcon{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tlocal rc=e:GetHandler():GetReasonCard()",
                f"\treturn rc and {eff.material_grant}",
                "end",
                f"function s.mop{i}(e,tp,eg,ep,ev,re,r,rp)",
                "\tDuel.Hint(HINT_CARD,0,id)",
                "\tlocal rc=e:GetHandler():GetReasonCard()",
                "\tif not rc then return end",
            ] + granted + [
                "\tif not rc:IsType(TYPE_EFFECT) then",
                "\t\tlocal ae=Effect.CreateEffect(e:GetHandler())",
                "\t\tae:SetType(EFFECT_TYPE_SINGLE)",
                "\t\tae:SetCode(EFFECT_ADD_TYPE)",
                "\t\tae:SetValue(TYPE_EFFECT)",
                "\t\tae:SetReset(RESET_EVENT+RESETS_STANDARD)",
                "\t\trc:RegisterEffect(ae,true)",
                "\tend",
                "end",
            ]

        destroy_self = (len(steps) >= 2 and steps[0].actions
                        and steps[0].actions[0] == "破坏"
                        and any(s.actions and s.actions[0] == "自我特殊召唤" for s in steps[1:]))
        equip_only = len(steps) == 1 and steps[0].actions and steps[0].actions[0] == "装备"
        _exc_ss = bool(eff.excavate and steps and steps[0].actions
                       and steps[0].actions[0] == "特殊召唤")
        checks, infos = [], []
        # 魔陷「作为这张卡的发动时的效果处理，可以…」是可选处理，
        # 不构成发动前提（官方通常连 SetTarget 都不设）；整段只有可选步骤时
        # 不应因为卡组/场上没有可选目标而无法发动（如 30553104、13530612）。
        _optional_activate = (kind in ("spell", "trap") and steps
                              and all(s.optional for s in steps)
                              and "作为这张卡" in ((eff.timing or "") + (eff.src_text or "")))
        _dyn_rec = None
        if len(steps) == 1 and steps[0].actions and steps[0].actions[0] == "回复":
            _mr = re.search(r"这张卡的等级\s*[×xX*]\s*(\d+)", steps[0].raw or "")
            if _mr:
                _dyn_rec = _mr.group(1)
                checks = ["c:IsLevelAbove(1)"]
                infos = []
        for k, st in enumerate(steps):
            if st.optional and k != target_step and (any(not s.optional for s in steps) or _optional_activate):
                # 可选后续不是整个效果的发动前提；没有追加目标时仍应能执行主效果。
                continue
            if _equip_self_step(st):
                # 「把这张卡装备」：装备这张卡自身，没有可选的卡，也不构成发动前提。
                infos.append("Duel.SetOperationInfo(0,CATEGORY_EQUIP,e:GetHandler(),1,0,0)")
                continue
            if _is_self_add(st):
                checks.append("e:GetHandler():IsAbleToHand()")
                infos.append("Duel.SetOperationInfo(0,CATEGORY_TOHAND,e:GetHandler(),1,0,0)")
                continue
            cat, check, info, _ = ACTIONS[st.actions[0]]
            tp, loc = _step_loc(st, eff)
            n = str(st.count or 1)
            amount = _amount_of(st)
            if _dyn_rec:
                amount = f"c:GetLevel()*{_dyn_rec}"
            f = filters.get(k, "aux.TRUE")
            fcall = filters[k] + "(c,e,tp)" if k in filters else "true"
            if k in token_specs:
                spec = token_specs[k]
                can_summon = (f"Duel.IsPlayerCanSpecialSummonMonster(tp,{spec['code']},0,TYPES_TOKEN_MONSTER,"
                              f"{spec['attack']},{spec['defense']},{spec['level']},{spec['race']},{spec['attr']},{spec['position']})")
                checks.append(f"Duel.GetLocationCount({spec['owner']},LOCATION_MZONE)>={spec['count']} and {can_summon}")
                infos.append(f"Duel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,{spec['count']},0,0)")
                infos.append(f"Duel.SetOperationInfo(0,CATEGORY_TOKEN,nil,{spec['count']},0,0)")
                continue
            if k in add_ss:
                checks.append(f"Duel.IsExistingMatchingCard({f},tp,{loc},0,1,nil,e,tp,spchk)")
                continue
            if k != target_step and _token_boost_reset(st, eff, query) is not None:
                infos.append(info.format(tp=tp, loc=loc, sloc=loc if tp == "tp" else "0",
                                         oloc="0" if tp == "tp" else loc, n=n, amount=amount))
                continue
            if st.actions[0] == "送去墓地" and "卡组上面" in (st.raw or ""):
                nn = _num_of(st.raw or "", st.count or 3)
                checks.append(f"Duel.IsPlayerCanDiscardDeck(tp,{nn})")
                infos.append(f"Duel.SetOperationInfo(0,CATEGORY_DECKDES,nil,0,tp,{nn})")
                continue
            if target_phrase and k == target_step:
                # 取对象：可用性检查只问「有没有可选的卡」，真正的选卡放在 chk==1。
                # 官方取对象的 chk==0 惯例是 Duel.IsExistingTarget（lua/repo 5,782 次），不是 MatchingCard
                if st.actions[0] == "特殊召唤" and f != "aux.TRUE":
                    checks.append(
                        "Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and Duel.IsExistingTarget(function(c,e,tp) return "
                        f"{f}(c,e,tp) and c:IsCanBeSpecialSummoned(e,0,tp,false,false) end,"
                        f"tp,{ttp},{tloc},{tmin},nil,e,tp)")
                elif st.actions[0] == "特殊召唤":
                    checks.append("Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and Duel.IsExistingTarget(Card.IsCanBeSpecialSummoned,tp,"
                                  f"{ttp},{tloc},{tmin},nil,e,0,tp,false,false)")
                else:
                    checks.append(f"Duel.IsExistingTarget({f},tp,{ttp},{tloc},{tmin},nil,e,tp)")
                infos.append(info.format(tp=tp, loc=tloc, n="#tg", amount=amount)
                             .replace(",nil,", ",tg,"))
            else:
                if check:
                    _chk = check.format(tp=tp, loc=loc, sloc=loc if tp == "tp" else "0", oloc="0" if tp == "tp" else loc, n=n, amount=amount, f=f,
                                        f_call=fcall, pos=_pos_of(st))
                    if st.actions[0] == "特殊召唤" and "Duel.GetLocationCount" not in _chk:
                        _chk = "Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and " + _chk
                    checks.append(_chk)
                infos.append(info.format(tp=tp, loc=loc, sloc=loc if tp == "tp" else "0", oloc="0" if tp == "tp" else loc, n=n, amount=amount))
        if eff.paired_hand:
            checks = ["Duel.GetLocationCount(tp,LOCATION_MZONE)>0"]
            infos = ["Duel.SetOperationInfo(0,CATEGORY_TOGRAVE,nil,1,tp,LOCATION_HAND)",
                     "Duel.SetOperationInfo(0,CATEGORY_SPECIAL_SUMMON,nil,1,tp,LOCATION_HAND)"]
        if equip_only:
            checks.append("Duel.GetLocationCount(tp,LOCATION_SZONE)>0")
            if "TRIGGER" in etype:
                checks.append("e:GetHandler():IsRelateToEffect(e)")
        if eff.excavate:
            if _exc_ss:
                checks = ["Duel.IsPlayerCanSpecialSummon(tp)",
                          "Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                          f"Duel.GetFieldGroupCount(tp,LOCATION_DECK,0)>={eff.excavate}"]
            else:
                # 官方按卡组实际张数取 min(N, 卡组数) 翻开，卡组不足 N 张仍可发动
                checks = ["Duel.GetFieldGroupCount(tp,LOCATION_DECK,0)>0"]
            infos = []
        if any(st.actions and st.actions[0] == "连接召唤" and "包含这张卡" in (st.raw or "")
               for st in steps):
            checks = ["Duel.IsExistingMatchingCard(function(c) return "
                      "c:IsLinkSummonable(nil,e:GetHandler()) end,tp,LOCATION_EXTRA,0,1,nil)"]
        funcs.append(f"function s.tg{i}(e,tp,eg,ep,ev,re,r,rp,chk)")
        if _dyn_rec:
            funcs.append("\tlocal c=e:GetHandler()")
        if add_ss:
            funcs.append("\tlocal spchk=Duel.GetLocationCount(tp,LOCATION_MZONE)>0")
        funcs.append("\tif chk==0 then return %s end" % (" and ".join(checks) if checks else "true"))
        if target_phrase:
            st0 = steps[target_step]
            f0 = filters.get(target_step, "aux.TRUE")
            funcs.append("\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_TARGET)")
            if st0.actions[0] == "特殊召唤" and f0 != "aux.TRUE":
                funcs.append(
                    "\tlocal tg=Duel.SelectTarget(tp,function(c,e,tp) return "
                    f"{f0}(c,e,tp) and c:IsCanBeSpecialSummoned(e,0,tp,false,false) end,tp,"
                    f"{ttp},{tloc},{tmin},{tcount},nil,e,tp)")
            elif st0.actions[0] == "特殊召唤":
                funcs.append(f"\tlocal tg=Duel.SelectTarget(tp,Card.IsCanBeSpecialSummoned,tp,"
                             f"{ttp},{tloc},{tmin},{tcount},nil,e,0,tp,false,false)")
            else:
                funcs.append(f"\tlocal tg=Duel.SelectTarget(tp,{f0},tp,{ttp},{tloc},{tmin},{tcount},nil,e,tp)")
        if eff.excavate and not _exc_ss:
            funcs.append("\tDuel.SetTargetPlayer(tp)")
        funcs += [f"\t{x}" for x in infos if x]
        funcs.append("end")

        funcs.append(f"function s.op{i}(e,tp,eg,ep,ev,re,r,rp)")
        if _dyn_rec:
            funcs.append("\tlocal c=e:GetHandler()")
        if eff.excavate and _exc_ss:
            exc_filter = filters.get(0, "aux.TRUE")
            funcs += [f"\tDuel.ConfirmDecktop(tp,{eff.excavate})",
                      f"\tlocal g=Duel.GetDecktopGroup(tp,{eff.excavate}):Filter(function(c) return {exc_filter}(c,e,tp) end,nil)",
                      "\tlocal ft=Duel.GetLocationCount(tp,LOCATION_MZONE)",
                      "\tif #g>0 then",
                      "\t\tif ft<=0 then",
                      "\t\t\tDuel.SendtoGrave(g,REASON_RULE)",
                      "\t\telseif ft>=#g then",
                      "\t\t\tDuel.SpecialSummon(g,0,tp,tp,false,false,POS_FACEUP)",
                      "\t\telse",
                      "\t\t\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                      "\t\t\tlocal sg=g:Select(tp,ft,ft,nil)",
                      "\t\t\tDuel.SpecialSummon(sg,0,tp,tp,false,false,POS_FACEUP)",
                      "\t\t\tg:Sub(sg)",
                      "\t\t\tDuel.SendtoGrave(g,REASON_RULE)",
                      "\t\tend",
                      "\tend",
                      "\tDuel.ShuffleDeck(tp)"]
        elif eff.excavate:
            exc_filter = filters.get(0, "aux.TRUE")
            funcs += ["\tlocal p=Duel.GetChainInfo(0,CHAININFO_TARGET_PLAYER)",
                      f"\tlocal g=Duel.GetDecktopGroup(p,{eff.excavate})",
                      "\tif #g==0 then return end",
                      "\tDuel.ConfirmDecktop(p,#g)",
                      f"\tlocal mg=g:Filter(function(c) return {exc_filter}(c,e,tp) end,nil)",
                      f"\tif #mg>0 and Duel.SelectYesNo(p,aux.Stringid(id,{i + 1})) then",
                      "\t\tDuel.Hint(HINT_SELECTMSG,p,HINTMSG_ATOHAND)",
                      "\t\tlocal sg=mg:Select(p,1,1,nil)",
                      "\t\tDuel.SendtoHand(sg,nil,REASON_EFFECT)",
                      "\t\tDuel.ConfirmCards(1-p,sg)",
                      "\tend",
                      "\tDuel.ShuffleDeck(p)"]
        elif eff.paired_hand:
            funcs += ["\tlocal c=e:GetHandler()",
                      "\tlocal sc=e:GetLabelObject()",
                      "\tif not sc then return end",
                      "\tlocal g=Group.FromCards(c,sc)",
                      "\tlocal fg=g:Filter(Card.IsRelateToEffect,nil,e)",
                      "\tif #fg~=2 then return end",
                      "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_SPSUMMON)",
                      "\tlocal sg=fg:FilterSelect(tp,function(c,g,e,tp) return c:IsCanBeSpecialSummoned(e,0,tp,false,false) and g:IsExists(Card.IsAbleToGrave,1,c) end,1,1,nil,fg,e,tp)",
                      "\tif #sg>0 and Duel.SpecialSummon(sg,0,tp,tp,false,false,POS_FACEUP)>0 then",
                      "\t\tDuel.SendtoGrave(g-sg,REASON_EFFECT)",
                      "\tend"]
        elif destroy_self:
            f0 = filters.get(0, "aux.TRUE")
            loc0 = _loc(steps[0])[1]
            funcs += ["\tlocal c=e:GetHandler()",
                      "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_DESTROY)",
                      f"\tlocal g=Duel.SelectMatchingCard(tp,{f0},tp,{loc0},0,1,1,c,e,tp)",
                      "\tif #g>0 and Duel.Destroy(g,REASON_EFFECT)>0 and c:IsRelateToEffect(e) then",
                      "\t\tDuel.SpecialSummon(c,0,tp,tp,false,false,POS_FACEUP)",
                      "\tend"]
        elif equip_only:
            f0 = filters.get(0, "aux.TRUE")
            loc0 = _loc(steps[0])[1]
            funcs += ["\tlocal c=e:GetHandler()",
                      "\tif Duel.GetLocationCount(tp,LOCATION_SZONE)<=0 or c:IsFacedown() or not c:IsRelateToEffect(e) then return end",
                      "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_EQUIP)",
                      f"\tlocal g=Duel.SelectMatchingCard(tp,{f0},tp,{loc0},0,1,1,nil,e,tp)",
                      "\tlocal tc=g:GetFirst()",
                      "\tif tc and Duel.Equip(tp,tc,c) then",
                      "\t\tlocal e1=Effect.CreateEffect(c)",
                      "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                      "\t\te1:SetCode(EFFECT_EQUIP_LIMIT)",
                      "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                      "\t\te1:SetLabelObject(c)",
                      "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD)",
                      "\t\te1:SetValue(function(e,c) return e:GetOwner()==c end)",
                      "\t\ttc:RegisterEffect(e1)",
                      "\tend"]
        elif target_phrase:
            target_name = "tg"
            if tcount > 1:
                # 多对象：官方从连锁信息取全部目标，再过滤掉连锁中离场/失效的
                funcs.append("\tlocal tg=Duel.GetChainInfo(0,CHAININFO_TARGET_CARDS)")
                funcs.append("\tlocal sg=tg:Filter(Card.IsRelateToEffect,nil,e)")
                funcs.append("\tif #sg==0 then return end" if tmin == 1
                             else f"\tif #sg<{tmin} then return end")
                target_name = "sg"
            else:
                # 发动时锁定的对象：处理段只取第一个目标，并校验它没有在连锁中离场/失效
                funcs.append("\tlocal tg=Duel.GetFirstTarget()")
                funcs.append("\tif not tg or not tg:IsRelateToEffect(e) then return end")
            self_include = any(
                s.actions and s.actions[0] in ("回到卡组", "回到手卡", "除外")
                and re.search(r"这张卡(?:和|与)", s.raw or "")
                for s in steps[target_step:])
            if eff.optional and not any(s.optional for s in steps):
                funcs += ["\tif not Duel.SelectYesNo(tp,aux.Stringid(id,0)) then return end"]
            # 前导步骤（费用/前置动作，如「丢弃1张手卡」）先按普通模板执行
            for k2 in range(target_step):
                st2 = steps[k2]
                if not st2.actions:
                    continue
                if k2 in token_specs:
                    spec = token_specs[k2]
                    can_summon = (f"Duel.IsPlayerCanSpecialSummonMonster(tp,{spec['code']},0,TYPES_TOKEN_MONSTER,"
                                  f"{spec['attack']},{spec['defense']},{spec['level']},{spec['race']},{spec['attr']},{spec['position']})")
                    _tk_lines = [f"\tif Duel.GetLocationCount({spec['owner']},LOCATION_MZONE)>={spec['count']} and {can_summon} then",
                                 "\t\tlocal g=Group.CreateGroup()",
                                 f"\t\tfor j=1,{spec['count']} do",
                                 f"\t\t\tg:AddCard(Duel.CreateToken(tp,{spec['code']}))",
                                 "\t\tend",
                                 f"\t\tDuel.SpecialSummon(g,0,tp,{spec['owner']},false,false,{spec['position']})",
                                 "\tend"]
                    funcs += _wrap_token_guard(_tk_lines, _token_absence_guard(eff, st2, spec))
                    continue
                _cat2, _chk2, _info2, body2 = ACTIONS[st2.actions[0]]
                tp2, loc2 = _loc(st2)
                n2 = str(st2.count or 1)
                amt2 = _amount_of(st2)
                f2 = filters.get(k2, "aux.TRUE")
                fc2 = filters[k2] + "(c,e,tp)" if k2 in filters else "true"
                _tb2 = _token_boost_reset(st2, eff, query)
                if _tb2 is not None:
                    body2 = _token_boost_body(st2, _tb2)
                funcs.append("\tDuel.BreakEffect()")
                funcs += ["\t" + _chooser_line(line, _opp_chooses(st2)).format(tp=tp2, loc=loc2, sloc=loc2 if tp2 == "tp" else "0", oloc="0" if tp2 == "tp" else loc2, n=n2, amount=amt2, f=f2,
                                              f_call=fc2, pos=_pos_of(st2),
                                              race=_transform_of(st2)[0] or "RACE_ALL",
                                              attr=_transform_of(st2)[1] or "ATTRIBUTE_ALL")
                          for line in body2]
            amount_t = _amount_of(steps[target_step])
            t_act = steps[target_step].actions[0]
            if t_act == "改变种族属性":
                race_t, attr_t = _transform_of(steps[target_step])
                funcs.append("\tlocal tc=Duel.GetFirstTarget()")
                funcs.append("\tif tc and tc:IsRelateToEffect(e) then")
                funcs.append("\t\tlocal e1=Effect.CreateEffect(e:GetHandler())")
                funcs.append("\t\te1:SetType(EFFECT_TYPE_SINGLE)")
                funcs.append("\t\te1:SetCode(EFFECT_CHANGE_RACE)")
                funcs.append("\t\te1:SetValue(%s)" % (race_t or "RACE_ALL"))
                funcs.append("\t\te1:SetReset(RESET_EVENT+RESET_PHASE+PHASE_END)")
                funcs.append("\t\ttc:RegisterEffect(e1)")
                if attr_t:
                    funcs.append("\t\tlocal e2=Effect.CreateEffect(e:GetHandler())")
                    funcs.append("\t\te2:SetType(EFFECT_TYPE_SINGLE)")
                    funcs.append("\t\te2:SetCode(EFFECT_CHANGE_ATTRIBUTE)")
                    funcs.append("\t\te2:SetValue(%s)" % attr_t)
                    funcs.append("\t\te2:SetReset(RESET_EVENT+RESET_PHASE+PHASE_END)")
                    funcs.append("\t\ttc:RegisterEffect(e2)")
                funcs.append("\tend")
            else:
                op_lines = SINGLE_OPS[t_act]
                if t_act in ("攻击力", "守备力") and re.search(
                        rf"{t_act}(?:直到[^。；，]{{0,16}})?变成0", steps[target_step].raw or ""):
                    final_code = "EFFECT_SET_ATTACK_FINAL" if t_act == "攻击力" else "EFFECT_SET_DEFENSE_FINAL"
                    op_lines = [line.replace("EFFECT_UPDATE_ATTACK", final_code)
                                .replace("EFFECT_UPDATE_DEFENSE", final_code) for line in op_lines]
                    amount_t = 0
                copy_target_level = (t_act == "自我特殊召唤" and any(
                    "等级变成和作为对象的怪兽相同" in (st.raw or "")
                    for st in steps[target_step + 1:]))
                if copy_target_level:
                    funcs += ["\tlocal c=e:GetHandler()",
                              "\tif c:IsRelateToEffect(e) and Duel.SpecialSummonStep(c,0,tp,tp,false,false,POS_FACEUP) then",
                              "\t\tlocal e1=Effect.CreateEffect(c)",
                              "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                              "\t\te1:SetCode(EFFECT_CHANGE_LEVEL)",
                              "\t\te1:SetValue(tg:GetLevel())",
                              "\t\te1:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_DISABLE)",
                              "\t\tc:RegisterEffect(e1)",
                              "\t\tDuel.SpecialSummonComplete()",
                              "\tend"]
                else:
                    destroy_followup = (t_act == "破坏" and target_step + 1 < len(steps)
                                        and any(st.actions and st.actions[0] in ("特殊召唤", "自我特殊召唤")
                                                for st in steps[target_step + 1:]))
                    if destroy_followup:
                        op_lines = [line.replace(
                            "Duel.Destroy(tg,REASON_EFFECT)",
                            f"if Duel.Destroy({target_name},REASON_EFFECT)==0 then return end")
                            for line in op_lines]
                    if self_include:
                        if not _dyn_rec:
                            funcs.append("\tlocal c=e:GetHandler()")
                        funcs.append("\tif not c:IsRelateToEffect(e) then return end")
                        funcs.append(f"\t{target_name}:AddCard(c)")
                    funcs += ["\t" + re.sub(r"\btg\b", target_name, line.format(amount=amount_t))
                              for line in op_lines
                              if not (t_act == "加入手卡" and "LOCATION_DECK" not in (ttp + tloc)
                                      and not re.search(r"(?:墓地[·・]除外|除外[·・]墓地)",
                                                        steps[target_step].raw or "")
                                      and "ConfirmCards" in line)]
            if eff.added_card_lock and t_act == "加入手卡" and tcount == 1:
                funcs += ["\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                          "\te1:SetType(EFFECT_TYPE_FIELD)",
                          "\te1:SetCode(EFFECT_CANNOT_SUMMON)",
                          "\te1:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                          "\te1:SetTargetRange(1,0)",
                          "\te1:SetTarget(function(e,c) return c:IsCode(e:GetLabel()) end)",
                          "\te1:SetLabel(tg:GetCode())",
                          "\te1:SetReset(RESET_PHASE+PHASE_END)",
                          "\tDuel.RegisterEffect(e1,tp)",
                          "\tlocal e2=e1:Clone()",
                          "\te2:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                          "\tDuel.RegisterEffect(e2,tp)",
                          "\tlocal e3=e1:Clone()",
                          "\te3:SetCode(EFFECT_CANNOT_MSET)",
                          "\tDuel.RegisterEffect(e3,tp)",
                          "\tlocal e4=e1:Clone()",
                          "\te4:SetCode(EFFECT_CANNOT_ACTIVATE)",
                          "\te4:SetValue(function(e,re,tp) return re:GetHandler():IsCode(e:GetLabel()) and re:IsActiveType(TYPE_MONSTER) end)",
                          "\tDuel.RegisterEffect(e4,tp)"]
            # 取对象 + 后续步骤（如「以…为对象发动。破坏。那之后抽1张」）：
            # 对象只锁目标段，后续步骤按原模板追加，不能丢。
            for k2, st2 in enumerate(steps[target_step + 1:], start=target_step + 1):
                if (t_act == "自我特殊召唤"
                        and "等级变成和作为对象的怪兽相同" in (st2.raw or "")):
                    continue
                if _is_self_add(st2):
                    funcs.append("\tDuel.BreakEffect()")
                    funcs += ["\tlocal c=e:GetHandler()",
                              "\tif c:IsRelateToEffect(e) then",
                              "\t\tDuel.SendtoHand(c,nil,REASON_EFFECT)",
                              "\tend"]
                    continue
                cat2, check2, info2, body2 = ACTIONS[st2.actions[0]]
                tp2, loc2 = _loc(st2)
                n2 = str(st2.count or 1)
                amt2 = _amount_of(st2)
                f2 = filters.get(k2, "aux.TRUE")
                fc2 = filters[k2] + "(c,e,tp)" if k2 in filters else "true"
                _tb2 = _token_boost_reset(st2, eff, query)
                if _tb2 is not None:
                    body2 = _token_boost_body(st2, _tb2)
                funcs.append("\tDuel.BreakEffect()")
                if k2 in token_specs:
                    spec = token_specs[k2]
                    can_summon = (f"Duel.IsPlayerCanSpecialSummonMonster(tp,{spec['code']},0,TYPES_TOKEN_MONSTER,"
                                  f"{spec['attack']},{spec['defense']},{spec['level']},{spec['race']},{spec['attr']},{spec['position']})")
                    _tk_lines = [f"\tif Duel.GetLocationCount({spec['owner']},LOCATION_MZONE)>={spec['count']} and {can_summon} then",
                                 "\t\tlocal g=Group.CreateGroup()",
                                 f"\t\tfor j=1,{spec['count']} do",
                                 f"\t\t\tg:AddCard(Duel.CreateToken(tp,{spec['code']}))",
                                 "\t\tend",
                                 f"\t\tDuel.SpecialSummon(g,0,tp,{spec['owner']},false,false,{spec['position']})",
                                 "\tend"]
                    funcs += _wrap_token_guard(_tk_lines, _token_absence_guard(eff, st2, spec))
                    continue
                if st2.optional:
                    _parts2 = []
                    if st2.condition:
                        _parts2.append(st2.condition)
                    if check2:
                        _parts2.append(check2.format(
                            tp=tp2, loc=loc2, sloc=loc2 if tp2 == "tp" else "0",
                            oloc="0" if tp2 == "tp" else loc2, n=n2, amount=amt2, f=f2,
                            f_call=fc2, pos=_pos_of(st2)))
                    _parts2.append("Duel.SelectYesNo(tp,aux.Stringid(id,0))")
                    funcs.append("\tif " + " and ".join(_parts2) + " then")
                    funcs += ["\t\t" + _chooser_line(line, _opp_chooses(st2)).format(tp=tp2, loc=loc2, sloc=loc2 if tp2 == "tp" else "0", oloc="0" if tp2 == "tp" else loc2, n=n2, amount=amt2, f=f2,
                                                   f_call=fc2, pos=_pos_of(st2),
                                                   race=_transform_of(st2)[0] or "RACE_ALL",
                                                   attr=_transform_of(st2)[1] or "ATTRIBUTE_ALL")
                              for line in body2]
                    funcs.append("\tend")
                else:
                    funcs += ["\t" + _chooser_line(line, _opp_chooses(st2)).format(tp=tp2, loc=loc2, sloc=loc2 if tp2 == "tp" else "0", oloc="0" if tp2 == "tp" else loc2, n=n2, amount=amt2, f=f2,
                                                 f_call=fc2, pos=_pos_of(st2),
                                                 race=_transform_of(st2)[0] or "RACE_ALL",
                                                 attr=_transform_of(st2)[1] or "ATTRIBUTE_ALL")
                              for line in body2]
        else:
            if eff.optional and not any(s.optional for s in steps):
                funcs += ["\tif not Duel.SelectYesNo(tp,aux.Stringid(id,0)) then return end"]
            _token_equip = {k for k in token_specs
                            if k + 1 < len(steps) and _equip_self_step(steps[k + 1])}
            _skip = {k + 1 for k in _token_equip}
            for k, st in enumerate(steps):
                if k in _skip:
                    continue
                if k:
                    funcs.append("\tDuel.BreakEffect()")
                if k in _token_equip:
                    spec = token_specs[k]
                    can_summon = (f"Duel.IsPlayerCanSpecialSummonMonster(tp,{spec['code']},0,TYPES_TOKEN_MONSTER,"
                                  f"{spec['attack']},{spec['defense']},{spec['level']},{spec['race']},{spec['attr']},{spec['position']})")
                    _tk_lines = [f"\tif Duel.GetLocationCount({spec['owner']},LOCATION_MZONE)>={spec['count']} and {can_summon} then",
                                 f"\t\tlocal tc=Duel.CreateToken(tp,{spec['code']})",
                                 f"\t\tif Duel.SpecialSummon(tc,0,tp,{spec['owner']},false,false,{spec['position']})~=0 then",
                                 "\t\t\tlocal ec=e:GetHandler()",
                                 "\t\t\tDuel.Equip(tp,ec,tc)",
                                 "\t\t\tlocal eqe=Effect.CreateEffect(tc)",
                                 "\t\t\teqe:SetType(EFFECT_TYPE_SINGLE)",
                                 "\t\t\teqe:SetCode(EFFECT_EQUIP_LIMIT)",
                                 "\t\t\teqe:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                                 "\t\t\teqe:SetReset(RESET_EVENT+RESETS_STANDARD)",
                                 "\t\t\teqe:SetValue(function(e,c) return e:GetOwner()==c end)",
                                 "\t\t\tec:RegisterEffect(eqe)",
                                 "\t\tend",
                                 "\tend"]
                    funcs += _wrap_token_guard(_tk_lines, _token_absence_guard(eff, st, spec))
                    continue
                if k in token_specs:
                    spec = token_specs[k]
                    can_summon = (f"Duel.IsPlayerCanSpecialSummonMonster(tp,{spec['code']},0,TYPES_TOKEN_MONSTER,"
                                  f"{spec['attack']},{spec['defense']},{spec['level']},{spec['race']},{spec['attr']},{spec['position']})")
                    _tk_lines = [f"\tif Duel.GetLocationCount({spec['owner']},LOCATION_MZONE)>={spec['count']} and {can_summon} then",
                                 "\t\tlocal g=Group.CreateGroup()",
                                 f"\t\tfor j=1,{spec['count']} do",
                                 f"\t\t\tg:AddCard(Duel.CreateToken(tp,{spec['code']}))",
                                 "\t\tend",
                                 f"\t\tDuel.SpecialSummon(g,0,tp,{spec['owner']},false,false,{spec['position']})",
                                 "\tend"]
                    funcs += _wrap_token_guard(_tk_lines, _token_absence_guard(eff, st, spec))
                    continue
                if k in add_ss:
                    tp, loc = _loc(st)
                    funcs += [
                        "\tlocal spchk=Duel.GetLocationCount(tp,LOCATION_MZONE)>0",
                        "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_OPERATECARD)",
                        f"\tlocal g=Duel.SelectMatchingCard(tp,{filters[k]},tp,{loc},0,1,1,nil,e,tp,spchk)",
                        "\tlocal tc=g:GetFirst()",
                        "\tif tc then",
                        "\t\tif spchk and tc:IsCanBeSpecialSummoned(e,0,tp,false,false) and (not tc:IsAbleToHand() or Duel.SelectOption(tp,1190,1152)==1) then",
                        "\t\t\tDuel.SpecialSummon(tc,0,tp,tp,false,false,POS_FACEUP)",
                        "\t\telse",
                        "\t\t\tDuel.SendtoHand(tc,nil,REASON_EFFECT)",
                        "\t\t\tDuel.ConfirmCards(1-tp,tc)",
                        "\t\tend",
                        "\tend",
                    ]
                    continue
                if _is_self_add(st):
                    funcs += ["\tlocal c=e:GetHandler()",
                              "\tif c:IsRelateToEffect(e) then",
                              "\t\tDuel.SendtoHand(c,nil,REASON_EFFECT)",
                              "\tend"]
                    continue
                cat, check, info, body = ACTIONS[st.actions[0]]
                if st.actions[0] == "无效" and "怪兽" in (st.raw or ""):
                    reset = "RESET_EVENT+RESETS_STANDARD"
                    if "直到回合结束" in (st.raw or "") or "这个回合" in (st.raw or ""):
                        reset += "+RESET_PHASE+PHASE_END"
                    body = [
                        "Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_DISABLE)",
                        "local g=Duel.SelectMatchingCard(tp,aux.NegateMonsterFilter,tp,{sloc},{oloc},{n},{n},nil)",
                        "local tc=g:GetFirst()",
                        "if tc then",
                        "\tDuel.NegateRelatedChain(tc,RESET_TURN_SET)",
                        "\tlocal e1=Effect.CreateEffect(e:GetHandler())",
                        "\te1:SetType(EFFECT_TYPE_SINGLE)",
                        "\te1:SetCode(EFFECT_DISABLE)",
                        f"\te1:SetReset({reset})",
                        "\ttc:RegisterEffect(e1)",
                        "\tlocal e2=Effect.CreateEffect(e:GetHandler())",
                        "\te2:SetType(EFFECT_TYPE_SINGLE)",
                        "\te2:SetCode(EFFECT_DISABLE_EFFECT)",
                        "\te2:SetValue(RESET_TURN_SET)",
                        f"\te2:SetReset({reset})",
                        "\ttc:RegisterEffect(e2)",
                        "end",
                    ]
                if st.actions[0] == "放置" and "场地区域" in (st.raw or ""):
                    body = [line.replace("LOCATION_MZONE", "LOCATION_FZONE") for line in body]
                if st.actions[0] == "连接召唤" and "包含这张卡" in (st.raw or ""):
                    body = [line.replace("Card.IsLinkSummonable",
                                         "function(c) return c:IsLinkSummonable(nil,e:GetHandler()) end")
                            .replace("Duel.LinkSummon(tp,tc,nil)",
                                     "Duel.LinkSummon(tp,tc,nil,e:GetHandler())") for line in body]
                if st.actions[0] == "连接召唤" and eff.link_battle_lock:
                    link_call = ("Duel.LinkSummon(tp,tc,nil,e:GetHandler())"
                                 if "包含这张卡" in (st.raw or "") else "Duel.LinkSummon(tp,tc,nil)")
                    granted_body = []
                    for line in body:
                        if link_call not in line:
                            granted_body.append(line)
                            continue
                        indent = line[:len(line) - len(line.lstrip())]
                        granted_body += [
                            line.replace(link_call, f"if {link_call}~=0 then"),
                            indent + "\tlocal le=Effect.CreateEffect(e:GetHandler())",
                            indent + "\tle:SetType(EFFECT_TYPE_FIELD)",
                            indent + "\tle:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                            indent + "\tle:SetCode(EFFECT_CANNOT_ACTIVATE)",
                            indent + "\tle:SetRange(LOCATION_MZONE)",
                            indent + "\tle:SetTargetRange(0,1)",
                            indent + "\tle:SetValue(1)",
                            indent + "\tle:SetCondition(function(e) return Duel.GetAttacker()==e:GetHandler() "
                                     "or Duel.GetAttackTarget()==e:GetHandler() end)",
                            indent + "\tle:SetReset(RESET_EVENT+RESETS_STANDARD)",
                            indent + "\ttc:RegisterEffect(le)",
                            indent + "end",
                        ]
                    body = granted_body
                if st.actions[0] == "送去墓地" and "卡组上面" in (st.raw or ""):
                    body = [f"Duel.DiscardDeck(tp,{_num_of(st.raw or '', st.count or 3)},REASON_EFFECT)"]
                if st.actions[0] == "自我特殊召唤":
                    _pos = "POS_FACEUP"
                    if "里侧守备" in (st.raw or ""):
                        _pos = "POS_FACEDOWN_DEFENSE"
                    elif "守备表示" in (st.raw or ""):
                        _pos = "POS_FACEUP_DEFENSE"
                    if _pos != "POS_FACEUP":
                        body = [line.replace("POS_FACEUP", _pos) if "SpecialSummon(c" in line else line
                                for line in body]
                tp, loc = _step_loc(st, eff)
                n = str(st.count or 1)
                amount = _amount_of(st)
                if _dyn_rec:
                    amount = f"c:GetLevel()*{_dyn_rec}"
                f = filters.get(k, "aux.TRUE")
                fcall = filters[k] + "(c,e,tp)" if k in filters else "true"
                _tb_reset = _token_boost_reset(st, eff, query) if not target_phrase else None
                if _tb_reset is not None:
                    body = _token_boost_body(st, _tb_reset)
                if (st.actions[0] == "加入手卡" and "LOCATION_DECK" not in loc
                        and not re.search(r"(?:墓地[·・]被?除外|除外[·・]墓地)",
                                          (st.raw or "") + (eff.src_text or ""))):
                    body = [line for line in body if "ConfirmCards" not in line]
                if (st.actions[0] == "攻击力" and "守备力" in st.actions
                        and _tb_reset is None and body[-1] == "end"):
                    body = body[:-1] + ["\tlocal e2=e1:Clone()",
                                       "\te2:SetCode(EFFECT_UPDATE_DEFENSE)",
                                       "\ttc:RegisterEffect(e2)", "end"]
                if (st.actions[0] == "召唤" and k
                        and steps[k - 1].actions[0] == "加入手卡"
                        and "卡组" in (steps[k - 1].raw or "")):
                    body.insert(0, "Duel.ShuffleHand(tp)")
                if st.optional:
                    _parts = []
                    if st.condition:
                        _parts.append(st.condition)
                    if check:
                        _parts.append(check.format(
                            tp=tp, loc=loc, sloc=loc if tp == "tp" else "0",
                            oloc="0" if tp == "tp" else loc, n=n, amount=amount, f=f,
                            f_call=fcall, pos=_pos_of(st)))
                    _parts.append("Duel.SelectYesNo(tp,aux.Stringid(id,0))")
                    funcs.append("\tif " + " and ".join(_parts) + " then")
                    funcs += ["\t\t" + _chooser_line(line, _opp_chooses(st)).format(
                        tp=tp, loc=loc, sloc=loc if tp == "tp" else "0", oloc="0" if tp == "tp" else loc, n=n, amount=amount, f=f, f_call=fcall,
                        pos=_pos_of(st),
                        race=_transform_of(st)[0] or "RACE_ALL",
                        attr=_transform_of(st)[1] or "ATTRIBUTE_ALL") for line in body]
                    funcs.append("\tend")
                else:
                    funcs += ["\t" + _chooser_line(line, _opp_chooses(st)).format(
                        tp=tp, loc=loc, sloc=loc if tp == "tp" else "0", oloc="0" if tp == "tp" else loc, n=n, amount=amount, f=f, f_call=fcall,
                        pos=_pos_of(st),
                        race=_transform_of(st)[0] or "RACE_ALL",
                        attr=_transform_of(st)[1] or "ATTRIBUTE_ALL") for line in body]
                if (_tb_reset is not None and "选自己场上" in (query or "")
                        and "那只怪兽" in (query or "")):
                    _tk_spec = next(iter(token_specs.values()), None)
                    if _tk_spec is not None:
                        funcs += _token_tweak_lines(query, _tk_spec)
                if eff.leave_redirect and st.actions[0] == "自我特殊召唤":
                    funcs += ["\tif c:IsOnField() then",
                              "\t\tlocal e1=Effect.CreateEffect(c)",
                              "\t\te1:SetType(EFFECT_TYPE_SINGLE)",
                              "\t\te1:SetCode(EFFECT_LEAVE_FIELD_REDIRECT)",
                              "\t\te1:SetProperty(EFFECT_FLAG_CANNOT_DISABLE)",
                              "\t\te1:SetReset(RESET_EVENT+RESETS_REDIRECT)",
                              "\t\te1:SetValue(LOCATION_REMOVED)",
                              "\t\tc:RegisterEffect(e1,true)",
                              "\tend"]
        hand_lock_card = None
        if getattr(eff, "to_hand_lock", None):
            if target_phrase and t_act == "加入手卡" and tcount == 1:
                hand_lock_card = "tg"
            elif len(steps) == 1 and steps[0].actions and steps[0].actions[0] == "加入手卡":
                hand_lock_card = "g:GetFirst()"
        if hand_lock_card:
            _who, _source_code = eff.to_hand_lock
            _rng = "1,0" if _who == "自己" else "0,1"
            funcs += [
                f"\tlocal hc={hand_lock_card}",
                "\tif hc and hc:IsLocation(LOCATION_HAND) then",
                "\t\tlocal he=Effect.CreateEffect(e:GetHandler())",
                "\t\the:SetType(EFFECT_TYPE_FIELD)",
                "\t\the:SetCode(EFFECT_CANNOT_TO_HAND)",
                "\t\the:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                f"\t\the:SetTargetRange({_rng})",
                "\t\the:SetLabel(hc:GetAttribute())",
                "\t\the:SetTarget(function(e,c,tp,re) return re and c:IsAttribute(e:GetLabel()) "
                f"and re:GetHandler():IsCode({_source_code}) end)",
                "\t\the:SetReset(RESET_PHASE+PHASE_END)",
                "\t\tDuel.RegisterEffect(he,tp)",
                "\tend",
            ]
        if getattr(eff, "extra_lock", None):
            lock_expr = _extra_lock_expr(eff.extra_lock)
            if lock_expr != "false":
                funcs += [
                    "\tlocal le=Effect.CreateEffect(e:GetHandler())",
                    "\tle:SetType(EFFECT_TYPE_FIELD)",
                    "\tle:SetCode(EFFECT_CANNOT_SPECIAL_SUMMON)",
                    "\tle:SetProperty(EFFECT_FLAG_PLAYER_TARGET)",
                    "\tle:SetTargetRange(1,0)",
                    "\tle:SetTarget(function(e,c) return " + lock_expr + " end)",
                    "\tle:SetReset(RESET_PHASE+PHASE_END)",
                    "\tDuel.RegisterEffect(le,tp)",
                ]
        for _who, _desc in getattr(eff, "activate_lock", []) or []:
            act_expr = _activate_lock_expr(_desc)
            if act_expr == "false":
                continue
            _rng = "1,0" if _who == "自己" else "0,1"
            funcs += [
                "\tlocal ae=Effect.CreateEffect(e:GetHandler())",
                f"\tae:SetDescription(aux.Stringid(id,{i + 1}))",
                "\tae:SetType(EFFECT_TYPE_FIELD)",
                "\tae:SetCode(EFFECT_CANNOT_ACTIVATE)",
                "\tae:SetProperty(EFFECT_FLAG_PLAYER_TARGET+EFFECT_FLAG_CLIENT_HINT)",
                f"\tae:SetTargetRange({_rng})",
                "\tae:SetValue(function(e,re,tp) return " + act_expr + " end)",
                "\tae:SetReset(RESET_PHASE+PHASE_END)",
                "\tDuel.RegisterEffect(ae,tp)",
            ]
        if getattr(eff, "battle_followups", None):
            funcs.append("\tlocal bfc=e:GetHandler()")
            if "indestructable" in eff.battle_followups:
                funcs += [
                    "\tlocal bfi=Effect.CreateEffect(bfc)",
                    "\tbfi:SetType(EFFECT_TYPE_SINGLE)",
                    "\tbfi:SetCode(EFFECT_INDESTRUCTABLE_COUNT)",
                    "\tbfi:SetCountLimit(1)",
                    f"\tbfi:SetCondition(s.bfindcon{i})",
                    f"\tbfi:SetValue(s.bfindct{i})",
                    "\tbfi:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                    "\tbfc:RegisterEffect(bfi)",
                ]
            if "extra_attack" in eff.battle_followups:
                funcs += [
                    "\tlocal bfa=Effect.CreateEffect(bfc)",
                    "\tbfa:SetType(EFFECT_TYPE_SINGLE)",
                    "\tbfa:SetCode(EFFECT_EXTRA_ATTACK)",
                    "\tbfa:SetValue(1)",
                    "\tbfa:SetReset(RESET_EVENT+RESETS_STANDARD+RESET_PHASE+PHASE_END)",
                    "\tbfc:RegisterEffect(bfa)",
                ]
        funcs.append("end")
        if "indestructable" in getattr(eff, "battle_followups", []):
            funcs += [
                f"function s.bfindcon{i}(e,c)",
                "\tlocal ph=Duel.GetCurrentPhase()",
                "\treturn ph>=PHASE_BATTLE_START and ph<=PHASE_BATTLE",
                "end",
                f"function s.bfindct{i}(e,re,r,rp)",
                "\treturn bit.band(r,REASON_BATTLE)~=0",
                "end",
            ]

        if conds:
            funcs += [f"function s.con{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\treturn " + " and ".join(conds), "end"]
        if equip_lost:
            funcs += [f"function s.eqcon{i}(e,tp,eg,ep,ev,re,r,rp)",
                      "\tlocal c=e:GetHandler()",
                      "\tlocal ec=c:GetPreviousEquipTarget()",
                      "\treturn ec and c:IsReason(REASON_LOST_TARGET) and ec:IsReason(REASON_RELEASE)",
                      "end"]

    has_proc = kind not in ("spell", "trap") and any(e.procedure for e in effects)
    if idx == 0 and not has_proc:
        # 「解析出了效果但一个动作都没识别出来」和「整张卡根本没有效果文本」是两件事：
        # 后者给空脚本，前者必须留空壳提醒用户（否则真效果会被悄悄吞掉）。
        has_effect_text = bool(_EFFECT_TEXT.search(query))
        if not effects and not has_effect_text:
            # 整张卡只有风味文本/召唤素材/规则说明：官方脚本对这类卡通常不注册效果，
            # 所以这里给一个能加载的空脚本，而不是凭空造一个什么都不做的效果。
            head.append("\t-- 这张卡没有需要生成的效果（风味文本/召唤素材/规则文本）")
        else:
            if not allow_stub:
                raise SystemExit("没有可生成的动作")
            head += _stub(kind, _mechanism_of(query))
    head.append("end")
    if "同一连锁上不能发动" in (query or ""):
        # 同一卡名的各编号效果共享连锁标记。chk==0 只检查，目标阶段才登记；
        # 在每个普通 target 的统一入口注入，覆盖检索、自特召与属性选项等模板。
        chain_check = f"\tif chk==0 and Duel.GetFlagEffect(tp,id)~=0 then return false end"
        chain_register = "\tif chk~=0 then Duel.RegisterFlagEffect(tp,id,RESET_CHAIN,0,1) end"
        for pos, line in enumerate(funcs):
            if re.match(r"function s\.tg\d+\(", line):
                funcs[pos + 1:pos + 1] = [chain_check, chain_register]
    # 「把手卡的这张卡给对方观看才能发。这张卡从手卡特殊召唤」：官方把展示放在结算时
    # （对应消息 CONFIRM_CARDS 在连锁处理中），生成里只保留发动时的是否公开检查。
    for pos, line in enumerate(funcs):
        m = re.match(r"function s\.op(\d+)\(e,tp,eg,ep,ev,re,r,rp\)$", line)
        if not m:
            continue
        eff_i = int(m.group(1)) - 1
        if not (0 <= eff_i < len(effects)):
            continue
        eff = effects[eff_i]
        if (eff.cost and eff.cost[0] == "把手卡的这张卡给对方观看"
                and "这张卡从手卡特殊召唤" in (eff.src_text or "")):
            funcs[pos + 1:pos + 1] = ["\tDuel.ConfirmCards(1-tp,e:GetHandler())"]
    # 「从卡组把1张同名卡只有1张的卡加入手卡…进而可以将该怪兽特殊召唤」：
    # 官方先检索加手，再对该卡本身做可选的通常召唤怪兽特召（70200016）。
    for pos, line in enumerate(funcs):
        m = re.match(r"function s\.op(\d+)\(e,tp,eg,ep,ev,re,r,rp\)$", line)
        if not m:
            continue
        ei = int(m.group(1)) - 1
        if not (0 <= ei < len(effects)):
            continue
        eff = effects[ei]
        st = eff.steps or []
        if not (len(st) >= 3 and st[0].actions and st[0].actions[0] == "加入手卡"
                and any(s.actions and s.actions[0] == "特殊召唤"
                        and ("该怪兽" in (s.raw or "") or "那只怪兽" in (s.raw or ""))
                        for s in st[1:])
                and any(("加入手牌" in (s.raw or "") or "加入手卡" in (s.raw or ""))
                        and "通常召唤" in (s.raw or "") for s in st[1:])):
            continue
        end_pos = pos + 1
        while end_pos < len(funcs) and funcs[end_pos] != "end":
            end_pos += 1
        filt = (f"s.f{ei + 1}_0"
                if any(x.startswith(f"function s.f{ei + 1}_0(") for x in funcs)
                else "aux.TRUE")
        funcs[pos + 1:end_pos] = [
            "\tDuel.Hint(HINT_SELECTMSG,tp,HINTMSG_ATOHAND)",
            f"\tlocal g=Duel.SelectMatchingCard(tp,{filt},tp,LOCATION_DECK,0,1,1,nil,e,tp)",
            "\tlocal tc=g:GetFirst()",
            "\tif not tc then return end",
            "\tif Duel.SendtoHand(g,nil,REASON_EFFECT)>0 and tc:IsLocation(LOCATION_HAND) then",
            "\t\tDuel.ConfirmCards(1-tp,g)",
            "\t\tif tc:IsSummonableCard() and Duel.GetLocationCount(tp,LOCATION_MZONE)>0 and tc:IsCanBeSpecialSummoned(e,0,tp,false,false) and Duel.SelectYesNo(tp,aux.Stringid(id,0)) then",
            "\t\t\tDuel.BreakEffect()",
            "\t\t\tDuel.SpecialSummon(tc,0,tp,tp,false,false,POS_FACEUP)",
            "\t\tend",
            "\tend",
        ]
    joined_head = "\n".join(head)
    if (kind in ("spell", "trap") and "EFFECT_TYPE_ACTIVATE" not in joined_head
            and "TRIGGER" in joined_head):
        # 魔陷只有非发动触发效果时，官方通常仍注册一个裸发动效果（如 13500604）
        idx += 1
        i = idx
        extra = [
            f"\t-- 效果{i}：这张卡的发动",
            f"\tlocal e{i}=Effect.CreateEffect(c)",
            f"\te{i}:SetType(EFFECT_TYPE_ACTIVATE)",
            f"\te{i}:SetCode(EVENT_FREE_CHAIN)",
            f"\tc:RegisterEffect(e{i})",
        ]
        if head and head[-1] in ("\tend", "end"):
            head[-1:-1] = extra
        else:
            head.extend(extra)
    text = "\n".join(head + funcs) + "\n"
    # 本引擎的 constant.lua 未定义这些新常量（新版 ygopro 才有），直接引用会触发运行错误。
    # 提示类常量只影响 UI，映射到已有的 HINTMSG_EFFECT 即可；CATEGORY_GRAVE_ACTION 置 0。
    _shims = []
    if "HINTMSG_DISABLE" in text:
        _shims.append("HINTMSG_DISABLE=HINTMSG_DISABLE or HINTMSG_EFFECT")
    if "HINTMSG_OPERATECARD" in text:
        _shims.append("HINTMSG_OPERATECARD=HINTMSG_OPERATECARD or HINTMSG_EFFECT")
    if "CATEGORY_GRAVE_ACTION" in text:
        _shims.append("CATEGORY_GRAVE_ACTION=CATEGORY_GRAVE_ACTION or 0")
    if "TYPE_DUAL" in text:
        _shims.append("TYPE_DUAL=TYPE_DUAL or TYPE_GEMINI")
    if "SUMMON_TYPE_DUAL" in text:
        _shims.append("SUMMON_TYPE_DUAL=SUMMON_TYPE_DUAL or SUMMON_TYPE_GEMINI")
    if _shims:
        text = text.replace("local s,id=GetID()",
                            "local s,id=GetID()\n" + "\n".join(_shims), 1)
    return text
