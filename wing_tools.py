"""AI 가 사용할 수 있는 WING 조작 도구들 (정의 + 실행)."""

import json
import math
import time

import safety
from wing_osc import WingClient, number_of, text_of

LIMITS = {"ch": 40, "aux": 8, "bus": 16, "main": 4, "mtx": 8, "dca": 16}
KIND_KO = {"ch": "채널", "aux": "AUX", "bus": "버스", "main": "메인", "mtx": "매트릭스", "dca": "DCA"}
MAX_RAISE_DB = safety.MAX_RAISE_DB  # 한 번에 이보다 크게 올리려면 사용자 확인 필요 (정본: safety.py)

KIND_ENUM = list(LIMITS.keys())

TOOLS = [
    {
        "name": "list_strips",
        "description": "채널/버스 등의 목록과 이름, 페이더(dB), 뮤트 상태를 봅니다. "
                       "어떤 채널이 어떤 악기인지, 어떤 버스가 어떤 모니터인지 알아낼 때 먼저 사용하세요. "
                       "이름이 비어 있고 페이더가 -144 인 항목은 생략됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {"kind": {"type": "string", "enum": KIND_ENUM, "description": "ch=입력 채널, bus=버스(모니터 믹스 등), main=메인, dca, aux, mtx"}},
            "required": ["kind"],
        },
    },
    {
        "name": "get_monitor_mix",
        "description": "특정 버스(모니터 스피커/인이어 믹스)에 어떤 채널이 얼마나 보내지고 있는지 봅니다.",
        "input_schema": {
            "type": "object",
            "properties": {"bus": {"type": "integer", "minimum": 1, "maximum": 16}},
            "required": ["bus"],
        },
    },
    {
        "name": "set_send",
        "description": "입력 채널 소리를 버스(모니터)로 보내는 양을 설정합니다. "
                       "모니터에 어떤 악기 소리가 나오게 하려면 on=true 와 level_db 를 함께 설정하세요. "
                       "level_db 는 -144(소리 없음)~+10 dB, 0 dB 가 기준(유니티)입니다. 처음 넣을 때는 -10 dB 정도에서 시작하는 것이 안전합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "bus": {"type": "integer", "minimum": 1, "maximum": 16},
                "on": {"type": "boolean", "description": "센드 켜기/끄기 (바꾸지 않으려면 생략)"},
                "level_db": {"type": "number", "description": "센드 레벨 dB (바꾸지 않으려면 생략)"},
                "confirmed": {"type": "boolean", "description": "사용자가 큰 변경을 확인했으면 true"},
            },
            "required": ["channel", "bus"],
        },
    },
    {
        "name": "get_channel_detail",
        "description": "한 입력 채널의 자세한 설정을 봅니다: 입력 연결(스테이지박스 번호), 프리앰프 게인, +48V, TRIM, 로우컷·하이컷, "
                       "게이트, 6밴드 EQ(로우·1~4·하이: 게인/주파수/Q), 컴프(문턱·비율·보충게인), 인서트 이펙트. "
                       "콘솔 HOME 화면 내용을 설명하거나 소리를 다듬기 전에 먼저 사용하세요.",
        "input_schema": {"type": "object", "properties": {"channel": {"type": "integer", "minimum": 1, "maximum": 40}}, "required": ["channel"]},
    },
    {
        "name": "voice_eq_preset",
        "description": "마이크 채널에 목소리 EQ 프리셋(시작점)을 적용합니다. 성별·나이·마이크 종류·용도에 맞춰 로우컷과 EQ를 한 번에 맞춥니다. "
                       "사용자가 '목사님 핀마이크를 60대 남성에 맞춰 줘', '여성 찬양 보컬 EQ 잡아 줘'처럼 말하면 쓰세요. "
                       "모르는 항목(나이·마이크 종류 등)은 짐작하지 말고 물어보거나, 말씀 목적이면 use=speech로 하세요. "
                       "preview_only=true 로 먼저 바뀔 내용을 보여 줄 수 있습니다. 적용 뒤에는 실제로 들어 보고 voice_eq_tweak 으로 다듬으라고 안내하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "gender": {"type": "string", "enum": ["male", "female", "child"]},
                "age": {"type": "string", "enum": ["young", "middle", "senior"], "description": "young=20~30대, middle=40~50대, senior=60대 이상 (어린이는 young)"},
                "mic": {"type": "string", "enum": ["handheld", "lapel", "headset", "stand"], "description": "핸드, 핀(옷깃), 헤드셋, 강대상·스탠드"},
                "use": {"type": "string", "enum": ["speech", "sing"], "description": "speech=말씀·설교·기도, sing=찬양"},
                "preview_only": {"type": "boolean"},
            },
            "required": ["channel", "gender", "age"],
        },
    },
    {
        "name": "tone_preset",
        "description": "채널에 톤 프리셋(로우컷·EQ·컴프)을 적용합니다. 다음 중 하나를 지정하세요.\n"
                       "- preset: 악기 프리셋 kick, snare, tom, overhead, bass, egtr(일렉), agtr(어쿠스틱), keys(피아노·건반), pad(신디 패드·오르간), "
                       "choir(성가대·그룹 마이크), playback(MR·영상), flat(평평하게 초기화). 또는 우리 교회가 저장한 톤 이름\n"
                       "- from_channel: 그 채널의 지금 톤을 그대로 복사\n"
                       "목소리(설교·보컬)에는 voice_eq_preset 을 쓰세요. preview_only=true 로 먼저 바뀔 내용을 보여 줄 수 있고, "
                       "되돌리기는 voice_eq_tweak(undo=true).",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "preset": {"type": "string"},
                "from_channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "preview_only": {"type": "boolean"},
            },
            "required": ["channel"],
        },
    },
    {
        "name": "comp_preset",
        "description": "채널 컴프(크기를 고르게 하는 장치)를 용도별 시작값으로 맞춥니다. preset: speech(말씀·설교·기도), vocal(찬양 보컬), "
                       "gentle(살짝 자연스럽게), choir(성가대·그룹), agtr(어쿠스틱 기타), bass(베이스), kick(킥·드럼), limit(갑자기 큰 소리 막기). "
                       "컴프 종류가 COMP(기본)일 때만 됩니다. preview_only=true 로 먼저 보여 줄 수 있고, 되돌리기는 voice_eq_tweak(undo=true).",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "preset": {"type": "string", "enum": ["speech", "vocal", "gentle", "choir", "agtr", "bass", "kick", "limit"]},
                "preview_only": {"type": "boolean"},
            },
            "required": ["channel", "preset"],
        },
    },
    {
        "name": "comp_tweak",
        "description": "들어 본 느낌대로 컴프를 조금 다듬습니다. kind: uneven(크기가 들쭉날쭉 → 더 누름), squashed(눌려서 답답 → 덜 누름), "
                       "quiet(작아짐 → 보충 게인 +1), pumping(출렁거림 → 릴리즈 느리게), dull(첫소리가 죽음 → 어택 느리게), "
                       "peaks(갑자기 튀는 소리 → 어택 빠르게·비율 올림). 한 번에 하나씩, 들어 보고 반복하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "kind": {"type": "string", "enum": ["uneven", "squashed", "quiet", "pumping", "dull", "peaks"]},
            },
            "required": ["channel", "kind"],
        },
    },
    {
        "name": "set_dyn_raw",
        "description": "76LA 같은 빈티지 컴프 모델의 세부값을 바꿉니다(get_channel_detail 의 컴프 '세부값' 이름 그대로). "
                       "예: 76LA 의 in(높일수록 많이 누름), out(출력), att, rel. 작은 폭으로 바꾸세요.",
        "input_schema": {
            "type": "object",
            "properties": {"channel": {"type": "integer", "minimum": 1, "maximum": 40}, "param": {"type": "string"}, "value": {"type": "number"}},
            "required": ["channel", "param", "value"],
        },
    },
    {
        "name": "tone_save",
        "description": "채널의 지금 톤(로우컷·EQ·컴프)을 이름 붙여 '우리 교회 톤'으로 저장합니다. 같은 이름이면 덮어씁니다. "
                       "저장한 톤은 tone_preset 의 preset 에 이름으로 쓸 수 있습니다.",
        "input_schema": {
            "type": "object",
            "properties": {"channel": {"type": "integer", "minimum": 1, "maximum": 40}, "name": {"type": "string"}},
            "required": ["channel", "name"],
        },
    },
    {
        "name": "voice_eq_tweak",
        "description": "들어 본 느낌대로 목소리 EQ를 조금(1~1.5 dB) 다듬습니다. kind: "
                       "muddy=먹먹해요, clear=말이 잘 안 들려요(또렷하게), harsh=쏘아요·치찰음, thin=얇아요(따뜻하게), "
                       "boomy=웅웅거려요(저음 많음), dull=어두워요(밝게), nasal=코맹맹이. 한 번에 하나씩, 들어 보고 반복하세요. "
                       "undo=true 로 마지막 목소리 EQ 변경(프리셋 또는 다듬기)을 되돌립니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "kind": {"type": "string", "enum": ["muddy", "clear", "harsh", "thin", "boomy", "dull", "nasal"]},
                "undo": {"type": "boolean"},
            },
            "required": ["channel"],
        },
    },
    {
        "name": "set_channel_param",
        "description": "입력 채널의 설정 하나를 바꿉니다. param 종류:\n"
                       "- gain: 프리앰프 게인 dB(스테이지박스 입력). 3 dB 넘게 올리면 확인 필요\n"
                       "- phantom: +48V 켜기(1)/끄기(0). 항상 사용자 확인 후 confirmed=true. 바꾸기 전 채널 뮤트를 권하세요\n"
                       "- trim: -18~18 dB / invert: 위상 반전 0·1\n"
                       "- lc, hc: 로우컷/하이컷 켜기 0·1 / lcf, hcf: 주파수 Hz\n"
                       "- gate_on: 게이트 슬롯 켜기 0·1 (이 콘솔은 게이트 슬롯에 디에서 등 다른 처리기가 들어 있을 수 있음)\n"
                       "- eq_on: EQ 켜기 0·1 / eq_<밴드><g|f|q>: 밴드는 l(로우),1,2,3,4,h(하이). 예: eq_2g=-3 (2번 밴드 3 dB 깎기), eq_2f=400 (주파수), eq_2q=2. 6 dB 넘게 부스트하면 확인 필요\n"
                       "- dyn_on, dyn_thr(문턱 dB), dyn_ratio(비율), dyn_gain(보충 게인 dB), dyn_att(어택 ms), dyn_rel(릴리즈 ms): 컴프 종류가 COMP일 때\n"
                       "- preins_on, postins_on: 인서트 이펙트 켜기 0·1\n"
                       "하울링 대처는 EQ를 '깎는' 방향(음수 게인)으로, 작은 폭부터 하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "param": {"type": "string"},
                "value": {"type": "number"},
                "confirmed": {"type": "boolean"},
            },
            "required": ["channel", "param", "value"],
        },
    },
    {
        "name": "get_routing",
        "description": "콘솔 ROUTING 정보를 봅니다: 각 채널이 어느 입력 단자(예: AES50 A 16번 = 스테이지박스 16번)에서 오는지, "
                       "각 버스·메인·매트릭스가 어느 출력 단자(스테이지박스 출력, 본체 출력, USB 등)로 나가는지, 녹음용 출력. "
                       "'모니터 소리가 어디로 나가?', '이 마이크는 몇 번에 꽂혀 있어?' 같은 질문에 사용.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "set_channel_input",
        "description": "채널의 입력 단자를 바꿉니다(ROUTING → CHANNELS). 예: 채널 1을 AES50 A 20번으로. group: A/B/C(AES50 스테이지박스), LCL(본체 입력), AUX, USB, SC, AES, CRD, MOD. "
                       "소리가 바로 바뀌거나 끊길 수 있으므로 먼저 confirmed 없이 호출해 바뀔 내용을 받고, 사용자에게 보여준 뒤 동의하면 confirmed=true 로 다시 호출하세요.",
        "input_schema": {
            "type": "object",
            "properties": {"channel": {"type": "integer", "minimum": 1, "maximum": 40}, "group": {"type": "string"},
                           "number": {"type": "integer", "minimum": 1}, "confirmed": {"type": "boolean"}},
            "required": ["channel", "group", "number"],
        },
    },
    {
        "name": "set_output_routing",
        "description": "출력 단자에 무엇을 내보낼지 바꿉니다(ROUTING → OUTPUTS). 예: 버스 8(MONITOR)을 AES50 A 3-4번으로(stereo=true면 두 칸 L/R). "
                       "source: bus, main, mtx, off(끄기). output_group: LCL, AUX, A, B, C, AES, SC, USB, CRD, MOD, REC. "
                       "그 단자에 원래 연결된 것은 덮어써집니다. 먼저 confirmed 없이 호출해 바뀔 내용을 받고, 사용자 동의 후 confirmed=true.",
        "input_schema": {
            "type": "object",
            "properties": {"output_group": {"type": "string"}, "output_number": {"type": "integer", "minimum": 1},
                           "source": {"type": "string", "enum": ["bus", "main", "mtx", "off"]},
                           "source_number": {"type": "integer", "minimum": 1}, "stereo": {"type": "boolean"},
                           "confirmed": {"type": "boolean"}},
            "required": ["output_group", "output_number", "source"],
        },
    },
    {
        "name": "undo_routing",
        "description": "가장 최근의 라우팅 변경(입력 또는 출력)을 이전 상태로 되돌립니다.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_effects",
        "description": "이펙트 랙(EFFECTS 화면)의 종류, 섞는 양(%), 어느 채널·버스에 인서트되어 있는지 봅니다(WING 16칸, X32/M32 8칸).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "set_effect_param",
        "description": "이펙트 슬롯(1~16)의 세부 설정 하나를 바꿉니다. 예: 리버브 잔향 길이 dcy=2.0(초), 디에서 hi=25, 리미터 sqz=15. "
                       "설정 이름과 지금 값은 list_effects 결과의 '설정' 목록에서 확인하세요(이펙트 종류마다 다름). 조금씩 바꾸세요. "
                       "X32/M32 는 슬롯 1~8, param 은 설정 번호(예: '2') 또는 영문 이름('Decay'), value 는 실제 단위 값(문서 범위 안).",
        "input_schema": {
            "type": "object",
            "properties": {"slot": {"type": "integer", "minimum": 1, "maximum": 16}, "param": {"type": "string"}, "value": {"type": "number"}},
            "required": ["slot", "param", "value"],
        },
    },
    {
        "name": "set_effect_mix",
        "description": "이펙트 슬롯(1~16)의 섞는 양(원음 대비 효과음, 0~100%)을 바꿉니다. 리버브가 너무 많다/적다 같은 요청에 사용.",
        "input_schema": {
            "type": "object",
            "properties": {"slot": {"type": "integer", "minimum": 1, "maximum": 16}, "mix_percent": {"type": "number"}},
            "required": ["slot", "mix_percent"],
        },
    },
    {
        "name": "list_scenes",
        "description": "저장된 '예배 순서' 버튼(예: 찬양, 설교, 기도회) 목록과, 각 순서가 지금 콘솔 상태와 몇 군데 다른지 봅니다.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "save_scene",
        "description": "지금 콘솔 상태를 '예배 순서' 버튼으로 저장합니다(같은 이름이 있으면 덮어씀). 기본으로 채널 뮤트와 채널 페이더만 담습니다. "
                       "모니터 센드는 예배 중 맞춘 모니터를 덮어쓸 수 있어 사용자가 원할 때만 포함하세요. MAIN 뮤트는 담지 않습니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "예: 찬양, 설교, 기도회, 광고 영상"},
                "include_monitor_sends": {"type": "boolean"},
                "include_main_sends": {"type": "boolean", "description": "CENTER·YOUTUBE 등 메인 출력 센드 포함"},
                "include_bus_masters": {"type": "boolean", "description": "모니터(버스) 전체 볼륨·뮤트 포함"},
                "lineup": {"type": "string", "description": "편성 이름표(선택): 풀밴드, 어쿠스틱, 특송, 설교 등"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "set_channel_name",
        "description": "입력 채널의 이름을 바꿉니다(예: 7번 → '일렉1'). X32/M32 는 12자까지. 이전 이름을 알려 주니 틀리면 다시 바꾸면 됩니다.",
        "input_schema": {"type": "object", "properties": {"channel": {"type": "integer", "minimum": 1, "maximum": 40}, "name": {"type": "string"}}, "required": ["channel", "name"]},
    },
    {
        "name": "plan_setup",
        "description": "교회 표준 채널 배치(첫 설정)를 미리 보여 줍니다(콘솔은 바꾸지 않음). items 는 쓰는 악기·마이크 키: drumL,drumR,bass,egtr1,egtr2,agtr,keyl,keyr,pianol,pianor,leader,sing1,sing2,sing3,sing4,pastor,mc,hand1,hand2,medial,mediar. "
                       "번호는 고정(드럼L=1, 드럼R=2, 베이스=3 … 영상R=21)이라 안 쓰는 칸은 비워 둡니다. 이미 다른 이름이 있는 채널은 overwrite=true 일 때만 덮어씁니다.",
        "input_schema": {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "string"}}, "overwrite": {"type": "boolean"}}, "required": ["items"]},
    },
    {
        "name": "apply_setup",
        "description": "plan_setup 대로 채널 이름을 붙이고(X32/M32 는 밴드·보컬·말씀·영상 DCA 도 배정) 적용합니다. 채널 이름이 한꺼번에 바뀌므로 사용자에게 계획을 보여 주고 확인받은 뒤 confirmed=true. undo_setup 으로 되돌립니다. 게인·페이더·소리는 건드리지 않습니다.",
        "input_schema": {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "string"}}, "overwrite": {"type": "boolean"}, "confirmed": {"type": "boolean"}}, "required": ["items"]},
    },
    {
        "name": "undo_setup",
        "description": "직전 apply_setup 으로 바뀐 채널 이름과 DCA 배정을 되돌립니다.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "suggest_scene",
        "description": "지금 콘솔(켜져 있는 채널)과 가장 닮은 저장된 '예배 순서'를 찾아 순위로 알려 줍니다(콘솔은 바꾸지 않음). 인도자·악기 편성이 바뀐 날 어떤 순서에서 시작할지 고를 때 사용.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "soundcheck_judge",
        "description": "사운드체크에서 잰 채널의 최대 입력 레벨(peak, dBFS)을 보고 게인이 적정인지 판단하고 조정량을 제안합니다(콘솔은 바꾸지 않음). 말하거나 연주하는 동안의 최댓값을 넣으세요. 적정은 -14~-6 dB 입니다.",
        "input_schema": {"type": "object", "properties": {"channel": {"type": "integer", "minimum": 1, "maximum": 40}, "peak_db": {"type": "number"}}, "required": ["channel", "peak_db"]},
    },
    {
        "name": "compare_scene",
        "description": "저장된 '예배 순서'(기준)와 지금 콘솔 상태를 비교해 달라진 곳을 큰 차이부터 알려 줍니다(콘솔은 바꾸지 않음). 인도자·악기 편성이 바뀐 날 '기준과 뭐가 다른지' 물을 때 사용. "
                       "기준에 없던 새 채널, 안 쓰게 된 채널도 알려 줍니다. tolerance_db 이내 차이는 무시(기본 1).",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "tolerance_db": {"type": "number"}}, "required": ["name"]},
    },
    {
        "name": "recall_scene",
        "description": "저장된 '예배 순서'로 콘솔을 전환합니다(페이더는 1초 동안 부드럽게). 사용자가 그 순서로 바꾸라고 분명히 요청했을 때만 쓰세요. "
                       "무엇이 바뀌는지만 보려면 preview_only=true. 레벨을 한 번에 10 dB 넘게 올리는 항목이 있으면 확인을 요구하니, 오류에 든 바뀔 내용을 사용자에게 그대로 보여 주고 동의받은 뒤 오류에 적힌 confirm_token 값을 붙여 다시 호출하세요(그 사이 콘솔이 바뀌면 새 토큰이 나옵니다).",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "preview_only": {"type": "boolean"}, "confirm_token": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "get_main_mix",
        "description": "메인 출력(main 1~4, 예: MAIN, CENTER, YOUTUBE)에 각 채널이 얼마나 들어가는지 봅니다. "
                       "채널마다 켜짐 여부, 채널 페이더, 메인 센드 레벨, 실제 크기(페이더+센드)를 돌려줍니다. "
                       "set_main_send 로 조절하기 전에 현재 값을 확인할 때 사용하세요.",
        "input_schema": {
            "type": "object",
            "properties": {"main": {"type": "integer", "minimum": 1, "maximum": 4}},
            "required": ["main"],
        },
    },
    {
        "name": "set_main_send",
        "description": "입력 채널을 메인 출력(main 2~4: 예: CENTER, YOUTUBE 방송)으로 보내는 양을 설정합니다. "
                       "실제 크기는 채널 페이더 + 이 값입니다. main 1(MAIN 예배당)의 크기는 채널 페이더(set_fader)로 조절하세요. "
                       "메인 번호와 이름은 list_strips(kind=main) 으로 확인하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "main": {"type": "integer", "minimum": 1, "maximum": 4},
                "on": {"type": "boolean", "description": "이 메인으로 보내기 켜기/끄기 (바꾸지 않으려면 생략)"},
                "level_db": {"type": "number", "description": "보내는 양 dB, -144~+10, 0 이 기준 (바꾸지 않으려면 생략)"},
                "confirmed": {"type": "boolean"},
            },
            "required": ["channel", "main"],
        },
    },
    {
        "name": "set_fader",
        "description": "페이더를 지정한 dB 로 맞춥니다(-144~+10). 상대적으로 조금 올리고 내릴 때는 adjust_fader 를 쓰세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": KIND_ENUM},
                "index": {"type": "integer", "minimum": 1},
                "db": {"type": "number"},
                "confirmed": {"type": "boolean", "description": "사용자가 큰 변경을 확인했으면 true"},
            },
            "required": ["kind", "index", "db"],
        },
    },
    {
        "name": "adjust_fader",
        "description": "페이더를 현재 값에서 delta_db 만큼 올리거나 내립니다(예: +3, -2).",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": KIND_ENUM},
                "index": {"type": "integer", "minimum": 1},
                "delta_db": {"type": "number"},
                "confirmed": {"type": "boolean"},
            },
            "required": ["kind", "index", "delta_db"],
        },
    },
    {
        "name": "set_mute",
        "description": "뮤트를 켜거나 끕니다. 메인(main) 뮤트는 예배 전체 소리가 끊기므로 반드시 사용자 확인 후 confirmed=true 로 호출하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": KIND_ENUM},
                "index": {"type": "integer", "minimum": 1},
                "muted": {"type": "boolean"},
                "confirmed": {"type": "boolean"},
            },
            "required": ["kind", "index", "muted"],
        },
    },
    {
        "name": "set_low_cut",
        "description": "입력 채널의 로우컷(HPF)을 켜고 주파수(Hz, 20~2000)를 설정합니다. 보컬·말소리의 웅웅거림, 무대 진동 소음, 저역 하울링에 사용합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 40},
                "on": {"type": "boolean"},
                "freq_hz": {"type": "number"},
            },
            "required": ["channel", "on"],
        },
    },
    {
        "name": "get_dca_assignments",
        "description": "(X32/M32 전용) DCA 1~8 에 어떤 입력 채널이 묶여 있는지 봅니다. DCA 이름·페이더·뮤트는 list_strips(kind=dca) 와 set_fader/set_mute 로 다루세요.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "set_dca_assign",
        "description": "(X32/M32 전용) 입력 채널을 DCA 에 넣거나 뺍니다. 다른 DCA 배정은 그대로 둡니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "integer", "minimum": 1, "maximum": 32},
                "dca": {"type": "integer", "minimum": 1, "maximum": 8},
                "member": {"type": "boolean", "description": "true = DCA 에 넣기, false = 빼기"},
            },
            "required": ["channel", "dca", "member"],
        },
    },
    {
        "name": "list_console_scenes",
        "description": "(X32/M32 전용) 콘솔 안에 저장된 Scene(0~99) 중 이름이 있는 것을 봅니다. 이 프로그램의 '예배 순서' 버튼(list_scenes)과는 별개입니다.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "recall_console_scene",
        "description": "(X32/M32 전용) 콘솔 안에 저장된 Scene 을 불러옵니다. 페이더·뮤트·이펙트 등 콘솔 상태 전체가 바뀔 수 있으므로 "
                       "사용자에게 어떤 Scene 인지 확인받은 뒤 confirmed=true 로 호출하세요. 콘솔의 Scene Safe 로 보호된 항목은 바뀌지 않습니다.",
        "input_schema": {
            "type": "object",
            "properties": {"index": {"type": "integer", "minimum": 0, "maximum": 99}, "confirmed": {"type": "boolean"}},
            "required": ["index"],
        },
    },
    {
        "name": "get_meters",
        "description": "지금 소리 크기(미터)를 봅니다. 소리가 나는 입력 채널, 버스, 메인의 레벨(dBFS, 0 이 최대)과 "
                       "0 에 가까워 찌그러질 위험(클립)이 있는 곳을 알려 줍니다. '소리가 안 들어와요', '어느 마이크가 너무 커요'에 쓰세요.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_rta",
        "description": "RTA(주파수별 소리 크기)를 봅니다. 어느 대역이 튀는지 보고 하울링 주파수를 짐작할 때 씁니다. "
                       "콘솔에서 RTA 입력으로 고른 신호가 대상입니다.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "detect_feedback",
        "description": "하울링(삐-소리)이 나는 주파수를 찾습니다. 약 1.5초 동안 RTA 를 여러 번 읽어 한 대역이 계속 솟아 있는지 봅니다. "
                       "콘솔에서 RTA 입력을 '메인 LR' 로 골라 둔 상태여야 정확합니다. 소리가 한창 날 때 부르세요. 찾기만 하고 아무것도 바꾸지 않습니다.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "apply_feedback_notch",
        "description": "하울링 주파수를 메인 LR 의 비어 있는 EQ 밴드로 좁게 깎습니다(노치). 메인 소리가 바뀌므로 반드시 "
                       "사용자에게 주파수와 깎는 양을 알리고 확인받은 뒤 confirmed=true 로 호출하세요. 3~9 dB 정도만 깎고, 계속 나면 한 번 더 깎습니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "freq_hz": {"type": "number", "minimum": 20, "maximum": 20000},
                "cut_db": {"type": "number", "minimum": 1, "maximum": 12, "description": "깎는 양(dB), 기본 6"},
                "q": {"type": "number", "minimum": 1, "maximum": 10, "description": "폭(Q) — 클수록 좁게 깎음, 기본 8"},
                "confirmed": {"type": "boolean"},
            },
            "required": ["freq_hz"],
        },
    },
    {
        "name": "undo_feedback_notch",
        "description": "방금 apply_feedback_notch 로 건 노치를 원래대로 되돌립니다.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_output_patch",
        "description": "(X32/M32 전용) 출력 단자가 무엇을 내보내고 있는지 봅니다. group: main(XLR OUT 1~16), aux(AUX OUT 1~6), p16(P16 1~16), aes(AES/EBU 1~2), rec(USB 녹음 1~2). 생략하면 전부.",
        "input_schema": {"type": "object", "properties": {"group": {"type": "string", "enum": ["main", "aux", "p16", "aes", "rec"]}}},
    },
    {
        "name": "set_output_patch",
        "description": "(X32/M32 전용) 출력 단자가 내보낼 신호를 바꿉니다. source 예: 'MAIN L', 'MAIN R', 'M/C', 'BUS 5', 'MATRIX 2', 'CH 7'(채널 직접 출력), 'AUX 3', 'FX 2L', 'MONITOR L', 'TALKBACK', 'OFF'. "
                       "잘못 바꾸면 PA·모니터 소리가 끊기거나 엉뚱한 곳으로 나가므로 사용자 확인 후 confirmed=true 로 호출하세요. 직전 상태는 undo_routing 으로 되돌립니다. position 은 선택(예: POST, PRE).",
        "input_schema": {"type": "object", "properties": {"group": {"type": "string", "enum": ["main", "aux", "p16", "aes", "rec"]},
                                                          "number": {"type": "integer", "minimum": 1, "maximum": 16}, "source": {"type": "string"},
                                                          "position": {"type": "string"}, "confirmed": {"type": "boolean"}},
                         "required": ["group", "number", "source"]},
    },
    {
        "name": "save_console_scene",
        "description": "(X32/M32 전용) 지금 콘솔 상태를 콘솔 안의 Scene 칸(1~99)에 저장합니다. 이미 있는 Scene 에 저장하면 덮어쓰므로 사용자 확인 후 confirmed=true. Scene 0 은 공장 기준이라 저장하지 않습니다.",
        "input_schema": {"type": "object", "properties": {"index": {"type": "integer", "minimum": 1, "maximum": 99}, "name": {"type": "string"}, "note": {"type": "string"}, "confirmed": {"type": "boolean"}}, "required": ["index", "name"]},
    },
    {
        "name": "get_scene_safes",
        "description": "(X32/M32 전용) 콘솔 Scene 의 Scene Safes(불러올 때 바뀌지 않게 보호하는 묶음)를 봅니다. 묶음: talkback, effects, buses, channels, config, preamp, outpatch, routing.",
        "input_schema": {"type": "object", "properties": {"index": {"type": "integer", "minimum": 1, "maximum": 99}}, "required": ["index"]},
    },
    {
        "name": "set_scene_safes",
        "description": "(X32/M32 전용) 콘솔 Scene 의 Scene Safes 를 정합니다. groups 에 넣은 묶음만 보호(=Scene 을 불러와도 그 부분은 안 바뀜)되고 나머지는 해제됩니다. "
                       "예: 예배 중 믹스는 그대로 두고 이펙트만 바꾸려면 channels, buses 를 넣습니다. 소리에는 바로 영향이 없고 이후 Scene 호출에 영향을 줍니다.",
        "input_schema": {"type": "object", "properties": {"index": {"type": "integer", "minimum": 1, "maximum": 99},
                                                          "groups": {"type": "array", "items": {"type": "string", "enum": ["talkback", "effects", "buses", "channels", "config", "preamp", "outpatch", "routing"]}}},
                         "required": ["index", "groups"]},
    },
    {
        "name": "set_effect_type",
        "description": "(X32/M32 전용) 이펙트 슬롯(1~8)의 종류를 바꿉니다(예: HALL, PLAT, DLY, GEQ). 슬롯의 설정이 모두 그 종류의 기본값으로 바뀌어 "
                       "지금 소리가 크게 달라질 수 있으니, 사용자에게 확인을 받은 뒤 confirmed=true 로 호출하세요. 슬롯 1~4 는 리버브·딜레이·모듈레이션 등 전체, 5~8 은 EQ·컴프 등 인서트용 일부만 가능합니다.",
        "input_schema": {"type": "object", "properties": {"slot": {"type": "integer", "minimum": 1, "maximum": 8}, "type": {"type": "string"}, "confirmed": {"type": "boolean"}}, "required": ["slot", "type"]},
    },
    {
        "name": "sends_on_fader",
        "description": "(X32/M32 전용) 콘솔의 'Sends on Fader' 모드를 켜거나 끄고, 지금 상태를 봅니다. 켜면 콘솔 채널 페이더가 선택한 버스로 가는 센드 크기를 조절합니다. "
                       "소리는 바뀌지 않지만 콘솔 페이더의 역할이 바뀌므로, 켠 사람에게 끄는 것도 알려 주세요. 어느 버스를 볼지는 콘솔에서 고릅니다. on 을 생략하면 상태만 봅니다.",
        "input_schema": {"type": "object", "properties": {"on": {"type": "boolean"}}},
    },
]


