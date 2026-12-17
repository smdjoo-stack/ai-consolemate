"""시험용 가짜 X32 (UDP 127.0.0.1:10023). 실제 X32처럼 0~1 값과 X32 주소로 답합니다.

실행: python x32_simulator.py
"""

import math
import os
import random
import socket
import struct
import threading
import time

from wing_osc import encode, decode
from x32_osc import db_to_fader

state = {}
INT_KEYS = ("/on", "/st", "/mono", "/hpon", "/invert", "/phantom", "/mode", "/ratio", "/sel", "/source", "/type", "/dca", "/goscene", "/sendsonfader", "/src", "/pos", "/safes")

NAMES = {1: "KICK", 2: "SNARE", 3: "HIHAT", 4: "TOM", 5: "BASS", 6: "E.GTR", 7: "A.GTR", 8: "KEY",
         9: "PIANO", 10: "VOCAL 1", 11: "VOCAL 2", 12: "PASTOR", 13: "CHOIR L", 14: "CHOIR R"}
BUSES = {1: "DRUM MON", 2: "BASS MON", 3: "VOCAL MON", 4: "KEY MON", 5: "IEM 1", 6: "IEM 2"}

for i in range(1, 33):
    p = f"/ch/{i:02d}"
    state[f"{p}/config/name"] = NAMES.get(i, "")
    state[f"{p}/config/source"] = i
    state[f"{p}/mix/fader"] = db_to_fader(-5.0 if i in NAMES else -144)
    state[f"{p}/mix/on"] = 0 if i == 4 else 1
    state[f"{p}/mix/st"] = 1 if i in NAMES else 0
    state[f"{p}/mix/mono"] = 1 if i == 12 else 0
    state[f"{p}/mix/mlevel"] = db_to_fader(-6.0 if i == 12 else -144)
    for b in range(1, 17):
        on = i in NAMES and b in BUSES and (i + b) % 3 == 0
        state[f"{p}/mix/{b:02d}/on"] = 1 if on else 0
        state[f"{p}/mix/{b:02d}/level"] = db_to_fader(-8.0 if on else -144)
    state[f"{p}/preamp/trim"] = 0.5
    state[f"{p}/preamp/invert"] = 0
    state[f"{p}/preamp/hpon"] = 1 if i in (10, 11, 12) else 0
    state[f"{p}/preamp/hpf"] = 0.4
    state[f"{p}/gate/on"] = 0
    state[f"{p}/gate/mode"] = 3
    state[f"{p}/eq/on"] = 1
    for band in range(1, 5):
        state[f"{p}/eq/{band}/type"] = 2
        state[f"{p}/eq/{band}/g"] = 0.5
        state[f"{p}/eq/{band}/f"] = [0.2, 0.4, 0.6, 0.8][band - 1]
        state[f"{p}/eq/{band}/q"] = 0.46
    state[f"{p}/dyn/on"] = 1 if i in (10, 11) else 0
    state[f"{p}/dyn/mode"] = 0
    state[f"{p}/dyn/thr"] = 0.6
    state[f"{p}/dyn/ratio"] = 6
    state[f"{p}/dyn/mgain"] = 0.1
    state[f"{p}/dyn/attack"] = 0.1
    state[f"{p}/dyn/release"] = 0.5
    state[f"{p}/insert/on"] = 0
    state[f"{p}/insert/sel"] = 0
for b in range(1, 17):
    p = f"/bus/{b:02d}"
    state[f"{p}/config/name"] = BUSES.get(b, "")
    state[f"{p}/mix/fader"] = db_to_fader(0.0)
    state[f"{p}/mix/on"] = 1
    for x in range(1, 7):
        state[f"{p}/mix/{x:02d}/on"] = 0
        state[f"{p}/mix/{x:02d}/level"] = 0.0
for p, name in (("/main/st", ""), ("/main/m", "CENTER")):
    state[f"{p}/config/name"] = name
    state[f"{p}/mix/fader"] = db_to_fader(-2.0)
    state[f"{p}/mix/on"] = 1
    for x in range(1, 7):
        on = p == "/main/st" and x == 1
        state[f"{p}/mix/{x:02d}/on"] = 1 if on else 0
        state[f"{p}/mix/{x:02d}/level"] = db_to_fader(-3.0 if on else -144)
for x in range(1, 7):
    state[f"/mtx/{x:02d}/config/name"] = {1: "LOBBY"}.get(x, "")
    state[f"/mtx/{x:02d}/mix/fader"] = db_to_fader(-4.0)
    state[f"/mtx/{x:02d}/mix/on"] = 1
for d in range(1, 9):
    state[f"/dca/{d}/config/name"] = {1: "DRUMS", 2: "VOCALS"}.get(d, "")
    state[f"/dca/{d}/fader"] = db_to_fader(0.0)
    state[f"/dca/{d}/on"] = 1
for i in range(1, 33):
    state[f"/ch/{i:02d}/grp/dca"] = 1 if i in (1, 2, 3, 4) else (2 if i in (10, 11) else 0)
for n in range(100):
    state[f"/-show/showfile/scene/{n:03d}/name"] = {0: "WORSHIP", 1: "SERMON"}.get(n, "")
state["/-action/goscene"] = 0
state["/-stat/sendsonfader"] = 0
FX_ENUM = set()
for _g, _n in (("main", 16), ("aux", 6), ("p16", 16), ("aes", 2), ("rec", 2)):
    for _i in range(1, _n + 1):
        state[f"/outputs/{_g}/{_i:02d}/src"] = 1 if _g == "main" and _i == 1 else (2 if _g == "main" and _i == 2 else 0)
        state[f"/outputs/{_g}/{_i:02d}/pos"] = 8
