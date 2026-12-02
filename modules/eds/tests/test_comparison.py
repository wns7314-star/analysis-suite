import unittest, tempfile, copy, csv, io, random, math, pathlib, sys, json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from comparison import compare, validate_project, export_comparison_csv, export_comparison_html, SCHEMA
from eds_engine import InputError
from app_server import Application
from materials import STAGES


def sample(sid,comp,field='mass',**context):
    return dict(id=sid,rows=[dict(element=e,**{field:v}) for e,v in comp.items()],mode='simple' if field=='mass' else 'advanced',basis=field,context=dict(sample=sid,stage=STAGES[1],kv='10',substrate='유리',coating='없음',**context))
def project(n=None,defects=None):
    return dict(schema=SCHEMA,normal=n or sample('normal',{'Si':80,'O':20}),defects=defects or [sample('d1',{'Si':70,'O':30})])
def pair(r,e,i=0): return next(x for x in r['comparisons'][i]['rows'] if x['element']==e)

class ComparisonTests(unittest.TestCase):
    def test_known_signed_difference(self):
        r=compare(project());self.assertEqual(pair(r,'Si')['mass']['delta'],-10);self.assertEqual(pair(r,'O')['mass']['delta'],10)
        self.assertEqual(r['comparisons'][0]['max_common_delta']['mass']['delta'],10)
    def test_atomic_independent_formula(self):
        r=compare(project());expected=(30/15.999)/(70/28.085+30/15.999)*100
        self.assertAlmostEqual(pair(r,'O')['atomic']['defect'],expected,places=8)
    def test_identical_exact_zero(self):
        p=project();p['defects'][0]['rows']=copy.deepcopy(p['normal']['rows']);r=compare(p)
        self.assertTrue(all(x['mass']['delta']==0 and x['atomic']['delta']==0 for x in r['comparisons'][0]['rows']))
    def test_scale_invariance_raw_preserved(self):
        p=project(defects=[sample('d1',{'Si':64,'O':16})]);r=compare(p)
        self.assertEqual(pair(r,'Si')['mass']['delta'],0);self.assertEqual(pair(r,'Si')['raw']['delta'],-16)
        self.assertEqual(r['comparisons'][0]['analysis']['input']['totals']['mass'],80)
    def test_missing_is_not_zero(self):
        r=compare(project(defects=[sample('d',{'Si':70,'Fe':30})]))
        self.assertIsNone(pair(r,'Fe')['mass']['normal']);self.assertIsNone(pair(r,'Fe')['mass']['delta']);self.assertIsNone(pair(r,'O')['mass']['defect'])
        self.assertEqual(r['comparisons'][0]['defect_only'],['Fe']);self.assertEqual(r['comparisons'][0]['normal_only'],['O'])
    def test_explicit_zero_is_comparable(self):
        r=compare(project(sample('n',{'Fe':0,'Si':100}),[sample('d',{'Fe':10,'Si':90})]))
        self.assertEqual(pair(r,'Fe')['mass']['normal'],0);self.assertEqual(pair(r,'Fe')['mass']['delta'],10)
    def test_no_common(self):
        r=compare(project(defects=[sample('d',{'Fe':72,'Cr':18,'Ni':10})]));c=r['comparisons'][0]
        self.assertEqual(c['common_count'],0);self.assertIsNone(c['max_common_delta']);self.assertTrue(any('공통 입력' in x for x in c['warnings']))
    def test_one_and_thirty_defects(self):
        for count in (1,30):
            with self.subTest(count=count):
                r=compare(project(defects=[sample('d'+str(i),{'Fe':100}) for i in range(count)]));self.assertEqual(len(r['comparisons']),count)
    def test_31_defects_rejected(self):
        with self.assertRaises(InputError):compare(project(defects=[sample('d'+str(i),{'Fe':100}) for i in range(31)]))
    def test_zero_defects_rejected(self):
        p=project();p['defects']=[]
        with self.assertRaises(InputError):compare(p)
    def test_duplicate_sample_id_rejected(self):
        p=project();p['defects'][0]['id']='normal'
        with self.assertRaisesRegex(InputError,'ID'):compare(p)
    def test_invalid_ids(self):
        for val in ('','<script>',4,None):
            p=project();p['normal']['id']=val
            with self.subTest(val=val),self.assertRaises(InputError):compare(p)
    def test_shape_validation(self):
        for p in (None,[],{},dict(schema=SCHEMA,normal=[],defects=[{}])):
            with self.subTest(p=p),self.assertRaises(InputError):compare(p)
    def test_invalid_modes(self):
        for k,v in [('mode','wrong'),('basis','wrong'),('rows',{}),('context',[]),('rows',[0]),('rows',[{'mass':{}}])]:
            p=project();p['normal'][k]=v
            with self.subTest(key=k),self.assertRaises(InputError):compare(p)
    def test_invalid_concentrations_each_sample(self):
        for v in (-1,'NaN','Infinity','1,2',True,{},'1e400'):
            p=project();p['defects'][0]['rows'][0]['mass']=v
            with self.subTest(v=v),self.assertRaises(InputError):compare(p)
    def test_multiple_errors_identified(self):
        p=project();p['normal']['rows']=[];p['defects'][0]['rows']=[]
        with self.assertRaises(InputError) as cm:compare(p)
        self.assertIn('정상부',str(cm.exception));self.assertIn('불량부 1',str(cm.exception))
    def test_draft_preserved_incomplete(self):
        p=project();p['normal']['rows']=[{'element':'Si','mass':''}];q=validate_project(p)
        self.assertEqual(q['normal']['rows'][0]['mass'],'')
        with self.assertRaises(InputError):compare(q)
    def test_draft_nonfinite_rejected(self):
        for v in (float('inf'),float('-inf'),float('nan')):
            p=project();p['normal']['rows'][0]['mass']=v
            with self.subTest(v=v),self.assertRaises(InputError):validate_project(p)
    def test_no_input_mutation(self):
        p=project();orig=copy.deepcopy(p);compare(p);self.assertEqual(p,orig)
    def test_independent_defect_candidates(self):
        p=project(defects=[sample('d1',{'Fe':100}),sample('d2',{'Cu':100})]);r=compare(p)
        self.assertNotEqual(r['comparisons'][0]['analysis']['candidates'][0]['material']['id'],r['comparisons'][1]['analysis']['candidates'][0]['material']['id'])
        self.assertEqual(r['comparisons'][0]['analysis']['input']['mass'],{'Fe':100})
    def test_condition_matching(self):
        r=compare(project());self.assertEqual(r['comparisons'][0]['condition_status'],'matched')
    def test_numeric_kv_equivalence(self):
        p=project();p['defects'][0]['context']['kv']='10.0';self.assertEqual(compare(p)['comparisons'][0]['condition_status'],'matched')
    def test_condition_mismatch(self):
        for k,v in [('kv','15'),('substrate','Si'),('coating','Carbon'),('stage',STAGES[2])]:
            p=project();p['defects'][0]['context'][k]=v
            with self.subTest(k=k):self.assertEqual(compare(p)['comparisons'][0]['condition_status'],'mismatch')
    def test_unknown_conditions_not_matched(self):
        p=project();p['normal']['context']['kv']='';self.assertEqual(compare(p)['comparisons'][0]['condition_status'],'incomplete')
    def test_atomic_only_raw_missing(self):
        r=compare(project(sample('n',{'Si':1,'O':2},'norm_atomic'),[sample('d',{'Si':1,'O':2},'norm_atomic')]))
        self.assertIsNone(pair(r,'Si')['raw']['normal']);self.assertIsNone(pair(r,'Si')['raw']['delta']);self.assertEqual(pair(r,'Si')['mass']['delta'],0)
    def test_mixed_basis(self):
        p=project();p['defects'][0]=sample('d',{'Si':80,'O':20},'norm_mass');c=compare(p)['comparisons'][0]
        self.assertEqual(c['rows'][0]['mass']['delta'],0);self.assertTrue(any('기준이 다릅니다' in x for x in c['warnings']))
    def test_inconsistent_columns_flagged(self):
        p=project();s=p['defects'][0];s['mode']='advanced';s['basis']='mass';s['rows'][0]['norm_mass']=10;s['rows'][1]['norm_mass']=90
        c=compare(p)['comparisons'][0];self.assertTrue(c['analysis']['input']['critical']);self.assertTrue(any('입력 검토' in x for x in c['warnings']))
    def test_partial_column_rejected(self):
        p=project();p['defects'][0]['mode']='advanced';p['defects'][0]['rows'][0]['norm_mass']=70
        with self.assertRaisesRegex(InputError,'일부만'):compare(p)
    def test_exclusion_never_changes_pair(self):
        p=project();p['defects'][0]['context']['exclude']='O';c=compare(p)['comparisons'][0]
        self.assertEqual(next(r for r in c['rows'] if r['element']=='Si')['mass']['delta'],-10);self.assertTrue(any('제외 가정' in x for x in c['warnings']))
    def test_duplicate_element_rejected(self):
        p=project();p['defects'][0]['rows'].append({'element':'Silicon','mass':4})
        with self.assertRaisesRegex(InputError,'중복'):compare(p)
    def test_names_aliases(self):
        p=project();p['normal']['rows'][0]['element']='규소';p['defects'][0]['rows'][0]['element']='Silicon';self.assertEqual(pair(compare(p),'Si')['mass']['delta'],-10)
    def test_same_sample_names_allowed(self):
        p=project();p['defects'][0]['context']['sample']='normal';self.assertEqual(len(compare(p)['comparisons']),1)
    def test_csv_values_and_missing(self):
        r=compare(project(defects=[sample('d',{'Fe':100})]));rows=list(csv.reader(io.StringIO(export_comparison_csv(r).lstrip('\ufeff'))))
        fe=next(row for row in rows if len(row)==13 and row[2]=='Fe');self.assertEqual(fe[7],'');self.assertEqual(fe[9],'');self.assertEqual(float(fe[8]),100)
    def test_export_safe_names(self):
        p=project();p['defects'][0]['context']['sample']='<script>alert(1)</script>';r=compare(p);h=export_comparison_html(r)
        self.assertNotIn('<script>',h);self.assertIn('&lt;script&gt;',h)
        p['defects'][0]['context']['sample']='=cmd()';r=compare(p);self.assertIn("'=cmd()",export_comparison_csv(r))
    def test_exports_include_all_samples(self):
        r=compare(project(defects=[sample('d1',{'Fe':100}),sample('d2',{'Cu':100})]));h=export_comparison_html(r);c=export_comparison_csv(r)
        for name in ['normal','d1','d2']:self.assertIn(name,h);self.assertIn(name,c)
        self.assertIn('원본 입력',h);self.assertIn('순수 이물',h)
    def test_random_pairs(self):
        rng=random.Random(42)
        for i in range(200):
            a={e:rng.uniform(.001,100) for e in ('Si','O','Fe')};b={e:rng.uniform(.001,100) for e in ('Si','O','Fe')};r=compare(project(sample('n',a),[sample('d',b)]))
            for e in a:self.assertAlmostEqual(pair(r,e)['mass']['delta'],100*b[e]/sum(b.values())-100*a[e]/sum(a.values()),places=8)
            self.assertAlmostEqual(sum(x['mass']['delta'] for x in r['comparisons'][0]['rows']),0,places=8)
            json.dumps(r,allow_nan=False)
    def test_draft_150_rows(self):
        p=project();p['normal']['rows']=[{}]*150;self.assertEqual(len(validate_project(p)['normal']['rows']),150)
        p['normal']['rows'].append({})
        with self.assertRaises(InputError):validate_project(p)

class ComparisonStorageTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.app=Application(self.tmp.name)
    def tearDown(self):self.app.store.close();self.tmp.cleanup()
    def test_save_load_delete_restart(self):
        r=self.app.route('compare',{'project':project()});self.app.route('comparison_save',{'id':r['result_id']});self.app.route('comparison_save',{'id':r['result_id']})
        self.assertEqual(len(self.app.route('comparison_history',{})),1);self.app.store.close();self.app=Application(self.tmp.name)
        p=self.app.route('comparison_load',{'id':r['result_id']});self.assertEqual(p,r['project'])
        self.app.route('comparison_delete',{'id':r['result_id']});self.assertEqual(self.app.route('comparison_history',{}),[])
    def test_legacy_history_isolated(self):
        r=self.app.route('analyze',sample('s',{'Fe':100}));self.app.route('save',{'id':r['result_id']});c=self.app.route('compare',{'project':project()});self.app.route('comparison_save',{'id':c['result_id']})
        self.assertEqual(len(self.app.route('history',{})),1);self.assertEqual(len(self.app.route('comparison_history',{})),1)
    def test_exports_via_api(self):
        r=self.app.route('compare',{'project':project()})
        for f in ('html','csv','json'):
            d=self.app.route('comparison_export',{'id':r['result_id'],'format':f});self.assertTrue(d['content']);self.assertTrue(d['filename'].endswith('.'+f))
    def test_unknown_result(self):
        for act in ('comparison_save','comparison_export','comparison_load'):
            with self.subTest(act=act),self.assertRaises(InputError):self.app.route(act,{'id':'no'})
    def test_custom_reference_available(self):
        r=self.app.route('analyze',sample('s',{'Si':80,'O':20}));self.app.route('reference',{'id':r['result_id'],'name':'CUSTOM QA','provenance':'Synthetic test only'})
        c=self.app.route('compare',{'project':project()});self.assertEqual(c['normal']['candidates'][0]['material']['name'],'CUSTOM QA')
    def test_compare_cache_bounded(self):
        first=self.app.route('compare',{'project':project()})
        for _ in range(20):self.app.route('compare',{'project':project()})
        self.assertEqual(len(self.app.comparisons),20)
        with self.assertRaises(InputError):self.app.route('comparison_save',{'id':first['result_id']})
    def test_existing_v1_database_preserved(self):
        r=self.app.route('analyze',sample('old',{'Cu':100}));r['version']='1.1.0';self.app.store.save(r)
        ref=self.app.store.reference(r,'기존 자재','v1 migration fixture')
        self.app.store.db.execute('DROP TABLE comparisons');self.app.store.db.commit();self.app.store.close()
        self.app=Application(self.tmp.name)
        self.assertEqual(self.app.store.history()[0],r);self.assertEqual(self.app.store.refs()[0],ref)
        new=self.app.route('compare',{'project':project()});self.app.route('comparison_save',{'id':new['result_id']})
        self.assertEqual(self.app.store.history()[0],r)

if __name__=='__main__':unittest.main()
