"""콘솔로 가는 값의 '하나뿐인 검증 경계'.

콘솔을 움직이는 모든 길(화면 버튼·AI 도구·예배 순서 적용·백업 가져오기)이 같은 규칙을 쓰도록 모아 둡니다.
 - 숫자는 유한해야 합니다(NaN·무한대 거부). 거부하지 않고 clamp 하면 NaN 이 최대값(+10 dB)이 됩니다.
 - 레벨은 -144 ~ +10 dB 안으로 자릅니다.
 - 한 번에 MAX_RAISE_DB 넘게 올리는 변경은 확인이 필요합니다(현재 값을 읽지 못해도 마찬가지).
 - 예배 순서(씬)에 담긴 OSC 주소는 허용 목록(채널·버스의 뮤트·페이더·센드)에 있는 것만 통과합니다.
"""

import json
import math
import os
import re
import threading
import time
from pathlib import Path

MAX_RAISE_DB = 10.0        # 한 번에 이보다 크게 올리려면 사용자 확인 필요
SILENCE_DB = -143.9        # 이하는 '완전히 꺼짐(-∞)'으로 봄
SILENCE_BASE_DB = -40.0    # -∞ 에서 올릴 때 기준: 이 값 + MAX_RAISE_DB(= -30 dB) 까지는 확인 없이 허용 (꺼진 채널 살리기). 오너 결정 2026-12-18(DECISIONS.md): 입력 채널·모니터 버스 등 소리가 곧바로 나가는 자리는 -30 dB 까지만(전엔 -10 dB). 모든 레벨 경로가 이 한 함수를 지난다
LEVEL_MIN, LEVEL_MAX = -144.0, 10.0
RAW_ABS_MAX = 1e6          # 이름만 검증하는 원시 값(이펙트·컴프 세부값)의 상식 한계 — 기종별 정확한 범위는 알 수 없음

DEFAULT_LIMITS = {"ch": 40, "bus": 16, "main": 4}    # 콘솔 종류를 모를 때(백업 가져오기) 가장 큰 값


def finite(v, what="값"):
    """유한한 실수로 바꿔 돌려줍니다. 숫자가 아니거나 NaN·무한대면 ValueError."""
    if isinstance(v, bool) or v is None:
        raise ValueError(f"{what}이(가) 숫자가 아닙니다.")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what}이(가) 숫자가 아닙니다.")
    if not math.isfinite(x):
        raise ValueError(f"{what}이(가) 유한한 숫자가 아닙니다(NaN·무한대는 쓸 수 없어요).")
    return x


def clamp(v, lo, hi, what="값"):
    return max(lo, min(hi, finite(v, what)))


def level_db(v, what="레벨"):
    return clamp(v, LEVEL_MIN, LEVEL_MAX, what)


def raw_value(v, what="값"):
    """이름만 검증하던 원시 값: 유한 + 상식 한계 안."""
    x = finite(v, what)
    if abs(x) > RAW_ABS_MAX:
        raise ValueError(f"{what}이(가) 너무 큽니다.")
    return x


def raise_needs_confirm(cur, target):
    """현재 값 cur 에서 target 으로 올리는 것이 확인이 필요한 크기인가.
    -∞(꺼짐)은 SILENCE_BASE_DB 에서 시작한 것으로 봄 — 그래서 꺼진 채널은 -30 dB 까지만 확인 없이 열립니다(-29 dB 부터 확인).
    현재 값을 읽지 못했으면(None) 얼마나 올리는 건지 알 수 없으니, 끄는 값(-∞)으로 보내는 것 말고는 모두 확인이 필요합니다."""
    if cur is None:
        return target > SILENCE_DB
    base = SILENCE_BASE_DB if cur <= SILENCE_DB else cur
    return target - base > MAX_RAISE_DB


# ---------------------------------------------------------------- OSC 주소·씬 검증
_ADDR_OK = re.compile(r"^/[A-Za-z0-9_$./*:\-]{1,119}$")


def check_addr(addr):
    """콘솔로 보내는 주소의 글자 검사(제어문자·공백·'..' 금지). 정책이 아니라 최소한의 위생입니다."""
    if not isinstance(addr, str) or not _ADDR_OK.fullmatch(addr) or ".." in addr:
        raise ValueError(f"허용되지 않는 콘솔 주소: {str(addr)[:40]!r}")
    return addr


# ---------------------------------------------------------------- 주소 정규화(주소를 비교·저장·묶는 모든 곳이 쓰는 하나뿐인 함수)
_FIXED_ROOTS = ("ch", "aux", "auxin", "bus", "main", "mtx", "dca")
_ALIASES = [      # (X32 원래 철자, WING 철자 — 같은 물리 주소를 가리킴, 값이 뒤집히는가)
    (re.compile(r"^/auxin/(\d+)(/.*)?$"), lambda m: f"/aux/{m[1]}{m[2] or ''}", False),
    (re.compile(r"^/(ch|aux)/(\d+)/mix/(\d+)/on$"), lambda m: f"/{m[1]}/{m[2]}/send/{m[3]}/on", False),
    (re.compile(r"^/(ch|aux)/(\d+)/mix/(\d+)/level$"), lambda m: f"/{m[1]}/{m[2]}/send/{m[3]}/lvl", False),
    (re.compile(r"^/(ch|aux)/(\d+)/mix/fader$"), lambda m: f"/{m[1]}/{m[2]}/fdr", False),
    (re.compile(r"^/(ch|aux)/(\d+)/mix/on$"), lambda m: f"/{m[1]}/{m[2]}/mute", True),        # X32 의 mix/on 은 '켜짐' — 뮤트와 값이 반대
    (re.compile(r"^/(ch|aux)/(\d+)/mix/st$"), lambda m: f"/{m[1]}/{m[2]}/main/1/on", False),
    (re.compile(r"^/(ch|aux)/(\d+)/mix/mono$"), lambda m: f"/{m[1]}/{m[2]}/main/2/on", False),
    (re.compile(r"^/(ch|aux)/(\d+)/mix/mlevel$"), lambda m: f"/{m[1]}/{m[2]}/main/2/lvl", False),
    (re.compile(r"^/(bus|mtx)/(\d+)/mix/fader$"), lambda m: f"/{m[1]}/{m[2]}/fdr", False),
    (re.compile(r"^/(bus|mtx)/(\d+)/mix/on$"), lambda m: f"/{m[1]}/{m[2]}/mute", True),
    (re.compile(r"^/bus/(\d+)/mix/(\d+)/on$"), lambda m: f"/bus/{m[1]}/send/MX{m[2]}/on", False),        # X32: 버스 → 매트릭스 센드(번호가 매트릭스)
    (re.compile(r"^/bus/(\d+)/mix/(\d+)/level$"), lambda m: f"/bus/{m[1]}/send/MX{m[2]}/lvl", False),
    (re.compile(r"^/main/(st|m)/mix/(\d+)/on$"), lambda m: f"/main/{1 if m[1] == 'st' else 2}/send/MX{m[2]}/on", False),
    (re.compile(r"^/main/(st|m)/mix/(\d+)/level$"), lambda m: f"/main/{1 if m[1] == 'st' else 2}/send/MX{m[2]}/lvl", False),
    (re.compile(r"^/main/st/mix/fader$"), lambda m: "/main/1/fdr", False),
    (re.compile(r"^/main/m/mix/fader$"), lambda m: "/main/2/fdr", False),
    (re.compile(r"^/main/st/mix/on$"), lambda m: "/main/1/mute", True),
    (re.compile(r"^/main/m/mix/on$"), lambda m: "/main/2/mute", True),
]


