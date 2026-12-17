"""콘솔로 가는 값의 '하나뿐인 검증 경계'.

콘솔을 움직이는 모든 길(화면 버튼·AI 도구·예배 순서 적용·백업 가져오기)이 같은 규칙을 쓰도록 모아 둡니다.
 - 숫자는 유한해야 합니다(NaN·무한대 거부). 거부하지 않고 clamp 하면 NaN 이 최대값(+10 dB)이 됩니다.
 - 레벨은 -144 ~ +10 dB 안으로 자릅니다.
 - 한 번에 MAX_RAISE_DB 넘게 올리는 변경은 확인이 필요합니다(현재 값을 읽지 못해도 마찬가지).
 - 예배 순서(씬)에 담긴 OSC 주소는 허용 목록(채널·버스의 뮤트·페이더·센드)에 있는 것만 통과합니다.
"""

import math
import re

MAX_RAISE_DB = 10.0        # 한 번에 이보다 크게 올리려면 사용자 확인 필요
SILENCE_DB = -143.9        # 이하는 '완전히 꺼짐(-∞)'으로 봄
SILENCE_BASE_DB = -20.0    # -∞ 에서 올릴 때 기준: 이 값 + MAX_RAISE_DB(= -10 dB) 까지는 확인 없이 허용 (꺼진 채널 살리기)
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
    -∞(꺼짐)은 SILENCE_BASE_DB 에서 시작한 것으로 봄 — 그래서 꺼진 채널은 -10 dB 까지만 확인 없이 열립니다.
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
    for addr, v in values.items():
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
                out[addr] = int(x)
            else:
                x = finite(v, addr)
                if not LEVEL_MIN <= x <= LEVEL_MAX:      # 씬 값은 자르지 않고 거부(범위 밖 값이 +10 dB 로 둔갑하지 않게)
                    raise ValueError(f"레벨이 범위(-144~+10 dB) 밖입니다: {addr}")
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
    key = str(path)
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
    key = str(Path(path))
    why = BLOCKED.get(key)
    if why is None:
        return
    if backup_bad(path, why) is None and key in BLOCKED:
        raise SaveBlocked(f"{Path(path).name} 의 원본을 따로 보관하지 못해 저장하지 않았습니다(디스크 공간·권한을 확인한 뒤 다시 시도해 주세요). 저장된 내용은 그대로 있습니다.")
