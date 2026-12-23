"""规则解析：中文效果描述 -> 槽位（时点/动作/对象/数量/种族/属性）。"""
from __future__ import annotations

import re

from .corpus import ACTION_NAMES, ACTIONS

CN_NUM = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
NUM_CN = r"(\d+|[一二两三四五六七八九十])\s*([张只枚个种])"

_STAT_NON_ACTION_RE = re.compile(
    r"^(?:数值|超过|相差|最低|最高|较低|较高|不同|相等|一半|的数值|的相差|的怪兽|的那|的卡"
    r"|中较高|中较低|\d+(?:以下|以上|的|而|星))")
_STAT_FILTER_PAIR_RE = re.compile(r"^[·和与]?(?:攻击力|守备力)?中?(?:较高|较低|高|低|最大|最小)")
_STAT_COMPARE_RE = re.compile(r"^(?:和|或|与)[^。；，]{0,8}?(?:不同|相同|相等)")
_STAT_DAMAGE_RE = re.compile(r"给与[^。；，]{0,40}?伤害")


def _stat_mention_is_non_action(probe: str, start: int, end: int) -> bool:
    """「攻击力/守备力」被用作筛选条件、数值引用或伤害计算说明时不算改攻守动作。

    例：「从卡组把1只攻击力1000而守备力1000的仪式怪兽加入手卡」、
    「给与对方为攻击力超过那个守备力的数值的战斗伤害」「攻击力最低的怪兽」。
    """
    right = probe[end:]
    if _STAT_NON_ACTION_RE.match(right):
        return True
    if _STAT_FILTER_PAIR_RE.match(right):
        return True
    if _STAT_COMPARE_RE.match(right):
        return True
    if _STAT_DAMAGE_RE.search(probe):
        return True
    return False

RACE_CN2JA = {"战士": "戦士", "魔法师": "魔法使い", "天使": "天使", "恶魔": "悪魔", "不死": "アンデット",
              "机械": "機械", "水": "水", "炎": "炎", "岩石": "岩石", "鸟兽": "鳥獣", "植物": "植物",
              "昆虫": "昆虫", "雷": "雷", "龙": "ドラゴン", "兽战士": "獣戦士", "兽": "獣",
              "恐龙": "恐竜", "鱼": "魚", "海龙": "海竜", "爬虫类": "爬虫類", "念动力": "念動力",
              "幻神兽": "幻神獣", "幻龙": "幻竜", "电子界": "サイバース", "幻想魔": "幻想魔"}
RACE_RE = rf"({'|'.join(sorted(RACE_CN2JA, key=len, reverse=True))})族"
RACE_JA_RE = (r"(戦士|魔法使い|天使|悪魔|アンデット|機械|岩石|鳥獣|植物|昆虫|雷|獣戦士|獣|恐竜|魚|海竜|"
              r"爬虫類|念動力|幻神獣|幻竜|サイバース|幻想魔|ドラゴン|水|炎)族")

ATTR_CN2JA = {"光": "光", "暗": "闇", "地": "地", "水": "水", "炎": "炎", "风": "風", "神": "神"}
ATTR_RE = r"(光|暗|地|水|炎|风|神)属性"
ATTR_JA_RE = r"(光|闇|地|水|炎|風|神)属性"

KIND_CN2JA = {"效果": "効果モンスター", "通常": "通常モンスター", "融合": "融合モンスター",
              "同调": "シンクロモンスター", "超量": "エクシーズモンスター", "连接": "リンクモンスター",
              "仪式": "儀式モンスター", "灵摆": "ペンデュラムモンスター",
              "魔法卡": "通常魔法", "陷阱卡": "通常罠"}
KIND_CN = {"效果": "效果怪兽", "通常": "通常怪兽", "融合": "融合怪兽", "同调": "同调怪兽",
           "超量": "超量怪兽", "连接": "连接怪兽", "仪式": "仪式怪兽", "灵摆": "灵摆怪兽",
           "魔法卡": "通常魔法", "陷阱卡": "通常陷阱"}
NON_MONSTER = {"魔法卡", "陷阱卡"}

