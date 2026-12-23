#!/usr/bin/env python
"""ocgcore 对局驱动（必须用 32 位解释器运行）。

协议依据 ygopro-core 11.x 源码（ocgapi.cpp / playerop.cpp /
progressivebuffer.h / duel.cpp）：
  - 消息帧: uint32 size + data，data[0] 为 code，size 含该字节；
  - OCG_DuelOptions 是 payload 风格：cardReader(payload,code,&data)；
  - 建局后必须 OCG_LoadScript("constant.lua") / ("utility.lua")，否则
    卡脚本里的 Duel.* 库函数全部缺失；
  - 卡脚本通过 scriptReader 回调加载：回调里自己调 OCG_LoadScript；
  - 每步 OCG_DuelProcess -> 读消息 -> 询问消息则 OCG_DuelSetResponse。

用法：
  edopro\\py32\\python.exe ocgduel.py --code 89631139 --turns 6
  edopro\\py32\\python.exe ocgduel.py --deck 89631139,46986414 --lp 4000
  edopro\\py32\\python.exe ocgduel.py --code 89631139 --scripts out/gen --json r.json
"""
import argparse
import ctypes as C
import json
import os
import random
import sqlite3
import struct
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DLL_PATH = os.path.join(ROOT, "edopro", "client", "ProjectIgnis", "ocgcore.dll")
SCRIPT_DIRS = [
    os.path.join(ROOT, "edopro", "client", "ProjectIgnis", "script"),
    os.path.join(ROOT, "ypk520", "script"),
    os.path.join(ROOT, "lua", "repo"),
]
CARD_DB = os.path.join(ROOT, "cards.cdb")

LOCATION_DECK = 0x01
LOCATION_MZONE = 0x04
LOCATION_SZONE = 0x08

MSG = {
    1: "RETRY", 2: "HINT", 3: "WAITING", 4: "START", 5: "WIN",
    6: "UPDATE_DATA", 7: "UPDATE_CARD", 8: "REQUEST_DECK",
    10: "SELECT_BATTLECMD", 11: "SELECT_IDLECMD", 12: "SELECT_EFFECTYN",
    13: "SELECT_YESNO", 14: "SELECT_OPTION", 15: "SELECT_CARD",
    16: "SELECT_CHAIN", 18: "SELECT_PLACE", 19: "SELECT_POSITION",
    20: "SELECT_TRIBUTE", 21: "SORT_CHAIN", 22: "SELECT_COUNTER",
    23: "SELECT_SUM", 24: "SELECT_DISFIELD", 25: "SORT_CARD",
    26: "SELECT_UNSELECT_CARD", 30: "CONFIRM_DECKTOP", 31: "CONFIRM_CARDS",
    32: "SHUFFLE_DECK", 33: "SHUFFLE_HAND", 34: "REFRESH_DECK",
    35: "SWAP_GRAVE_DECK", 36: "SHUFFLE_SET_CARD", 37: "REVERSE_DECK",
    38: "DECK_TOP", 39: "SHUFFLE_EXTRA", 40: "NEW_TURN", 41: "NEW_PHASE",
    42: "CONFIRM_EXTRATOP", 50: "MOVE", 53: "POS_CHANGE", 54: "SET",
    55: "SWAP", 56: "FIELD_DISABLED", 60: "SUMMONING", 61: "SUMMONED",
    62: "SPSUMMONING", 63: "SPSUMMONED", 64: "FLIPSUMMONING",
    65: "FLIPSUMMONED", 70: "CHAINING", 71: "CHAINED", 72: "CHAIN_SOLVING",
    73: "CHAIN_SOLVED", 74: "CHAIN_END", 75: "CHAIN_NEGATED",
    76: "CHAIN_DISABLED", 80: "CARD_SELECTED", 81: "RANDOM_SELECTED",
    83: "BECOME_TARGET", 90: "DRAW", 91: "DAMAGE", 92: "RECOVER",
    93: "EQUIP", 94: "LPUPDATE", 95: "UNEQUIP", 96: "CARD_TARGET",
    97: "CANCEL_TARGET", 100: "PAY_LPCOST", 101: "ADD_COUNTER",
    102: "REMOVE_COUNTER", 110: "ATTACK", 111: "BATTLE",
    112: "ATTACK_DISABLED", 113: "DAMAGE_STEP_START", 114: "DAMAGE_STEP_END",
    120: "MISSED_EFFECT", 121: "BE_CHAIN_TARGET", 122: "CREATE_RELATION",
    123: "RELEASE_RELATION", 130: "TOSS_COIN", 131: "TOSS_DICE",
    132: "ROCK_PAPER_SCISSORS", 133: "HAND_RES", 140: "ANNOUNCE_RACE",
    141: "ANNOUNCE_ATTRIB", 142: "ANNOUNCE_CARD", 143: "ANNOUNCE_NUMBER",
    160: "CARD_HINT", 161: "TAG_SWAP", 162: "RELOAD_FIELD", 163: "AI_NAME",
    164: "SHOW_HINT", 165: "PLAYER_HINT", 170: "MATCH_KILL",
    180: "CUSTOM_MSG", 190: "REMOVE_CARDS",
}
QUERY_CODES = frozenset(
    (10, 11, 12, 13, 14, 15, 16, 18, 19, 20, 21, 22, 23, 24, 25, 26,
     132, 140, 141, 142, 143)
)
LOCATION = {
    0x01: "DECK", 0x02: "HAND", 0x04: "MZONE", 0x08: "SZONE",
    0x10: "GRAVE", 0x20: "REMOVED", 0x40: "EXTRA", 0x80: "OVERLAY",
    0x100: "ONFIELD", 0x200: "FZONE", 0x400: "PZONE",
}


