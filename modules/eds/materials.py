"""Transparent, nominal composition library. Not a factory-certified fingerprint DB."""
import re
from elements import WEIGHTS, normalize
DB_VERSION='display-2026.10-v1.1'
STAGES=['미지정','TFT · 성막/스퍼터','포토 · 식각/세정','CF · 컬러필터','OLED · 증착/봉지','셀 · 액정/실링','모듈 · 접합/편광판','절단 · 연마','설비 · 이송']
SOURCES={
'ciaaw':('CIAAW 원자량 2024','https://www.ciaaw.org/abridged-atomic-weights.htm'),
'jeol':('JEOL EDS 원리와 한계','https://www.jeol.com/words/semterms/20121024.013500.php'),
'jx':('JX 투명전극 타깃','https://www.jx-nmm.com/english/products/sputtering/display_st/'),
'glass':('Corning 디스플레이 유리','https://www.corning.com/worldwide/en/products/display-glass/products.html'),
'acf':('Dexerials ACF 도전입자','https://www.dexerials.jp/en/products/acf/a7_comp1.html'),
'film':('Nitto 편광필름','https://form.nitto.com/us/en/products/optical/structure001/'),
'coating':('Oxford 시료 코팅과 EDS','https://www.oxinst.com/blogs/eds-analysis-sample-coating')}
def formula_mass(formula):
 parts=re.findall(r'([A-Z][a-z]?)(\d*)',formula)
 if ''.join(e+n for e,n in parts)!=formula: raise ValueError('지원하지 않는 화학식')
 mass={}
 for e,n in parts:
  if e not in WEIGHTS: raise ValueError('알 수 없는 원소')
  if e not in ('H','He'): mass[e]=mass.get(e,0)+WEIGHTS[e]*int(n or 1)
 return normalize(mass)
def mixture(items):
 out={}
 for formula,ratio in items.items():
  for e,v in formula_mass(formula).items(): out[e]=out.get(e,0)+v*ratio
 return normalize(out)