class ToolError(Exception):
    pass


class NeedConfirm(ToolError):
    """큰 폭 증가 - 사용자 확인 필요. token: 사용자가 본 바뀔 내용의 지문 — 확인할 때 이 값을 같이 보내야 한다(그 사이 콘솔이 바뀌면 지문이 달라져 다시 확인)."""
    token = None


class IncompatibleScene(ToolError):
    """저장된 씬이 지금 연결된 콘솔 종류에 없는 채널·버스 등을 담고 있다(다른 기종용). 목록에는 보이되 적용은 거부한다."""


# 콘솔 값을 바꾸는 공개 메서드 — 화면 서버의 여러 요청·MCP 가 동시에 불러도 한 번에 하나씩 실행(safety.WRITE_LOCK).
# 읽기(미터·목록 등)는 잠그지 않아 장면을 부드럽게 내리는 동안에도 화면이 멈추지 않는다.
WRITE_METHODS = ("set_send", "set_fader", "adjust_fader", "set_mute", "set_low_cut", "set_main_send", "control", "set_channel_param",
                 "set_effect_param", "set_effect_mix", "set_effect_type", "set_channel_input", "set_output_routing", "undo_routing",
                 "apply_state", "set_channel_name", "apply_setup", "undo_setup", "save_scene", "recall_scene", "voice_eq_preset",
                 "voice_eq_tweak", "set_dyn_raw", "comp_preset", "comp_tweak", "tone_preset", "tone_save", "apply_feedback_notch",
                 "undo_feedback_notch", "set_channel_params", "set_dca_assign", "set_output_patch", "save_console_scene", "set_scene_safes",
                 "recall_console_scene", "sends_on_fader")