class Reader:
    """有界小端读取器；越界填 0 并置 bad（对齐 progressivebuffer 语义）。"""

    def __init__(self, data):
        self.data = data
        self.pos = 0
        self.bad = False

    def take(self, n):
        if self.pos + n > len(self.data):
            self.bad = True
            b = b"\x00" * n
            self.pos = len(self.data)
            return b
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def u8(self):
        return self.take(1)[0]

    def u16(self):
        return struct.unpack("<H", self.take(2))[0]

    def u32(self):
        return struct.unpack("<I", self.take(4))[0]

    def i32(self):
        return struct.unpack("<i", self.take(4))[0]

    def u64(self):
        return struct.unpack("<Q", self.take(8))[0]

    # 三种条目布局（playerop.cpp 各处理器写法不同，不能互用）
    def loc10(self):
        return {"con": self.u8(), "loc": self.u8(),
                "seq": self.u32(), "pos": self.u32()}

    def loc7(self):
        return {"con": self.u8(), "loc": self.u8(), "seq": self.u32()}


def _loc_name(d):
    if isinstance(d, dict) and "loc" in d:
        return LOCATION.get(d["loc"], d["loc"])
    return d


def parse_message(code, data):
    m = {"code": code, "name": MSG.get(code, "UNKNOWN_%d" % code)}
    r = Reader(data)
    if code in QUERY_CODES:
        m["query"] = True
    try:
        if code in (1, 3, 4):
            pass
        elif code == 2:
            m.update(hint_type=r.u8(), player=r.u8(), hint=r.u64())
        elif code == 5:
            m.update(player=r.u8(), reason=r.u8())
        elif code == 8:
            m["player"] = r.u8()
            m["deck"] = [r.u32() for _ in range(min(r.u32(), 200))]
        elif code == 40:
            m["player"] = r.u8()
        elif code == 41:
            # processor.cpp 只写 uint16_t phase（无 player 字节）
            m["phase"] = r.u16()
        elif code == 90:
            m["player"] = r.u8()
            m["cards"] = [{"code": r.u32(), "pos": r.u32()}
                          for _ in range(min(r.u32(), 60))]
        elif code in (91, 92, 94, 100):
            m.update(player=r.u8(), value=r.i32())
        elif code == 50:
            m["card"] = {"code": r.u32()}
            m["from"] = r.loc10()
            m["to"] = r.loc10()
            m["reason"] = r.u32()
        elif code == 54:
            m["card"] = {"code": r.u32()}
            m["to"] = r.loc10()
        elif code == 70:
            m.update(card={"code": r.u32(), "loc": _loc_name(r.loc10())})
            m["chain_size"] = r.u8()
        elif code in (71, 72, 73, 74, 75, 76):
            m.update(card={"code": r.u32(), "loc": _loc_name(r.loc10())})
        elif code == 130:
            m.update(player=r.u8(), count=r.u8(), results=r.u32())
        elif code == 10:
            m["player"] = r.u8()
            m["activate"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc7())
                e.update(desc=r.u64(), mode=r.u8())
                m["activate"].append(e)
            m["attack"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32(), "con": r.u8(), "loc": r.u8(),
                     "seq": r.u8()}
                e["direct"] = r.u8()
                m["attack"].append(e)
            m["to_m2"] = r.u8()
            m["to_ep"] = r.u8()
        elif code == 11:
            m["player"] = r.u8()
            for key in ("summon", "spsummon", "reposition", "mset", "sset"):
                m[key] = []
                width = 1 if key == "reposition" else 4
                for _ in range(r.u32()):
                    e = {"code": r.u32(), "con": r.u8(), "loc": r.u8()}
                    seq = r.u8() if width == 1 else r.u32()
                    e["seq"] = seq
                    m[key].append(e)
            m["activate"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc7())
                e.update(desc=r.u64(), mode=r.u8())
                m["activate"].append(e)
            m["to_bp"] = r.u8()
            m["to_ep"] = r.u8()
            m["shuffle"] = r.u8()
        elif code == 12:
            m["player"] = r.u8()
            e = {"code": r.u32()}
            e.update(r.loc10())
            e["desc"] = r.u64()
            m["card"] = e
            m["desc"] = e["desc"]
        elif code == 13:
            m.update(player=r.u8(), desc=r.u64())
        elif code == 14:
            m["player"] = r.u8()
            m["options"] = [r.u64() for _ in range(r.u8())]
        elif code == 15:
            m.update(player=r.u8(), cancelable=r.u8(),
                     min=r.u32(), max=r.u32())
            m["cards"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc10())
                m["cards"].append(e)
        elif code == 16:
            m.update(player=r.u8(), spe_count=r.u8(), forced=r.u8())
            m["hint_timing"] = [r.u32(), r.u32()]
            m["chains"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc10())
                e.update(desc=r.u64(), mode=r.u8())
                m["chains"].append(e)
        elif code in (18, 24):
            m.update(player=r.u8(), count=r.u8(), flag=r.u32())
        elif code == 19:
            m.update(player=r.u8(), card_code=r.u32(), positions=r.u8())
        elif code == 20:
            m.update(player=r.u8(), cancelable=r.u8(),
                     min=r.u32(), max=r.u32())
            m["cards"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc7())
                e["release"] = r.u8()
                m["cards"].append(e)
        elif code in (21, 25):
            m["player"] = r.u8()
            m["cards"] = [{"code": r.u32(), "con": r.u8(), "loc": r.u32(),
                           "seq": r.u32()} for _ in range(r.u32())]
        elif code == 22:
            m.update(player=r.u8(), countertype=r.u16(), count=r.u16())
            m["cards"] = [{"code": r.u32(), "con": r.u8(), "loc": r.u8(),
                           "seq": r.u8(), "counter": r.u16()}
                          for _ in range(r.u32())]
        elif code == 23:
            m.update(player=r.u8(), mode=r.u8(), acc=r.u32(),
                     min=r.u32(), max=r.u32())
            m["must"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc10())
                e["sum"] = r.u32()
                m["must"].append(e)
            m["cards"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc10())
                e["sum"] = r.u32()
                m["cards"].append(e)
        elif code == 26:
            m.update(player=r.u8(), finishable=r.u8(), cancelable=r.u8(),
                     min=r.u32(), max=r.u32())
            m["select"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc10())
                m["select"].append(e)
            m["unselect"] = []
            for _ in range(r.u32()):
                e = {"code": r.u32()}
                e.update(r.loc10())
                m["unselect"].append(e)
        elif code == 132:
            m["player"] = r.u8()
        elif code == 140:
            m.update(player=r.u8(), count=r.u8(), available=r.u64())
        elif code == 141:
            m.update(player=r.u8(), count=r.u8(), available=r.u32())
        elif code in (142, 143):
            m["player"] = r.u8()
            m["options"] = [r.u64() for _ in range(r.u8())]
    except (struct.error, IndexError) as e:  # pragma: no cover
        m["parse_error"] = str(e)
    if r.bad and "parse_error" not in m:
        m["truncated"] = True
    return m