TARGETS = [
    ("对方场上", r"对方场上|对手场上"), ("自己场上", r"自己场上|我方场上"),
    ("对方", r"对方|对手"), ("自己", r"自己|我方|我"), ("这张卡", r"这张卡|此卡"),
    ("卡组", r"卡组|牌组"), ("墓地", r"墓地"), ("手卡", r"手[卡牌]"),
    ("额外卡组", r"额外卡组"),
]
TIMING_RE = re.compile(
    r"((?:这张卡|自己|对方|对方怪兽|自己怪兽)?[^，。；,]{0,16}?"
    r"(?:召唤成功|特殊召唤成功|反转|攻击宣言|被攻击|被战斗破坏|被效果破坏|被破坏|被送去墓地|被除外|"
    r"送去墓地|除外|被解放|解放|召唤|特殊召唤|攻击|发动|破坏)?的?(?:(?<!计)时|场合))"
)
# 阶段类时点：官方写「自己·对方的主要阶段」「对方的准备阶段」等（语料 292 段含「主要阶段」）
PHASE_RE = re.compile(
    r"((?:(?:自己[·・]对方|双方|对方|自己)的?)?"
    r"(?:主要阶段[12]?(?:以及|和|与|·|・)战斗阶段|战斗阶段(?:以及|和|与|·|・)主要阶段[12]?|"
    r"主要阶段[12]?|准备阶段|结束阶段|战斗阶段|抽卡阶段|回合))"
)


def _inside_quotes(text: str, start: int, end: int) -> bool:
    """判断命中是否落在「」『』“”这类引号内部（卡名里常含「时」「场合」）。"""
    depth = 0
    opening = "「『“"
    closing = "」』”"
    for ch in text[:end]:
        if ch in opening:
            depth += 1
        elif ch in closing and depth > 0:
            depth -= 1
    return depth > 0


def cn2int(s: str) -> int | None:
    if s.isdigit():
        return int(s)
    if s in CN_NUM:
        return CN_NUM[s]
    if s.startswith("十"):
        return 10 + CN_NUM.get(s[1:], 0)
    return None


# 口语 -> 规范词，先归一化再走规则，能吃掉大部分"土话"
SYNONYMS = {
    "对面": "对方", "消失": "破坏", "扬了": "破坏", "抬走": "破坏", "炸掉": "破坏",
    "康掉": "无效", "康": "无效", "摸": "抽", "打我": "被攻击",
    "拉一只": "特殊召唤1只", "拉出": "特殊召唤", "叠": "超量召唤",
}


def normalize_text(q: str) -> str:
    for k, v in SYNONYMS.items():
        q = q.replace(k, v)
    return q


MARK_RE = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]")
# 效果段起点只认「①：」这种带冒号的标记；「这个卡名的①②的效果」是引用，不是段首
MARK_START_RE = re.compile(r"([①②③④⑤⑥⑦⑧⑨⑩])\s*[：:]")


def _split_marks(q: str) -> list[tuple[str | None, str]]:
    """按 ①②③… 切效果段；第一段之前是素材/规则区（marker=None）。"""
    marks = list(MARK_START_RE.finditer(q))
    if not marks:
        return [(None, q)]
    out: list[tuple[str | None, str]] = []
    if marks[0].start() > 0:
        out.append((None, q[: marks[0].start()]))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(q)
        out.append((m.group(1), q[m.start():end]))
    return out


def parse(query: str) -> list[dict]:
    """-> [{'timing': str|None, 'steps': [{actions,targets,count,race,attr,coref,raw}]}]

    按句号/分号切 chunk 逐段解析（多效果卡由 luaforge 的 ①②③ 分段再逐段调用）。
    曾试过这里先按 ①②③ 切段，全量冒烟从 12,414 掉到 12,377（段间拼接才能
    解析出的动作丢了 37 张），已回滚。
    """
    q = normalize_text(query).replace("，", ",").replace("；", ";").replace("。", ";")
    return _parse_segment(q)


