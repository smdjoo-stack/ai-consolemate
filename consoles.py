"""여러 기종의 콘솔을 한 가지 방식으로 찾고 여는 곳.

- WING / WING Compact / WING Rack  → wing_osc.WingClient  + WingTools
- X32 / X32 Compact / Producer / Rack / Core, Midas M32 → x32_osc.X32Client + X32Tools

화면·AI·예배 순서는 WING 방식 주소로 말하고, X32Client 가 X32 주소로 바꿔 줍니다.
"""

import time

import safety
import wing_osc
import x32_fx
import x32_osc
from wing_osc import WingClient, number_of
from x32_osc import X32Client
from wing_tools import WingTools, ToolError

FAMILY_LABEL = {"wing": "Behringer WING 계열", "x32": "Behringer X32 / Midas M32 계열"}


def model_label(info):
    raw = (info or {}).get("model", "")
    fam = (info or {}).get("family", "wing")
    if fam == "wing":
        return {"wing-fullsize": "WING", "wing-compact": "WING Compact", "wing-rack": "WING Rack"}.get(
            raw, raw.replace("-", " ").upper() if raw else "WING")
    return raw or "X32"


def discover(timeout=1.5):
    """WING 과 X32/M32 를 함께 찾음. 실제 콘솔을 연습용(127.0.0.1)보다 앞에."""
    found = [dict(f, family="wing") for f in wing_osc.discover(timeout=timeout)]
    seen = {f["ip"] for f in found}
    found += [f for f in x32_osc.discover(timeout=min(timeout, 1.0)) if f["ip"] not in seen]
    for f in found:
        f["label"] = model_label(f)
    return sorted(found, key=lambda f: f["ip"].startswith("127."))


def detect(ip):
    """IP 만 알 때 기종 알아내기. WING 이 먼저, 아니면 X32. 모르면 None."""
    try:
        c = WingClient(ip, timeout=0.7)
        try:
            c.get("/ch/1/name")
            return {"ip": ip, "family": "wing", "model": "", "name": ""}
        finally:
            c.close()
    except (TimeoutError, OSError):
        pass
    return x32_osc.probe(ip)