def _resp_int(v):
    return struct.pack("<i", v)


def _resp_cards(indices):
    """type-0 响应：int32 type=0 + uint32 count + count×uint32 index。"""
    if indices is None:
        return struct.pack("<i", -1)
    return struct.pack("<iI", 0, len(indices)) + b"".join(
        struct.pack("<I", i) for i in indices)


class Board:
    """从 MOVE/SET 消息维护的场地区域占位表（只用于回应 SELECT_PLACE）。"""

    def __init__(self):
        self.zones = set()

    def is_occupied(self, player, loc, seq):
        return (player, loc, seq) in self.zones

    def update(self, msg):
        if msg["code"] == 50:
            self._remove(msg.get("from"))
            self._add(msg.get("to"))
        elif msg["code"] == 54:
            self._add(msg.get("to"))

    def _add(self, info):
        if not info:
            return
        loc = info.get("loc", 0)
        if loc in (LOCATION_MZONE, LOCATION_SZONE):
            self.zones.add((info.get("con", 0), loc, info.get("seq", 0)))

    def _remove(self, info):
        if not info:
            return
        loc = info.get("loc", 0)
        if loc in (LOCATION_MZONE, LOCATION_SZONE):
            self.zones.discard((info.get("con", 0), loc, info.get("seq", 0)))