def _canon(addr):
    s = re.sub(r"/{2,}", "/", str(addr).strip()).rstrip("/") or "/"
    parts = s.split("/")
    fixed = len(parts) > 1 and parts[1].lower() in _FIXED_ROOTS
    out = []
    for p in parts:
        if p.isdigit():
            p = str(int(p))                 # 앞의 0 제거: '01' → '1'
        elif fixed:
            p = p.lower()
            if re.fullmatch(r"mx\d+", p):
                p = "MX" + str(int(p[2:]))   # 매트릭스 센드는 MX1 꼴로 통일
        out.append(p)
    s = "/".join(out)
    inv = False
    for _ in range(3):                      # auxin → aux 처럼 철자 바꿈이 겹칠 수 있어 더 안 바뀔 때까지
        for rx, fn, flip in _ALIASES:
            m = rx.match(s)
            if m:
                s, inv = fn(m), inv != flip
                break
        else:
            break
    return s, inv


def canon_addr(addr):
    """콘솔 주소의 표준 철자: 연속·끝 슬래시 정리, 번호의 앞자리 0 제거, 채널·버스·메인·매트릭스·DCA·AUX 철자 소문자 통일,
    X32 원래 철자(/ch/01/mix/02/on·mix/fader·mix/st …)를 WING 철자로. 주소를 비교하거나 계획·되돌리기·확인 토큰·의존 표에 담는 곳은 전부 이것을 쓴다."""
    return _canon(addr)[0]


def native_valued(addr):
    """X32 원래 철자 중 값이 '정규화 0~1'로 오는 것(mix/fader·mix/level·mix/mlevel). 씬의 값은 dB 라서 단위를 알 수 없는 이런 철자는 받지 않는다."""
    s, _ = _canon(addr)
    if not s.endswith(("/fdr", "/lvl")):
        return False
    raw = re.sub(r"/{2,}", "/", str(addr).strip()).rstrip("/").lower()
    return bool(re.search(r"/mix/(\d+/)?(fader|level|mlevel)$", raw))


def addr_inverted(addr):
    """X32 의 mix/on 처럼 표준 철자와 값이 반대인 철자인가(표준 철자는 뮤트)."""
    return _canon(addr)[1]


_SCENE_ADDRS = [
    (re.compile(r"^/ch/(\d{1,2})/(mute|fdr)$"), "ch", None),
    (re.compile(r"^/ch/(\d{1,2})/send/(\d{1,2})/(on|lvl)$"), "ch", "bus"),
    (re.compile(r"^/ch/(\d{1,2})/main/(\d{1,2})/(on|lvl)$"), "ch", "main"),
    (re.compile(r"^/bus/(\d{1,2})/(fdr|mute)$"), "bus", None),
]


def clean_scene_values(values, limits=None):
    """씬의 {주소: 값} 을 검사해 정리본을 돌려줍니다. 허용 밖 주소·범위 밖 번호·NaN 은 ValueError.
    메인 뮤트·팬텀(+48V)·게인 같은 것은 씬에 담을 수 없으므로 주소 단계에서 거부됩니다."""
    lim = limits or DEFAULT_LIMITS
    if not isinstance(values, dict):
        raise ValueError("씬 값이 목록 꼴이 아닙니다.")
    if len(values) > 5000:
        raise ValueError("씬 항목이 너무 많습니다.")
    out = {}
    for addr0, v in values.items():
        if addr_inverted(addr0):
            raise ValueError(f"씬에 담을 수 없는 주소입니다(값이 반대인 철자): {str(addr0)[:60]}")
        if native_valued(addr0):      # X32 원래 철자의 레벨은 0~1 정규화 값 — 씬은 dB 라서 단위를 모르는 채 받으면 뜻이 바뀐다(0.25 가 -30 dB 인데 +0.25 dB 가 됨)
            raise ValueError(f"씬에 담을 수 없는 주소입니다(X32 원래 철자의 레벨은 단위가 달라 dB 철자 /ch/N/fdr 등으로 써야 함): {str(addr0)[:60]}")
        addr = canon_addr(addr0)             # 같은 물리 주소의 다른 철자('/ch/01/send/02/on' 등)는 표준 철자 하나로
        for rx, k1, k2 in _SCENE_ADDRS:
            m = rx.match(str(addr))
            if not m:
                continue
            g = m.groups()
            if not 1 <= int(g[0]) <= lim[k1]:
                raise ValueError(f"씬 주소의 번호가 범위 밖입니다: {addr}")
            if k2 and not 1 <= int(g[1]) <= (lim[k2] if k2 != "main" else lim["main"]):
                raise ValueError(f"씬 주소의 번호가 범위 밖입니다: {addr}")
            if k2 == "main" and int(g[1]) == 1:
                raise ValueError(f"MAIN 1 은 씬에 담을 수 없습니다: {addr}")
            last = g[-1]
            if last in ("mute", "on"):
                x = finite(v, addr)
                if x not in (0.0, 1.0):
                    raise ValueError(f"뮤트·켜짐 값은 0 또는 1 이어야 합니다: {addr}")
                x = int(x)
            else:
                x = finite(v, addr)
                if not LEVEL_MIN <= x <= LEVEL_MAX:      # 씬 값은 자르지 않고 거부(범위 밖 값이 +10 dB 로 둔갑하지 않게)
                    raise ValueError(f"레벨이 범위(-144~+10 dB) 밖입니다: {addr}")
            if addr in out and out[addr] != x:
                raise ValueError(f"같은 주소가 다른 철자로 서로 다른 값을 담고 있습니다: {addr}")
            out[addr] = x
            break
        else:
            raise ValueError(f"씬에 담을 수 없는 주소입니다: {str(addr)[:60]}")
    return out


