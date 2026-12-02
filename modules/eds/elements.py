"""CIAAW abridged standard atomic weights (2024); names are UI labels."""
_DATA = '''H|수소|Hydrogen|1.0080
He|헬륨|Helium|4.0026
Li|리튬|Lithium|6.94
Be|베릴륨|Beryllium|9.0122
B|붕소|Boron|10.81
C|탄소|Carbon|12.011
N|질소|Nitrogen|14.007
O|산소|Oxygen|15.999
F|플루오린(불소)|Fluorine|18.998
Ne|네온|Neon|20.180
Na|소듐(나트륨)|Sodium|22.990
Mg|마그네슘|Magnesium|24.305
Al|알루미늄|Aluminium|26.982
Si|규소(실리콘)|Silicon|28.085
P|인|Phosphorus|30.974
S|황|Sulfur|32.06
Cl|염소|Chlorine|35.45
Ar|아르곤|Argon|39.95
K|포타슘(칼륨)|Potassium|39.098
Ca|칼슘|Calcium|40.078
Sc|스칸듐|Scandium|44.956
Ti|타이타늄(티타늄)|Titanium|47.867
V|바나듐|Vanadium|50.942
Cr|크로뮴(크롬)|Chromium|51.996
Mn|망가니즈(망간)|Manganese|54.938
Fe|철|Iron|55.845
Co|코발트|Cobalt|58.933
Ni|니켈|Nickel|58.693
Cu|구리|Copper|63.546
Zn|아연|Zinc|65.38
Ga|갈륨|Gallium|69.723
Ge|저마늄(게르마늄)|Germanium|72.630
As|비소|Arsenic|74.922
Se|셀레늄|Selenium|78.971
Br|브로민(브롬)|Bromine|79.904
Kr|크립톤|Krypton|83.798
Rb|루비듐|Rubidium|85.468
Sr|스트론튬|Strontium|87.62
Y|이트륨|Yttrium|88.906
Zr|지르코늄|Zirconium|91.222
Nb|나이오븀(니오븀)|Niobium|92.906
Mo|몰리브데넘(몰리브덴)|Molybdenum|95.95
Ru|루테늄|Ruthenium|101.07
Rh|로듐|Rhodium|102.91
Pd|팔라듐|Palladium|106.42
Ag|은|Silver|107.87
Cd|카드뮴|Cadmium|112.41
In|인듐|Indium|114.82
Sn|주석|Tin|118.71
Sb|안티모니|Antimony|121.76
Te|텔루륨|Tellurium|127.60
I|아이오딘(요오드)|Iodine|126.90
Xe|제논|Xenon|131.29
Cs|세슘|Caesium|132.91
Ba|바륨|Barium|137.33
La|란타넘(란탄)|Lanthanum|138.91
Ce|세륨|Cerium|140.12
Pr|프라세오디뮴|Praseodymium|140.91
Nd|네오디뮴|Neodymium|144.24
Sm|사마륨|Samarium|150.36
Eu|유로퓸|Europium|151.96
Gd|가돌리늄|Gadolinium|157.25
Tb|터븀|Terbium|158.93
Dy|디스프로슘|Dysprosium|162.50
Ho|홀뮴|Holmium|164.93
Er|어븀|Erbium|167.26
Tm|툴륨|Thulium|168.93
Yb|이터븀|Ytterbium|173.05
Lu|루테튬|Lutetium|174.97
Hf|하프늄|Hafnium|178.49
Ta|탄탈럼|Tantalum|180.95
W|텅스텐|Tungsten|183.84
Re|레늄|Rhenium|186.21
Os|오스뮴|Osmium|190.23
Ir|이리듐|Iridium|192.22
Pt|백금|Platinum|195.08
Au|금|Gold|196.97
Hg|수은|Mercury|200.59
Tl|탈륨|Thallium|204.38
Pb|납|Lead|207.2
Bi|비스무트|Bismuth|208.98
Th|토륨|Thorium|232.04
Pa|프로트악티늄|Protactinium|231.04
U|우라늄|Uranium|238.03'''
ELEMENTS = [dict(symbol=s,ko=k,en=e,weight=float(w),supported=s not in ('H','He'),label=f'{s} · {k} / {e}') for s,k,e,w in (r.split('|') for r in _DATA.splitlines())]
WEIGHTS = {e['symbol']:e['weight'] for e in ELEMENTS}
ALIASES = {}
for e in ELEMENTS:
 for alias in (e['symbol'],e['en'],e['ko'],e['ko'].split('(')[0],e['label']): ALIASES[alias.casefold()] = e['symbol']
 if '(' in e['ko']: ALIASES[e['ko'].split('(')[1].rstrip(')').casefold()] = e['symbol']
ALIASES.update(aluminum='Al',sulphur='S',cesium='Cs')
def symbol(value):
 if not isinstance(value,str): raise ValueError('원소는 기호 또는 이름으로 선택해 주세요.')
 result=ALIASES.get(value.strip().casefold())
 if not result: raise ValueError(f'등록되지 않은 원소: {value[:50]}')
 if result in ('H','He'): raise ValueError('H·He는 일반적인 EDS 정량 대상이 아니므로 입력할 수 없습니다.')
 return result

def normalize(values):
 total=sum(values.values())
 if not total>0: raise ValueError('성분값의 합은 0보다 커야 합니다.')
 return {k:v/total*100 for k,v in values.items()}

def mass_to_atomic(mass): return normalize({e:v/WEIGHTS[e] for e,v in mass.items()})
def atomic_to_mass(atomic): return normalize({e:v*WEIGHTS[e] for e,v in atomic.items()})