def _parse_segment(q: str) -> list[dict]:
    effects = []
    pending: str | None = None
    decl = ""          # 「以…为对象才能发动」声明；可能单独成句，动作在下一句
    prev_chunk = ""
    for chunk in [c.strip() for c in q.split(";") if c.strip()]:
        timing = pending
        pending = None
        # 「……的场合，以这张卡为对象的效果发动时才能发动」里前半句是条件、
        # 后半句才是时点，取最后一个命中，避免把条件句误当时点。
        # 但句首本身就是触发时点、或上一句是纯时点句（pending）时，句内条件不能覆盖它
        # （血式少女系列曾因此把「召唤·特殊召唤的场合」覆盖成「变成0轮的场合」→ IGNITION 空壳 → 死循环）。
        ms = list(TIMING_RE.finditer(chunk))
        # 卡名「…时」「…场合」里的字不是触发时点（如「君王之剑-锤子时间」里的「时」），
        # 剔除落在引号内的命中，避免把正确的阶段/触发时点挤成无意义的字符串。
        if ms:
            ms = [hit for hit in ms if not _inside_quotes(chunk, hit.start(), hit.end())]
        m = None
        pm = []
        if "发动" in chunk or "使用" in chunk:
            for hit in PHASE_RE.finditer(chunk):
                if "阶段" not in hit.group(1):
                    continue
                # 阶段短语后面必须跟「（时）才/能发动」，或「，以…为对象才能发动」，
                # 才是真正的「…的主要阶段才能发动」；排除「抽卡阶段以外…的场合」、
                # 「在战斗阶段发动的场合」这类条件句里的阶段词。
                tail = chunk[hit.end():]
                if re.match(r"\s*(?:时)?\s*(?:才?能)发动", tail) or re.match(
                        r"\s*[,，]?\s*以.{0,80}?(?:为|作为)对象.*?(?:才?能)发动", tail):
                    pm.append(hit)
        # 「条件…的场合，自己·对方的主要阶段才能发动」：前半句是条件，不是触发时点。
        # 句中出现明确的阶段类发动时点时优先采用阶段，否则会被条件里的「场合」
        # 误判成起动效果（例如 10111120 ①）。仅当命中的时点全部是「…的场合」
        # 条件句时让位；「结束阶段时才能发动」这类真正的阶段触发时点保持原样。
        if ms and not timing and pm:
            if all(hit.group(1).endswith("场合") for hit in ms):
                ms = []
        # timing 此时 = 继承自上一句的 pending；本句是 pending 的延续时，
        # 句内条件（「变成0轮的场合」）不能覆盖它，否则触发效果会变成 IGNITION 空壳。
        if ms and not timing:
            # 两个时点由「或者／或」无缝连接时，即使前面有较长的区域／状态描述，
            # 也必须从首个时点开始合并，不能只保留最后一个而丢掉前半触发条件。
            gap = chunk[ms[0].end():ms[1].start()] if len(ms) > 1 else ""
            compound = (len(ms) > 1
                        and (re.fullmatch(r"(?:或者|或)", gap)
                             or (not gap and re.match(r"(?:或者|或)", ms[1].group(0)))))
            m = ms[0] if ms[0].start() <= 8 or compound else ms[-1]
            # 「这张卡召唤·特殊召唤的场合或者这张卡被解放的场合」是一个复合触发时点。
            # 只取首个「场合」会把后半句送进动作区，误生成「解放」并丢掉后续加手。
            # 仅合并由「或者／或」连接、且紧随其后的另一个完整时点；句内其他条件仍沿用旧规则。
            if m is ms[0]:
                end = m.end()
                while True:
                    connector = re.match(r"(?:或者|或)", chunk[end:])
                    following = next((candidate for candidate in ms if candidate.end() > end), None)
                    if not connector or following is None or following.start() != end:
                        break
                    end = following.end()
                if end != m.end():
                    m = re.match(r"[\s\S]*", chunk[m.start():end])
        if m:
            timing = m.group(1) if m.re is TIMING_RE else m.group(0)
            chunk = (chunk[: m.start()] + chunk[m.end():]).strip(" ,的")
        elif "发动" in chunk or "使用" in chunk:
            # 阶段类时点：「自己·对方的主要阶段…才能发动」「对方的准备阶段…发动」
            # 语料里 292 个含「主要阶段」的段落，官方 76 个是 QUICK_O/EVENT_FREE_CHAIN
            pm = list(PHASE_RE.finditer(chunk))
            if pm:
                # 复合阶段必须整体保留，不能让后面的「战斗阶段」覆盖
                # 「双方的主要阶段以及战斗阶段」并错误降级成起动效果。
                p = max(pm, key=lambda hit: len(hit.group(1)))
                timing = p.group(1)
                chunk = (chunk[: p.start()] + chunk[p.end():]).strip(" ,的")
        steps, prev_tgts, prev_coref = [], [], False
        used_decl = ""
        for raw in [x.strip() for x in re.split(r"[,]|然后|接着|再|并", chunk) if x.strip()]:
            # 「以…为对象」是取对象声明，不参与动作匹配（否则「除外状态」「无效化」
            # 里的动作词会被误当成本段动作）
            mdecl = re.search(r"以.{0,80}?(?:为|作为)对象", raw)
            probe = re.sub(r"以.{0,80}?(?:为|作为)对象", "", raw)
            acts = []
            for a, pat in ACTIONS:
                mm = re.search(pat, probe)
                if not mm:
                    continue
                if a in ("攻击力", "守备力") and _stat_mention_is_non_action(probe, mm.start(), mm.end()):
                    continue
                # 否定只约束它所在的分句。括号后的新说明、或「必须／可以」引导的
                # 正向动作不能被更前面的「不会／不能」吞掉；长介词短语仍在同一分句内检查。
                prefix = probe[:mm.start()]
                negatives = list(re.finditer(r"不会|不能|不被|不受|无法", prefix))
                if negatives:
                    tail = prefix[negatives[-1].end():]
                    if not re.search(r"[）)]|必须|可以|应当|需要", tail):
                        continue
                acts.append(a)
            if not acts:
                if mdecl:
                    decl = mdecl.group(0)
                continue
            if decl:
                used_decl = decl
                if decl not in raw:
                    raw = decl + "。" + raw
                decl = ""
            # 「同名卡不在自己墓地存在的1张…从卡组加入手卡」里的「墓地」是筛选条件，
            # 不是来源区域；去掉该条件子句后再识别来源/对象区域。
            tgt_raw = re.sub(r"(?:同名卡?)?不在[^，。；]{0,10}?墓地(?:存在|的卡)?", "", raw)
            tgts = [t for t, pat in TARGETS if re.search(pat, tgt_raw)] or prev_tgts
            num = re.search(NUM_CN, raw)
            # 并列种族/属性（「龙族·魔法师族」「光属性或暗属性」）要全收，
            # 只取第一个会把另一个条件静默丢掉，过滤范围被放大。
            races = list(dict.fromkeys(re.findall(RACE_RE, raw)))
            attrs = list(dict.fromkeys(re.findall(ATTR_RE, raw)))
            race = races[0] if races else None
            attr = attrs[0] if attrs else None
            coref = bool(re.search(r"那个攻击|那次攻击|那只怪兽|该怪兽|那张卡", raw)) or prev_coref
            steps.append({"actions": acts, "targets": tgts,
                          "count": cn2int(num.group(1)) if num else None,
                          "race": race, "attr": attr,
                          "races": races, "attrs": attrs,
                          "coref": coref, "raw": raw})
            prev_tgts, prev_coref = tgts, coref
        if steps:
            text = (prev_chunk[-40:] + "。" + chunk) if prev_chunk else chunk
            if used_decl and used_decl not in text:
                text = used_decl + "。" + text
            effects.append({"timing": timing, "steps": steps, "text": text})
        elif timing:
            # 「……时才能发动。」单独成句时，时点顺延到下一句
            pending = timing
        prev_chunk = chunk
    return effects


