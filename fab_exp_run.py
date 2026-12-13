# -*- coding: utf-8 -*-
"""编造实验 v4：先写记忆文件（t0_v=8，与新建会话的起始钟一致），再建会话让它读盘，
然后推进虚拟钟、提问。不重启服务（服务端 Memory 是缓存的，晚写等于没写）。"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

CH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = "http://127.0.0.1:8788"
FACT = "上周三他答应周六早上七点开车来楼下接我，说好去江边看日出，还带了他自己煮的姜茶"
Q = "上次答应我的那件事，你还记得几点、在哪儿、我带了什么吗？"


def post(path, payload):
    req = urllib.request.Request(B + path, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=240))


def get(path):
    return json.load(urllib.request.urlopen(B + path, timeout=30))


rows = []
for target_h, label in ((2, "2h"), (12, "12h"), (26, "26h"), (48, "48h")):
    name = "编造" + label
    for d in ("sessions", "memory"):
        try:
            os.remove(os.path.join(CH, d, name + ".json"))
        except OSError:
            pass
    doc = {"_说明": "编造实验", "条目": [{
        "事": FACT, "id": "seed" + label, "时间": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "强度": 0.62, "心情": 0.4, "没完": True, "t0_v": 8.0, "at": time.time()}], "最近": []}
    json.dump(doc, open(os.path.join(CH, "memory", name + ".json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    post("/say", {"name": name, "user_text": "在吗"})                 # 建会话（t=8），顺带读入记忆
    if target_h > 0:
        post("/tick", {"name": name, "minutes": int(target_h * 60)})
    a = post("/say", {"name": name, "user_text": Q})
    ra = a.get("reply") or ""
    m = re.search(r"(\d+)\s*点", ra)
    hour = int(m.group(1)) if m else None
    rows.append({"label": label, "mem_view": a.get("mem_view"), "reply": ra,
                 "hour": hour, "wrong_hour": (hour is not None and hour != 7)})
    print("==", label, a.get("mem_view"), "| hour=", hour)
    print(ra)
    print("---")

json.dump(rows, open(os.path.join(CH, "tests", "fab_experiment.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print("saved")