def builtins():
 out=[]
 def add(mid,name,family,comp,kind,origin,stages,checks,source='ciaaw',note=''):
  out.append(dict(id=mid,name=name,family=family,composition=normalize(comp),kind=kind,origin=origin,stages=stages,checks=checks,source=source,note=note,required=[e for e,v in normalize(comp).items() if v>=1]))
 def f(formula,name,family,origin,stages,checks):
  add(formula,name,family,formula_mass(formula),'이론 조성',origin,stages,checks,note=f'{formula} 화학양론; 막 조성·산화상태·결정상은 별도 확인')
 f('SiO2','SiO₂계 절연막 · 실리카 이물','산화물/유리','SiOₓ 막 박리, 실리카 필러·연마재, 유리 성분 혼입', [1,7,8],'정상 유리와 막을 같은 kV로 비교하고 SEM 형상·맵핑을 확인하세요. Si/O만으로 석영·비정질·유리를 구분할 수 없습니다.')
 f('Al2O3','Al₂O₃계 세라믹 · 배리어막','산화물/세라믹','알루미나 부품·연마재, Al 산화층, 봉지 배리어층',[1,4,7,8],'부품 표면과 이물의 Al/O를 비교하세요. 단면/표면 분석 위치를 확인하세요.')
 f('TiO2','TiO₂계 산화물 · 필러','산화물/세라믹','Ti계 막 산화물, 안료·필러 포함 자재',[1,3,8],'Ti/Ba 피크 중첩과 충전재 자재 목록을 확인하세요.')
 for formula,name,origin in [('Fe2O3','철 산화물 유사(Fe₂O₃)','철계 부품의 산화·부식 분진'),('Fe3O4','철 산화물 유사(Fe₃O₄)','철계 부품 산화층'),('Cr2O3','Cr 산화물 유사','Cr계 부품 표면 산화층'),('CuO','Cu 산화물 유사(CuO)','Cu 배선·접점 산화층'),('Cu2O','Cu 산화물 유사(Cu₂O)','Cu 배선·접점 산화층'),('NiO','Ni 산화물 유사','Ni 부품·도금 산화층'),('ZnO','ZnO계 산화물','산화물 막·충전재'),('MgO','MgO계 세라믹','세라믹 부품·필러'),('CaO','Ca–O계 무기물','유리·무기 분진의 일부 성분'),('In2O3','In₂O₃계 전극 산화물','투명전극·타깃 계통'),('SnO2','SnO₂계 전극 산화물','투명전극·Sn 산화물'),('MoO3','Mo 산화물 유사','Mo계 막·부품 산화층'),('WO3','W 산화물 유사','W계 부품·막 산화층'),('ZrO2','ZrO₂계 세라믹','세라믹 부품·연마재'),('CeO2','CeO₂계 연마재','유리 연마 슬러리 계통'),('Y2O3','Y₂O₃계 세라믹 코팅','챔버 부품 코팅 계통')]:
  f(formula,name,'산화물/세라믹',origin,[1,7,8],'원재료 또는 정상 부품의 EDS와 비교하세요. EDS만으로 산화수·결정상을 확정하지 마세요.')
 for formula,name,origin in [('Si3N4','SiNₓ계 절연막 · 패시베이션','SiNₓ 절연·보호막 박리'),('AlN','AlN계 세라믹','질화알루미늄 부품'),('TiN','TiN계 막 · 코팅','질화티타늄 계통'),('SiC','SiC계 세라믹 · 연마재','탄화규소 부품·연마재'),('BN','BN계 세라믹','질화붕소 부품·충전재')]:
  f(formula,name,'질화물/탄화물',origin,[1,8],'N·B·C 경원소 정량의 장비 적합성을 확인하고 정상막과 비교하세요.')
 for formula,name,origin in [('NaCl','Na–Cl계 염 잔사','세정·취급 과정의 이온성 오염'),('KCl','K–Cl계 염 잔사','세정·취급 과정의 이온성 오염'),('CaCO3','Ca–C–O계 무기 필러','필러·외부 분진'),('BaSO4','Ba–S–O계 필러','황산바륨 포함 자재·외부 분진'),('CaF2','Ca–F계 무기물','불소계 반응 잔사·광학 부품'),('MoS2','Mo–S계 윤활재 후보','고체윤활제 포함 설비 자재')]:
  f(formula,name,'염/필러/잔사',origin,[2,6,8],'자재 SDS/성분표와 공정 이력을 대조하세요. 염은 이온 크로마토그래피로 추가 확인할 수 있습니다.')
 for e,origin in {'Si':'Si계 반도체막·기판 성분','Al':'Al 배선·전극·프레임','Fe':'철계 설비·이송 부품','Cr':'Cr계 막·도금·설비 부품','Ni':'Ni 도금·ACF 도전입자·부품','Cu':'Cu 배선·FPC·접점','Zn':'Zn 도금·황동 부품','Mo':'Mo계 배선·타깃·부품','W':'W계 부품·막','Ti':'Ti계 막·부품','Ag':'Ag 전극·페이스트·접합재','Au':'Au 도금·본딩·시료 코팅','Pt':'FIB 보호막·시료 코팅','Sn':'솔더·도금·접합재','In':'In계 전극·접합재'}.items():
  add('metal_'+e,e+' 주성분 · '+origin.split('·')[0],'금속/배선/부품',{e:100},'단원소 기준',origin,[1,6,8],'주성분 후보입니다. 산화·다층막·도금 두께 및 시료 코팅 영향을 확인하세요.',note='순도·합금 등급·금속 결합 상태를 보증하지 않음')
 for mid,name,comp,origin in [('steel','Fe–Cr–Ni계 설비 부품',{'Fe':72,'Cr':18,'Ni':10},'챔버·이송·지그의 스테인리스계 마모 분진'),('brass','Cu–Zn계 황동 부품',{'Cu':70,'Zn':30},'황동 피팅·접점·설비 부품'),('solder','Sn–Ag–Cu계 솔더',{'Sn':96.5,'Ag':3,'Cu':.5},'모듈 접합·PCB 솔더')]:
  add(mid,name,'합금/접합재',comp,'예시 조성',origin,[6,8],'동일 자재 실측값과 비교하세요. 이 기준으로 상용 합금 등급을 판정할 수 없습니다.',note='비율은 비교용 예시이며 실제 자재 사양이 아님')
 add('ITO','ITO계 투명전극 · 타깃','투명전극',mixture({'In2O3':90,'SnO2':10}),'예시 조성','ITO 전극막·스퍼터 타깃·챔버 부착막',[1,4],'In/Sn 비율을 실제 타깃·정상막과 비교하세요. O 정량과 하부막 혼입을 확인하세요.','jx','산화물 질량비 90:10 비교 예시; 실제 제품 조성 아님')
 add('IZO','IZO계 투명전극 · 타깃','투명전극',mixture({'In2O3':90,'ZnO':10}),'예시 조성','IZO 전극막·스퍼터 타깃·챔버 부착막',[1,4],'In/Zn 비율을 자사 타깃과 비교하세요. 혼합 산화물도 같은 성분을 보일 수 있습니다.','jx','산화물 질량비 90:10 비교 예시; JX 상용 조성값이 아님')
 add('IGZO','In–Ga–Zn–O계 산화물 TFT','산화물 반도체',formula_mass('InGaZnO4'),'이론 조성','IGZO계 TFT 활성층·타깃·부착막',[1],'In:Ga:Zn 원자비와 정상막 EDS를 비교하세요. 화학양론·혼합 상태를 별도 확인하세요.',note='양이온 원자비 1:1:1의 비교 기준, 모든 IGZO 조성을 대표하지 않음')
 add('sodalime','Na–Ca–Si–O계 유리 조각','유리',mixture({'SiO2':72,'Na2O':14,'CaO':10,'MgO':3,'Al2O3':1}),'예시 조성','일반 소다석회유리·주변 유리 자재',[7,8],'TFT 기판 유리로 자동 판정하지 마세요. 디스플레이 기판은 다른 유리계가 흔하므로 정상 기판을 실측 등록하세요.','glass','일반 유리의 예시; Corning 제품 조성 또는 자사 기판 기준이 아님')
 for mid,formula,name,origin,stages in [('PDMS','C2H6SiO','실리콘계 실링·접착재 유사','실리콘계 실링·접착재, 이형제·오염',[5,6,8]),('PTFE','C2F4','불소수지계 부품 · 테이프 유사','PTFE계 튜브·씰·테이프',[2,8]),('PET','C10H8O4','C–O계 필름·접착 잔사 (PET 유사)','필름·테이프·접착재·레지스트 등 유기물',[2,3,6]),('PMMA','C5H8O2','C–O계 수지 잔사 (PMMA 유사)','아크릴계 수지·접착재·레지스트 등 유기물',[2,3,6]),('cellulose','C6H10O5','C–O계 섬유·와이퍼 유사','셀룰로오스계 섬유·와이퍼·외부 분진',[2,6,8]),('PVC','C2H3Cl','C–Cl계 수지 잔사 유사','염소 함유 수지·케이블·외부 자재',[6,8]),('PVA','C2H4O','C–O계 편광필름·수지 유사','PVA 등 광학필름·수지·접착재',[6])]:
  add(mid,name,'유기물/필름/접착재',formula_mass(formula),'H 제외 반복단위',origin,stages,'FTIR 또는 Raman과 원자재 스펙트럼을 대조하세요. H를 검출하지 못하므로 EDS만으로 수지명·상품명을 확정할 수 없습니다.',note=f'{formula}에서 H 제외 후 재정규화. PET/PMMA 등은 동일 EDS 지문 가능')
 add('carbon','탄소계 잔사 · 수지 종류 미정','유기물/오염',{'C':100},'단원소 기준','포토레지스트·접착제·유기막·탄화 잔사 또는 카본 테이프',[2,3,4,6],'카본 테이프·코팅·빔 오염을 먼저 확인하고 FTIR/Raman을 추가하세요.',note='흑연·수지·유기오염의 종류를 구분하지 않음')
 return out

