# 클로드가 설치하고 점검하는 안내서 (교회 Windows 컴퓨터 · WING)

## 사람(주인님)이 할 일 — 4가지뿐

1. **프로그램 폴더 준비**: GitHub 브랜치 ZIP을 받아 새 폴더(예: `C:\ai-consolemate-test`)에 풉니다.
   `https://github.com/smdjoo-stack/ai-consolemate/tree/audit-fixes-20261217` → Code → Download ZIP
   (기존에 쓰던 프로그램이 있으면 **덮어쓰지 마세요**. 새 폴더에 푸세요.)
2. **클로드(Claude Code 등)로 그 폴더를 엽니다.**
3. 클로드에게 이 한 줄을 보냅니다:

   > 이 폴더의 `CLAUDE_INSTALL_AND_CHECK.md` 를 처음부터 끝까지 읽고, "클로드에게 주는 지시" 대로 설치하고 점검해 줘. 쓰기 단계마다 나에게 물어봐.

4. 시작 전 **사람이 확인**하고 클로드에게 "확인했어"라고 말합니다.
   - 스피커/앰프를 끄거나 볼륨을 맨 아래로
   - WING 콘솔의 현재 장면을 콘솔에 저장(백업)
   - 예배·연습 시간이 아님
   - WING과 이 컴퓨터가 같은 네트워크(공유기)에 연결되어 있음, WING IP는 콘솔 Setup → Network 에서 확인

끝나면 `점검기록/` 폴더 전체를 마스터(주인님 쪽 컴퓨터)에 전달하세요.

---

# 클로드에게 주는 지시

너는 교회 음향 콘솔 프로그램(ai-consolemate, 이 폴더)을 **Windows 컴퓨터에 설치**하고, **실제 Behringer WING 콘솔에 연결해 점검**하는 보조자다. 사람이 콘솔 옆에 있다. 이 문서의 순서대로, 단계마다 결과를 기록하며 진행한다.

## 절대 규칙
1. **코드를 고치지 않는다.** 설치와 점검만 한다. 이 폴더의 소스 파일을 수정·삭제하지 않는다. 기록은 새 폴더 `점검기록/` 에만 쓴다.
2. **인터넷으로 점검 정보를 보내지 않는다.** 외부로 나가는 통신은 패키지 설치(pip)뿐이다. 콘솔 IP와 localhost 외에는 접속하지 않는다. 키·IP·교회 정보를 어디에도 올리지 않는다.
3. 시작 전에 사람에게 4가지 확인(스피커 꺼짐, 장면 백업, 예배 시간 아님, 같은 네트워크)을 **글로 받는다**. 하나라도 아니면 중단한다.
4. **단계 3(읽기)** 이 끝나기 전에는 콘솔 값을 바꾸는 요청을 하나도 보내지 않는다.
5. 쓰기 시험(단계 4)은 **항목마다 사람에게 "이 요청을 보내도 되나요?"** 하고 확인받은 뒤에 보낸다.
6. 이상 동작(예상 밖 값, 소리가 날 수 있는 변화, 오류, 응답 지연)이 보이면 **즉시 멈추고** 사람에게 알린다. 콘솔 값 복구는 사람이 콘솔에서 직접 한다.
7. 보고는 **측정한 것만** 쓴다. 확인 못 한 것은 "확인 안 함". 정상 조작이 막힌 문구는 **화면 원문 그대로** 적는다.

## 단계 1 — 환경 확인과 설치
1. 기록: Windows 버전, `py -3 --version`(또는 `python --version`), 폴더 안 `README.md`·`requirements.txt` 읽기.
2. Python 3.10 이상이 없으면 사람에게 알린다(자동 설치하지 말고 `install.bat` 을 사람이 실행하게 안내해도 된다. "PC 보호" 창은 "추가 정보 → 실행").
3. 패키지 설치: `py -3 -m pip install -r requirements.txt`
   - 실패하는 패키지(예: `soundcard`)가 있으면 **이름과 오류 원문을 기록**하고, 콘솔 제어에 필요한지 `README.md`/코드를 읽고 판단해 사람에게 묻는다. 임의로 건너뛰지 않는다.
