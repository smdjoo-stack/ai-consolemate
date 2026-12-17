"""예배 순서 버튼(씬) 저장소.

콘솔의 스냅샷이 아니라 이 프로그램이 직접 저장합니다 (scenes.json).
각 씬은 "OSC 주소 → 값" 목록과, 무엇을 담았는지(scope)를 가집니다.
"""

import contextlib
import json
import os
import threading
import time
import uuid
from pathlib import Path

import safety

# 시험용: CONSOLEMATE_SCENES 환경변수로 다른 파일을 쓸 수 있음
PATH = Path(os.environ.get("CONSOLEMATE_SCENES") or (Path(__file__).parent / "scenes.json"))

# 저장할 때 고를 수 있는 범위
SCOPE_DEFAULT = {"mute": True, "fader": True, "sends": False, "mains": False, "buses": False}
SCOPE_LABELS = {
    "mute": "채널 뮤트",
    "fader": "채널 페이더(MAIN 크기)",
    "sends": "모니터 센드",
    "mains": "메인 출력 센드(CENTER·YOUTUBE 등)",
    "buses": "모니터(버스) 전체 볼륨·뮤트",
}
COLORS = ["#8b6cff", "#22d3ee", "#34d399", "#fbbf24", "#f472b6", "#fb923c", "#5b8cff", "#a3e635"]


class SceneStore:
    """씬 저장소. 화면 서버와 MCP(AI 도구)는 서로 다른 프로세스라 저장소가 따로 있으므로,
    바꾸기 전에 파일을 다시 읽어(다른 쪽이 저장한 씬을 지우지 않게) 잠금 안에서 고치고 바로 저장한다."""

    def __init__(self, path: Path = PATH):
        self.path = path
        self.lock = threading.RLock()
        self._scenes = []
        self._sig = None               # 마지막으로 읽거나 쓴 파일의 (수정시각, 크기)
        self.active_id = None          # 마지막으로 적용한 씬 (이 프로세스 안에서만)
        self._undo = None              # last_undo 의 메모리 사본(파일 `scenes.undo.json` 과 같은 내용)
        self._undo_sig = None
        self._load()

    # ---- 파일 읽기/쓰기
    def _stat(self):
        try:
            st = self.path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _load(self):
        self._sig = self._stat()
        if self._sig is None:
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8")).get("scenes", [])
            self._scenes = safety.clean_scenes(raw, skip_bad=True, max_items=None)     # 파일 읽기에는 개수 상한 없음
            if len(self._scenes) != len(raw):
                safety.backup_bad(self.path, f"씬 {len(raw) - len(self._scenes)}개가 올바르지 않아 뺌")
        except (OSError, ValueError, AttributeError):
            # 읽지 못하거나 검사에 걸리면 빈 목록(잘못된 파일이 콘솔 값을 움직이지 못하게) — 단, 다음 저장이 원본을 덮어쓰기 전에 보관해 둔다
            safety.backup_bad(self.path, "읽기 실패")
            self._scenes = []

    def _refresh(self):
        if self._stat() != self._sig:
            self._load()

    # ---- 되돌리기 값(가장 최근 적용 1건): 화면 서버와 AI 도구(MCP)가 같이 보도록 파일로도 둔다
    @property
    def _undo_path(self):
        return self.path.with_name(self.path.stem + ".undo.json")

    @property
    def last_undo(self):
        """{"scene": 이름, "values": {...}, "at": 시각} 또는 None. 다른 프로세스가 바꿨으면 파일에서 다시 읽는다."""
        with self.lock:
            try:
                st = self._undo_path.stat()
                sig = (st.st_mtime_ns, st.st_size)
            except OSError:
                sig = None
            if sig != self._undo_sig:
                self._undo_sig = sig
                self._undo = None
                if sig is not None:
                    try:
                        u = json.loads(self._undo_path.read_text(encoding="utf-8"))
                        if isinstance(u, dict) and isinstance(u.get("values"), dict) and isinstance(u.get("scene"), str):
                            self._undo = u      # 값은 적용할 때 safety 검사를 다시 거친다
                    except (OSError, ValueError):
                        pass
            return self._undo

    @last_undo.setter
    def last_undo(self, value):
        with self.lock:
            self._undo = value
            try:
                if value is None:
                    self._undo_path.unlink(missing_ok=True)
                else:
                    safety.atomic_write_text(self._undo_path, json.dumps(value, ensure_ascii=False))
            except OSError:
                pass                            # 파일로 못 남겨도 이 프로세스 안에서는 동작
            try:
                st = self._undo_path.stat()
                self._undo_sig = (st.st_mtime_ns, st.st_size)
            except OSError:
                self._undo_sig = None

    @property
    def scenes(self):
        with self.lock:
            self._refresh()
            return self._scenes

    @scenes.setter
    def scenes(self, value):
        with self.lock:
            self._scenes = value
            self._sig = self._stat()

    @contextlib.contextmanager
    def transaction(self):
        """읽기→고치기→쓰기를 한 덩어리로: 스레드 잠금 + 다른 프로세스와의 파일 잠금, 시작할 때 최신 파일을 다시 읽는다."""
        with self.lock, safety.file_lock(self.path.with_suffix(".lock")):
            self._load()
            yield

    def _write(self):
        safety.atomic_write_text(self.path, json.dumps({"scenes": self._scenes}, ensure_ascii=False, indent=1))
        self._sig = self._stat()

    def find(self, key):
        """id 또는 이름으로 찾기 (이름은 공백·대소문자 무시)."""
        if not key:
            return None
        k = str(key).strip().lower().replace(" ", "")
        with self.lock:
            for s in self.scenes:
                if s["id"] == key or s["name"].strip().lower().replace(" ", "") == k:
                    return s
        return None

    def upsert(self, name, values, scope, sid=None, lineup=None):
        name = str(name).strip()[:30]
        if not name:
            raise ValueError("이름을 입력해 주세요.")
        with self.transaction():
            s = self.find(sid) if sid else self.find(name)
            now = time.strftime("%Y-%m-%d %H:%M")
            if s is None:
                s = {"id": uuid.uuid4().hex[:8], "name": name, "color": COLORS[len(self._scenes) % len(COLORS)], "created": now}
                self._scenes.append(s)
            s.update({"name": name, "values": values, "scope": scope, "updated": now})
            if lineup is not None:
                s["lineup"] = str(lineup).strip()[:12]
            self._write()
            return s

    def delete(self, sid):
        with self.transaction():
            self._scenes = [s for s in self._scenes if s["id"] != sid]
            if self.active_id == sid:
                self.active_id = None
            self._write()

    def rename(self, sid, name):
        name = str(name).strip()[:30]
        if not name:
            raise ValueError("이름을 입력해 주세요.")
        with self.transaction():
            s = self.find(sid)
            if not s:
                raise KeyError("없는 순서입니다.")
            other = self.find(name)
            if other and other["id"] != sid:
                raise ValueError("같은 이름이 이미 있습니다.")
            s["name"] = name
            self._write()

    def set_lineup(self, sid, lineup):
        with self.transaction():
            s = self.find(sid)
            if not s:
                raise KeyError("없는 순서입니다.")
            s["lineup"] = str(lineup or "").strip()[:12]
            self._write()

    def move(self, sid, delta):
        with self.transaction():
            i = next((n for n, s in enumerate(self._scenes) if s["id"] == sid), None)
            if i is None:
                return
            j = max(0, min(len(self._scenes) - 1, i + int(delta)))
            self._scenes.insert(j, self._scenes.pop(i))
            self._write()


STORE = SceneStore()
