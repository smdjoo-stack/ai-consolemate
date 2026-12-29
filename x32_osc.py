"""Behringer X32 / Midas M32 통신 (OSC, UDP 10023).

프로그램의 나머지 부분은 WING 방식 주소(/ch/1/fdr 등, 값은 dB)로 말합니다.
이 파일의 X32Client 가 그것을 X32 주소(/ch/01/mix/fader, 값은 0~1)로 바꿔 주므로
화면·AI·예배 순서 기능을 그대로 쓸 수 있습니다.

근거: Patrick-Gilles Maillot, "Unofficial X32/M32 OSC Remote Protocol" (페이더 법칙, 주소, 입력 번호, headamp 번호)
"""

import math
import re
import struct
import socket
import threading
import time

import safety
from wing_osc import encode, decode

OSC_PORT = 10023
FAMILY = "x32"
NEG_INF = -144.0          # 프로그램 안에서 -∞ 를 나타내는 값 (WING 과 같게)


class Unsupported(TimeoutError):
    """X32에 없는 항목. 기존 코드가 '값 없음'으로 처리하도록 TimeoutError 의 한 종류로 둡니다."""


# ---------------------------------------------------------------- 값 변환
def fader_to_db(f):
    f = float(f)
    if f <= 0:
        return NEG_INF
    if f >= 0.5:
        return f * 40 - 30
    if f >= 0.25:
        return f * 80 - 50
    if f >= 0.0625:
        return f * 160 - 70
    return f * 480 - 90


def db_to_fader(db):
    db = safety.finite(db, "레벨")      # NaN 이면 아래 계산이 1.0(+10 dB)이 되므로 먼저 거부
    if db <= -90:
        return 0.0
    if db < -60:
        f = (db + 90) / 480
    elif db < -30:
        f = (db + 70) / 160
    elif db < -10:
        f = (db + 50) / 80
    else:
        f = (db + 30) / 40
    return max(0.0, min(1.0, f))


def _lin(v, lo, hi):
    return max(0.0, min(1.0, (safety.finite(v, "값") - lo) / (hi - lo)))


def _log(v, lo, hi):
    v = max(min(lo, hi), min(max(lo, hi), safety.finite(v, "값")))
    return max(0.0, min(1.0, math.log(v / lo) / math.log(hi / lo)))


GATE_MODES = ["EXP2", "EXP3", "EXP4", "GATE", "DUCK"]
DYN_MODES = ["COMP", "EXP"]
RATIOS = [1.1, 1.3, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 7.0, 10.0, 20.0, 100.0]
INSERTS = ["NONE"] + [f"FX{n}{s}" for n in range(1, 9) for s in "LR"] + [f"AUX{n}" for n in range(1, 7)]
IN_BLOCKS = ["1-8", "9-16", "17-24", "25-32"]


# 규칙: (종류, x32주소, 추가값)
#  fader: 0~1 ↔ dB / onmute: X32 'on'(1=소리 남) ↔ 뮤트 / bool / text / lin(lo,hi) / log(lo,hi)
#  enum(목록): 숫자 ↔ 글자 / ratio / const(값) / headamp
def _strip(kind, n):
    """WING 의 채널·AUX 를 X32 주소 앞부분으로."""
    if kind == "ch" and 1 <= n <= 32:
        return f"/ch/{n:02d}"
    if kind == "aux" and 1 <= n <= 8:
        return f"/auxin/{n:02d}"
    return None


