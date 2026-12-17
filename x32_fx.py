"""X32/M32 이펙트(FX) 표: 종류 이름, 파라미터 이름·범위·단위 변환.

자료: Patrick-Gilles Maillot "Unofficial X32/M32 OSC Remote Protocol" 의 Effects 장
(x32_fx_params.json 은 그 표를 옮긴 것). 콘솔은 파라미터를 0~1 실수로 주고받고,
linf = 직선 눈금, logf = 로그 눈금, enum = 정수 번호입니다.
"""

import json
import math
import os

FX_TYPES_1_4 = ("HALL AMBI RPLT ROOM CHAM PLAT VREV VRM GATE RVRS DLY 3TAP 4TAP CRS FLNG PHAS DIMC FILT ROTA PAN SUB "
                "D/RV CR/R FL/R D/CR D/FL MODD GEQ2 GEQ TEQ2 TEQ DES2 DES P1A P1A2 PQ5 PQ5S WAVD LIM CMB CMB2 FAC "
                "FAC1M FAC2 LEC LEC2 ULC ULC2 ENH2 ENH EXC2 EXC IMG EDI SON AMP2 AMP DRV2 DRV PIT2 PIT").split()
FX_TYPES_5_8 = ("GEQ2 GEQ TEQ2 TEQ DES2 DES P1A P1A2 PQ5 PQ5S WAVD LIM FAC FAC1M FAC2 LEC LEC2 ULC ULC2 ENH2 ENH "
                "EXC2 EXC IMG EDI SON AMP2 AMP DRV2 DRV PHAS FILT PAN SUB").split()

# 한국어 설명 (모르는 종류는 영문 이름 그대로)
TYPE_KO = {"HALL": "홀 리버브", "AMBI": "앰비언스 리버브", "RPLT": "리치 플레이트 리버브", "ROOM": "룸 리버브",
           "CHAM": "챔버 리버브", "PLAT": "플레이트 리버브", "VREV": "빈티지 리버브", "VRM": "빈티지 룸",
           "GATE": "게이트 리버브", "RVRS": "리버스 리버브", "DLY": "스테레오 딜레이", "3TAP": "3탭 딜레이",
           "4TAP": "4탭 딜레이", "CRS": "코러스", "FLNG": "플랜저", "PHAS": "페이저", "DIMC": "디멘션 코러스",
           "FILT": "믹스 필터", "ROTA": "로터리 스피커", "PAN": "모듈 패너", "SUB": "서브 옥타브",
           "D/RV": "딜레이+리버브", "CR/R": "코러스+리버브", "FL/R": "플랜저+리버브", "D/CR": "딜레이+코러스",
           "D/FL": "딜레이+플랜저", "MODD": "모듈 딜레이", "GEQ2": "듀얼 그래픽 EQ", "GEQ": "스테레오 그래픽 EQ",
           "TEQ2": "듀얼 트루 EQ", "TEQ": "스테레오 트루 EQ", "DES2": "듀얼 디에서", "DES": "스테레오 디에서",
           "LIM": "정밀 리미터", "EXC": "스테레오 엑사이터", "IMG": "스테레오 이미저", "PIT": "스테레오 피치",
           "PIT2": "듀얼 피치", "CMB": "멀티밴드 컴프", "FAC": "페어 컴프레서", "LEC": "레저 컴프레서"}

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "x32_fx_params.json")
_TABLE = None


def table():
    global _TABLE
    if _TABLE is None:
        with open(_PATH, encoding="utf-8") as f:
            _TABLE = json.load(f)
    return _TABLE


def type_names(slot):
    return FX_TYPES_1_4 if int(slot) <= 4 else FX_TYPES_5_8


def type_name(slot, index):
    names = type_names(slot)
    i = int(round(index))
    return names[i] if 0 <= i < len(names) else f"?{i}"


def type_index(slot, name):
    names = type_names(slot)
    key = str(name).strip().upper().replace("_", "/")
    if key.isdigit() and int(key) < len(names) and key not in names:
        return int(key)
    if key not in names:
        raise ValueError(f"이 슬롯({slot})에서 쓸 수 없는 이펙트 종류입니다: {name}. 가능: {', '.join(names)}")
    return names.index(key)


def params_of(kind):
    return table().get(kind, [])


def find_param(kind, ref):
    """번호('3'), 'p03', 또는 영문 이름('Decay')으로 파라미터를 찾음."""
    ps = params_of(kind)
    s = str(ref).strip().lower()
    if s.startswith("p") and s[1:].isdigit():
        s = s[1:]
    if s.isdigit():
        for p in ps:
            if p["n"] == int(s):
                return p
    for p in ps:
        if p["name"].lower() == s:
            return p
    return None


def to_real(p, x):
    """콘솔 0~1 값 → 실제 단위"""
    if p["kind"] == "enum":
        return int(round(x))
    lo, hi = p["lo"], p["hi"]
    if p["kind"] == "logf" and lo > 0:
        return lo * (hi / lo) ** max(0.0, min(1.0, x))
    return lo + (hi - lo) * max(0.0, min(1.0, x))


