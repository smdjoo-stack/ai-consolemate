"""고정 IP 도우미 — 공유기에서 '콘솔에 항상 같은 IP 주기(DHCP 예약)'를 할 때 필요한 값을 찾아 줍니다.

- 하는 일: 공유기 주소, 콘솔의 MAC 주소(장비 고유 번호), 지금 IP, 공유기 종류(첫 화면 이름)를 읽기만 함.
- 하지 않는 일: 공유기 로그인·설정 변경. 비밀번호는 다루지 않습니다(예약은 사람이 공유기 화면에서 직접).
"""

import html
import ipaddress
import re
import socket
import subprocess
import sys
import urllib.request
from urllib.parse import urlsplit

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
IPV4 = r"(\d{1,3}(?:\.\d{1,3}){3})"
# (첫 화면 이름에 들어 있는 글자, 보여 줄 이름, 메뉴 안내). 확실히 아는 것만 메뉴를 적고 나머지는 일반 안내를 씀
VENDORS = [
    (("iptime",), "ipTIME", "고급 설정 → 네트워크 관리 → DHCP 서버 설정 → 수동 등록(주소 관리)"),
    (("lg u+", "u+"), "LG U+", ""),
    (("kt ", "olleh", "giga wifi", "homehub"), "KT", ""),
    (("sk broadband", "skbroadband", "b tv"), "SK브로드밴드", ""),
    (("asus",), "ASUS", "LAN → DHCP Server → Manually Assigned IP(수동 할당)"),
    (("tp-link",), "TP-Link", ""),
    (("netgear",), "NETGEAR", ""),
]
GENERIC_MENU = "네트워크(또는 LAN) 설정 → DHCP → ‘고정 할당 · 수동 할당 · IP 예약’과 비슷한 이름의 항목"


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=5, creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def local_ip(toward):
    """toward 로 나갈 때 쓰는 이 PC 의 IP (UDP 소켓이라 실제로 보내지는 않음)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((toward, 9))
            return s.getsockname()[0]
    except OSError:
        return ""


def parse_windows_routes(text, my_ip):
    """'route print -4' 에서 기본 경로의 공유기 주소. 랜카드가 여러 개면 콘솔 쪽 랜카드의 것을 고름."""
    rows = re.findall(rf"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+{IPV4}\s+{IPV4}\s+(\d+)", text, re.M)
    rows = sorted(rows, key=lambda r: (r[1] != my_ip, int(r[2])))
    return rows[0][0] if rows and rows[0][1] == my_ip else ""


def gateway(my_ip):
    if sys.platform == "win32":
        return parse_windows_routes(_run(["route", "print", "-4", "0.0.0.0"]), my_ip)
    if sys.platform == "darwin":
        m = re.search(rf"gateway:\s*{IPV4}", _run(["route", "-n", "get", "default"]))
    else:
        m = re.search(rf"default via {IPV4}", _run(["ip", "-4", "route"]))
    return m.group(1) if m else ""


def format_mac(raw):
    """여러 모양(00-11-22…, 0:11:22…)을 00:11:22:33:44:55 로. 잘못된 값이면 빈 글자."""
    parts = re.split(r"[:-]", raw.strip())
    if len(parts) != 6 or not all(re.fullmatch(r"[0-9A-Fa-f]{1,2}", p) for p in parts):
        return ""
    mac = ":".join(p.zfill(2).upper() for p in parts)
    return "" if mac in ("00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF") else mac


def mac_of(ip):
    """같은 공유기 안 장비의 MAC 주소 (ARP). 못 찾으면 빈 글자."""
    if sys.platform == "win32":
        import ctypes
        try:
            dest = ctypes.c_ulong(int.from_bytes(socket.inet_aton(ip), "little"))
            buf, size = (ctypes.c_ubyte * 8)(), ctypes.c_ulong(8)
            if ctypes.windll.iphlpapi.SendARP(dest, 0, ctypes.byref(buf), ctypes.byref(size)) != 0 or size.value != 6:
                return ""
            return format_mac(":".join(f"{b:02x}" for b in buf[:6]))
        except (OSError, AttributeError):
            return ""
    m = re.search(r"((?:[0-9a-fA-F]{1,2}:){5}[0-9a-fA-F]{1,2})", _run(["arp", "-n", ip]))
    return format_mac(m.group(1)) if m else ""


def identify(title):
    """공유기 첫 화면 이름 → (제조사 이름, 메뉴 안내)"""
    low = title.lower() + " "
    for keys, name, menu in VENDORS:
        if any(k in low for k in keys):
            return name, menu or GENERIC_MENU
    return "", GENERIC_MENU


class _SameHost(urllib.request.HTTPRedirectHandler):
    """공유기가 자기 안의 다른 페이지로 넘기는 것만 따라감 (인터넷의 다른 주소로는 가지 않음)."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).hostname != urlsplit(req.full_url).hostname:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def router_title(gw):
    """공유기 관리 화면의 <title>. 로그인하지 않고 첫 화면만, 다른 주소로 넘어가지 않음."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SameHost())
    try:
        with opener.open(f"http://{gw}/", timeout=3) as r:
            raw = r.read(65536)
    except Exception:
        return ""
    for enc in ("utf-8", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            text = raw.decode("utf-8", "replace")
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    return html.unescape(re.sub(r"\s+", " ", m.group(1))).strip()[:60] if m else ""


def lookup(console_ip):
    """콘솔 IP → 예약에 필요한 값과, 못 찾았을 때 이유."""
    out = {"consoleIp": console_ip, "mac": "", "pcIp": "", "router": "", "routerTitle": "", "vendor": "",
           "menu": GENERIC_MENU, "problem": ""}
    try:
        addr = ipaddress.IPv4Address(console_ip)
    except ValueError:
        out["problem"] = "콘솔을 아직 찾지 못했어요. 콘솔 전원과 랜선을 확인한 뒤 다시 열어 주세요."
        return out
    if addr.is_loopback:
        out["problem"] = "지금은 연습용 가짜 콘솔에 연결되어 있어요. 실제 콘솔에 연결한 뒤 다시 열어 주세요."
        return out
    out["pcIp"] = local_ip(console_ip)
    out["mac"] = mac_of(console_ip)
    gw = gateway(out["pcIp"])
    if gw:
        out["router"] = gw
        out["routerTitle"] = router_title(gw)
        out["vendor"], out["menu"] = identify(out["routerTitle"])
    if not out["mac"]:
        out["problem"] = "콘솔의 MAC 주소를 읽지 못했어요. 콘솔이 켜져 있고 이 PC와 같은 공유기에 연결되어 있는지 확인해 주세요."
    elif gw and out["mac"] == mac_of(gw):
        out["mac"] = ""
        out["problem"] = "콘솔이 다른 공유기 뒤에 있는 것 같아요. 콘솔이 직접 연결된 공유기에서 예약해야 해요."
    elif not gw:
        out["problem"] = "공유기 주소를 찾지 못했어요. 공유기 스티커에 적힌 관리 주소로 들어가 주세요."
    return out