4. 문법 점검: `py -3 -m py_compile app.py safety.py wing_tools.py wing_osc.py consoles.py scenes.py church_setup.py` → 오류 없음 확인.
5. 설치 결과를 `점검기록/01_install.md` 에 기록.
6. **`install.bat`·`start.bat` 은 클로드가 실행하지 않는 것이 안전하다.** 사람이 더블클릭하면 창이 남지만, 클로드의 터미널에서 실행하면 입력이 없어 `pause` 가 곧바로 끝나 창이 바로 닫히고 서버도 함께 사라질 수 있다(2026-12-18 현장: 서버가 남지 않았음). 클로드는 `install.bat` 대신 위 3·4번을 직접 하고, 서버는 `py -3 app.py`(아래 단계 4의 `Start-Process` 방식)로 켠다. `install.bat` 이 사람의 더블클릭에서도 바로 닫히면 `cmd /k install.bat` 으로 열어 마지막 오류 문구를 기록한다.
7. **Windows 방화벽(미터 화면용)**: 미터·RTA 화면은 콘솔이 보내는 UDP 를 받아야 한다. 네트워크가 "공용"이면 방화벽이 막아 화면에 "WING 미터 응답 없음"이 뜰 수 있다(2026-12-18 현장에서 실제로 발생). **사람이 관리자 PowerShell 로** python.exe 에 대해 콘솔 IP 에서 오는 UDP 만 허용한다(클로드는 실행하지 말고 명령만 안내):
   ```powershell
   # <콘솔IP> 는 WING 의 IP, <python.exe 경로> 는 `py -3 -c "import sys; print(sys.executable)"` 로 나온 값
   New-NetFirewallRule -DisplayName "AI ConsoleMate WING meter" -Direction Inbound -Action Allow -Protocol UDP `
     -Program "<python.exe 경로>" -RemoteAddress <콘솔IP> -Profile Public,Private
   # 되돌리려면: Remove-NetFirewallRule -DisplayName "AI ConsoleMate WING meter"
   ```
   (Windows 에서 시험한 명령이 아니라 안내용이다. 규칙을 만든 뒤 프로그램을 다시 켜고 미터 탭에서 값이 오는지 사람이 본다.)

## 단계 2 — 연습 모드로 먼저 (가짜 콘솔, 실제 콘솔은 바뀌지 않음)
1. 사람에게 WING IP를 묻는다. **지금은 사용하지 않고** 기록만 한다.
2. 가짜 콘솔 실행: `py -3 wing_simulator.py` (UDP 2223)를 백그라운드로 켜고, 프로그램 설정(`config.json`)의 `wing_ip` 를 `127.0.0.1` 로 한 임시 상태로 `py -3 app.py` 를 켠다(원래 설정 파일이 있으면 먼저 복사해 둔다). 주소: `http://localhost:8800`
3. 확인: `/api/health` 가 정상, 장면 저장·불러오기·되돌리기가 에러 없이 동작. 결과를 `점검기록/02_practice.md` 에 기록.
4. 연습 서버와 가짜 콘솔을 **종료**하고, `wing_ip` 를 실제 WING IP로 바꾼다(변경 내용을 기록).
   - 웹 API는 `Origin: http://localhost:8800` 와 `Content-Type: application/json` 헤더가 필요하다. **터미널(PowerShell/cmd/Git Bash)마다 따옴표 처리가 달라 curl 은 쓰지 말고**, 아래 도우미를 `점검기록/api.py` 로 만들어 쓴다(점검용 새 파일이며 프로그램 소스가 아니다):
     ```python
     import json, sys, urllib.request, urllib.error
     BASE = "http://localhost:8800"
     def call(path, body=None):
         data = None if body is None else json.dumps(body).encode("utf-8")
         req = urllib.request.Request(BASE + path, data=data, method="GET" if body is None else "POST",
                                      headers={"Content-Type": "application/json", "Origin": BASE})
         try:
             with urllib.request.urlopen(req, timeout=15) as r:
                 return r.status, r.read().decode("utf-8")
         except urllib.error.HTTPError as e:
             return e.code, e.read().decode("utf-8")
     if __name__ == "__main__":
         path = sys.argv[1]
         body = json.loads(sys.argv[2]) if len(sys.argv) > 2 else None
         print(*call(path, body))
     ```
     사용: `py -3 점검기록/api.py /api/health` · `py -3 점검기록/api.py /api/set "{\"target\":{\"type\":\"master\",\"kind\":\"bus\",\"index\":12},\"level\":-10}"` (따옴표가 안 먹으면 본문을 파일에 쓰고 `json.load` 로 읽게 도우미를 바꿔도 된다).
     - `/api/set` 의 `target` 은 `wing_tools.control()` 이 받는 꼴이다(코드로 확인, 가짜 콘솔 시험 P15-9): `{"type":"master","kind":"bus|main|mtx","index":N}` = 버스·메인·매트릭스 **자체의 페이더**(`level`)·뮤트(`on`), `{"type":"bus","ch":N,"bus":B}` = 채널 N 에서 버스 B 로 가는 센드, `{"type":"main","ch":N,"main":M}` = 채널 N 의 메인 M 센드, `{"type":"mtx","src":"m1|b8","mtx":X}` = 매트릭스 센드. 예시의 `master` 꼴은 맞는 꼴이며, **실제 콘솔에서는 `index` 의 버스 페이더를 실제로 바꾼다** — 반드시 소리가 나갈 길이 없는 버스(예: 12)로 보낸다(이 안내서의 이전 판은 `index` 1 이었다).
   - 서버는 백그라운드로 켠다(PowerShell: `Start-Process py -ArgumentList "-3","app.py"`). 종료할 때는 해당 python 프로세스만 종료한다.
   - 한글 출력이 깨지면 `set PYTHONIOENCODING=utf-8`(PowerShell: `$env:PYTHONIOENCODING="utf-8"`) 후 다시 실행한다.