def to_unit(p, real):
    """실제 단위 → 콘솔 0~1 값 (범위 밖이면 오류)"""
    lo, hi = p["lo"], p["hi"]
    if not (lo - 1e-9 <= real <= hi + 1e-9):
        raise ValueError(f"{p['name']} 은(는) {fmt(lo)} ~ {fmt(hi)} 사이로만 바꿀 수 있습니다.")
    if p["kind"] == "logf" and lo > 0:
        return math.log(real / lo) / math.log(hi / lo)
    return (real - lo) / (hi - lo) if hi != lo else 0.0


def fmt(v):
    if abs(v) >= 1000:
        return f"{v/1000:.2f}".rstrip("0").rstrip(".") + "k"
    return f"{v:.2f}".rstrip("0").rstrip(".") if abs(v) < 100 else f"{v:.0f}"


def show(p, x):
    if p["kind"] == "enum":
        i = int(round(x))
        items = p.get("items") or []
        return items[i] if 0 <= i < len(items) else str(i)
    return fmt(to_real(p, x))


# ---- 출력 단자 (/outputs/...): 소스 77종, 위치 9종 (문서 "Output sets" 장)
OUT_SRC = (["OFF", "MAIN L", "MAIN R", "M/C"] + [f"BUS {i}" for i in range(1, 17)] + [f"MATRIX {i}" for i in range(1, 7)]
           + [f"CH {i}" for i in range(1, 33)] + [f"AUX {i}" for i in range(1, 9)]
           + [f"FX {i}{lr}" for i in range(1, 5) for lr in "LR"] + ["MONITOR L", "MONITOR R", "TALKBACK"])
OUT_POS = ["IN/LC", "IN/LC+M", "<-EQ", "<-EQ+M", "EQ->", "EQ->+M", "PRE", "PRE+M", "POST"]
OUT_GROUPS = {"main": (16, "XLR 출력(OUT)"), "aux": (6, "AUX 출력"), "p16": (16, "P16 (파워플레이 / ULTRANET)"),
              "aes": (2, "AES/EBU 출력"), "rec": (2, "USB 녹음기 출력")}
OUT_SRC_KO = {"OFF": "꺼짐", "M/C": "MONO/센터"}


def out_src_ko(name):
    if name in OUT_SRC_KO:
        return OUT_SRC_KO[name]
    for pre, ko in (("MAIN ", "메인 "), ("BUS ", "믹스버스 "), ("MATRIX ", "매트릭스 "), ("CH ", "채널 직출력 "),
                    ("AUX ", "AUX 직출력 "), ("FX ", "FX 직출력 "), ("MONITOR ", "모니터 ")):
        if name.startswith(pre):
            return ko + name[len(pre):]
    return {"TALKBACK": "토크백"}.get(name, name)


def out_src_index(ref):
    """'BUS 5', 'mix5', 'main l', 'ch 7', 'fx 2r', 번호 → 0~76"""
    if isinstance(ref, (int, float)) or str(ref).strip().isdigit():
        i = int(ref)
        if not 0 <= i < len(OUT_SRC):
            raise ValueError("출력 소스 번호는 0~76 입니다.")
        return i
    k = " ".join(str(ref).upper().replace("MIXBUS", "BUS").replace("DIRECTOUT", "").replace("DIRECT", "").split())
    if k.startswith("MIX") and k[3:].strip().isdigit():
        k = "BUS " + k[3:].strip()
    k = k.replace("MC", "M/C").replace("MAINL", "MAIN L").replace("MAINR", "MAIN R")
    for pre in ("BUS", "MATRIX", "CH", "AUX", "FX"):                       # 'BUS5' → 'BUS 5'
        if k.startswith(pre) and len(k) > len(pre) and k[len(pre)] != " ":
            k = pre + " " + k[len(pre):]
    if k in ("MIX", "LEFT", "LR", "L"):
        k = "MAIN L"
    if k in OUT_SRC:
        return OUT_SRC.index(k)
    raise ValueError(f"알 수 없는 출력 소스: {ref}. 예: 'MAIN L', 'MAIN R', 'BUS 5', 'MATRIX 2', 'CH 7', 'AUX 3', 'FX 2L', 'MONITOR L', 'OFF'")


# ---- Scene Safes: 8묶음 (문서 /-show/showfile/scene/NNN/safes, bit 1 = 값 1)
SAFES = [("talkback", "토크백", "TB 마이크 설정, A/B 레벨·목적지"),
         ("effects", "이펙트", "FX 엔진·소스·파라미터"),
         ("buses", "믹스 버스", "믹스 버스 채널 값"),
         ("channels", "채널 처리", "채널 1~32, Aux 1~8, FX 리턴의 값(페이더·EQ·다이내믹스)"),
         ("config", "설정", "모니터/솔로, DP48, 채널 링크, 뮤트 그룹, 오실레이터, 사용자 지정 컨트롤, USB 녹음기, 오토믹스"),
         ("preamp", "프리앰프(HA)", "채널 HPF·트림·위상 반전·헤드앰프 게인·48V 팬텀"),
         ("outpatch", "출력 패치", "출력 단자 배정, AUX·P16·AES 패치, USB 녹음기 소스"),
         ("routing", "라우팅 I/O", "라우팅 뱅크, 녹음/재생")]
