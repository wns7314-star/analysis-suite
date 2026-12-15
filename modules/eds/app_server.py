"""Offline loopback GUI. Python standard library only; no external service."""
from __future__ import annotations
import argparse, hashlib, json, os, secrets, sys, time, uuid, webbrowser
from datetime import datetime, timezone
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit
from elements import ELEMENTS
from materials import builtins, STAGES, SOURCES, DB_VERSION
from eds_engine import analyze, parse_table, demo_rows, InputError, VERSION
from storage import Store, export_csv, export_html
from comparison import compare, validate_project, export_comparison_csv, export_comparison_html
ROOT=Path(__file__).resolve().parent

def theme_css():
 """Colour tokens of the workspace theme (suite/theme.py), empty when it cannot be read."""
 try:
  import sys
  base=str(ROOT.parents[1])
  if base not in sys.path: sys.path.append(base)
  from suite.theme import css_variables
  return '\n'+css_variables()+'\n'
 except Exception:
  return ''
class Bridge:
 """Commands from the host (an Edge window has no script channel): the page asks for them twice a second."""
 def __init__(self):
  import threading
  self.lock=threading.Lock();self.commands=[];self.replies={};self.seen=0.0;self.pending=0;self.info={};self.on_focus=None;self.focus_log=[]
 def focus(self):
  """The page was clicked: the Edge host hands the keyboard to the page (a window inside another
  program's window does not get the keys by itself)."""
  if not self.on_focus: return {'ok':False}
  r=self.on_focus();self.focus_log=(self.focus_log+[r])[-20:];return r
 def push(self,command):
  with self.lock: self.commands.append(command)
 def poll(self,p):
  with self.lock:
   self.seen=time.monotonic();self.pending=int(p.get('pending') or 0)
   if p.get('reply'): self.replies[str(p['reply'].get('id'))]=p['reply']
   out,self.commands=self.commands,[]
  return {'commands':out,'info':self.info}
 def reply(self,ident):
  with self.lock: return self.replies.pop(ident,None)
BRIDGE=Bridge()
def data_directory():
 return Path(os.environ.get('EDS_DATA_DIR') or (Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))/'EDS_Material_Assistant'))
def default_export_folder():
 docs=Path.home()/'Documents'
 return (docs if docs.is_dir() else Path.home())/'EDS_보고서'
def open_in_file_manager(folder):
 if sys.platform.startswith('win'): os.startfile(str(folder))  # noqa: the PC's own Explorer window
 else:
  import subprocess
  subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(folder)])
