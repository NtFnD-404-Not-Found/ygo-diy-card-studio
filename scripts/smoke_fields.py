import json
import urllib.request

BASE = "http://127.0.0.1:8095"


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))


h = get("/health")
print("health version:", h.get("version"), "engine:", h.get("version") and "ok")

q = "从卡组把1张「ブルーアイズ」卡加入手卡"
n = post("/api/normalize", {"text": q})
print("norm text:", n["text"])
print("norm fields:", n["fields"])
l = post("/api/lua", {"text": q, "name": "测试卡", "kind": "spell"})
print("lua ok:", l["ok"], "sandbox:", l["sandbox"], "0xdd:", "IsSetCard(0xdd)" in l["code"])
hq = "从卡组把1张「英雄」卡加入手卡"
lh = post("/api/lua", {"text": hq, "name": "测试卡", "kind": "spell"})
print("hero 0x8:", "IsSetCard(0x8)" in lh["code"], "0x3008:", "IsSetCard(0x3008)" in lh["code"])