_ID_OK = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_COLOR_OK = re.compile(r"^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$")
_SCOPE_KEYS = ("mute", "fader", "sends", "mains", "buses")


def clean_scene(s, limits=None):
    """가져온 씬 한 개를 검사·정리합니다(HTML 속성에 들어가는 id·color 는 허용 글자만)."""
    if not isinstance(s, dict):
        raise ValueError("씬이 객체가 아닙니다.")
    sid = s.get("id")
    if not isinstance(sid, str) or not _ID_OK.match(sid):
        raise ValueError("씬 id 가 올바르지 않습니다(영문·숫자·_- 만, 40자 이하).")
    name = s.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("씬 이름이 없습니다.")
    color = s.get("color")
    if color is not None and not (isinstance(color, str) and _COLOR_OK.match(color)):
        raise ValueError("씬 색 값이 올바르지 않습니다(#RRGGBB 만).")
    scope = s.get("scope", {})
    if not isinstance(scope, dict):
        raise ValueError("씬 scope 가 올바르지 않습니다.")
    out = {"id": sid, "name": name.strip()[:30],
           "values": clean_scene_values(s.get("values", {}), limits),
           "scope": {k: bool(scope.get(k)) for k in _SCOPE_KEYS if k in scope}}
    if color is not None:
        out["color"] = color
    for k in ("created", "updated"):
        if isinstance(s.get(k), str):
            out[k] = s[k][:20]
    if isinstance(s.get("lineup"), str):
        out["lineup"] = s["lineup"].strip()[:12]
    return out


IMPORT_MAX_SCENES = 2000     # 가져오기(/api/restore)에서만 쓰는 남용 방지 상한 — 이 프로그램이 내보낸 백업(씬 수백 개)은 다시 가져올 수 있어야 한다. 내 컴퓨터의 파일을 읽을 때는 적용하지 않음


def clean_scenes(lst, limits=None, skip_bad=False, max_items=IMPORT_MAX_SCENES):
    """씬 목록 검사. skip_bad=False(가져오기): 하나라도 나쁘면 ValueError 로 통째로 거부.
    skip_bad=True(내 컴퓨터의 scenes.json 읽기): 나쁜 항목만 빼고 나머지는 살린다(저장해 둔 씬이 한 개 때문에 다 사라지지 않게).
    max_items=None 이면 개수 상한 없음(파일 읽기용: 상한 때문에 읽기가 실패하면 다음 저장이 파일을 덮어써 전부 잃는다)."""
    if not isinstance(lst, list):
        raise ValueError("씬 목록이 아닙니다.")
    if max_items is not None and len(lst) > max_items:
        raise ValueError("씬이 너무 많습니다.")
    seen, out = set(), []
    for s in lst:
        try:
            c = clean_scene(s, limits)
            if c["id"] in seen:
                raise ValueError("씬 id 가 겹칩니다: " + c["id"])
        except ValueError:
            if skip_bad:
                continue
            raise
        seen.add(c["id"]); out.append(c)
    return out


def clean_tone_values(values):
    """가져온 톤 프리셋 값: 숫자는 유한해야 하고, 글자 값(_로 시작하는 기종 표시)은 짧은 문자열만."""
    out = {}
    for k, v in values.items():
        if not isinstance(k, str) or len(k) > 20:
            continue
        if k.startswith("_"):
            if isinstance(v, str):
                out[k] = v[:20]
            continue
        try:
            out[k] = finite(v, k)
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------- 인터넷 주소 검사 (설명서 받기·노래 링크 열기)
import ipaddress
import socket
from urllib.parse import urlsplit


def is_public_ip(ip):
    """공인(전역) 주소만 True. 사설·루프백·링크로컬·예약·멀티캐스트·공유주소(100.64.0.0/10)·문서용 대역은 모두 False.
    IPv4 가 들어 있는 IPv6(::ffff:a.b.c.d, 6to4, NAT64 64:ff9b::/96)는 안에 든 IPv4 로 다시 검사한다."""
    if isinstance(ip, str):
        ip = ipaddress.ip_address(ip.split("%")[0])
    if ip.version == 6:
        inner = ip.ipv4_mapped or (ip.sixtofour if ip.sixtofour else None)
        if inner is None and ip in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return is_public_ip(inner)
    return bool(ip.is_global) and not ip.is_multicast


