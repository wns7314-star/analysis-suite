"""One check for every file a tool writes: never onto an original.

An original is a file the case registered as input, a file a tool has open as its source, or a file the
tool reads for this output.  The same file reached another way counts as the same file: a different case
of letters, a short 8.3 name, a symbolic link or a hard link.  Overwrite approval in a save dialog does not
change this: the dialog's question is about replacing a result, never an original.

Plain standard library: standalone tools import it too.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


class ProtectedOutput(ValueError):
    """The target is an original (or the same file under another name)."""


def _key(path):
    try:
        real = os.path.realpath(os.fspath(path))
    except (OSError, ValueError):
        real = os.path.abspath(os.fspath(path))
    return os.path.normcase(real)


def same_file(a, b):
    """True when a and b are the same file on disk (or would be: same resolved path)."""
    if _key(a) == _key(b):
        return True
    try:
        return os.path.exists(a) and os.path.exists(b) and os.path.samefile(a, b)
    except OSError:
        return False


def context_inputs():
    """Originals registered in the case that started this tool (when started from the suite)."""
    path = os.environ.get('ANALYSIS_CONTEXT')
    if not path:
        return []
    try:
        data = json.loads(Path(path).read_text('utf-8'))
    except (OSError, ValueError):
        return []
    return [Path(p) for p in data.get('inputs', []) + data.get('missing_inputs', [])]


def check_output(target, sources=(), project=None):
    """Return target as a Path, or raise ProtectedOutput when it is (or reaches) an original."""
    target = Path(target)
    originals = [Path(s) for s in sources if s]
    if project is not None:
        originals += list(project.inputs())
    originals += context_inputs()
    for original in originals:
        if same_file(target, original):
            raise ProtectedOutput(f'원본 파일에는 저장할 수 없습니다: {original.name}\n'
                                  '다른 이름이나 다른 폴더를 고르세요. (덮어쓰기를 허용해도 원본은 바꾸지 않습니다.)')
    return target