def translate(addr):
    m = re.fullmatch(r"/(ch|aux)/(\d+)/(.+)", addr)
    if m:
        p = _strip(m.group(1), int(m.group(2)))
        rest = m.group(3)
        if p is None:
            return None
        simple = {"name": ("text", "config/name"), "$name": ("text", "config/name"),
                  "fdr": ("fader", "mix/fader"), "mute": ("onmute", "mix/on")}
        if rest in simple:
            k, a = simple[rest]
            return (k, f"{p}/{a}", None)
        s = re.fullmatch(r"send/(\d+)/(on|lvl)", rest)
        if s:
            b = int(s.group(1))
            if not 1 <= b <= 16:
                return None
            return ("bool", f"{p}/mix/{b:02d}/on", None) if s.group(2) == "on" else ("fader", f"{p}/mix/{b:02d}/level", None)
        s = re.fullmatch(r"main/(\d+)/(on|lvl)", rest)
        if s:
            mm, what = int(s.group(1)), s.group(2)
            if mm == 1:     # 채널 → LR: 켜기/끄기만 있고 크기는 채널 페이더
                return ("bool", f"{p}/mix/st", None) if what == "on" else ("const", None, 0.0)
            if mm == 2:     # 채널 → MONO(가운데)
                return ("bool", f"{p}/mix/mono", None) if what == "on" else ("fader", f"{p}/mix/mlevel", None)
            return None
        if m.group(1) != "ch":
            return None
        ch = {
            "in/conn/grp": ("srcgrp", p, None), "in/conn/in": ("srcnum", p, None),
            "in/set/trim": ("lin", f"{p}/preamp/trim", (-18, 18)), "in/set/inv": ("bool", f"{p}/preamp/invert", None),
            "flt/lc": ("bool", f"{p}/preamp/hpon", None), "flt/lcf": ("log", f"{p}/preamp/hpf", (20, 400)),
            "gate/on": ("bool", f"{p}/gate/on", None), "gate/mdl": ("enum", f"{p}/gate/mode", GATE_MODES),
            "eq/on": ("bool", f"{p}/eq/on", None), "eq/mdl": ("const", None, "STD"),
            "dyn/on": ("bool", f"{p}/dyn/on", None), "dyn/mdl": ("enum", f"{p}/dyn/mode", DYN_MODES),
            "dyn/thr": ("lin", f"{p}/dyn/thr", (-60, 0)), "dyn/ratio": ("ratio", f"{p}/dyn/ratio", None),
            "dyn/gain": ("lin", f"{p}/dyn/mgain", (0, 24)), "dyn/att": ("lin", f"{p}/dyn/attack", (0, 120)),
            "dyn/rel": ("log", f"{p}/dyn/release", (5, 4000)),
            "dyn/knee": ("lin", f"{p}/dyn/knee", (0, 5)), "dyn/mix": ("lin", f"{p}/dyn/mix", (0, 100)),
            "preins/on": ("bool", f"{p}/insert/on", None), "preins/ins": ("enum", f"{p}/insert/sel", INSERTS),
        }
        if rest in ch:
            return ch[rest]
        e = re.fullmatch(r"eq/([1-4])([gfq])", rest)
        if e:
            band, part = e.group(1), e.group(2)
            return {"g": ("lin", f"{p}/eq/{band}/g", (-15, 15)), "f": ("log", f"{p}/eq/{band}/f", (20, 20000)),
                    "q": ("log", f"{p}/eq/{band}/q", (10, 0.3))}[part]
        return None

    m = re.fullmatch(r"/(bus|main|mtx|dca)/(\d+)/(.+)", addr)
    if m:
        kind, n, rest = m.group(1), int(m.group(2)), m.group(3)
        if kind == "bus" and 1 <= n <= 16:
            p, mixp = f"/bus/{n:02d}", f"/bus/{n:02d}/mix"
        elif kind == "main" and n in (1, 2):
            p = "/main/st" if n == 1 else "/main/m"
            mixp = p + "/mix"
        elif kind == "mtx" and 1 <= n <= 6:
            p, mixp = f"/mtx/{n:02d}", f"/mtx/{n:02d}/mix"
        elif kind == "dca" and 1 <= n <= 8:
            p, mixp = f"/dca/{n}", f"/dca/{n}"
        else:
            return None
        if kind == "main" and n == 1:      # 메인 LR 의 6밴드 EQ
            if rest == "eq/on":
                return ("bool", "/main/st/eq/on", None)
            e = re.fullmatch(r"eq/([1-6])([gfq])", rest)
            if e:
                band, part = e.group(1), e.group(2)
                return {"g": ("lin", f"/main/st/eq/{band}/g", (-15, 15)), "f": ("log", f"/main/st/eq/{band}/f", (20, 20000)),
                        "q": ("log", f"/main/st/eq/{band}/q", (10, 0.3))}[part]
        if rest in ("name", "$name"):
            return ("text", f"{p}/config/name", None)
        if rest == "fdr":
            return ("fader", f"{mixp}/fader", None)
        if rest == "mute":
            return ("onmute", f"{mixp}/on", None)
        s = re.fullmatch(r"send/MX(\d+)/(on|lvl)", rest)
        if s and kind in ("bus", "main"):
            x = int(s.group(1))
            if not 1 <= x <= 6:
                return None
            return ("bool", f"{mixp}/{x:02d}/on", None) if s.group(2) == "on" else ("fader", f"{mixp}/{x:02d}/level", None)
        return None

    m = re.fullmatch(r"/io/in/(LCL|A|B)/(\d+)/(g|vph|name)", addr)
    if m:
        grp, n, what = m.group(1), int(m.group(2)), m.group(3)
        base, top = {"LCL": (-1, 32), "A": (31, 48), "B": (79, 48)}[grp]
        if not 1 <= n <= top:
            return None
        if what == "name":
            return ("const", None, "")
        h = f"/headamp/{base + n:03d}"
        return ("lin", f"{h}/gain", (-12, 60)) if what == "g" else ("bool", f"{h}/phantom", None)
    if addr == "/$ctl/OSC/ronly":
        return ("const", None, 0)
    return None