def check_public_url(url):
    """http(s) 주소가 공인 서버를 가리키는지 검사해 (정리된 주소, 호스트)를 돌려줍니다. 아니면 ValueError.
    제어문자·공백, 'user:pass@' 형태, 사설·내부 주소로 풀리는 이름을 거부합니다."""
    u = str(url or "").strip()
    if not u or any(ord(c) <= 32 or ord(c) == 127 for c in u):
        raise ValueError("주소에 공백이나 제어문자가 있습니다.")
    p = urlsplit(u)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("http(s) 주소가 아닙니다.")
    if p.username or p.password:
        raise ValueError("'아이디:비밀번호@' 가 들어 있는 주소는 쓸 수 없습니다.")
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except OSError:
        raise ValueError("주소의 서버를 찾을 수 없습니다.")
    if not infos or not all(is_public_ip(i[4][0]) for i in infos):
        raise ValueError("내부 네트워크 주소에서는 받을 수 없습니다.")
    return u, p.hostname


# ---------------------------------------------------------------- 동시 실행 보호 (5단계)
import contextlib
import functools
import os
import tempfile
import threading
import time
from pathlib import Path

try:
    import fcntl                      # macOS·리눅스
except ImportError:                   # Windows
    fcntl = None
    import msvcrt


def lock_dir():
    """같은 설정을 쓰는 프로그램끼리(화면 서버·MCP)는 같은 잠금 파일을 쓴다 — 설정 파일이 있는 폴더."""
    cfg = os.environ.get("CONSOLEMATE_CONFIG")
    return Path(cfg).parent if cfg else Path(__file__).parent


@contextlib.contextmanager
def file_lock(path, timeout=30.0):
    """다른 프로세스와도 통하는 잠금(권고 잠금). timeout 안에 못 잡으면 TimeoutError."""
    path = Path(path)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.time() + timeout
    try:
        while True:
            try:
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.time() >= deadline:
                    raise TimeoutError("다른 작업이 진행 중이라 잠시 후 다시 시도해 주세요.")
                time.sleep(0.05)
        try:
            yield
        finally:
            try:
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                else:
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
    finally:
        os.close(fd)


class WriteLock:
    """콘솔을 바꾸는 작업을 한 번에 하나씩 — 화면 서버의 여러 요청·MCP 프로세스가 동시에 같은 값을 건드려
    장면이 뒤섞이는 것을 막는다. 같은 스레드의 겹친 호출(recall_scene → apply_state)은 그대로 통과."""

    def __init__(self, name=".consolemate_write.lock"):
        self._t = threading.RLock()
        self._depth = 0
        self._cm = None
        self.name = name

    @contextlib.contextmanager
    def __call__(self, timeout=30.0):
        if not self._t.acquire(timeout=timeout):
            raise TimeoutError("다른 작업이 진행 중이라 잠시 후 다시 시도해 주세요.")
        try:
            if self._depth == 0:
                self._cm = file_lock(lock_dir() / self.name, timeout)
                self._cm.__enter__()
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
                if self._depth == 0:
                    cm, self._cm = self._cm, None
                    cm.__exit__(None, None, None)
        finally:
            self._t.release()


WRITE_LOCK = WriteLock()


def serialized(fn):
    """메서드 전체를 WRITE_LOCK 안에서 실행하는 데코레이터."""
    if getattr(fn, "_serialized", False):
        return fn

    @functools.wraps(fn)
    def wrapper(*a, **k):
        with WRITE_LOCK():
            return fn(*a, **k)
    wrapper._serialized = True
    return wrapper


def serialize_methods(cls, names):
    """cls 에 직접 정의된 메서드 중 names 에 있는 것을 serialized 로 감싼다(서브클래스 정의 때마다 호출)."""
    for n in names:
        f = cls.__dict__.get(n)
        if callable(f):
            setattr(cls, n, serialized(f))


def atomic_write_text(path, text, mode=None):
    """임시 파일(매번 다른 이름)에 쓴 뒤 바꿔치기 — 동시에 쓰는 쪽이 같은 .tmp 를 밟거나 반쯤 쓴 파일이 남지 않게."""
    path = Path(path)
    check_writable(path)             # 깨진 원본을 보관하지 못했으면 덮어쓰지 않는다
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def from_console(addr, host):
    """UDP 응답을 보낸 쪽이 우리가 말을 건 콘솔인가(IP 비교; 같은 와이파이의 다른 기기가 보낸 가짜 응답 거부)."""
    try:
        return ipaddress.ip_address(addr[0].split("%")[0]) == ipaddress.ip_address(socket.gethostbyname(host))
    except (ValueError, OSError):
        return False


# ---------------------------------------------------------------- 저장 파일이 깨졌을 때: 덮어쓰기 전에 보관
WARNINGS = []        # 운영자에게 알릴 문장들(/api/status 의 warnings 로 나감). 오래된 것부터 버려 WARNINGS_MAX 개까지만 둔다
WARNINGS_MAX = 50
BLOCKED = {}         # 경로 → 이유: 보관본을 아직 못 만든 원본. 보관이 확인될 때까지 그 파일에는 저장하지 않는다
_BACKUP_LOCK = threading.Lock()


class SaveBlocked(ValueError):
    """원본을 따로 보관하지 못해 저장을 거부한다(ValueError 의 하위 — 화면은 읽을 수 있는 오류로 보여 준다)."""


def _key(path):
    """BLOCKED 의 열쇠 — 상대·절대 경로, 심링크가 달라도 같은 파일이면 같은 열쇠."""
    try:
        return str(Path(path).resolve())
    except (OSError, RuntimeError):
        return str(Path(path).absolute())


class UndoNotSaved(SaveBlocked):
    """되돌리기 값을 저장하지 못했다 — 콘솔을 바꾸기 전에 적용을 멈춘다(복구 수단 없이 바꾸지 않는다)."""


class UndoNotRetired(SaveBlocked):
    """쓴 되돌리기를 폐기하지 못했다 — 같은 값이 다시 적용될 수 있어 콘솔을 바꾸기 전에 멈춘다."""


def warn(msg):
    """운영자에게 보이는 경고(/api/status warnings)에 한 줄 남긴다."""
    _warn(msg)


def _warn(msg):
    if msg not in WARNINGS:
        WARNINGS.append(msg)
        del WARNINGS[:-WARNINGS_MAX]
        print("경고:", msg)


