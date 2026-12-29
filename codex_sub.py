"""ChatGPT 구독(Plus/Pro/Business)으로 프로그램 대화창 쓰기 — OpenAI 의 공식 프로그램 Codex CLI 를 통해 답합니다.

- API 키·충전 없이, ChatGPT 계정 구독으로 대화합니다. (구독의 Codex 사용량 안에서 쓰임)
- 처음 한 번 'ChatGPT 계정으로 로그인'(브라우저)이 필요합니다.
- 콘솔 조작은 wing_mcp.py(같은 도구)를 Codex 에 연결해서 합니다.

안전
- Codex 는 원래 코딩용이라 PC 에서 명령을 실행하거나 웹을 검색할 수 있습니다. 여기서는 모두 끄고 콘솔 도구만 남깁니다.
- 전용 폴더(codex_home)를 따로 써서 이 PC 의 다른 Codex 설정·플러그인·지침과 섞이지 않습니다.
- 로그인 정보도 그 폴더에 있습니다. 프로그램 폴더 밖이라 GitHub·배포판 zip 에 들어가지 않습니다.
"""

import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
SERVER = "ai-consolemate"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
INSTALL_CMD = ["winget", "install", "--id", "OpenAI.Codex", "-e", "--source", "winget"]
# 콘솔 조작과 상관없는 Codex 기능 — 모두 끔
OFF = ["shell_tool", "unified_exec", "apps", "plugins", "remote_plugin", "hooks", "browser_use", "browser_use_external",
       "in_app_browser", "computer_use", "image_generation", "view_image", "goals", "tool_suggest",
       "skill_mcp_dependency_install", "memories"]


def find_cli():
    """codex 실행 파일. winget 으로 막 설치하면 PATH 가 아직 옛것일 수 있어 설치 폴더도 직접 봄."""
    base = os.environ.get("LOCALAPPDATA", "")
    cands = [c for c in glob.glob(os.path.join(base, "Microsoft", "WinGet", "Packages", "OpenAI.Codex_*", "codex-*-pc-windows-msvc.exe"))
             if os.path.isfile(c)] if base else []
    return max(cands, key=os.path.getmtime) if cands else shutil.which("codex")


def codex_home():
    p = os.environ.get("CONSOLEMATE_CODEX_HOME")
    if p:
        return Path(p)
    # AppData 는 쓰지 않음: 다른 앱(예: Claude 앱) 안에서 켜면 Windows 가 그 앱 전용 공간으로 숨겨 로그인이 안 보일 수 있음
    return Path.home() / ".ai-consolemate" / "codex"


def _env():
    env = dict(os.environ)
    for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "OPENAI_BASE_URL"):
        env.pop(k, None)              # 키가 있으면 유료 API 로 갈 수 있으므로 빼고 구독 로그인만 씀
    env["CODEX_HOME"] = str(codex_home())
    return env


def _toml(v):
    """파이썬 값 → TOML 값. JSON 글자 표기는 TOML 기본 문자열과 같음(DEL 문자만 따로)."""
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")


def write_config(system_text=""):
    """전용 설정 파일을 매번 새로 씀 — 콘솔 도구만 쓰고, ChatGPT 로그인만 허용."""
    home = codex_home()
    (home / "work").mkdir(parents=True, exist_ok=True)        # 빈 작업 폴더 (이어서 대화할 때도 같은 자리)
    env = {"PYTHONIOENCODING": "utf-8"}
    env.update({k: v for k, v in os.environ.items() if k.startswith("CONSOLEMATE_")})
    lines = ['forced_login_method = "chatgpt"', 'approval_policy = "never"', 'sandbox_mode = "read-only"', 'web_search = "disabled"',
             "project_doc_max_bytes = 0"]
    if system_text:
        lines.append(f"developer_instructions = {_toml(system_text)}")
    lines += ["", "[history]", 'persistence = "none"', "", "[features]"] + [f"{f} = false" for f in OFF] + ["", "[agents]", "enabled = false"]
    lines += ["", f"[mcp_servers.{SERVER}]", f"command = {_toml(sys.executable)}", f"args = {_toml([str(HERE / 'wing_mcp.py')])}",
              "required = true", "startup_timeout_sec = 30", "tool_timeout_sec = 120",
              'default_tools_approval_mode = "approve"',       # 위험한 변경의 확인은 콘솔 도구가 직접 받음(confirmed)
              "", f"[mcp_servers.{SERVER}.env]"] + [f"{k} = {_toml(v)}" for k, v in env.items()]
    tmp = home / f"config.{os.getpid()}.tmp"
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(home / "config.toml")


def ensure_config():
    if not (codex_home() / "config.toml").exists():
        write_config()