class Application:
 # Where reports and inputs go: one server path for every save (report HTML/CSV/JSON and the input file), the
 # full path shown, the folder chosen by the user and remembered (settings.json beside the database).
 fixed_folder=None            # a host that keeps the files in its own place (the analysis case) sets this
 def __init__(self,directory):
  self.store=Store(directory);self.results={};self.comparisons={};self.running=True;self.last_seen=time.monotonic()
  self.written=set();self.open_folder_command=open_in_file_manager
 def db_basis(self):
  """The database a comparison is computed with: built-in DB version and the user's own references."""
  refs=sorted((m['id'],json.dumps(m.get('composition'),sort_keys=True)) for m in self.store.refs())
  return dict(db_version=DB_VERSION,user_refs=len(refs),refs_digest=hashlib.sha256(json.dumps(refs).encode()).hexdigest()[:16],
              at=datetime.now(timezone.utc).isoformat())
 def settings(self):
  try: return json.loads((self.store.path/'settings.json').read_text('utf-8'))
  except (OSError,ValueError): return {}
 def export_folder(self):
  if self.fixed_folder: return Path(self.fixed_folder)
  return Path(self.settings().get('export_dir') or default_export_folder())
 def set_export_folder(self,folder):
  if self.fixed_folder: raise InputError('이 화면의 결과는 분석 건 결과 폴더에 저장됩니다. 폴더를 바꿀 수 없습니다.')
  path=Path(str(folder or '').strip()).expanduser()
  if not str(folder or '').strip() or not path.is_absolute(): raise InputError('저장 폴더는 전체 경로로 입력하세요 (예: C:\\Users\\이름\\Documents\\EDS_보고서).')
  try: path.mkdir(parents=True,exist_ok=True)
  except OSError as exc: raise InputError(f'이 폴더에 저장할 수 없습니다: {exc}')
  data=self.settings();data['export_dir']=str(path.resolve())
  (self.store.path/'settings.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
 def write_out(self,content,filename):
  """The file written by this server (never a browser download): {'path','folder','filename'}."""
  folder=self.export_folder();folder.mkdir(parents=True,exist_ok=True)
  name=Path(filename);stamp=time.strftime('%Y%m%d_%H%M%S')
  dest=folder/f'{name.stem}_{stamp}_{uuid.uuid4().hex[:6]}{name.suffix}'
  temp=folder/('.'+uuid.uuid4().hex+'.tmp')
  try:
   temp.write_bytes(content.lstrip('\ufeff').encode('utf-8-sig') if name.suffix=='.csv' else content.encode('utf-8'))
   temp.replace(dest)
  finally: temp.unlink(missing_ok=True)
  self.written.add(str(folder.resolve()))
  return dict(path=str(dest.resolve()),folder=str(folder.resolve()),filename=dest.name)
 def route(self,action,p):
  self.last_seen=time.monotonic()
  if action=='init': return dict(version=VERSION,db_version=DB_VERSION,elements=ELEMENTS,stages=STAGES,sources=SOURCES,materials=builtins()+self.store.refs(),data_dir=str(self.store.path))
  if action=='heartbeat': return {'ok':True}
  if action=='demo': return {'rows':demo_rows(p.get('name','silica'))}
  if action=='parse': return parse_table(p.get('text',''))
  if action=='clipboard':
   from clipboard_read import read_clipboard  # this PC's clipboard, read when the page got no usable paste
   return read_clipboard()
  if action=='bridge': return BRIDGE.poll(p)
  if action=='focus': return BRIDGE.focus()
  if action=='comparison_validate': return validate_project(p.get('project'))
  if action=='compare':
   r=compare(p.get('project'),self.store.refs());self.comparisons[r['result_id']]=r
   r['db_basis']=self.db_basis()   # which database the result was computed with (shown when it is opened again)
   r['history_state']='미검증';self.store.save_comparison(r)   # every comparison is kept; 확정 once the user saves it
   while len(self.comparisons)>20: self.comparisons.pop(next(iter(self.comparisons)))
   return r
  if action=='comparison_history': return self.store.comparison_history()
  if action=='comparison_open':
   r=self.store.comparison_load(str(p.get('id','')))
   self.comparisons[r['result_id']]=r
   while len(self.comparisons)>20: self.comparisons.pop(next(iter(self.comparisons)))
   # shown as it was saved: say on which database, and whether today's database is the same
   now=self.db_basis();basis=r.get('db_basis')
   changed=not basis or (basis.get('db_version'),basis.get('refs_digest'))!=(now['db_version'],now['refs_digest'])
   return dict(r,from_history=True,db_basis=basis,db_now=now,db_changed=changed)
  if action=='comparison_rerun':
   # the saved input, compared again on today's database: a new result (미검증); the saved one stays as it was
   old=self.store.comparison_load(str(p.get('id','')))
   r=compare(old['project'],self.store.refs());r['rerun_of']=old['result_id'];r['db_basis']=self.db_basis()
   r['history_state']='미검증';self.store.save_comparison(r);self.comparisons[r['result_id']]=r
   while len(self.comparisons)>20: self.comparisons.pop(next(iter(self.comparisons)))
   return r
  if action=='export_folder':
   if 'folder' in p: self.set_export_folder(p.get('folder'))
   return dict(folder=str(self.export_folder()),fixed=bool(self.fixed_folder))
  if action=='open_folder':
   target=Path(str(p.get('path') or ''));folder=target if target.is_dir() else target.parent
   known={*self.written,str(self.export_folder().resolve())}
   if not str(p.get('path') or '') or str(folder.resolve()) not in known: raise InputError('이 도구가 저장한 폴더만 열 수 있습니다.')
   self.open_folder_command(folder.resolve());return {'ok':True,'folder':str(folder.resolve())}
  if action=='save_input':
   name=Path(str(p.get('filename') or 'EDS_input.json')).name
   if Path(name).suffix.lower()!='.json': raise InputError('입력 파일은 JSON으로 저장합니다.')
   return self.write_out(str(p.get('content') or ''),name)
  if action=='comparison_load': return self.store.comparison_load(str(p.get('id','')))['project']
  if action=='comparison_delete': self.store.comparison_delete(str(p.get('id','')));return {'ok':True}
  if action in ('comparison_save','comparison_export'):
   r=self.comparisons.get(p.get('id'))
   if not r: raise InputError('비교 결과가 만료되었습니다. 다시 비교 분석해 주세요.')
   if action=='comparison_save':
    r['history_state']='확정';return {'id':self.store.save_comparison(r),'state':'확정'}
   fmt=p.get('format')
   if fmt=='html': out={'content':export_comparison_html(r),'mime':'text/html','filename':'EDS_comparison_report.html'}
   elif fmt=='csv': out={'content':export_comparison_csv(r),'mime':'text/csv','filename':'EDS_comparison_report.csv'}
   elif fmt=='json': out={'content':json.dumps(r,ensure_ascii=False,indent=2),'mime':'application/json','filename':'EDS_comparison_result.json'}
   else: raise InputError('내보내기 형식을 확인하세요.')
   return dict(out,**self.write_out(out['content'],out['filename']))
  if action=='analyze':
   r=analyze(p.get('rows'),p.get('context',{}),p.get('basis','auto'),p.get('mode','simple'),self.store.refs())
   self.results[r['result_id']]=r
   while len(self.results)>100: self.results.pop(next(iter(self.results)))
   return r
  if action=='history': return self.store.history()
  if action=='delete': self.store.delete(str(p.get('id','')));return {'ok':True}
  if action=='delete_ref': self.store.delete_ref(str(p.get('id','')));return {'ok':True}
  if action=='materials': return builtins()+self.store.refs()
  if action=='quit': self.running=False;return {'ok':True}
  if action in ('save','reference','export'):
   r=self.results.get(p.get('id'))
   if not r: raise InputError('결과가 만료되었습니다. 다시 분석해 주세요.')
   if action=='save': return {'id':self.store.save(r)}
   if action=='reference': return self.store.reference(r,p.get('name',''),p.get('provenance',''))
   fmt=p.get('format')
   if fmt=='html': out={'content':export_html(r),'mime':'text/html','filename':'EDS_report.html'}
   elif fmt=='csv': out={'content':export_csv(r),'mime':'text/csv','filename':'EDS_report.csv'}
   elif fmt=='json': out={'content':json.dumps(r,ensure_ascii=False,indent=2),'mime':'application/json','filename':'EDS_result.json'}
   else: raise InputError('내보내기 형식을 확인하세요.')
   return dict(out,**self.write_out(out['content'],out['filename']))
  raise InputError('지원하지 않는 요청입니다.')

def main(argv=None, application_class=Application):
 parser=argparse.ArgumentParser();parser.add_argument('--hosted',action='store_true');parser.add_argument('--no-browser',action='store_true');parser.add_argument('--port',type=int,default=0);parser.add_argument('--data-dir');parser.add_argument('--ready-file');args=parser.parse_args(argv)
 app=application_class(args.data_dir or data_directory());token=secrets.token_urlsafe(24)
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*a): pass
  def send(self,status,content,mime='application/json; charset=utf-8'):
   raw=content if isinstance(content,bytes) else (json.dumps(content,ensure_ascii=False,allow_nan=False).encode() if not isinstance(content,str) else content.encode())
   self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");self.end_headers();self.wfile.write(raw)
  def authorized(self): return self.headers.get('Host')==host and urlsplit(self.path).path.startswith('/'+token+'/')
  def do_GET(self):
   if not self.authorized(): return self.send(403,{'error':'접근이 허용되지 않습니다.'})
   name=urlsplit(self.path).path[len(token)+2:] or 'index.html'
   types={'index.html':'text/html; charset=utf-8','app.js':'text/javascript; charset=utf-8','compare.js':'text/javascript; charset=utf-8','compare.css':'text/css; charset=utf-8','studio.css':'text/css; charset=utf-8','astryx.css':'text/css; charset=utf-8','style.css':'text/css; charset=utf-8','font.woff2':'font/woff2'}
   if name not in types: return self.send(404,{'error':'파일이 없습니다.'})
   body=(ROOT/'web'/name).read_bytes()
   if name=='astryx.css': body+=theme_css().encode()  # the workspace's colour theme, last so it wins
   self.send(200,body,types[name])
  def do_POST(self):
   if not self.authorized() or self.headers.get('X-EDS-Token')!=token or self.headers.get('Origin',origin)!=origin: return self.send(403,{'error':'접근이 허용되지 않습니다.'})
   action=urlsplit(self.path).path[len(token)+2:]
   if not action.startswith('api/'): return self.send(404,{'error':'지원하지 않는 경로입니다.'})
   try:
    size=int(self.headers.get('Content-Length','0'))
    limit=3_000_000
    if not 0<size<=limit: raise InputError(f'요청 크기를 확인하세요. 최대 {limit//1_000_000} MB입니다.')
    p=json.loads(self.rfile.read(size),parse_constant=lambda s: (_ for _ in ()).throw(ValueError('유한하지 않은 JSON 숫자')))
    if not isinstance(p,dict): raise InputError('요청 형식을 확인하세요.')
    self.send(200,app.route(action[4:],p))
   except (ValueError,TypeError,KeyError) as exc: self.send(400,{'error':str(exc)[:10000]})
   except Exception as exc:
    with (app.store.path/'error.log').open('a',encoding='utf-8') as f: f.write(type(exc).__name__+': '+str(exc)+'\n')
    self.send(500,{'error':'처리 중 오류가 발생했습니다. 데이터 폴더의 error.log를 확인하세요.'})
 server=HTTPServer(('127.0.0.1',args.port),Handler);server.timeout=1
 host='127.0.0.1:'+str(server.server_port);origin='http://'+host;url=origin+'/'+token+'/'
 (app.store.path/'startup_url.txt').write_text(url,encoding='utf-8')
 if args.ready_file: Path(args.ready_file).write_text(json.dumps({'url':url}),encoding='utf-8')
 if not args.no_browser: webbrowser.open(url)
 if sys.stdout: print('EDS 성분 분석: '+url,flush=True)
 try:
  while app.running and (args.hosted or time.monotonic()-app.last_seen<180): server.handle_request()
 except KeyboardInterrupt: pass
 finally:
  server.server_close();app.store.close()
if __name__=='__main__': main()
