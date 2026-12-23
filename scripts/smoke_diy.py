# -*- coding: utf-8 -*-
"""DIY 字段库冒烟：增删查 + 标准化识别 + Lua 生成 IsSetCard。"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8087"
NAME = sys.argv[2] if len(sys.argv) > 2 else "幻星冒烟"
VARIANT = "幻星 冒烟"


def call(method, path, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


code, data = call("GET", "/api/diy_fields")
print("list:", code, "count", len(data.get("fields", [])), "next", data.get("next_code"))

code, data = call("POST", "/api/diy_fields", {"name": NAME, "code": ""})
print("add:", code, data.get("field"), "| next", data.get("next_code"))
code, data = call("GET", "/api/diy_fields")
mine = next((f for f in data.get("fields", []) if f["name"] == NAME), None)
print("assigned:", mine)
print("add dup:", call("POST", "/api/diy_fields", {"name": NAME})[0])
print("add official:", call("POST", "/api/diy_fields", {"name": "青眼"})[0])

code, data = call("POST", "/api/normalize", {"text": f"从卡组把1张「{VARIANT}」卡加入手卡"})
print("norm text:", data.get("text"))
print("norm fields:", data.get("fields"))

code, data = call("POST", "/api/lua", {"text": f"从卡组把1张「{VARIANT}」卡加入手卡",
                                       "name": "测试卡", "kind": "spell"})
lua = data.get("code", "")
print("lua:", code, "ok", data.get("ok"), "sandbox", data.get("sandbox"),
      "SetCard", "IsSetCard(%s)" % (mine or {}).get("code", "") in lua)

code, data = call("DELETE", "/api/diy_fields/" + urllib.parse.quote(NAME))
print("del:", code, "exists", any(f["name"] == NAME for f in data.get("fields", [])))
