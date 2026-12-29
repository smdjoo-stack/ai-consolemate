"""다른 교회에 나눠 줄 배포판(zip)을 만듭니다.

우리 교회 정보(API 키, 예배 순서 버튼, 스피커 이름표, 교회 메모)는 넣지 않습니다.
실행: 배포판_만들기.bat 더블클릭  (또는 py -3 make_dist.py)
결과: dist/AI콘솔메이트_YYYYMMDD.zip
"""

import ast
import json
import os
import re
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
FILES = [
    "app.py", "wing_osc.py", "wing_tools.py", "scenes.py", "speakers.py", "manuals.py", "consoles.py", "x32_osc.py", "gemini.py", "voice_eq.py", "tones.py", "claude_sub.py", "compressor.py", "refsong.py",
    "wing_simulator.py", "x32_simulator.py", "wing_mcp.py",
    "x32_fx.py", "x32_fx_params.json", "qr.py", "church_setup.py", "safety.py", "fixedip.py", "codex_sub.py",
    "wing_knowledge.md", "x32_knowledge.md", "index.html", "requirements.txt", "start.bat", "install.bat", "실행.bat",
    "테스트(콘솔없이).bat", "README.md", "LICENSE",
]
NEVER = {"config.json", "scenes.json", "speakers.json", "tones.json", "open_failures.json", "open_failures.json.lock"}     # 교회별 정보 — 절대 넣지 않음

# 실제 키 모양 (설명 글자는 통과)
REAL_KEY = re.compile(rb"sk-ant-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}")


def check_closure():
    """FILES 안의 .py 가 쓰는 같은 폴더 모듈·데이터 파일이 전부 FILES 에 있는지 확인(빠지면 배포판이 실행 안 됨)."""
    have = set(FILES)
    missing = set()
    for f in FILES:
        if not f.endswith(".py"):
            continue
        tree = ast.parse((HERE / f).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] + ".py" for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module.split(".")[0] + ".py"]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                names = [node.value]      # 파일 이름 글자(예: "x32_fx_params.json")
            for n in names:
                if len(n) > 80 or "/" in n or "\n" in n or n in have or n in NEVER or n == "make_dist.py" or n.endswith(".lock"):
                    continue          # 긴 글·경로 글자는 파일 이름이 아님, *.lock 은 실행 중 생기는 파일
                if (HERE / n).is_file():
                    missing.add(n)
    if missing:
        raise SystemExit(f"배포판에 빠진 파일(FILES 에 추가 필요): {sorted(missing)}")


def publish(tmp, final):
    """검사를 통과한 뒤에만 최종 이름으로 내놓는다."""
    os.replace(tmp, final)


FIRST = """AI 콘솔메이트 설치 방법
========================

1. 이 압축 파일을 원하는 곳(예: 문서 폴더)에 '압축 풀기' 하세요.
2. 풀린 폴더에서 install.bat 을 더블클릭하세요.
   - Python이 없으면 자동으로 설치합니다(무료, 공식 배포판). 중간에 허락을 물으면 '예'.
   - 바탕화면에 'AI 콘솔메이트' 아이콘이 생깁니다.
3. 브라우저가 열리면 '처음 설정' 안내를 따라 하세요:
   콘솔 찾기 → 교회 이름·메모 → (선택) AI 연결 → 완료
4. 다음부터는 바탕화면 'AI 콘솔메이트' 아이콘만 누르면 됩니다.

필요한 것
- Behringer WING / WING Compact / WING Rack 콘솔
  또는 Behringer X32 (Compact·Producer·Rack·Core 포함) / Midas M32 콘솔
  (X32·M32는 라우팅 바꾸기와 이펙트 조절이 아직 안 됩니다)
- 콘솔과 이 PC가 같은 공유기(네트워크)에 연결
- 콘솔 SETUP → REMOTE 에서 원격 잠금(REMOTE LOCK) 꺼짐
- (AI 대화를 쓰려면) 아래 중 하나 — 오른쪽 위 설정(톱니바퀴) → AI 연결
  Claude 구독 / ChatGPT 구독 / Claude API 키 / Google AI Studio 키

자세한 내용은 README.md 를 보세요.
"""