def login_status():
    """(로그인 여부, 설명)"""
    cli = find_cli()
    if not cli:
        return False, "Codex(OpenAI 공식 프로그램)가 아직 설치되어 있지 않습니다."
    try:
        ensure_config()
        r = subprocess.run([cli, "login", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=30, env=_env(), creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"상태 확인 실패: {e}"
    if r.returncode == 0 and "chatgpt" in (r.stdout + r.stderr).lower():
        return True, "ChatGPT 계정으로 로그인됨"
    return False, "아직 ChatGPT 계정으로 로그인하지 않았습니다."


def _new_window(cmd, **kw):
    subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0, **kw)


def start_login():
    """새 창에서 'codex login' 실행 → 브라우저에서 ChatGPT 계정으로 로그인."""
    cli = find_cli()
    if not cli:
        raise RuntimeError("Codex 가 설치되어 있지 않습니다. 먼저 설치해 주세요.")
    ensure_config()
    _new_window([cli, "login"], env=_env(), cwd=str(codex_home()))


def start_install():
    """새 창에서 OpenAI 공식 Codex 설치 (Windows winget). 사람이 버튼을 눌렀을 때만."""
    if find_cli():
        raise RuntimeError("이미 설치되어 있습니다.")
    exe = shutil.which("winget")
    if not exe:
        raise RuntimeError("winget 을 찾지 못했습니다. https://github.com/openai/codex 의 안내대로 설치해 주세요.")
    _new_window([exe] + INSTALL_CMD[1:])


def parse_events(stdout):
    """codex exec --json 출력 → (thread_id, 답, 도구 기록, 오류 글)"""
    thread, reply, actions, error = None, "", [], ""
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        kind, item = ev.get("type"), ev.get("item") or {}
        if kind == "thread.started":
            thread = ev.get("thread_id")
        elif kind == "item.completed" and item.get("type") == "agent_message":
            reply = (item.get("text") or "").strip() or reply      # 마지막 글이 최종 답 (중간 글은 진행 설명)
        elif kind == "item.completed" and item.get("type") == "mcp_tool_call":
            res, err = item.get("result") or {}, item.get("error")
            text = " ".join(c.get("text", "") for c in (res.get("content") or []) if isinstance(c, dict)) if isinstance(res, dict) else str(res)
            if err:
                text = err.get("message", "") if isinstance(err, dict) else str(err)
            actions.append({"tool": item.get("tool", ""), "input": item.get("arguments"), "result": text[:300],
                            "error": bool(err) or item.get("status") == "failed" or bool(isinstance(res, dict) and res.get("isError"))})
        elif kind == "turn.failed":
            e = ev.get("error") or {}
            error = e.get("message", "") if isinstance(e, dict) else str(e)
        elif kind == "error":
            error = ev.get("message") or error
        elif kind == "turn.completed":
            error = ""                  # 중간의 재연결 알림 등은 끝까지 성공했으면 오류가 아님
    return thread, reply, actions, error


def explain(error):
    """Codex 오류 글 → (사용자 안내, 상태 표시)"""
    low = error.lower()
    if any(k in low for k in ("not logged in", "401", "unauthorized", "log in", "login", "sign in", "refresh token")):
        return "ChatGPT 계정 로그인이 필요합니다. ⚙ 설정 → 🔑 → ‘ChatGPT 구독’에서 로그인해 주세요.", "ChatGPT 로그인 필요"
    if any(k in low for k in ("usage limit", "rate limit", "429", "quota")):
        return f"ChatGPT 구독 사용량 한도에 걸렸습니다. 잠시 뒤 다시 해 주세요. ({error[:200]})", "ChatGPT 사용량 한도"
    if "mcp" in low or SERVER in low:
        return f"콘솔 도구를 시작하지 못했습니다. 콘솔 연결을 확인하고 다시 해 주세요. ({error[:200]})", "콘솔 도구 시작 실패"
    return f"ChatGPT 구독 연결 오류: {error[:300] or '응답 없음'}", "ChatGPT 연결 오류"


class CodexClient:
    provider = "gpt"

    def __init__(self):
        self.session_id = None

    def reset(self):
        self.session_id = None

    def chat(self, system_text, user_text, timeout=300):
        cli = find_cli()
        if not cli:
            return {"reply": "Codex(OpenAI 공식 프로그램)를 찾지 못했습니다. ⚙ 설정 → 🔑 → ‘ChatGPT 구독’에서 설치해 주세요.",
                    "actions": [], "_error": "Codex 없음"}
        cmd = [cli, "exec", "--json", "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never",
               "--effort", "low", "-C", str(codex_home() / "work")]
        if self.session_id:
            cmd += ["resume", self.session_id]
        cmd.append("-")                 # 질문은 표준 입력으로 — '-' 로 시작하는 글이 옵션으로 읽히지 않게
        try:
            write_config(system_text)
            r = subprocess.run(cmd, input=str(user_text), capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, env=_env(), cwd=str(codex_home() / "work"), creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            return {"reply": "답이 너무 오래 걸려 멈췄습니다. 콘솔이 일부 바뀌었을 수 있으니 화면을 확인하고 다시 말씀해 주세요.",
                    "actions": [], "_error": "ChatGPT 응답 시간 초과"}
        except OSError as e:
            return {"reply": f"Codex 를 실행하지 못했습니다: {e}", "actions": [], "_error": "Codex 실행 실패"}
        thread, reply, actions, error = parse_events(r.stdout or "")
        if thread:
            self.session_id = thread
        if error or (r.returncode != 0 and not reply):
            msg, short = explain(error or (r.stderr or "").strip()[-400:])
            return {"reply": msg, "actions": actions, "_error": short}
        return {"reply": reply or "(응답 없음)", "actions": actions}