class WingTools:
    LIMITS = LIMITS
    NAME_MAX = 16          # 채널 이름 길이 상한(WING 16자 — 실물 콘솔로는 확인하지 못한 가정, 필요하면 이 값을 조정)
    family = "wing"

    def __init_subclass__(cls, **kw):      # X32Tools 처럼 같은 이름을 다시 정의한 쪽도 똑같이 잠근다
        super().__init_subclass__(**kw)
        safety.serialize_methods(cls, WRITE_METHODS)
    model_label = "WING"

    def __init__(self, client: WingClient):
        self.w = client

    # -------------------------------------------------- helpers
    def _check(self, kind, index):
        if kind not in LIMITS:
            raise ToolError(f"알 수 없는 종류: {kind}")
        if not 1 <= int(index) <= self.LIMITS[kind]:
            raise ToolError(f"{KIND_KO[kind]} 번호는 1~{self.LIMITS[kind]} 입니다.")
        return f"/{kind}/{int(index)}"

    def _num(self, address):
        return number_of(self.w.get(address))

    def _name(self, kind, index):
        """콘솔 화면에 표시되는 이름($name)을 우선 사용하고, 없으면 저장된 이름(name)."""
        paths = [f"/{kind}/{index}/name"] if kind == "dca" else [f"/{kind}/{index}/$name", f"/{kind}/{index}/name"]
        for p in paths:
            try:
                n = text_of(self.w.get(p)).strip()
            except TimeoutError:
                continue
            if n:
                return n
        return ""

    @staticmethod
    def _db(v):
        if v is None:
            return None
        return "-∞" if v <= -143.9 else round(float(v), 1)

    @staticmethod
    def _clamp(db):
        try:
            return safety.level_db(db)          # NaN·무한대는 거부 (clamp 하면 NaN 이 +10 dB 가 됨)
        except ValueError as e:
            raise ToolError(str(e))

    @staticmethod
    def _fin(v, what="값"):
        try:
            return safety.finite(v, what)
        except ValueError as e:
            raise ToolError(str(e))

    @staticmethod
    def _raw(v, what="값"):
        try:
            return safety.raw_value(v, what)
        except ValueError as e:
            raise ToolError(str(e))

    _reply_num = staticmethod(number_of)      # 쓰기 답에서 '실제 값'을 꺼내는 함수(OpenGate 가 씀)

    def _gate(self, plan=None):
        """콘솔에 '열기'(뮤트 풀기·센드/메인/DSP 켜기·레벨 올리기)를 쓰는 하나뿐인 관문(safety.OpenGate) — 내리기 확인과 소리 길 의존은 여기서만 판단한다."""
        return safety.OpenGate(self, plan, err=ToolError)

    # -------------------------------------------------- tools
    def list_strips(self, kind):
        out = []
        for i in range(1, self.LIMITS[kind] + 1):
            base = self._check(kind, i)
            name = self._name(kind, i)
            fdr = self._num(f"{base}/fdr")
            if not name and (fdr is None or fdr <= -143.9):
                continue
            mute = self._num(f"{base}/mute")
            out.append({"번호": i, "이름": name or "(이름 없음)", "페이더_dB": self._db(fdr), "뮤트": bool(mute)})
        return {"종류": KIND_KO[kind], "목록": out}

    def get_monitor_mix(self, bus):
        self._check("bus", bus)
        sends = []
        for ch in range(1, self.LIMITS["ch"] + 1):
            on = self._num(f"/ch/{ch}/send/{bus}/on")
            lvl = self._num(f"/ch/{ch}/send/{bus}/lvl")
            if on or (lvl is not None and lvl > -143.9):
                sends.append({"채널": ch, "이름": self._name("ch", ch) or "(이름 없음)",
                              "켜짐": bool(on), "레벨_dB": self._db(lvl),
                              "채널_뮤트": bool(self._num(f"/ch/{ch}/mute")),
                              "채널_페이더_dB": self._db(self._num(f"/ch/{ch}/fdr"))})
        return {"버스": bus, "버스이름": self._name("bus", bus), "들어가는_채널": sends,
                "버스_페이더_dB": self._db(self._num(f"/bus/{bus}/fdr")),
                "버스_뮤트": bool(self._num(f"/bus/{bus}/mute"))}

    def set_send(self, channel, bus, on=None, level_db=None, confirmed=False):
        self._check("ch", channel)
        self._check("bus", bus)
        if on is None and level_db is None:
            raise ToolError("on 또는 level_db 중 하나는 지정해야 합니다.")
        base = f"/ch/{channel}/send/{bus}"
        result = {"채널": channel, "채널이름": self._name("ch", channel),
                  "버스": bus, "버스이름": self._name("bus", bus)}
        gate = self._gate()
        closed_first = False
        if level_db is None:
            closed_first = self._close_first(gate, f"{base}/on", on, result, "센드")      # 레벨이 없으면 끄기만 — 바로 끄고 확인
        else:
            cur = self._num(f"{base}/lvl")
            target = self._clamp(level_db)
            if safety.raise_needs_confirm(cur, target) and not confirmed:
                raise ToolError(f"센드를 한 번에 {MAX_RAISE_DB:.0f} dB 넘게 올리는 변경입니다 "
                                f"(현재 {self._db(cur)} → {target} dB). 하울링 위험이 있으니 사용자에게 확인받은 뒤 confirmed=true 로 다시 호출하세요.")
            # 검증·승인이 다 끝난 뒤에만, 실제로 올리기 직전에 끄고 확인한다(round-10: 거부된 요청이 센드를 미리 끄지 않게. 끄기→확인→올리기 순서는 그대로)
            closed_first = self._close_first(gate, f"{base}/on", on, result, "센드")
            result["이전_레벨_dB"] = self._db(cur)
            ok, got = gate.lower(f"{base}/lvl", target, exact=True)      # 쓰고 읽어 확인(시간 초과도 미확인 → 재확인). 확인된(마지막) 값을 현재 레벨로 돌려준다
            result["현재_레벨_dB"] = self._db(got)
            if not ok:
                # 쓴 값이 확인되지 않았다: 켜기와 함께면 켜지 않고, 레벨만이어도 오류로 알리고 공유 실패로 기억한다(뒤따르는 켜기 요청이 막힘)
                raise ToolError(f"센드 레벨을 {target} dB 로 바꿨는데 콘솔이 {self._db(got)} 라고 답해 " + ("센드를 켜지 않았습니다" if on else "바뀌지 않았습니다")
                                + ". 콘솔 연결을 확인하고 다시 시도하세요.")
        if on is not None and not closed_first:
            result["켜짐"] = bool(number_of(gate.set(f"{base}/on", 1 if on else 0)))
        return result

    def _close_first(self, gate, addr, on, result, what, closed_value=0, key="켜짐"):
        """끄는 요청(on 이 거짓)이면 닫는 쓰기를 먼저 하고 읽어 확인한다. 확인되지 않으면 아무 레벨도 쓰지 않고 오류(그 자리는 공유 실패로 기억).
        돌려주는 값: 이미 닫았으면 True(뒤에서 다시 쓰지 않는다)."""
        if on is None or on:
            return False
        if not gate.close(addr, closed_value):
            raise ToolError(f"{what}을(를) 끄는 쓰기를 했는데 콘솔이 꺼졌다고 답하지 않아 레벨을 바꾸지 않았습니다 — 이 자리를 켜거나 올리지 않습니다. 콘솔 연결을 확인하고 다시 시도하세요.")
        result[key] = False if key == "켜짐" else True
        return True

    def set_fader(self, kind, index, db, confirmed=False):
        base = self._check(kind, index)
        cur = self._num(f"{base}/fdr")
        target = self._clamp(db)
        if safety.raise_needs_confirm(cur, target) and not confirmed:
            raise ToolError(f"페이더를 한 번에 {MAX_RAISE_DB:.0f} dB 넘게 올리는 변경입니다 "
                            f"(현재 {self._db(cur)} → {target} dB). 사용자에게 확인받은 뒤 confirmed=true 로 다시 호출하세요.")
        # 쓰고 읽어 확인(양쪽) — 안 먹었으면 오류로 알리고 그 자리를 공유 실패로 기억해 뒤따르는 뮤트 풀기를 막는다(adjust_fader 도 이 함수를 지난다)
        ok, new = self._gate().lower(f"{base}/fdr", target, exact=True, raise_timeout=True)      # 답 시간 초과는 그대로 던진다(MCP 가 쓰기를 다시 실행하지 않는 규칙, C12)
        if not ok:
            raise ToolError(f"{KIND_KO[kind]} {index} 페이더를 {target} dB 로 바꿨는데 콘솔이 {self._db(new)} 라고 답해 바뀌지 않았습니다 — 이 자리를 켜거나 뮤트를 풀지 않습니다. 콘솔 연결을 확인하고 다시 시도하세요.")
        return {"대상": f"{KIND_KO[kind]} {index}", "이름": self._name(kind, index),
                "이전_dB": self._db(cur), "현재_dB": self._db(new)}

    def adjust_fader(self, kind, index, delta_db, confirmed=False):
        base = self._check(kind, index)
        cur = self._num(f"{base}/fdr")
        if cur is None:
            raise ToolError("현재 페이더 값을 읽지 못했습니다.")
        delta = self._fin(delta_db, "조절량")
        # 꺼져 있던(-∞) 채널만 -60 dB 에서 시작(꺼진 채널 살리기). 그 밖에는 실제 현재 값에서 출발하고,
        # 확인이 필요한지는 set_fader 가 실제 레벨 차이로 판단한다(요청한 delta 크기만 보고 자동 확인하지 않음).
        start = -60.0 if (delta > 0 and cur <= safety.SILENCE_DB) else cur
        return self.set_fader(kind, index, start + delta, confirmed=confirmed)

    def set_mute(self, kind, index, muted, confirmed=False):
        base = self._check(kind, index)
        if kind == "main" and muted and not confirmed:
            raise ToolError("메인을 뮤트하면 예배당 전체 소리가 꺼집니다. 사용자에게 확인받은 뒤 confirmed=true 로 다시 호출하세요.")
        new = number_of(self._gate().set(f"{base}/mute", 1 if muted else 0))
        return {"대상": f"{KIND_KO[kind]} {index}", "이름": self._name(kind, index), "뮤트": bool(new)}

    def set_low_cut(self, channel, on, freq_hz=None):
        base = self._check("ch", channel)
        result = {"채널": channel, "이름": self._name("ch", channel)}
        if freq_hz is not None:
            f = safety.clamp(self._fin(freq_hz, "주파수"), 20.0, 2000.0)
            result["주파수_Hz"] = round(number_of(self.w.set(f"{base}/flt/lcf", f)) or f)
        result["로우컷"] = bool(number_of(self._gate().set(f"{base}/flt/lc", 1 if on else 0)))
        return result

    # -------------------------------------------------- 화면용 전체 흐름
    def routing_overview(self):
        """화면 그림용: 채널 → 메인 스피커 / 각 모니터(버스)로 가는 소리를 한 번에 모읍니다."""
        channels = []
        for i in range(1, self.LIMITS["ch"] + 1):
            name = self._name("ch", i)
            fdr = self._num(f"/ch/{i}/fdr")
            mute = bool(self._num(f"/ch/{i}/mute"))
            channels.append({"ch": i, "name": name, "fader": self._db(fdr), "mute": mute,
                             "used": bool(name) or (fdr is not None and fdr > -143.9)})
        used = [c for c in channels if c["used"]]
        short = {"A": "A", "B": "B", "C": "C", "LCL": "본체", "AUX": "AUX", "USB": "USB", "CRD": "카드", "MOD": "모듈", "SC": "SC", "AES": "AES"}
        for c in used:
            src = self._source(c["ch"])
            c["src"] = f"{short.get(src[0], src[0])}{src[1]}" if src else ""
            c["srcLong"] = f"{self.GRP_KO.get(src[0], src[0])} {src[1]}번" if src else "입력 없음"

        # 메인 출력(MAIN, CENTER, YOUTUBE 등): 채널 → 메인 M 은 /ch/N/main/M/on,lvl (채널 페이더 뒤)
        mains = []
        for m in range(1, self.LIMITS["main"] + 1):
            name = self._name("main", m)
            if not name and m != 1:
                continue
            sends = []
            for c in used:
                on = self._num(f"/ch/{c['ch']}/main/{m}/on")
                lvl = self._num(f"/ch/{c['ch']}/main/{m}/lvl")
                fdr = c["fader"]
                if lvl is None:
                    continue
                # 실제로 들리는 크기 = 채널 페이더 + 메인 센드 레벨
                level = "-∞" if fdr in ("-∞", None) else self._db(max(-144.0, min(10.0, fdr + lvl)))
                sends.append({"ch": c["ch"], "level": level, "send": self._db(lvl), "on": bool(on)})
            mains.append({"main": m, "name": name or f"메인 {m}",
                          "fader": self._db(self._num(f"/main/{m}/fdr")),
                          "mute": bool(self._num(f"/main/{m}/mute")), "sends": sends})
        main = mains[0]

        bus_names = {b: self._name("bus", b) for b in range(1, 17)}
        buses = [b for b, n in bus_names.items() if n] or list(range(1, 9))
        monitors = []
        for b in buses:
            sends = []
            for c in used:
                on = self._num(f"/ch/{c['ch']}/send/{b}/on")
                lvl = self._num(f"/ch/{c['ch']}/send/{b}/lvl")
                if lvl is not None:
                    sends.append({"ch": c["ch"], "level": self._db(lvl), "on": bool(on)})
            monitors.append({"bus": b, "name": bus_names[b] or f"버스 {b}",
                             "fader": self._db(self._num(f"/bus/{b}/fdr")),
                             "mute": bool(self._num(f"/bus/{b}/mute")), "sends": sends})

        # 매트릭스(BABY, CAFE 등): 메인/버스 → 매트릭스 X 는 /main|bus/N/send/MX{X}/on,lvl
        sources = [("main", m["main"], f"m{m['main']}") for m in mains] + [("bus", m["bus"], f"b{m['bus']}") for m in monitors]
        matrices = []
        for x in range(1, self.LIMITS["mtx"] + 1):
            name = self._name("mtx", x)
            if not name:
                continue
            feeds = []
            for kind, idx, key in sources:
                on = self._num(f"/{kind}/{idx}/send/MX{x}/on")
                lvl = self._num(f"/{kind}/{idx}/send/MX{x}/lvl")
                if lvl is not None:
                    feeds.append({"src": key, "level": self._db(lvl), "on": bool(on)})
            matrices.append({"mtx": x, "name": name, "fader": self._db(self._num(f"/mtx/{x}/fdr")),
                             "mute": bool(self._num(f"/mtx/{x}/mute")), "feeds": feeds})
        try:
            routing = self.output_routing()
        except TimeoutError:
            routing = {"by_source": {}, "other": [], "nodes": {}}
        return {"channels": used, "main": main, "mains": mains, "monitors": monitors, "matrices": matrices,
                "outputs": routing["by_source"], "outputNodes": routing.get("nodes", {}), "outputRaw": routing.get("raw", {}),
                "outGroupLabels": {g: l for g, _, l in self.OUT_GROUPS}, "otherOutputs": routing["other"]}

    def _guarded_set(self, address, target, confirmed, what, gate=None, verify_open=False, before=None):
        """레벨 쓰기. before: 검증·승인 뒤 쓰기 직전에 부를 함수. verify_open=True 는 '이 쓰기 뒤에 같은 요청이 켜기·뮤트 풀기를 한다'는 뜻 — 쓴 값이 확인되지 않으면 오류(열지 않음)."""
        gate = gate or self._gate()
        cur = self._num(address)
        target = self._clamp(target)
        if safety.raise_needs_confirm(cur, target) and not confirmed:
            raise NeedConfirm(f"{what}을(를) 한 번에 {MAX_RAISE_DB:.0f} dB 넘게 올립니다 "
                              f"({self._db(cur)} → {round(target, 1)} dB). 하울링 위험이 있습니다.")
        if before is not None:
            before()          # 검증·승인이 끝난 뒤, 실제 쓰기 직전에 할 일(끄는 요청의 닫기 확인) — 거부된 요청은 여기까지 오지 않는다(round-10)
        # 레벨 쓰기는 항상 읽어서 확인한다(켜기와 함께든 슬라이더만이든): 안 먹었으면 오류로 알리고, 그 자리를 공유 실패 기억에 적어
        # 뒤따르는 '켜기'·뮤트 풀기 요청이 옛 레벨로 열지 못하게 한다. 올리기·사용자가 정한 값이라 목표와 양쪽으로 맞아야 통과.
        ok, got = gate.lower(address, target, exact=True)
        if not ok:
            raise ToolError(f"{what}을(를) {round(target, 1)} dB 로 바꿨는데 콘솔이 {self._db(got)} 라고 답해 바뀌지 않았습니다"
                            + (" — 켜지 않았습니다" if verify_open else " — 이 자리를 켜거나 뮤트를 풀지 않습니다") + ". 콘솔 연결을 확인하고 다시 시도하세요.")
        return self._db(cur), self._db(got)

    def get_main_mix(self, main):
        self._check("main", main)
        rows = []
        for ch in range(1, self.LIMITS["ch"] + 1):
            name = self._name("ch", ch)
            fdr = self._num(f"/ch/{ch}/fdr")
            if not name and (fdr is None or fdr <= -143.9):
                continue
            on = self._num(f"/ch/{ch}/main/{main}/on")
            lvl = self._num(f"/ch/{ch}/main/{main}/lvl")
            real = None if fdr is None or lvl is None or fdr <= -143.9 else max(-144.0, min(10.0, fdr + lvl))
            rows.append({"채널": ch, "이름": name or "(이름 없음)", "켜짐": bool(on),
                         "채널_페이더_dB": self._db(fdr), "메인_센드_dB": self._db(lvl),
                         "실제_크기_dB": self._db(real) if real is not None else "-∞",
                         "채널_뮤트": bool(self._num(f"/ch/{ch}/mute"))})
        return {"메인": main, "메인이름": self._name("main", main),
                "메인_페이더_dB": self._db(self._num(f"/main/{main}/fdr")),
                "메인_뮤트": bool(self._num(f"/main/{main}/mute")), "채널들": rows}

    def set_main_send(self, channel, main, on=None, level_db=None, confirmed=False):
        """채널 → 메인 출력(CENTER, YOUTUBE 등) 으로 보내는 양. level_db 는 '보내는 양'(채널 페이더와 별도)."""
        self._check("ch", channel)
        self._check("main", main)
        if on is None and level_db is None:
            raise ToolError("on 또는 level_db 중 하나는 지정해야 합니다.")
        base = f"/ch/{channel}/main/{main}"
        result = {"채널": channel, "채널이름": self._name("ch", channel), "메인": main, "메인이름": self._name("main", main)}
        gate = self._gate()
        cf = []
        close = lambda: cf.append(self._close_first(gate, f"{base}/on", on, result, "메인 센드"))      # 올리기 직전에 끄고 확인(round-10)
        if level_db is not None:
            try:
                result["이전_레벨_dB"], result["현재_레벨_dB"] = self._guarded_set(f"{base}/lvl", level_db, confirmed, "메인 센드", gate=gate, verify_open=bool(on), before=close)
            except NeedConfirm as e:
                raise ToolError(f"{e} 사용자에게 확인받은 뒤 confirmed=true 로 다시 호출하세요.")
        if not cf:
            close()
        closed_first = cf[0]
        if on is not None and not closed_first:
            result["켜짐"] = bool(number_of(gate.set(f"{base}/on", 1 if on else 0)))
        return result

    def control(self, target: dict, level=None, on=None, confirmed=False):
        """화면 슬라이더/버튼에서 오는 직접 조절.

        target: {"type":"bus","ch":N,"bus":B} | {"type":"main","ch":N,"main":M} | {"type":"mtx","src":"m1|b8","mtx":X}
                | {"type":"master","kind":"bus|main|mtx","index":N}   (버스·메인·매트릭스 자체의 페이더·뮤트)
        level: 화면에 보이는 값(dB). main 은 '실제로 들리는 크기'(채널 페이더+센드)로 받아 변환합니다.
        """
        t = target.get("type")
        gate = self._gate()
        if t == "bus":
            ch, b = int(target["ch"]), int(target["bus"])
            self._check("ch", ch); self._check("bus", b)
            base = f"/ch/{ch}/send/{b}"
            cf = []
            close = lambda: cf.append(self._close_first(gate, f"{base}/on", on, {}, "모니터 센드"))      # 끄는 요청은 레벨보다 먼저 끄고 확인(round-9 C1), 검증·승인 뒤 올리기 직전에(round-10)
            if level is not None:
                self._guarded_set(f"{base}/lvl", level, confirmed, "모니터 센드", gate=gate, verify_open=bool(on), before=close)
            if not cf:
                close()
            closed = cf[0]
            if on is not None and not closed:
                gate.set(f"{base}/on", 1 if on else 0)
        elif t == "main":
            ch, m = int(target["ch"]), int(target["main"])
            self._check("ch", ch); self._check("main", m)
            base = f"/ch/{ch}/main/{m}"
            cf = []
            close = lambda: cf.append(self._close_first(gate, f"{base}/on", on, {}, "메인 센드"))
            if level is not None:
                if m == 1:
                    # MAIN 은 채널 페이더 자체를 움직임 (메인 센드는 0 dB 기준)
                    lvl = self._num(f"{base}/lvl") or 0.0
                    self._guarded_set(f"/ch/{ch}/fdr", float(level) - lvl, confirmed, "채널 페이더", gate=gate, verify_open=bool(on), before=close)
                else:
                    fdr = self._num(f"/ch/{ch}/fdr")
                    if fdr is None or fdr <= -143.9:
                        raise ToolError("채널 페이더가 내려가 있어(-∞) 이 출력으로 소리가 나가지 않습니다. 먼저 MAIN 에서 채널을 올려 주세요.")
                    self._guarded_set(f"{base}/lvl", float(level) - fdr, confirmed, "메인 센드", gate=gate, verify_open=bool(on), before=close)
            if not cf:
                close()
            closed = cf[0]
            if on is not None and not closed:
                gate.set(f"{base}/on", 1 if on else 0)
        elif t == "mtx":
            src, x = str(target["src"]), int(target["mtx"])
            kind = {"m": "main", "b": "bus"}.get(src[:1])
            if kind is None:
                raise ToolError("잘못된 출력 대상")
            idx = int(src[1:])
            self._check(kind, idx); self._check("mtx", x)
            base = f"/{kind}/{idx}/send/MX{x}"
            cf = []
            close = lambda: cf.append(self._close_first(gate, f"{base}/on", on, {}, "매트릭스 센드"))
            if level is not None:
                self._guarded_set(f"{base}/lvl", level, confirmed, "매트릭스 센드", gate=gate, verify_open=bool(on), before=close)
            if not cf:
                close()
            closed = cf[0]
            if on is not None and not closed:
                gate.set(f"{base}/on", 1 if on else 0)
        elif t == "master":
            # 버스·메인·매트릭스 자체의 전체 볼륨(페이더)과 뮤트
            kind, idx = str(target.get("kind")), int(target.get("index"))
            if kind not in ("bus", "main", "mtx"):
                raise ToolError("잘못된 대상")
            base = self._check(kind, idx)
            if on is not None and not on and kind == "main" and not confirmed:
                raise NeedConfirm(f"{self._name(kind, idx) or '메인'}을(를) 뮤트하면 그 출력의 소리가 전부 꺼집니다.")      # 쓰기 전에 확인부터
            cf = []
            close = lambda: cf.append(self._close_first(gate, f"{base}/mute", on, {}, f"{KIND_KO[kind]} 뮤트", closed_value=1))      # 뮤트하는 요청은 레벨보다 먼저 뮤트하고 확인(검증·승인 뒤)
            if level is not None:
                self._guarded_set(f"{base}/fdr", level, confirmed, f"{KIND_KO[kind]} 전체 볼륨", gate=gate, verify_open=bool(on), before=close)     # 뮤트를 풀기 전에 내린 값 확인
            if not cf:
                close()
            closed = cf[0]
            if on is not None and not closed:
                gate.set(f"{base}/mute", 0 if on else 1)
        else:
            raise ToolError("알 수 없는 조절 대상")
        return {"ok": True}

    # -------------------------------------------------- 채널 상세 (입력·필터·게이트·EQ·컴프·인서트)
    GRP_KO = {"A": "AES50 A", "B": "AES50 B", "C": "AES50 C", "LCL": "본체 입력", "AUX": "본체 AUX 입력",
              "USB": "USB", "CRD": "확장 카드", "MOD": "내부 모듈", "SC": "StageConnect", "AES": "AES/EBU", "OFF": "없음",
              "BUS": "버스", "MAIN": "메인", "MTX": "매트릭스", "MON": "모니터(헤드폰·스피커)", "USR": "User Signal",
              "OSC": "테스트 신호", "PLAY": "USB 재생", "CH": "채널", "AUXC": "Aux 채널"}
    CH_EQ_BANDS = [("l", "로우"), ("1", "1"), ("2", "2"), ("3", "3"), ("4", "4"), ("h", "하이")]   # 채널 EQ 밴드 목록 (아래 EQ_BANDS 는 메인 EQ 밴드 "개수"라 이름을 나눔)

    def _txt(self, address):
        try:
            return text_of(self.w.get(address))
        except TimeoutError:
            return None

    def _num_opt(self, address):
        try:
            return number_of(self.w.get(address))
        except TimeoutError:
            return None

    def _source(self, ch):
        grp = self._txt(f"/ch/{ch}/in/conn/grp")
        # 주의: 숫자 값은 0부터 세는 번호(15)이고, 글자 값이 실제 입력 번호(16)입니다 → 글자 값을 씀
        idx = self._txt(f"/ch/{ch}/in/conn/in")
        if not grp or not idx or grp == "OFF" or not str(idx).strip().isdigit():
            return None
        return grp, int(str(idx).strip())

    def channel_detail(self, channel):
        ch = int(channel)
        self._check("ch", ch)
        n = self._num_opt
        d = {"채널": ch, "이름": self._name("ch", ch), "페이더_dB": self._db(n(f"/ch/{ch}/fdr")), "뮤트": bool(n(f"/ch/{ch}/mute"))}
        src = self._source(ch)
        if src:
            grp, idx = src
            base = f"/io/in/{grp}/{idx}"
            g = n(f"{base}/g")
            d["입력"] = {"연결": f"{self.GRP_KO.get(grp, grp)} {idx}번", "게인_dB": None if g is None else round(g, 1),
                       "팬텀_48V": None if n(f"{base}/vph") is None else bool(n(f"{base}/vph")), "소스이름": self._txt(f"{base}/name") or ""}
        d["TRIM_dB"] = n(f"/ch/{ch}/in/set/trim")
        d["위상반전"] = bool(n(f"/ch/{ch}/in/set/inv"))
        d["필터"] = {"로우컷": bool(n(f"/ch/{ch}/flt/lc")), "로우컷_Hz": round(n(f"/ch/{ch}/flt/lcf") or 0),
                   "하이컷": bool(n(f"/ch/{ch}/flt/hc")), "하이컷_Hz": round(n(f"/ch/{ch}/flt/hcf") or 0)}
        d["게이트"] = {"켜짐": bool(n(f"/ch/{ch}/gate/on")), "종류": self._txt(f"/ch/{ch}/gate/mdl") or ""}
        eq = {"켜짐": bool(n(f"/ch/{ch}/eq/on")), "종류": self._txt(f"/ch/{ch}/eq/mdl") or "", "밴드": []}
        if eq["종류"] == "STD":
            for key, label in self.CH_EQ_BANDS:
                g, f, q = n(f"/ch/{ch}/eq/{key}g"), n(f"/ch/{ch}/eq/{key}f"), n(f"/ch/{ch}/eq/{key}q")
                if g is None:
                    continue
                band = {"밴드": key, "이름": label, "게인_dB": round(g, 1), "주파수_Hz": round(f or 0), "Q": round(q or 0, 2)}
                if key in ("l", "h"):
                    band["모양"] = self._txt(f"/ch/{ch}/eq/{key}eq") or ""
                eq["밴드"].append(band)
        d["EQ"] = eq
        dyn = {"켜짐": bool(n(f"/ch/{ch}/dyn/on")), "종류": self._txt(f"/ch/{ch}/dyn/mdl") or ""}
        if dyn["종류"] in ("COMP", "EXP"):
            dyn.update({"문턱_dB": n(f"/ch/{ch}/dyn/thr"), "비율": n(f"/ch/{ch}/dyn/ratio"), "보충게인_dB": n(f"/ch/{ch}/dyn/gain"),
                        "어택_ms": n(f"/ch/{ch}/dyn/att"), "릴리즈_ms": n(f"/ch/{ch}/dyn/rel"),
                        "니": n(f"/ch/{ch}/dyn/knee"), "섞는양_%": n(f"/ch/{ch}/dyn/mix")})
        elif dyn["종류"] and self.family == "wing":
            dyn["세부값"] = self.dyn_raw_params(ch)
        d["컴프"] = dyn
        d["인서트"] = {k: {"켜짐": bool(n(f"/ch/{ch}/{k}/on")), "이펙트": self._txt(f"/ch/{ch}/{k}/ins") or "NONE"}
                     for k in ("preins", "postins")}
        return d

    def get_channel_detail(self, channel):
        """AI 도구 이름(get_channel_detail) → 채널 상세 (이전에는 이 연결이 빠져 있어 AI가 상세를 못 봤음)"""
        return self.channel_detail(channel)

    # 조절할 수 있는 항목: 키 → (주소 만들기, 종류, 최소, 최대, 한 번에 올려도 되는 최대 dB 또는 None)
    def _param_spec(self, ch, key):
        c = f"/ch/{ch}"
        simple = {
            "trim": (f"{c}/in/set/trim", "f", -18, 18, 6), "invert": (f"{c}/in/set/inv", "b", 0, 1, None),
            "lc": (f"{c}/flt/lc", "b", 0, 1, None), "lcf": (f"{c}/flt/lcf", "f", 20, 2000, None),
            "hc": (f"{c}/flt/hc", "b", 0, 1, None), "hcf": (f"{c}/flt/hcf", "f", 50, 20000, None),
            "gate_on": (f"{c}/gate/on", "b", 0, 1, None), "eq_on": (f"{c}/eq/on", "b", 0, 1, None),
            "dyn_on": (f"{c}/dyn/on", "b", 0, 1, None), "dyn_thr": (f"{c}/dyn/thr", "f", -60, 0, None),
            "dyn_ratio": (f"{c}/dyn/ratio", "f", 1.1, 100, None), "dyn_gain": (f"{c}/dyn/gain", "f", -6, 12, 6),
            "dyn_att": (f"{c}/dyn/att", "f", 0, 120, None), "dyn_rel": (f"{c}/dyn/rel", "f", 4, 4000, None),
            "dyn_knee": (f"{c}/dyn/knee", "f", 0, 5, None), "dyn_mix": (f"{c}/dyn/mix", "f", 0, 100, None),
            "preins_on": (f"{c}/preins/on", "b", 0, 1, None), "postins_on": (f"{c}/postins/on", "b", 0, 1, None),
        }
        if key in simple:
            return simple[key]
        if key.startswith("eq_") and len(key) == 5 and key[3] in "l1234h" and key[4] in "gfq":
            band, part = key[3], key[4]
            return {"g": (f"{c}/eq/{band}g", "f", -15, 15, 6), "f": (f"{c}/eq/{band}f", "f", 20, 20000, None),
                    "q": (f"{c}/eq/{band}q", "f", 0.44, 10, None)}[part]
        if key in ("gain", "phantom"):
            src = self._source(ch)
            if not src:
                raise ToolError("이 채널은 입력이 연결되어 있지 않아 게인/팬텀을 바꿀 수 없습니다.")
            base = f"/io/in/{src[0]}/{src[1]}"
            if self._num_opt(f"{base}/g") is None:
                raise ToolError("이 입력은 원격으로 게인을 조절할 수 없는 종류입니다(예: USB, 내부 신호).")
            return (f"{base}/g", "f", -3, 60, 3) if key == "gain" else (f"{base}/vph", "b", 0, 1, None)
        raise ToolError(f"알 수 없는 설정: {key}")

    def set_channel_param(self, channel, param, value, confirmed=False):
        ch = int(channel)
        self._check("ch", ch)
        addr, kind, lo, hi, max_raise = self._param_spec(ch, param)
        cur = self._num_opt(addr)
        if kind == "b":
            target = 1 if (value in (True, 1, "1", "on", "true", "켜기") or (isinstance(value, (int, float)) and value >= 0.5)) else 0
            if param == "phantom" and not confirmed and (cur is None or int(cur) != target):
                # 현재 상태를 읽지 못한 경우(cur is None)에도 확인을 요구한다 — 모르면 위험한 쪽으로 보고 막는다
                raise NeedConfirm("+48V 팬텀 전원을 바꾸면 스피커에서 '펑' 소리가 날 수 있습니다. 먼저 이 채널을 뮤트하는 것이 안전합니다."
                                  + (" (지금 팬텀 상태를 읽지 못했습니다.)" if cur is None else ""))
            if target == 0:
                # 끄는 쓰기(DSP·로우컷·팬텀 끄기)는 읽어 확인한다 — 안 꺼진 채 뒤따르는 레벨 값 쓰기가 켜진 처리에 걸리지 않게(프리셋은 '끄기 → 값 → 켜기' 순서, round-9 C7)
                if not self._gate().close(addr, 0):
                    raise ToolError(f"{param} 을(를) 끄는 쓰기를 했는데 콘솔이 꺼졌다고 답하지 않았습니다. 콘솔 연결을 확인하세요.")
                return {"설정": param, "주소": addr, "이전": cur, "현재": 0}
            new = number_of(self._gate().set(addr, target))      # 켜기(DSP·로우컷·팬텀)는 관문을 지난다
            return {"설정": param, "주소": addr, "이전": cur, "현재": new}
        target = safety.clamp(self._fin(value, param), lo, hi)
        if max_raise is not None and not confirmed and (cur is None or target - cur > max_raise):
            what = {"gain": "입력 게인", "trim": "TRIM", "dyn_gain": "컴프 보충 게인"}.get(param, "EQ 부스트")
            if cur is None:      # 현재 값을 모르면 큰 변경일 수 있으므로 확인을 요구(읽기 실패 시 열려 버리던 것을 닫음)
                raise NeedConfirm(f"{what}의 현재 값을 읽지 못했습니다. 확인 후 다시 보내 주세요.")
            raise NeedConfirm(f"{what}을(를) 한 번에 {max_raise:g} dB 넘게 올립니다 ({cur:.1f} → {target:.1f} dB). 하울링·찢어짐 위험이 있습니다.")
        gate = self._gate()
        if self._is_level_param(param):
            # 소리 크기에 직접 걸리는 값(보충 게인·EQ 게인·트림·입력 게인)은 쓴 뒤 읽어 확인한다 — 안 먹었으면 성공으로 보고하지 않는다
            ok, new = gate.lower(addr, target, exact=True)      # 양쪽 확인: 복원·올리기·중립값이 안 먹었는데 성공으로 보고하지 않는다
            if not ok:
                raise ToolError(f"{param} 을(를) {target:g} 로 바꿨는데 콘솔이 {None if new is None else round(new, 2)} 라고 답했습니다(확인되지 않음). 콘솔 연결을 확인하세요.")
        else:
            new = number_of(gate.set(addr, target, opening=False))
        return {"설정": param, "주소": addr, "이전": None if cur is None else round(cur, 2), "현재": None if new is None else round(new, 2)}

    @staticmethod
    def _is_level_param(param):
        return param in ("dyn_gain", "dyn_thr", "trim", "gain") or (param.startswith("eq_") and len(param) == 5 and param[4] == "g")

    def set_channel_params(self, channel, items, confirmed=True):
        """프리셋·톤·되돌리기가 DSP 를 쓰는 하나뿐인 길. 순서: ① 끄기 ② 값(레벨 값은 쓰고 읽어 확인) ③ 켜기(마지막).
        값이 안 먹으면 켜기 전에 ToolError 로 멈춘다 — 안 내려간 보충 게인·EQ 게인으로 컴프·EQ 가 켜져 옛 레벨로 소리 나지 않게.
        items: [(키, 값, ...)]. 돌려주는 값: 쓴 설정 수."""
        ch = int(channel)
        self._check("ch", ch)
        def rank(it):
            if self._param_spec(ch, it[0])[1] != "b":
                return 1
            return 2 if float(it[1]) >= 0.5 else 0
        n = 0
        for it in sorted(items, key=rank):           # 정렬은 안정적 — 같은 등급 안에서는 주어진 순서
            self.set_channel_param(ch, it[0], it[1], confirmed=confirmed)
            n += 1
        return n

    def list_effects(self):
        """이펙트 랙 16칸: 종류, 섞는 양, 어느 채널·버스에 인서트되어 있는지."""
        fx = {i: {"슬롯": i, "종류": self._txt(f"/fx/{i}/mdl") or "", "섞는양_%": self._num_opt(f"/fx/{i}/fxmix"), "사용처": []}
              for i in range(1, 17)}
        old_timeout = self.w.set_quick(0.25)        # 없는 항목에서 오래 기다리지 않도록 (이 스레드에서만)
        try:
            spots = [(kind, i, slot) for kind in ("ch", "aux", "bus", "main", "mtx")
                     for i in range(1, self.LIMITS[kind] + 1) for slot in ("preins", "postins")]
            found = [(k, i, s, self._txt(f"/{k}/{i}/{s}/ins")) for k, i, s in spots]
        finally:
            self.w.restore_quick(old_timeout)
        for kind, i, slot, ins in found:
            if ins and ins.startswith("FX") and ins[2:].isdigit() and int(ins[2:]) in fx:
                fx[int(ins[2:])]["사용처"].append({"대상": f"{KIND_KO[kind]} {i}", "이름": self._name(kind, i),
                                                  "위치": "페이더 앞" if slot == "preins" else "페이더 뒤",
                                                  "켜짐": bool(self._num_opt(f"/{kind}/{i}/{slot}/on")),
                                                  "kind": kind, "idx": i, "pos": slot})
        # 이펙트가 들어 있거나, 비어 있어도 어딘가에 끼워져 있는 칸은 보여 줌 (콘솔 EFFECTS 화면과 같게)
        for v in fx.values():
            if v["종류"] in ("", "NONE"):
                v["종류"] = "비어 있음"
                v["섞는양_%"] = None
                v["설정"] = []
            else:
                try:
                    v["설정"] = self._fx_params(v["슬롯"])
                except TimeoutError:
                    v["설정"] = []
                v["주요"] = self.FX_KEY.get(v["종류"]) or (v["설정"][0]["이름"] if v["설정"] else None)
        return {"이펙트": [v for v in fx.values() if v["종류"] != "비어 있음" or v["사용처"]]}

    # 이펙트 세부값: 콘솔에 '/fx/N' 을 물으면 그 이펙트의 설정 이름 목록을 돌려줌
    FX_LABELS = {
        "mix": "섞는 양", "dcy": "잔향 길이 (DECAY)", "pdel": "프리딜레이", "size": "공간 크기", "mult": "저음 잔향 배율",
        "damp": "고음 감쇠", "lc": "로우컷", "hc": "하이컷", "xover": "크로스오버", "diff": "확산", "mdep": "흔들림 깊이",
        "mspd": "흔들림 속도", "hi": "고음 치찰음 줄임 (HIGH)", "lo": "저음 치찰음 줄임 (LOW)", "mode": "모드",
        "spd": "속도 (SPEED)", "phase": "위상", "wave": "파형", "att": "어택", "rel": "릴리즈", "knee": "니(KNEE)",
        "sqz": "압축 정도 (SQUEEZE)", "g": "게인", "st": "스테레오 폭", "tiltf": "틸트 주파수 (TILT F)", "lim": "리미터",
        "dist": "왜곡", "bass": "베이스 강도", "lg": "로우 게인", "lf": "로우 주파수", "hg": "하이 게인", "hf": "하이 주파수",
        "lmf": "로우미드", "hmf": "하이미드", "dly": "딜레이 시간", "time": "시간", "fb": "피드백", "depth": "깊이",
        "rate": "속도", "thr": "문턱", "ratio": "비율", "gain": "게인", "width": "폭", "tone": "톤", "drive": "드라이브",
        "wid": "폭 (WIDTH)", "int": "강도 (INTENSITY)", "g_thr": "게이트 문턱 (G-THR)", "g_range": "게이트 범위", "g_on": "게이트 켜기",
        "d_on": "컴프 켜기", "d_thr": "컴프 문턱", "d_ratio": "컴프 비율", "eq_on": "EQ 켜기", "gin": "입력 게인", "gout": "출력 게인",
        "hpf": "하이패스(로우컷)", "lpf": "로우패스(하이컷)", "tiltg": "틸트 게인", "invert": "위상 반전", "xf": "크로스오버 주파수",
        "dlyl": "왼쪽 딜레이", "dlyr": "오른쪽 딜레이", "depl": "왼쪽 깊이", "depr": "오른쪽 깊이", "sprd": "퍼짐",
    }
    # 콘솔 EFFECTS 화면 카드에 크게 보이는 '주요 값'
    FX_KEY = {"BPLATE": "dcy", "DE-S2": "hi", "CHORUS": "spd", "LIMITER": "sqz", "V-IMG": "wid", "SPKMAN": "tiltf",
              "P-BASS": "int", "*SOUL*": "g_thr"}

    def _fx_params(self, slot):
        names = self.w.get(f"/fx/{slot}")       # 이름 목록
        out = []
        for n in names:
            if not isinstance(n, str) or n.startswith("$") or n in ("mdl", "fxmix"):
                continue
            try:
                v = self.w.get(f"/fx/{slot}/{n}")
            except TimeoutError:
                continue
            nums = [a for a in v if isinstance(a, (int, float))]
            out.append({"이름": n, "설명": self.FX_LABELS.get(n, n.upper()), "표시값": text_of(v),
                        "값": nums[-1] if nums else None, "0~1": nums[0] if len(nums) >= 2 else None})
        return out

    def effect_detail(self, slot):
        s = int(slot)
        if not 1 <= s <= 16:
            raise ToolError("이펙트 슬롯은 1~16입니다.")
        return {"슬롯": s, "종류": self._txt(f"/fx/{s}/mdl") or "", "섞는양_%": self._num_opt(f"/fx/{s}/fxmix"),
                "설정": self._fx_params(s)}

    def set_effect_param(self, slot, param, value):
        s = int(slot)
        if not 1 <= s <= 16:
            raise ToolError("이펙트 슬롯은 1~16입니다.")
        names = [n for n in self.w.get(f"/fx/{s}") if isinstance(n, str) and not n.startswith("$") and n != "mdl"]
        if param not in names:
            raise ToolError(f"이 이펙트({self._txt(f'/fx/{s}/mdl')})에는 '{param}' 설정이 없습니다. 가능: {', '.join(names)}")
        addr = f"/fx/{s}/{param}"
        before = text_of(self.w.get(addr))
        after = text_of(self._gate().set(addr, self._raw(value, param)))
        return {"슬롯": s, "설정": param, "설명": self.FX_LABELS.get(param, param), "이전": before, "현재": after}

    def set_effect_mix(self, slot, mix_percent):
        s = int(slot)
        if not 1 <= s <= 16:
            raise ToolError("이펙트 슬롯은 1~16입니다.")
        cur = self._num_opt(f"/fx/{s}/fxmix")
        if cur is None:
            raise ToolError("이 이펙트는 섞는 양을 원격으로 바꿀 수 없습니다.")
        new = number_of(self._gate().set(f"/fx/{s}/fxmix", safety.clamp(self._fin(mix_percent, "섞는 양"), 0.0, 100.0)))
        return {"슬롯": s, "종류": self._txt(f"/fx/{s}/mdl"), "이전_%": cur, "현재_%": new}

    # -------------------------------------------------- 라우팅 (입력 단자 → 채널, 버스·메인 → 출력 단자)
    OUT_GROUPS = [("LCL", 8, "본체 출력"), ("AUX", 8, "본체 AUX 출력"), ("A", 48, "AES50 A"), ("B", 48, "AES50 B"),
                  ("C", 48, "AES50 C"), ("AES", 2, "AES/EBU"), ("SC", 32, "StageConnect"), ("USB", 48, "USB(PC)"),
                  ("CRD", 64, "확장 카드"), ("MOD", 64, "내부 모듈"), ("REC", 4, "USB 녹음기")]
    STEREO_SRC = {"BUS": ("b", "버스"), "MAIN": ("m", "메인"), "MTX": ("x", "매트릭스")}

    @staticmethod
    def _ranges(nums):
        """[1,2,3,7,8] → '1-3, 7-8'"""
        nums = sorted(set(nums))
        out, start, prev = [], None, None
        for n in nums:
            if start is None:
                start = prev = n
            elif n == prev + 1:
                prev = n
            else:
                out.append(f"{start}-{prev}" if prev != start else f"{start}")
                start = prev = n
        if start is not None:
            out.append(f"{start}-{prev}" if prev != start else f"{start}")
        return ", ".join(out)

    def output_routing(self, max_age=10.0):
        """모든 출력 단자가 무엇을 내보내는지 (10초 캐시). 결과: {'by_source': {'b8': [(grp, n)...]}, 'other': [...]}"""
        import time as _t
        cache = getattr(self, "_out_cache", None)
        if cache and _t.time() - cache[0] < max_age:
            return cache[1]
        old = self.w.set_quick(0.25)
        rows = []
        try:
            for grp, count, _label in self.OUT_GROUPS:
                for n in range(1, count + 1):
                    sg = self._txt(f"/io/out/{grp}/{n}/grp")
                    if sg is None:
                        break           # 이 그룹은 여기까지
                    if sg in ("OFF", ""):
                        continue
                    si = self._txt(f"/io/out/{grp}/{n}/in")
                    if si and si.strip().isdigit():
                        rows.append((grp, n, sg, int(si)))
        finally:
            self.w.restore_quick(old)
        by_source, other = {}, {}
        for grp, n, sg, si in rows:
            if sg in self.STEREO_SRC:
                key = self.STEREO_SRC[sg][0] + str((si + 1) // 2)       # 스테레오 버스: 1,2 → 1번 / 31,32 → 16번
                by_source.setdefault(key, {}).setdefault(grp, []).append(n)
            else:
                other.setdefault((grp, sg), []).append((n, si))
        label = {g: l for g, _, l in self.OUT_GROUPS}
        result = {
            "by_source": {k: [f"{label.get(g, g)} {self._ranges(ns)}" for g, ns in v.items()] for k, v in by_source.items()},
            # 스피커 이름표용: 단자 번호 그대로 {'m1': {'A': [7, 8, 47, 48], ...}}
            "raw": {k: {g: sorted(ns) for g, ns in v.items()} for k, v in by_source.items()},
            # 도식용: 연속 구간마다 하나씩 (예: 'AES50 A 7-8', 'AES50 A 47-48')
            "nodes": {k: [f"{label.get(g, g)} {r}" for g, ns in v.items() for r in self._ranges(ns).split(", ")] for k, v in by_source.items()},
            "other": [f"{label.get(g, g)} {self._ranges([n for n, _ in v])} ← {self.GRP_KO.get(sg, sg)} {self._ranges([s for _, s in v])}"
                      for (g, sg), v in other.items()],
        }
        self._out_cache = (_t.time(), result)
        return result

    # ---------- 라우팅 변경 ----------
    IN_GROUPS = [("A", 48), ("B", 48), ("C", 48), ("LCL", 8), ("AUX", 8), ("USB", 48), ("SC", 32), ("AES", 2), ("CRD", 64), ("MOD", 64)]
    OUT_SRC = {"bus": ("BUS", 16), "main": ("MAIN", 4), "mtx": ("MTX", 8)}

    def input_catalog(self):
        """입력 단자 목록과 이름 (30초 캐시). [{grp, label, count, names{n: 이름}}]"""
        import time as _t
        c = getattr(self, "_in_cat", None)
        if c and _t.time() - c[0] < 30:
            return c[1]
        old = self.w.set_quick(0.25)
        out = []
        try:
            for grp, count in self.IN_GROUPS:
                if self._txt(f"/io/in/{grp}/1/name") is None:
                    continue                      # 이 콘솔에 없는 그룹
                names = {}
                if grp in ("A", "B", "C", "LCL", "AUX"):
                    for n in range(1, count + 1):
                        nm = self._txt(f"/io/in/{grp}/{n}/name")
                        if nm:
                            names[n] = nm
                out.append({"grp": grp, "label": self.GRP_KO.get(grp, grp), "count": count, "names": names})
        finally:
            self.w.restore_quick(old)
        self._in_cat = (_t.time(), out)
        return out

    def _out_count(self, grp):
        return next((c for g, c, _ in self.OUT_GROUPS if g == grp), None)

    def _write_route(self, gaddr, iaddr, grp, num):
        """grp/in 을 쓰고 다시 읽어 확인. 틀리면 예외.
        ★순서: 그룹이 바뀌면 먼저 단자를 끊고(OFF, 읽어 확인) 번호를 쓴 뒤 새 그룹을 연결한다 — 새 그룹+옛 번호 같은 '승인되지 않은 중간 연결'이 한순간도 생기지 않게.
        그룹이 그대로이고 번호만 바뀌면 번호만 쓴다(옛 연결 → 새 연결, 중간 상태 없음)."""
        cur = self._txt(gaddr)
        if grp == "OFF" or cur == grp:
            if grp == "OFF":
                self.w.set(gaddr, "OFF")
            else:
                self.w.set(iaddr, str(int(num)))
        else:
            if cur != "OFF":
                self.w.set(gaddr, "OFF")
                if self._txt(gaddr) != "OFF":
                    raise ToolError("콘솔이 단자 연결 끊기를 받아들이지 않아 새 소스를 연결하지 않았습니다.")
            self.w.set(iaddr, str(int(num)))
            if (self._txt(iaddr) or "").strip() != str(int(num)):      # 번호가 안 바뀐 채로 연결하면 옛 번호의 새 그룹(승인되지 않은 소스)이 잠깐 들린다 → 끊긴(OFF) 채로 중단
                raise ToolError("콘솔이 단자 번호 변경을 받아들이지 않아 새 소스를 연결하지 않았습니다(단자는 끊긴 상태).")
            self.w.set(gaddr, str(grp))
        g2 = self._txt(gaddr)
        i2 = self._txt(iaddr)
        if g2 != grp or (grp != "OFF" and (i2 or "").strip() != str(int(num))):
            raise ToolError(f"콘솔이 변경을 받아들이지 않았습니다(읽은 값: {g2} {i2}).")

    def _route_label(self, grp, num):
        if grp in ("OFF", None, ""):
            return "없음(꺼짐)"
        if grp in ("BUS", "MAIN", "MTX"):
            kind = {"BUS": "bus", "MAIN": "main", "MTX": "mtx"}[grp]
            idx = (int(num) + 1) // 2
            return f"{KIND_KO[kind]} {idx}({self._name(kind, idx) or '이름 없음'}) {'L' if int(num) % 2 else 'R'}"
        nm = self._txt(f"/io/in/{grp}/{num}/name") if grp in ("A", "B", "C", "LCL", "AUX") else ""
        return f"{self.GRP_KO.get(grp, grp)} {num}번" + (f"({nm})" if nm else "")

    def set_channel_input(self, channel, group, number, confirmed=False):
        ch = int(channel)
        self._check("ch", ch)
        grp = str(group).upper()
        count = dict(self.IN_GROUPS).get(grp)
        if count is None:
            raise ToolError(f"알 수 없는 입력 그룹: {group} (가능: {', '.join(g for g, _ in self.IN_GROUPS)})")
        num = int(number)
        if not 1 <= num <= count:
            raise ToolError(f"{self.GRP_KO.get(grp, grp)} 번호는 1~{count} 입니다.")
        gaddr, iaddr = f"/ch/{ch}/in/conn/grp", f"/ch/{ch}/in/conn/in"
        prev = self._known_route(gaddr, iaddr)       # 지금 연결을 읽지 못했으면 여기서 멈춘다(쓰기 전)
        before, after = self._route_label(prev[0], prev[1]), self._route_label(grp, num)
        name = self._name("ch", ch) or f"채널 {ch}"
        if prev == (grp, str(num)):
            return {"채널": name, "결과": f"이미 {after} 입니다."}
        if not confirmed:
            raise NeedConfirm(f"{name} 채널의 입력을 {before} → {after} (으)로 바꿉니다. 이 채널 소리가 바로 바뀌거나 끊길 수 있습니다.")
        # 쓰기 전에 되돌리기 정보부터 남기고, 실패(시간 초과 포함)하면 원래대로 돌린다
        self.last_route_undo = {"text": f"{name} 입력 {after} → {before}", "items": [(gaddr, iaddr, prev[0], prev[1])]}
        try:
            self._write_route(gaddr, iaddr, grp, num)
        except (ToolError, TimeoutError):
            if self._rollback_routes(self.last_route_undo["items"]):
                self.last_route_undo = None
            raise
        self._in_cat = None
        return {"채널": name, "이전": before, "현재": after, "되돌리기": "가능"}

    def set_output_routing(self, output_group, output_number, source, source_number=1, stereo=True, confirmed=False):
        og = str(output_group).upper()
        count = self._out_count(og)
        if count is None:
            raise ToolError(f"알 수 없는 출력 그룹: {output_group} (가능: {', '.join(g for g, _, _ in self.OUT_GROUPS)})")
        start = int(output_number)
        n_out = 2 if stereo and str(source).lower() != "off" else 1
        if not 1 <= start or start + n_out - 1 > count:
            raise ToolError(f"{self.GRP_KO.get(og, og)} 출력 번호는 1~{count} 입니다" + (" (스테레오는 두 칸 사용)" if n_out == 2 else "") + ".")
        src = str(source).lower()
        if src == "off":
            targets = [("OFF", 1)]
        else:
            if src not in self.OUT_SRC:
                raise ToolError("source 는 bus, main, mtx, off 중 하나입니다.")
            sg, smax = self.OUT_SRC[src]
            si = int(source_number)
            if not 1 <= si <= smax:
                raise ToolError(f"{KIND_KO[src]} 번호는 1~{smax} 입니다.")
            targets = [(sg, 2 * si - 1), (sg, 2 * si)][:n_out]
        items, lines = [], []
        for k, (tg, tn) in enumerate(targets):
            n = start + k
            gaddr, iaddr = f"/io/out/{og}/{n}/grp", f"/io/out/{og}/{n}/in"
            pg, pn = self._known_route(gaddr, iaddr)   # 읽지 못한 단자가 하나라도 있으면 아무것도 쓰기 전에 멈춘다
            items.append((gaddr, iaddr, pg, pn, tg, tn))
            lines.append(f"{self.GRP_KO.get(og, og)} 출력 {n}: {self._route_label(pg, pn)} → {self._route_label(tg, tn)}")
        if all((pg, pn) == (tg, str(tn)) or (pg == tg == "OFF") for _, _, pg, pn, tg, tn in items):
            return {"결과": "이미 그렇게 연결되어 있습니다.", "내용": lines}
        if not confirmed:
            raise NeedConfirm("출력 연결을 바꿉니다:\n" + "\n".join(lines) + "\n이 단자에 연결된 스피커·모니터 소리가 바로 바뀝니다.")
        # 쓰기 '전에' 되돌리기 정보를 남긴다. 도중에 실패(시간 초과 포함)하면 지금 쓰던 단자까지 포함해 전부 원래대로 돌리고,
        # 돌리지 못했으면 되돌리기 정보를 그대로 남겨 화면의 되돌리기 버튼이 쓸 수 있게 한다.
        self.last_route_undo = {"text": "출력 연결 되돌리기", "items": [(g, i, pg, pn) for g, i, pg, pn, _, _ in items]}
        try:
            for gaddr, iaddr, pg, pn, tg, tn in items:
                self._write_route(gaddr, iaddr, tg, tn)
        except (ToolError, TimeoutError):
            if self._rollback_routes(self.last_route_undo["items"]):
                self.last_route_undo = None
            raise
        self._out_cache = None
        return {"바뀐_것": lines, "되돌리기": "가능"}

    def _known_route(self, gaddr, iaddr):
        """(그룹, 번호) 현재 연결. 읽지 못했거나(시간 초과·빈 응답) 알 수 없으면 ToolError —
        모르는 값을 지어내면 도중 실패 때 되돌리기가 엉뚱한 곳(예: BUS 1)으로 연결해 버린다."""
        g = self._txt(gaddr)
        if not g:
            raise ToolError("현재 연결을 콘솔에서 읽지 못해 바꾸지 않았습니다(되돌릴 원래 값을 알 수 없음). 콘솔 연결을 확인하고 다시 시도하세요.")
        n = (self._txt(iaddr) or "").strip()
        if not n:
            if g.upper() != "OFF":
                raise ToolError("현재 연결 번호를 콘솔에서 읽지 못해 바꾸지 않았습니다(되돌릴 원래 값을 알 수 없음). 콘솔 연결을 확인하고 다시 시도하세요.")
            n = "1"
        elif g.upper() != "OFF":
            # 번호가 숫자이고 그 그룹의 범위 안인지 확인 — 'unavailable' 같은 글자를 '알고 있는 값'으로 보면 되돌리기가 그 값을 못 써서 길이 섞인다
            # 출력 단자의 'in' 은 소스의 모노 L/R 번호(스테레오 소스 하나 = 2칸: BUS 16개 → 1~32, MAIN 4개 → 1~8, MTX 8개 → 1~16)
            rng = {**dict(self.IN_GROUPS), **{og: 2 * mx for og, mx in self.OUT_SRC.values()}}.get(g.upper())
            if not n.isdigit() or int(n) < 1 or (rng is not None and int(n) > rng):
                raise ToolError(f"현재 연결 번호({n!r})를 알아볼 수 없어 바꾸지 않았습니다(되돌릴 원래 값을 알 수 없음). 콘솔 연결을 확인하고 다시 시도하세요.")
        return g, n

    def _rollback_routes(self, items):
        """items 의 이전 값으로 전부 되돌린다. 하나라도 못 돌리면 False(남은 건 되돌리기 정보로 다시 시도 가능)."""
        ok = True
        for gaddr, iaddr, pg, pn in items:
            try:
                self._write_route(gaddr, iaddr, pg or "OFF", pn)
            except (ToolError, TimeoutError):
                ok = False
        self._out_cache = None
        self._in_cat = None
        return ok

    def undo_routing(self):
        u = getattr(self, "last_route_undo", None)
        if not u:
            raise ToolError("되돌릴 라우팅 변경이 없습니다.")
        for gaddr, iaddr, pg, pn in u["items"]:
            self._write_route(gaddr, iaddr, pg or "OFF", pn)
        self.last_route_undo = None
        self._out_cache = None
        self._in_cat = None
        return {"되돌림": u["text"]}

    def outputs_in_group(self, grp):
        """출력 고르기 창용: 그룹 안 각 출력 단자에 지금 무엇이 연결되어 있는지."""
        g = str(grp).upper()
        count = self._out_count(g)
        if count is None:
            raise ToolError("알 수 없는 출력 그룹")
        old = self.w.set_quick(0.25)
        try:
            rows = []
            for n in range(1, count + 1):
                pg = self._txt(f"/io/out/{g}/{n}/grp")
                if pg is None:
                    break
                pn = (self._txt(f"/io/out/{g}/{n}/in") or "1").strip()
                rows.append({"n": n, "now": self._route_label(pg, pn), "off": pg == "OFF"})
        finally:
            self.w.restore_quick(old)
        return {"grp": g, "label": self.GRP_KO.get(g, g), "outputs": rows}

    def get_routing(self):
        """AI 도구: 입력 단자 → 채널, 버스·메인·매트릭스 → 출력 단자."""
        inputs = []
        for ch in self._used_channels():
            src = self._source(ch)
            inputs.append({"채널": ch, "이름": self._name("ch", ch),
                           "입력단자": f"{self.GRP_KO.get(src[0], src[0])} {src[1]}번" if src else "없음"})
        out = self.output_routing(max_age=0)
        names = {}
        for key in out["by_source"]:
            kind = {"b": "bus", "m": "main", "x": "mtx"}[key[0]]
            names[key] = f"{KIND_KO[kind]} {key[1:]} ({self._name(kind, int(key[1:])) or '이름 없음'})"
        import speakers as _spk
        return {"입력": inputs,
                "출력": [{"보내는_것": names[k], "출력단자": v} for k, v in out["by_source"].items()],
                "스피커_이름표(사람이 붙인 이름, 키=출력그룹:번호)": _spk.load(),
                "기타_출력(녹음 등)": out["other"],
                "참고": "변경은 set_channel_input / set_output_routing (항상 사용자 확인 후), 되돌리기는 undo_routing."}

    # -------------------------------------------------- 예배 순서(씬)
    def _used_channels(self):
        used = []
        for ch in range(1, self.LIMITS["ch"] + 1):
            name = self._name("ch", ch)
            fdr = self._num(f"/ch/{ch}/fdr")
            if name or (fdr is not None and fdr > -143.9):
                used.append(ch)
        return used

    def capture_state(self, scope):
        """지금 콘솔 상태 중 scope 에 해당하는 값을 모읍니다. MAIN 1 뮤트는 안전을 위해 절대 담지 않습니다."""
        vals = {}
        chans = self._used_channels()
        buses = [b for b in range(1, 17) if self._name("bus", b)]
        mains = [m for m in range(2, self.LIMITS["main"] + 1) if self._name("main", m)]
        for ch in chans:
            if scope.get("mute"):
                vals[f"/ch/{ch}/mute"] = int(self._num(f"/ch/{ch}/mute") or 0)
            if scope.get("fader"):
                vals[f"/ch/{ch}/fdr"] = round(float(self._num(f"/ch/{ch}/fdr")), 2)
            if scope.get("sends"):
                for b in buses:
                    vals[f"/ch/{ch}/send/{b}/on"] = int(self._num(f"/ch/{ch}/send/{b}/on") or 0)
                    vals[f"/ch/{ch}/send/{b}/lvl"] = round(float(self._num(f"/ch/{ch}/send/{b}/lvl")), 2)
            if scope.get("mains"):
                for m in mains:
                    vals[f"/ch/{ch}/main/{m}/on"] = int(self._num(f"/ch/{ch}/main/{m}/on") or 0)
                    vals[f"/ch/{ch}/main/{m}/lvl"] = round(float(self._num(f"/ch/{ch}/main/{m}/lvl")), 2)
        if scope.get("buses"):
            for b in buses:
                vals[f"/bus/{b}/fdr"] = round(float(self._num(f"/bus/{b}/fdr")), 2)
                vals[f"/bus/{b}/mute"] = int(self._num(f"/bus/{b}/mute") or 0)
        return vals

    def _label(self, addr, names):
        """주소를 사람이 읽을 수 있는 말로: '/ch/3/send/8/lvl' → 'BOX 2 → MONITOR 센드'."""
        def nm(kind, i):
            key = (kind, i)
            if key not in names:
                names[key] = self._name(kind, i) or f"{KIND_KO[kind]} {i}"
            return names[key]
        p = addr.strip("/").split("/")
        try:
            if p[0] == "ch":
                ch = nm("ch", int(p[1]))
                if p[2] == "mute":
                    return ch, "뮤트"
                if p[2] == "fdr":
                    return ch, "페이더"
                if p[2] == "send":
                    return ch, f"→ {nm('bus', int(p[3]))} " + ("센드 켜짐" if p[4] == "on" else "센드")
                if p[2] == "main":
                    return ch, f"→ {nm('main', int(p[3]))} " + ("보내기 켜짐" if p[4] == "on" else "보내기")
            if p[0] == "bus":
                return nm("bus", int(p[1])), ("볼륨" if p[2] == "fdr" else "뮤트")
        except (IndexError, ValueError):
            pass
        return addr, ""

    @staticmethod
    def _fmt(addr, v):
        if v is None:
            return "?"
        if addr.endswith("/mute"):
            return "뮤트" if v else "켜짐"
        if addr.endswith("/on"):
            return "켜짐" if v else "꺼짐"
        return "-∞" if v <= -143.9 else f"{v:+.1f} dB".replace("+0.0", "0.0")

    def diff_state(self, values, tol=0.15, unknown=None):
        """저장된 값과 지금 콘솔 값의 차이 목록 (레벨은 tol dB 이내면 같은 것으로 봄).
        unknown 에 리스트를 주면, 현재 값을 읽지 못해 비교하지 못한 주소를 거기에 담는다(적용 쪽이 거부하는 데 씀)."""
        names, out = {}, []
        try:
            values = safety.clean_scene_values(values, self.LIMITS)     # 허용 밖 주소·NaN·범위 밖은 여기서 막힘
        except ValueError as e:
            raise IncompatibleScene(f"이 예배 순서는 지금 연결된 {self.model_label} 에서 쓸 수 없는 항목을 담고 있습니다(다른 기종용일 수 있음): {e}")
        for addr, target in values.items():
            cur = self._num(addr)
            if cur is None:
                if unknown is not None:
                    unknown.append(addr)
                continue
            same = (int(cur) == int(target)) if (addr.endswith("/mute") or addr.endswith("/on")) else abs(float(cur) - float(target)) < tol \
                or (float(cur) <= -143.9 and float(target) <= -143.9)
            if not same:
                who, what = self._label(addr, names)
                out.append({"addr": addr, "who": who, "what": what, "from": cur, "to": target,
                            "text": f"{who} {what}: {self._fmt(addr, cur)} → {self._fmt(addr, target)}"})
        return out

    @staticmethod
    def _ramp(frm, to, steps):
        """frm → to 로 가는 중간값(마지막은 to). 항상 frm 과 to 사이이고 한 방향으로만 움직인다(내릴 때 처음 값이 시작값보다 높지 않음).
        -60 dB 아래는 dB 로 보간하면 의미가 없어 건너뛴다: 아래쪽 끝이 -60 보다 낮으면 그 구간은 한 번에 간다."""
        frm, to = float(frm), float(to)
        lo = -60.0
        if steps <= 1 or max(frm, to) <= lo:
            return [to]
        a, b = max(frm, lo), max(to, lo)
        vals = [a + (b - a) * i / steps for i in range(1, steps)]
        return vals + [to]

    def _confirm_token(self, changes, scene_key=None):
        """적용 계획 '전체'(씬 id·콘솔·모든 변경: 레벨과 뮤트 풀기·센드 켜기 포함)의 지문 — 사용자가 본 계획과 적용 순간의 계획이 같은지 묶는 데 쓴다.
        씬을 고치거나 다른 씬·다른 콘솔에 쓰면 지문이 달라져 새 확인을 요구한다."""
        import hashlib
        raw = json.dumps([str(scene_key), self.console_id(),
                          sorted((c["addr"], round(float(c["from"]), 1), round(float(c["to"]), 1)) for c in changes)])
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def console_id(self):
        """이 콘솔을 가리키는 값(기종 + 주소) — 저장해 둔 되돌리기가 다른 콘솔에 쓰이지 않게 묶는 데 쓴다."""
        return f"{self.family}@{getattr(self.w, 'host', '?')}"

    def apply_state(self, values, fade_ms=1000, record=None, confirmed=False, confirm_token=None, scene_key=None):
        """값 적용. 되돌리기용 이전 값을 돌려줍니다.
        순서: 1) 꺼지는 것(뮤트 켜기·센드 끄기) 2) 내려가는 레벨 3) 켜지는 것(뮤트 풀기·센드 켜기) 4) 올라가는 레벨.
        → 옛 값이 큰 채널은 소리가 나기 전에 먼저 낮아진다(뮤트를 풀 때 +10 dB 가 잠깐 나가던 것 방지).
        ★내린 값은 콘솔이 돌려준 값으로 확인한다 — 내려가지 않았으면 그 채널은 뮤트를 풀지도 올리지도 않고 마지막에 오류를 낸다.
        record(undo) 는 첫 쓰기 '전에' 불린다 — 도중에 시간 초과가 나도 되돌리기 값이 남는다(record 가 실패하면 아무것도 쓰지 않고 중단).
        confirmed=True 는 확인 없이 통과(되돌리기 전용). 일반 적용은 confirm_token(NeedConfirm.token)이 지금 적용할 계획 전체(scene_key 의 씬·모든 변경)와 같아야 한다."""
        import time as _t
        with safety.WRITE_LOCK():
            unknown = []
            changes = self.diff_state(values, unknown=unknown)
            if unknown:      # 지금 값을 모르는 항목이 있으면 뮤트를 풀거나 올릴 때 얼마나 크게 열릴지 알 수 없다 → 아무것도 쓰지 않고 거부
                raise ToolError(f"콘솔에서 현재 값을 읽지 못한 항목이 {len(unknown)}개 있어(예: {unknown[0]}) 적용하지 않았습니다. "
                                f"콘솔 연결을 확인하고 다시 시도하세요. 콘솔은 바뀌지 않았습니다.")
            is_sw = lambda c: c["addr"].endswith("/mute") or c["addr"].endswith("/on")      # 주소는 diff_state 가 표준 철자로 맞춰 준 것
            big = [c for c in changes if not is_sw(c) and float(c["to"]) > float(c["from"])
                   and safety.raise_needs_confirm(float(c["from"]), float(c["to"]))]
            if big and not confirmed:
                tok = self._confirm_token(changes, scene_key)
                if confirm_token != tok:      # 확인이 없거나, 확인한 뒤 콘솔이 바뀌어 지금 바뀔 계획이 달라졌다 → 새로 확인
                    e = NeedConfirm(self._plan_text(changes, big))
                    e.token = tok
                    e.plan = [c["text"] for c in changes]      # 토큰이 묶는 계획 전체(화면이 그대로 보여 준다)
                    raise e
            undo = {c["addr"]: c["from"] for c in changes}
            if record is not None and changes:
                record(undo)
            levels = [c for c in changes if not is_sw(c)]
            switches = [c for c in changes if is_sw(c)]
            offs = [c for c in switches if (c["addr"].endswith("/mute") and c["to"]) or (c["addr"].endswith("/on") and not c["to"])]
            ons = [c for c in switches if c not in offs]
            down = [c for c in levels if float(c["to"]) < float(c["from"])]
            up = [c for c in levels if c not in down]
            gate = self._gate(values)          # 모든 쓰기가 지나가는 관문 — 내리기 확인·소리 길 의존은 여기서만 판단한다
            not_taken = []                     # 올리기·복원 값이 확인되지 않은 주소

            def fade(group, lowering):
                steps = max(1, int(fade_ms) // 50) if fade_ms else 1
                ramps = [self._ramp(c["from"], c["to"], steps) for c in group]
                for i in range(max((len(rp) for rp in ramps), default=0)):      # 가장 긴 램프 기준 — 짧은 채널은 끝값을 되풀이
                    for c, rp in zip(group, ramps):
                        gate.send(c["addr"], float(rp[min(i, len(rp) - 1)]), opening=not lowering)
                    if steps > 1:
                        _t.sleep(fade_ms / 1000 / steps)
                for c in group:     # 마지막 값 확실히(+ 콘솔이 돌려준 값으로 확인: 읽지 못하면 미확인으로 재확인). 올리는 쪽(되돌리기 복원 포함)은 목표와 양쪽으로 맞아야 한다
                    ok, _g = gate.lower(c["addr"], c["to"], exact=not lowering, opening=not lowering, raise_timeout=not lowering)
                    if not ok and not lowering:
                        not_taken.append(c["addr"])
            not_closed = [c["addr"] for c in offs if not gate.close(c["addr"], int(c["to"]))]      # 닫는 쓰기(뮤트 켜기·센드 끄기)도 읽어 확인(round-9 C1)
            if not_closed:
                # 닫힘이 확인되지 않았다 — 그 길로 이어진 어떤 레벨도 올리거나 페이드하지 않는다(올리기 0건)
                raise ToolError("뮤트를 켜거나 센드를 끄는 쓰기를 했는데 콘솔이 그대로라고 답한 곳이 있어 레벨을 올리거나 켜지 않았습니다(올리기 쓰기는 하나도 하지 않음): "
                                + ", ".join(sorted(not_closed)) + ". 콘솔 연결을 확인하고 되돌리기를 쓰거나 다시 시도하세요.")
            fade(down, lowering=True)
            if gate.failed:
                # 열거나 올리는 쓰기를 '하기 전에' 멈춘다 — 내리기가 확인되지 않은 곳이 하나라도 있으면 어떤 열기도 쓰지 않는다(이미 켜져 있는 길을 통해 들리는 경우 포함)
                raise ToolError("레벨을 내렸는데 콘솔이 그대로라고 답한 곳이 있어 켜거나 뮤트를 풀거나 올리지 않았습니다(켜기 쓰기는 하나도 하지 않음, 내리기까지만 적용됨): "
                                + ", ".join(sorted(gate.failed.values())) + ". 콘솔 연결을 확인하고 되돌리기를 쓰거나 다시 시도하세요.")
            hit = sorted({a for c in ons + up for a in gate.blocked(c["addr"])})
            if hit:      # 이전 요청에서 내리기가 확인되지 않은 곳과 이어진 열기는, 이 요청의 열기를 하나도 쓰기 전에 거부
                raise ToolError("앞선 요청에서 레벨이 바뀌지 않은 곳(" + ", ".join(hit) + ")과 이어져 있어 켜거나 뮤트를 풀거나 올리지 않았습니다(켜기 쓰기는 하나도 하지 않음). "
                                "콘솔 연결을 확인하고 그 레벨을 다시 맞춘 뒤 시도하세요.")
            for c in ons:
                gate.set(c["addr"], int(c["to"]))
            fade(up, lowering=False)
            if not_taken:
                raise ToolError("올리거나 되돌린 값을 콘솔이 받아들이지 않은 곳이 있습니다: " + ", ".join(sorted(not_taken)) + ". 되돌리기 정보는 남겨 둡니다 — 콘솔 연결을 확인하고 다시 시도하세요.")
            return changes, undo

    @staticmethod
    def _plan_text(changes, big):
        """확인창·AI 가 보는 계획 전체 — 큰 상승, 켜기·뮤트 풀기, 그 밖의 모든 변경을 빠짐없이."""
        sw = lambda c: c["addr"].endswith("/mute") or c["addr"].endswith("/on")
        opens = [c for c in changes if sw(c) and ((c["addr"].endswith("/mute") and not c["to"]) or (c["addr"].endswith("/on") and c["to"]))]
        shown = {id(c) for c in big} | {id(c) for c in opens}
        rest = [c for c in changes if id(c) not in shown]
        parts = [f"적용할 계획 전체 {len(changes)}곳."]
        if big:
            parts.append(f"레벨을 한 번에 {MAX_RAISE_DB:.0f} dB 넘게 올리는 곳 {len(big)}곳(하울링 위험): " + " / ".join(c["text"] for c in big) + ".")
        if opens:
            parts.append(f"뮤트를 풀거나 켜는 곳 {len(opens)}곳: " + " / ".join(c["text"] for c in opens) + ".")
        if rest:
            parts.append(f"그 밖의 변경 {len(rest)}곳: " + " / ".join(c["text"] for c in rest) + ".")
        return " ".join(parts) + " 확인 뒤 다시 적용하세요."

    # AI 도구: 예배 순서
    def list_scenes(self):
        from scenes import STORE, SCOPE_LABELS
        out = []
        for s in STORE.scenes:
            try:
                unk = []
                n_diff = len(self.diff_state(s.get("values", {}), unknown=unk))
                if unk:       # 읽지 못한 주소가 있으면 '같음'이라고 말하지 않는다
                    n_diff = f"읽지 못한 항목 {len(unk)}개 — 비교 불가"
            except IncompatibleScene:
                n_diff = "이 콘솔에서는 쓸 수 없음(다른 기종용)"
            out.append({"이름": s["name"], "담은_것": [SCOPE_LABELS[k] for k, v in s.get("scope", {}).items() if v],
                        "항목_수": len(s.get("values", {})), "지금과_다른_항목_수": n_diff})
        return {"예배_순서": out, "마지막_적용": next((s["name"] for s in STORE.scenes if s["id"] == STORE.active_id), None)}

    def compare_scene(self, name, tolerance_db=1.0):
        """기준 예배 순서와 지금 콘솔을 비교(읽기만 함). 큰 차이부터, 채널 편성이 달라진 것도 알려 줌."""
        from scenes import STORE
        sc = STORE.find(name)
        if not sc:
            raise ToolError(f"'{name}' 예배 순서가 없습니다. list_scenes 로 이름을 확인하세요.")
        tol = max(0.15, float(tolerance_db))
        vals = sc.get("values", {})
        diffs = self.diff_state(vals, tol)
        names = {}
        rows = []
        for c in diffs:
            sw = c["addr"].endswith("/mute") or c["addr"].endswith("/on")
            delta = None if sw else round(float(c["from"]) - float(c["to"]), 1)
            if c["from"] is not None and not sw and (float(c["from"]) <= -143.9 or float(c["to"]) <= -143.9):
                delta = None
            big = sw or delta is None or abs(delta) >= 3
            now_s, base_s = self._fmt(c["addr"], c["from"]), self._fmt(c["addr"], c["to"])
            note = f"{c['who']} {c['what']}: 지금 {now_s} / 기준 {base_s}" + ("" if delta is None else f" (지금이 {abs(delta):.1f} dB {'큼' if delta > 0 else '작음'})")
            rows.append({"대상": c["who"], "항목": c["what"], "지금": now_s, "기준": base_s,
                         "차이_dB": delta, "중요도": "큼" if big else "작음", "설명": note})
        rows.sort(key=lambda r: (r["중요도"] != "큼", -(abs(r["차이_dB"]) if r["차이_dB"] is not None else 99)))
        # 채널 편성: 기준에 있던 채널 vs 지금 쓰는 채널
        base_ch = sorted({int(a.split("/")[2]) for a in vals if a.startswith("/ch/")})
        now_ch = self._used_channels()
        added = [{"채널": ch, "이름": self._name("ch", ch)} for ch in now_ch if base_ch and ch not in base_ch]
        gone = [{"채널": ch, "이름": self._name("ch", ch) or "(이름 없음)"} for ch in base_ch if ch not in now_ch]
        big = [r for r in rows if r["중요도"] == "큼"]
        if not rows and not added and not gone:
            summary = f"‘{sc['name']}’ 기준과 거의 같습니다(±{tol:g}dB 이내)."
        else:
            summary = (f"‘{sc['name']}’ 기준과 다른 곳 {len(rows)}곳(큰 차이 {len(big)}곳)"
                       + (f", 새로 쓰는 채널 {len(added)}개" if added else "") + (f", 안 쓰게 된 채널 {len(gone)}개" if gone else "") + ".")
        return {"기준": sc["name"], "요약": summary, "허용오차_dB": tol,
                "새로_쓰는_채널(기준에 없음)": added, "안_쓰게_된_채널": gone,
                "다른_항목": rows[:60], "다른_항목_수": len(rows),
                "안내": "비교만 했고 콘솔은 바꾸지 않았습니다. 기준대로 되돌리려면 사용자 확인 후 recall_scene 을 쓰세요. "
                        "기준에 없던 채널의 설정은 이 비교로 알 수 없으니, 새 편성이면 기준에 '다른 이름으로' 새로 저장하라고 권하세요."}

    # -------------------------------------------------- 첫 설정 · 편성 추천 · 사운드체크
    def set_channel_name(self, channel, name):
        ch = int(channel)
        self._check("ch", ch)
        before = self._name("ch", ch)
        name = "".join(c for c in str(name) if c.isprintable()).strip()[:self.NAME_MAX]     # 제어 문자(NUL 등) 제거 + 길이 제한
        self.w.send(f"/ch/{ch}/name", name)
        import time as _t
        _t.sleep(0.05)
        return {"채널": ch, "이전": before, "현재": self._name("ch", ch)}

    def _dca_supported(self):
        return False

    def plan_setup(self, items, overwrite=False):
        import church_setup as cs
        try:
            slots = cs.chosen_slots(items)
        except ValueError as e:
            raise ToolError(str(e))
        if not slots:
            raise ToolError("쓰는 악기·마이크를 하나 이상 고르세요.")
        rows = []
        for ch, key, nm, grp in slots:
            if ch > self.LIMITS["ch"]:
                continue
            cur = self._name("ch", ch)
            if cur == nm:
                act = "이미 같음"
            elif cur and not overwrite:
                act = "건너뜀(이미 다른 이름)"
            else:
                act = "덮어씀" if cur else "이름 붙임"
            rows.append({"채널": ch, "키": key, "현재": cur, "새이름": nm, "묶음": cs.GROUPS[grp][0], "처리": act})
        dca = []
        if self._dca_supported():
            for g, (gname, _) in cs.GROUPS.items():
                members = [r["채널"] for r in rows if r["묶음"] == gname and not r["처리"].startswith("건너뜀")]
                if members:
                    dca.append({"dca": cs.DCA_OF[g], "이름": gname, "채널": members})
        return {"채널": rows, "DCA": dca,
                "요약": f"이름 {sum(1 for r in rows if r['처리'] in ('이름 붙임', '덮어씀'))}곳 바뀜, "
                        f"{sum(1 for r in rows if r['처리'].startswith('건너뜀'))}곳 건너뜀"
                        + (f", DCA {len(dca)}개 배정" if dca else (" (이 콘솔은 DCA 자동 배정을 지원하지 않아 이름만 붙입니다)" if not self._dca_supported() else "")),
                "안내": "게인·페이더·소리는 바꾸지 않습니다. 쓰지 않는 칸은 그대로 둡니다."}

    def apply_setup(self, items, overwrite=False, confirmed=False):
        plan = self.plan_setup(items, overwrite)
        if not confirmed:
            raise ToolError("채널 이름이 한꺼번에 바뀝니다: " + plan["요약"] + ". 사용자에게 계획을 보여 주고 확인받은 뒤 confirmed=true 로 다시 호출하세요.")
        undo = {"names": {}, "dca": [], "dca_names": {}}
        for r in plan["채널"]:
            if r["처리"] in ("이름 붙임", "덮어씀"):
                undo["names"][r["채널"]] = r["현재"]
                self.w.send(f"/ch/{r['채널']}/name", r["새이름"])
        for d in plan["DCA"]:
            try:
                undo["dca_names"][d["dca"]] = self._name("dca", d["dca"])
                self.w.send(f"/dca/{d['dca']}/name", d["이름"])
            except Exception:
                pass
            for ch in d["채널"]:
                try:
                    before = self.get_dca_assignments_for(ch)
                    if d["dca"] not in before:
                        self.set_dca_assign(ch, d["dca"], True)
                        undo["dca"].append((ch, d["dca"]))
                except ToolError:
                    pass
        self._setup_undo = undo
        import time as _t
        _t.sleep(0.1)
        return {"적용됨": plan["요약"], "이름_바뀐_채널": sorted(undo["names"]), "DCA_배정": len(undo["dca"]), "되돌리기": "undo_setup"}

    def get_dca_assignments_for(self, ch):
        return []

    def undo_setup(self):
        u = getattr(self, "_setup_undo", None)
        if not u:
            raise ToolError("되돌릴 첫 설정 변경이 없습니다.")
        for ch, old in u["names"].items():
            self.w.send(f"/ch/{ch}/name", old)
        for ch, d in u["dca"]:
            try:
                self.set_dca_assign(ch, d, False)
            except ToolError:
                pass
        for d, old in u.get("dca_names", {}).items():
            try:
                self.w.send(f"/dca/{d}/name", old)
            except Exception:
                pass
        self._setup_undo = None
        return {"되돌림": True, "이름": len(u["names"]), "DCA": len(u["dca"])}

    def suggest_scene(self):
        """저장된 예배 순서 중 지금 '켜져 있는 채널' 구성이 가장 닮은 순서."""
        from scenes import STORE
        if not STORE.scenes:
            raise ToolError("저장된 예배 순서가 없습니다. 먼저 '지금 상태 저장'으로 기준을 만들어 두세요.")
        now = {}
        for ch in self._used_channels():
            m = self._num(f"/ch/{ch}/mute")
            f = self._num(f"/ch/{ch}/fdr")
            now[ch] = (not int(m or 0)) and f is not None and f > -60
        now_on = {c for c, on in now.items() if on}
        out = []
        for sc in STORE.scenes:
            v = sc.get("values", {})
            chans = {int(a.split("/")[2]) for a in v if a.startswith("/ch/")}
            if not chans:
                continue
            on = set()
            for c in chans:
                mute = v.get(f"/ch/{c}/mute")
                fdr = v.get(f"/ch/{c}/fdr")
                if mute is not None:
                    if not int(mute) and (fdr is None or fdr > -60):
                        on.add(c)
                elif fdr is not None and fdr > -60:
                    on.add(c)
            union = on | now_on
            score = 100.0 if not union else 100.0 * len(on & now_on) / len(union)
            nm = lambda c: self._name("ch", c) or f"{c}번"
            out.append({"이름": sc["name"], "편성": sc.get("lineup") or "", "일치율_%": round(score),
                        "기준엔_켜짐_지금은_꺼짐": [nm(c) for c in sorted(on - now_on)],
                        "지금은_켜짐_기준엔_없음": [nm(c) for c in sorted(now_on - on)],
                        "id": sc["id"]})
        out.sort(key=lambda r: -r["일치율_%"])
        return {"추천": out[:3], "지금_켜진_채널_수": len(now_on),
                "안내": "켜짐 = 뮤트가 아니고 페이더가 -60dB보다 위. 일치율이 낮으면 새 편성이니, 가장 가까운 것을 불러온 뒤 맞추고 '다른 이름으로' 저장하세요."}

    # 사운드체크: 목표는 최대 입력 레벨 -9 dB (적정 -14 ~ -6 dB)
    SC_TARGET, SC_LO, SC_HI = -9.0, -14.0, -6.0

    @classmethod
    def soundcheck_verdict(cls, peak_db):
        p = float(peak_db)
        if p <= -70:
            return "신호없음", None, "신호가 거의 없어요. 마이크 연결·뮤트·팬텀 전원·입력 단자를 확인하세요."
        delta = max(-12.0, min(12.0, round((cls.SC_TARGET - p) * 2) / 2))
        if p > -3:
            return "너무큼", delta, "찌그러질 위험이 있어요. 게인을 내리세요."
        if p > cls.SC_HI:
            return "조금큼", delta, "조금 커요. 게인을 약간 내리면 여유가 생겨요."
        if p >= cls.SC_LO:
            return "적정", 0.0, "좋아요. 이대로 두세요."
        if p >= -24:
            return "조금작음", delta, "조금 작아요. 게인을 올리면 잡음이 줄어요."
        return "작음", delta, "많이 작아요. 게인을 올리세요(마이크가 입에서 먼지도 확인)."

    def _gain_now(self, ch):
        try:
            addr = self._param_spec(ch, "gain")[0]
            return self._num_opt(addr)
        except (ToolError, TimeoutError):
            return None

    def soundcheck_judge(self, channel, peak_db):
        ch = int(channel)
        self._check("ch", ch)
        verdict, delta, msg = self.soundcheck_verdict(peak_db)
        cur = self._gain_now(ch)
        r = {"채널": ch, "이름": self._name("ch", ch), "최대_입력레벨_dB": round(float(peak_db), 1), "판정": verdict, "안내": msg,
             "지금_게인_dB": None if cur is None else round(cur, 1)}
        if delta:
            r["제안_게인_변경_dB"] = delta
            if cur is not None:
                r["제안_게인_dB"] = round(cur + delta, 1)
            r["적용방법"] = "사용자가 원하면 set_channel_param(param=gain)으로 적용(3dB 넘게 올리면 확인 필요). 게인을 바꾼 뒤에는 다시 한 번 재 보도록 권하세요."
        return r

    def save_scene(self, name, include_monitor_sends=False, include_main_sends=False, include_bus_masters=False, lineup=None):
        from scenes import STORE
        scope = {"mute": True, "fader": True, "sends": bool(include_monitor_sends),
                 "mains": bool(include_main_sends), "buses": bool(include_bus_masters)}
        s = STORE.upsert(name, self.capture_state(scope), scope, lineup=lineup)
        return {"저장됨": s["name"], "항목_수": len(s["values"])}

    def recall_scene(self, name, preview_only=False, confirm_token=None):
        from scenes import STORE
        s = STORE.find(name)
        if not s:
            raise ToolError(f"'{name}' 예배 순서가 없습니다. list_scenes 로 이름을 확인하세요.")
        if preview_only:
            unk = []
            d = self.diff_state(s["values"], unknown=unk)
            r = {"순서": s["name"], "바뀔_항목": [c["text"] for c in d][:40], "바뀔_항목_수": len(d)}
            if unk:
                r["읽지_못한_항목_수"] = len(unk)
                r["주의"] = "콘솔이 현재 값을 알려 주지 않은 항목이 있어 비교하지 못했습니다. 이 상태로는 적용되지 않습니다."
            return r
        with safety.WRITE_LOCK():
            def record(undo):      # 쓰기 전에 되돌리기 값부터 남긴다(도중에 실패해도 되돌릴 수 있게; 못 남기면 아무것도 쓰지 않고 멈춤)
                try:
                    STORE.last_undo = {"scene": s["name"], "values": undo, "at": __import__("time").strftime("%H:%M:%S"), "console": self.console_id()}
                except ValueError as e:
                    raise ToolError(str(e))
            try:
                changes, undo = self.apply_state(s["values"], record=record, confirm_token=confirm_token, scene_key=s["id"])
            except NeedConfirm as e:       # AI 도구에는 토큰을 메시지로 알려 준다(화면은 응답의 confirmToken 필드를 씀)
                e2 = NeedConfirm(f"{e} (확인하려면 confirm_token=\"{e.token}\" 를 붙여 다시 호출)")
                e2.token = e.token
                raise e2
            STORE.active_id = s["id"]
        return {"적용됨": s["name"], "바뀐_항목": [c["text"] for c in changes][:40], "바뀐_항목_수": len(changes),
                "되돌리기": "되돌리기 값은 scenes 파일 옆에 저장되어, 화면의 되돌리기 버튼으로도 이전 상태로 돌아갈 수 있습니다(가장 최근 적용 1건)."}

    # -------------------------------------------------- 목소리 EQ (성별·나이·마이크 프리셋)
    def _voice_undo(self, ch):
        if not hasattr(self, "voice_undo_stack"):
            self.voice_undo_stack = {}
        return self.voice_undo_stack.setdefault(int(ch), [])

    def voice_eq_preset(self, channel, gender, age, mic="handheld", use="speech", preview_only=False):
        import voice_eq
        self._check("ch", channel)
        try:
            r = voice_eq.apply(self, channel, gender, age, mic, use, preview=bool(preview_only), record=self._voice_undo(channel).append)
        except ValueError as e:
            raise ToolError(str(e))
        r.pop("undo", None)
        r["안내"] = "미리보기입니다. 적용하려면 preview_only 없이 다시 호출하세요." if preview_only else \
            "적용했어요. 실제로 들어 보고 먹먹함·또렷함·치찰음 등을 voice_eq_tweak 으로 조금씩 다듬으세요. 되돌리기 가능."
        return r

    def voice_eq_tweak(self, channel, kind=None, undo=False):
        import voice_eq
        self._check("ch", channel)
        if undo:
            stack = self._voice_undo(channel)
            if not stack:
                raise ToolError("되돌릴 목소리 EQ 변경이 없습니다.")
            voice_eq.restore(self, channel, stack[-1])      # 다 되돌린 뒤에 꺼낸다(도중에 실패하면 되돌리기 값이 남아 다시 시도 가능)
            stack.pop()
            return {"채널": int(channel), "되돌림": True, "남은_되돌리기": len(stack)}
        if not kind:
            raise ToolError("kind 를 골라 주세요.")
        try:
            r = voice_eq.tweak(self, channel, kind, record=self._voice_undo(channel).append)
        except ValueError as e:
            raise ToolError(str(e))
        r.pop("undo", None)
        return r

    # -------------------------------------------------- 컴프 (용도별 시작값·다듬기·빈티지 모델 세부값)
    DYN_LABELS = {"in": "입력 (높일수록 많이 누름)", "out": "출력", "att": "어택", "rel": "릴리즈", "ratio": "비율", "gain": "게인",
                  "mix": "섞는 양 %", "thr": "문턱", "knee": "니", "peak": "피크 리덕션", "comp": "컴프 양", "drive": "드라이브",
                  "hpf": "사이드체인 로우컷", "lim": "리미트"}

    DYN_LEVEL_PARAMS = frozenset({"gain", "out", "in", "thr", "drive", "mix"})      # 소리 크기·누르는 양에 영향을 주는 컴프 값(dB·% 형). 어택·릴리즈·비율 같은 시간·비율 값은 읽어 확인하지 않는다

    def dyn_raw_params(self, ch):
        """빈티지 컴프(76LA 등)의 세부값 — 콘솔에 있는 그대로 [이름, 값, 표시]"""
        try:
            names = self.w.get(f"/ch/{int(ch)}/dyn")
        except TimeoutError:
            return []
        out = []
        for p in names:
            if p in ("on", "mdl") or p.startswith("$"):
                continue
            try:
                args = self.w.get(f"/ch/{int(ch)}/dyn/{p}")
            except TimeoutError:
                continue
            num = number_of(args)
            out.append({"이름": p, "설명": self.DYN_LABELS.get(p, p), "표시값": text_of(args),
                        "값": num if isinstance(num, (int, float)) and len(args) > 1 else None})
        return out

    def set_dyn_raw(self, channel, param, value):
        ch = int(channel)
        self._check("ch", ch)
        names = {p["이름"] for p in self.dyn_raw_params(ch)}
        if param not in names:
            raise ToolError(f"이 컴프에는 '{param}' 값이 없습니다. 고를 수 있는 것: {', '.join(sorted(names))}")
        cur = self._num_opt(f"/ch/{ch}/dyn/{param}")
        addr = f"/ch/{ch}/dyn/{param}"
        raw = self._raw(value, param)
        if param in self.DYN_LEVEL_PARAMS:
            # 소리 크기에 영향을 주는 값(게인·출력·입력·문턱·드라이브·섞는 양)은 쓰고 읽어 확인한다(round-8 T2).
            # 안 먹으면 오류로 알리고 공유 실패로 기억해, 뒤따르는 컴프 켜기가 이전 보정 값으로 켜지지 않게 한다.
            ok, got = self._gate().lower(addr, raw, exact=True, raise_timeout=True)
            if not ok:
                raise ToolError(f"컴프 '{param}' 을(를) {raw:g} 로 썼는데 콘솔이 {None if got is None else round(got, 2)} 라고 답해(확인되지 않음) "
                                "바뀌지 않았습니다 — 이 채널의 컴프를 켜지 않습니다. 콘솔 연결을 확인하고 다시 시도하세요.")
            return {"채널": ch, "설정": param, "이전": cur, "현재": got}
        new = number_of(self._gate().set(addr, raw))      # 'on' 같은 켜기 값이면 관문이 막는다
        return {"채널": ch, "설정": param, "이전": cur, "현재": new}

    def comp_preset(self, channel, preset, preview_only=False):
        import compressor
        self._check("ch", channel)
        try:
            r = compressor.apply(self, channel, preset, preview=bool(preview_only), record=self._voice_undo(channel).append)
        except ValueError as e:
            raise ToolError(str(e))
        r.pop("undo", None)
        return r

    def comp_tweak(self, channel, kind):
        import compressor
        self._check("ch", channel)
        try:
            r = compressor.tweak(self, channel, kind, record=self._voice_undo(channel).append)
        except ValueError as e:
            raise ToolError(str(e))
        r.pop("undo", None)
        return r

    # -------------------------------------------------- 톤 프리셋 (악기·우리 교회 톤·복사)
    def tone_preset(self, channel, preset=None, from_channel=None, preview_only=False):
        import tones
        self._check("ch", channel)
        try:
            if from_channel:
                self._check("ch", from_channel)
                if int(from_channel) == int(channel):
                    raise ToolError("같은 채널로는 복사할 수 없습니다.")
                items = tones.saved_items(tones.capture(self, int(from_channel)))
                title = f"{self._name('ch', int(from_channel)) or '채널 ' + str(from_channel)} 톤 복사"
                why = [f"채널 {from_channel}의 로우컷·EQ·컴프를 그대로 가져옴"]
            elif preset in tones.INSTRUMENTS:
                items, why = tones.instrument_items(preset)
                title = tones.INSTRUMENTS[preset]["label"]
            else:
                t = tones.STORE.find(preset)
                if t is None:
                    names = list(tones.INSTRUMENTS) + [x["name"] for x in tones.STORE.tones]
                    raise ToolError(f"'{preset}' 톤이 없습니다. 고를 수 있는 것: {', '.join(names)}")
                items, title = tones.saved_items(t["values"]), f"우리 교회 톤 ‘{t['name']}’"
                why = [f"{t.get('saved', '')}에 {t.get('source', '')}에서 저장한 톤"]
            r = tones.apply_items(self, channel, items, preview=bool(preview_only), record=self._voice_undo(channel).append)
        except ValueError as e:
            raise ToolError(str(e))
        r.pop("undo", None)
        r.update(preset=title, why=why)
        return r

    def tone_save(self, channel, name):
        import tones
        self._check("ch", channel)
        vals = tones.capture(self, int(channel))
        src = f"{self._name('ch', int(channel)) or '채널'} (채널 {int(channel)})"
        try:
            t = tones.STORE.save(name, vals, src)
        except ValueError as e:
            raise ToolError(str(e))
        return {"저장": t["name"], "항목_수": len([k for k in vals if not k.startswith("_")]), "출처": src}

    # -------------------------------------------------- 미터 · RTA · 하울링 (WING·X32 공통)
    CLIP_DB = -3.0
    EQ_BANDS = 6          # WING 메인 EQ(STD 모델)의 일반 밴드 1~6

    def meter_data(self):
        """화면·AI 공용: 채널·버스·메인 레벨(dBFS)."""
        m = self.w.meters()
        t = min(v[0] for v in m.values())
        chans = [{"ch": i + 1, "name": self._name("ch", i + 1), "db": round(db, 1)} for i, db in enumerate(m["ch"][1])]
        buses = [{"bus": i + 1, "name": self._name("bus", i + 1), "db": round(db, 1)} for i, db in enumerate(m["bus"][1])]
        main = [{"main": i + 1, "name": self._name("main", i + 1) or f"MAIN {i + 1}", "db": round(db, 1)}
                for i, db in enumerate(m["main"][1])]
        return {"channels": chans, "buses": buses, "main": main, "at": t}

    def _rta_from(self, t, v):
        n = len(v)
        if n == 0:
            raise ToolError("RTA 값을 받지 못했습니다. 콘솔에서 RTA 가 켜져 있는지 확인하세요.")
        lo, hi = 20.0, 20000.0
        return {"hz": [round(lo * (hi / lo) ** ((i + .5) / n)) for i in range(n)], "db": [round(x, 1) for x in v], "at": t}

    def rta_data(self):
        t, v = self.w.rta()
        return self._rta_from(t, v)

    def get_meters(self):
        d = self.meter_data()
        named = {c["ch"] for c in d["channels"] if c["name"]}
        active = [c for c in d["channels"] if c["db"] > -80 and (c["name"] or c["db"] > -60)]
        active.sort(key=lambda c: -c["db"])
        return {
            "소리나는_채널": [{"채널": c["ch"], "이름": c["name"], "dB": c["db"]} for c in active],
            "클립_위험": [c["ch"] for c in active if c["db"] > self.CLIP_DB],
            "이름있는데_조용한_채널": [c["ch"] for c in d["channels"] if c["ch"] in named and c["db"] <= -80],
            "버스": [{"버스": b["bus"], "이름": b["name"], "dB": b["db"]} for b in d["buses"] if b["db"] > -80],
            "메인": d["main"],
            "안내": "순간 값입니다. 말하는 중·연주 중에 두세 번 보세요. dB 는 0(최대)에서 얼마나 낮은지입니다.",
        }

    def get_rta(self):
        d = self.rta_data()
        pairs = sorted(zip(d["hz"], d["db"]), key=lambda p: -p[1])[:5]
        return {"가장_큰_대역_Hz": [{"Hz": h, "dB": x} for h, x in pairs], "대역_수": len(d["hz"]),
                "안내": "하울링은 보통 한두 대역이 좁게 솟습니다. 같은 대역이 계속 가장 크면 그 주파수를 의심하세요."}

    def detect_feedback(self, samples=12, gap=0.12):
        import x32_osc
        frames, last, hz = [], None, None
        deadline = time.time() + samples * gap * 4 + 1.5
        while len(frames) < samples and time.time() < deadline:
            d = self.rta_data()
            if d["at"] != last:
                frames.append(d["db"])
                last, hz = d["at"], d["hz"]
            time.sleep(gap)
        if len(frames) < 4:
            raise ToolError("RTA 값을 충분히 받지 못했습니다. 콘솔에서 RTA 입력이 켜져 있는지 확인하세요.")
        found = x32_osc.find_feedback(frames, hz)
        return {"하울링_의심": [{"Hz": c["hz"], "솟은_정도_dB": c["prom"], "크기_dB": c["level"], "커지는_중": c["rising"]} for c in found],
                "판단": ("뚜렷하게 솟은 대역이 없습니다. 지금은 하울링이 아닐 수 있어요." if not found else
                         "가장 위가 가장 의심되는 주파수입니다. 커지는 중이면 더 확실합니다."),
                "안내": "RTA 입력이 메인 LR 일 때 가장 정확합니다. 하울링이 나는 순간에 다시 시험해 보세요."}

    def _eq_model_ok(self):
        """WING 은 EQ 모델(STD, SOUL …)마다 주소가 다릅니다. STD 일 때만 노치를 걸어요."""
        try:
            mdl = text_of(self.w.get("/main/1/eq/mdl")).strip().upper()
        except TimeoutError:
            return True
        return mdl in ("", "STD")

    def _get_band_type(self, b):
        return None

    def _set_band_type(self, b, v):
        pass

    def _main_band(self, b):
        return {"g": number_of(self.w.get(f"/main/1/eq/{b}g")), "f": number_of(self.w.get(f"/main/1/eq/{b}f")),
                "q": number_of(self.w.get(f"/main/1/eq/{b}q")), "type": self._get_band_type(b)}

    def apply_feedback_notch(self, freq_hz, cut_db=6, confirmed=False, q=8.0):
        f = safety.clamp(self._fin(freq_hz, "주파수"), 20.0, 20000.0)
        cut = safety.clamp(abs(self._fin(cut_db, "깎는 양")), 1.0, 12.0)
        q = safety.clamp(self._fin(8.0 if q is None else q, "폭(Q)"), 1.0, 10.0)      # 화면의 '폭' 슬라이더(1=넓게 … 10=좁게). 기본 8 은 예전 고정값. NaN·무한대는 _fin 이 거부, 범위 밖은 1~10 으로 자른다
        if not confirmed:
            raise ToolError(f"메인 EQ 의 빈 밴드에 {f:.0f} Hz 를 {cut:.0f} dB 깎는 좁은 노치를 겁니다. 메인 소리가 바뀌니 "
                            "사용자에게 확인받은 뒤 confirmed=true 로 다시 호출하세요.")
        if not self._eq_model_ok():
            raise ToolError("메인 EQ 모델이 STD 가 아니라서 이 프로그램이 안전하게 노치를 걸 수 없습니다. 콘솔에서 직접 깎아 주세요.")
        band = None
        for b in range(1, self.EQ_BANDS + 1):
            cur = self._main_band(b)
            if abs(cur["g"] or 0) < 0.1:
                band, prev = b, cur
                break
        if band is None:
            raise ToolError(f"메인 EQ {self.EQ_BANDS}개 밴드가 모두 쓰이고 있어 노치를 걸 자리가 없습니다. 콘솔에서 안 쓰는 밴드를 비워 주세요.")
        eq_was_on = bool(number_of(self.w.get("/main/1/eq/on")))
        self._fb_undo = {"band": band, "prev": prev, "eq_was_on": eq_was_on, "hz": f}      # 쓰기 전에 되돌리기 정보부터(도중에 멈춰도 되돌릴 수 있게)
        gate = self._gate()
        self._set_band_type(band, None)
        # 주파수·폭을 먼저 쓰고 '실제로 걸린 값'을 읽어 확인한 뒤에야 깎는다(round-9 C4). 콘솔은 값을 가까운 눈금으로 맞추므로(실물: 1000→1002.4 Hz, Q 8→7.98)
        # 주파수는 상대 3 %·폭은 0.1(또는 3 %)까지 같은 값으로 본다. 안 걸렸으면 깎지도, EQ 를 켜지도 않는다(되돌리기 정보는 남김).
        got_f = self._read_near(gate, f"/main/1/eq/{band}f", f, f * 0.03)
        got_q = self._read_near(gate, f"/main/1/eq/{band}q", q, max(0.1, q * 0.03))
        if got_f is None or got_q is None:
            raise ToolError(f"노치의 주파수 {f:.0f} Hz·폭 {q:g} 을(를) 썼는데 콘솔이 주파수 {None if got_f is None else round(got_f, 1)}·폭 {None if got_q is None else round(got_q, 2)} 라고 답해 "
                            "(확인되지 않음) 깎지도 EQ 를 켜지도 않았습니다. 콘솔 연결을 확인하고 다시 시도하세요. 밴드는 원래 값으로 되돌릴 수 있습니다(undo_feedback_notch).")
        self._fb_undo["hz"] = round(got_f)
        ok, got = gate.lower(f"/main/1/eq/{band}g", -cut)          # 깎는 값을 쓰고 읽어 확인
        if not ok:
            raise ToolError(f"노치 게인을 {-cut:g} dB 로 썼는데 콘솔이 {None if got is None else round(got, 1)} dB 라고 답해(확인되지 않음) 메인 EQ 를 켜지 않았습니다. "
                            "콘솔 연결을 확인하고 필요하면 undo_feedback_notch 로 되돌리세요.")
        if not eq_was_on:
            gate.set("/main/1/eq/on", 1)          # 켜기는 마지막(깎는 값이 확인된 뒤)
        return {"걸었음": {"밴드": band, "Hz": round(got_f), "폭": round(got_q, 2), "깎음_dB": round(got, 1)},
                "메인EQ": "켜짐", "안내": "계속 나면 같은 주파수를 한 번 더 깎거나 마이크 위치·볼륨을 줄이세요. 되돌리려면 undo_feedback_notch."}

    def _read_near(self, gate, addr, target, tol):
        """target 을 쓰고(관문을 지나) 콘솔이 돌려준 값, 아니면 읽은 값이 tol 안인지 최대 3회 확인. 맞으면 읽은 값, 아니면 None."""
        got = None
        try:
            got = self._reply_num(gate.set(addr, target, opening=False))
        except TimeoutError:
            got = None
        for attempt in range(3):
            if attempt:
                time.sleep(0.05)
                try:
                    got = self._num(addr)
                except TimeoutError:
                    got = None
            if got is not None and math.isfinite(got) and abs(got - target) <= tol:
                return float(got)
        return None

    def undo_feedback_notch(self):
        u = getattr(self, "_fb_undo", None)
        if not u:
            raise ToolError("되돌릴 하울링 노치가 없습니다.")
        b, p = u["band"], u["prev"]
        gate = self._gate()
        if not u["eq_was_on"]:
            if not gate.close("/main/1/eq/on", 0):      # 원래 바이패스였으면 EQ 부터 끄고 꺼졌는지 읽어 확인 — 깎은 값을 먼저 풀면 켜진 EQ 에 중간 모양이 걸린다(round-9 C4)
                raise ToolError("메인 EQ 를 끄는 쓰기를 했는데 콘솔이 꺼졌다고 답하지 않아 노치를 풀지 않았습니다(깎은 채로 둠). 되돌리기 정보는 남겨 둡니다 — 콘솔 연결을 확인하고 다시 시도하세요.")
        ok, got = gate.lower(f"/main/1/eq/{b}g", p["g"], exact=True)      # 복원은 양쪽으로 확인(깎은 채 남았는데 성공으로 보고하지 않음)
        gate.set(f"/main/1/eq/{b}f", p["f"], opening=False)
        gate.set(f"/main/1/eq/{b}q", p["q"], opening=False)
        if p["type"] is not None:
            self._set_band_type(b, p["type"])
        if not ok:
            raise ToolError(f"노치 밴드 게인을 원래 값({p['g']})으로 되돌렸는데 콘솔이 {None if got is None else round(got, 1)} 라고 답했습니다(확인되지 않음). 되돌리기 정보는 남겨 둡니다.")
        self._fb_undo = None
        return {"되돌림": {"밴드": b, "Hz": u["hz"]}}

    # -------------------------------------------------- X32/M32 전용 (WING 에는 없음)
    def _x32_only(self, what):
        raise ToolError(f"‘{what}’ 은(는) X32/M32 전용 기능입니다. WING 에서는 쓸 수 없습니다.")

    def get_dca_assignments(self):
        self._x32_only("DCA 배정 보기")

    def set_dca_assign(self, *a, **k):
        self._x32_only("DCA 배정")

    def list_console_scenes(self):
        self._x32_only("콘솔 Scene 목록")

    def sends_on_fader(self, on=None):
        self._x32_only("Sends on Fader")

    def get_output_patch(self, group=None):
        self._x32_only("출력 단자 보기")

    def set_output_patch(self, group, number, source, position=None, confirmed=False):
        self._x32_only("출력 단자 바꾸기")

    def save_console_scene(self, index, name, note="", confirmed=False):
        self._x32_only("콘솔 Scene 저장")

    def get_scene_safes(self, index):
        self._x32_only("Scene Safes 보기")

    def set_scene_safes(self, index, groups):
        self._x32_only("Scene Safes 설정")

    def set_effect_type(self, slot, type, confirmed=False):
        self._x32_only("이펙트 종류 바꾸기")

    def recall_console_scene(self, *a, **k):
        self._x32_only("콘솔 Scene 불러오기")

    # -------------------------------------------------- dispatcher
    def run(self, name, args):
        fn = getattr(self, name, None)
        if name not in {t["name"] for t in TOOLS} or fn is None:
            return f"알 수 없는 도구: {name}", True
        try:
            return json.dumps(fn(**args), ensure_ascii=False), False
        except ToolError as e:
            return str(e), True
        except TimeoutError as e:
            return str(e), True
        except (TypeError, ValueError) as e:
            return f"잘못된 입력: {e}", True


safety.serialize_methods(WingTools, WRITE_METHODS)
