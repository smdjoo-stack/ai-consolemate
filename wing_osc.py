"""Behringer WING 과 OSC(UDP)로 통신하는 최소 클라이언트.

- WING 은 UDP 2223 포트에서 OSC 명령을 받습니다.
- 주소 뒤에 값을 붙이면 '설정', 값 없이 보내면 '조회'입니다.
- 외부 라이브러리 없이 파이썬 표준 라이브러리만 사용합니다.
"""

import math
import socket
import struct
import threading
import time

import safety

OSC_PORT = 2223
DISCOVERY_PORT = 2222


# ---------------------------------------------------------------- OSC 인코딩
def _osc_str(s: str) -> bytes:
    b = s.encode("utf-8") + b"\x00"
    return b + b"\x00" * ((-len(b)) % 4)


def encode(address: str, args=()) -> bytes:
    tags = ","
    data = b""
    for a in args:
        if isinstance(a, bool):
            a = int(a)
        if isinstance(a, int):
            tags += "i"
            data += struct.pack(">i", a)
        elif isinstance(a, float):
            if not math.isfinite(a):
                raise ValueError("NaN·무한대는 콘솔로 보낼 수 없습니다.")      # 전송 경계의 마지막 방어선
            tags += "f"
            data += struct.pack(">f", a)
        elif isinstance(a, str):
            tags += "s"
            data += _osc_str(a)
        elif isinstance(a, (bytes, bytearray)):
            tags += "b"
            data += struct.pack(">i", len(a)) + bytes(a) + b"\x00" * ((-len(a)) % 4)
        else:
            raise TypeError(f"지원하지 않는 OSC 값: {a!r}")
    return _osc_str(address) + _osc_str(tags) + data


def _read_str(buf: bytes, i: int):
    end = buf.index(b"\x00", i)
    s = buf[i:end].decode("utf-8", "replace")
    return s, (end + 4) & ~3


def decode(buf: bytes):
    """(주소, [값...]) 을 돌려줍니다."""
    address, i = _read_str(buf, 0)
    args = []
    if i >= len(buf) or buf[i] != ord(","):
        return address, args
    tags, i = _read_str(buf, i)
    for t in tags[1:]:
        if t == "i":
            args.append(struct.unpack(">i", buf[i:i + 4])[0])
            i += 4
        elif t == "f":
            args.append(struct.unpack(">f", buf[i:i + 4])[0])
            i += 4
        elif t == "s":
            s, i = _read_str(buf, i)
            args.append(s)
        elif t == "b":
            n = struct.unpack(">i", buf[i:i + 4])[0]
            args.append(bytes(buf[i + 4:i + 4 + n]))
            i += 4 + ((n + 3) & ~3)
        else:
            break
    return address, args


def _num_ok(a):
    return isinstance(a, (int, float)) and not isinstance(a, bool) and math.isfinite(a)


_SWITCH_FORMS = {("0", 0), ("1", 1), ("OFF", 0), ("ON", 1)}      # 두 칸짜리 스위치 답으로 인정하는 꼴(이름표, 정수 값)


def number_of(args):
    """응답에서 '실제 값'을 꺼냅니다. 전송 경계에서 답의 모양을 따져 읽는다.
     · 첫 칸이 글자(이름표 — 숫자처럼 생긴 표시 글자 '10.0' 도 이름표다)이면 [이름표, 정규화, 실제] 세 칸이어야 하고 마지막 칸이 유한한 숫자여야 한다.
       실제 값 칸이 없는 두 칸 [이름표, 실수]·마지막이 NaN·무한대·숫자 아님은 None(= 확인 불가) — 정규화 값을 dB 처럼 읽지 않는다.
       예외: 정수 스위치 답 [이름표, 정수] 중 ('0',0)·('1',1)·('OFF',0)·('ON',1) 만 그 정수 값으로 읽는다(그 밖의 두 칸은 모호하므로 None).
     · 첫 칸이 숫자인 답([값] 또는 [값, …]) — 마지막 칸이 숫자여야 한다. 뒤에 숫자 아닌 칸이 붙으면 None."""
    args = list(args or [])
    if not args:
        return None
    def as_num(a):
        if isinstance(a, str):
            try:
                a = float(a)
            except ValueError:
                return None
        return a if _num_ok(a) else None
    first = args[0]
    if isinstance(first, str) and len(args) >= 2:
        if len(args) == 2:
            v = args[1]
            if isinstance(v, int) and not isinstance(v, bool) and (first.strip().upper(), v) in _SWITCH_FORMS:
                return v
            return None
        return as_num(args[-1])
    return as_num(args[-1])