# ---------------------------------------------------------------- 클라이언트
class X32Client:
    family = FAMILY

    def __init__(self, host: str, port: int = OSC_PORT, timeout: float = 1.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self._tl = threading.local()      # 스레드별 임시 짧은 대기 시간(set_quick) — 다른 스레드의 요청 대기 시간을 바꾸지 않음
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("", 0))
        self._lock = threading.Lock()
        self._blocks = (0.0, None)
        self._meters = MeterStream(host, port)

    # ---- 날것의 X32 주소
    def _drain(self):
        self._sock.setblocking(False)
        try:
            while True:
                self._sock.recvfrom(4096)
        except OSError:
            pass
        finally:
            self._sock.setblocking(True)

    def set_quick(self, seconds):
        """이 스레드의 응답 대기 시간을 잠시 줄인다(없는 항목을 훑을 때). 이전 값을 돌려주니 restore_quick 에 넘길 것."""
        prev = getattr(self._tl, "timeout", None)
        self._tl.timeout = seconds
        return prev

    def restore_quick(self, prev):
        self._tl.timeout = prev

    def _wait(self):
        return getattr(self._tl, "timeout", None) or self.timeout

    def raw_get(self, address, args=()):
        with self._lock:
            self._drain()
            self._sock.sendto(encode(address, list(args)), (self.host, self.port))
            deadline = time.time() + self._wait()
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise TimeoutError(f"X32 응답 없음 ({self.host}:{self.port} {address}). "
                                       "콘솔 IP와 네트워크 연결을 확인하세요.")
                self._sock.settimeout(remaining)
                try:
                    data, sender = self._sock.recvfrom(4096)
                except (socket.timeout, ConnectionResetError):
                    continue
                if not safety.from_console(sender, self.host):
                    continue                  # 콘솔이 아닌 기기가 보낸 응답은 무시
                try:
                    addr, args = decode(data)
                except Exception:
                    continue
                if addr == address:
                    return args

    def raw_set(self, address, value):
        with self._lock:
            self._sock.sendto(encode(address, [value]), (self.host, self.port))

    def _raw_num(self, address):
        args = self.raw_get(address)
        nums = [a for a in args if isinstance(a, (int, float))]
        return nums[-1] if nums else None

    # ---- 입력 단자 (채널 source + 입력 블록 설정)
    def _routing_blocks(self):
        t, blocks = self._blocks
        if blocks is None or time.time() - t > 10:
            blocks = [self._raw_num(f"/config/routing/IN/{b}") for b in IN_BLOCKS]
            self._blocks = (time.time(), blocks)
        return blocks

    def _source(self, p):
        s = self._raw_num(f"{p}/config/source")
        s = int(s or 0)
        if s == 0:
            return "OFF", 0
        if s <= 32:
            v = self._routing_blocks()[(s - 1) // 8]
            off = (s - 1) % 8
            v = 0 if v is None else int(v)
            if v <= 3:
                return "LCL", v * 8 + off + 1
            if v <= 9:
                return "A", (v - 4) * 8 + off + 1
            if v <= 15:
                return "B", (v - 10) * 8 + off + 1
            return "CRD", (v - 16) * 8 + off + 1
        if s <= 38:
            return "AUX", s - 32
        if s <= 40:
            return "USB", s - 38
        if s <= 48:
            return "FX", s - 40
        return "BUS", s - 48

    # ---- WING 방식 주소로 조회·설정
    def get(self, address: str):
        r = translate(address)
        if r is None:
            raise Unsupported(f"X32에는 없는 항목: {address}")
        kind, xaddr, extra = r
        if kind == "const":
            return [extra]
        if kind in ("srcgrp", "srcnum"):
            grp, num = self._source(xaddr)
            return [grp] if kind == "srcgrp" else [str(num)]
        args = self.raw_get(xaddr)
        if kind == "text":
            return [next((a for a in args if isinstance(a, str)), "")]
        nums = [a for a in args if isinstance(a, (int, float))]
        if not nums:
            return [None]
        v = nums[-1]
        if kind == "fader":
            return [round(fader_to_db(v), 2)]
        if kind == "onmute":
            return [0 if int(v) else 1]
        if kind == "bool":
            return [1 if int(v) else 0]
        if kind == "lin":
            lo, hi = extra
            return [round(lo + float(v) * (hi - lo), 2)]
        if kind == "log":
            lo, hi = extra
            return [round(lo * (hi / lo) ** float(v), 2)]
        if kind == "enum":
            i = int(v)
            return [extra[i] if 0 <= i < len(extra) else str(i), i]
        if kind == "ratio":
            i = int(v)
            return [RATIOS[i] if 0 <= i < len(RATIOS) else None]
        return [v]

    def _encode_value(self, kind, extra, value):
        if kind == "fader":
            return float(db_to_fader(value))
        if kind == "onmute":
            return 0 if safety.finite(value, "값") >= 0.5 else 1
        if kind == "bool":
            return 1 if safety.finite(value, "값") >= 0.5 else 0
        if kind == "lin":
            return float(_lin(value, *extra))
        if kind == "log":
            return float(_log(value, *extra))
        if kind == "text":
            return str(value)[:12]
        if kind == "enum":
            if isinstance(value, str):
                if value not in extra:
                    raise ValueError(f"고를 수 있는 값: {', '.join(extra)}")
                return extra.index(value)
            return int(safety.finite(value, "값"))
        if kind == "ratio":
            v = safety.finite(value, "값")
            return min(range(len(RATIOS)), key=lambda i: abs(RATIOS[i] - v))
        raise Unsupported("X32에서 바꿀 수 없는 항목입니다.")

    def send(self, address: str, value):
        safety.check_addr(address)
        r = translate(address)
        if r is None or r[0] in ("const", "srcgrp", "srcnum"):
            if r and r[0] == "const" and float(value or 0) == float(r[2] or 0):
                return
            raise Unsupported(f"X32에서 바꿀 수 없는 항목: {address}")
        kind, xaddr, extra = r
        self.raw_set(xaddr, self._encode_value(kind, extra, value))

    def set(self, address: str, value):
        self.send(address, value)
        time.sleep(0.02)
        return self.get(address)

    # ---- 미터 · RTA
    def _meter_stream(self):
        """콘솔 IP가 바뀌면(self.host 갱신) 미터도 새 주소로 다시 엶 (옛 주소에 남던 문제 고침)."""
        if self._meters.host != self.host:
            self._meters.IDLE = 0
            self._meters = MeterStream(self.host, self.port)
        return self._meters

    def meters(self):
        """(시각, [dB...]) — /meters/1 묶음."""
        return self._meter_stream().read(METER_ALL)

    def rta(self):
        """(시각, [dB...]) — RTA 막대들(왼쪽이 저음)."""
        return self._meter_stream().read(METER_RTA)

    def close(self):
        self._meters.IDLE = 0
        self._sock.close()


# ---------------------------------------------------------------- 미터 · RTA
METER_ALL = "/meters/1"      # 채널·AUX·FX·버스·매트릭스·메인 (한 묶음)
METER_RTA = "/meters/15"     # RTA
# /meters/1 안의 위치 (비공식 문서 기준, 실제 콘솔 확인 필요)
M_CH, M_AUX, M_FX, M_BUS, M_MTX, M_MAIN = 0, 32, 40, 48, 64, 70


def _to_db(v):
    return NEG_INF if v <= 1e-7 else max(NEG_INF, 20 * math.log10(v))


def parse_meter_blob(blob, as_linear=True):
    """/meters/N 응답(blob) → dB 목록.
    blob = [개수(리틀엔디언 int32)][값들]. 값이 32비트 실수(선형 크기)이면 dB 로 바꾸고,
    16비트 정수이면 256 으로 나눈 값을 dB 로 봅니다. 길이로 둘을 구분합니다."""
    if len(blob) < 4:
        return []
    n = struct.unpack("<i", blob[:4])[0]
    body = blob[4:]
    if n <= 0:
        return []
    if len(body) == 4 * n:   # 4바이트씩(실수)
        vals = struct.unpack("<%df" % n, body[:4 * n])
        return [_to_db(v) if as_linear else v for v in vals]
    n = min(n, len(body) // 2)
    return [max(NEG_INF, v / 256.0) for v in struct.unpack("<%dh" % n, body[:2 * n])]


class MeterStream:
    """미터 묶음을 콘솔에서 받아 최신 값을 보관합니다. 콘솔은 10초 동안만 보내 주므로 5초마다 다시 신청하고,
    읽는 사람이 15초 동안 없으면 스스로 멈춥니다. 일반 조회와 겹치지 않게 별도 소켓을 씁니다."""
    RENEW = 5.0
    IDLE = 15.0

    def __init__(self, host, port=OSC_PORT):
        self.host, self.port = host, port
        self.latest = {}                  # 주소 → (시각, [dB...])
        self.paths = set()
        self._sock = None
        self._thread = None
        self._lock = threading.Lock()
        self._last_read = 0.0

    def _ensure(self, path):
        with self._lock:
            self._last_read = time.time()
            if path not in self.paths:
                self.paths.add(path)
                self._send(path)
            if self._thread is None or not self._thread.is_alive():
                self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._sock.bind(("", 0))
                self._sock.settimeout(0.3)
                for pth in self.paths:
                    self._send(pth)
                self._thread = threading.Thread(target=self._run, daemon=True)
                self._thread.start()

    def _send(self, path):
        if self._sock is not None:
            try:
                self._sock.sendto(encode("/meters", [path]), (self.host, self.port))
            except OSError:
                pass

    def _run(self):
        renewed = time.time()
        sock = self._sock
        while time.time() - self._last_read < self.IDLE:
            if time.time() - renewed > self.RENEW:
                for pth in list(self.paths):
                    self._send(pth)
                renewed = time.time()
            try:
                data, sender = sock.recvfrom(8192)
            except (socket.timeout, ConnectionResetError):
                continue
            except OSError:
                break
            if not safety.from_console(sender, self.host):
                continue
            try:
                addr, args = decode(data)
            except Exception:
                continue
            blob = next((a for a in args if isinstance(a, (bytes, bytearray))), None)
            if blob is not None and addr in self.paths:
                self.latest[addr] = (time.time(), parse_meter_blob(bytes(blob)))
        try:
            sock.close()
        except OSError:
            pass
        with self._lock:
            self.paths.clear()

    def read(self, path, wait=1.2):
        """가장 최근 값. 아직 없으면 잠깐 기다립니다. (시각, [dB...])"""
        self._ensure(path)
        deadline = time.time() + wait
        while time.time() < deadline:
            v = self.latest.get(path)
            if v and time.time() - v[0] < 2.0:
                return v
            time.sleep(0.03)
        raise TimeoutError("X32 미터 응답 없음. 콘솔 IP와 네트워크 연결을 확인하세요.")


# ---------------------------------------------------------------- 하울링 감지
def find_feedback(frames, hz, min_prom=8.0, floor=-55.0):
    """RTA 여러 장(dB 목록들) → 하울링 의심 주파수.
    한 대역이 (1) 계속 이웃보다 min_prom dB 이상 솟아 있고 (2) 충분히 크며 (3) 점점 커지면 더 의심합니다.
    [{hz, prom, level, rising}] 를 솟은 정도 순으로."""
    if not frames:
        return []
    n = len(frames[0])
    k = len(frames)
    mean = [sum(f[i] for f in frames) / k for i in range(n)]
    out = []
    for i in range(n):
        near = [mean[j] for j in range(max(0, i - 6), min(n, i + 7)) if abs(j - i) >= 3]
        if len(near) < 3:
            continue
        base = sum(near) / len(near)
        prom_each = []
        for f in frames:
            nb = [f[j] for j in range(max(0, i - 6), min(n, i + 7)) if abs(j - i) >= 3]
            prom_each.append(f[i] - sum(nb) / len(nb))
        prom = min(prom_each)
        if prom < min_prom or mean[i] < floor or mean[i] < mean[max(0, i - 1)] or mean[i] < mean[min(n - 1, i + 1)]:
            continue
        third = max(1, k // 3)
        rising = (sum(f[i] for f in frames[-third:]) / third) - (sum(f[i] for f in frames[:third]) / third) >= 1.0
        out.append({"hz": hz[i], "prom": round(prom, 1), "level": round(mean[i], 1), "rising": rising})
    out.sort(key=lambda c: -c["prom"])
    return out[:4]


# ---------------------------------------------------------------- 콘솔 찾기
def discover(timeout: float = 1.5):
    """같은 네트워크의 X32/M32 찾기 (/xinfo 방송). [{ip, name, model, serial, firmware, family}]"""
    found = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.3)
    try:
        s.bind(("", 0))
        for target in ("255.255.255.255", "127.0.0.1"):
            try:
                s.sendto(encode("/xinfo"), (target, OSC_PORT))
            except OSError:
                pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, addr = s.recvfrom(1024)
            except (socket.timeout, ConnectionResetError):
                continue
            try:
                a, args = decode(data)
            except Exception:
                continue
            if a != "/xinfo":
                continue
            args = [str(x) for x in args] + ["", "", "", ""]
            ip = args[0] if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", args[0]) else addr[0]
            found[ip] = {"ip": ip, "name": args[1], "model": args[2], "serial": "", "firmware": args[3], "family": FAMILY}
    finally:
        s.close()
    return list(found.values())


def probe(ip, timeout=0.8):
    """그 IP 가 X32/M32 인지 확인 (/xinfo 응답). 맞으면 정보, 아니면 None."""
    c = X32Client(ip, timeout=timeout)
    try:
        args = c.raw_get("/xinfo")
        args = [str(x) for x in args] + ["", "", "", ""]
        return {"ip": ip, "name": args[1], "model": args[2], "serial": "", "firmware": args[3], "family": FAMILY}
    except TimeoutError:
        return None
    finally:
        c.close()
