"""Runs ocr_worker.py as a long-lived child process with time limits.

The server never waits on OCR itself: a capture becomes a job, the page asks for its
state, and a job that takes too long is stopped (the worker is restarted next time).
"""
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

FIRST_LIMIT = 180   # seconds, includes loading the engine the first time
LIMIT = 90


class OCRService:
    def __init__(self):
        self.lock = threading.Lock()       # one request at a time to the worker
        self.state = threading.Lock()      # jobs table
        self.process = None
        self.ready = False                 # engine loaded in the current worker
        self.jobs = {}

    # ------------------------------------------------------------ worker
    def _start(self):
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        self.process = subprocess.Popen(
            [sys.executable, '-u', str(Path(__file__).with_name('ocr_worker.py'))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None, env=env,
            creationflags=flags, text=True, encoding='utf-8')
        self.ready = False

    def _stop(self):
        if self.process is not None:
            try:
                self.process.kill()
                self.process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        self.process = None
        self.ready = False

    def _ask(self, request, limit):
        """Send one request and wait for its reply, at most `limit` seconds."""
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self._start()
            request = dict(request, id=uuid.uuid4().hex)
            reply = {}

            def read():
                for line in self.process.stdout:
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    if data.get('id') == request['id']:
                        reply.update(data)
                        return
            try:
                self.process.stdin.write(json.dumps(request) + '\n')
                self.process.stdin.flush()
            except OSError as exc:
                self._stop()
                return {'error': f'글자 인식 프로그램을 시작하지 못했습니다: {exc}'}
            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            reader.join(limit)
            if reader.is_alive() or not reply:
                timed_out = reader.is_alive()
                self._stop()
                if timed_out:
                    return {'error': f'글자 인식이 {limit}초 안에 끝나지 않아 멈췄습니다. 원소 표 부분만 작게 캡처해 '
                                     '다시 붙여넣거나, 표를 Excel/CSV로 넣으세요.'}
                return {'error': '글자 인식 프로그램이 종료되었습니다. 다시 붙여넣어 보세요.'}
            self.ready = True
            return reply

    def limit(self):
        return LIMIT if self.ready else FIRST_LIMIT

    # ------------------------------------------------------------ API
    def read(self, image):
        """Synchronous: result dict, or raises ValueError with the reason."""
        reply = self._ask({'image': image}, self.limit())
        if 'error' in reply:
            raise ValueError(reply['error'])
        return reply['result']

    def warm(self):
        """Load the engine in the background (called when a paste box opens)."""
        if self.ready or self.lock.locked():
            return {'ok': True}
        threading.Thread(target=lambda: self._ask({'warm': True}, FIRST_LIMIT), daemon=True).start()
        return {'ok': True}

    def start(self, image):
        job = uuid.uuid4().hex
        with self.state:
            self.jobs[job] = {'state': 'running', 'started': time.monotonic(), 'limit': self.limit()}
            while len(self.jobs) > 20:
                self.jobs.pop(next(iter(self.jobs)))

        def work():
            reply = self._ask({'image': image}, self.limit())
            with self.state:
                if job in self.jobs and self.jobs[job]['state'] == 'running':
                    self.jobs[job].update(reply, state='error' if 'error' in reply else 'done')
        threading.Thread(target=work, daemon=True).start()
        return {'job': job}

    def status(self, job):
        with self.state:
            data = self.jobs.get(job)
            if data is None:
                return {'state': 'error', 'error': '글자 인식 작업을 찾지 못했습니다. 다시 붙여넣어 보세요.'}
            out = {'state': data['state'], 'seconds': round(time.monotonic() - data['started'], 1), 'limit': data['limit']}
            if data['state'] == 'done':
                out['result'] = data['result']
            elif data['state'] == 'error':
                out['error'] = data['error']
            return out

    def cancel(self, job):
        with self.state:
            if job in self.jobs and self.jobs[job]['state'] == 'running':
                self.jobs[job].update(state='error', error='취소했습니다.')
        return {'ok': True}

    def close(self):
        self._stop()


SERVICE = OCRService()