def text_of(args):
    for a in args:
        if isinstance(a, str):
            return a
    return "" if not args else str(args[0])


# ---------------------------------------------------------------- 콘솔 찾기
def discover(timeout: float = 1.5):
    """같은 네트워크의 WING 콘솔을 찾습니다. [{ip, name, model, serial, firmware}] 를 돌려줍니다."""
    found = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.3)
    try:
        s.bind(("", 0))
        for target in ("255.255.255.255", "127.0.0.1"):
            try:
                s.sendto(b"WING?", (target, DISCOVERY_PORT))
            except OSError:
                pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, addr = s.recvfrom(1024)
            except (socket.timeout, ConnectionResetError):
                # Windows: 응답 없는 주소로 보낸 뒤 ConnectionResetError 가 날 수 있음
                continue
            text = data.decode("utf-8", "replace").strip("\x00 \r\n")
            if not text.startswith("WING"):
                continue
            parts = text.split(",")
            info = {
                "ip": parts[1] if len(parts) > 1 and parts[1] else addr[0],
                "name": parts[2] if len(parts) > 2 else "",
                "model": parts[3] if len(parts) > 3 else "",
                "serial": parts[4] if len(parts) > 4 else "",
                "firmware": parts[5] if len(parts) > 5 else "",
            }
            found[info["ip"]] = info
    finally:
        s.close()
    return list(found.values())


# ---------------------------------------------------------------- 미터 · RTA (WING 고유 방식)
# WING 의 미터는 OSC 가 아니라 TCP 2222(제어) + UDP(미터 값) 입니다.
# 근거: Patrick-Gilles Maillot, "WING Remote Protocols" V3.1.0, 'Channel 3: Metering' (Table 4, 5).
#  - 요청: DF D3 (3번 채널) + D3 <UDP 포트 2바이트> 로 받을 포트를 알리고,
#          D4 <보고서 번호 4바이트> DC <종류 토큰, 번호(0부터)...> DE 로 묶음을 요청. 5초 안에 D4 <번호> 만 다시 보내면 연장.
#  - 응답(UDP): <보고서 번호 4바이트> + 2바이트(부호 있음, 빅엔디언) 값들. 값/256 = dB.
#  - 채널·AUX·버스·메인·매트릭스 한 개당 8개 값: 입력 L·R, 출력 L·R, 게이트 키·게인, 다이내믹스 키·게인. (출력 L·R = 3·4번째)
#  - RTA: 값 120개(1/12 옥타브 간격 추정).
NATIVE_PORT = 2222
T_CHANNEL, T_BUS, T_MAIN, T_RTA = 0xA0, 0xA2, 0xA3, 0xAA
METER_KEEPALIVE = 3.0         # 콘솔은 5초 동안 연장이 없으면 멈춤
DATA_KEEPALIVE = 7.0          # TCP 는 10초 동안 신호가 없으면 끊음 (libwing 기준)
METER_REQUESTS = {            # 보고서 번호 → (이름, 종류 토큰, 개수)  개수 None = 번호 없는 단일 항목
    1: ("ch", T_CHANNEL, 40), 2: ("bus", T_BUS, 16), 3: ("main", T_MAIN, 4), 4: ("rta", T_RTA, None),
}


def build_port_token(udp_port):
    return b"\xDF\xD3" + b"\xD3" + struct.pack(">H", udp_port)


def build_meter_request(req_id, kind, count):
    idx = bytes(range(count)) if count else b""
    return b"\xDF\xD3" + b"\xD4" + struct.pack(">I", req_id) + b"\xDC" + bytes([kind]) + idx + b"\xDE"


def build_meter_renew(req_id):
    return b"\xDF\xD3" + b"\xD4" + struct.pack(">I", req_id)


def parse_meter_packet(pkt):
    """UDP 패킷 → (보고서 번호, [dB...])."""
    if len(pkt) < 6:
        return None, []
    rid = struct.unpack(">I", pkt[:4])[0]
    n = (len(pkt) - 4) // 2
    vals = struct.unpack(">%dh" % n, pkt[4:4 + 2 * n])
    return rid, [max(-144.0, v / 256.0) for v in vals]


