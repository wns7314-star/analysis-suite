"""현미경 비교 화면의 작업 내용 (작업방 #404): 고른 사진, 위치 맞춤 결과, 찍은 기준점, 저장과 다시 열기.

화면과 떨어져 있어 화면 없이 검사할 수 있다.  사진은 이 PC 안에서 읽기만 하고, 결과는 사진 폴더 밖의 빈 폴더에만 쓴다.
'맞음'은 위치가 맞았다는 뜻일 뿐, 차이가 없다는 뜻이 아니다.  '확인 필요'·'비교 못 함'의 겹친 그림은 확인용 후보다 (Dot #403).
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
for extra in (HERE, HERE.parent / 'metrology'):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
from align import CHECK, FAIL, OK, Alignment, align, from_points  # noqa: E402

KINDS = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff'}
HEADER = ['종류', '파일', '결과', '이유', '기준점', '회전(도)', '배율', '부분끼리 차이(px)', '층끼리 차이(px)',
          '비교 가능 면적(%)', '어긋난 칸(%)', '선명도(정상=1)']
RECORD = '위치맞춤.json'
SCHEMA = 2                          # 2: 결과마다 계산에 쓴 사진 버전·정보 띠(basis)를 함께 남긴다.  1: 남기지 않던 이전 시험판
OLD_NOTE = '이전 시험판 기록이므로 다시 맞춰 주세요.'


def read(path):
    """사진과 그 SHA-256.  원본은 읽기만 한다."""
    from measure_io import load_raster
    image, digest, _pages = load_raster(Path(path))
    return image, digest


def digest_of(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def digest_now(path):
    """지금 파일의 SHA-256.  없거나 읽을 수 없으면 ''."""
    try:
        return digest_of(path)
    except OSError:
        return ''


def band(size, percent):
    """사진 아래쪽 정보 띠(배율·스케일바 글자)를 비교에서 뺄 상자.  percent=0이면 빼지 않는다."""
    if not percent:
        return ()
    w, h = size
    return ((0, h * (1 - percent / 100), w, h),)


def covered(a, b, matrix):
    """불량 사진 가운데 정상 사진과 겹치는 곳 (255).  겹치지 않는 곳은 비교하지 못한 곳이다."""
    m = np.asarray(matrix, float)
    return Image.new('L', a.size, 255).transform(b.size, Image.Transform.AFFINE, tuple(m[:2].ravel()),
                                                 Image.Resampling.NEAREST)


def overlay(a, b, matrix):
    """B의 격자 위에 정상(빨강)과 불량(청록): 잘 맞은 곳은 회색, 어긋난 곳은 색이 보인다.
    정상과 겹치지 않는 곳은 색(차이)으로 보이지 않게 어둡게 둔다: 차이가 아니라 비교하지 못한 곳이다 (Dot #401)."""
    top = b.convert('L')
    colored = Image.merge('RGB', (normal_on(a, b, matrix), top, top))
    dim = Image.merge('RGB', [top.point(lambda v: 30 + v * .25)] * 3)
    return Image.composite(colored, dim, covered(a, b, matrix))


def normal_on(a, b, matrix):
    """정상 사진을 불량 사진의 자리로 옮긴 회색 그림 (정상과 겹치지 않는 곳은 검정)."""
    m = np.asarray(matrix, float)
    return a.convert('L').transform(b.size, Image.Transform.AFFINE, tuple(m[:2].ravel()), Image.Resampling.BILINEAR)


@dataclass(eq=False)
class Photo:
    path: Path
    kind: str                       # '정상' / '불량'
    digest: str | None = None       # 쓰고 있는 사진 버전의 SHA-256.  None: 아직 읽지 않음, '': 읽을 수 없었음
    result: Alignment | None = None
    basis: tuple | None = None      # 이 결과를 계산한 (기준 SHA-256, 이 사진 SHA-256, 정보 띠 %).  결과와 함께만 바뀐다
    points: tuple | None = None     # (정상 점들, 불량 점들): 사용자가 찍은 같은 자리
    note: str = ''                  # 사진을 읽지 못했거나 저장 뒤 바뀐 경우


@dataclass(frozen=True)
class Outcome:
    """한 장을 맞춘 결과와, 실제로 읽어 계산에 쓴 사진·설정."""
    photo: Photo
    result: Alignment
    points: tuple | None
    basis: tuple
    expected: tuple                 # 작업을 시작할 때 알고 있던 (기준, 이 사진) SHA-256
    images: tuple                   # (기준 사진, 이 사진).  읽지 못했으면 None


@dataclass(frozen=True)
class Job:
    """작업을 시작할 때의 사진 목록과 정보 띠.  화면의 작업 내용을 읽거나 바꾸지 않으므로 따로 돌려도 된다."""
    base: Photo
    band_percent: int
    todo: tuple                     # ((사진, 찍은 점, 시작할 때의 SHA-256 둘), …)

    def run(self):
        a, a_digest, a_error = self._read(self.base)
        for photo, points, expected in self.todo:
            b, b_digest, b_error = self._read(photo)
            pts = None if points is None else (np.asarray(points[0], float), np.asarray(points[1], float))
            try:
                if a_error or b_error:
                    raise ValueError(a_error or b_error)
                result = align(a, b, band(a.size, self.band_percent), band(b.size, self.band_percent), points=pts)
            except (OSError, ValueError) as e:                                 # 한 장이 안 열려도 나머지는 계속한다
                result, pts = Alignment(FAIL, [f'사진을 읽지 못했습니다: {e}']), None
            yield Outcome(photo, result, pts, (a_digest, b_digest, self.band_percent), expected, (a, b))

    @staticmethod
    def _read(photo):
        try:
            return (*read(photo.path), '')
        except (OSError, ValueError) as e:
            return None, digest_now(photo.path), f'{photo.path.name}: {e}'


def from_points_check(points):
    """찍은 점이 쓸 만한지 먼저 본다 (너무 가깝거나 개수가 다르면 ValueError)."""
    from_points(*points)


def verdict(photo):
    """목록 아래에 보여 줄 한 줄: 결과와 그 뜻."""
    if photo.note:
        return photo.note
    r = photo.result
    if r is None:
        return '아직 맞추지 않았습니다.'
    how = '찍은 기준점으로' if r.manual else '자동으로'
    why = (' — ' + ' / '.join(r.reasons)) if r.reasons else ''
    if r.status == OK:
        return f'맞음 ({how} 위치를 맞췄습니다. 위치가 맞았다는 뜻이며 차이가 없다는 뜻은 아닙니다.){why}'
    if r.status == CHECK:
        return f'확인 필요: 겹친 그림은 확인용 후보입니다. 어긋나 보이면 [기준점 찍기]로 같은 자리를 찍어 주세요.{why}'
    return f'비교 못 함: 이 사진은 정상 사진과 맞출 수 없었습니다.{why}'


class Session:
    """기준 정상 사진 한 장과, 거기에 맞출 사진들 (나머지 정상 = 정상끼리 확인, 불량)."""

    def __init__(self):
        self.base: Photo | None = None
        self.items: list[Photo] = []
        self.band_percent = 0
        self.changed: list[Path] = []     # 다시 열 때 저장 뒤 바뀐 사진
        self.old_record = False           # 이전 시험판 기록에서 사진 목록과 정보 띠만 가져왔다
        self._images = {}

    # 사진 고르기 ---------------------------------------------------------
    def add(self, paths, kind):
        """사진을 더한다.  처음 고른 정상 사진이 기준이 된다.  이미 있는 사진은 다시 넣지 않는다."""
        known = {p.path for p in self.photos()}
        added = []
        for path in map(Path, paths):
            path = path.resolve()
            if path in known or path.suffix.lower() not in KINDS:
                continue
            known.add(path)
            photo = Photo(path, kind)
            if kind == '정상' and self.base is None:
                self.base = photo
            else:
                self.items.append(photo)
            added.append(photo)
        self.items.sort(key=lambda p: p.kind != '정상')                            # 정상끼리 확인을 먼저 보여 준다
        return added

    def photos(self):
        return ([self.base] if self.base else []) + self.items

    def image(self, photo):
        """사진을 읽는다 (한 번 읽은 것은 기억).  알던 버전과 다른 사진이 읽히면 옛 맞춤부터 버린다."""
        if photo.path not in self._images:
            image, digest = read(photo.path)
            self._seen(photo, digest)
            self._images[photo.path] = image
            photo.digest = digest
        return self._images[photo.path]

    # 사진 버전 -----------------------------------------------------------
    def _forget(self, photo, note):
        photo.result = photo.basis = photo.points = None
        photo.note = note

    def _seen(self, photo, digest):
        """photo의 파일이 지금 digest다.  알던 버전과 다르면 그 사진의 결과·점·기억한 그림을 버린다 (기준이면 모든 맞춤).
        옛 결과에 새 SHA-256을 붙이는 일은 없다: 새 버전은 다시 맞춰야만 결과가 생긴다 (Dot #412)."""
        if photo.digest is None or digest == photo.digest:
            return False
        self._images.pop(photo.path, None)
        photo.digest = None
        if photo is self.base:
            for item in self.items:
                self._forget(item, '기준 정상 사진이 바뀜(또는 없어짐): 다시 맞춰 주세요.')
        else:
            self._forget(photo, '사진이 맞춘 뒤 바뀜(또는 없어짐): 다시 맞춰 주세요.')
        return True

    def recheck(self, photos=None):
        """기준과 photos(없으면 전부)를 실제 파일과 대조해, 바뀌었거나 없어진 사진의 결과를 버리고 그 사진들을 돌려준다."""
        photos = self.items if photos is None else photos
        return [p for p in ([self.base] if self.base else []) + list(photos)
                if p.digest is not None and self._seen(p, digest_now(p.path))]

    def set_band(self, percent):
        """정보 띠를 바꾸면 비교할 곳이 달라지므로 맞춘 결과를 지운다.  바뀌었으면 True."""
        if percent == self.band_percent:
            return False
        self.band_percent = percent
        for photo in self.items:
            self._forget(photo, '정보 띠를 바꿈: 다시 맞춰 주세요.' if photo.result else photo.note)
        return True

    # 위치 맞춤 -----------------------------------------------------------
    def begin(self, photo=None, points=None):
        """맞출 사진과 설정을 지금 상태로 고정한다.  photo가 없으면 결과가 없는 사진 전부 (바뀌었다고 알린 사진도 다시 맞춘다)."""
        if self.base is None:
            raise ValueError('정상 사진을 먼저 골라 주세요.')
        todo = self.items if photo is None else [photo]
        if points is None:                                                     # 점은 찍을 때 보던 버전에만 쓴다: commit이 대조한다
            self.recheck(todo)
        return Job(self.base, self.band_percent, tuple(
            (p, points, (self.base.digest, p.digest)) for p in todo if photo is not None or p.result is None))

    def commit(self, done):
        """계산에 쓴 사진·설정이 지금도 그대로일 때만 결과로 남긴다.  아니면 결과 없이 다시 맞추라고 알린다."""
        photo, now = done.photo, (digest_now(self.base.path), digest_now(done.photo.path))
        self._seen(self.base, now[0])
        self._seen(photo, now[1])
        known = all(e is None or e == used for e, used in zip(done.expected, done.basis))
        if (*now, self.band_percent) != done.basis or not known:
            self._forget(photo, '맞추는 동안 사진이나 정보 띠가 바뀜: 다시 맞춰 주세요.')
            return None
        for p, digest, image in zip((self.base, photo), now, done.images):
            p.digest = digest
            if image is not None:
                self._images[p.path] = image
        photo.result, photo.basis, photo.note = done.result, done.basis, ''
        photo.points = done.points
        return photo.result

    def align_one(self, photo, points=None):
        """photo를 기준 정상 사진에 맞춘다.  points=(정상 점들, 불량 점들)이면 찍은 자리로 맞춘다."""
        return [self.commit(done) for done in self.begin(photo, points).run()][0]

    def align_all(self):
        for done in self.begin().run():
            self.commit(done)

    # 저장과 다시 열기 ----------------------------------------------------
    def save(self, out):
        """사진 폴더 밖의 빈 폴더에 위치맞춤.csv, 위치맞춤.json, 겹친 그림을 남긴다.  원본은 건드리지 않는다."""
        if self.base is None or not self.items:
            raise ValueError('정상 사진과 맞춘 사진이 있어야 저장할 수 있습니다.')
        out = Path(out).resolve()
        for photo in self.photos():
            folder = photo.path.parent
            if out == folder or folder in out.parents:
                raise ValueError('결과 폴더는 사진 폴더 밖으로 정해 주세요.')
        if out.exists() and any(out.iterdir()):
            raise ValueError('결과 폴더가 비어 있지 않습니다. 새 폴더를 정해 주세요.')
        before = [(p, p.result) for p in self.items]
        self._stop_if(self.recheck())
        base = self.image(self.base)
        for photo in self.items:
            if photo.result is not None and photo.result.matrix is not None:
                self.image(photo)                                              # 다시 연 뒤 안 본 사진: 여기서 읽으며 한 번 더 대조한다
            elif photo.digest is None:
                photo.digest = digest_now(photo.path)
        stale = [p for p, r in before if p.result is not r or r is not None
                 and p.basis != (self.base.digest, p.digest, self.band_percent)]
        self._stop_if(stale)
        out.mkdir(parents=True, exist_ok=True)

        def n(v, form, times=1):
            return '' if v is None else format(v * times, form)
        rows, items = [], []
        for number, photo in enumerate(self.items, 1):
            r = photo.result
            if r is None:
                rows.append([photo.kind, photo.path.name, '', photo.note or '맞추지 않음'] + [''] * 8)
            else:
                rows.append([photo.kind, photo.path.name, r.status, ' / '.join(r.reasons), '찍음' if r.manual else '',
                             n(r.angle, '.2f'), n(r.scale, '.4f'), n(r.error_px, '.2f'), n(r.layer_gap, '.2f'),
                             n(r.coverage, '.0f', 100), n(r.bad_share, '.0f', 100), n(r.sharpness, '.2f')])
                if r.matrix is not None:
                    overlay(base, self.image(photo), r.matrix).save(out / f'{number:03d}_{photo.kind}_{photo.path.stem}.png')
            items.append(self._record(photo))
        with (out / '위치맞춤.csv').open('w', encoding='utf-8-sig', newline='') as f:
            csv.writer(f).writerows([HEADER, *rows])
        record = {'schema': SCHEMA, 'tool': 'pattern_compare', 'band_percent': self.band_percent,
                  'base': {'path': str(self.base.path), 'sha256': self.base.digest}, 'items': items}
        path = out / RECORD
        temp = out / f'.{RECORD}.tmp'
        temp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding='utf-8')
        temp.replace(path)
        return path

    @staticmethod
    def _stop_if(changed):
        if changed:
            raise ValueError('맞춘 뒤 바뀌었거나 없어진 사진이 있어 저장하지 않았습니다. 다시 맞춘 뒤 저장해 주세요.\n'
                             + '\n'.join(p.path.name for p in changed))

    def _record(self, photo):
        r = photo.result
        item = {'kind': photo.kind, 'path': str(photo.path), 'sha256': photo.digest or '', 'note': photo.note,
                'points': None if photo.points is None else [np.asarray(p).tolist() for p in photo.points]}
        if r is not None:
            base_digest, digest, percent = photo.basis
            item['basis'] = {'base_sha256': base_digest, 'sha256': digest, 'band_percent': percent}
            item['result'] = {'status': r.status, 'reasons': list(r.reasons), 'manual': r.manual,
                              'matrix': None if r.matrix is None else np.asarray(r.matrix).tolist(),
                              'angle': r.angle, 'scale': r.scale, 'error_px': r.error_px, 'coverage': r.coverage,
                              'bad_share': r.bad_share, 'typical_gap': r.typical_gap, 'sharpness': r.sharpness,
                              'layer_gap': r.layer_gap}
        return item

    @classmethod
    def reopen(cls, path):
        """저장한 위치맞춤.json을 연다.  사진이 저장 뒤 바뀌었거나 없어졌으면 옛 맞춤을 쓰지 않고 이름을 알려 준다.
        이전 시험판 기록(schema 1)은 바뀐 사진의 SHA-256에 옛 맞춤이 붙어 있을 수 있고 파일만으로 가려낼 수 없다:
        사진 목록과 정보 띠만 가져오고 결과와 기준점은 쓰지 않는다 (Dot #419)."""
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        if data.get('schema') not in (1, SCHEMA) or data.get('tool') != 'pattern_compare':
            raise ValueError('현미경 비교에서 저장한 위치맞춤.json이 아닙니다.')
        work = cls()
        work.band_percent = data.get('band_percent', 0)
        work.old_record = data['schema'] != SCHEMA
        if work.old_record:
            work.base = Photo(Path(data['base']['path']), '정상')
            work.items = [Photo(Path(e['path']), e['kind'], note=OLD_NOTE) for e in data['items']]
            return work

        def same(entry):
            p = Path(entry['path'])
            try:
                return p.is_file() and digest_of(p) == entry['sha256']
            except OSError:
                return False
        base = data['base']
        work.base = Photo(Path(base['path']), '정상', base['sha256'])
        if not same(base):
            work.changed.append(work.base.path)
            work.base.digest = None
        for entry in data['items']:
            photo = Photo(Path(entry['path']), entry['kind'], entry['sha256'], note=entry.get('note', ''))
            stored, basis = entry.get('result'), entry.get('basis') or {}
            basis = tuple(basis.get(key) for key in ('base_sha256', 'sha256', 'band_percent'))
            if not same(entry) or work.base.path in work.changed:                # 기준이 바뀌면 모든 맞춤이 무효
                if not same(entry):
                    work.changed.append(photo.path)
                photo.note = '사진이 저장 뒤 바뀜(또는 없어짐, 기준 정상 사진 포함): 다시 맞춰 주세요.'
                if not same(entry):
                    photo.digest = None
            elif stored is not None and basis != (base['sha256'], entry['sha256'], work.band_percent):
                photo.note = '이 결과를 계산한 사진·정보 띠가 기록과 다름: 다시 맞춰 주세요.'
            elif stored is not None:
                r = Alignment(stored['status'], list(stored['reasons']), manual=stored['manual'])
                r.matrix = None if stored['matrix'] is None else np.asarray(stored['matrix'], float)
                for key in ('angle', 'scale', 'error_px', 'coverage', 'bad_share', 'typical_gap', 'sharpness', 'layer_gap'):
                    setattr(r, key, stored.get(key))
                photo.result, photo.basis = r, basis
                if entry.get('points') is not None:
                    photo.points = tuple(np.asarray(p, float) for p in entry['points'])
            work.items.append(photo)
        return work