class Bot:
    """确定性策略：能特召就特召，能普召就普召，能攻击就攻击，能连就链。"""

    def __init__(self, seed=0):
        self.rng = random.Random(seed)
        self.pending = None
        self.retries = 0
        self.turns = 1
        self.actions = []
        self.board = Board()

    def observe(self, m):
        if m["code"] == 40:
            self.turns += 1
        self.board.update(m)

    def decide(self, msgs):
        # 注意：observe 由 Duel.run 统一调用，这里只做决策，避免重复计数
        query = None
        retry = False
        for m in msgs:
            if m["code"] == 1:
                retry = True
            elif m["code"] in QUERY_CODES:
                query = m
        if query is not None:
            self.pending = query
            self.retries = 0
        elif retry:
            self.retries += 1
            if self.retries > 5:
                return None
        if self.pending is None:
            return None
        resp = self._respond(self.pending, self.retries)
        if resp is not None:
            self.actions.append((self.turns, self.pending["name"],
                                 self.retries))
        return resp

    def _respond(self, m, retry):
        c = m["code"]
        if c == 10:
            if m["attack"]:
                return _resp_int(1 | ((retry % len(m["attack"])) << 16))
            if m["activate"]:
                return _resp_int(0 | ((retry % len(m["activate"])) << 16))
            return _resp_int(2 if m["to_m2"] else 3)
        if c == 11:
            for t, key in ((0, "summon"), (1, "spsummon")):
                if m[key]:
                    return _resp_int(t | ((retry % len(m[key])) << 16))
            if m["activate"]:
                return _resp_int(5 | ((retry % len(m["activate"])) << 16))
            if m["sset"]:
                return _resp_int(4 | ((retry % len(m["sset"])) << 16))
            if m["mset"]:
                return _resp_int(3 | ((retry % len(m["mset"])) << 16))
            return _resp_int(6 if m["to_bp"] else 7)
        if c in (12, 13):
            return _resp_int(1 if retry % 2 == 0 else 0)
        if c == 14:
            return _resp_int(retry % max(1, len(m["options"])))
        if c == 15:
            if m["min"] == 0 and m["cancelable"]:
                return _resp_int(-1)
            k = min(max(m["min"], 1), len(m["cards"]))
            return _resp_cards(list(range(k)))
        if c == 16:
            n = len(m["chains"])
            if n == 0:
                return _resp_int(-1)
            if m["forced"]:
                return _resp_int(retry % n)
            return _resp_int(-1) if retry == 0 else _resp_int(retry % n)
        if c in (18, 24):
            zones = self._zones(m["flag"], m["count"], m.get("player", 0),
                                self.board)
            if not zones:
                return None
            return b"".join(bytes([p, l, s]) for p, l, s in zones)
        if c == 19:
            for bit in (1, 2, 4, 8):
                if m["positions"] & bit:
                    return _resp_int(bit)
            return _resp_int(1)
        if c == 20:
            if m["min"] == 0 and m["cancelable"]:
                return _resp_int(-1)
            total, picked = 0, []
            for i, e in enumerate(m["cards"]):
                if total >= m["min"]:
                    break
                picked.append(i)
                total += e["release"] or 1
            if total < m["min"]:
                return _resp_cards(
                    list(range(min(m["max"], len(m["cards"])))))
            return _resp_cards(picked)
        if c in (21, 25):
            n = len(m["cards"])
            return bytes(range(n)) if n <= 255 else None
        if c == 22:
            left, vals = m["count"], []
            for e in m["cards"]:
                v = min(left, e["counter"])
                vals.append(v)
                left -= v
            if left:
                return None
            return struct.pack("<%dh" % len(vals), *vals)
        if c == 23:
            return self._sum(m, retry)
        if c == 26:
            return struct.pack("<ii", 0 if retry % 2 == 0 else 1, 0)
        if c == 132:
            return _resp_int(1)
        if c in (140, 141):
            avail = m["available"]
            bits = [i for i in range(64) if (avail >> i) & 1]
            if not bits:
                return None
            val = 0
            for b in bits[: max(1, m["count"])]:
                val |= 1 << b
            return struct.pack("<Q" if c == 140 else "<I", val)
        if c == 142:
            return None
        if c == 143:
            return _resp_int(retry % max(1, len(m["options"])))
        return _resp_int(0)

    @staticmethod
    def _zones(flag, count, player=0, board=None):
        """flag 是**禁区**掩码，且位序是**相对当前玩家**的。

        依据 playerop.cpp 的 AI 分支：先把 flag 取反，再用
        `flag & 0x7f`（当前玩家 mzone）/`0x1f00`（当前玩家 szone）/
        `0x7f0000`（对手 mzone）/`0x1f000000`（对手 szone）/`0xc000`
        （当前玩家 P 区）判断并回复 `returns(0)=playerid`。所以 bit 段
        的归属要按 player 换算成实际 (con, loc, seq)。
        """
        want = max(1, count)
        opp = 1 - player
        out = []
        blocks = (
            (player, LOCATION_MZONE, 0, 7),
            (player, LOCATION_SZONE, 8, 8),
            (opp, LOCATION_MZONE, 16, 7),
            (opp, LOCATION_SZONE, 24, 8),
        )
        for con, loc, base, n in blocks:
            for seq in range(n):
                if (flag >> (base + seq)) & 1:
                    continue
                out.append((con, loc, seq))
                if len(out) >= want:
                    return out
        if out:
            return out
        # flag 全禁：按"低 7 位全禁 → 魔陷"猜区，并用 board 排占位
        loc = LOCATION_SZONE if (flag & 0x7F) == 0x7F else LOCATION_MZONE
        limit = 8 if loc == LOCATION_SZONE else 7
        for seq in range(limit):
            if board is not None and board.is_occupied(player, loc, seq):
                continue
            out.append((player, loc, seq))
            if len(out) >= want:
                break
        return out

    def _sum(self, m, retry):
        if m["mode"] == 0:
            order = sorted(range(len(m["cards"])),
                           key=lambda i: -m["cards"][i]["sum"])
            return _resp_cards(order[: max(1, m["min"])])
        order = sorted(range(len(m["cards"])),
                       key=lambda i: -(m["cards"][i]["sum"] & 0xFFFF))
        k = min(len(order), max(1, m["min"]))
        if retry:
            k = min(len(order), k + retry)
        return _resp_cards(sorted(order[:k]))


# ---- ctypes 侧的 C 结构（与项目 ocgapi_types.h 逐字段对应） ----
class OCG_CardData(C.Structure):
    _fields_ = [
        ("code", C.c_uint32),
        ("alias", C.c_uint32),
        ("setcodes", C.POINTER(C.c_uint16)),
        ("type", C.c_uint32),
        ("level", C.c_uint32),
        ("attribute", C.c_uint32),
        ("race", C.c_uint64),
        ("attack", C.c_int32),
        ("defense", C.c_int32),
        ("lscale", C.c_uint32),
        ("rscale", C.c_uint32),
        ("link_marker", C.c_uint32),
    ]


