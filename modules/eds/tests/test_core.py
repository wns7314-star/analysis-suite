import unittest, math, random, tempfile, json, pathlib, sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from elements import *
from materials import builtins,formula_mass,process_hypotheses,STAGES
from eds_engine import *
from storage import Store,export_html,export_csv,csv_safe
from app_server import Application

def rows(comp,key='mass'): return [dict(element=e,**{key:v}) for e,v in comp.items()]
class CoreTests(unittest.TestCase):
 def test_table_keeps_empty_last_cells(self):
  # empty Norm. atomic cells end every row with a tab — also the last row (they were cut off there)
  head='Element\tMass\tNorm. mass\tNorm. atomic\n'
  r=parse_table('\n\n'+head+'Si\t14\t14\t\nO\t8\t8\t\nFe\t26\t26\t\nTe\t52\t52\t\n\n')
  self.assertEqual([(x['element'],x['mass'],x['norm_mass'],x['norm_atomic']) for x in r['rows']],
                   [('Si',14,14,None),('O',8,8,None),('Fe',26,26,None),('Te',52,52,None)])
  self.assertEqual(r['mode'],'advanced')
  # a column read only for some rows is refused with its own reason (not '2열 또는 4열'), nothing is filled in
  with self.assertRaisesRegex(InputError,'일부만 입력'):
   parse_table(head+'Si\t14\t14\t14\nO\t8\t8\t\nFe\t26\t26\t\nTe\t52\t52\t')
  with self.assertRaisesRegex(InputError,'일부만 입력'):
   parse_table(head+'Si\t14\t14\t21\nO\t8\t8\t21\nFe\t26\t26\t20\nTe\t52\t52\t')
 def test_blank_optional_cells_keep_simple_mode(self):
  # only spaces in the Norm. cells (a CSV saved with empty columns): still Element + Mass
  for t in ('Element,Mass,Norm. mass,Norm. atomic\nSi,46.74, , \nO,53.26, , ',
            'Element\tMass\tNorm. mass\tNorm. atomic\nSi\t46.74\t \t \nO\t53.26\t \t '):
   r=parse_table(t)
   self.assertEqual(r['mode'],'simple')
   self.assertEqual([(x['element'],x['mass']) for x in r['rows']],[('Si',46.74),('O',53.26)])
 def test_mass_only_silica(self):
  r=analyze(rows(formula_mass('SiO2')));self.assertEqual(r['candidates'][0]['material']['id'],'SiO2');self.assertEqual(r['candidates'][0]['score'],100);self.assertAlmostEqual(r['input']['atomic']['O'],200/3)
 def test_mass_not100(self):
  r=analyze(rows({'Si':46.74367*.83,'O':53.25633*.83}));self.assertAlmostEqual(r['input']['totals']['mass'],83);self.assertAlmostEqual(sum(r['input']['mass'].values()),100);self.assertGreater(r['candidates'][0]['score'],99.99)
 def test_fullname_aliases(self):
  for a in ['Si','si','SILICON','규소','실리콘','Si · 규소(실리콘) / Silicon']:self.assertEqual(symbol(a),'Si')
  self.assertEqual(symbol('Aluminum'),'Al')
 def test_catalog(self):
  self.assertEqual(len(ELEMENTS),84);self.assertEqual(len(set(e['symbol'] for e in ELEMENTS)),84)
  for e in ELEMENTS:
   if e['supported']: self.assertEqual(symbol(e['label']),e['symbol'])
 def test_h_he_rejected(self):
  for e in ('H','He'):
   with self.assertRaises(InputError):analyze(rows({e:100}))
 def test_unknown_rejected(self):
  with self.assertRaises(InputError): analyze(rows({'Xx':100}))
 def test_duplicate(self):
  with self.assertRaises(InputError): analyze([{'element':'Si','mass':50},{'element':'Silicon','mass':50}])
 def test_empty(self):
  with self.assertRaises(InputError): analyze([])
 def test_blank_rows(self): self.assertEqual(len(analyze([{},*rows({'Fe':100}),{'element':' ','mass':None}])['input']['rows']),1)
 def test_zero_without_element(self):
  with self.assertRaises(InputError):analyze([{'element':'','mass':0},*rows({'Fe':100})])
 def test_zero_sum(self):
  with self.assertRaises(InputError):analyze(rows({'Si':0,'O':0}))
 def test_negative_nan_inf_and_commas(self):
  for bad in [-1,'NaN','Infinity','1,2','<0.01','nan',float('inf'),True,1e8,{},'100%%']:
   with self.subTest(bad=bad):
    with self.assertRaises(InputError):analyze(rows({'Fe':bad}))
 def test_number_syntax(self):
  for v in ('1e2','100 %','+100.0'): self.assertEqual(number(v),100)
 def test_malformed_payload(self):
  for r in ({},[1],None):
   with self.assertRaises(InputError):analyze(r)
 def test_limit_rows(self):
  with self.assertRaises(InputError):analyze([{}]*151)
 def test_missing_value(self):
  with self.assertRaises(InputError):analyze([{'element':'Fe','mass':''}])
 def test_partial_column(self):
  with self.assertRaises(InputError):prepare([{'element':'Si','mass':47,'norm_mass':47},{'element':'O','mass':53}])
 def test_simple_ignores_preview(self):
  r=analyze([{'element':'Fe','mass':90,'norm_atomic':'not a measurement'}]);self.assertIsNone(r['input']['rows'][0]['norm_atomic']);self.assertEqual(r['input']['basis'],'mass')
 def test_atomic_only(self):
  r=analyze(rows({'Si':1/3*100,'O':2/3*100},'norm_atomic'),mode='advanced');self.assertEqual(r['input']['basis'],'norm_atomic');self.assertEqual(r['candidates'][0]['score'],100)
 def test_auto_priority(self):
  p=prepare([{'element':'Si','mass':40,'norm_mass':46.74367},{'element':'O','mass':50,'norm_mass':53.25633}]);self.assertEqual(p['basis'],'norm_mass')
 def test_selected_missing_basis(self):
  with self.assertRaises(InputError):prepare(rows({'Fe':100}),basis='norm_mass')
 def test_normalized_over100_rejected(self):
  with self.assertRaises(InputError):prepare(rows({'Fe':110},'norm_mass'))
 def test_raw_over100_warn(self):
  r=analyze(rows({'Fe':110}));self.assertTrue(any('110.000' in w for w in r['input']['warnings']))
 def test_norm_bad_sum_critical(self):
  r=analyze(rows({'Fe':30},'norm_mass'),mode='advanced');self.assertEqual(r['status'],'입력 검토 필요')
 def test_conflicting_columns(self):
  r=analyze([{'element':'Fe','mass':90,'norm_mass':50},{'element':'Cr','mass':10,'norm_mass':50}],mode='advanced');self.assertTrue(r['input']['critical'])
 def test_consistent_columns(self):
  m=formula_mass('SiO2');a=mass_to_atomic(m);p=prepare([dict(element=e,mass=v,norm_mass=v,norm_atomic=a[e]) for e,v in m.items()]);self.assertFalse(p['critical'])
 def test_conversion_500_random_roundtrips(self):
  rng=random.Random(1234);els=[e for e in WEIGHTS if e not in ('H','He')]
  for _ in range(500):
   comp=normalize({e:rng.uniform(.0001,100) for e in rng.sample(els,rng.randint(1,20))});back=atomic_to_mass(mass_to_atomic(comp))
   for e in comp:self.assertAlmostEqual(comp[e],back[e],places=10)
 def test_known_compounds(self):
  for f in ['Al2O3','NaCl','Si3N4','TiO2','CeO2','BaSO4']:
   with self.subTest(f=f):self.assertEqual(analyze(rows(formula_mass(f)))['candidates'][0]['material']['id'],f)
 def test_ito_igzo_izo(self):
  for mid in ['ITO','IGZO','IZO']:
   mat=next(m for m in builtins() if m['id']==mid);r=analyze(rows(mat['composition']));self.assertEqual(r['candidates'][0]['material']['id'],mid);self.assertEqual(r['candidates'][0]['score'],100)
 def test_organic_ambiguity(self):
  r=analyze(rows(formula_mass('C10H8O4')));self.assertEqual(r['gap'],0);self.assertIn('복수 후보',r['status']);self.assertEqual({c['material']['id'] for c in r['candidates'][:2]},{'PET','PMMA'})
 def test_carbon_not_resin(self):
  r=analyze(rows({'C':100}));self.assertIn('종류 미정',r['candidates'][0]['material']['name'])
 def test_unknown_abstention(self):
  r=analyze(rows({'Os':40,'Re':30,'Ir':30}));self.assertIn('판정 보류',r['status'])
 def test_missing_penalty(self):
  r=rank({'In':100},[next(m for m in builtins() if m['id']=='ITO')]);self.assertLessEqual(r[0]['score'],49.9);self.assertIn('Sn',r[0]['missing'])
 def test_sensitivity_preserves_original(self):
  raw=analyze(demo_rows());r=analyze(demo_rows(),{'exclude':'C'});self.assertEqual(raw['input']['mass'],r['input']['mass']);self.assertEqual(raw['candidates'],r['candidates']);self.assertNotIn('C',r['sensitivity']['mass'])
 def test_exclude_all_or_absent(self):
  for exclude in ['Si O C','Au']:
   with self.assertRaises(InputError):analyze(demo_rows(),{'exclude':exclude})
 def test_stage_does_not_bias(self):
  a=analyze(demo_rows(),{'stage':STAGES[1]});b=analyze(demo_rows(),{'stage':STAGES[6]});self.assertEqual(a['candidates'],b['candidates'])
 def test_glass_hypothesis(self): self.assertTrue(any('기판 유리' in x['title'] for x in process_hypotheses({'Si':40,'O':50,'Al':5,'Ca':5})))
 def test_acf_is_only_hypothesis(self):
  p=process_hypotheses({'Ni':60,'Au':10,'C':30});x=next(p for p in p if 'ACF' in p['title']);self.assertIn('확정이 아닙니다',x['check'])
 def test_coating_substrate_warnings(self):
  r=analyze(rows({'Au':100}),{'substrate':'유리','coating':'Au/Pd'});w=' '.join(r['input']['warnings']);self.assertIn('기판(유리)',w);self.assertIn('코팅',w)
 def test_voltage_validated(self):
  for kv in ['bad',0,101]:
   with self.assertRaises(InputError):analyze(rows({'Fe':100}),{'kv':str(kv)})
 def test_table_2col(self):
  d=parse_table('Element\tMass\nSilicon\t47\nOxygen\t53');self.assertEqual(d['mode'],'simple');self.assertEqual(d['rows'][0]['element'],'Si')
 def test_table_4col_bom(self):
  d=parse_table('\ufeffElement,Mass,Norm Mass,Norm Atomic\nSi,47,47,33.4\nO,53,53,66.6');self.assertEqual(d['mode'],'advanced')
 def test_table_bad_width(self):
  with self.assertRaises(InputError):parse_table('Si,47,47')
 def test_db_validity(self):
  mats=builtins();self.assertEqual(len(mats),60);self.assertEqual(len({m['id'] for m in mats}),60)
  for m in mats:
   self.assertAlmostEqual(sum(m['composition'].values()),100);self.assertTrue(m['origin']);self.assertTrue(m['checks']);self.assertNotIn('H',m['composition'])
 def test_html_escape(self):
  r=analyze(rows({'Fe':100}),{'sample':'<script>alert(1)</script>'});s=export_html(r);self.assertNotIn('<script>',s);self.assertIn('&lt;script&gt;',s)
 def test_csv_formula_escape(self):
  for value in ['=HYPERLINK(1)','+1','@SUM(A1)',' -2']:self.assertTrue(csv_safe(value).startswith("'"))
  r=analyze(rows({'Fe':100}),{'sample':'=1+2'});self.assertIn("'=1+2",export_csv(r));self.assertTrue(export_csv(r).startswith('\ufeff'))
 def test_json_finite(self): json.dumps(analyze(demo_rows()),allow_nan=False)
