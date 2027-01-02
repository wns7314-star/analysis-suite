"""현미경 정상·불량 비교의 작업 상태·저장 (작업방 #404).  모두 이 PC의 분석 건 폴더 안에만 쓴다.

results/pattern_compare/.작업/작업.json    사진 목록·뺄 곳·결과·판정 (다시 열면 그대로)
results/pattern_compare/.작업/<sha>.png …   정상 모습과 비교한 곳 (화면용)
results/pattern_compare/<날짜>/             [결과 저장]: 후보목록.xlsx, 표시한 사진, 숫자요약.txt
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parents[1]), str(HERE.parent / 'metrology')):
    if _p not in sys.path:
        sys.path.append(_p)
from detect import LEVELS, STRONG, Reference, compare, repeated  # noqa: E402
from align import FAIL, OK, from_points  # noqa: E402
from measure_io import FORMATS, load_raster  # noqa: E402
from suite.core import write_json  # noqa: E402
from suite.safe_output import check_output  # noqa: E402

TOOL = 'pattern_compare'
SCHEMA = 1
VERDICTS = {'': '미검토', 'yes': '맞음', 'no': '아님', 'hold': '보류'}
NORMAL, DEFECT = '정상', '불량'


def read(path):
    """(RGB 배열, SHA-256).  읽는 동안 바뀐 파일은 measure_io가 거절한다."""
    raster, digest, _pages = load_raster(Path(path))
    return np.asarray(raster), digest


def digest_of(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


class Work:
    """한 분석 건의 비교 작업.  화면(Tk)과 무관하다."""

    def __init__(self, project):
        self.project = project
        self.folder = project.output_dir(TOOL) / '.작업'
        self.normals = []        # 경로 (첫 장이 기준)
        self.defects = []
        self.exclude = []        # 기준 사진 px
        self.level = '넓게 찾기'
        self.photos = {}         # 키(종류|경로) → 결과
        self.normal_notes = {}   # 경로 → 기준에 넣지 못한 이유
        self.steps = []          # 반복 칸 (기준 사진 px)
        self.members = {}        # 기준에 든 정상 경로 → 첫 정상으로의 변환
        self._ref = None         # (무엇으로 만들었는지, Reference)
        self.load()

    # ---------------------------------------------------------------- 보관
    @property
    def file(self):
        return self.folder / '작업.json'

    def load(self):
        try:
            data = json.loads(self.file.read_text('utf-8'))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict) or data.get('schema') != SCHEMA:
            return
        self.normals = [Path(p) for p in data['normals']]
        self.defects = [Path(p) for p in data['defects']]
        self.exclude = [tuple(b) for b in data['exclude']]
        self.level = data['level'] if data['level'] in LEVELS else self.level
        self.photos = data['photos']
        self.normal_notes = data['normal_notes']
        self.steps = [np.array(v, float) for v in data['steps']]
        self.members = data['members']

    def save(self):
        write_json(self.file, dict(schema=SCHEMA, normals=[str(p) for p in self.normals], defects=[str(p) for p in self.defects],
                                   exclude=[list(b) for b in self.exclude], level=self.level, photos=self.photos,
                                   normal_notes=self.normal_notes, steps=[list(map(float, v)) for v in self.steps],
                                   members=self.members))

    @staticmethod
    def key(kind, path):
        return f'{kind}|{os.path.normcase(str(path))}'

    def photo(self, kind, path):
        return self.photos.get(self.key(kind, path))

    def add(self, kind, paths):
        mine, other = (self.normals, self.defects) if kind == NORMAL else (self.defects, self.normals)
        have = {os.path.normcase(str(p)) for p in mine + other}
        fresh = []
        for p in map(Path, paths):
            k = os.path.normcase(str(p))
            if p.suffix.lower() in FORMATS and k not in have:
                have.add(k)
                fresh.append(p)
        mine.extend(fresh)
        if fresh and kind == NORMAL:
            self.outdate()
        return len(fresh)

    def remove(self, kind, path):
        (self.normals if kind == NORMAL else self.defects).remove(path)
        self.photos.pop(self.key(kind, path), None)
        if kind == NORMAL:
            self.normal_notes.pop(str(path), None)
            self.outdate()

    def make_base(self, path):
        """이 정상 사진을 기준(첫 장)으로.  뺄 곳은 기준 사진에서 정한 것이므로 비운다."""
        self.normals.remove(path)
        self.normals.insert(0, path)
        self.exclude = []
        self.outdate()

    def outdate(self):
        """기준이 바뀌었다: 이전 결과를 지금 기준의 결과처럼 보이지 않는다.  판정은 다음 비교에서 같은 자리에 이어 준다."""
        for r in self.photos.values():
            r['stale'] = True

    # ---------------------------------------------------------------- 비교
    def run(self, only=None, stop=None, progress=lambda *_: None, base=None, done=None):
        """정상끼리 먼저(오표시 확인), 그다음 불량.  only: 다시 볼 키들.  한 장을 못 읽어도 나머지는 계속한다.
        일꾼 스레드에서 부를 때는 base·done을 주어 결과를 창 스레드에서 set_base·take로 넣는다: 여기서는 상태를 바꾸지 않는다."""
        base, done = base or self.set_base, done or self.take
        normals, defects, exclude = list(self.normals), list(self.defects), list(self.exclude)
        if not normals:
            raise ValueError('정상 사진을 한 장 이상 넣어 주세요.')
        if not defects and len(normals) < 2:
            raise ValueError('불량 사진을 한 장 이상 넣어 주세요.')
        images, digests, good, notes = [], [], [], {}
        for p in normals:
            try:
                a, d = read(p)
            except (OSError, ValueError) as e:
                if p == normals[0]:
                    raise ValueError(f'기준 정상 사진을 읽지 못했습니다: {p.name}\n{e}') from e
                notes[str(p)] = f'읽지 못함: {e}'
                continue
            images.append(a)
            digests.append(d)
            good.append(p)
        made_of = (tuple(digests), tuple(exclude))
        if self._ref and self._ref[0] == made_of:
            ref = self._ref[1]
        else:
            progress(f'정상 {len(good)}장으로 기준을 만드는 중', 0, 1)
            ref = Reference(images, exclude, stop)
            self._ref = made_of, ref
        for i, p in enumerate(good):
            if i not in ref.members:
                notes[str(p)] = ' / '.join(ref.alignments[i].reasons) or '위치를 맞추지 못함'
        base(notes, [v.copy() for v in ref.steps], {str(good[i]): m.tolist() for i, m in ref.members.items()})
        jobs = [(NORMAL, p) for i, p in enumerate(good) if i in ref.members and (len(ref.members) > 1 or ref.steps)]
        jobs += [(DEFECT, p) for p in defects]
        if only is not None:
            jobs = [j for j in jobs if self.key(*j) in only]
        for n, (kind, p) in enumerate(jobs):
            progress(f'{kind} {p.name}', n, len(jobs))
            before = self.photo(kind, p)
            try:
                points = None
                if kind == NORMAL:
                    i = good.index(p)
                    image, digest, result = images[i], digests[i], compare(ref, images[i], skip=i, stop=stop)
                else:
                    image, digest = read(p)
                    if before and before['digest'] == digest and before['base_digest'] == digests[0]:
                        points = before['points']
                    result = compare(ref, image, points, stop=stop)
                out = self.record(result, image, digest, points)
            except (OSError, ValueError) as e:
                out = dict(digest='', size=None, status=FAIL, reasons=[f'사진을 읽지 못했습니다: {e}'], candidates=[], share=0.0,
                           samples=0, matrix=None, points=None, missed=[])
            done(self.key(kind, p), dict(out, base_digest=digests[0]))
        progress('끝', len(jobs), len(jobs))

    def record(self, r, image, digest, points):
        a = r.alignment
        if r.reference is not None:
            self.folder.mkdir(parents=True, exist_ok=True)
            Image.fromarray(r.reference).save(self.folder / f'{digest[:24]}_정상.png', compress_level=1)
            Image.fromarray(r.compared.astype(np.uint8) * 255).save(self.folder / f'{digest[:24]}_비교.png', compress_level=1)
        return dict(digest=digest, size=[image.shape[1], image.shape[0]], status=a.status, reasons=list(a.reasons),
                    matrix=None if a.matrix is None else np.asarray(a.matrix).tolist(), manual=bool(a.manual), angle=a.angle,
                    layer_gap=a.layer_gap, share=r.share, samples=r.samples, points=points, missed=[],
                    candidates=[dict(box=list(c.box), area=c.area, score=round(c.score, 2), change=round(c.change, 1), kind=c.kind,
                                     look=c.look, phase=c.phase, verdict='') for c in r.candidates])

    def set_base(self, notes, steps, members):
        self.normal_notes, self.steps, self.members = notes, steps, members
        self.save()

    def take(self, key, out):
        """한 장의 결과를 넣는다.  같은 사진이면 겹치는 자리의 판정과 놓친 곳 표시를 이어 준다."""
        before = self.photos.get(key)
        if before and before['digest'] and before['digest'] == out['digest']:
            out['missed'] = before['missed']
            for c in out['candidates']:
                x0, y0, x1, y1 = c['box']
                c['verdict'] = next((o['verdict'] for o in before['candidates'] if o['verdict']
                                     and max(x0, o['box'][0]) < min(x1, o['box'][2])
                                     and max(y0, o['box'][1]) < min(y1, o['box'][3])), '')
        self.photos[key] = out
        self.save()

    def set_points(self, path, points_base, points_b):
        """자동으로 못 맞춘 불량 사진에서 사용자가 찍은 같은 자리.  다음 run(only)에서 쓴다."""
        from_points(points_base, points_b)       # 너무 가깝거나 모자라면 여기서 알린다
        self.photos[self.key(DEFECT, path)]['points'] = [[list(map(float, p)) for p in ps] for ps in (points_base, points_b)]

    def pictures(self, kind, path):
        """(사진, 정상 모습 또는 None, 비교한 곳 또는 None).  비교한 뒤 원본이 바뀌었으면 거절한다."""
        image, digest = read(path)
        r = self.photo(kind, path)
        if r is None or not r['digest']:
            return image, None, None
        if digest != r['digest']:
            raise ValueError(f'{Path(path).name}: 비교한 뒤 원본 사진이 바뀌었습니다. 다시 비교해 주세요.')
        out = []
        for name in ('정상', '비교'):
            file = self.folder / f'{digest[:24]}_{name}.png'
            out.append(np.asarray(Image.open(file)) if file.is_file() else None)
        return image, out[0], None if out[1] is None else out[1] > 0

    # ---------------------------------------------------------------- 보기
    def shown(self, r, level=None):
        """지금 찾는 정도에서 보이는 후보의 순번.  이미 판정한 것은 정도를 바꿔도 숨기지 않는다."""
        least = LEVELS[level or self.level]
        return [i for i, c in enumerate(r['candidates']) if c['score'] >= least or c['verdict']]

    def same_places(self):
        """{(키, 후보 순번): 반복 칸 안 같은 자리에 지금 보이는 후보가 있는 불량 사진 수}"""
        groups, index = {}, {}
        for p in self.defects:
            r = self.photo(DEFECT, p)
            if r and not r.get('stale') and r['status'] == OK:
                key = self.key(DEFECT, p)
                index[key] = self.shown(r)[:300]
                groups[key] = [r['candidates'][i]['phase'] for i in index[key]]
        return {(k, index[k][n]): v for (k, n), v in repeated(self.steps, groups).items()}

    def real_normal(self, path, r, around, size):
        """정상 원본 한 장을 이 사진 위에 놓은 모습 (밝기는 그대로).  around: 꼭 보여야 할 B의 자리."""
        import cv2
        image, _digest = read(path)
        back = np.linalg.inv(np.array(self.members[str(path)])[:3])
        m = np.array(r['matrix'])
        h, w = image.shape[:2]
        one, two = (list(self.steps) + [np.zeros(2)] * 2)[:2]
        best = None
        for i in range(-12, 13) if len(self.steps) else (0,):
            for j in range(-12, 13) if len(self.steps) == 2 else (0,):
                shift = np.eye(3)
                shift[:2, 2] = i * one + j * two
                t = back @ shift @ m
                x, y = (t @ [*around, 1])[:2]
                inside = min(x, y, w - 1 - x, h - 1 - y)        # 가장자리에서 먼 자리일수록 둘레까지 보인다
                worth = min(inside, 150) - .01 * math.hypot(*shift[:2, 2])
                if best is None or worth > best[0]:
                    best = worth, t
        return cv2.warpAffine(image, best[1][:2], tuple(size), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)

    def counts(self):
        """파일 이름·경로·사진이 들어 있지 않은 숫자만."""
        now = [self.photo(DEFECT, p) for p in self.defects]
        done = [r for r in now if r and not r.get('stale')]
        # 위치를 믿을 수 없는 사진의 후보는 따로 센다: 층이 밀린 사진 한 장이 수백 곳이라 합계를 덮는다
        every = [(r, r['candidates'][i]) for r in done for i in self.shown(r)]
        cs = [c for r, c in every if r['status'] == OK or r.get('manual') or c['verdict']]
        normals = [r for r in (self.photo(NORMAL, p) for p in self.normals) if r and not r.get('stale')]
        return dict(normal=len(self.normals), normal_out=len(self.normal_notes),
                    normal_checked=len(normals), normal_marks=sum(len(self.shown(r)) for r in normals),
                    defect=len(self.defects), waiting=len(now) - len(done),
                    ok=sum(r['status'] == OK for r in done), check=sum(r['status'] not in (OK, FAIL) for r in done),
                    fail=sum(r['status'] == FAIL for r in done), manual=sum(bool(r.get('manual')) for r in done),
                    partly=sum(r['status'] != FAIL and r['share'] < .98 for r in done),
                    marks=len(cs), strong=sum(c['kind'] == STRONG for c in cs),
                    held=len(every) - len(cs), hidden=sum(len(r['candidates']) for r in done) - len(every),
                    **{k or 'open': sum(c['verdict'] == k for c in cs) for k in VERDICTS},
                    missed=sum(len(r['missed']) for r in done))

    def summary(self):
        n = self.counts()
        return '\n'.join([
            f'현미경 비교 숫자 요약 (찾는 정도: {self.level})',
            f"정상 {n['normal']}장 (기준에서 빠짐 {n['normal_out']}) · 정상끼리 비교한 {n['normal_checked']}장에서 표시 {n['normal_marks']}곳",
            f"불량 {n['defect']}장: 위치 맞음 {n['ok']} (직접 맞춤 포함 {n['manual']}) · 위치 확인 필요 {n['check']} · 비교 못 함 {n['fail']}"
            f" · 아직 비교 안 함 {n['waiting']}",
            f"일부만 비교한 사진 {n['partly']}장",
            f"다른 점 후보 {n['marks']}곳 (뚜렷한 차이 {n['strong']}) · 위치 확인 필요 사진의 후보 {n['held']}곳(따로 셈) · 약해서 숨긴 후보 {n['hidden']}곳",
            f"판정: 맞음 {n['yes']} · 아님 {n['no']} · 보류 {n['hold']} · 미검토 {n['open']}",
            f"프로그램이 놓친 곳(직접 표시) {n['missed']}곳",
        ])

    # ---------------------------------------------------------------- 결과 저장
    def export(self):
        """새 폴더에 후보목록.xlsx, 표시한 사진, 숫자요약.txt.  원본에는 쓰지 않는다."""
        ready = [(p, self.photo(DEFECT, p)) for p in self.defects]
        if not any(r and not r.get('stale') for _p, r in ready):
            raise ValueError('먼저 비교해 주세요.')
        root = self.project.output_dir(TOOL)
        target = check_output(root / datetime.now().strftime('%Y%m%d_%H%M%S'), self.normals + self.defects, self.project)
        if target.exists():
            target = target.with_name(target.name + '_' + uuid.uuid4().hex[:4])
        temp = root / ('.' + uuid.uuid4().hex)
        temp.mkdir()
        try:
            self._workbook(temp, ready)
            (temp / '숫자요약.txt').write_text(self.summary() + '\n', 'utf-8')
            temp.rename(target)
        finally:
            if temp.exists():
                shutil.rmtree(temp)
        return target

    def _workbook(self, folder, ready):
        import io

        import xlsxwriter
        same = self.same_places()
        with xlsxwriter.Workbook(str(folder / '후보목록.xlsx'), {'strings_to_formulas': False, 'strings_to_urls': False}) as book:
            head = book.add_format(dict(bold=True, bg_color='#f3f2e2', border=1, align='center', valign='vcenter'))
            cell = book.add_format(dict(border=1, valign='vcenter', text_wrap=True))
            s = book.add_worksheet('사진별')
            s.write_row(0, 0, ['번호', '불량 사진', '위치', '이유', '비교한 면적(%)', '후보', '맞음', '아님', '보류', '미검토', '놓친 곳'], head)
            s.set_column(1, 1, 34)
            s.set_column(3, 3, 60)
            c_ = book.add_worksheet('다른 점 후보')
            names = ['사진 번호', '불량 사진', '후보', '구분', '보이는 차이', '점수', '가운데 x(px)', 'y(px)', '폭(px)', '높이(px)',
                     '같은 자리 장수', '판정', '정상', '불량']
            c_.write_row(0, 0, names, head)
            c_.set_column(1, 1, 30)
            c_.set_column(4, 4, 14)
            c_.set_column(12, 13, 21)
            row = 1
            for n, (p, r) in enumerate(ready, 1):
                if r is None or r.get('stale'):
                    s.write_row(n, 0, [n, p.name, '비교 안 함', '', '', '', '', '', '', '', ''], cell)
                    continue
                show = self.shown(r)
                cs = [r['candidates'][i] for i in show]
                s.write_row(n, 0, [n, p.name, r['status'] + (' (직접 맞춤)' if r.get('manual') else ''), ' / '.join(r['reasons']),
                                   round(r['share'] * 100, 1), len(cs) if r['status'] != FAIL else '비교 못 함',
                                   *(sum(c['verdict'] == v for c in cs) for v in ('yes', 'no', 'hold', '')), len(r['missed'])], cell)
                if r['status'] == FAIL:
                    continue
                image, look, seen = self.pictures(DEFECT, p)
                marked(image, r, show, seen).save(folder / f'{n:03d}_{p.stem[:60]}_표시.png')
                for number, i in enumerate(show, 1):
                    c = r['candidates'][i]
                    x0, y0, x1, y1 = c['box']
                    c_.write_row(row, 0, [n, p.name, number, c['kind'], c['look'], c['score'], (x0 + x1 - 1) / 2, (y0 + y1 - 1) / 2,
                                          x1 - x0, y1 - y0, same.get((self.key(DEFECT, p), i), ''), VERDICTS[c['verdict']]], cell)
                    if number <= 60:             # 그림은 사진마다 60곳까지: 층이 밀린 사진은 수백 곳이라 파일이 너무 커진다
                        c_.set_row(row, 112)
                        for col, source in ((12, look), (13, image)):
                            if source is None:
                                continue
                            f = io.BytesIO()
                            crop(source, c['box']).save(f, 'PNG')
                            c_.insert_image(row, col, 'crop.png', dict(image_data=f, x_offset=3, y_offset=3, object_position=1))
                    row += 1
            s.freeze_panes(1, 0)
            c_.freeze_panes(1, 0)
            t = book.add_worksheet('읽는 법')
            t.set_column(0, 0, 100)
            for n, line in enumerate((
                    '불량 판정이 아니라 정상과 다르게 보이는 곳의 후보입니다. 후보가 없다는 것이 정상이라는 뜻은 아닙니다.',
                    '위치가 ‘확인 필요’인 사진의 후보는 위치가 틀려서 나온 것일 수 있습니다. ‘비교 못 함’ 사진은 비교하지 않았습니다.',
                    '비교한 면적이 100%가 아니면 나머지는 정상 사진으로 덮이지 않아 보지 못한 곳입니다 (표시한 사진의 보라색).',
                    '그림은 사진마다 점수가 높은 60곳까지 넣었습니다. 목록에는 모두 있습니다.', *self.summary().splitlines())):
                t.write(n, 0, line)


def crop(image, box, size=140):
    """후보 둘레를 같은 크기로."""
    x0, y0, x1, y1 = box
    half = max(x1 - x0, y1 - y0, 40) * .8
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return Image.fromarray(image).crop(tuple(round(v) for v in (cx - half, cy - half, cx + half, cy + half))).resize(
        (size, size), Image.Resampling.BICUBIC)


STRONG_COLOR, WEAK_COLOR, MISSED_COLOR, BLIND = '#ff3b30', '#ffb000', '#00b7ff', (150, 60, 200)


def blind(image, seen):
    """비교하지 못한 곳을 보라색으로."""
    if seen is None or seen.all():
        return image
    out = image.copy()
    out[~seen] = (out[~seen] * .55 + np.array(BLIND) * .45).astype(np.uint8)
    return out


def marked(image, r, show, seen):
    im = Image.fromarray(blind(image, seen)).convert('RGB')
    draw = ImageDraw.Draw(im)
    pen = max(2, round(min(im.size) / 400))
    for number, i in enumerate(show, 1):
        c = r['candidates'][i]
        x0, y0, x1, y1 = c['box']
        color = STRONG_COLOR if c['kind'] == STRONG else WEAK_COLOR
        draw.rectangle((x0 - 2 * pen, y0 - 2 * pen, x1 + 2 * pen, y1 + 2 * pen), outline=color, width=pen)
        draw.text((x0 - 2 * pen, max(0, y0 - 2 * pen - 9 * pen)), str(number), fill=color, font_size=8 * pen)
    for x, y in r['missed']:
        draw.ellipse((x - 8 * pen, y - 8 * pen, x + 8 * pen, y + 8 * pen), outline=MISSED_COLOR, width=pen)
    return im