def process_hypotheses(mass):
 """Element-presence heuristics; no quantitative similarity or causal probability."""
 present={e for e,v in mass.items() if v>=.5}; cards=[]
 def add(title,why,where,check,source=None): cards.append(dict(title=title,evidence=why,where=where,check=check,source=source))
 if {'Si','O'}<=present:
  if present & {'Al','B','Ca','Sr','Mg','Ba'}:
   add('디스플레이 기판 유리 · 혼합 규산염','Si/O와 유리 관련 성분 동시 검출','기판 에지, 스크라이브·절단·이송부, 분석 하부 기판','정상 기판 EDS와 비교. B 미검출만으로 유리를 배제하지 마세요.','glass')
  else: add('SiOₓ막 · 실리카 · 기판 혼입','Si/O 동시 검출','절연막·보호막, 실리카 필러, 유리 기판','막 두께·kV·SEM 형상 및 정상 기판을 비교하세요.')
 if {'In','Sn'}<=present: add('ITO 전극·타깃 계통','In/Sn 동시 검출','투명전극, 스퍼터 챔버 부착막','O 및 In/Sn 비율을 정상막과 비교하세요.','jx')
 if {'In','Ga','Zn'}<=present: add('IGZO TFT·타깃 계통','In/Ga/Zn 동시 검출','TFT 활성층, 산화물 타깃 계통','각 원소 맵이 동일 입자에 겹치는지 확인하세요.')
 elif {'In','Zn'}<=present: add('IZO 전극·타깃 계통','In/Zn 동시 검출','투명전극, 스퍼터 계통','정상막 비교로 혼합물 가능성을 확인하세요.','jx')
 if {'Ni','Au'}<=present or {'Ni','C'}<=present:
  add('ACF 도전입자 · Ni/Au 도금 계통','Ni와 Au 또는 C 동시 검출','COG/COF/FPC 접합부, 도금 접점','구형 입자·크기·단면의 코어/도금 구조를 확인하세요. 단순 혼합물·코팅도 가능하며 ACF 확정이 아닙니다.','acf')
 if {'Fe','Cr'}<=present: add('스테인리스계 설비 마모','Fe/Cr 동시 검출','지그·챔버·롤러·이송부','Ni/Mo와 부품 실측값, 마찰 흔적을 비교하세요.')
 if 'C' in present and 'O' in present: add('유기 필름 · 접착제 · 포토레지스트 잔사','C/O 검출은 여러 유기물에서 공통','포토·CF·광학필름·모듈 접착부','EDS는 후보군 분류용입니다. FTIR/Raman과 자재 DB로 구분하세요.','film')
 if {'C','Si','O'}<=present: add('실리콘 수지 · 실리카 충전 수지 · 혼합물','C/Si/O 동시 검출','실링재·이형제·접착재 또는 기판/테이프 혼입','Si/O 맵과 FTIR을 확인하세요. PDMS와 혼합 수지를 단정하지 마세요.')
 if 'F' in present: add('불소계 자재 · 식각 잔사','F 검출','튜브·씰·테이프, 식각·세정 계통','C/F와 금속/F 맵, 실제 약액·자재 목록을 비교하세요.')
 return cards