def entry_levels(vals, count):
    """묶음 값 → 항목별 레벨. 항목당 값은 8개(출력 L·R 이 3·4번째)이며, 개수가 다르면 (전체 ÷ 항목 수)로 나눕니다."""
    if not count or not vals:
        return []
    blk = max(1, len(vals) // count)
    out = []
    for i in range(count):
        part = vals[i * blk:(i + 1) * blk]
        if not part:
            out.append(-144.0)
        elif blk >= 4:
            out.append(max(part[2:4]))
        else:
            out.append(max(part))
    return out


class WingMeterStream:
    """WING 미터를 받아 최신 값을 보관합니다. 읽는 사람이 15초 동안 없으면 스스로 멈춥니다."""
    IDLE = 15.0

    def __init__(self, host, port=NATIVE_PORT):
        self.host, self.port = host, port
        self.latest = {}              # 이름 → (시각, [dB...])
        self._tcp = None
        self._thread = None
        self._lock = threading.Lock()
        self._last_read = 0.0
        self._halt = False            # stop() 이 켜는 정지 신호(읽기 스레드가 0.3초 안에 보고 연결을 닫음)

    @staticmethod
    def _close_all(conns):
        """열려 있는 연결·수신 포트를 모두 닫는다(닫다가 나는 오류는 무시)."""
        for _, tcp, udp in conns:
            for sk in (tcp, udp):
                try:
                    if sk is not None:
                        sk.close()
                except OSError:
                    pass

    def _start(self):
        # 실제 WING 은 한 TCP 연결에 미터 요청을 하나만 유지한다 — 여러 개를 잇달아 보내면 마지막 것만 남는다(2026-12-18 실물 점검).
        # 그래서 요청마다 TCP 연결 + UDP 수신 포트를 따로 연다. 도중에 하나라도 실패하면 이미 연 것을 전부 닫는다(누수 방지).
        conns = []
        try:
            for rid, (_, kind, count) in METER_REQUESTS.items():
                tcp = socket.create_connection((self.host, self.port), timeout=2.0)
                udp = None
                conns.append((rid, tcp, None))          # 아래에서 오류가 나도 닫히도록 연결을 만들자마자 목록에 넣는다
                tcp.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                tcp.sendall(b"\xDF\xD1")
                for _ in range(20):           # 포트 번호 바이트에 0xDF(이스케이프)가 끼면 구분이 깨지므로 피함
                    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    conns[-1] = (rid, tcp, udp)
                    udp.bind(("", 0))
                    pt = udp.getsockname()[1]
                    if pt >> 8 != 0xDF and pt & 0xFF != 0xDF:
                        break
                    udp.close()
                    udp = None
                    conns[-1] = (rid, tcp, None)
                if udp is None:
                    raise OSError("미터 수신 포트를 정하지 못했습니다")
                udp.settimeout(0.3)
                tcp.sendall(build_port_token(udp.getsockname()[1]))
                tcp.sendall(build_meter_request(rid, kind, count))
        except OSError:
            self._close_all(conns)
            raise
        self._halt = False
        self._tcp = conns
        try:
            th = threading.Thread(target=self._run, args=(conns,), daemon=True)
            th.start()
        except Exception as e:          # 읽기 스레드를 못 띄우면 받는 쪽이 없다 — 열어 둔 연결을 모두 닫고 '시작됨' 표시를 지운다(round-9 C5)
            self._close_all(conns)
            self._tcp = None
            self._thread = None
            self.latest.clear()
            raise OSError(f"미터 읽기 스레드를 시작하지 못했습니다: {e}")
        self._thread = th

    def _run(self, conns):
        import select
        t_meter = t_data = time.time()
        udps = {udp: rid for rid, _, udp in conns}
        tcps = [tcp for _, tcp, _ in conns]
        try:
            while time.time() - self._last_read < self.IDLE and not self._halt:
                now = time.time()
                if now - t_meter > METER_KEEPALIVE:
                    for rid, tcp, _ in conns:
                        tcp.sendall(build_meter_renew(rid))
                    t_meter = now
                if now - t_data > DATA_KEEPALIVE:
                    for tcp in tcps:
                        tcp.sendall(b"\xDF\xD1")
                    t_data = now
                r, _, _ = select.select(list(udps) + tcps, [], [], 0.3)
                closed = False
                for tcp in tcps:
                    if tcp in r and not tcp.recv(65536):          # 콘솔이 한 연결이라도 끊음 → 전체를 닫고 다음 읽기에서 다시 연다
                        closed = True
                if closed:
                    break
                for udp in udps:
                    if udp not in r:
                        continue
                    try:
                        pkt, sender = udp.recvfrom(8192)
                    except (socket.timeout, ConnectionResetError):
                        continue
                    if not safety.from_console(sender, self.host):
                        continue
                    rid, vals = parse_meter_packet(pkt)
                    spec = METER_REQUESTS.get(rid)
                    if spec:
                        name, _, count = spec
                        self.latest[name] = (time.time(), vals if count is None else entry_levels(vals, count))
        except OSError:
            pass
        finally:
            self._close_all(conns)
            with self._lock:
                if self._tcp is conns:          # 그 사이 새로 시작된 연결의 상태를 지우지 않는다
                    self._tcp = None
                    self.latest.clear()

    def read(self, names, wait=1.5):
        """{이름: (시각, [dB...])} — 요청한 이름이 모두 올 때까지 잠깐 기다림."""
        with self._lock:
            self._last_read = time.time()
            if self._tcp is None:
                try:
                    self._start()
                except OSError as e:
                    raise TimeoutError(f"WING 미터 연결 실패 ({self.host}:{self.port}). 콘솔 IP와 네트워크 연결을 확인하세요. ({e})")
        deadline = time.time() + wait
        while time.time() < deadline:
            got = {n: self.latest.get(n) for n in names}
            if all(v and time.time() - v[0] < 2.0 for v in got.values()):
                return got
            time.sleep(0.03)
        raise TimeoutError("WING 미터 응답 없음. 콘솔 연결을 확인하세요.")

    def stop(self):
        with self._lock:          # 시작(read→_start)과 같은 자물쇠로 순서를 정한다 — 시작 도중에 정지가 끼어 새 스레드가 15초 더 도는 경합 방지(round-9 C5)
            self._halt = True          # 읽기 스레드를 멈추고(다음 읽기에서 다시 시작 가능) 연결·포트를 닫게 한다
            t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(1.0)          # 자물쇠 밖에서 기다린다(읽기 스레드가 끝날 때 같은 자물쇠를 잡는다)


# ---------------------------------------------------------------- 클라이언트
class WingClient:
    def __init__(self, host: str, port: int = OSC_PORT, timeout: float = 1.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self._tl = threading.local()      # 스레드별 임시 짧은 대기 시간(set_quick) — 다른 스레드의 요청 대기 시간을 바꾸지 않음
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("", 0))
        self._lock = threading.Lock()
        self._meters = WingMeterStream(host)

    def _meter_stream(self):
        """콘솔 IP가 바뀌어(self.host 갱신) 연결을 옮겼으면 미터도 새 주소로 다시 엶.
        (예전에는 처음 주소에 남아 '미터 연결 실패 (옛 IP)'가 났음 — 2026-12-19)"""
        if self._meters.host != self.host:
            self._meters.stop()
            self._meters = WingMeterStream(self.host)
        return self._meters

    def meters(self):
        """{'ch': (시각, [40개 dB]), 'bus': (...16), 'main': (...4)}"""
        return self._meter_stream().read(("ch", "bus", "main"))

    def rta(self):
        return self._meter_stream().read(("rta",))["rta"]

    def _drain(self):
        self._sock.setblocking(False)
        try:
            while True:
                self._sock.recvfrom(4096)
        except OSError:  # BlockingIOError, ConnectionResetError 포함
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

    def get(self, address: str):
        """값 조회. 응답 값 리스트를 돌려주고, 응답이 없으면 TimeoutError."""
        with self._lock:
            self._drain()
            self._sock.sendto(encode(address), (self.host, self.port))
            deadline = time.time() + self._wait()
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise TimeoutError(
                        f"WING 응답 없음 ({self.host}:{self.port} {address}). "
                        "콘솔 IP, 네트워크 연결, 콘솔의 OSC 원격 설정을 확인하세요."
                    )
                self._sock.settimeout(remaining)
                try:
                    data, sender = self._sock.recvfrom(4096)
                except (socket.timeout, ConnectionResetError):
                    continue
                if not safety.from_console(sender, self.host):
                    continue                  # 콘솔이 아닌 기기가 보낸 응답은 무시(가짜 응답으로 값이 바뀐 것처럼 보이게 하는 것 방지)
                try:
                    addr, args = decode(data)
                except Exception:
                    continue
                if addr == address:
                    return args

    def send(self, address: str, value):
        """값만 보내고 응답을 기다리지 않음 (페이더를 부드럽게 움직일 때 사용)."""
        safety.check_addr(address)
        packet = encode(address, [value])      # 전송 전에 NaN·무한대를 거른다(encode 가 ValueError)
        with self._lock:
            self._sock.sendto(packet, (self.host, self.port))

    def set(self, address: str, value):
        """값 설정 후 다시 조회해서 실제로 바뀐 값을 돌려줍니다."""
        safety.check_addr(address)
        packet = encode(address, [value])
        with self._lock:
            self._sock.sendto(packet, (self.host, self.port))
        time.sleep(0.02)
        return self.get(address)

    def close(self):
        self._meters.stop()
        self._sock.close()
