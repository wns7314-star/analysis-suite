"""Local projects and discovery of installed analysis tools."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
ID = re.compile(r'[a-z][a-z0-9_-]{0,47}\Z')
IMAGE_TYPES = {'.tif', '.tiff', '.png', '.jpg', '.jpeg', '.jfif', '.bmp', '.gif', '.webp', '.dib', '.ppm', '.pgm', '.pbm', '.ico', '.avif', '.heic', '.heif', '.svg', '.svgz', '.dng'}


# 작업방 #315: opening a tool looked for every original again, several times over, right after the main screen had.
# In a slow folder (network, security program) 48 pictures took 10 s to open the two-image comparison.
SEEN_FOR = 10       # seconds an original just found counts as there, for what the screens list
_seen = {}          # str(path) -> when it was found


def still_there(path):
    """Is this original there?  For the screens' lists only: one found a moment ago is not looked for again.  Opening,
    reading and saving go to the file itself as before."""
    key, now = str(path), time.monotonic()
    if now - _seen.get(key, -SEEN_FOR) < SEEN_FOR:
        return True
    return look_for(path)


def really_there(paths):
    """Looks for every one of them now, several at a time: what a tool is handed to work on must be true at that moment,
    and a slow folder answers many questions at once in about the time of one."""
    paths = list(paths)
    if not paths:
        return []
    with ThreadPoolExecutor(max_workers=min(16, len(paths)), thread_name_prefix='originals') as pool:
        return list(pool.map(look_for, paths))


def look_for(path):
    """Really looks, and remembers the answer for still_there()."""
    if Path(path).is_file():
        _seen[str(path)] = time.monotonic()
        return True
    _seen.pop(str(path), None)
    return False


_settled = set()    # str of the originals as the cases store them: resolved when they were added


def settled(path):
    """path resolved — at once for an original of a case, which is stored resolved (Project.add_inputs)."""
    return Path(path) if str(path) in _settled else Path(path).expanduser().resolve()


def seen_now(paths):
    now = time.monotonic()
    for path in paths:
        _seen[str(path)] = now


def user_dir():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.local/share') / 'AnalysisSuite'


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name('.' + uuid.uuid4().hex + '.tmp')
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def workspace():
    try:
        folder = Path(json.loads((user_dir() / 'settings.json').read_text('utf-8'))['workspace'])
        if folder.is_dir():
            return folder
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return Path.home() / 'Documents' / 'AnalysisSuite'


def inside_installed(folder):
    """True for a folder where the single EXE keeps the program (작업방 #295): this version, an earlier or a later one, of
    either program.  Old versions there are cleared away by themselves, so no work belongs there."""
    try:
        folder = Path(folder).resolve()
        return any(folder.is_relative_to((user_dir().parent / name / 'program').resolve()) for name in ('AnalysisSuite', 'RunTAT'))
    except (OSError, ValueError):
        return False


def inside_program(folder):
    """True for a folder inside the program's own folder (149-3): work kept there goes away with a new version and goes
    along when the unpacked folder is shared."""
    try:
        return Path(folder).resolve().is_relative_to(BASE.resolve()) or inside_installed(folder)
    except (OSError, ValueError):
        return False


SHARED_EXE = 'AnalysisSuite_Windows_x64.exe'      # the one file people get (작업방 #292): it puts the program in the user's folder
START_HELP = (f'{SHARED_EXE} 파일 하나를 받아 실행하세요. 어느 폴더에서 실행해도 되고, 없어진 프로그램 파일은 실행할 때 다시 채워집니다. '
              f'다른 사람에게 줄 때도 이 파일 하나만 전달하세요.')


def missing_program_files():
    """The program's own code files (modules/, suite/) the package was built with and that are not there now."""
    try:
        listed = json.loads((BASE / 'checks/release_files.json').read_text('utf-8'))
    except (OSError, ValueError):
        return []       # source folder, or the whole folder is gone (open_problem looks at the tool itself)
    return [n for n in listed if n.startswith(('modules/', 'suite/')) and not (BASE / n).is_file()]


def view_folder(folder):
    """True under …\\DCTM\\view: where the shared copy of #286 ran, and its panel.py was gone when the tool was opened."""
    parts = [p.casefold() for p in Path(folder).parts]
    return ('dctm', 'view') in zip(parts, parts[1:])


def start_problem():
    """What would make tools fail later, said when the program starts (#286); '' when nothing is wrong."""
    missing = missing_program_files()
    if missing:
        return f'프로그램 파일 {len(missing)}개가 없습니다 (예: {missing[0]}).\n\n{START_HELP}'
    if view_folder(BASE):
        return ('프로그램이 문서관리 시스템의 보기용 폴더(DCTM\\view)에서 실행 중입니다. 이 폴더의 파일은 시스템이 정리할 수 있어, '
                f'사용 중에 도구가 열리지 않을 수 있습니다.\n{BASE}\n\n{START_HELP}')
    try:
        temporary = BASE.is_relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        temporary = False
    if temporary:
        return ('프로그램이 임시 폴더에서 실행 중입니다. 압축 프로그램 창에서 바로 실행하면 이렇게 되며, '
                f'임시 폴더가 지워지면 도구가 열리지 않습니다.\n{BASE}\n\n{START_HELP}')
    return ''


def open_problem(tool, exc):
    """Why a tool did not open: a program file that is gone is said as that, not as a bare 'No such file' (#286)."""
    name = getattr(exc, 'filename', None) if isinstance(exc, FileNotFoundError) else None
    gone = [str(name)] if isinstance(name, (str, os.PathLike)) and inside_program(name) else []
    if not gone and not tool.panel_entry.is_file():
        gone = [str(tool.panel_entry)]
    if not gone:
        gone = [str(BASE / n) for n in missing_program_files()[:1]]
    if not gone:
        return str(exc)
    return ('프로그램 파일이 없어졌습니다. 등록한 사진이나 분석 건 문제가 아닙니다.\n'
            f'없는 파일: {gone[0]}\n\n프로그램 폴더의 파일이 옮겨지거나 지워지면 생깁니다.\n'
            f'프로그램을 닫고 {START_HELP}\n\n(오류 내용: {exc})')


@dataclass(frozen=True)
class Tool:
    id: str
    title: str
    version: str
    description: str
    runtime: str
    entry: Path
    order: int
    panel_entry: Path | None = None
    hidden: bool = False   # installed but not offered in the menu (old records stay readable)


def discover(directory=BASE / 'modules'):
    found, errors = [], []
    for manifest in sorted(Path(directory).glob('*/module.json')):
        try:
            data = json.loads(manifest.read_text('utf-8-sig'))
            key = data['id']
            if data['schema'] != 1 or not ID.fullmatch(key) or key != manifest.parent.name:
                raise ValueError('폴더명·도구 ID·규격 버전을 확인하세요.')
            runtime = data['runtime']
            suffix = {'python': '.py', 'executable': '.exe'}[runtime]
            entry = (manifest.parent / data['entry']).resolve()
            if not entry.is_relative_to(manifest.parent.resolve()) or not entry.is_file() or entry.suffix.lower() != suffix:
                raise ValueError('실행 파일의 위치 또는 확장자를 확인하세요.')
            if not all(isinstance(data[k], str) and data[k].strip() for k in ('title','version','description')):
                raise ValueError('이름, 버전 및 설명이 필요합니다.')
            panel = None
            if 'panel_entry' in data:
                panel = (manifest.parent / data['panel_entry']).resolve()
                if not panel.is_relative_to(manifest.parent.resolve()) or panel.suffix != '.py' or not panel.is_file():
                    raise ValueError('패널 실행 파일 경로를 확인하세요.')
            found.append(Tool(key, data['title'], data['version'], data['description'], runtime, entry, int(data.get('order',100)),panel,
                              bool(data.get('hidden', False))))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            errors.append(f'{manifest.parent.name} · {exc}')
    return sorted(found,key=lambda m:(m.order,m.title)), errors


class Project:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
        self.db = self.folder / 'project.sqlite3'
        if not self.db.is_file():
            raise ValueError('분석 건 정보를 찾을 수 없습니다.')
        with self.connect() as conn:
            self.name, self.id = conn.execute('SELECT name, id FROM project').fetchone()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db,timeout=15)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @classmethod
    def create(cls, root, name):
        name = name.strip()
        if not name or len(name)>100:
            raise ValueError('분석 건 이름을 1~100자로 입력하세요.')
        root = Path(root)
        root.mkdir(parents=True,exist_ok=True)
        uid = uuid.uuid4().hex
        slug = re.sub(r'[^\w -]', '_', name)[:35].rstrip(' .') or '분석'
        target = root / f'{slug}_{uid[:8]}'
        staging = root / ('.creating-' + uid)
        staging.mkdir()
        try:
            db = sqlite3.connect(staging/'project.sqlite3')
            try:
                with db:
                    db.executescript("""
                        CREATE TABLE project(name TEXT NOT NULL,id TEXT PRIMARY KEY);
                        CREATE TABLE inputs(key TEXT PRIMARY KEY,path TEXT NOT NULL);
                        CREATE TABLE external_results(key TEXT PRIMARY KEY,path TEXT NOT NULL,tool TEXT NOT NULL);
                    """)
                    db.execute('INSERT INTO project VALUES (?,?)',(name,uid))
            finally:
                db.close()
            (staging/'results').mkdir()
            staging.rename(target)
        except Exception:
            import shutil
            shutil.rmtree(staging,ignore_errors=True)
            raise
        return cls(target)

    def add_inputs(self, paths, stopped=None):
        # the files first, the database after: it is not held while a slow folder answers (작업방 #315)
        found = [path for path in (Path(p).expanduser().resolve() for p in paths) if look_for(path)]
        if stopped is not None and stopped.is_set():
            return 0        # the user gave the addition up meanwhile
        seen_now(found)     # all count from the end of the look: the screens drawn next must not look for them again
        with self.connect() as conn:
            count = 0
            for path in found:
                cursor = conn.execute('INSERT OR IGNORE INTO inputs VALUES(?,?)',(os.path.normcase(str(path)),str(path)))
                count += cursor.rowcount
            return count

    def inputs(self):
        with self.connect() as conn:
            paths = [Path(row[0]) for row in conn.execute('SELECT path FROM inputs ORDER BY rowid')]
        _settled.update(map(str, paths))
        return paths

    def remove_inputs(self, paths):
        with self.connect() as conn:
            conn.executemany('DELETE FROM inputs WHERE key=?', [(os.path.normcase(str(p)),) for p in paths])

    def output_dir(self, tool):
        if not ID.fullmatch(tool):
            raise ValueError('도구 ID 오류')
        folder = self.folder/'results'/tool
        folder.mkdir(parents=True,exist_ok=True)
        return folder

    def record_output(self, tool, path):
        path = Path(path).resolve()
        if not path.is_file():
            raise ValueError('저장한 파일을 찾을 수 없습니다.')
        key=os.path.normcase(str(path))
        with self.connect() as conn:
            if path.is_relative_to(self.output_dir(tool)):
                conn.execute('DELETE FROM external_results WHERE key=?',(key,))
            else:
                conn.execute('INSERT OR REPLACE INTO external_results VALUES(?,?,?)',(key,str(path),tool))

    def results(self):
        rows = {}
        with self.connect() as conn:
            for p,tool in conn.execute('SELECT path,tool FROM external_results'):
                rows[Path(p)] = tool
        root = self.folder/'results'
        for tool in root.iterdir() if root.is_dir() else ():
            if not tool.is_dir():
                continue
            for file in tool.rglob('*'):
                if file.is_file() and not any(p.startswith(('.', '~$')) for p in file.relative_to(tool).parts):
                    rows.setdefault(file,tool.name)
        def modified(path):
            try:
                return path.stat().st_mtime
            except OSError:
                return 0
        return sorted([(p,tool,modified(p)) for p,tool in rows.items()],key=lambda row:(-row[2],str(row[0])))

    def reset_work(self):
        """Start the case over: originals unregistered, results and tool histories cleared.

        Nothing is destroyed: result files and the EDS history database are moved to
        '초기화 전 보관/<date time>/' inside the case folder (shown nowhere in the program),
        so an accidental reset can be undone by hand.  The originals themselves are
        never touched; only their registration in this case is removed.
        EDS custom reference materials (자재 기준) are a library, not work, and are kept.
        Returns the backup folder, or None when there was nothing to keep.
        """
        import shutil
        backup = self.folder/'초기화 전 보관'/datetime.now().strftime('%Y%m%d_%H%M%S')
        moved = False
        results = self.folder/'results'
        for item in list(results.iterdir()) if results.is_dir() else ():
            if any(True for f in item.rglob('*') if f.is_file()) or item.is_file():
                (backup/'results').mkdir(parents=True, exist_ok=True)
                shutil.move(str(item), str(backup/'results'/item.name))
                moved = True
            elif item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
        eds = self.folder/'.analysis'/'eds'/'eds.sqlite3'
        if eds.is_file():
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(eds, backup/'eds.sqlite3')
            moved = True
            db = sqlite3.connect(eds)
            try:
                with db:
                    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    for table in ('history', 'comparisons'):
                        if table in tables:
                            db.execute(f'DELETE FROM {table}')
            finally:
                db.close()
        with self.connect() as conn:
            if moved or conn.execute('SELECT COUNT(*) FROM inputs').fetchone()[0]:
                backup.mkdir(parents=True, exist_ok=True)
                rows = [dict(path=r[0]) for r in conn.execute('SELECT path FROM inputs ORDER BY rowid')]
                ext = [dict(path=r[0], tool=r[1]) for r in conn.execute('SELECT path,tool FROM external_results')]
                write_json(backup/'등록 원본 목록.json', dict(inputs=rows, external_results=ext))
            conn.execute('DELETE FROM inputs')
            conn.execute('DELETE FROM external_results')
        sessions = self.folder/'.analysis'/'sessions'
        shutil.rmtree(sessions, ignore_errors=True)
        write_json(self.folder/'.analysis'/'image_settings.json', {})
        results.mkdir(exist_ok=True)
        return backup if backup.exists() else None

    def context(self, tool):
        output = self.output_dir(tool.id)
        sessions = self.folder/'.analysis'/'sessions'
        path = sessions/(uuid.uuid4().hex+'.json')
        inputs = self.inputs()
        there = really_there(inputs)      # not still_there(): a file deleted seconds ago must not reach the tool
        context = dict(schema=1,project_id=self.id,name=self.name,project_dir=str(self.folder),tool_id=tool.id,
                       output_dir=str(output),inputs=[str(p) for p, ok in zip(inputs, there) if ok],
                       missing_inputs=[str(p) for p, ok in zip(inputs, there) if not ok],
                       ready_file=str(path.with_suffix('.ready.json')))
        write_json(path,context)
        return path


