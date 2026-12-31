"""위치 맞춤만 실제 사진으로 확인한다 (작업방 #398 1단계).  사진은 이 PC 안에서만 읽고 원본은 바꾸지 않는다.

    runtime\\python.exe -X utf8 modules\\pattern_compare\\check_align.py --normal 정상폴더 --defect 불량폴더 --out 결과폴더

첫 정상 사진에 나머지 정상 사진과 불량 사진을 모두 맞춰 보고, 결과폴더에 위치맞춤.csv와 겹친 그림을 남긴다.
겹친 그림은 정상이 빨강, 불량이 청록이다: 잘 맞은 곳은 회색, 어긋난 곳은 색이 보인다.
스케일바·글자가 찍혀 있으면 --exclude x0,y0,x1,y1 로 뺀다 (여러 번 쓸 수 있다)."""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1]), str(HERE.parent / 'metrology')]
from align import FAIL, align  # noqa: E402

KINDS = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff'}
HEADER = ['종류', '파일', '결과', '이유', '회전(도)', '배율', '부분끼리 차이(px)', '비교 가능 면적(%)', '어긋난 칸(%)', '선명도(정상=1)']


def pictures(folder):
    return sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in KINDS)


def overlay(a, b, matrix):
    """B의 격자 위에 정상(빨강)과 불량(청록)."""
    m = np.asarray(matrix)
    under = a.convert('L').transform(b.size, Image.Transform.AFFINE, tuple(m[:2].ravel()), Image.Resampling.BILINEAR)
    top = b.convert('L')
    return Image.merge('RGB', (under, top, top))


def run(normal, defect, out, exclude=()):
    from measure_io import load_raster
    normals, defects = pictures(normal), pictures(defect)
    if not normals or not defects:
        raise ValueError('정상 폴더와 불량 폴더에 사진이 한 장 이상 있어야 합니다.')
    out = Path(out).resolve()
    for folder in (normal, defect):
        if out == Path(folder).resolve() or Path(folder).resolve() in out.parents:
            raise ValueError('결과 폴더는 사진 폴더 밖으로 정해 주세요.')
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError('결과 폴더가 비어 있지 않습니다. 새 폴더를 정해 주세요.')
    base = load_raster(normals[0])[0]
    rows = []
    for number, (kind, path) in enumerate([('정상', p) for p in normals[1:]] + [('불량', p) for p in defects], 1):
        try:
            image = load_raster(path)[0]
            r = align(base, image, exclude, exclude)
        except (OSError, ValueError) as e:                     # 한 장이 안 열려도 나머지는 계속하고, 빠뜨리지 않고 적는다
            rows.append([kind, path.name, FAIL, f'사진을 읽지 못했습니다: {e}'] + [''] * 6)
            continue

        def n(v, form, times=1):
            return '' if v is None else format(v * times, form)
        rows.append([kind, path.name, r.status, ' / '.join(r.reasons), n(r.angle, '.2f'), n(r.scale, '.4f'), n(r.error_px, '.2f'),
                     n(r.coverage, '.0f', 100), n(r.bad_share, '.0f', 100), n(r.sharpness, '.2f')])
        if r.matrix is not None:
            overlay(base, image, r.matrix).save(out / f'{number:03d}_{kind}_{path.stem}.png')
    with (out / '위치맞춤.csv').open('w', encoding='utf-8-sig', newline='') as f:
        csv.writer(f).writerows([HEADER, *rows])
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description='정상·불량 사진 위치 맞춤 확인')
    ap.add_argument('--normal', required=True)
    ap.add_argument('--defect', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--exclude', action='append', default=[], metavar='x0,y0,x1,y1')
    a = ap.parse_args(argv)
    try:
        boxes = [tuple(map(float, e.split(','))) for e in a.exclude]
        if any(len(b) != 4 for b in boxes):
            raise ValueError('--exclude는 x0,y0,x1,y1 네 숫자로 적어 주세요.')
        rows = run(a.normal, a.defect, a.out, boxes)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 2
    for kind in ('정상', '불량'):
        mine = [r[2] for r in rows if r[0] == kind]
        print(f'{kind} {len(mine)}장: ' + ' · '.join(f'{s} {mine.count(s)}' for s in ('맞음', '확인 필요', '비교 못 함')))
    print(f'자세한 결과: {a.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