class OCG_Player(C.Structure):
    _fields_ = [
        ("startingLP", C.c_uint32),
        ("startingDrawCount", C.c_uint32),
        ("drawCountPerTurn", C.c_uint32),
    ]


class OCG_DuelOptions(C.Structure):
    _fields_ = [
        ("seed", C.c_uint64 * 4),
        ("flags", C.c_uint64),
        ("team1", OCG_Player),
        ("team2", OCG_Player),
        ("cardReader", C.c_void_p),
        ("payload1", C.c_void_p),
        ("scriptReader", C.c_void_p),
        ("payload2", C.c_void_p),
        ("logHandler", C.c_void_p),
        ("payload3", C.c_void_p),
        ("cardReaderDone", C.c_void_p),
        ("payload4", C.c_void_p),
        ("enableUnsafeLibraries", C.c_uint8),
    ]


class OCG_NewCardInfo(C.Structure):
    _fields_ = [
        ("team", C.c_uint8),
        ("duelist", C.c_uint8),
        ("code", C.c_uint32),
        ("con", C.c_uint8),
        ("loc", C.c_uint32),
        ("seq", C.c_uint32),
        ("pos", C.c_uint32),
    ]


CARD_READER = C.CFUNCTYPE(None, C.c_void_p, C.c_uint32,
                          C.POINTER(OCG_CardData))
CARD_READER_DONE = C.CFUNCTYPE(None, C.c_void_p, C.POINTER(OCG_CardData))
SCRIPT_READER = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p, C.c_char_p)
LOG_HANDLER = C.CFUNCTYPE(None, C.c_void_p, C.c_char_p, C.c_int)