def main():
    stamp = time.strftime("%Y%m%d")
    out_dir = HERE / "dist"
    out_dir.mkdir(exist_ok=True)
    final = out_dir / f"AI콘솔메이트_{stamp}.zip"
    zpath = out_dir / f".만드는중_{os.getpid()}.zip"      # 검사 끝나기 전에는 최종 이름으로 두지 않음
    root = "AI콘솔메이트"
    missing = [f for f in FILES if not (HERE / f).exists()]
    if missing:
        raise SystemExit(f"빠진 파일: {missing}")
    check_closure()
    try:
        _build_general(zpath, root)
    except BaseException:
        zpath.unlink(missing_ok=True)       # 검사에 걸린 결과물은 남기지 않음
        raise
    publish(zpath, final)
    zpath = final
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
    print(f"만들었습니다: {zpath}  ({zpath.stat().st_size // 1024} KB, 파일 {len(names)}개)")
    print("우리 교회 API 키·예배 순서·스피커 이름표·교회 메모는 들어 있지 않습니다.")


def _build_general(zpath, root):
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in FILES:
            if f in NEVER:
                raise RuntimeError(f"교회별 파일이 목록에 있음: {f}")
            z.write(HERE / f, f"{root}/{f}")
        # 빈 기본 설정 (처음 켜면 설정 마법사가 열림)
        z.writestr(f"{root}/config.json", json.dumps({
            "anthropic_api_key": "", "wing_ip": "", "web_port": 8800, "allow_other_devices": False, "open_browser": True,
        }, ensure_ascii=False, indent=2))
        z.writestr(f"{root}/처음_읽어주세요.txt", FIRST)
    # 안전 확인: 우리 교회 정보가 들어가지 않았는지
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        cfg = json.loads(z.read(f"{root}/config.json"))
        if cfg.get("anthropic_api_key") or cfg.get("google_api_key"):
            raise RuntimeError("API 키가 들어감!")
        if any(n.endswith(("scenes.json", "speakers.json", "tones.json")) or "/manuals/" in n for n in names):
            raise RuntimeError("교회 설정이 들어감!")
        _scan_keys(z, names)


CHURCH_FIRST = """AI 콘솔메이트 — 우리 교회 설정 포함판 (다른 PC로 옮기기)
====================================================

이 압축 파일에는 프로그램과 우리 교회 설정(교회 이름·메모, 예배 순서 버튼, 스피커 이름표,
우리 교회 톤, 설명서 요약)이 들어 있습니다. API 키는 안전을 위해 빼 두었습니다.
⚠ 교회 내부용입니다. 다른 교회에 줄 때는 make_dist.bat 으로 만든 일반 배포판을 주세요.

1. 새 PC의 원하는 곳(예: 문서 폴더)에 '압축 풀기' 하세요.
2. 풀린 폴더에서 install.bat 을 더블클릭하세요.
   - Python이 없으면 자동으로 설치합니다. 중간에 허락을 물으면 '예'.
   - 바탕화면에 'AI 콘솔메이트' 아이콘이 생깁니다.
3. 프로그램이 열리면 콘솔을 자동으로 찾아 연결합니다 (같은 공유기에 연결되어 있어야 해요).
4. AI 대화 연결: 오른쪽 위 ⚙ 설정 → 🔑
   - Claude 구독: 'Claude 구독 (Pro/Max)' → 'Claude 계정으로 로그인' → '로그인 확인' → 'Claude 구독으로 고정'
     (새 PC에 Claude 데스크톱 앱이 설치되어 있어야 합니다)
   - ChatGPT 구독: 'ChatGPT 구독 (Plus/Pro)' → (없으면 'Codex 설치') → 'ChatGPT 계정으로 로그인' → '로그인 확인' → 'ChatGPT 구독으로 고정'
   - 또는 Claude API 키 / Google AI Studio 키를 넣어도 됩니다.
5. (선택) Claude 앱 채팅에서도 콘솔을 조작하려면 README.md 의 'Claude 구독으로 쓸 수 있나요?'를 보세요.

필요한 것: 콘솔과 같은 공유기(네트워크), 콘솔 SETUP → REMOTE 의 REMOTE LOCK 꺼짐.
"""
CHURCH_FILES = ["scenes.json", "speakers.json", "tones.json"]
KEEP_CFG = ["church_name", "church_notes", "setup_done", "ai_provider", "google_model", "knowledge",
            "console_family", "console_serial", "console_name", "web_port", "allow_other_devices"]