def backup_bad(path, why):
    """읽을 수 없거나 일부를 버려야 하는 저장 파일을 `<이름>.bad-<시각>` 으로 복사해 둔다(원본은 그대로).
    '읽기 실패 → 빈 목록 → 다음 저장이 원본을 덮어씀' 으로 저장해 둔 데이터가 사라지는 것을 막는다.
    같은 내용의 보관본이 이미 있으면 또 만들지 않는다(그것도 '보관됨'). 보관본 경로를 돌려준다.
    복사에 실패하면 None 을 돌려주고 그 파일을 BLOCKED 에 올린다 — check_writable 이 보관이 확인될 때까지 저장을 거부한다."""
    path = Path(path)
    key = _key(path)
    with _BACKUP_LOCK:
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            BLOCKED.pop(key, None)         # 지킬 원본이 없다
            return None
        except OSError:
            data = None
        dst = None
        if data is not None:
            try:
                for old in path.parent.glob(path.name + ".bad-*"):
                    if old.read_bytes() == data:
                        BLOCKED.pop(key, None)
                        return old
                dst = path.with_name(f"{path.name}.bad-{time.strftime('%Y%m%d-%H%M%S')}")
                n = 1
                while dst.exists():
                    n += 1
                    dst = path.with_name(f"{path.name}.bad-{time.strftime('%Y%m%d-%H%M%S')}-{n}")
                dst.write_bytes(data)
                if dst.read_bytes() != data:        # 쓴 것이 원본과 같은지 확인(디스크가 가득 차 잘렸을 수 있음)
                    raise OSError("보관본이 원본과 다릅니다")
            except OSError:
                if dst is not None:
                    with contextlib.suppress(OSError):
                        dst.unlink()
                data = None
        if data is None:
            BLOCKED[key] = why
            _warn(f"{path.name} 을(를) 읽지 못했거나 일부를 쓸 수 없는데({why}) 원본을 따로 보관하지도 못했습니다(디스크 공간·권한 확인). "
                  f"원본을 지키기 위해 보관할 수 있을 때까지 이 파일에는 저장하지 않습니다.")
            return None
        BLOCKED.pop(key, None)
        _warn(f"{path.name} 을(를) 읽지 못했거나 일부를 쓸 수 없어({why}) 원본을 {dst.name} 로 따로 보관했습니다. 이 폴더에서 확인해 주세요.")
        return dst


def check_writable(path):
    """덮어쓰기 직전 관문: 원본 보관이 안 된 파일이면 보관을 다시 시도하고, 그래도 안 되면 SaveBlocked."""
    key = _key(path)
    why = BLOCKED.get(key)
    if why is None:
        return
    if backup_bad(path, why) is None and key in BLOCKED:
        raise SaveBlocked(f"{Path(path).name} 의 원본을 따로 보관하지 못해 저장하지 않았습니다(디스크 공간·권한을 확인한 뒤 다시 시도해 주세요). 저장된 내용은 그대로 있습니다.")


# ---------------------------------------------------------------- 열기 전 내리기 확인: 콘솔에 '열기'를 쓰는 하나뿐인 길
_DSP_SCOPES = ("dyn", "eq", "flt", "gate", "preins", "postins", "in")
_OPEN_LAST = ("on", "lc", "hc", "hpon", "vph")       # 값이 켜짐(1)이면 소리 길·DSP 를 여는 스위치 이름


def node_of(addr):
    """표준 주소 → 그 주소가 속한 자리: '/ch/1/send/2/lvl' → '/ch/1', '/ch/1/dyn/gain' → '/ch/1/dyn'(DSP 한 덩어리), '/main/1/eq/2g' → '/main/1/eq'."""
    p = canon_addr(addr).strip("/").split("/")
    if len(p) >= 2 and p[0] in ("ch", "aux", "bus", "main", "mtx", "dca"):
        if len(p) >= 4 and p[0] in ("ch", "main") and p[2] in _DSP_SCOPES:
            return "/" + "/".join(p[:3])
        return "/" + "/".join(p[:2])
    return "/" + "/".join(p[:3])


def _is_opening(addr, value):
    """이 쓰기가 소리 길을 '여는' 것인가: 뮤트 풀기(표준 철자 기준, 값이 반대인 X32 철자 반영)·켜기·DSP 켜기."""
    c, inv = _canon(addr)
    try:
        on = float(value) >= 0.5
    except (TypeError, ValueError):
        return True            # 값을 모르면 연 것으로 본다
    last = c.rsplit("/", 1)[-1]
    if last == "mute":
        return (not on) if not inv else on
    return last in _OPEN_LAST and on