class Duel:
    def __init__(self, seed=0, cards_db=CARD_DB, script_dirs=None, lp=8000,
                 hand=5, draw=1, overrides=None):
        if C.sizeof(C.c_void_p) != 4:
            raise SystemExit(
                "需要 32 位解释器：edopro\\py32\\python.exe ocgduel.py ...")
        if not os.path.exists(DLL_PATH):
            raise SystemExit("找不到 ocgcore.dll: %s" % DLL_PATH)
        self.dll = C.WinDLL(DLL_PATH)
        self.cards_db = cards_db
        self.script_dirs = list(script_dirs or SCRIPT_DIRS)
        # {脚本文件名: 绝对路径}，用于「官方脚本 vs 生成脚本」对照
        self.overrides = dict(overrides or {})
        self.lp = lp
        self.hand = hand
        self.draw = draw
        self.conn = sqlite3.connect(cards_db)
        self.conn.row_factory = sqlite3.Row
        self._cache = {}
        self._keep = []
        self._logs = []
        self._bind()
        self._duel = C.c_void_p()
        self.create(seed)
        self.core_scripts = self._load_core_scripts()

    def _bind(self):
        d = self.dll
        d.OCG_CreateDuel.argtypes = [C.POINTER(C.c_void_p),
                                     C.POINTER(OCG_DuelOptions)]
        d.OCG_CreateDuel.restype = C.c_int
        d.OCG_DestroyDuel.argtypes = [C.c_void_p]
        d.OCG_DuelNewCard.argtypes = [C.c_void_p,
                                      C.POINTER(OCG_NewCardInfo)]
        d.OCG_StartDuel.argtypes = [C.c_void_p]
        d.OCG_DuelProcess.argtypes = [C.c_void_p]
        d.OCG_DuelProcess.restype = C.c_int
        d.OCG_DuelGetMessage.argtypes = [C.c_void_p, C.POINTER(C.c_uint32)]
        d.OCG_DuelGetMessage.restype = C.c_void_p
        d.OCG_DuelSetResponse.argtypes = [C.c_void_p, C.c_char_p,
                                          C.c_uint32]
        d.OCG_LoadScript.argtypes = [C.c_void_p, C.c_char_p, C.c_uint32,
                                     C.c_char_p]
        d.OCG_LoadScript.restype = C.c_int

    def _card(self, code):
        if code in self._cache:
            return self._cache[code]
        try:
            cur = self.conn.execute("SELECT * FROM datas WHERE id=?", (code,))
            row = cur.fetchone()
            row = dict(zip([d[0] for d in cur.description], row)) if row \
                else None
        except sqlite3.Error:
            row = None
        self._cache[code] = row
        return row

    def _find_script(self, name):
        if not name:
            return None
        name = name.replace("\\", "/")
        if name.startswith("./"):
            name = name[2:]
        if "/" in name:
            p = os.path.join(ROOT, name)
            return p if os.path.exists(p) else None
        base = os.path.basename(name)
        if base in self.overrides:
            p = self.overrides[base]
            if p and os.path.exists(p):
                return p
        for d in self.script_dirs:
            p = os.path.join(d, name)
            if os.path.exists(p):
                return p
        return None

    def create(self, seed):
        def card_reader(payload, code, data_ptr):
            try:
                row = self._card(code)
                d = data_ptr.contents
                if row is None:
                    d.code = code
                    return
                d.code = row["id"]
                d.alias = row.get("alias") or 0
                d.type = row.get("type") or 0
                d.level = row.get("level") or 0
                d.attribute = row.get("attribute") or 0
                d.race = row.get("race") or 0
                atk = row.get("atk")
                dfn = row.get("def")
                d.attack = atk if atk is not None else 0
                d.defense = dfn if dfn is not None else 0
                d.lscale = row.get("lscale") or 0
                d.rscale = row.get("rscale") or 0
                d.link_marker = row.get("link_marker") or 0
                sc = row.get("setcode") or 0
                parts = [(sc >> (16 * i)) & 0xFFFF for i in range(4)]
                parts = [p for p in parts if p]
                arr = (C.c_uint16 * (len(parts) + 1))()
                for i, p in enumerate(parts):
                    arr[i] = p
                self._keep.append(arr)
                d.setcodes = C.cast(arr, C.POINTER(C.c_uint16))
            except Exception as e:  # pragma: no cover
                self._logs.append([3, "card_reader error %s: %s"
                                   % (code, e)])

        def card_reader_done(payload, data_ptr):
            pass

        def script_reader(payload, duel, name):
            try:
                path = self._find_script(name.decode("utf-8", "replace"))
                if not path:
                    return 0
                with open(path, "rb") as f:
                    data = f.read()
                buf = C.create_string_buffer(data, len(data) + 1)
                self._keep.append(buf)
                return self.dll.OCG_LoadScript(duel, buf, len(data), name)
            except Exception as e:  # pragma: no cover
                self._logs.append([3, "script_reader error %r: %s"
                                   % (name, e)])
                return 0

        def log_handler(payload, text, kind):
            try:
                s = text.decode("utf-8", "replace") if text else ""
            except Exception:
                s = ""
            self._logs.append([kind, s])

        self._cb_card = CARD_READER(card_reader)
        self._cb_done = CARD_READER_DONE(card_reader_done)
        self._cb_script = SCRIPT_READER(script_reader)
        self._cb_log = LOG_HANDLER(log_handler)

        opts = OCG_DuelOptions()
        rng = random.Random(seed)
        seed_words = [rng.getrandbits(64) for _ in range(4)]
        if not any(seed_words):
            seed_words[0] = 1
        for i, w in enumerate(seed_words):
            opts.seed[i] = w
        opts.flags = 0
        for team in (opts.team1, opts.team2):
            team.startingLP = self.lp
            team.startingDrawCount = self.hand
            team.drawCountPerTurn = self.draw
        opts.cardReader = C.cast(self._cb_card, C.c_void_p)
        opts.payload1 = None
        opts.scriptReader = C.cast(self._cb_script, C.c_void_p)
        opts.payload2 = None
        opts.logHandler = C.cast(self._cb_log, C.c_void_p)
        opts.payload3 = None
        opts.cardReaderDone = C.cast(self._cb_done, C.c_void_p)
        opts.payload4 = None
        opts.enableUnsafeLibraries = 1
        rc = self.dll.OCG_CreateDuel(C.byref(self._duel), C.byref(opts))
        if rc != 0:
            raise RuntimeError("OCG_CreateDuel failed rc=%d" % rc)

    def _load_core_scripts(self):
        out = []
        for name in ("constant.lua", "utility.lua"):
            p = self._find_script(name)
            if not p:
                out.append((name, None, 0))
                continue
            with open(p, "rb") as f:
                data = f.read()
            buf = C.create_string_buffer(data, len(data) + 1)
            self._keep.append(buf)
            ok = self.dll.OCG_LoadScript(self._duel, buf, len(data),
                                         name.encode())
            out.append((name, p, ok))
        # 兼容 shim：旧版 utility.lua 没有 aux.AddCodeList，而部分官方脚本
        # （如 13500611 萌情天马）用它，直接报错导致 initial_effect 整体失败、
        # 效果一个都没注册。注入公共兼容函数让官方脚本能完整注册效果。
        shim = (
            b"local _old_get_id=GetID\n"
            b"GetID=function(...)\n"
            b"  local t,c,o=_old_get_id(...)\n"
            b"  if o~=nil then return t,c,o end\n"
            b"  return t,c,c<100000000 and 1 or 100\n"
            b"end\n"
            b"local _old_relate_chain=Card.IsRelateToChain\n"
            b"Card.IsRelateToChain=function(c,...)\n"
            b"  if select('#',...)==0 then return _old_relate_chain(c,0) end\n"
            b"  return _old_relate_chain(c,...)\n"
            b"end\n"
            # 新版官方脚本存在 SendtoGrave(g,nil,REASON_EFFECT) 三参数
            # 形式；旧引擎只接受 (g,reason)，nil 不能原样透传。
            b"local _old_sendto_grave=Duel.SendtoGrave\n"
            b"Duel.SendtoGrave=function(g,reason,...)\n"
            b"  local compat_reason=...\n"
            b"  if reason==nil and compat_reason~=nil then\n"
            b"    return _old_sendto_grave(g,compat_reason)\n"
            b"  end\n"
            b"  return _old_sendto_grave(g,reason,...)\n"
            b"end\n"
            b"local _code_lists=setmetatable({},{__mode='k'})\n"
            b"if aux then\n"
            b"aux.AddCodeList=function(c,...)\n"
            b"  if not c then return end\n"
            b"  local t=_code_lists[c]\n"
            b"  if not t then t={} _code_lists[c]=t end\n"
            b"  local args={...}\n"
            b"  for i=1,#args do t[args[i]]=true end\n"
            b"end\n"
            b"aux.IsCodeListed=function(c,code)\n"
            b"  local t=c and _code_lists[c]\n"
            b"  return t~=nil and t[code]~=nil\n"
            b"end\n"
            b"if not aux.bpcon then aux.bpcon=function(e,tp,eg,ep,ev,re,r,rp)\n"
            b"  return Duel.IsAbleToEnterBP() or (Duel.GetCurrentPhase()>=PHASE_BATTLE_START and Duel.GetCurrentPhase()<=PHASE_BATTLE)\n"
            b"end end\n"
            b"if not aux.dscon then aux.dscon=function(e,tp,eg,ep,ev,re,r,rp)\n"
            b"  return Duel.GetCurrentPhase()~=PHASE_DAMAGE or not Duel.IsDamageCalculated()\n"
            b"end end\n"
            b"if not aux.gfcheck then aux.gfcheck=function(g,f,a1,a2)\n"
            b"  if #g~=2 then return false end\n"
            b"  local c1=g:GetFirst() local c2=g:GetNext()\n"
            b"  return (f(c1,a1) and f(c2,a2)) or (f(c1,a2) and f(c2,a1))\n"
            b"end end\n"
            b"if not aux.NegateMonsterFilter then aux.NegateMonsterFilter=function(c)\n"
            b"  return c:IsFaceup() and not c:IsDisabled() and (c:IsType(TYPE_EFFECT) or c:GetOriginalType()&TYPE_EFFECT~=0)\n"
            b"end end\n"
            b"end\n"
            b"if not Group.CheckSubGroup then\n"
            b"local function _subgroup_recursive(c,sg,g,f,min,max,...)\n"
            b"  sg:AddCard(c)\n"
            b"  local res=#sg>=min and #sg<=max and f(sg,...)\n"
            b"  if not res and #sg<max then\n"
            b"    local eg=g:Clone()\n"
            b"    for tc in aux.Next(g-sg) do\n"
            b"      res=_subgroup_recursive(tc,sg,eg,f,min,max,...)\n"
            b"      if res then break end\n"
            b"    end\n"
            b"  end\n"
            b"  sg:RemoveCard(c)\n"
            b"  return res\n"
            b"end\n"
            b"Group.CheckSubGroup=function(g,f,min,max,...)\n"
            b"  min=min or 1 max=max or min\n"
            b"  local sg=Group.CreateGroup()\n"
            b"  for tc in aux.Next(g) do\n"
            b"    if _subgroup_recursive(tc,sg,g,f,min,max,...) then return true end\n"
            b"  end\n"
            b"  return false\n"
            b"end\n"
            b"Group.SelectSubGroup=function(g,tp,f,cancelable,min,max,...)\n"
            b"  min=min or 1 max=max or min\n"
            b"  local sg=Group.CreateGroup()\n"
            b"  local fg=Duel.GrabSelectedCard()\n"
            b"  local args={...}\n"
            b"  if #fg>max or #(g+fg)<min then return nil end\n"
            b"  for tc in aux.Next(fg) do sg:AddCard(tc) end\n"
            b"  while true do\n"
            b"    local finish=#sg>=min and #sg<=max and f(sg,...)\n"
            b"    local cg=g:Filter(function(c)\n"
            b"      return sg:IsContains(c) or _subgroup_recursive(c,sg,g,f,min,max,table.unpack(args))\n"
            b"    end,nil)\n"
            b"    if #cg==0 then return nil end\n"
            b"    local tc=cg:SelectUnselect(sg,tp,finish,cancelable and not finish,min,max)\n"
            b"    if not tc then return nil end\n"
            b"    if fg:IsContains(tc) then return nil end\n"
            b"    if sg:IsContains(tc) then sg:RemoveCard(tc) else sg:AddCard(tc) end\n"
            b"    if #sg==max and f(sg,...) then return sg end\n"
            b"    if finish and not sg:IsContains(tc) then return sg end\n"
            b"  end\n"
            b"end\n"
            b"end\n"
            b"if aux and not aux.SelectFromOptions then "
            b"aux.SelectFromOptions=function(tp,...)\n"
            b"  local opts={...}\n"
            b"  local avail={}\n"
            b"  for i=1,#opts do if opts[i][1] then avail[#avail+1]=opts[i][2] end end\n"
            b"  if #avail==0 then return 0 end\n"
            b"  Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_EFFECT)\n"
            b"  local sel=Duel.SelectOption(tp,table.unpack(avail))\n"
            b"  local n=0\n"
            b"  for i=1,#opts do if opts[i][1] then if n==sel then return i end n=n+1 end end\n"
            b"  return 0\n"
            b"end end\n")
        sbuf = C.create_string_buffer(shim, len(shim) + 1)
        self._keep.append(sbuf)
        self.dll.OCG_LoadScript(self._duel, sbuf, len(shim), b"compat.lua")
        return out

    def place_decks(self, decks):
        """decks: {team: [code, ...]}"""
        for team, deck in decks.items():
            for seq, code in enumerate(deck[:60]):
                info = OCG_NewCardInfo()
                info.team = team
                info.duelist = 0
                info.code = code
                info.con = team
                info.loc = LOCATION_DECK
                info.seq = seq
                info.pos = 0
                self.dll.OCG_DuelNewCard(self._duel, C.byref(info))

    def start(self):
        self.dll.OCG_StartDuel(self._duel)

    def drain(self):
        """取回缓冲消息；每帧 uint32 size + data(code 在 data[0])。

        注意：OCG_DuelGetMessage 每次都返回**当前整个缓冲**（不清空；
        清空发生在下一次 OCG_DuelProcess 开头），所以只能调用一次。
        """
        msgs = []
        n = C.c_uint32(0)
        ptr = self.dll.OCG_DuelGetMessage(self._duel, C.byref(n))
        if not ptr or n.value == 0:
            return msgs
        raw = C.string_at(ptr, n.value)
        self._keep.append(raw)
        off = 0
        while off + 4 <= len(raw):
            plen = struct.unpack_from("<I", raw, off)[0]
            if plen == 0 or off + 4 + plen > len(raw):
                break
            frame = raw[off + 4: off + 4 + plen]
            m = parse_message(frame[0], frame[1:])
            m["_raw"] = frame.hex()
            msgs.append(m)
            off += 4 + plen
        return msgs

    def respond(self, payload):
        buf = C.create_string_buffer(payload, len(payload))
        self._keep.append(buf)
        self.dll.OCG_DuelSetResponse(self._duel, buf, len(payload))

    def run(self, bot, max_steps=20000, max_turns=0):
        records = []
        idle = 0
        while True:
            if max_turns and bot.turns > max_turns:
                return "turn_limit", records
            if len(records) > max_steps:
                return "step_limit", records
            status = self.dll.OCG_DuelProcess(self._duel)
            msgs = self.drain()
            records.extend(msgs)
            if any(m["code"] == 5 for m in msgs):
                return "win", records
            if status == 0:
                return "end", records
            # 无论是否要响应，都要把消息喂给 bot（回合计数/占位表依赖它）
            for m in msgs:
                bot.observe(m)
            if status == 1:
                resp = bot.decide(msgs)
                if resp is None:
                    name = bot.pending["name"] if bot.pending else "?"
                    return "unhandled:" + name, records
                self.respond(resp)
            elif status == 2:
                idle = idle + 1 if not msgs else 0
                if idle > 200:
                    return "stall", records

    def close(self):
        try:
            self.dll.OCG_DestroyDuel(self._duel)
        except Exception:
            pass
        try:
            self.conn.close()
        except Exception:
            pass