def main_church():
    """우리 교회 설정 포함판 — 같은 교회의 다른 PC로 옮길 때. API 키는 넣지 않음."""
    stamp = time.strftime("%Y%m%d")
    out_dir = HERE / "dist"
    out_dir.mkdir(exist_ok=True)
    try:
        cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    church = (cfg.get("church_name") or "우리교회").strip()
    safe = "".join(c for c in church if c.isalnum() or c in " _-").strip().replace(" ", "_") or "우리교회"
    final = out_dir / f"AI콘솔메이트_{safe}용_{stamp}.zip"
    zpath = out_dir / f".만드는중_{os.getpid()}.zip"      # 검사 끝나기 전에는 최종 이름으로 두지 않음
    root = "AI콘솔메이트"
    check_closure()
    new_cfg = {k: cfg[k] for k in KEEP_CFG if k in cfg}
    new_cfg.update(anthropic_api_key="", google_api_key="", wing_ip="", open_browser=True)   # IP는 자동 찾기
    included = []
    try:
        _build_church(zpath, root, new_cfg, included)
    except BaseException:
        zpath.unlink(missing_ok=True)       # 검사에 걸린 결과물은 남기지 않음
        raise
    publish(zpath, final)
    zpath = final
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
    print(f"만들었습니다: {zpath}  ({zpath.stat().st_size // 1024} KB, 파일 {len(names)}개)")
    print(f"교회 설정 포함: {church} · " + (", ".join(included) if included else "(추가 설정 파일 없음)"))
    print("API 키는 넣지 않았습니다.")


def _scan_keys(z, names):
    for n in names:
        if n.endswith((".json", ".txt", ".md", ".py", ".html")) and REAL_KEY.search(z.read(n)):
            raise RuntimeError(f"키가 들어간 파일: {n}")


def _build_church(zpath, root, new_cfg, included):
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in FILES:
            z.write(HERE / f, f"{root}/{f}")
        z.writestr(f"{root}/config.json", json.dumps(new_cfg, ensure_ascii=False, indent=2))
        for f in CHURCH_FILES:
            if (HERE / f).exists():
                z.write(HERE / f, f"{root}/{f}")
                included.append(f)
        mdir = HERE / "manuals"
        if mdir.is_dir():
            for p in mdir.iterdir():
                if p.is_file() and p.suffix in (".md", ".json"):
                    z.write(p, f"{root}/manuals/{p.name}")
                    included.append(f"manuals/{p.name}")
        z.writestr(f"{root}/처음_읽어주세요.txt", CHURCH_FIRST)
    # 안전 확인: 키가 들어가지 않았는지
    # 안전 확인: 키가 들어가지 않았는지 (assert 는 python -O 에서 꺼지므로 명시적 예외)
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        c2 = json.loads(z.read(f"{root}/config.json"))
        if c2.get("anthropic_api_key") or c2.get("google_api_key"):
            raise RuntimeError("API 키가 들어감!")
        _scan_keys(z, names)


if __name__ == "__main__":
    import sys
    if "--church" in sys.argv:
        main_church()
    else:
        main()
