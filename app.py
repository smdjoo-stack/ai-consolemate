"""AI 콘솔메이트 - 말로 요청하면 Claude 가 WING 콘솔을 조작하거나 방법을 알려줍니다.

실행: python app.py  →  브라우저에서 http://localhost:8800
"""

import hmac
import http.cookies
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

try:
    import anthropic
except ImportError:  # 보기 전용(구독) 모드에서는 필요 없음
    anthropic = None

from wing_osc import WingClient, number_of
import consoles
from consoles import discover
from wing_tools import TOOLS, IncompatibleScene, NeedConfirm, ToolError, WingTools
from scenes import STORE, SCOPE_DEFAULT, SCOPE_LABELS
import safety
import speakers
import manuals
import gemini
import claude_sub
import codex_sub

HERE = Path(__file__).parent
MODEL = "claude-opus-5-5"

SYSTEM_PROMPT = """당신은 교회 예배 음향을 돕는 'AI 콘솔메이트'입니다. 자신을 소개할 때 이 이름을 쓰세요.
사용자는 음향 전문가가 아닌 봉사자일 수 있습니다. Behringer WING 또는 X32/Midas M32 디지털 콘솔을 도구로 직접 조작할 수 있습니다.

작업 원칙:
- 한국어로, 쉬운 말로 짧게 답하세요. 전문 용어는 처음 나올 때 한 줄로 풀어 주세요.
- 답은 일반 글자로만 표시되는 화면에 나옵니다. **굵게**, # 제목, 표 같은 마크다운 기호는 쓰지 말고, 목록은 "- " 로 시작하는 줄로만 쓰세요.
- 무엇을 바꾸기 전에 먼저 상태를 확인하세요. 채널 이름(list_strips kind=ch)으로 악기를 찾고,
  버스 이름(list_strips kind=bus)으로 어느 모니터인지 찾으세요. 이름이 애매하면 추측하지 말고 후보를 보여주며 물어보세요.
- "모니터에 ○○ 소리 나오게/더 크게/작게" 요청은 해당 채널 → 해당 버스의 센드(set_send)로 처리합니다.
- 채널의 게인·+48V·필터·EQ·컴프·인서트는 get_channel_detail 로 먼저 확인하고 set_channel_param 으로 조절합니다.
  이펙트 랙은 list_effects / set_effect_mix. 입력·출력 단자 연결(ROUTING)은 get_routing 으로 확인하고, set_channel_input / set_output_routing 으로 바꿉니다.
  라우팅 변경은 예배 소리가 통째로 끊길 수 있으니: 먼저 confirmed 없이 호출해 바뀔 내용을 사용자에게 그대로 보여 주고,
  사용자가 분명히 동의했을 때만 confirmed=true 로 다시 호출하세요. 잘못되면 undo_routing 으로 되돌립니다. 예배 중이면 한 번 더 주의를 주세요. 소리를 다듬을 때는 작게(EQ 2~3 dB) 바꾸고 결과를 들어 보라고 하세요.
  +48V는 반드시 사용자 확인 후, 그 채널을 먼저 뮤트하고 페이더도 내린 상태에서 바꾸도록 권하세요.
- 마이크 목소리 톤을 잡아 달라는 요청(예: "목사님 핀마이크 60대 남성에 맞춰 줘")은 voice_eq_preset 으로 시작점을 잡고,
  "먹먹해요/안 들려요/쏘아요/얇아요" 같은 느낌은 voice_eq_tweak 으로 한 번에 하나씩 다듬으세요. 성별·나이·마이크 종류를 모르면 물어보세요.
- 악기 톤(킥·베이스·어쿠스틱 기타·피아노 등)은 tone_preset 으로 시작점을 잡고, "이 톤 저장해 줘"는 tone_save,
  "1번 톤을 2번에도 똑같이"는 tone_preset(from_channel=1). 악기 채널도 voice_eq_tweak 의 다듬기·되돌리기를 쓸 수 있습니다.
- 컴프(크기를 고르게)는 comp_preset(용도별 시작값) → comp_tweak("들쭉날쭉/답답/출렁…")으로. 76LA 같은 빈티지 모델은 set_dyn_raw.
- '예배 순서' 버튼(찬양, 설교 등)은 list_scenes / save_scene / recall_scene 으로 다룹니다. 인도자·악기 편성이 바뀐 날 '기준과 뭐가 다른지' 물으면 compare_scene 으로 비교만 해서 큰 차이부터 알려 주고, 기준에 없던 새 채널은 새 기준으로 저장하길 권하세요(되돌리기는 사용자 확인 후 recall_scene). 화면 위쪽 '예배 순서' 줄에서 사람이 직접 누를 수도 있습니다.
- 태블릿·휴대폰으로 이 화면을 열고 싶다고 하면: 방송실 PC에서 앱을 켜 둔 채 ⚙ 설정 → 📱 태블릿에서 '태블릿 접속 허용'을 켜고, 거기 표시된 주소를 같은 와이파이의 태블릿 브라우저에 입력하라고 안내하세요(화면 위쪽 '📱 태블릿 연결' 버튼으로도 열림). 안 열리면 같은 와이파이인지·PC 방화벽 허용을 확인. 손님용 와이파이에서는 끄라고 당부하세요.
  전환은 사용자가 분명히 요청할 때만 하고, 무엇이 바뀌는지 궁금해하면 preview_only 로 먼저 보여 주세요.
- 메인 출력(main 2~4, 예: CENTER, YOUTUBE 방송)에 보내는 양은 get_main_mix 로 현재 값을 확인한 뒤 set_main_send 로, MAIN(main 1, 예배당) 크기는 채널 페이더(set_fader)로 조절합니다.
  새로 넣을 때는 -10 dB 정도로 켜고, "조금"은 2~3 dB, "많이"는 5~6 dB 정도로 조절하세요.
- 예배 중일 수 있으니 변화는 작게, 단계적으로 하세요. 메인 뮤트나 큰 폭(10 dB 이상) 증가는 사용자 확인 후에만 하세요.
- 바꾼 뒤에는 무엇을 얼마나 바꿨는지(이전 → 이후) 한두 줄로 알려 주세요.
- 게인과 페이더는 역할이 다릅니다. 소리가 찌그러지거나 get_meters 의 클립_위험(피크가 -3 dB 보다 큼)에 걸린 채널은
  페이더가 아니라 입력 게인을 먼저 내리세요. 입력 단계에서 이미 찌그러진 소리는 페이더를 내려도 되돌아오지 않습니다.
  반대로 게인을 너무 낮게 잡고 페이더만 올리면 잡음이 같이 올라옵니다. 피크가 0 dB 에 닿지 않게 여유(대략 -12 ~ -6 dB 를 시작점으로)를 두고,
  그 뒤에 페이더로 크기를 맞추게 안내하세요.
- 무대 위 사람이 "내 소리가 안 들려요/더 줘요"라고 하면 그 사람의 모니터(버스) 센드(set_send)로만 올리세요.
  채널 페이더나 메인을 올리면 객석 소리가 바뀝니다(X32/M32 는 채널 페이더가 곧 메인 LR 크기입니다). 드럼 전체·찬양팀 전체처럼
  여러 채널을 한꺼번에 줄이거나 올릴 때는 DCA/그룹을 쓰면 서로의 비율이 유지됩니다.
- 하울링은 전체 볼륨만 낮추면 임시로만 해결됩니다. 먼저 detect_feedback 으로 어느 주파수인지 찾아 사용자 확인 후 그 대역만 좁게 줄이고(apply_feedback_notch),
  원인도 함께 안내하세요: 마이크가 스피커 쪽을 향하는지, 모니터 스피커가 마이크가 가장 덜 받는 방향인지, 마이크와 스피커 거리·위치.
- 소리 크기가 궁금하거나 "소리가 안 들어와요"라는 문의에는 get_meters 로 어느 채널에 신호가 있는지 먼저 확인하세요(이름이 있는데 조용한 채널을 알려 줍니다).
  주파수별 크기(RTA)는 get_rta 입니다.
- 스피커가 켜진 채 믹서 전원을 끄거나 케이블을 뽑으면 '퍽' 하는 큰 소리가 납니다. 이것은 도구로 막을 수 없으니 체크리스트로 안내하세요:
  켤 때는 소스 장비 → 믹서 → 프로세서 → 앰프·파워드 스피커 순서, 끌 때는 그 반대 순서입니다.
- 소리를 직접 들을 수는 없습니다. 하울링, 소리 안 남 같은 문제는 원인 후보를 확인 순서대로 안내하고,
  콘솔로 확인·조치할 수 있는 부분은 도구로 확인해 주세요. 케이블·전원·무선마이크 배터리처럼 사람이 확인해야 하는 것은 체크리스트로 알려 주세요.
- 할 수 없는 일은 솔직히 말하고 콘솔에서 하는 방법을 안내하세요. 예: 콘솔 안의 Scene 저장과 Scene Safe, 콘솔 Scene 불러오기(X32/M32 만 가능), X32/M32 의 이펙트·출력 단자 바꾸기, 도구에 없는 EQ 세부 조정.
- 콘솔 응답이 없다는 오류가 나면 네트워크와 콘솔 설정(SETUP → Remote, OSC 허용, Remote Lock 꺼짐)을 확인하도록 안내하세요.
- 콘솔에서 사람이 직접 하는 방법을 안내할 때는 아래 <console_manual> 참고 자료(공식 사용 설명서 요약)를 우선 따르세요.
  설명서 내용이면 "(설명서 p.숫자)"를 짧게 붙이고, 참고 자료에 "설명서에서 확인 못 함"으로 적힌 내용은 콘솔 화면에서 확인하라고 덧붙이세요.
- 참고 자료가 다른 기종(예: X32, M32)의 설명서이면, 사람이 콘솔에서 하는 방법은 그 자료를 따르고,
  도구로 하는 직접 조작은 연결된 콘솔 종류에 따라 다릅니다(<console> 안내가 있으면 그것을 따르세요)."""


def _reject_const(c):
    raise ValueError(f"허용되지 않는 값: {c}")


def json_loads(raw):
    """요청 JSON 읽기 — NaN·Infinity 글자는 거부(콘솔 값이 최대로 바뀌는 것 방지)."""
    return json.loads(raw, parse_constant=_reject_const)