def project_list(root):
    projects, errors = [], []
    for db in Path(root).glob('*/project.sqlite3'):
        if db.parent.name.startswith('.'):
            continue
        try:
            projects.append(Project(db.parent))
        except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
            errors.append(f'{db.parent.name} · {exc}')
    return sorted(projects,key=lambda p:p.name.casefold()), errors


def start_tool(tool, project, *, args=(), pipe_input=False, extra_env=None):
    context = project.context(tool)
    env = dict(os.environ, ANALYSIS_CONTEXT=str(context), PYTHONIOENCODING='utf-8', **(extra_env or {}))
    command = [str(tool.entry)]
    if tool.runtime == 'python':
        command = [sys.executable, '-X', 'utf8', str(BASE/'run_module.py'), str(tool.entry)]
    command.extend(args)
    log = context.with_suffix('.log')
    with log.open('wb') as output:
        child = subprocess.Popen(command,cwd=project.output_dir(tool.id),env=env,stdin=subprocess.PIPE if pipe_input else None,stdout=output,stderr=output)
    return child,context


def load_context():
    return json.loads(Path(os.environ['ANALYSIS_CONTEXT']).read_text('utf-8'))


def open_local(path):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f'파일 또는 폴더가 없습니다.\n{path}')
    if os.name=='nt':
        os.startfile(str(path))
    else:
        subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(path)])