class X32Tools(WingTools):
    """X32/M32: 채널 32, 버스 16, 메인 = LR(1)·MONO(2), 매트릭스 6, DCA 8.
    입력 단자 바꾸기는 아직 지원하지 않습니다(콘솔에서 직접). 출력 단자는 보기·바꾸기를 지원합니다. 이펙트는 슬롯 1~8 조절을 지원합니다."""
    LIMITS = {"ch": 32, "aux": 8, "bus": 16, "main": 2, "mtx": 6, "dca": 8}
    family = "x32"
    model_label = "X32"
    NAME_MAX = 12          # X32 채널 이름 12자
    NOT_YET = "X32/M32에서는 ‘{}’ 기능을 이 프로그램에서 아직 쓸 수 없습니다. 콘솔의 {} 화면에서 직접 해 주세요."

    def _name(self, kind, index):
        n = super()._name(kind, index)
        if not n and kind == "main":
            return {1: "MAIN LR", 2: ""}.get(int(index), "")
        return n

    def output_routing(self, max_age=10.0):
        return {"by_source": {}, "other": [], "nodes": {}, "raw": {}}

    def input_catalog(self):
        raise ToolError(self.NOT_YET.format("입력 단자 바꾸기", "ROUTING"))

    def outputs_in_group(self, grp):
        raise ToolError(self.NOT_YET.format("출력 단자 보기·바꾸기", "ROUTING"))

    def set_channel_input(self, *a, **k):
        raise ToolError(self.NOT_YET.format("입력 단자 바꾸기", "ROUTING"))

    def set_output_routing(self, *a, **k):
        raise ToolError(self.NOT_YET.format("출력 단자 바꾸기", "ROUTING"))

    def get_routing(self):
        rows = []
        for ch in self._used_channels():
            src = self._source(ch)
            rows.append({"채널": ch, "이름": self._name("ch", ch),
                         "입력": f"{self.GRP_KO.get(src[0], src[0])} {src[1]}번" if src else "없음"})
        return {"채널_입력": rows, "안내": "X32/M32에서는 출력 단자 연결은 이 프로그램에서 볼 수 없습니다. 콘솔 ROUTING 화면을 보세요."}

    # ---- 이펙트 (X32/M32: 슬롯 1~8, 값은 콘솔 안에서 0~1 → x32_fx 가 실제 단위로 바꿈)
    def _fx_slot(self, slot):
        s = int(slot)
        if not 1 <= s <= 8:
            raise ToolError("X32/M32 이펙트 슬롯은 1~8입니다.")
        return s

    def _fx_kind(self, s):
        n = self.w._raw_num(f"/fx/{s}/type")
        return x32_fx.type_name(s, n) if n is not None else None

    def _fx_params(self, s, kind):
        out = []
        misses = 0
        partial = self.__dict__.setdefault("_fx_partial", set())
        partial.discard(s)
        for p in x32_fx.params_of(kind):
            try:
                x = self.w._raw_num(f"/fx/{s}/par/{p['n']:02d}")
            except TimeoutError:
                misses += 1
                if misses >= 2:         # 연달아 두 번 대답이 없음 — 나머지를 하나씩 기다리지 않고 포기
                    partial.add(s)      # 일부만 읽었다는 표시 (list_effects·effect_detail 이 결과에 덧붙임)
                    break
                continue
            misses = 0                  # 대답이 왔으면 연속 실패 횟수는 다시 0부터
            if x is None:
                continue
            out.append({"이름": str(p["n"]), "설명": p["name"], "표시값": x32_fx.show(p, x),
                        "값": None if p["kind"] == "enum" else round(x32_fx.to_real(p, x), 4), "0~1": round(x, 4),
                        "종류": p["kind"], "선택지": p.get("items")})
        return out

    def list_effects(self):
        fx = []
        for s in range(1, 9):
            try:
                kind = self._fx_kind(s)
            except TimeoutError:
                continue
            if kind is None:
                continue
            ps = self._fx_params(s, kind)
            mix = next((p for p in ps if p["설명"].lower().startswith("mix") and p["값"] is not None), None)
            item = {"슬롯": s, "종류": kind, "설명": x32_fx.TYPE_KO.get(kind, kind),
                    "섞는양_%": mix["값"] if mix else None, "사용처": [], "설정": ps,
                    "주요": ps[0]["이름"] if ps else None}
            if s in self.__dict__.get("_fx_partial", ()):
                item["일부만_읽음"] = True     # 콘솔이 중간에 대답하지 않아 설정 목록이 다 채워지지 않음
            fx.append(item)
        return {"이펙트": fx, "안내": "X32/M32 이펙트는 슬롯 1~8. 설정 이름은 번호(예: 2) 또는 영문 이름입니다."}

    def effect_detail(self, slot):
        s = self._fx_slot(slot)
        kind = self._fx_kind(s)
        if kind is None:
            raise ToolError("이 슬롯의 이펙트를 읽지 못했습니다.")
        ps = self._fx_params(s, kind)
        mix = next((p for p in ps if p["설명"].lower().startswith("mix") and p["값"] is not None), None)
        r = {"슬롯": s, "종류": kind, "설명": x32_fx.TYPE_KO.get(kind, kind),
             "섞는양_%": mix["값"] if mix else None, "설정": ps}
        if s in self.__dict__.get("_fx_partial", ()):
            r["일부만_읽음"] = True            # 콘솔이 중간에 대답하지 않아 설정 목록이 다 채워지지 않음
        return r

    def _fx_set(self, s, kind, p, real):
        addr = f"/fx/{s}/par/{p['n']:02d}"
        before = x32_fx.show(p, self.w._raw_num(addr) or 0)
        if p["kind"] == "enum":
            items = p.get("items") or []
            if isinstance(real, str) and real in items:
                real = items.index(real)
            real = int(real)
            if not 0 <= real < len(items):
                raise ToolError(f"{p['name']} 은(는) {', '.join(f'{i}={t}' for i, t in enumerate(items))} 중에서 번호로 고르세요.")
            self.w.raw_set(addr, real)
        else:
            try:
                self.w.raw_set(addr, float(x32_fx.to_unit(p, float(real))))
            except ValueError as e:
                raise ToolError(str(e))
        time.sleep(0.05)
        after = x32_fx.show(p, self.w._raw_num(addr) or 0)
        return {"슬롯": s, "종류": kind, "설정": p["name"], "이전": before, "현재": after}

    def set_effect_param(self, slot, param, value):
        s = self._fx_slot(slot)
        kind = self._fx_kind(s)
        if kind is None:
            raise ToolError("이 슬롯의 이펙트를 읽지 못했습니다.")
        p = x32_fx.find_param(kind, param)
        if p is None:
            names = ", ".join(f"{q['n']}={q['name']}" for q in x32_fx.params_of(kind))
            raise ToolError(f"이 이펙트({kind})에는 '{param}' 설정이 없습니다. 가능: {names}")
        return self._fx_set(s, kind, p, value)

    def set_effect_mix(self, slot, mix_percent):
        s = self._fx_slot(slot)
        kind = self._fx_kind(s)
        p = next((q for q in x32_fx.params_of(kind or "") if q["name"].lower().startswith("mix") and q["kind"] != "enum"), None)
        if p is None:
            raise ToolError("이 이펙트는 섞는 양(Mix)을 원격으로 바꿀 수 없습니다. 센드 크기로 조절하세요.")
        r = self._fx_set(s, kind, p, safety.clamp(mix_percent, p["lo"], p["hi"], "섞는 양"))
        return {"슬롯": s, "종류": kind, "이전_%": r["이전"], "현재_%": r["현재"]}

    def set_effect_type(self, slot, type, confirmed=False):
        s = self._fx_slot(slot)
        try:
            idx = x32_fx.type_index(s, type)
        except ValueError as e:
            raise ToolError(str(e))
        old = self._fx_kind(s)
        new = x32_fx.type_names(s)[idx]
        if not confirmed:
            raise ToolError(f"슬롯 {s}의 이펙트를 {old} → {new} 로 바꾸면 이 슬롯의 설정이 모두 기본값이 되고 소리가 달라집니다. "
                            "사용자에게 확인을 받은 뒤 confirmed=true 로 다시 호출하세요.")
        self.w.raw_set(f"/fx/{s}/type", idx)
        time.sleep(0.15)
        return {"슬롯": s, "이전": old, "현재": self._fx_kind(s)}

    # ---- 출력 단자 (X32/M32 /outputs/...)
    def _out_state(self, grp, n):
        base = f"/outputs/{grp}/{n:02d}"
        src = self.w._raw_num(base + "/src")
        pos = self.w._raw_num(base + "/pos")
        return None if src is None else int(src), None if pos is None else int(pos)

    def get_output_patch(self, group=None):
        groups = [group] if group else list(x32_fx.OUT_GROUPS)
        out = []
        for g in groups:
            if g not in x32_fx.OUT_GROUPS:
                raise ToolError(f"group 은 {', '.join(x32_fx.OUT_GROUPS)} 중 하나입니다.")
            count, label = x32_fx.OUT_GROUPS[g]
            rows = []
            for n in range(1, count + 1):
                try:
                    src, pos = self._out_state(g, n)
                except TimeoutError:
                    continue
                if src is None:
                    continue
                name = x32_fx.OUT_SRC[src] if 0 <= src < len(x32_fx.OUT_SRC) else f"?{src}"
                rows.append({"번호": n, "내보내는_신호": name, "설명": x32_fx.out_src_ko(name),
                             "위치": x32_fx.OUT_POS[pos] if pos is not None and 0 <= pos < len(x32_fx.OUT_POS) else None})
            out.append({"그룹": g, "이름": label, "출력": rows})
        return {"출력단자": out}

    def set_output_patch(self, group, number, source, position=None, confirmed=False):
        if group not in x32_fx.OUT_GROUPS:
            raise ToolError(f"group 은 {', '.join(x32_fx.OUT_GROUPS)} 중 하나입니다.")
        count, label = x32_fx.OUT_GROUPS[group]
        n = int(number)
        if not 1 <= n <= count:
            raise ToolError(f"{label} 은(는) 1~{count} 번까지 있습니다.")
        try:
            new = x32_fx.out_src_index(source)
            newpos = None
            if position is not None:
                key = str(position).strip().upper()
                if key not in x32_fx.OUT_POS:
                    raise ValueError(f"위치는 {', '.join(x32_fx.OUT_POS)} 중 하나입니다.")
                newpos = x32_fx.OUT_POS.index(key)
        except ValueError as e:
            raise ToolError(str(e))
        old, oldpos = self._out_state(group, n)
        if old is None or oldpos is None:
            # 지금 연결(소스)뿐 아니라 탭 위치도 알아야 한다 — 모르는 값은 '선택'이 아니라 '알 수 없음': 첫 쓰기 전에 멈춘다(실패 때 되돌릴 원래 값을 모르게 되므로)
            raise ToolError("이 출력 단자의 지금 연결" + ("" if old is None else "(탭 위치)") + "을 콘솔에서 읽지 못해 바꾸지 않았습니다(되돌릴 원래 값을 알 수 없음). 콘솔 연결을 확인하고 다시 시도하세요.")
        oldname, newname = x32_fx.OUT_SRC[old], x32_fx.OUT_SRC[new]
        if not confirmed:
            raise ToolError(f"{label} {n}번 출력을 {oldname} → {newname} 로 바꿉니다. 이 단자에 연결된 스피커·모니터 소리가 바로 달라지거나 끊깁니다. "
                            "사용자에게 확인을 받은 뒤 confirmed=true 로 다시 호출하세요. 직전 상태는 undo_routing 으로 되돌릴 수 있습니다.")
        self._out_undo = (group, n, old, oldpos)
        base = f"/outputs/{group}/{n:02d}"
        try:
            self.w.raw_set(base + "/src", new)
            if newpos is not None:
                self.w.raw_set(base + "/pos", newpos)
            time.sleep(0.05)
            src, pos = self._out_state(group, n)
            if src != new or (newpos is not None and pos != newpos):
                raise ToolError(f"콘솔이 출력 연결 변경을 받아들이지 않았습니다(읽은 값: {x32_fx.OUT_SRC[src] if src is not None and 0 <= src < len(x32_fx.OUT_SRC) else src}).")
        except (ToolError, TimeoutError):
            if self._restore_out(group, n, old, oldpos):     # 지금 쓰던 단자를 원래대로(돌리지 못하면 되돌리기 정보를 남겨 undo_routing 으로 다시 시도)
                self._out_undo = None
            raise
        return {"단자": f"{label} {n}", "이전": oldname, "현재": x32_fx.OUT_SRC[src] if src is not None else "?",
                "위치": x32_fx.OUT_POS[pos] if pos is not None and 0 <= pos < 9 else None}

    def _restore_out(self, group, n, old, oldpos):
        """출력 단자를 old(·oldpos) 로 쓰고 다시 읽어 확인. 확인되면 True."""
        base = f"/outputs/{group}/{n:02d}"
        try:
            self.w.raw_set(base + "/src", old)
            if oldpos is not None:
                self.w.raw_set(base + "/pos", oldpos)
            time.sleep(0.05)
            src, pos = self._out_state(group, n)
            return src == old and pos == oldpos          # 소스와 탭 위치가 둘 다 원래대로 읽혀야 원복된 것
        except (ToolError, TimeoutError):
            return False

    def undo_routing(self):
        u = getattr(self, "_out_undo", None)
        if not u:
            raise ToolError("되돌릴 라우팅 변경이 없습니다.")
        group, n, old, oldpos = u
        if not self._restore_out(group, n, old, oldpos):
            raise ToolError("콘솔이 원래 연결로 돌아갔다고 확인해 주지 않아 되돌리기를 끝내지 못했습니다(되돌리기 정보는 남아 있습니다). 콘솔 ROUTING 화면을 확인하고 다시 시도하세요.")
        self._out_undo = None
        return {"되돌림": f"{x32_fx.OUT_GROUPS[group][1]} {n}번 → {x32_fx.OUT_SRC[old]}"}

    # ---- 콘솔 Scene 저장 / Scene Safes
    def save_console_scene(self, index, name, note="", confirmed=False):
        i = int(index)
        if not 1 <= i <= 99:
            raise ToolError("저장할 Scene 번호는 1~99 입니다(0번은 공장 기준이라 건드리지 않습니다).")
        name = str(name).strip()[:12]
        if not name:
            raise ToolError("Scene 이름이 필요합니다.")
        old = self._scene_name(i)
        if old and not confirmed:
            raise ToolError(f"Scene {i} 에는 이미 ‘{old}’ 가 저장되어 있습니다. ‘{name}’ 으로 덮어쓰면 이전 내용은 사라집니다. "
                            "사용자에게 확인을 받은 뒤 confirmed=true 로 다시 호출하세요.")
        args = self.w.raw_get("/save", ["scene", i, name, str(note or "")])
        ok = next((a for a in args if isinstance(a, (int, float))), 0)
        if not ok:
            raise ToolError("콘솔이 Scene 저장을 받아들이지 않았습니다.")
        time.sleep(0.3)
        return {"저장됨": {"번호": i, "이름": self._scene_name(i) or name}, "덮어씀": old or None,
                "안내": "Scene Safes 는 저장할 때가 아니라 '불러올 때' 적용됩니다. 보호할 묶음은 set_scene_safes 로 정하세요."}

    def _safes_addr(self, i):
        return f"/-show/showfile/scene/{i:03d}/safes"

    def _safes_view(self, i, mask):
        return {"번호": i, "이름": self._scene_name(i), "보호중": [{"묶음": k, "이름": ko, "내용": d} for b, (k, ko, d) in enumerate(x32_fx.SAFES) if mask >> b & 1],
                "보호안함": [k for b, (k, ko, d) in enumerate(x32_fx.SAFES) if not mask >> b & 1]}

    def get_scene_safes(self, index):
        i = int(index)
        if not 1 <= i <= 99:
            raise ToolError("Scene 번호는 1~99 입니다(0번은 Safes 를 가질 수 없습니다).")
        if not self._scene_name(i):
            raise ToolError(f"Scene {i} 은(는) 비어 있습니다.")
        return self._safes_view(i, int(self.w._raw_num(self._safes_addr(i)) or 0))

    def set_scene_safes(self, index, groups):
        i = int(index)
        if not 1 <= i <= 99:
            raise ToolError("Scene 번호는 1~99 입니다(0번은 Safes 를 가질 수 없습니다).")
        if not self._scene_name(i):
            raise ToolError(f"Scene {i} 은(는) 비어 있습니다.")
        keys = [k for k, _, _ in x32_fx.SAFES]
        mask = 0
        for g in groups or []:
            g = str(g).strip().lower()
            if g not in keys:
                raise ToolError(f"알 수 없는 묶음: {g}. 가능: {', '.join(keys)}")
            mask |= 1 << keys.index(g)
        before = int(self.w._raw_num(self._safes_addr(i)) or 0)
        self.w.raw_set(self._safes_addr(i), mask)
        time.sleep(0.05)
        after = int(self.w._raw_num(self._safes_addr(i)) or 0)
        r = self._safes_view(i, after)
        r["이전_보호"] = [k for b, k in enumerate(keys) if before >> b & 1]
        return r

    def _dca_supported(self):
        return True

    def get_dca_assignments_for(self, ch):
        mask = self._dca_mask(int(ch))
        return [d for d in range(1, 9) if mask & (1 << (d - 1))]

    def sends_on_fader(self, on=None):
        addr = "/-stat/sendsonfader"
        if on is not None:
            self.w.raw_set(addr, 1 if on else 0)
            time.sleep(0.05)
        now = bool(int(self.w._raw_num(addr) or 0))
        return {"SendsOnFader": "켜짐" if now else "꺼짐",
                "안내": "켜져 있으면 콘솔 채널 페이더가 '선택한 버스로 가는 센드 크기'를 조절합니다(소리 자체는 그대로). 어느 버스인지는 콘솔에서 고릅니다. 다 쓰면 꺼 주세요."}

    # ---- X32/M32 전용: DCA 배정, 콘솔 Scene
    def _dca_mask(self, ch):
        v = self.w._raw_num(f"/ch/{int(ch):02d}/grp/dca")
        return int(v or 0)

    def get_dca_assignments(self):
        members = {d: [] for d in range(1, 9)}
        for ch in range(1, 33):
            mask = self._dca_mask(ch)
            for d in range(1, 9):
                if mask & (1 << (d - 1)):
                    members[d].append({"채널": ch, "이름": self._name("ch", ch)})
        return {"DCA": [{"dca": d, "이름": self._name("dca", d), "채널": members[d]} for d in range(1, 9)]}

    def set_dca_assign(self, channel, dca, member):
        ch, d = int(channel), int(dca)
        if not 1 <= ch <= 32:
            raise ToolError("채널 번호는 1~32 입니다.")
        if not 1 <= d <= 8:
            raise ToolError("DCA 번호는 1~8 입니다.")
        mask = self._dca_mask(ch)
        new = (mask | (1 << (d - 1))) if member else (mask & ~(1 << (d - 1)))
        if new != mask:
            self.w.raw_set(f"/ch/{ch:02d}/grp/dca", new)
            time.sleep(0.03)
        got = self._dca_mask(ch)
        return {"채널": ch, "이름": self._name("ch", ch), "dca": d, "DCA이름": self._name("dca", d),
                "들어있음": bool(got & (1 << (d - 1))),
                "속한_DCA": [i for i in range(1, 9) if got & (1 << (i - 1))]}

    def _scene_name(self, i):
        args = self.w.raw_get(f"/-show/showfile/scene/{i:03d}/name")
        return next((a for a in args if isinstance(a, str)), "").strip()

    def list_console_scenes(self):
        found = []
        for i in range(100):
            try:
                n = self._scene_name(i)
            except TimeoutError:
                if not found and i == 0:
                    raise
                continue
            if n:
                found.append({"번호": i, "이름": n})
        return {"scenes": found, "안내": "콘솔 안에 저장된 Scene 입니다. 이 프로그램의 '예배 순서' 버튼과는 별개입니다."}

    def recall_console_scene(self, index, confirmed=False):
        i = int(index)
        if not 0 <= i <= 99:
            raise ToolError("Scene 번호는 0~99 입니다.")
        name = self._scene_name(i)
        if not name:
            raise ToolError(f"Scene {i} 은(는) 비어 있습니다. list_console_scenes 로 번호를 확인하세요.")
        if not confirmed:
            raise ToolError(f"Scene {i} ‘{name}’ 을(를) 불러오면 콘솔의 페이더·뮤트 등이 한꺼번에 바뀝니다(Scene Safe 로 보호한 항목 제외). "
                            "사용자에게 확인받은 뒤 confirmed=true 로 다시 호출하세요. 예배 중에는 권하지 않습니다.")
        self.w.raw_set("/-action/goscene", i)
        return {"불러옴": {"번호": i, "이름": name}}

    # ---- X32/M32: 미터 · RTA · 메인 EQ (공통 동작은 WingTools 에 있고, 주소·배열 위치만 다름)
    EQ_BANDS = 6

    def _eq_model_ok(self):
        return True

    def meter_data(self):
        t, v = self.w.meters()
        def at(base, n):
            return v[base + n - 1] if len(v) > base + n - 1 else None
        chans = [{"ch": ch, "name": self._name("ch", ch), "db": round(at(x32_osc.M_CH, ch), 1)}
                 for ch in range(1, 33) if at(x32_osc.M_CH, ch) is not None]
        buses = [{"bus": b, "name": self._name("bus", b), "db": round(at(x32_osc.M_BUS, b), 1)}
                 for b in range(1, 17) if at(x32_osc.M_BUS, b) is not None]
        main = [{"main": m + 1, "name": ("MAIN L", "MAIN R")[m], "db": round(v[x32_osc.M_MAIN + m], 1)}
                for m in range(2) if len(v) > x32_osc.M_MAIN + m]
        return {"channels": chans, "buses": buses, "main": main, "at": t}

    def rta_data(self):
        t, v = self.w.rta()
        return self._rta_from(t, v)

    def _get_band_type(self, b):
        return int(self.w._raw_num(f"/main/st/eq/{b}/type") or 0)

    def _set_band_type(self, b, v):
        self.w.raw_set(f"/main/st/eq/{b}/type", 2 if v is None else v)     # 2 = PEQ(종 모양)

    def _param_spec(self, ch, key):
        if key in ("hc", "hcf", "postins_on") or (key.startswith("eq_") and key[3:4] in ("l", "h")):
            raise ToolError("X32/M32에는 이 설정이 없거나 다른 곳에 있습니다. (EQ는 1~4번 밴드, 로우컷은 HPF)")
        return super()._param_spec(ch, key)