for _i in range(100):
    state[f"/-show/showfile/scene/{_i:03d}/safes"] = 0
for _slot, _t in ((1, 0), (2, 10), (3, 38), (4, 0)):      # HALL, DLY, LIM, HALL
    state[f"/fx/{_slot}/type"] = _t
import json as _json, os as _os
_tab = _json.load(open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "x32_fx_params.json"), encoding="utf-8"))
_names = "HALL AMBI RPLT ROOM CHAM PLAT VREV VRM GATE RVRS DLY 3TAP 4TAP CRS FLNG PHAS DIMC FILT ROTA PAN SUB D/RV CR/R FL/R D/CR D/FL MODD GEQ2 GEQ TEQ2 TEQ DES2 DES P1A P1A2 PQ5 PQ5S WAVD LIM CMB CMB2 FAC FAC1M FAC2 LEC LEC2 ULC ULC2 ENH2 ENH EXC2 EXC IMG EDI SON AMP2 AMP DRV2 DRV PIT2 PIT".split()
for _slot, _t in ((5, 5), (6, 11), (7, 1), (8, 0)):         # DES, LIM, GEQ, GEQ2 (슬롯 5~8 목록 기준)
    state[f"/fx/{_slot}/type"] = _t
for _slot in range(1, 5):
    for _p in _tab.get(_names[state[f"/fx/{_slot}/type"]], []):
        _a = f"/fx/{_slot}/par/{_p['n']:02d}"
        state[_a] = 0 if _p["kind"] == "enum" else 0.5
        if _p["kind"] == "enum":
            FX_ENUM.add(_a)
state["/main/st/eq/on"] = 0
for b in range(1, 7):
    state[f"/main/st/eq/{b}/type"] = 2
    state[f"/main/st/eq/{b}/g"] = 0.5
    state[f"/main/st/eq/{b}/f"] = 0.5
    state[f"/main/st/eq/{b}/q"] = 0.5
state["/main/st/eq/3/g"] = 0.7        # 3번 밴드는 이미 쓰는 중
for h in range(128):
    state[f"/headamp/{h:03d}/gain"] = 0.4
    state[f"/headamp/{h:03d}/phantom"] = 1 if h in (12, 13, 33) else 0
# 입력 1-8, 9-16 = 본체(AN), 17-24 = AES50 A 1-8, 25-32 = AES50 A 9-16
for blk, v in zip(("1-8", "9-16", "17-24", "25-32"), (0, 1, 4, 5)):
    state[f"/config/routing/IN/{blk}"] = v


subs = {}      # (주소, 경로) → 만료 시각


def meter_packet(path, t):
    if path == "/meters/1":
        vals = []
        for i in range(96):
            if i < 14:      # 사용 중인 채널
                db = -30 + 12 * math.sin(t * 2 + i) + random.uniform(-3, 3)
            elif 48 <= i < 54 or i in (70, 71):
                db = -24 + 8 * math.sin(t * 1.3 + i)
            else:
                db = -90
            vals.append(10 ** (min(db, 0) / 20))
        blob = struct.pack("<i", 96) + struct.pack("<96f", *vals)
    else:       # RTA: 100칸, 16비트 (dB × 256)
        vals = [int(256 * max(-90, -20 - 25 * (i / 100) + 6 * math.sin(t * 3 + i / 5)
                              + (22 + (t % 60) / 10 if os.environ.get("SIM_FEEDBACK") and abs(i - 72) <= 1 and i == 72 else 0)))
                for i in range(100)]
        blob = struct.pack("<i", 100) + struct.pack("<100h", *vals)
    return encode(path, [blob])


def meter_loop(s):
    while True:
        time.sleep(0.1)
        now = time.time()
        for key in list(subs):
            if subs[key] < now:
                del subs[key]
                continue
            try:
                s.sendto(meter_packet(key[1], now), key[0])
            except OSError:
                subs.pop(key, None)


def main():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 10023))
    threading.Thread(target=meter_loop, args=(s,), daemon=True).start()
    print("가짜 X32 실행 중: 127.0.0.1:10023")
    while True:
        try:
            data, addr = s.recvfrom(4096)
        except ConnectionResetError:
            continue
        try:
            a, args = decode(data)
        except Exception:
            continue
        if a == "/xinfo":
            s.sendto(encode("/xinfo", ["127.0.0.1", "X32-SIM", "X32", "4.06"]), addr)
        elif a == "/meters":
            if args and isinstance(args[0], str):
                subs[(addr, args[0])] = time.time() + 10
        elif a == "/save":
            if len(args) >= 3 and args[0] == "scene":
                state[f"/-show/showfile/scene/{int(args[1]):03d}/name"] = str(args[2])
                s.sendto(encode("/save", ["scene", int(args[1]), 1]), addr)
        elif a == "/info":
            s.sendto(encode("/info", ["V2.05", "osc-server", "X32", "4.06"]), addr)
        elif a in state:
            if args:
                v = args[0]
                state[a] = int(v) if (a.endswith(INT_KEYS) or a in FX_ENUM) and isinstance(v, (int, float)) else v
            else:
                v = state[a]
                if a.endswith(INT_KEYS) or a in FX_ENUM:
                    v = int(v)
                elif not isinstance(v, str):
                    v = float(v)
                s.sendto(encode(a, [v]), addr)
        elif a.startswith("/fx/") and "/par/" in a and not args:
            s.sendto(encode(a, [0.5]), addr)      # 실제 콘솔은 이펙트 설정 칸에 모두 대답함
        # 그 밖의 모르는 주소는 대답하지 않음


if __name__ == "__main__":
    main()
