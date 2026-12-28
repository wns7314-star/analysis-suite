"""이 PC에 남기는 것.  설정(열 맞추기 · 최근 파일)과 데이터(메모 · 최근 TAT 기준)를 다른 폴더에 둔다.

    사용자 폴더/runtat/설정/열맞추기/*.json · 설정/최근파일.json
    사용자 폴더/runtat/데이터/메모.json · 데이터/최근_TAT_기준.json
분석 워크스페이스 안에 있던 때와 같은 자리라 그때 쓴 메모가 그대로 보인다.  프로그램 폴더에는 쓰지 않는다.  실제 값이 들어 있으므로 밖으로 보내지 않는다.
"""
import json
import re
import threading
from datetime import datetime
from pathlib import Path

import mes_reader as M
from suite.core import user_dir, write_json


class Store:
    waiting = {}                        # 저장하지 못한 설정 · 목표 {path: (내용, 그때 파일 내용)}.  프로그램 전체가 함께 쓴다
    lock = threading.Lock()             # 읽기 스레드의 저장과 화면의 다시 저장이 겹치지 않게

    def __init__(self, root=None):
        self.root = Path(root) if root else user_dir() / "runtat"
        self.presets = self.root / "설정" / "열맞추기"
        self.recent = self.root / "설정" / "최근파일.json"
        self.targets = self.root / "데이터" / "최근_TAT_기준.json"
        self.notes = Notes(self.root / "데이터" / "메모.json")
        self.example_notes = Notes(self.root / "데이터" / "메모_예제.json")      # 가짜 LOT의 메모가 실제 메모와 섞이지 않게

    # 저장하지 못해도 파일은 열리고, 저장될 때까지 방금 연 파일의 것을 쓴다 (디스크에 남은 이전 파일의 목표로 판정하지 않게)
    def _keep(self, path, value):
        with self.lock:
            try:
                write_json(path, value)
            except OSError:
                self.waiting[path] = value, _read(path)
            else:
                self.waiting.pop(path, None)

    def _recall(self, path):
        """저장하지 못한 것이 있으면 그것.  그사이 다른 창에서 저장했으면 파일의 것이 더 새것이다."""
        now = _read(path)
        value, before = self.waiting.get(path, (now, now))
        return value if now == before else now

    def retry(self):
        """저장하지 못한 것을 다시 저장하고, 아직 남은 것을 [(이름, 오류)]로 돌려준다."""
        left = []
        with self.lock:
            for path, (value, before) in list(self.waiting.items()):
                if self.root not in path.parents:
                    continue
                try:
                    if _read(path) == before:           # 다른 창에서 새로 저장한 것은 덮지 않는다
                        write_json(path, value)
                except OSError as error:
                    left.append(({self.recent: "최근 파일", self.targets: "목표"}.get(path, f"열 맞추기 '{path.stem}'"), error))
                else:
                    del self.waiting[path]
        return left

    # 최근 파일
    def last_file(self):
        path = self._recall(self.recent).get("path")
        return Path(path) if isinstance(path, str) and path else None

    def remember_file(self, path):
        self._keep(self.recent, {"path": str(path)})

    # 열 맞추기
    def preset_files(self):
        """최근에 저장한 것부터.  아직 저장하지 못한 것이 맨 앞."""
        new = [p for p in reversed(list(self.waiting)) if p.parent == self.presets]
        return new + sorted((p for p in self.presets.glob("*.json") if p not in new), key=lambda p: (-p.stat().st_mtime_ns, p.name))

    def preset_path(self, name):
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")[:60]
        if not name:
            raise ValueError("열 맞추기 이름을 적어 주세요.")
        return self.presets / f"{name}.json"

    def save_preset(self, book, layout, name):
        path = self.preset_path(name)
        self._keep(path, M.preset_data(book, layout))
        return path

    def delete_preset(self, name):
        path = self.preset_path(name)
        path.unlink(missing_ok=True)
        with self.lock:
            self.waiting.pop(path, None)

    def find_layout(self, book):
        """제목이 맞는 저장된 열 맞추기(최근 것 먼저), 없으면 자동."""
        for path in self.preset_files():
            try:
                return M.load_preset(book, path, self._recall(path))
            except M.LayoutError:
                continue
        return M.find_layout(book)

    # 붙여넣은 표에는 TAT 시트가 없으므로, 마지막으로 연 파일의 기준을 쓴다
    def remember_targets(self, book, layout):
        """파일을 열 때마다 통째로 바꾼다.  시트가 없으면 빈 목록, 못 쓰는 값은 그대로 두어 붙여넣은 표에서도 똑같이 못 쓰게 한다."""
        s = book.sheet(layout.tat_sheet)
        rows = [[_plain(s.get(r, layout.tat_key)), _plain(s.get(r, layout.tat_value))] for r in range(1, s.max_row + 1)] if s else []
        self._keep(self.targets, {"schema": 2, "file": book.path.name, "at": f"{datetime.now():%Y-%m-%d %H:%M}", "rows": rows})

    def last_targets(self):
        """(줄 목록, '파일 이름, 읽은 때').  줄이 없어도 출처는 있을 수 있다.  연 파일이 없으면 ([], '')."""
        data = self._recall(self.targets)
        rows = data.get("rows")
        if data.get("schema") != 2 or not isinstance(rows, list) or not all(isinstance(r, list) and len(r) == 2 for r in rows):
            return [], ""
        return rows, f"{data.get('file', '')} · {data.get('at', '')}에 읽음"


