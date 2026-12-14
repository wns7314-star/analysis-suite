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


if __name__=='__main__':unittest.main()
