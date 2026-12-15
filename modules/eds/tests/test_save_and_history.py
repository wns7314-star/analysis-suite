"""2(a) 저장 위치가 보이고 고를 수 있음 · 2(b) 비교 결과가 자동으로 이력에 남고 결과 그대로 다시 열림 (합성 자료만)."""
import json, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from app_server import Application
from eds_engine import InputError
from materials import STAGES


def project():
    """One normal and one defect sample (synthetic) — kept here so the suite's checks can load this file too."""
    def sample(sid,comp):
        return dict(id=sid,rows=[dict(element=e,mass=v) for e,v in comp.items()],mode='simple',basis='mass',
                    context=dict(sample=sid,stage=STAGES[1],kv='10',substrate='유리',coating='없음'))
    return dict(schema='eds-comparison-v2',normal=sample('normal',{'Si':80,'O':20}),defects=[sample('d1',{'Si':70,'O':30})])


class SaveWhere(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.data=Path(self.tmp.name)/'data';self.out=Path(self.tmp.name)/'보고서'
        self.app=Application(self.data);self.opened=[];self.app.open_folder_command=lambda folder:self.opened.append(Path(folder))
    def tearDown(self):self.app.store.close();self.tmp.cleanup()

    def test_report_is_saved_where_the_user_chose_and_the_full_path_is_shown(self):
        f=self.app.route('export_folder',{'folder':str(self.out)})
        self.assertEqual(Path(f['folder']),self.out.resolve());self.assertFalse(f['fixed'])
        r=self.app.route('compare',{'project':project()})
        d=self.app.route('comparison_export',{'id':r['result_id'],'format':'html'})
        path=Path(d['path'])
        self.assertTrue(path.is_absolute() and path.is_file(),d)
        self.assertEqual(path.parent,self.out.resolve())
        self.assertIn('<html',path.read_text('utf-8').lower())
        self.assertTrue(d['content'])                                   # the reply the page used before, kept
        # the folder choice survives a restart
        self.app.store.close();self.app=Application(self.data)
        self.assertEqual(Path(self.app.route('export_folder',{})['folder']),self.out.resolve())

    def test_open_folder_only_for_a_folder_this_tool_saved_to(self):
        self.app.route('export_folder',{'folder':str(self.out)})
        r=self.app.route('compare',{'project':project()})
        d=self.app.route('comparison_export',{'id':r['result_id'],'format':'csv'})
        self.assertTrue(self.app.route('open_folder',{'path':d['path']})['ok'])
        self.assertEqual(self.opened,[self.out.resolve()])
        with self.assertRaises(InputError):self.app.route('open_folder',{'path':str(Path(self.tmp.name)/'다른 폴더')})

    def test_input_is_saved_by_the_same_server_path(self):
        self.app.route('export_folder',{'folder':str(self.out)})
        d=self.app.route('save_input',{'content':json.dumps({'schema':'eds-comparison-v2'}),'filename':'EDS_comparison_input.json'})
        self.assertEqual(Path(d['path']).parent,self.out.resolve())
        self.assertEqual(json.loads(Path(d['path']).read_text('utf-8'))['schema'],'eds-comparison-v2')

    def test_a_relative_or_bad_folder_is_refused(self):
        with self.assertRaises(InputError):self.app.route('export_folder',{'folder':'상대경로'})


class HistoryOpens(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.app=Application(self.tmp.name)
    def tearDown(self):self.app.store.close();self.tmp.cleanup()

    def test_each_comparison_is_kept_unverified_until_saved_as_confirmed(self):
        r=self.app.route('compare',{'project':project()})
        h=self.app.route('comparison_history',{})
        self.assertEqual([(x['id'],x['state']) for x in h],[(r['result_id'],'미검증')])
        self.app.route('comparison_save',{'id':r['result_id']})
        self.assertEqual(self.app.route('comparison_history',{})[0]['state'],'확정')

    def test_result_opens_as_it_was_and_exports_after_a_restart(self):
        r=self.app.route('compare',{'project':project()})
        self.app.store.close();self.app=Application(self.tmp.name)
        opened=self.app.route('comparison_open',{'id':r['result_id']})
        self.assertEqual(opened['result_id'],r['result_id']);self.assertEqual(opened['comparisons'],json.loads(json.dumps(r['comparisons'])))
        self.assertEqual(opened['history_state'],'미검증')
        d=self.app.route('comparison_export',{'id':r['result_id'],'format':'json'})
        self.assertEqual(json.loads(Path(d['path']).read_text('utf-8'))['result_id'],r['result_id'])


    def test_history_says_which_db_and_reruns_on_the_current_one(self):
        """보완 ②: 이력에서 연 결과는 ‘저장 당시 DB 기준’(DB 버전·사용자 기준 수)과 지금 DB와 같은지 알려 주고,
        ‘현재 DB로 다시 분석’은 저장된 입력을 지금 DB로 새로 비교해 새 이력(미검증)으로 남김 — 옛 결과는 그대로."""
        import uuid
        from materials import DB_VERSION
        r=self.app.route('compare',{'project':project()})
        opened=self.app.route('comparison_open',{'id':r['result_id']})
        self.assertTrue(opened.get('from_history'))
        self.assertEqual((opened.get('db_basis') or {}).get('db_version'),DB_VERSION)
        self.assertEqual((opened.get('db_basis') or {}).get('user_refs'),0)
        self.assertIs(opened.get('db_changed'),False)
        # the user's own reference list changes after the comparison was saved
        m=dict(id='user_'+uuid.uuid4().hex,name='새 기준',family='사용자 자재',composition={'Si':46.7,'O':53.3},kind='사용자 실측 기준',
               origin='시험',stages=[],checks='',source='user',note='',required=['Si','O'],context={})
        self.app.store.db.execute('INSERT INTO refs VALUES(?,?)',(m['id'],json.dumps(m,ensure_ascii=False)));self.app.store.db.commit()
        self.app.store.close();self.app=Application(self.tmp.name)
        opened=self.app.route('comparison_open',{'id':r['result_id']})
        self.assertIs(opened.get('db_changed'),True)
        self.assertEqual((opened.get('db_basis') or {}).get('user_refs'),0)            # what it was computed with, not what is there now
        self.assertEqual((opened.get('db_now') or {}).get('user_refs'),1)
        again=self.app.route('comparison_rerun',{'id':r['result_id']})
        self.assertNotEqual(again['result_id'],r['result_id'])
        self.assertEqual(again.get('rerun_of'),r['result_id'])
        self.assertEqual((again.get('db_basis') or {}).get('user_refs'),1)
        self.assertEqual(again['project'],json.loads(json.dumps(r['project'])))
        h={x['id']:x['state'] for x in self.app.route('comparison_history',{})}
        self.assertEqual(h,{r['result_id']:'미검증',again['result_id']:'미검증'})
        old=self.app.route('comparison_open',{'id':r['result_id']})
        self.assertEqual(old['comparisons'],json.loads(json.dumps(r['comparisons'])))   # the saved result is kept as it was
        self.assertIs(self.app.route('comparison_open',{'id':again['result_id']}).get('db_changed'),False)

if __name__=='__main__':unittest.main()