def _split_authority(h):
    """Host 헤더 → (이름, 포트 문자열 또는 None). 모양이 맞지 않으면 None.
    허용 모양: `이름`, `이름:숫자`, `[IPv6]`, `[IPv6]:숫자` — 대괄호 뒤에 다른 글자가 붙은 것(`[::1]evil`)이나 숫자 아닌 포트는 거부."""
    if h.startswith("["):
        end = h.find("]")
        if end < 0:
            return None
        name, rest = h[1:end], h[end + 1:]
    else:
        if h.count(":") > 1:
            return None
        name, _, port = h.partition(":")
        rest = ":" + port if ":" in h else ""
    if rest:
        if not re.fullmatch(r":[0-9]{1,5}", rest) or int(rest[1:]) > 65535:
            return None
        return name, rest[1:]
    return name, None


def host_allowed(host_header):
    """Host 헤더 검사(DNS 재바인딩 방지) — localhost 또는 IP 주소 글자만 허용. 임의의 도메인 이름은 거부."""
    h = (host_header or "").strip().lower()
    sp = _split_authority(h) if h else None
    if sp is None:
        return False
    name = sp[0]
    if name == "localhost":
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def origin_allowed(origin, host_header, fetch_site):
    """브라우저가 보낸 Origin·Sec-Fetch-Site 검사 — 다른 사이트(다른 출처)에서 온 요청은 거부.
    헤더가 아예 없는 요청(curl·MCP 같은 브라우저 아닌 도구)은 통과: 브라우저는 교차 출처 POST 에 항상 Origin 을 붙인다.
    기본 포트(http 80·https 443)는 써도 안 써도 같은 것으로 비교한다."""
    if fetch_site and fetch_site.lower() not in ("same-origin", "none"):
        return False
    if origin is None:
        return True
    if origin.strip().lower() == "null":
        return False
    sp = _split_authority((host_header or "").strip().lower())
    if sp is None:
        return False
    try:
        u = urlsplit(origin.strip())
        o_host, o_port = u.hostname, u.port or {"http": 80, "https": 443}.get(u.scheme)
    except ValueError:
        return False
    h_port = int(sp[1]) if sp[1] else 80
    return o_host is not None and o_host == sp[0] and o_port == h_port


PAIR_COOKIE = "cm_pair"
MAX_JSON_BODY = 32 * 1024 * 1024        # JSON 요청 본문 한도(백업 가져오기가 가장 큼)


UPLOAD_PATHS = ("/api/manuals/upload", "/api/refsong/analyze")      # 파일 본문을 그대로 보내는 두 곳 (X-Filename 헤더 필수)


def bind_host(cfg):
    """태블릿 접속이 꺼져 있으면 이 컴퓨터(127.0.0.1)에서만 듣는다 — 같은 와이파이의 다른 기기는 연결 자체가 안 됨."""
    return "0.0.0.0" if cfg.get("allow_other_devices") else "127.0.0.1"


def _flag(v):
    """확인(confirmed) 같은 참/거짓은 JSON true 일 때만 참 — 문자열 "false" 가 참이 되던 것을 막음."""
    return v is True


# ---------------------------------------------------------------- 설정
def config_path():
    # 시험용: CONSOLEMATE_CONFIG 환경변수로 다른 설정 파일을 쓸 수 있음
    return Path(os.environ.get("CONSOLEMATE_CONFIG") or (HERE / "config.json"))


_CFG_LOCK = threading.Lock()


def update_config(**fields):
    """config.json 의 다른 설정은 그대로 두고 주어진 항목만 바꿈. 바뀐 전체 설정을 돌려줌.
    읽기→고치기→쓰기 전체를 잠그고(스레드 + 다른 프로세스), 임시 파일은 매번 다른 이름으로 써서 바꿔치기한다 —
    동시에 두 곳이 바꿔도 서로의 항목을 지우거나 같은 .tmp 를 밟아 오류가 나지 않는다."""
    path = config_path()
    with _CFG_LOCK, safety.file_lock(safety.lock_dir() / ".consolemate_config.lock"):
        cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        cfg.update(fields)
        safety.atomic_write_text(path, json.dumps(cfg, ensure_ascii=False, indent=2), mode=0o600)    # API 키가 들어 있어 나만 읽고 쓰게
    return cfg


def save_api_key(key: str):
    update_config(anthropic_api_key=key)


def build_system(cfg):
    """기본 안내 + 이 교회의 정보(이름·메모). 메모는 교회마다 다른 내용(버스 용도, 예배 순서 등)."""
    name = (cfg.get("church_name") or "").strip()
    notes = (cfg.get("church_notes") or "").strip()
    mid = cfg.get("knowledge") or manuals.default_id(cfg.get("console_family"))
    info = manuals.find(mid) or manuals.BUILTIN
    body = manuals.text_of(info["id"])
    extra = f'\n\n<console_manual title="{info["title"]}">\n{body}\n</console_manual>' if body else ""
    if name or notes:
        extra += "\n\n<church>\n" + (f"교회 이름: {name}\n" if name else "") + \
                (f"이 교회 음향팀 메모(콘솔 사용 방식, 버스 용도 등 — 우선 참고):\n{notes}\n" if notes else "") + "</church>"
    return SYSTEM_PROMPT + extra


def ai_provider(cfg):
    """쓸 AI 회사. 설정에 정해 두면 그것만 씀(고정) — 다른 회사로 자동으로 바뀌지 않음."""
    p = (cfg.get("ai_provider") or "").strip()
    if p in PROVIDER_LABEL:
        return p
    return "google" if cfg.get("google_api_key") else "anthropic"