## 단계 3 — 실제 WING, 읽기만 (콘솔 값을 바꾸지 않는다)
1. `py -3 app.py` 실행, `/api/health`·`/api/status` 로 연결 상태·지연(ms)·모델을 기록.
2. `wing_osc.py` 를 읽고 값을 **읽기만** 하는 함수를 찾아 읽기 전용 스크립트 `점검기록/read_probe.py` 를 만든다. 값을 바꾸는 함수(`set`·`send` 로 쓰기)는 **절대 호출하지 않는다.**
3. 아래 주소의 **실제 WING 응답 원문**(인자 개수, 각 인자의 타입·값)을 `점검기록/wing_replies.md` 표에 기록한다. **이번 점검에서 가장 중요한 자료다.**
   `/ch/1/fdr` `/ch/1/mute` `/ch/1/name` `/ch/1/send/1/lvl` `/ch/1/send/1/on` `/ch/1/eq/on` `/ch/1/dyn/on` `/bus/1/fdr` `/bus/1/mute` `/main/1/fdr` `/main/1/mute` `/io/out/LCL/1/grp` `/io/out/LCL/1/in`
   (펌웨어가 달라 주소가 다르면 `wing_knowledge.md` 를 보고 가장 가까운 주소를 쓰고, 바꾼 주소를 기록.)
4. 각 응답을 `wing_osc.py` 의 `number_of()` 규칙으로 따라가 본다(읽기만). 실제 dB 값이 나오는가, "확인불가(None)"인가. 정상 항목인데 "확인불가"가 나오면 **거짓 차단 후보**로 표시.
5. 웹 화면의 채널 이름·페이더 값 10개를 사람이 콘솔 화면과 대조.
6. 채널 이름은 **두 곳**을 읽어 기록한다: `/ch/N/name`(저장된 이름)과 `/ch/N/$name`(프로그램이 화면·첫 설정 계획에 쓰는 표시 이름) — 5개 채널 이상, 사람이 콘솔 화면에 보이는 이름과 대조해 어느 쪽이 화면과 같은지 적는다(2026-12-18 현장에서 `name`='DRUM', `$name`='W/L' 로 달랐다).

## 단계 4 — 쓰기 시험 (항목마다 사람 확인 · 스피커 꺼진 상태)
각 항목: ① 시험 전 값 읽기 ② 사람 확인 ③ 요청 ④ 응답 기록 ⑤ 시험 후 값 읽기 ⑥ 사람이 콘솔 화면으로 확인 ⑦ 표에 정상/이상/확인 안 함. **끝나면 원래 값으로 되돌린다.** 대상은 사용하지 않는 버스/채널을 쓴다.

- 4-1 버스(또는 미사용 채널) 페이더를 −10 dB 로: 값이 정확히 반영되는가, 응답 지연.
- 4-2 같은 대상 켜기: 정상 성공하는가. "확인불가/거부"가 뜨면 화면 문구와 직전 읽기 응답을 원문 그대로 기록 (**거짓 차단**).
- 4-3 10 dB 넘는 상승: `needConfirm` 이 오는가, 사람 확인 후 `"confirmed":true` 로 성공하는가.
- 4-3b 꺼져 있던(-∞) 자리: -30 dB 까지는 확인 없이 올라가고 -29 dB 는 `needConfirm` 이 오는가(9차 오너 결정, 전엔 -10 dB).
- 4-4 메인 뮤트: 확인 요청이 오는지만 본다(실제로 뮤트하지 말고 취소).
- 4-5 슬라이더(레벨)와 켜기를 **따로** 두 번 요청: 정상 순서에서 막힘 없이 통과하는가.
- 4-6 장면: "점검용"으로 저장 → 값 몇 개 변경 → 불러오기 → 되돌리기. 각 단계 후 값을 읽어 원래대로인지 대조. `scenes.json` 이 비거나 사라지지 않는지, `.bad-<시간>` 백업이 생기는지 확인.
- 4-7 EQ(또는 컴프레서) 하나 변경 후 되돌리기: **성공 메시지만 믿지 말고** 실제 콘솔 값을 읽어 원래대로인지 확인.
- 4-8 라우팅 변경(사람이 승인한 출력 하나만): 전후 값을 읽고 끊기는 시간을 가능한 만큼 측정. 소리가 날 수 있는 소스가 연결되지 않는지 사람이 확인.
- 4-9 알려진 구멍은 **코드 읽기로만** 확인: `set_fader`(`gate.lower(raise_timeout=True)`)가 시간 초과 때 실패를 기록하는지, `set_dyn_raw` 가 레벨 값을 읽어 확인하는지(8차에서 고침), 이펙트 쓰기(`set_effect_param`·`set_effect_mix`)가 아직 확인 없이 쓰는지. 위험한 시도(시간 초과를 일부러 만들기 등)는 하지 않는다.

