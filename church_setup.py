"""교회 표준 채널 배치(첫 설정 마법사) 목록과 계획 만들기.

채널 번호는 '고정 칸'입니다. 오늘 쓰지 않는 악기가 있어도 번호는 그대로 비워 두기 때문에,
편성이 바뀌어도 같은 번호에 같은 악기가 있어 Scene·기준 비교가 어긋나지 않습니다.

★배치 변경(전자드럼 반영): 예전의 어쿠스틱 드럼 5칸(킥·스네어·하이햇·탐·오버헤드, 1~5번)을 전자드럼 2칸
(드럼L=1번, 드럼R=2번)으로 바꿨습니다. 그 뒤 칸은 모두 3칸씩 앞으로 당겨졌습니다(베이스=3번 … 영상R=21번).
이미 예전 배치로 이름을 붙인 콘솔은 당겨진 번호에 옛 이름이 남아 있어, '덮어쓰기'를 고르지 않으면 '건너뜀(이미 다른 이름)'으로 나옵니다.
"""

# (키, 표시 이름, 묶음)  — 순서가 곧 채널 번호(1번부터)
SLOTS = [
    ("drumL", "드럼L", "band"), ("drumR", "드럼R", "band"),      # 전자드럼 L/R (예전 어쿠스틱 드럼 5칸을 대체)
    ("bass", "베이스", "band"), ("egtr1", "일렉1", "band"), ("egtr2", "일렉2", "band"),
    ("agtr", "어쿠스틱", "band"), ("keyl", "건반L", "band"), ("keyr", "건반R", "band"),
    ("pianol", "피아노L", "band"), ("pianor", "피아노R", "band"),
    ("leader", "인도자", "vocal"), ("sing1", "싱어1", "vocal"), ("sing2", "싱어2", "vocal"),
    ("sing3", "싱어3", "vocal"), ("sing4", "싱어4", "vocal"),
    ("pastor", "설교", "speech"), ("mc", "사회자", "speech"), ("hand1", "핸드1", "speech"), ("hand2", "핸드2", "speech"),
    ("medial", "영상L", "media"), ("mediar", "영상R", "media"),
]
GROUPS = {"band": ("밴드", "악기 전체"), "vocal": ("보컬", "인도자·싱어"), "speech": ("말씀", "설교·사회·광고 마이크"), "media": ("영상", "영상·음원")}
# X32/M32 의 DCA 번호 (묶음별 1개). WING 은 DCA 설정 방식이 달라 건드리지 않음
DCA_OF = {"band": 1, "vocal": 2, "speech": 3, "media": 4}
# 빠른 선택
PRESETS = {
    "small": ("소규모(어쿠스틱·건반·보컬)", ["agtr", "keyl", "keyr", "leader", "sing1", "sing2", "pastor", "hand1"]),
    "band": ("풀밴드", ["drumL", "drumR", "bass", "egtr1", "egtr2", "agtr", "keyl", "keyr", "leader", "sing1", "sing2", "sing3", "pastor", "hand1", "medial", "mediar"]),
    "speech": ("설교·행사만", ["pastor", "mc", "hand1", "hand2", "medial", "mediar"]),
}


def catalog():
    return {"slots": [{"key": k, "name": n, "group": g, "channel": i + 1} for i, (k, n, g) in enumerate(SLOTS)],
            "groups": {g: {"name": v[0], "desc": v[1], "dca": DCA_OF[g]} for g, v in GROUPS.items()},
            "presets": {k: {"name": v[0], "keys": v[1]} for k, v in PRESETS.items()}}


def chosen_slots(keys):
    keys = set(keys or [])
    bad = keys - {k for k, _, _ in SLOTS}
    if bad:
        raise ValueError(f"알 수 없는 항목: {', '.join(sorted(bad))}")
    return [(i + 1, k, n, g) for i, (k, n, g) in enumerate(SLOTS) if k in keys]