class FailStore:
    """'내리기가 확인되지 않은 자리' 기억 — 콘솔 하나(기종@주소)당 하나를 모든 입구가 함께 쓴다(round-9 C3).
    화면 서버(app.py)·AI 도구(wing_mcp.py, 보통 따로 뜬 프로세스)·같은 프로세스의 여러 도구 객체가 각자 따로 갖고 있으면
    한쪽에서 기록한 실패를 다른 쪽이 모르고 옛 레벨로 연다. 그래서 프로세스 안에서는 이 객체 하나로, 프로세스 사이에서는
    작은 파일(CONSOLEMATE_FAILS, 기본 open_failures.json)로 잇는다. 자리마다 {주소: 시각}, 10분이 지나면 잊고, 레벨 쓰기가 확인되면 그 주소만 지운다.
    파일을 못 읽거나 쓰면 프로세스 안 기억만으로 계속한다(안전한 쪽은 '기억이 더 많은 쪽'이라 잃어도 더 열리게 되지는 않지만 지킴이 약해질 수 있음 — 문서화)."""
    TTL = 600.0
    MAX_BYTES = 1024 * 1024          # 이보다 큰 파일은 망가진 것으로 보고 무시(9b)
    FUTURE_SLACK = 60.0              # 시각이 이보다 미래면 시계가 뒤로 돈 것으로 보고 버림(영영 안 풀리는 잠금 방지)
    LOCK_WAIT = 2.0                  # 프로세스 사이 잠금을 기다리는 최대 시간(초)

    # 9b: 파일 내용은 '믿지 않는다' — 잘못된 파일이어도 snapshot()/관문 경로가 예외를 던지면 안 된다. 읽지 못하거나 쓰레기면 빈 것으로 본다.
    # 이는 '열림 쪽으로 실패'하는 선택이지만 이 기억은 보조 장치이고, 모든 열기 길이 읽어 확인(OpenGate.lower/close)을 따로 거치므로 허용한다.

    def __init__(self):
        self._lock = threading.RLock()
        self._mem = {}            # 콘솔 → {자리: {주소: 벽시계 시각}}
        self._sig = None
        self._pending = []        # 파일에 아직 못 쓴 변경 — 잠금을 못 잡았거나 쓰기가 실패했을 때 잃지 않고 다음 호출에서 다시 시도
        self._warned = False

    @staticmethod
    def _path():
        return Path(os.environ.get("CONSOLEMATE_FAILS") or (Path(__file__).parent / "open_failures.json"))

    @staticmethod
    def _num_ok(t):
        if not isinstance(t, (int, float)) or isinstance(t, bool):
            return False
        try:
            return math.isfinite(t) and abs(t) < 1e15          # 401자리 정수처럼 float 로 못 바꾸는 값은 isfinite 가 OverflowError — 망가진 값으로 본다(round-10)
        except (OverflowError, ValueError):
            return False

    @classmethod
    def _sanitize(cls, data):
        """파일에서 읽은 것 중 모양이 맞는 항목(문자열 키·유한한 숫자 시각)만 남긴다."""
        out = {}
        if not isinstance(data, dict):
            return out
        for c, nodes in data.items():
            if not (isinstance(c, str) and isinstance(nodes, dict)):
                continue
            for k, m in nodes.items():
                if not (isinstance(k, str) and isinstance(m, dict)):
                    continue
                for a, t in m.items():
                    if isinstance(a, str) and cls._num_ok(t):
                        out.setdefault(c, {}).setdefault(k, {})[a] = float(t)
        return out

    def _apply(self, op):
        if op[0] == "add":
            _, cid, keys, addr, t = op
            for k in keys:
                self._mem.setdefault(cid, {}).setdefault(k, {})[addr] = t
        else:
            _, cid, addr = op
            for k in list(self._mem.get(cid, {})):
                self._mem[cid][k].pop(addr, None)
                if not self._mem[cid][k]:
                    del self._mem[cid][k]
            if cid in self._mem and not self._mem[cid]:
                del self._mem[cid]

    def _load(self):
        p = self._path()
        try:
            st = p.stat()
            sig = (str(p), st.st_mtime_ns, st.st_size)
        except OSError:
            return          # 파일이 없으면 프로세스 안 기억을 그대로 쓴다
        if sig == self._sig:
            return
        if st.st_size > self.MAX_BYTES:
            data = {}       # 너무 크면 망가진 것으로 보고 무시
        else:
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                data = {}   # 쓰레기 파일 = 빈 것
            except OSError:
                return      # 지금 못 읽음(잠깐일 수 있음) — 기억을 그대로 두고 다음에 다시
        self._mem = self._sanitize(data)
        for op in self._pending:          # 아직 파일에 못 쓴 내 변경을 다시 얹는다
            self._apply(op)
        self._sig = sig

    def _save(self):
        p = self._path()
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        try:
            tmp.write_text(json.dumps(self._mem, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
            st = p.stat()
            self._sig = (str(p), st.st_mtime_ns, st.st_size)
            return True
        except OSError:
            try:
                tmp.unlink()          # 바꿔치기 실패 시 임시 파일을 남기지 않는다
            except OSError:
                pass
            return False

    def _prune(self):
        now = time.time()
        for c in list(self._mem):
            for k in list(self._mem[c]):
                m = self._mem[c][k]
                for a in [a for a, t in m.items() if not self._num_ok(t) or now - t > self.TTL or t - now > self.FUTURE_SLACK]:
                    del m[a]
                if not m:
                    del self._mem[c][k]
            if not self._mem[c]:
                del self._mem[c]
        self._pending = [op for op in self._pending if op[0] != "add" or now - op[4] <= self.TTL][-200:]

    def _warn_once(self, why):
        if not self._warned:
            self._warned = True
            warn(f"{self._path().name} 에 '내리기 확인 안 된 자리' 기록을 쓰지 못했습니다({why}). 이 프로그램 안에서만 기억하므로 화면 서버와 AI 도구 사이에 공유되지 않습니다 — 폴더 쓰기 권한을 확인하세요.")

    def _commit(self):
        """프로세스 사이 잠금 안에서 파일을 다시 읽고(다른 프로세스의 기록 보존) 내 변경을 얹어 쓴다. 잠금을 못 잡으면 변경은 메모리·pending 에 남는다."""
        p = self._path()
        try:
            with file_lock(p.with_name(p.name + ".lock"), self.LOCK_WAIT):
                self._sig = None
                self._load()
                self._prune()
                if self._save():
                    self._pending = []
                else:
                    self._warn_once("파일 쓰기 실패")
        except TimeoutError:
            pass                          # 다른 프로세스가 쥐고 있음 — 변경은 pending 에 있고 다음 호출에서 다시 시도
        except OSError as e:
            self._warn_once(f"잠금 파일 열기 실패: {e}")

    def snapshot(self, cid):
        """{자리: [주소…]} — 아직 유효한 실패만."""
        with self._lock:
            self._load()
            self._prune()
            if self._pending:
                self._commit()            # 못 쓴 변경이 남아 있으면 이번에 다시 시도
            return {k: sorted(m) for k, m in self._mem.get(cid, {}).items()}

    def add(self, cid, keys, addr):
        with self._lock:
            op = ("add", cid, list(keys), addr, time.time())
            self._pending.append(op)
            self._apply(op)
            self._commit()

    def discard(self, cid, addr):
        with self._lock:
            self._load()
            if not any(addr in m for m in self._mem.get(cid, {}).values()) and not self._pending:
                return                    # 지울 것이 없으면 파일을 건드리지 않는다
            op = ("del", cid, addr)
            self._pending.append(op)
            self._apply(op)
            self._commit()


FAILS = FailStore()


class OpenGate:
    """콘솔에 '열기'(뮤트 풀기·센드·메인 켜기·DSP 켜기·레벨 올리기)를 쓰는 하나뿐인 관문 — 내리기 확인과 소리 길 의존을 한곳에서 판단한다.
     1) lower(): 내리라고 쓰고 '읽은 값'으로 확인(유한·목표+1 dB 이하, 읽기 실패·시간 초과도 미확인 표본으로 세어 짧게 최대 3회 재확인).
        확인되지 않으면 그 자리(와 그 센드가 들어가는 버스·메인)를 '실패'로 적는다.
     2) set()/send(): 모든 콘솔 쓰기가 지나간다. 열기 쓰기는 실패한 자리와 이어진 길(채널→센드→버스→메인·매트릭스, 이미 켜져 있는 센드 포함,
        표준 철자로 비교)이면 쓰기 전에 예외 — 쓴 뒤가 아니다.
    tools: _num(주소)·w(set/send)·_reply_num(쓰기 답에서 실제 값)·LIMITS 를 가진 콘솔 도구. err: 거부할 때 던질 예외 종류."""

    def __init__(self, tools, plan=None, err=ValueError):
        self.t, self.err = tools, err
        self.plan = {canon_addr(a): v for a, v in (plan or {}).items()}
        self.failed = {}          # 자리 → 내리기가 확인되지 않은 주소(이 호출에서)
        try:
            self.cid = tools.console_id()          # 콘솔 하나(기종@주소)당 실패 기억 하나 — 화면 서버·AI 도구·여러 도구 객체가 함께 쓴다(FailStore)
        except AttributeError:
            self.cid = f"tools@{id(tools)}"
        self._edges = {}

    FAIL_TTL = FailStore.TTL          # 공유 실패 기억이 유지되는 시간(초, 10분). 그 자리의 레벨 쓰기가 확인되면 바로 지워진다

    def active_failed(self):
        """이 호출의 실패 + 아직 유효한 이전 요청(다른 입구 포함)의 실패(자리 → 주소)."""
        out = {k: list(al) for k, al in FAILS.snapshot(self.cid).items()}
        for k, a in self.failed.items():
            out.setdefault(k, [])
            if a not in out[k]:
                out[k].append(a)
        return out

    @staticmethod
    def tolerance(target):
        """확인 허용 오차(dB): 보통 1 dB, -50 dB 아래는 콘솔 눈금이 거칠어 3 dB."""
        return 1.0 if float(target) > -50.0 else 3.0

    # ---- 읽기·확인
    def _read(self, addr):
        try:
            return self.t._num(addr)
        except TimeoutError:
            return None

    def verify(self, addr, target, got, exact=False):
        """got(쓰기 답에서 읽은 값, 못 읽었으면 None)를 확인. 돌려주는 값: (통과, 마지막으로 읽은 값).
        exact=False: 목표 이하면 통과(열기 전 '내리기' 확인 — 더 조용한 것은 안전). exact=True: 목표와 오차 안(양쪽) —
        올리기·중립값으로의 복원·사용자가 정한 값은 '내려가 있으면 안 됨'(EQ 중립 0 을 요청했는데 -6 이 남은 것을 성공으로 보지 않는다).
        X32 의 -90 dB 이하 무음(-144 로 읽힘)은 목표도 -90 이하일 때 양쪽 모두 통과."""
        target = float(target)
        tol = self.tolerance(target)
        for attempt in range(3):
            if attempt:
                time.sleep(0.05)
                got = self._read(addr)
            if got is not None and math.isfinite(got):
                if got <= target + tol and (not exact or got >= target - tol or (got <= -90.0 and target <= -90.0)
                                            or (got <= SILENCE_DB and target <= -89.0)):      # X32 1024단계 눈금: -89.5 dB 이하 목표는 맨 아래 칸(-144)으로 읽힌다
                    self._clear(addr)
                    return True, got
        if got is None or not math.isfinite(got) or got > target + tol:      # 읽지 못했거나 목표보다 '시끄러운' 쪽일 때만 공유 실패로 기억(올리기를 무시당해 오히려 조용한 쪽은 열기를 막지 않는다)
            self.fail(addr)
        return False, got

    def lower(self, addr, target, write=None, exact=False, opening=False, raise_timeout=False):
        """값을 쓰고(write 가 있으면 그것으로) 확인한다. 시간 초과는 미확인 표본. (통과, 마지막으로 읽은 값).
        opening=True 면 올리는(여는) 쓰기라서 쓰기 전에 막힘 검사를 한다. raise_timeout=True 면 쓰기 답의 시간 초과를 그대로 던진다(씬 적용의 올리기: 도중 실패 규칙)."""
        if opening:
            self._guard(addr, target, True)
        try:
            got = self.t._reply_num(write() if write else self.t.w.set(addr, float(target)))
        except TimeoutError:
            if raise_timeout:
                self.fail(addr)      # 답이 없으면 콘솔 값을 알 수 없다 — 던지기 전에 공유 실패로 기억해 뒤따르는 뮤트 풀기·켜기가 막히게 한다(round-8 T1)
                raise
            got = None
        return self.verify(addr, target, got, exact)

    def close(self, addr, value):
        """닫는 쓰기(뮤트 켜기·센드 끄기)를 하고 콘솔이 돌려준 값(없으면 읽기, 최대 3회)으로 확인한다 — round-9 C1.
        닫힘이 확인되지 않으면 그 자리를 공유 실패로 적고 False(그 자리와 이어진 열기·올리기가 막힌다). 쓰기 답 시간 초과는 미확인 표본."""
        value = float(value)
        try:
            got = self.t._reply_num(self.t.w.set(addr, int(value)))
        except TimeoutError:
            got = None
        for attempt in range(3):
            if attempt:
                time.sleep(0.05)
                got = self._read(addr)
            if got is not None and math.isfinite(got) and abs(got - value) < 0.5:
                self._clear(addr)
                return True
        self.fail(addr)
        return False

    def _clear(self, addr):
        """이 주소의 레벨 쓰기가 확인되면 그 주소 때문에 적혀 있던 공유 실패를 지운다(이 주소의 기억만 — 같은 자리의 다른 주소 실패는 그대로)."""
        FAILS.discard(self.cid, canon_addr(addr))

    def fail(self, addr):
        c = canon_addr(addr)
        keys = [node_of(c)]
        p = c.strip("/").split("/")
        if len(p) >= 4 and p[0] == "ch" and p[2] in ("send", "main") and p[3].isdigit():
            keys.append(f"/{'bus' if p[2] == 'send' else 'main'}/{p[3]}")      # 이 센드가 들어가는 버스·메인도 옛 레벨로 센드를 받는다
        elif len(p) >= 4 and p[0] in ("bus", "main") and p[2] == "send" and p[3].upper().startswith("MX"):
            keys.append(f"/mtx/{p[3][2:]}")
        for i, k in enumerate(keys):
            if i == 0:
                self.failed[k] = c
            else:
                self.failed.setdefault(k, c)
        FAILS.add(self.cid, keys, c)      # 자리마다 {주소: 시각} — 두 번째 실패가 첫 실패를 덮어쓰지 않는다

    # ---- 소리 길 의존
    def _on(self, addr):
        if self.plan.get(addr) in (1, 1.0, True):
            return True
        if addr in self.plan:
            return False
        v = self._read(addr)
        return v is None or v >= 0.5          # 읽지 못하면 켜져 있다고 본다(닫는 쪽)

    def _edge(self, addr):
        if addr not in self._edges:
            self._edges[addr] = self._on(addr)
        return self._edges[addr]

    def _down(self, node):
        k, _, n = node.strip("/").partition("/")
        lim = self.t.LIMITS
        out = set()
        if k == "ch":
            out |= {f"/bus/{b}" for b in range(1, lim.get("bus", 0) + 1) if self._edge(f"/ch/{n}/send/{b}/on")}
            out |= {f"/main/{m}" for m in range(1, lim.get("main", 0) + 1) if self._edge(f"/ch/{n}/main/{m}/on")}
        elif k in ("bus", "main"):
            out |= {f"/mtx/{x}" for x in range(1, lim.get("mtx", 0) + 1) if self._edge(f"/{k}/{n}/send/MX{x}/on")}
        return out

    def _up(self, node):
        k, _, n = node.strip("/").partition("/")
        lim = self.t.LIMITS
        out = set()
        if k in ("bus", "main"):
            kind = "send" if k == "bus" else "main"
            out |= {f"/ch/{c}" for c in range(1, lim.get("ch", 0) + 1) if self._edge(f"/ch/{c}/{kind}/{n}/on")}
        elif k == "mtx":
            out |= {f"/bus/{b}" for b in range(1, lim.get("bus", 0) + 1) if self._edge(f"/bus/{b}/send/MX{n}/on")}
            out |= {f"/main/{m}" for m in range(1, lim.get("main", 0) + 1) if self._edge(f"/main/{m}/send/MX{n}/on")}
        return out

    def _closure(self, node, step):
        seen, todo = {node}, [node]
        while todo:
            for x in step(todo.pop()):
                if x not in seen:
                    seen.add(x)
                    todo.append(x)
        return seen

    def deps(self, addr):
        """이 주소를 열 때 소리가 지나가는 자리들: 자기 자리 + (보내는 센드라면) 받는 버스·메인 + 켜져 있는 길을 따라 아래(버스·메인·매트릭스)와 위(그 버스로 들어오는 채널)."""
        c = canon_addr(addr)
        node = node_of(c)
        d = {node}
        p = c.strip("/").split("/")
        if len(p) >= 4 and p[0] == "ch" and p[2] in ("send", "main") and p[3].isdigit():
            d.add(f"/{'bus' if p[2] == 'send' else 'main'}/{p[3]}")
        elif len(p) >= 4 and p[0] in ("bus", "main") and p[2] == "send" and p[3].upper().startswith("MX") and p[3][2:].isdigit():
            d.add(f"/mtx/{int(p[3][2:])}")      # 버스·메인 → 매트릭스 센드를 '지금 켜려는' 길의 도착지(아직 꺼져 있어 길 따라가기로는 안 잡힘) — 매트릭스 레벨 실패가 막는다(round-9 C2)
        for n in list(d):
            d |= self._closure(n, self._down) | self._closure(n, self._up)
        return d

    def blocked(self, addr):
        """이 주소를 여는 것을 막는 '내리기 미확인' 주소 목록(없으면 빈 목록). 실패가 없으면 콘솔을 읽지 않는다."""
        failed = self.active_failed()
        if not failed:
            return []
        d = self.deps(addr)
        return sorted({a for k, al in failed.items() if any(k == x or k.startswith(x + "/") or x.startswith(k + "/") for x in d) for a in al})

    # ---- 쓰기 관문
    def _guard(self, addr, value, opening):
        if opening is None:
            opening = _is_opening(addr, value)
        if opening:
            hit = self.blocked(addr)
            if hit:
                raise self.err(f"{canon_addr(addr)} 을(를) 열지 않았습니다 — 내리기가 확인되지 않은 곳({', '.join(hit)})과 이어진 소리 길이라 옛 레벨로 소리가 납니다.")

    def set(self, addr, value, opening=None):
        """값을 쓰고 콘솔의 답을 돌려준다. opening=None 이면 주소·값으로 열기 여부를 판단(뮤트 풀기·켜기). 열기이고 막혀 있으면 쓰기 전에 예외."""
        self._guard(addr, value, opening)
        return self.t.w.set(addr, value)

    def send(self, addr, value, opening=False):
        """답을 기다리지 않는 쓰기(페이드 중간값). 레벨을 올리는 쪽이면 opening=True."""
        self._guard(addr, value, opening)
        return self.t.w.send(addr, value)
