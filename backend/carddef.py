"""卡定义（写卡工具的数据模型）：校验 + 生成 cards.cdb 的 datas 行 / SQL。

设计原则（避免写坏用户数据库）：
- 默认**不直接改 cards.cdb**，只产出两样东西给用户：
  1) SQL 片段（INSERT OR REPLACE INTO datas ...），用户自己执行；
  2) JSON（给后续导出/合并工具用）。
- 校验一律按 ygopro 的位域规则（cards.cdb 的 type/race/attribute/setcode 是位掩码）。
- 枚举值来自 lua\strings.conf（CONSTANT 段），随包分发的数据即可，不硬编码注释外的花哨值。

字段依据：本机 cards.cdb 的 datas 表（11 列，见 FUNCTION_SPEC 里 read_cards 的列序）。
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STRINGS_CONF = ROOT / "lua" / "strings.conf"
CARDS_CDB = ROOT / "cards.cdb"
OUT_DIR = ROOT / "out" / "carddefs"

_CARD_ID_RE = re.compile(r"^\d{1,8}$")

# 卡种类 -> type 位（官方位域，constants 里同名）
TYPE_CARD = 1
TYPE_MONSTER = 1
TYPE_SPELL = 2
TYPE_TRAP = 4
TYPE_NORMAL = 16
TYPE_EFFECT = 32
TYPE_FUSION = 64
TYPE_RITUAL = 128
TYPE_SYNCHRO = 4096
TYPE_XYZ = 8388608
TYPE_LINK = 16777216
TYPE_PENDULUM = 16777216 * 2  # 0x2000000
TYPE_TOKEN = 16384
TYPE_SPIRIT = 512
TYPE_UNION = 1024
TYPE_GEMINI = 2048
TYPE_TOON = 262144
TYPE_TUNER = 8192
TYPE_FLIP = 2097152
TYPE_QUICKPLAY = 65536
TYPE_CONTINUOUS = 131072
TYPE_COUNTER = 1048576

KIND_CN = {"monster": "怪兽", "spell": "魔法", "trap": "陷阱"}


def load_enums(strings_path: Path = STRINGS_CONF) -> dict:
    """从 strings.conf 读 !system 的 race/attribute/... 枚举（id -> 中文名）。"""
    out = {"race": {}, "attribute": {}, "setcode": {}, "level": {}, "category": {}}
    if not strings_path.exists():
        return out
    for line in strings_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line.startswith("!system"):
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        key = parts[1]
        try:
            val = int(parts[2])
        except ValueError:
            continue
        name = " ".join(parts[3:])
        if key == "race":
            out["race"][val] = name
        elif key == "attribute":
            out["attribute"][val] = name
        elif key == "setcode":
            out["setcode"][val] = name
        elif key == "level":
            out["level"][val] = name
        elif key == "category":
            out["category"][val] = name
    return out


@dataclass
class CardDef:
    id: int
    name: str
    kind: str = "monster"          # monster / spell / trap
    monster_type: str = "effect"   # normal / effect / fusion / ritual / synchro / xyz / link / pendulum
    race: int = 1                  # 1=战士（官方 0x1）
    attribute: int = 1             # 1=光
    level: int = 4
    atk: int = 0
    def_: int = 0
    setcode: int = 0
    category: int = 0
    alias: int = 0
    ot: int = 3
    extra: dict = field(default_factory=dict)  # 保留：lscale/rscale/link_marker 等标准库 16 列版本

    def errors(self) -> list[str]:
        out: list[str] = []
        if not _CARD_ID_RE.match(str(self.id)):
            out.append("卡号必须是 1-8 位数字")
        if int(self.id) <= 0 or int(self.id) > 4294967295:
            out.append("卡号超出 32 位范围")
        if not self.name.strip():
            out.append("卡名不能为空")
        if self.kind not in ("monster", "spell", "trap"):
            out.append("卡种类必须是 monster/spell/trap")
        if self.kind == "monster":
            if self.monster_type not in ("normal", "effect", "fusion", "ritual",
                                         "synchro", "xyz", "link", "pendulum"):
                out.append("怪兽种类必须是 normal/effect/fusion/ritual/synchro/xyz/link/pendulum")
            if not (1 <= self.level <= 12):
                out.append("等级/阶级必须是 1-12")
            if self.race <= 0 or self.race > 0xFFFFFF:
                out.append("种族位域非法")
            if self.attribute <= 0 or self.attribute > 0x7F:
                out.append("属性位域非法（官方 0x1-0x40）")
            if not (0 <= self.atk <= 65535) and self.atk != -2:
                out.append("攻击力必须在 0-65535（或 -2 表示 ?）")
            if not (0 <= self.def_ <= 65535) and self.def_ != -2:
                out.append("守备力必须在 0-65535（或 -2 表示 ?）")
        else:
            if self.level:
                out.append("魔法/陷阱不应有等级（保持 0）")
        if self.category < 0:
            out.append("category 位域非法")
        return out

    def type_bits(self) -> int:
        """按官方位域拼 type。"""
        if self.kind == "spell":
            bits = TYPE_SPELL
            if self.monster_type == "quickplay":
                bits |= TYPE_QUICKPLAY
            return bits
        if self.kind == "trap":
            return TYPE_TRAP
        bits = TYPE_MONSTER
        m = self.monster_type
        if m == "normal":
            bits |= TYPE_NORMAL
        elif m == "effect":
            bits |= TYPE_EFFECT
        elif m == "fusion":
            bits |= TYPE_FUSION | TYPE_EFFECT
        elif m == "ritual":
            bits |= TYPE_RITUAL | TYPE_EFFECT
        elif m == "synchro":
            bits |= TYPE_SYNCHRO | TYPE_EFFECT
        elif m == "xyz":
            bits |= TYPE_XYZ | TYPE_EFFECT
        elif m == "link":
            bits |= TYPE_LINK | TYPE_EFFECT
        elif m == "pendulum":
            bits |= TYPE_PENDULUM | TYPE_EFFECT
        return bits

    def to_row(self) -> tuple:
        return (int(self.id), self.ot, self.alias, self.setcode, self.type_bits(),
                self.atk, self.def_, self.level, self.race, self.attribute, self.category)

    def to_sql(self) -> str:
        row = self.to_row()
        vals = ", ".join(str(v) for v in row)
        return ("INSERT OR REPLACE INTO datas (id, ot, alias, setcode, type, atk, def, level, race, attribute, category) "
                "VALUES (%s);" % vals)

    def to_json(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "extra"}
        d["type"] = self.type_bits()
        d.update(self.extra or {})
        return d


def check_sql(sql: str, db: Path = CARDS_CDB) -> list[str]:
    """在内存库里跑一遍 SQL，返回错误（不碰真实库）。"""
    errs: list[str] = []
    if not db.exists():
        errs.append("找不到 cards.cdb，无法校验")
        return errs
    con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
    try:
        con.execute(sql)
        # 回查：
        con2 = sqlite3.connect(":memory:")
        con2.execute("ATTACH DATABASE ? AS src", (db.as_posix(),))
        con2.execute("CREATE TABLE datas AS SELECT * FROM src.datas WHERE 0")
        con2.execute(sql)
        con2.commit()
    except Exception as exc:  # noqa: BLE001
        errs.append(str(exc))
    finally:
        con.close()
    return errs


def save(defs: list[CardDef]) -> dict:
    """校验 + 落盘（JSON + SQL），返回摘要。默认不改 cards.cdb。"""
    bad = []
    for d in defs:
        bad.extend(["卡 %s: %s" % (d.id, e) for e in d.errors()])
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "cards.json").write_text(
        json.dumps([d.to_json() for d in defs], ensure_ascii=False, indent=1), encoding="utf-8")
    sql = "\n".join(d.to_sql() for d in defs)
    (OUT_DIR / "cards.sql").write_text(sql + "\n", encoding="utf-8")
    return {"ok": not bad, "errors": bad, "count": len(defs),
            "json": str(OUT_DIR / "cards.json"), "sql": str(OUT_DIR / "cards.sql")}