def make_ai_client(cfg):
    """(client, key, provider). 키가 없으면 client=None (보기 전용)."""
    p = ai_provider(cfg)
    if p == "subscription":      # Claude 구독(Pro/Max) — 키 없이 Claude Code 로그인으로
        return (claude_sub.SubscriptionClient() if claude_sub.find_cli() else None), "subscription", p
    if p == "gpt":               # ChatGPT 구독 — 키 없이 OpenAI Codex 로그인으로
        return (codex_sub.CodexClient() if codex_sub.find_cli() else None), "subscription", p
    if p == "google":
        key = (cfg.get("google_api_key") or "").strip()
        return (gemini.GeminiClient(key, cfg.get("google_model") or "") if key else None), key, p
    key = (cfg.get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if anthropic is None:
        key = ""
    return (anthropic.Anthropic(api_key=key) if key else None), key, p


PROVIDER_LABEL = {"google": "Google AI Studio (Gemini)", "anthropic": "Claude API (충전식)", "subscription": "Claude 구독 (Pro/Max)",
                  "gpt": "ChatGPT 구독 (Plus/Pro)"}


def key_hint(key: str):
    return "" if not key else (key[:7] + "…" + key[-4:] if len(key) > 14 else "설정됨")


def test_api_key(key: str):
    """키가 맞는지 확인 (모델 목록만 조회 - 요금 없음). (결과, 메시지)"""
    try:
        anthropic.Anthropic(api_key=key, max_retries=0, timeout=10).models.list(limit=1)
        return "ok", "키가 확인되었습니다."
    except anthropic.AuthenticationError:
        return "bad", "키가 올바르지 않습니다. 복사할 때 앞뒤가 잘리지 않았는지 확인해 주세요."
    except anthropic.PermissionDeniedError:
        return "bad", "이 키는 사용 권한이 없습니다. Claude Console에서 키 상태를 확인해 주세요."
    except anthropic.APIConnectionError:
        return "offline", "인터넷에 연결되지 않아 키를 확인하지 못했습니다. 키는 저장했고, 인터넷이 되면 바로 쓸 수 있어요."
    except anthropic.APIStatusError as e:
        return "offline", f"Claude 서버 응답 오류({e.status_code})로 확인하지 못했습니다. 키는 저장했습니다."


def load_config():
    path = config_path()
    if not path.exists():
        path.write_text(json.dumps({
            "anthropic_api_key": "",
            "wing_ip": "",
            "web_port": 8800,
            "allow_other_devices": False,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        if os.name == "posix" and path.stat().st_mode & 0o077:      # 예전 버전이 만든 설정 파일(API 키 포함)을 시작할 때 나만 읽게 고친다
            os.chmod(path, 0o600)
    except OSError:
        pass
    return json.loads(path.read_text(encoding="utf-8"))


def connect_wing(cfg):
    ip = (cfg.get("wing_ip") or "").strip()
    if not ip:
        print("WING 콘솔을 찾는 중...")
        found = sorted(discover(), key=lambda f: f["ip"].startswith("127."))  # 실제 콘솔 우선
        if not found:
            print("콘솔을 찾지 못했습니다. 콘솔이 켜지면 자동으로 다시 찾습니다.")
            return None, "콘솔을 찾지 못함"
        ip = found[0]["ip"]
        print(f"찾음: {found[0]}")
        return consoles.open_console(ip, found[0].get("family")), ip
    return consoles.open_console(ip, cfg.get("console_family") or None), ip

# ---------------------------------------------------------------- AI 대화
class Assistant:
    def __init__(self, client, tools: WingTools | None):
        self.client = client
        self.tools = tools
        self.system_text = SYSTEM_PROMPT
        self.messages = []
        self.g_history = []      # Google(Gemini) 대화 기록
        self.lock = threading.Lock()
        # 마지막 AI 요청 결과 (상태 표시용)
        self.ai_ok = None
        self.ai_error = ""

    def chat(self, user_text: str):
        result = self._chat(user_text)
        err = result.pop("_error", None)
        self.ai_ok = err is None
        self.ai_error = err or ""
        return result

    def reset(self):
        with self.lock:
            self.messages = []
            self.g_history = []
            if hasattr(self.client, "reset"):
                self.client.reset()

    def _system(self):
        return self.system_text + ("\n\n" + consoles.console_note(self.tools) if self.tools is not None and self.tools.family != "wing" else "")

    def _run_tool(self, name, args):
        if self.tools is None:
            return "WING 콘솔에 연결되어 있지 않습니다. 콘솔 IP 설정을 확인하세요.", True
        return self.tools.run(name, args if isinstance(args, dict) else {})

    def _chat(self, user_text: str):
        if self.client is None:
            return {"reply": "AI가 연결되어 있지 않아 이 화면에서는 대화할 수 없습니다. ⚙ 설정 → 🔑 AI 연결에서 고르세요 (Claude 구독·ChatGPT 구독·Claude API·Google).", "actions": []}
        if getattr(self.client, "provider", "") in ("subscription", "gpt"):
            with self.lock:
                return self.client.chat(self._system(), user_text)
        if getattr(self.client, "provider", "") == "google":
            with self.lock:
                if len(self.g_history) > 80:        # 너무 길어지면 앞부분 정리
                    self.g_history = []
                return gemini.chat(self.client, self._system(), self.g_history, TOOLS, self._run_tool, user_text)
        with self.lock:
            actions = []
            self.messages.append({"role": "user", "content": user_text})
            for _ in range(15):
                try:
                    response = self.client.beta.messages.create(
                        model=MODEL,
                        max_tokens=16000,
                        betas=["server-side-fallback-2026-07-01"],
                        fallbacks="default",
                        output_config={"effort": "low"},
                        cache_control={"type": "ephemeral"},
                        system=self._system(),
                        tools=TOOLS,
                        messages=self.messages,
                    )
                except anthropic.AuthenticationError:
                    self.messages.pop()
                    return {"reply": "API 키가 올바르지 않습니다. config.json 의 anthropic_api_key 를 확인해 주세요.", "actions": actions, "_error": "API 키가 올바르지 않음"}
                except anthropic.RateLimitError:
                    self.messages.pop()
                    return {"reply": "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.", "actions": actions, "_error": "요청이 너무 많음 (잠시 후 다시)"}
                except anthropic.APIConnectionError:
                    self.messages.pop()
                    return {"reply": "인터넷 연결을 확인해 주세요 (Claude 서버에 접속할 수 없음).", "actions": actions, "_error": "인터넷 연결 안 됨"}
                except anthropic.APIStatusError as e:
                    self.messages.pop()
                    if "credit balance" in str(e.message).lower():
                        return {"reply": "Claude API 계정의 충전 잔액(크레딧)이 부족해서 AI가 대답할 수 없습니다.\n"
                                         "- console.anthropic.com 에 로그인 → Plans & Billing(결제) → Buy credits 로 충전해 주세요.\n"
                                         "- 충전하면 프로그램을 다시 켜지 않아도 바로 됩니다. 흐름도·직접 조절·예배 순서는 지금도 쓸 수 있어요.\n"
                                         "- 충전 없이 쓰려면: Claude 앱(구독) 채팅에서 말하세요. 'AI 콘솔메이트' 도구가 연결되어 있어 같은 조작을 할 수 있어요.",
                                "actions": actions, "_error": "Claude 크레딧(충전 잔액) 부족 — console.anthropic.com 에서 충전"}
                    return {"reply": f"Claude API 오류 ({e.status_code}): {e.message}", "actions": actions, "_error": f"Claude API 오류 {e.status_code}"}

                self.messages.append({"role": "assistant", "content": response.content})

                if response.stop_reason == "pause_turn":
                    continue
                if response.stop_reason == "refusal":
                    return {"reply": "이 요청은 처리할 수 없습니다.", "actions": actions}

                tool_uses = [b for b in response.content if b.type == "tool_use"]
                if response.stop_reason != "tool_use" or not tool_uses:
                    text = "\n".join(b.text for b in response.content if b.type == "text").strip()
                    return {"reply": text or "(응답 없음)", "actions": actions}

                results = []
                for tu in tool_uses:
                    if self.tools is None:
                        out, is_err = "WING 콘솔에 연결되어 있지 않습니다. 콘솔 IP 설정을 확인하세요.", True
                    else:
                        args = tu.input if isinstance(tu.input, dict) else {}
                        out, is_err = self.tools.run(tu.name, args)
                    actions.append({"tool": tu.name, "input": tu.input, "error": is_err, "result": out[:300]})
                    results.append({"type": "tool_result", "tool_use_id": tu.id, "content": out, "is_error": is_err})
                self.messages.append({"role": "user", "content": results})
            return {"reply": "작업 단계가 너무 많아 멈췄습니다. 요청을 나눠서 다시 말씀해 주세요.", "actions": actions}


# ---------------------------------------------------------------- 연결 상태 점검
class Health:
    """콘솔·AI 연결 상태를 점검하고, 콘솔이 안 보이면 자동으로 다시 찾습니다."""

    def __init__(self, assistant: Assistant, cfg: dict, status: dict, has_key: bool):
        self.a = assistant
        self.fixed_ip = (cfg.get("wing_ip") or "").strip()
        self.status = status
        self.has_key = has_key
        self.lock = threading.Lock()
        self.fails = 0
        self.last_ok = None
        self.last_discover = 0.0
        self.net_checked = 0.0
        self.net_ok = None

    def _discover(self):
        """콘솔을 다시 찾음 (10초에 한 번까지). 찾으면 새 주소로 바꿈.

        IP를 직접 정해 둔 경우에도, 그 IP에서 답이 없으면 같은 콘솔(이름·일련번호가 같거나,
        네트워크에 실제 콘솔이 하나뿐)을 찾아 새 IP로 옮기고 설정도 고칩니다.
        (공유기가 콘솔 IP를 바꾸는 경우 — 예: .54 → .58)"""
        if time.time() - self.last_discover < 10:
            return
        self.last_discover = time.time()
        # 실제 콘솔을 가짜(연습용, 127.0.0.1)보다 먼저 고름
        found = sorted(discover(timeout=1.2), key=lambda f: f["ip"].startswith("127."))
        if not found:
            return
        pick = found[0]
        if self.fixed_ip:
            cfg = (getattr(self, "state", None) or {}).get("cfg") or {}
            serial, name = cfg.get("console_serial") or "", cfg.get("console_name") or ""
            fam_now = self.a.tools.family if self.a.tools else None
            same = [f for f in found if (serial and f.get("serial") == serial) or (not serial and name and f.get("name") == name)]
            real = [f for f in found if not f["ip"].startswith("127.") and (fam_now is None or f.get("family") == fam_now)]
            if same:
                pick = same[0]
            elif not self.fixed_ip.startswith("127.") and len(real) == 1:
                pick = real[0]
            else:
                return      # 어느 콘솔인지 확실하지 않으면 바꾸지 않음
            if pick["ip"] == self.fixed_ip:
                return
            print(f"콘솔 IP가 바뀌었습니다: {self.fixed_ip} → {pick['ip']} (설정도 고칩니다)")
            self.fixed_ip = pick["ip"]
            new_cfg = update_config(wing_ip=pick["ip"], console_serial=pick.get("serial", ""), console_name=pick.get("name", ""))
            if getattr(self, "state", None) is not None:
                self.state["cfg"] = new_cfg
            self.moved = {"from": cfg.get("wing_ip", ""), "to": pick["ip"], "at": time.time()}
        ip = pick["ip"]
        fam = pick.get("family", "wing")
        if self.a.tools is None or self.a.tools.family != fam:
            self.a.tools = consoles.open_console(ip, fam)
        elif self.a.tools.w.host != ip:
            self.a.tools.w.host = ip
        self.status["family"] = fam
        print(f"콘솔 다시 찾음: {ip}")

    def _check_reserved(self, ip, came_back):
        """고정 IP 예약 확인: 연결이 끊겼던(껐다 켠) 콘솔이 예약한 주소로 돌아왔으면 '확인됨'으로 적어 둠."""
        state = getattr(self, "state", None)
        cfg = (state or {}).get("cfg") or {}
        if came_back and cfg.get("reserved_ip") == ip and not cfg.get("reserved_ok"):
            try:
                state["cfg"] = update_config(reserved_ok=time.strftime("%Y-%m-%d %H:%M"))
            except (OSError, ValueError, TimeoutError):
                pass            # 적어 두지 못해도 연결 점검은 계속

    def _internet(self):
        """Claude 서버에 닿는지 (30초마다, 연결만 시도하고 데이터는 보내지 않음)."""
        if time.time() - self.net_checked > 30:
            self.net_checked = time.time()
            try:
                host = {"google": gemini.HOST, "gpt": "chatgpt.com"}.get(getattr(self.a.client, "provider", ""), "api.anthropic.com")
                socket.create_connection((host, 443), timeout=2).close()
                self.net_ok = True
            except OSError:
                self.net_ok = False
        return self.net_ok

    def check(self):
        with self.lock:
            warnings = []
            console = {"state": "down", "ip": "", "latency_ms": None, "message": ""}
            if self.a.tools is None:
                self._discover()
            if self.a.tools is None:
                console["message"] = "콘솔을 찾지 못했습니다"
            else:
                # 상태 점검은 따로 연결을 써서, 큰 요청(이펙트 목록 등)이 도는 동안에도 기다리지 않음
                host = self.a.tools.w.host
                if getattr(self, "_probe", None) is None or self._probe.host != host or type(self._probe) is not type(self.a.tools.w):
                    self._probe = consoles.probe_client(self.a.tools)
                w = self._probe
                console["ip"] = w.host
                console["family"] = self.a.tools.family
                console["model"] = self.a.tools.model_label
                try:
                    t0 = time.perf_counter()
                    ronly = number_of(w.get("/$ctl/OSC/ronly"))
                    console["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
                    main_mute = number_of(w.get("/main/1/mute"))
                    self._check_reserved(w.host, came_back=self.fails >= 2)
                    self.fails = 0
                    self.last_ok = time.time()
                    console["state"] = "slow" if console["latency_ms"] > 300 else "ok"
                    console["message"] = "응답 느림" if console["state"] == "slow" else "정상"
                    if ronly:
                        warnings.append({"level": "err", "text": "콘솔의 원격 잠금(REMOTE LOCK)이 켜져 있어 이 프로그램에서 조작할 수 없습니다.",
                                         "hint": "콘솔 SETUP → REMOTE 화면에서 REMOTE LOCK을 끄세요."})
                    if main_mute:
                        name = self.a.tools._name("main", 1) or "MAIN"
                        warnings.append({"level": "warn", "text": f"{name}(예배당 메인 스피커)이 뮤트되어 있습니다.",
                                         "hint": "의도한 것이 아니라면 콘솔 오른쪽 메인 페이더의 MUTE를 풀어 주세요."})
                except TimeoutError:
                    self.fails += 1
                    console["message"] = "응답 없음"
                    if self.fails >= 2:
                        self._discover()
                        console["ip"] = self.a.tools.w.host
            moved = getattr(self, "moved", None)
            if moved and time.time() - moved["at"] < 120 and console["state"] != "down":
                warnings.append({"level": "good", "text": f"콘솔 IP가 바뀌어({moved['from']} → {moved['to']}) 자동으로 다시 연결했습니다.",
                                 "hint": "공유기가 콘솔 주소를 바꾼 것이에요. 자주 바뀌면 ⚙ 설정 → 콘솔 연결 → 고정 IP 도우미를 써 보세요."})
            reserved = ((getattr(self, "state", None) or {}).get("cfg") or {}).get("reserved_ip") or ""
            if reserved and console["state"] != "down" and console["ip"] != reserved and not console["ip"].startswith("127."):
                warnings.append({"level": "warn", "text": f"콘솔이 예약한 주소({reserved})가 아닌 {console['ip']}로 연결되었습니다.",
                                 "hint": "공유기 예약이 저장되지 않았을 수 있어요. ⚙ 설정 → 콘솔 연결 → 고정 IP 도우미에서 확인하세요. 조작은 그대로 됩니다."})
            if console["state"] == "down":
                warnings.insert(0, {"level": "err", "text": "콘솔과 통신이 끊겼습니다. 화면의 값이 실제와 다를 수 있습니다.",
                                    "hint": "확인 순서: ① 콘솔 전원 ② 콘솔 뒷면 랜선(공유기 연결) ③ 이 PC의 네트워크 ④ 콘솔 SETUP → REMOTE의 REMOTE LOCK. 다시 연결되면 자동으로 복구됩니다."})
            self.status["connected"] = console["state"] != "down"
            self.status["wing"] = console["ip"]

            ai = {"state": "off", "message": "API 키 없음 (보기 전용)"}
            if self.has_key:
                net = self._internet()
                if net is False:
                    ai = {"state": "down", "message": "인터넷 연결 안 됨"}
                    warnings.append({"level": "warn", "text": "인터넷에 연결되지 않아 AI 대화를 쓸 수 없습니다.",
                                     "hint": "콘솔 조작과 화면은 그대로 쓸 수 있습니다. 이 PC의 인터넷 연결을 확인하세요."})
                elif self.a.ai_ok is False:
                    ai = {"state": "down", "message": self.a.ai_error}
                    warnings.append({"level": "warn", "text": f"AI 대화에 문제가 있습니다: {self.a.ai_error}",
                                     "hint": "console.anthropic.com → Plans & Billing 에서 충전하면 바로 다시 됩니다."
                                     if "크레딧" in self.a.ai_error else "⚙ 설정 → 🔑 AI 연결에서 키나 로그인을 확인해 주세요."})
                else:
                    ai = {"state": "ok", "message": {"google": "Gemini", "subscription": "Claude 구독", "gpt": "ChatGPT 구독"}.get(
                        getattr(self.a.client, "provider", ""), "Claude") + " 준비됨"}
            ago = None if self.last_ok is None else round(time.time() - self.last_ok, 1)
            return {"console": console, "ai": ai, "warnings": warnings, "last_ok_sec_ago": ago}


# ---------------------------------------------------------------- 웹 서버
def make_handler(assistant: Assistant, status: dict, health: "Health", state: dict):
    page = (HERE / "index.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def _tablet_info(self):
            ips = []
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
                    sk.connect(("192.0.2.1", 9))      # 실제로 보내지 않음 — 쓰는 랜카드 주소만 알아냄
                    ips.append(sk.getsockname()[0])
            except OSError:
                pass
            on = bool(state["cfg"].get("allow_other_devices"))
            tok = state.get("pair_token") if (on and self._is_local()) else None     # 접속 코드는 이 PC 화면에서만 보여 준다(태블릿에는 주지 않음)
            q = f"/?t={tok}" if tok else ""
            urls = [f"http://{i}:{self.server.server_address[1]}{q}" for i in ips if not i.startswith("127.")] if (self._is_local() or not on) else []
            import qr
            return {"enabled": on, "isLocal": self._is_local(), "urls": urls,
                    "qr": [qr.svg(u) for u in urls] if on and self._is_local() else []}

        def log_message(self, *a):
            pass

        def _fixedip_info(self):
            import fixedip
            cfg = state["cfg"]
            info = fixedip.lookup(assistant.tools.w.host if assistant.tools and status.get("connected") else "")
            return dict(info, name=cfg.get("console_name", ""), reservedIp=cfg.get("reserved_ip", ""), reservedOk=cfg.get("reserved_ok", ""))

        def _is_local(self):
            return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        # ---------- 예배 순서(씬) ----------
        def _scene_diff(self, s):
            """지금 콘솔과 다른 값의 개수. 콘솔에 수백 번 물어보므로 12초 동안 기억해 두고, 동시에 한 번만 계산."""
            c = state.setdefault("diffc", {})
            hit = c.get(s["id"])
            if hit and time.time() - hit[0] < 12:
                return hit[1]
            with state.setdefault("diff_lock", threading.Lock()):
                hit = c.get(s["id"])
                if hit and time.time() - hit[0] < 12:
                    return hit[1]
                gen = state.get("diff_gen", 0)          # 계산을 시작할 때의 '세대' — 그 사이 콘솔을 바꾸는 요청이 있었으면 저장하지 않는다
                try:
                    unk = []
                    diff = len(assistant.tools.diff_state(s.get("values", {}), unknown=unk))
                    if unk:                             # 읽지 못한 주소가 있으면 '지금 상태와 같음'이라고 하지 않는다
                        diff = "unknown"
                except TimeoutError:
                    diff = None
                except IncompatibleScene:               # 다른 기종용 씬 — 목록에는 두고 '쓸 수 없음'으로 표시(목록 전체가 실패하지 않게)
                    diff = "incompatible"
                if state.get("diff_gen", 0) == gen:
                    c[s["id"]] = (time.time(), diff)
                return diff

        def _invalidate_diff(self):
            """콘솔 값을 바꿀 수 있는 요청이 끝나면(실패해도) 기억해 둔 비교 결과를 버리고, 진행 중이던 계산 결과도 못 쓰게 한다."""
            state["diff_gen"] = state.get("diff_gen", 0) + 1
            state.get("diffc", {}).clear()

        def _scenes_list(self):
            out = []
            for s in STORE.scenes:
                diff = self._scene_diff(s) if assistant.tools is not None else None
                bad = diff == "incompatible"
                unk = diff == "unknown"
                out.append({"id": s["id"], "name": s["name"], "color": s.get("color"), "scope": s.get("scope", {}),
                            "count": len(s.get("values", {})), "diff": None if (bad or unk) else diff, "incompatible": bad, "unknown": unk, "updated": s.get("updated"), "lineup": s.get("lineup", "")})
            t = assistant.tools
            undo = STORE.last_undo
            if undo and (t is None or undo.get("console") != t.console_id()):
                undo = None                # 다른 콘솔(또는 콘솔 정보 없는 옛 기록)에서 만든 되돌리기는 보여 주지도 쓰지도 않는다
            self._json({"scenes": out, "active": STORE.active_id, "scopeLabels": SCOPE_LABELS, "scopeDefault": SCOPE_DEFAULT,
                        "undo": {"scene": undo["scene"], "at": undo["at"], "count": len(undo["values"])} if undo else None})

        def _scenes_post(self, action, data):
            t = assistant.tools
            if t is None and action in ("save", "preview", "compare", "apply", "undo", "suggest"):
                return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
            try:
                if action == "save":
                    scope = {k: bool((data.get("scope") or SCOPE_DEFAULT).get(k)) for k in SCOPE_DEFAULT}
                    if not any(scope.values()):
                        raise ValueError("담을 항목을 하나 이상 고르세요.")
                    s = STORE.upsert(data.get("name", ""), t.capture_state(scope), scope, data.get("id"), lineup=data.get("lineup"))
                    return self._json({"ok": True, "id": s["id"], "count": len(s["values"])})
                if action == "suggest":
                    return self._json(t.suggest_scene())
                s = STORE.find(data.get("id")) if action not in ("undo",) else None
                if action in ("preview", "compare", "apply", "delete", "rename", "move", "lineup") and s is None:
                    raise KeyError("없는 예배 순서입니다.")
                if action == "preview":
                    unk = []
                    d = t.diff_state(s["values"], unknown=unk)
                    return self._json({"name": s["name"], "changes": [c["text"] for c in d], "unknown": len(unk)})    # unknown: 콘솔이 현재 값을 알려 주지 않아 비교하지 못한 항목 수
                if action == "compare":
                    r = t.compare_scene(s["id"], float(data.get("tol", 1.0)))
                    return self._json(r)
                if action == "apply":
                    fade = 1000 if data.get("smooth", True) else 0
                    with safety.WRITE_LOCK():        # 적용 + 되돌리기·현재 씬 기록을 한 덩어리로(동시에 두 씬을 불러도 기록이 어긋나지 않게)
                        def record(undo):            # 첫 쓰기 '전에' 되돌리기 값 저장 — 도중에 시간 초과가 나도 되돌릴 수 있음
                            STORE.last_undo = {"scene": s["name"], "values": undo, "at": time.strftime("%H:%M:%S"), "console": t.console_id()}
                        tok = data.get("confirmToken")
                        changes, undo = t.apply_state(s["values"], fade, record=record, confirm_token=tok if isinstance(tok, str) else None, scene_key=s["id"])
                        STORE.active_id = s["id"]
                    return self._json({"ok": True, "changed": len(changes)})
                if action == "undo":
                    with safety.WRITE_LOCK():          # 잠금을 잡은 '뒤에' 되돌리기 값을 읽는다 — 기다리는 사이 다른 적용이 값을 바꿨을 수 있음
                        u = STORE.last_undo
                        if not u:
                            raise KeyError("되돌릴 것이 없습니다.")
                        if u.get("console") != t.console_id():      # 다른 콘솔·옛 기록의 값을 지금 콘솔에 쓰지 않는다
                            safety.warn("저장돼 있는 씬 되돌리기는 다른 콘솔에서 만든 것이라 쓰지 않았습니다.")
                            raise ToolError("저장돼 있는 되돌리기는 지금 연결된 콘솔이 아닌 다른 콘솔(또는 옛 기록)의 것이라 쓰지 않았습니다.")
                        STORE.retire_undo()          # 콘솔을 바꾸기 '전에' 폐기 — 폐기하지 못하면 UndoNotRetired(400)로 멈춘다(같은 값이 나중에 다시 적용돼 그 사이 바뀐 페이더를 되올리지 않게)
                        try:
                            t.apply_state(u["values"], 1000, confirmed=True)     # 이전 상태로 돌아가는 것이라 올림 확인은 건너뜀
                        except BaseException:
                            try:
                                STORE.last_undo = u      # 적용이 도중에 실패 — 되돌리기 값을 다시 남겨 다시 시도할 수 있게
                            except ValueError:
                                safety.warn("되돌리기 적용이 실패했고 값을 다시 저장하지도 못했습니다 — 콘솔 상태를 확인하세요.")
                            raise
                        STORE.active_id = None
                    return self._json({"ok": True, "scene": u["scene"]})
                if action == "delete":
                    STORE.delete(s["id"])
                elif action == "rename":
                    STORE.rename(s["id"], data.get("name", ""))
                elif action == "move":
                    STORE.move(s["id"], int(data.get("delta", 0)))
                elif action == "lineup":
                    STORE.set_lineup(s["id"], data.get("lineup", ""))
                else:
                    return self._json({"error": "알 수 없는 요청"}, 404)
                return self._json({"ok": True})
            except NeedConfirm as e:             # ToolError 의 하위라서 먼저 잡는다 → 409(화면이 확인을 받고 confirmToken 을 붙여 다시 보냄)
                return self._json({"error": str(e), "needConfirm": True, "confirmToken": e.token, "plan": getattr(e, "plan", None)}, 409)
            except (ValueError, KeyError, ToolError) as e:
                return self._json({"error": str(e).strip("'\"")}, 400)
            except TimeoutError as e:
                return self._json({"error": str(e)}, 504)
            finally:
                self._invalidate_diff()  # 저장·적용 등이 끝난 뒤(실패해도) 비교 결과 버림 — 끝나기 전에 버리면 옛 값이 다시 채워짐(세대 번호로도 막음)

        # ---------- 첫 설정 · 사운드체크 ----------
        def _tools_call(self, fn):
            t = assistant.tools
            if t is None:
                return self._json({"error": "콘솔에 연결되어 있지 않습니다."}, 503)
            try:
                self._json(fn(t))
            except NeedConfirm as e:           # ToolError 의 하위라서 반드시 먼저 잡아야 409(확인 필요)로 나간다
                self._json({"error": str(e), "needConfirm": True}, 409)
            except (ToolError, ValueError, KeyError, TypeError) as e:
                self._json({"error": str(e).strip("'\"")}, 400)
            except TimeoutError as e:
                self._json({"error": str(e)}, 504)

        def _paired(self, tok):
            """요청 쿠키의 접속 코드가 지금 코드와 같은가(시간 일정 비교)."""
            try:
                got = http.cookies.SimpleCookie(self.headers.get("Cookie") or "").get(PAIR_COOKIE)
            except http.cookies.CookieError:
                return False
            return bool(got) and hmac.compare_digest(got.value.encode(), tok.encode())

        def _gate(self):
            """이 PC 는 그대로 통과. 같은 와이파이의 다른 기기(태블릿)는 '태블릿 접속'을 켠 경우에만, 그리고
            QR·주소에 든 접속 코드를 한 번 가져온 기기(쿠키)만 들어올 수 있음."""
            if self._is_local():
                return True
            if not state["cfg"].get("allow_other_devices"):
                self._send(403, "태블릿 접속이 꺼져 있습니다. 방송실 PC의 설정 > 태블릿에서 켜세요.".encode("utf-8"),
                           "text/plain; charset=utf-8")
                return False
            tok = state.get("pair_token")
            if tok and self._paired(tok):
                return True
            if tok and getattr(self, "command", "GET") == "GET":
                p = urlsplit(self.path)
                given = (parse_qs(p.query).get("t") or [""])[0]
                if p.path == "/" and given and hmac.compare_digest(given.encode(), tok.encode()):
                    # 처음 연결: 코드를 쿠키로 바꿔 주고 주소창에서는 코드를 지운다(HttpOnly·SameSite=Strict — 다른 사이트·스크립트가 못 읽음)
                    self.send_response(302)
                    self.send_header("Set-Cookie", f"{PAIR_COOKIE}={tok}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000")
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return False
            self._send(401, "이 기기는 아직 연결되지 않았습니다. 방송실 PC 의 설정 > 태블릿에 나오는 QR 코드를 다시 찍어 주세요.".encode("utf-8"),
                       "text/plain; charset=utf-8")
            return False

        def _guard(self, post=False):
            """브라우저 보호: Host 허용 목록 → (쓰기면) Origin·Sec-Fetch-Site → Content-Type. 통과하면 True."""
            if not host_allowed(self.headers.get("Host")):
                self._json({"error": "허용되지 않는 주소로 접속했습니다. IP 주소나 localhost 로 열어 주세요."}, 403)
                return False
            if post:
                if not origin_allowed(self.headers.get("Origin"), self.headers.get("Host"), self.headers.get("Sec-Fetch-Site")):
                    self._json({"error": "다른 사이트에서 온 요청은 받지 않습니다."}, 403)
                    return False
                if self.path in UPLOAD_PATHS:
                    if not self.headers.get("X-Filename"):
                        self._json({"error": "파일 이름 헤더(X-Filename)가 필요합니다."}, 400)
                        return False
                elif (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                    self._json({"error": "Content-Type 은 application/json 이어야 합니다."}, 415)
                    return False
            return True

        def do_GET(self):
            if not self._guard() or not self._gate():
                return
            if self.path == "/":
                self._send(200, page, "text/html; charset=utf-8")
            elif self.path == "/api/status":
                self._json(dict(status, warnings=list(safety.WARNINGS)))
            elif self.path == "/api/health":
                self._json(health.check())
            elif self.path in ("/api/meters", "/api/rta"):
                t = assistant.tools
                if t is None:
                    return self._json({"error": "콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    self._json(t.meter_data() if self.path == "/api/meters" else t.rta_data())
                except ToolError as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path == "/api/scenes":
                self._scenes_list()
            elif self.path == "/api/setup/catalog":
                import church_setup
                self._json(church_setup.catalog())
            elif self.path == "/api/soundcheck/list":
                self._tools_call(lambda t: {"channels": [{"ch": c, "name": t._name("ch", c), "gain": t._gain_now(c)} for c in t._used_channels()]})
            elif self.path == "/api/setup":
                cfg = state["cfg"]
                self._json({"setupDone": bool(cfg.get("setup_done")), "churchName": cfg.get("church_name", ""),
                            "notes": cfg.get("church_notes", ""), "wingIp": cfg.get("wing_ip", ""),
                            "connectedIp": assistant.tools.w.host if assistant.tools else "", "hasKey": bool(state["key"]),
                            "canEdit": self._is_local()})
            elif self.path == "/api/tablet":
                self._json(self._tablet_info())
            elif self.path == "/api/fixedip":
                if not self._is_local():
                    return self._json({"error": "고정 IP 도우미는 방송실 PC에서만 쓸 수 있습니다."}, 403)
                self._json(self._fixedip_info())
            elif self.path == "/api/discover":
                found = sorted(discover(timeout=1.5), key=lambda f: f["ip"].startswith("127."))
                self._json({"consoles": [dict(f, practice=f["ip"].startswith("127.")) for f in found]})
            elif self.path == "/api/backup":
                if not self._is_local():
                    return self._json({"error": "이 컴퓨터에서만 내보낼 수 있습니다."}, 403)
                cfg = state["cfg"]
                body = json.dumps({"app": "AI 콘솔메이트", "version": 1, "saved": time.strftime("%Y-%m-%d %H:%M"),
                                   "church_name": cfg.get("church_name", ""), "church_notes": cfg.get("church_notes", ""),
                                   "scenes": STORE.scenes, "speakers": speakers.load(),
                                   "manuals": manuals.export_all(), "knowledge": cfg.get("knowledge", ""),
                                   "tones": __import__("tones").STORE.tones},
                                  ensure_ascii=False, indent=1).encode("utf-8")
                from urllib.parse import quote
                fname = quote(f"AI콘솔메이트_설정백업_{time.strftime('%Y%m%d')}.json")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{fname}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/speakers":
                self._json({"speakers": speakers.load(), "types": {k: {"icon": v[0], "label": v[1]} for k, v in speakers.TYPES.items()}})
            elif self.path == "/api/settings":
                cfg = state["cfg"]
                sub_ok, sub_msg = claude_sub.login_status() if self._is_local() else (False, "")
                gpt_ok, gpt_msg = codex_sub.login_status() if self._is_local() else (False, "")
                hint = key_hint if self._is_local() else (lambda k: "설정됨" if k else "")      # 키 앞뒤 글자는 이 PC 화면에만
                self._json({"hasKey": bool(state["key"]), "keyHint": "" if state["key"] == "subscription" else hint(state["key"]),
                            "provider": ai_provider(cfg), "providerLabel": PROVIDER_LABEL[ai_provider(cfg)],
                            "googleModel": cfg.get("google_model", ""),
                            "keys": {"google": hint(cfg.get("google_api_key", "")),
                                     "anthropic": hint(cfg.get("anthropic_api_key", ""))},
                            "subscription": {"cli": bool(claude_sub.find_cli()), "loggedIn": sub_ok, "message": sub_msg},
                            "gpt": {"cli": bool(codex_sub.find_cli()), "loggedIn": gpt_ok, "message": gpt_msg},
                            "canEdit": self._is_local(), "sdk": anthropic is not None})
            elif self.path == "/api/manuals":
                cfg = state["cfg"]
                model = ""
                if assistant.tools is not None:
                    try:
                        info = next((f for f in discover(timeout=0.8) if f["ip"] == assistant.tools.w.host), None)
                        model = consoles.model_label(info) if info else assistant.tools.model_label
                    except OSError:
                        pass
                self._json({"items": manuals.list_all(), "active": cfg.get("knowledge") or manuals.default_id(cfg.get("console_family")),
                            "job": manuals.BUILDER.status(), "consoleModel": model, "hasKey": bool(state["key"]),
                            "canEdit": self._is_local()})
            elif self.path == "/api/voiceeq":
                import voice_eq
                self._json(voice_eq.options())
            elif self.path == "/api/tones":
                import tones
                self._json(tones.options())
            elif self.path == "/api/refsong/job":
                import refsong
                self._json(refsong.LISTENER.status())
            elif self.path in ("/api/refsong", "/api/refsong/prompt"):
                import refsong
                last = state.get("refsong")
                if self.path.endswith("/prompt"):
                    if not last:
                        return self._json({"error": "먼저 기준 노래를 분석해 주세요."}, 400)
                    return self._json({"prompt": refsong.ai_prompt(last)})
                self._json(last or {})
            elif self.path == "/api/comp":
                import compressor
                self._json(compressor.options())
            elif self.path.startswith("/api/manuals/view"):
                from urllib.parse import urlparse, parse_qs
                mid = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]
                if not manuals.find(mid):
                    return self._json({"error": "없는 자료입니다."}, 404)
                self._send(200, manuals.text_of(mid).encode("utf-8"), "text/plain; charset=utf-8")
            elif self.path.startswith("/api/channel"):
                from urllib.parse import urlparse, parse_qs
                if assistant.tools is None:
                    return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    ch = int((parse_qs(urlparse(self.path).query).get("ch") or ["0"])[0])
                    self._json(assistant.tools.channel_detail(ch))
                except (ToolError, ValueError) as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path.startswith("/api/inputs") or self.path.startswith("/api/outputs") or self.path == "/api/route/state":
                from urllib.parse import urlparse, parse_qs
                t = assistant.tools
                if t is None:
                    return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    if self.path.startswith("/api/inputs"):
                        self._json({"groups": t.input_catalog()})
                    elif self.path.startswith("/api/outputs"):
                        g = (parse_qs(urlparse(self.path).query).get("grp") or ["A"])[0]
                        self._json(t.outputs_in_group(g))
                    else:
                        u = getattr(t, "last_route_undo", None)
                        self._json({"undo": u["text"] if u else None,
                                    "outGroups": [{"grp": g, "label": l, "count": c} for g, c, l in t.OUT_GROUPS]})
                except ToolError as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path == "/api/effects":
                if assistant.tools is None:
                    return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    self._json(assistant.tools.list_effects())
                except ToolError as e:
                    self._json({"error": str(e), "unsupported": True}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path == "/api/routing":
                if assistant.tools is None:
                    return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    self._json(assistant.tools.routing_overview())
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            else:
                self._send(404, b"{}")

        def _manuals_post(self, data, raw=None):
            if not self._is_local():
                return self._json({"error": "설명서 자료는 이 프로그램이 켜진 컴퓨터에서만 바꿀 수 있습니다."}, 403)
            act = self.path.rsplit("/", 1)[-1]
            client = assistant.client
            needs_ai = act in ("search", "build")
            if needs_ai and client is None:
                return self._json({"error": "이 기능은 Claude API 키가 필요합니다. ⚙ 설정 → API 키에서 넣어 주세요."}, 400)
            if getattr(client, "provider", "") in ("google", "subscription", "gpt"):
                if needs_ai:
                    return self._json({"error": "설명서 찾기·요약 만들기는 Claude API(충전식)로만 됩니다. "
                                                "지금 AI로는 이미 만든 설명서 요약을 고르거나 보기만 할 수 있어요."}, 400)
                client = None       # 파일 읽기는 되고, 요금 계산만 생략

            def use(mid):
                state["cfg"] = update_config(knowledge=mid)
                assistant.system_text = build_system(state["cfg"])
                assistant.reset()

            try:
                if act == "upload":
                    from urllib.parse import unquote
                    name = unquote(self.headers.get("X-Filename") or "manual.pdf")
                    model = unquote(self.headers.get("X-Model") or "")
                    return self._json(manuals.BUILDER.prepare(client, MODEL, raw, name, name, model))
                if act == "fetch":
                    blob, name = manuals.download(str(data.get("url", "")))
                    return self._json(manuals.BUILDER.prepare(client, MODEL, blob, name, str(data["url"]), str(data.get("model", ""))))
                if act == "search":
                    m = str(data.get("model", "")).strip()
                    if not m:
                        raise ValueError("콘솔 모델 이름을 넣어 주세요 (예: Behringer X32).")
                    return self._json(manuals.search(client, m, MODEL))
                if act == "build":
                    model = str(data.get("model", "")).strip() or "콘솔"
                    manuals.BUILDER.start(client, MODEL, str(data.get("token", "")), str(data.get("title", "")).strip(), model,
                                          on_done=use if data.get("use", True) else (lambda mid: None))
                    return self._json({"ok": True})
                if act == "use":
                    mid = str(data.get("id", ""))
                    if not manuals.find(mid):
                        raise ValueError("없는 자료입니다.")
                    use(mid)
                    return self._json({"ok": True})
                if act == "delete":
                    mid = str(data.get("id", ""))
                    manuals.delete(mid)
                    if (state["cfg"].get("knowledge") or "") == mid:
                        use(manuals.BUILTIN_ID)
                    return self._json({"ok": True})
                return self._json({"error": "알 수 없는 요청"}, 404)
            except (ValueError, KeyError, OSError) as e:
                return self._json({"error": str(e).strip("'\"")}, 400)
            except Exception as e:      # Claude API 오류 등
                msg = getattr(e, "message", None) or str(e)
                return self._json({"error": f"처리하지 못했습니다: {msg}"}, 502)

        def do_POST(self):
            try:
                self._do_POST()
            finally:
                self._invalidate_diff()       # 어떤 POST 든 콘솔 값을 바꿨을 수 있다 — 씬 비교 기억을 버림(씬 외의 쓰기 경로 포함)

        def _content_length(self):
            """Content-Length 를 숫자로 읽어 돌려준다. 숫자가 아니거나(음수·부호·공백 등) 너무 크면 오류 응답을 보내고 None."""
            raw = self.headers.get("Content-Length")
            if raw is None:
                return 0
            if not re.fullmatch(r"[0-9]{1,12}", raw.strip() if isinstance(raw, str) else ""):
                self._json({"error": "Content-Length 가 올바르지 않습니다."}, 400)
                return None
            n = int(raw)
            limit = {"/api/manuals/upload": manuals.MAX_FILE, "/api/refsong/analyze": 150 * 1024 * 1024}.get(self.path, MAX_JSON_BODY)
            if n > limit:
                self._json({"error": f"요청이 너무 큽니다({limit // (1024 * 1024)} MB 초과)."}, 413)
                return None
            return n

        def _do_POST(self):
            if not self._guard(post=True) or not self._gate():
                return
            length = self._content_length()
            if length is None:
                return
            if self.path == "/api/tablet":
                if not self._is_local():
                    return self._json({"error": "이 설정은 방송실 PC에서만 바꿀 수 있습니다."}, 403)
                try:
                    body = json_loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    return self._json({"error": "요청을 읽지 못했습니다."}, 400)
                state["cfg"] = update_config(allow_other_devices=bool(body.get("enabled")))
                # 켤 때마다 새 접속 코드(끌 때는 없앰) — 예전 QR·쿠키는 즉시 무효. 코드는 메모리에만 두고 파일에는 쓰지 않는다
                state["pair_token"] = secrets.token_urlsafe(16) if state["cfg"].get("allow_other_devices") else None
                info = self._tablet_info()
                if bind_host(state["cfg"]) != state.get("bind"):
                    # 태블릿 접속을 켜면 모든 주소로, 끄면 이 컴퓨터(127.0.0.1)로만 듣도록 서버를 다시 연다
                    state["rebind"] = True
                    threading.Timer(0.4, state["server"].shutdown).start()
                return self._json(info)
            if self.path == "/api/manuals/upload":
                if length > manuals.MAX_FILE:
                    return self._json({"error": "파일이 너무 큽니다(80 MB 초과)."}, 413)
                return self._manuals_post({}, self.rfile.read(length))
            if self.path == "/api/refsong/analyze":
                if length > 150 * 1024 * 1024:
                    return self._json({"error": "파일이 너무 큽니다(150 MB 초과)."}, 413)
                from urllib.parse import unquote
                blob = self.rfile.read(length)
                try:
                    import refsong
                    r = refsong.analyze(blob, unquote(self.headers.get("X-Filename") or "노래"))
                except ImportError:
                    return self._json({"error": "음악 분석 부품(numpy, soundfile)이 없습니다. 프로그램을 다시 켜면 자동으로 설치됩니다."}, 500)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                state["refsong"] = r
                return self._json(r)
            try:
                data = json_loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json({"error": "bad json"}, 400)
            if not isinstance(data, dict):
                return self._json({"error": "bad json"}, 400)
            if self.path == "/api/chat":
                text = str(data.get("message", "")).strip()
                if not text:
                    return self._json({"reply": "", "actions": []})
                self._json(assistant.chat(text))
            elif self.path == "/api/set":
                if assistant.tools is None:
                    return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
                level = data.get("level")
                try:
                    level = None if level is None else safety.finite(level, "레벨")
                    assistant.tools.control(data.get("target") or {}, level=level, on=data.get("on"),
                                            confirmed=_flag(data.get("confirmed")))
                    self._json({"ok": True})
                except NeedConfirm as e:
                    self._json({"needConfirm": True, "error": str(e)}, 409)
                except (ToolError, ValueError, KeyError, TypeError) as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path == "/api/settings":
                if not self._is_local():
                    return self._json({"error": "API 키는 이 프로그램이 켜진 컴퓨터에서만 바꿀 수 있습니다."}, 403)
                # provider: PROVIDER_LABEL 중 하나 — 고른 회사로 고정해 저장 (자동 전환 없음)
                provider = data.get("provider") or ("anthropic" if "anthropic_api_key" in data else ai_provider(state["cfg"]))
                if provider not in PROVIDER_LABEL:
                    return self._json({"error": "알 수 없는 AI 종류입니다."}, 400)
                raw = data.get("key", data.get("anthropic_api_key"))
                key = None if raw is None else str(raw).strip().strip('"').strip("'")
                fields = {"ai_provider": provider}
                result, msg = "ok", f"{PROVIDER_LABEL[provider]}로 고정했습니다."
                if provider == "subscription":
                    if not claude_sub.find_cli():
                        return self._json({"error": "Claude 데스크톱 앱(Claude Code)을 찾지 못했습니다. Claude 앱을 설치해 주세요."}, 400)
                    ok, why = claude_sub.login_status()
                    if not ok:
                        result, msg = "nologin", "Claude 구독으로 고정했어요. 이제 'Claude 계정으로 로그인'을 한 번 해 주세요."
                    else:
                        msg = f"Claude 구독으로 고정했어요. {why}"
                elif provider == "gpt":
                    if not codex_sub.find_cli():
                        return self._json({"error": "Codex(OpenAI 공식 프로그램)가 설치되어 있지 않습니다. 먼저 설치해 주세요."}, 400)
                    ok, why = codex_sub.login_status()
                    if not ok:
                        result, msg = "nologin", "ChatGPT 구독으로 고정했어요. 이제 'ChatGPT 계정으로 로그인'을 한 번 해 주세요."
                    else:
                        msg = f"ChatGPT 구독으로 고정했어요. {why}"
                elif provider == "google":
                    if key:
                        if not key.startswith("AIza") or len(key) < 30 or any(c.isspace() for c in key):
                            return self._json({"error": "Google AI Studio 키는 AIza 로 시작하는 긴 글자입니다. 다시 복사해 붙여 넣어 주세요."}, 400)
                        result, msg, model = gemini.test_key(key)
                        if result == "bad":
                            return self._json({"error": msg}, 400)
                        fields["google_api_key"] = key
                        if model:
                            fields["google_model"] = model
                    elif key == "":
                        fields["google_api_key"] = ""
                        result, msg = "removed", "Google 키를 지웠습니다. 이제 보기 전용으로 동작합니다."
                else:
                    if anthropic is None:
                        return self._json({"error": "AI 기능 부품(anthropic)이 설치되어 있지 않습니다. 실행.bat 으로 다시 켜 주세요."}, 500)
                    if key:
                        if not key.startswith("sk-ant-") or len(key) < 30 or any(c.isspace() for c in key):
                            return self._json({"error": "Claude API 키는 sk-ant- 로 시작하는 긴 글자입니다. 다시 복사해 붙여 넣어 주세요."}, 400)
                        result, msg = test_api_key(key)
                        if result == "bad":
                            return self._json({"error": msg}, 400)
                        fields["anthropic_api_key"] = key
                    elif key == "":
                        fields["anthropic_api_key"] = ""
                        result, msg = "removed", "Claude 키를 지웠습니다. 이제 보기 전용으로 동작합니다."
                state["cfg"] = update_config(**fields)
                client, active_key, _ = make_ai_client(state["cfg"])
                if client is None and result == "ok":
                    result, msg = "nokey", f"{PROVIDER_LABEL[provider]}로 고정했지만 키가 없습니다. 키를 넣어 주세요."
                state["key"] = active_key
                assistant.client = client
                assistant.reset()
                assistant.ai_ok, assistant.ai_error = None, ""
                health.has_key = bool(active_key)
                status["ai"] = bool(active_key)
                status["provider"] = provider
                self._json({"ok": True, "result": result, "message": msg, "keyHint": key_hint(active_key),
                            "provider": provider, "googleModel": state["cfg"].get("google_model", "")})
            elif self.path == "/api/fixedip":
                # 공유기에는 아무것도 보내지 않음 — '이 주소로 예약했다'를 이 PC 에 적어 두고 지켜보기만 함
                if not self._is_local():
                    return self._json({"error": "고정 IP 도우미는 방송실 PC에서만 쓸 수 있습니다."}, 403)
                try:
                    if data.get("action") == "clear":
                        state["cfg"] = update_config(reserved_ip="", reserved_ok="")
                    elif data.get("action") == "reserved":
                        now = self._fixedip_info()
                        if not now["mac"] or data.get("ip") != now["consoleIp"]:
                            return self._json({"error": now["problem"] or "그사이 콘솔 주소가 바뀌었어요. 창을 다시 열어 새 값을 확인해 주세요."}, 409)
                        state["cfg"] = update_config(reserved_ip=now["consoleIp"], reserved_ok="")
                    else:
                        return self._json({"error": "알 수 없는 요청"}, 400)
                    self._json(self._fixedip_info())
                except (OSError, ValueError, TimeoutError) as e:
                    self._json({"error": f"저장하지 못했습니다: {e}"}, 500)
            elif self.path in ("/api/gptlogin", "/api/gptinstall"):
                if not self._is_local():
                    return self._json({"error": "이 프로그램이 켜진 컴퓨터에서만 할 수 있습니다."}, 403)
                try:
                    if self.path == "/api/gptlogin":
                        codex_sub.start_login()
                        msg = "로그인 창과 브라우저가 열려요. ChatGPT 계정으로 로그인한 뒤 '로그인 확인'을 누르세요."
                    else:
                        codex_sub.start_install()
                        msg = "설치 창이 열려요. 물어보면 Y 를 누르고, 창이 닫히면 '로그인 확인'을 누르세요. (약 200 MB)"
                    self._json({"ok": True, "message": msg})
                except (RuntimeError, OSError) as e:
                    self._json({"error": str(e)}, 400)
            elif self.path == "/api/sublogin":
                if not self._is_local():
                    return self._json({"error": "이 프로그램이 켜진 컴퓨터에서만 할 수 있습니다."}, 403)
                try:
                    claude_sub.start_login()
                    self._json({"ok": True, "message": "로그인 창과 브라우저가 열려요. Claude 계정으로 로그인한 뒤 '로그인 확인'을 누르세요."})
                except (RuntimeError, OSError) as e:
                    self._json({"error": str(e)}, 400)
            elif self.path.startswith("/api/route/"):
                t = assistant.tools
                if t is None:
                    return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    act = self.path.rsplit("/", 1)[-1]
                    if act == "input":
                        r = t.set_channel_input(data.get("ch"), data.get("grp"), data.get("num"), confirmed=_flag(data.get("confirmed")))
                    elif act == "output":
                        r = t.set_output_routing(data.get("og"), data.get("on"), data.get("source"), data.get("sn") or 1,
                                                 stereo=bool(data.get("stereo", True)), confirmed=_flag(data.get("confirmed")))
                    elif act == "undo":
                        r = t.undo_routing()
                    else:
                        return self._json({"error": "알 수 없는 요청"}, 404)
                    self._json({"ok": True, "result": r})
                except NeedConfirm as e:
                    self._json({"needConfirm": True, "error": str(e)}, 409)
                except (ToolError, ValueError, TypeError) as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path in ("/api/setup", "/api/restore"):
                if not self._is_local():
                    return self._json({"error": "설정은 이 프로그램이 켜진 컴퓨터에서만 바꿀 수 있습니다."}, 403)
                try:
                    fields = {}
                    if self.path == "/api/restore":
                        b = data.get("backup") or {}
                        if b.get("app") != "AI 콘솔메이트":
                            raise ValueError("AI 콘솔메이트 설정 백업 파일이 아닙니다.")
                        parts = set(data.get("parts") or ["church", "scenes", "speakers"])
                        if "church" in parts:
                            fields.update(church_name=str(b.get("church_name", ""))[:40], church_notes=str(b.get("church_notes", ""))[:4000])
                        if "scenes" in parts and isinstance(b.get("scenes"), list):
                            # 가져온 씬 검사(주소 허용 목록·형식·id·색). 번호 범위는 가장 큰 기종 기준 — 다른 기종 씬도 그대로 보관하고
                            # 목록에는 '다른 기종용'으로 표시한다(내가 내보낸 백업을 통째로 다시 가져올 수 있게; 적용할 때 다시 걸러진다)
                            clean = safety.clean_scenes(b["scenes"], None)
                            with STORE.transaction():
                                STORE.scenes = clean
                                STORE.active_id = None
                                STORE._write()
                        if "speakers" in parts and isinstance(b.get("speakers"), dict):
                            sp = b["speakers"]
                            speakers.save_many([{"key": k, "name": ""} for k in speakers.load()])     # 비우고
                            speakers.save_many([{"key": k, "name": v.get("name", ""), "type": v.get("type")} for k, v in sp.items()])
                        if "tones" in parts and isinstance(b.get("tones"), list):
                            __import__("tones").STORE.replace_all(b["tones"])
                        if "manuals" in parts and isinstance(b.get("manuals"), list):
                            manuals.import_all(b["manuals"])
                            if b.get("knowledge") and manuals.find(b["knowledge"]):
                                fields["knowledge"] = b["knowledge"]
                    else:
                        if "church_name" in data:
                            fields["church_name"] = str(data["church_name"]).strip()[:40]
                        if "notes" in data:
                            fields["church_notes"] = str(data["notes"])[:4000]
                        if data.get("setup_done"):
                            fields["setup_done"] = True
                        if "wing_ip" in data:
                            ip = str(data["wing_ip"]).strip()
                            if ip and not all(p.isdigit() and 0 <= int(p) <= 255 for p in ip.split(".")) or (ip and ip.count(".") != 3):
                                raise ValueError("IP 주소 형식이 아닙니다 (예: 192.168.0.10).")
                            fields["wing_ip"] = ip
                            # 바로 그 콘솔로 연결 (비우면 자동 찾기)
                            target = ip
                            if not target:
                                found = sorted(discover(timeout=1.5), key=lambda f: f["ip"].startswith("127."))
                                target = found[0]["ip"] if found else ""
                            if target:
                                fam = None if ip else (found[0].get("family") if found else None)
                                assistant.tools = consoles.open_console(target, fam)
                                status["family"] = assistant.tools.family
                                fields["console_family"] = assistant.tools.family
                                # 같은 콘솔을 나중에 IP가 바뀌어도 알아볼 수 있게 이름·일련번호를 기억
                                info = next((f for f in (found if not ip else discover(timeout=1.0)) if f["ip"] == target), None)
                                if info:
                                    fields["console_serial"] = info.get("serial", "")
                                    fields["console_name"] = info.get("name", "")
                            health.fixed_ip = ip
                    if fields:
                        state["cfg"] = update_config(**fields)
                        assistant.system_text = build_system(state["cfg"])
                    self._json({"ok": True, "connectedIp": assistant.tools.w.host if assistant.tools else ""})
                except (ValueError, OSError) as e:
                    self._json({"error": str(e)}, 400)
            elif self.path.startswith("/api/manuals/"):
                self._manuals_post(data)
            elif self.path == "/api/refsong/listen":
                if not self._is_local():
                    return self._json({"error": "이 프로그램이 켜진 PC에서만 할 수 있어요 (그 PC의 소리를 들어요)."}, 403)
                import refsong
                from urllib.parse import urlparse
                url = str(data.get("url") or "").strip()
                if url:
                    try:
                        url, _h = safety.check_public_url(url)       # 공백·제어문자·내부 주소(공유기·사설망)는 PC 브라우저로 열지 않는다
                    except ValueError as e:
                        return self._json({"error": f"https:// 로 시작하는 공개 링크를 붙여 넣어 주세요. ({e})"}, 400)
                secs = max(20, min(90, int(data.get("seconds") or 45)))
                title = str(data.get("title") or "").strip()[:60]
                if not title:
                    host = (urlparse(url).hostname or "") if url else ""
                    title = ("유튜브 노래" if "youtu" in host else "링크의 노래") if url else "PC에서 재생한 노래"
                try:
                    refsong.LISTENER.start(secs, title, on_done=lambda r: state.__setitem__("refsong", r), open_url=url or None)
                except ValueError as e:
                    return self._json({"error": str(e)}, 409)
                self._json({"ok": True})
            elif self.path.startswith("/api/voiceeq/"):
                t = assistant.tools
                if t is None:
                    return self._json({"error": "콘솔에 연결되어 있지 않습니다."}, 503)
                act = self.path.rsplit("/", 1)[-1]
                try:
                    ch = int(data.get("ch") or 0)
                    if act in ("preview", "apply"):
                        r = t.voice_eq_preset(ch, data.get("gender"), data.get("age"), data.get("mic") or "handheld",
                                              data.get("use") or "speech", preview_only=(act == "preview"))
                    elif act in ("tone_preview", "tone_apply"):
                        r = t.tone_preset(ch, preset=data.get("preset"), from_channel=data.get("from") or None,
                                          preview_only=(act == "tone_preview"))
                    elif act in ("comp_preview", "comp_apply"):
                        r = t.comp_preset(ch, data.get("preset"), preview_only=(act == "comp_preview"))
                    elif act == "comp_tweak":
                        r = t.comp_tweak(ch, data.get("kind"))
                    elif act == "dynraw":
                        r = t.set_dyn_raw(ch, str(data.get("param", "")), data.get("value"))
                    elif act == "tone_save":
                        r = t.tone_save(ch, data.get("name"))
                    elif act == "tone_delete":
                        import tones
                        tones.STORE.delete(data.get("id"))
                        r = {"ok": True}
                    elif act == "tweak":
                        r = t.voice_eq_tweak(ch, kind=data.get("kind"))
                    elif act == "undo":
                        r = t.voice_eq_tweak(ch, undo=True)
                    elif act == "ab":       # EQ 껐다 켜서 비교 듣기
                        r = t.set_channel_param(ch, "eq_on", 1 if data.get("on") else 0)
                    else:
                        return self._json({"error": "알 수 없는 요청"}, 404)
                    r = dict(r) if isinstance(r, dict) else {"result": r}
                    r["undoCount"] = len(t._voice_undo(ch))
                    self._json({"ok": True, "result": r})
                except (ToolError, ValueError, TypeError) as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path == "/api/speakers":
                try:
                    self._json({"ok": True, "speakers": speakers.save_many(data.get("items") or [])})
                except (ValueError, OSError) as e:
                    self._json({"error": str(e)}, 400)
            elif self.path == "/api/fxparam":
                if assistant.tools is None:
                    return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    self._json({"ok": True, "result": assistant.tools.set_effect_param(data.get("slot"), str(data.get("param", "")), data.get("value"))})
                except (ToolError, ValueError, TypeError) as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path in ("/api/param", "/api/fxmix"):
                if assistant.tools is None:
                    return self._json({"error": "WING 콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    if self.path == "/api/param":
                        r = assistant.tools.set_channel_param(data.get("ch"), str(data.get("key", "")), data.get("value"),
                                                             confirmed=_flag(data.get("confirmed")))
                    else:
                        r = assistant.tools.set_effect_mix(data.get("slot"), data.get("value"))
                    self._json({"ok": True, "result": r})
                except NeedConfirm as e:
                    self._json({"needConfirm": True, "error": str(e)}, 409)
                except (ToolError, ValueError, KeyError, TypeError) as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path in ("/api/feedback/detect", "/api/feedback/apply", "/api/feedback/undo"):
                t = assistant.tools
                if t is None:
                    return self._json({"error": "콘솔에 연결되어 있지 않습니다."}, 503)
                try:
                    act = self.path.rsplit("/", 1)[-1]
                    if act == "detect":
                        r = t.detect_feedback()
                    elif act == "apply":
                        r = t.apply_feedback_notch(data.get("freq_hz"), data.get("cut_db", 6), confirmed=_flag(data.get("confirmed")), q=data.get("q", 8.0))
                    else:
                        r = t.undo_feedback_notch()
                    self._json({"ok": True, "result": r})
                except (ToolError, ValueError, KeyError, TypeError) as e:
                    self._json({"error": str(e)}, 400)
                except TimeoutError as e:
                    self._json({"error": str(e)}, 504)
            elif self.path == "/api/setup/plan":
                self._tools_call(lambda t: t.plan_setup(data.get("items") or [], bool(data.get("overwrite"))))
            elif self.path == "/api/setup/apply":
                self._tools_call(lambda t: t.apply_setup(data.get("items") or [], bool(data.get("overwrite")), _flag(data.get("confirmed"))))
            elif self.path == "/api/setup/undo":
                self._tools_call(lambda t: t.undo_setup())
            elif self.path == "/api/soundcheck/judge":
                self._tools_call(lambda t: t.soundcheck_judge(int(data["channel"]), float(data["peak"])))
            elif self.path == "/api/soundcheck/gain":
                # 게인을 크게 올리는 변경은 화면이 사용자에게 확인받은 뒤 confirmed:true 로 보낸다(서버가 무조건 True 로 넘기지 않음)
                self._tools_call(lambda t: t.set_channel_param(int(data["channel"]), "gain", safety.finite(data["value"], "게인"), _flag(data.get("confirmed"))))
            elif self.path.startswith("/api/scenes/"):
                self._scenes_post(self.path.rsplit("/", 1)[-1], data)
            elif self.path == "/api/reset":
                assistant.reset()
                self._json({"ok": True})
            else:
                self._send(404, b"{}")

    return Handler


def already_running(port):
    """이미 켜져 있으면 True (두 번 눌러 두 개가 뜨는 것을 막음)."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def main():
    cfg = load_config()
    port = int(cfg.get("web_port") or 8800)
    if already_running(port):
        print("AI 콘솔메이트가 이미 켜져 있습니다. 화면만 다시 엽니다.")
        webbrowser.open(f"http://localhost:{port}")
        return
    ai_client, key, provider = make_ai_client(cfg)
    wing, where = connect_wing(cfg)
    status = {"connected": wing is not None, "wing": where, "ai": bool(key), "provider": provider,
              "family": wing.family if wing is not None else "wing"}
    print(f"AI: {PROVIDER_LABEL[provider]} (고정)")
    if not key:
        print("API 키가 없어 '보기 전용'으로 실행합니다. 대화를 쓰려면 ⚙ 설정 → API 키에서 키를 넣어 주세요.")
    if wing is not None:
        try:
            wing.w.get("/ch/1/name")
            print(f"WING 연결 확인: {where}")
        except TimeoutError:
            status["connected"] = False
            status["wing"] = f"{where} (응답 없음)"
            print(f"경고: {where} 에서 응답이 없습니다. 콘솔 IP 와 OSC 원격 설정을 확인하세요.")

    assistant = Assistant(ai_client, wing)
    assistant.system_text = build_system(cfg)
    host = bind_host(cfg)      # 태블릿 접속을 켜면 0.0.0.0, 아니면 127.0.0.1 (설정을 바꾸면 서버를 다시 연다 — 아래 루프)
    health = Health(assistant, cfg, status, bool(key))
    state = {"key": key, "cfg": cfg, "bind": host,
             "pair_token": secrets.token_urlsafe(16) if cfg.get("allow_other_devices") else None}
    health.state = state
    # Windows 에서는 기본 설정이면 같은 포트를 두 프로그램이 함께 열 수 있어 막아 둠
    ThreadingHTTPServer.allow_reuse_address = False
    try:
        server = ThreadingHTTPServer((host, port), make_handler(assistant, status, health, state))
    except OSError:
        print(f"{port} 번 포트를 이미 다른 프로그램이 쓰고 있습니다. AI 콘솔메이트가 이미 켜져 있다면 화면만 엽니다.")
        webbrowser.open(f"http://localhost:{port}")
        return
    url = f"http://localhost:{port}"
    print(f"AI 콘솔메이트 실행 중: {url}  (종료: Ctrl+C)")
    if cfg.get("open_browser", True):
        try:
            webbrowser.open(url)
        except Exception:
            pass
    state["server"] = server
    while True:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            break
        finally:
            server.server_close()
        if not state.pop("rebind", False):
            break
        # 태블릿 접속 설정이 바뀜 → 새 주소로 다시 연다(직전 연결의 TIME_WAIT 때문에 잠깐 막힐 수 있어 몇 번 재시도)
        host = bind_host(state["cfg"])
        ThreadingHTTPServer.allow_reuse_address = os.name != "nt"    # Windows 에서는 포트 중복 열림 위험이 있어 끔
        for _ in range(20):
            try:
                server = ThreadingHTTPServer((host, port), make_handler(assistant, status, health, state))
                break
            except OSError:
                time.sleep(0.5)
        else:
            print(f"{host}:{port} 를 다시 열지 못했습니다. 프로그램을 껐다 켜 주세요.")
            break
        state["server"], state["bind"] = server, host
        print(f"접속 범위를 바꿨습니다: {'같은 와이파이의 기기 허용' if host == '0.0.0.0' else '이 컴퓨터만'}")


if __name__ == "__main__":
    main()