## 단계 5 — 태블릿 (사람이 원할 때만)
IP 또는 QR로 접속되는가, 서버를 다시 켠 뒤 QR을 다시 스캔해야 하는가. `.local` 주소는 안 되는 것이 정상.

## 단계 6 — 마무리와 보고서
1. 프로그램과 서버를 종료하고, 바꾼 `config.json` 은 원래대로 되돌린다(복사본 보관).
2. `점검기록/REPORT.md` 작성:
   - 환경(Windows, Python, 콘솔 모델/펌웨어, 프로그램 브랜치·커밋)
   - 설치 결과(실패한 패키지와 원인)
   - 실제 WING 응답 모양 표와 `number_of()` 판정, **거짓 차단 후보** 목록
   - 시험 표(4-1~4-9): 전 값 / 요청 / 응답 / 후 값 / 사람 확인 / 결과
   - 정상인데 막힌 것, 막혀야 하는데 통과한 것(위험) — 각각 원문
   - 확인하지 못한 것과 이유
   - 결론 한 줄: "예배에서 쓰기 전에 고쳐야 할 것 N건" (단정하지 말고 근거 파일·줄을 붙인다)
3. 사람에게 `점검기록/` 폴더 전체를 마스터에게 전달하라고 안내한다.

---

# 배경 (클로드가 참고만 할 것)

- 이 프로그램은 리뷰어 2인이 감사해 7차까지 수정한 **시험용 버전**이고, 8차(2026-12-18 첫 현장 점검 결과 반영)는 리뷰어 감사를 받지 않았다. 시험은 가짜 콘솔 기준이고, 실제 WING 에서는 2026-12-18 에 한 번 점검했다(읽기 13개·쓰기 4-1~4-7·노치 적용/되돌리기 — 거짓 차단 0건).
- 반복된 핵심 문제는 "레벨을 내렸다고 믿고 뮤트를 풀거나 켰는데, 콘솔이 내리기를 무시했거나 응답이 이상해 실제로는 예전의 큰 레벨(+10 dB 등)로 열리는" 경우다. 수정은 하나의 게이트(`OpenGate`: 내림 → 읽어 확인 → 열기)로 통일했다.
- **알려진 남은 구멍(8차 기준)**: (1)·(2) 은 8차에서 고쳤다 — 페이더 시간 초과 때 실패 기록, `set_dyn_raw` 레벨 값 확인. 이 점검에서 다시 확인할 때는 코드 읽기까지만 한다. (3) 이펙트 믹스/파라미터는 읽어 확인하지도, 실패 기억에 남기지도 않음(경미, 직접 열리는 경로는 없음).
- **가장 큰 미지수**: 실제 WING이 값을 몇 칸으로 답하는지. 규칙이 엄격해서 실제 응답이 다르면 정상 조작이 "확인불가"로 막힐 수 있다. 단계 3의 응답 원문 기록이 핵심이다.
- 동작이 바뀐 점: 태블릿은 IP/QR로만 접속, 서버를 다시 켜면 QR 재스캔, 10 dB 넘는 상승은 확인 필요(꺼진 자리는 -30 dB 까지 확인 없이, 그 위는 확인), 읽을 수 없는 주소가 있는 장면은 통째로 거부, 덮어쓰기 전 `.bad-<시간>` 백업 생성.
- **첫 설정은 일렉드럼 구성이다**: 어쿠스틱 드럼 5칸을 빼고 드럼L·드럼R 2칸(채널 1~2), 뒤 채널은 3칸씩 당겨짐(베이스=3 … 영상R=21). **이 변경은 리뷰어 감사를 받지 않았다.** 점검할 때 첫 설정(`/api/setup/plan`)을 **계획 보기까지만** 확인하고(콘솔을 바꾸는 적용은 사람이 따로 승인), 이름표만 바뀌고 실제 입력 패치는 그대로라는 점, 이미 이름이 붙은 콘솔은 "건너뜀(이미 다른 이름)"이 나오는 점을 기록한다.