def open_console(ip, family=None):
    """(tools) — family 를 모르면 알아내서 엽니다. 못 찾으면 WING 으로 가정."""
    if family is None:
        info = detect(ip)
        family = info["family"] if info else "wing"
    if family == "x32":
        return X32Tools(X32Client(ip))
    return WingTools(WingClient(ip))


def probe_client(tools, timeout=1.0):
    """상태 점검용 별도 연결 (같은 기종)."""
    return type(tools.w)(tools.w.host, timeout=timeout)


def console_note(tools):
    """AI에게 알려 줄 '지금 연결된 콘솔' 정보."""
    if tools is None:
        return ""
    if tools.family == "x32":
        return ("<console>지금 연결된 콘솔: Behringer X32 / Midas M32 계열.\n"
                "- 도구의 번호 체계는 그대로 쓰되 범위가 다릅니다: 채널 1~32, AUX 입력 1~8, 버스 1~16, "
                "메인 1 = MAIN LR(스테레오), 메인 2 = MONO/CENTER, 매트릭스 1~6, DCA 1~8.\n"
                "- 채널 → MAIN LR 은 켜기/끄기만 있고 크기는 채널 페이더입니다. 채널 → MONO 는 따로 크기가 있습니다.\n"
                "- 게인은 X32 headamp(로컬·AES50 A/B), EQ는 1~4번 밴드(로우/하이 셸빙 밴드 없음), 로우컷은 HPF(20~400 Hz)입니다.\n"
                "- DCA 배정은 get_dca_assignments / set_dca_assign, 콘솔 안의 Scene 은 list_console_scenes / recall_console_scene (불러오기 전 반드시 확인)으로 다룹니다.\n"
                "- 소리 크기는 get_meters, 주파수별 크기(RTA)는 get_rta 로 봅니다.\n"
                "- 하울링은 detect_feedback 으로 찾고, 사용자 확인 후 apply_feedback_notch 로 메인 LR EQ 를 깎습니다(undo_feedback_notch 로 되돌림).\n"
                "- 입력 단자(채널 소스) 바꾸기는 아직 안 됩니다. 출력 단자는 get_output_patch / set_output_patch(confirmed 필요, undo_routing 으로 되돌림)로 봅니다·바꿉니다.\n"
                "- 콘솔 Scene 저장은 save_console_scene(덮어쓰기는 confirmed), Scene Safes 는 get_scene_safes / set_scene_safes 입니다. Scene 을 불러올 때 groups 에 넣은 묶음은 바뀌지 않습니다.\n"
                "- 이펙트(FX)는 슬롯 1~8: list_effects 로 보고, set_effect_mix(섞는 양 %)·set_effect_param(설정 번호/영문 이름, 실제 단위 값)로 조절합니다. 종류 변경(set_effect_type)은 설정이 초기화되므로 확인 후 confirmed=true. 슬롯 1~4 는 센드로 보내는 리버브·딜레이, 5~8 은 인서트용입니다. EQ(GEQ/TEQ)·WAVD·FAC2 의 세부 값은 아직 읽지 못합니다.\n"
                "- 콘솔 사용법 안내는 X32 설명서 자료가 있으면 그것을 따르세요.</console>")
    return ""
