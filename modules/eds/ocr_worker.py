"""Capture OCR in its own plain Python process.

The EDS page runs inside a process that also hosts a browser engine; on some company
PCs the OCR engine never finished there.  Here it runs alone (like the measurement
tools, which read fine on those PCs), one JSON request per line on stdin.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def log(message):
    sys.stderr.write(f"[EDS 글자 인식 {time.strftime('%H:%M:%S')}] {message}\n")
    sys.stderr.flush()


def main():
    out = sys.stdout
    started = time.monotonic()
    import eds_ocr
    log(f'구성요소 불러옴 {time.monotonic() - started:.1f}초')
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        reply = {'id': request.get('id')}
        began = time.monotonic()
        if os.environ.get('EDS_OCR_TEST_DELAY') and not request.get('warm'):
            time.sleep(float(os.environ['EDS_OCR_TEST_DELAY']))  # checks: rehearse a PC where reading never ends
        try:
            if request.get('warm'):
                eds_ocr.engine()
                reply['result'] = {'ok': True}
                log(f'엔진 준비 {time.monotonic() - began:.1f}초')
            else:
                reply['result'] = eds_ocr.read_image(request.get('image'))
                log(f'이미지 읽음 {time.monotonic() - began:.1f}초')
        except eds_ocr.OCRError as exc:
            reply['error'] = str(exc)
        except Exception as exc:  # report, keep serving
            reply['error'] = f'글자 인식 중 오류: {type(exc).__name__}: {exc}'
            log(reply['error'])
        out.write(json.dumps(reply, ensure_ascii=False) + '\n')
        out.flush()


if __name__ == '__main__':
    main()