def deck_from_codes(codes, copies=20):
    deck = []
    for c in codes:
        deck.extend([c] * copies)
    return deck[:60]


def summarize(records):
    from collections import Counter
    return Counter(m["name"] for m in records)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", type=int, default=89631139)
    ap.add_argument("--deck", default="")
    ap.add_argument("--opponent", type=int, default=46986414)
    ap.add_argument("--turns", type=int, default=6)
    ap.add_argument("--lp", type=int, default=8000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--scripts", action="append", default=[])
    ap.add_argument("--db", default=CARD_DB)
    ap.add_argument("--json", default="")
    ap.add_argument("--verbose", type=int, default=0)
    a = ap.parse_args()

    duel = Duel(seed=a.seed, cards_db=a.db,
                script_dirs=list(a.scripts) + SCRIPT_DIRS, lp=a.lp)
    print("core scripts:", [(n, ok) for n, _, ok in duel.core_scripts])
    if not all(ok for _, _, ok in duel.core_scripts):
        print("警告：constant.lua/utility.lua 加载失败，卡脚本会大面积报错")
    codes = [int(x) for x in a.deck.split(",") if x.strip()] or [a.code]
    duel.place_decks({0: deck_from_codes(codes),
                      1: deck_from_codes([a.opponent])})
    duel.start()
    bot = Bot(seed=a.seed)
    status, records = duel.run(bot, max_turns=a.turns)
    print("status:", status, "turns:", bot.turns, "msgs:", len(records))
    for k, v in summarize(records).most_common(12):
        print("  %-24s %d" % (k, v))
    if a.verbose:
        for m in records:
            if m["code"] in QUERY_CODES or m["code"] in (1, 5, 40, 50, 90):
                detail = {k: v for k, v in m.items()
                          if k not in ("_raw", "query")}
                print("   ", m["name"],
                      json.dumps(detail, ensure_ascii=False)[:220])
    print("logs:", len(duel._logs))
    for k, s in duel._logs[:15]:
        print("   log[%d] %s" % (k, s))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({
                "status": status, "turns": bot.turns,
                "core_scripts": [(n, p, ok) for n, p, ok in duel.core_scripts],
                "logs": duel._logs, "actions": bot.actions,
                "messages": [{k: v for k, v in m.items() if k != "_raw"}
                             for m in records],
            }, f, ensure_ascii=False, indent=1)
    duel.close()


if __name__ == "__main__":
    main()