def _plain(v):
    return v if v is None or isinstance(v, (int, float, str)) else M.show(v)


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class Notes:
    """LOT 메모.  LOT 번호 + 모델코드로 찾는다 (번호가 같은 다른 모델의 LOT에 붙지 않게)."""

    def __init__(self, path):
        self.path = Path(path)
        self.items = {}                                 # 파일에 저장된 메모
        self.drafts = {}                                # 아직 저장하지 못한 글 {key: lot · model · text · base}
        self.warning = ""
        self.reload()

    @staticmethod
    def key(lot, model):
        return f"{M.key(lot)}|{M.key(model)}"

    def reload(self):
        try:
            self._load()
        except OSError as error:
            self.warning = f"메모 파일을 읽지 못했어요 ({error.strerror})."

    def _load(self):
        """손상된 파일은 덮어쓰지 않고 이름을 바꿔 남긴다.  읽지 못하면 OSError."""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            self.items = {}
            return
        try:
            items = json.loads(raw.decode("utf-8"))["notes"]
            if not all(isinstance(v, dict) and isinstance(v.get("text"), str) for v in items.values()):
                raise ValueError
            self.items = items
            self.warning = ""
        except (ValueError, KeyError, TypeError, AttributeError):
            kept = self.path.with_name(f"메모_읽지못함_{datetime.now():%Y%m%d_%H%M%S_%f}.json")
            self.path.replace(kept)
            self.items = {}
            self.warning = f"메모 파일이 손상돼 {kept.name}(으)로 옮겨 두었어요."

    def get(self, lot, model):
        """저장 못 한 글이 있으면 그 글, 없으면 저장된 글."""
        k = self.key(lot, model)
        return (self.drafts.get(k) or self.items.get(k) or {}).get("text", "")

    def others(self, lot, model):
        """같은 번호 · 다른 모델의 메모 [(모델코드, 글)]."""
        mine = self.key(lot, model)
        return [(v.get("model", ""), v["text"]) for k, v in {**self.items, **self.drafts}.items()
                if k != mine and k.split("|")[0] == M.key(lot) and v["text"]]

    def unsaved(self, lot, model):
        return self.key(lot, model) in self.drafts

    def keep(self, lot, model, text):
        """쓴 글을 이 LOT의 초안으로 들고 있는다.  flush가 파일에 쓴 뒤에만 지운다."""
        k, text = self.key(lot, model), text.rstrip()
        base = self.drafts[k]["base"] if k in self.drafts else self.items.get(k, {}).get("text", "")      # 고치기 전에 본 글
        if text == base:
            self.drafts.pop(k, None)                    # 원래 글로 되돌림
        else:
            self.drafts[k] = {"lot": lot, "model": model, "text": text, "base": base}

    def flush(self):
        """초안을 모두 저장하고 저장한 key들을 돌려준다.  읽거나 쓸 수 없으면 OSError이고 초안은 그대로 남는다.
        파일을 다시 읽어 초안이 있는 LOT만 바꾼다.  그 LOT도 그사이 다른 창에서 바뀌었으면 두 글을 모두 남긴다."""
        if not self.drafts:
            return set()
        self._load()                                    # 읽지 못한 메모 파일을 덮어쓰지 않는다
        items = dict(self.items)
        for k, d in self.drafts.items():
            now, text = items.get(k, {}).get("text", ""), d["text"]
            if now != d["base"] and now not in text:
                text = f"{now}\n\n{text}".rstrip()
            if text:
                items[k] = {"lot": d["lot"], "model": d["model"], "text": text, "at": f"{datetime.now():%Y-%m-%d %H:%M}"}
            else:
                items.pop(k, None)
        write_json(self.path, {"schema": 1, "notes": items})
        saved, self.items, self.drafts = set(self.drafts), items, {}
        return saved

    def set(self, lot, model, text):
        self.keep(lot, model, text)
        self.flush()