class StoreTests(unittest.TestCase):
 def setUp(self):self.temp=tempfile.TemporaryDirectory();self.store=Store(self.temp.name);self.r=analyze(demo_rows(),{'sample':'한글 시료'})
 def tearDown(self):self.store.close();self.temp.cleanup()
 def test_persist_reopen(self):
  self.store.save(self.r);self.store.close();self.store=Store(self.temp.name);self.assertEqual(self.store.history()[0],self.r)
 def test_idempotent_save(self):self.store.save(self.r);self.store.save(self.r);self.assertEqual(len(self.store.history()),1)
 def test_delete(self):self.store.save(self.r);self.store.delete(self.r['result_id']);self.assertEqual(self.store.history(),[])
 def test_reference_source_required(self):
  with self.assertRaises(InputError):self.store.reference(self.r,'known','')
 def test_reference_added(self):
  m=self.store.reference(self.r,'자사 검증 유리','TEST-A / FTIR');self.assertEqual(self.store.refs()[0],m);self.assertEqual(m['composition'],self.r['input']['mass'])
 def test_bad_input_reference_rejected(self):
  r=analyze(rows({'Fe':30},'norm_mass'),mode='advanced')
  with self.assertRaises(InputError):self.store.reference(r,'bad','bad')
 def test_reference_condition_warning(self):
  m=self.store.reference(self.r,'자사 A','test');r=analyze(demo_rows(),{'kv':'20'},custom=[m]);self.assertTrue(any('조건이 현재 입력과 다릅니다' in w for w in r['input']['warnings']))
 def test_delete_ref(self):m=self.store.reference(self.r,'a','b');self.store.delete_ref(m['id']);self.assertEqual(self.store.refs(),[])
 def test_unknown_result_cannot_save(self):
  a=Application(self.temp.name)
  try:
   with self.assertRaises(InputError):a.route('save',{'id':'fake'})
  finally:a.store.close()
if __name__=='__main__':unittest.main(verbosity=2)