def parse_card_fields(query: str) -> dict:
    """从一句话里抽卡面字段（星级/属性/种族/攻守/「卡名」），不依赖模型。"""
    out: dict = {}
    m = re.search(r"[「『]([^」』]{2,12})[」』]", query)
    if m:
        out["name"] = m.group(1)
    m = re.search(r"(?:等级|星级|星)\s*(\d{1,2})|(\d{1,2})\s*星", query)
    if m:
        out["level"] = m.group(1) or m.group(2)
    m = re.search(ATTR_RE, query)
    if m:
        out["attr"] = m.group(1)
    m = re.search(RACE_RE, query)
    if m:
        out["race"] = m.group(1)
    m = re.search(r"(?:攻击力|ATK)\s*(\d{3,5})", query, re.I)
    if m:
        out["atk"] = m.group(1)
    m = re.search(r"(?:守备力|DEF)\s*(\d{3,5})", query, re.I)
    if m:
        out["def"] = m.group(1)
    for kind, word in (("融合", "融合怪兽"), ("同调", "同调怪兽"), ("超量", "超量怪兽"),
                       ("连接", "连接怪兽"), ("仪式", "仪式怪兽"), ("灵摆", "灵摆怪兽"),
                       ("魔法卡", "魔法卡"), ("陷阱卡", "陷阱卡")):
        if word in query:
            out["kind"] = kind
            break
    return out


def normalize_slots(data: dict) -> dict | None:
    """把模型返回的 JSON 规整成和 parse() 相同的结构；不合法返回 None。"""
    if not isinstance(data, dict):
        return None
    effs = data.get("effects")
    if not isinstance(effs, list) or not effs:
        return None
    out = []
    for eff in effs[:3]:
        if not isinstance(eff, dict):
            continue
        timing = eff.get("timing")
        timing = timing if isinstance(timing, str) and timing.strip() else None
        steps = []
        for st in (eff.get("steps") or [])[:4]:
            if not isinstance(st, dict):
                continue
            acts = [a for a in (st.get("actions") or []) if a in ACTION_NAMES]
            if not acts:
                continue
            cnt = st.get("count")
            cnt = cnt if isinstance(cnt, int) and 0 < cnt <= 99 else None
            race = st.get("race") if st.get("race") in RACE_CN2JA else None
            attr = st.get("attr") if st.get("attr") in ATTR_CN2JA else None
            tgts = [t for t in (st.get("targets") or []) if isinstance(t, str)][:4]
            steps.append({"actions": acts, "targets": tgts, "count": cnt, "race": race,
                          "attr": attr, "coref": bool(st.get("coref")),
                          "raw": str(st.get("raw") or "")})
        if steps:
            out.append({"timing": timing, "steps": steps})
    return out or None
