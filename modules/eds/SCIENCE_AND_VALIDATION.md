# 계산 원리와 과학적 검증 범위

버전 1.1.0 · 2026-10-13

## 제작 가능 여부

요청한 입력·합계·환산·후보 순위·공정 점검·Trend·GUI·Windows 배포 패키지 기능은 구현 가능합니다. 다만 EDS 정량표만으로 임의의 실제 이물질이나 발생원을 유일하게 역추론하는 것은 불가능한 경우가 많습니다. 이 앱은 명시적인 조성 기준과 비교하는 설명 가능한 보조 도구이며, 검증된 분류 AI 또는 물질 식별 장비를 대체하지 않습니다.

## 입력과 환산

입력 중 사용자가 선택한 하나의 완성된 농도 열을 비교 기준으로 사용합니다. 자동 기준은 Norm. mass, Mass, Norm. atomic 순입니다. 간편 모드는 항상 Mass를 사용하고 자동 계산된 두 열은 독립 입력으로 취급하지 않습니다.

질량분율을 w, 원자량을 A라고 하면 원자분율은 `a_i = (w_i/A_i) / Σ(w_j/A_j)`입니다. 원자분율에서 질량분율로 변환할 때는 `w_i = (a_i×A_i) / Σ(a_j×A_j)`를 사용합니다. 화면은 분율에 100을 곱한 퍼센트입니다.

원자량은 CIAAW 2024 abridged standard atomic weights의 대표값을 사용합니다. 동위원소 조성이 특수한 시료는 별도 검토가 필요합니다. H/He는 일반 EDS 입력에서 제외합니다. 유기물 비교용 화학식은 H를 제거하고 검출 가능한 원소 기준으로 재정규화합니다.

## 조성 점수

`S = max(0, 100 − 0.5 × Σ|측정 wt% − 기준 wt%|)`

원소 집합의 합집합에 대해 계산하며 기준에 없는 원소나 시료에 없는 원소도 차이에 반영합니다. 비교 기준 중 1 wt% 이상인 원소를 필수 원소로 지정하고, 시료에서 누락/0이면 최종 점수를 최대 49.9로 제한합니다. 미검출이 실제 부재를 뜻하지 않을 수 있으므로 검출한계와 누락 원소를 함께 검토해야 합니다. 양수 미량만 있는 경우에는 이 부재 상한이 적용되지 않습니다.

- 입력 일관성 문제가 있으면 **입력 검토 필요**.
- 상위 점수 <75 또는 필수 원소 누락이면 **판정 보류 · 혼합물/DB 외 가능**.
- 1위와 2위 점수 차 <5면 **복수 후보 · 추가 분석 필요**.
- 그 외는 **조성 후보 · 확정 아님**.

75점, 5점 차, 필수 원소 1 wt%, 부재 상한 49.9는 개발자가 설정한 검토 기준이며 정확도·민감도·특이도로 보정한 기준이 아닙니다. 균등 원소별 절대 차이를 사용하므로 검출 불확도 가중치나 검출기별 보정이 없습니다. 사용자 자재를 더 등록하면 순위와 점수 차가 바뀔 수 있습니다.

## 입력 점검 문턱

- 정규화 합계 100%에서 0.5%p 초과 차이: 재정규화 안내.
- 정규화 합계 차이 10%p 초과: 입력 검토 필요.
- 여러 열을 질량%로 환산한 최대 차이 2%p 초과: 입력 검토 필요.
- 원본 Mass 합계 95–105% 밖: 합계 확인 안내. 자동 불합격 기준 아님.
- 공정 점검 가설의 원소 존재 기준: 입력 정규화 질량 0.5 wt% 이상. **장비 검출한계를 의미하지 않는 UI 점검 문턱**.

이 문턱들은 장비 성능 규격이나 산업 표준이 아닙니다. 회사 장비·시료와 표준시편으로 검증한 후 조정해야 합니다.

## 기본 DB와 디스플레이 공정 연결

기본 60개 기준은 다음 유형으로 구분해 표시합니다.

1. 화학양론적 산화물·질화물·염 등의 이론 조성.
2. 순원소를 비교 기준으로 둔 주성분 후보. 금속 결합 상태나 순도를 뜻하지 않음.
3. ITO/IZO·합금·일반 유리 등의 명시적인 예시 조성. 실제 제품 규격이 아님.
4. H 제외 반복단위로 비교하는 유기물 유사 조성. 수지 식별값이 아님.
5. 사용자가 출처를 입력하여 추가하는 실측 자재 기준. 기본 패키지에는 사용자 기준 없음.

공개 제조사 자료는 **자재가 사용되는 분야와 후보군**의 근거입니다. 제조사의 실제 조성 수치나 해당 이물의 발생원이라는 근거로 사용하지 않습니다. 프로그램의 구체적인 점검 위치·확인 순서는 공학적 추론이며 현장 공정/자재 목록으로 검증해야 합니다. 어느 디스플레이 회사의 비공개 레시피·자재 코드도 포함하지 않았습니다.

- JX 자료: LCD/OLED 투명전극용 TCO, ITO/IZO의 용도 근거. 앱의 90:10 예시는 제품 조성값으로 인용한 것이 아님.
- Corning 자료: 디스플레이 기판의 알칼리토 붕알루미노규산염 유리계라는 근거. 소다석회유리를 TFT 기판으로 단정하지 않도록 안내. 특정 유리 제품을 식별하는 조성 DB는 아님.
- Dexerials 자료: ACF 도전입자 중 고분자 코어 위 Au/Ni 또는 Ni 도금 사례와 디스플레이 접합 용도. Ni/Au/C 검출만으로 ACF를 확정할 수 없음.
- Nitto 자료: OLED/LCD 편광필름 용도. C/O 비율만으로 편광필름 종류나 해당 제조사 제품을 식별할 수 없음.

## 제외 가정, 공정 정보, Trend

선택 공정은 점수에 반영하지 않으며 점검 후보의 관련성 안내에만 사용합니다. 공정 입력에 맞추기 위해 조성상 맞지 않는 물질을 우선하지 않습니다.

원소 제외는 사용자가 선택한 가정입니다. 제외한 나머지 값을 재정규화해 별도 순위를 계산하고 원본은 유지합니다. 실제 기판/코팅의 상호작용부피 기여도를 계산하거나 스펙트럼을 차감하는 기능이 아닙니다.

Trend는 저장 순서에 따른 원소 wt% 그래프입니다. 같은 공정·설비·kV·기판·코팅 조건으로 묶고 미측정 원소는 0으로 치환하지 않습니다. 시간적 인과, 불량률, 공정 능력지수, 통계적 관리한계는 계산하지 않습니다. 한 건의 조성 비교 차트는 시간 Trend와 구분합니다.

## 현장 정확도 검증 계획

소프트웨어 테스트는 물질 식별 성능을 증명하지 않습니다. 알려진 기준과 같은 데이터를 넣는 테스트는 환산·비교·UI 구현을 확인할 뿐입니다.

현장 적용에는 다음 데이터가 필요합니다: 정체가 다른 방법으로 확인된 실제 자재·이물, 같은 조건의 정상 기판·코팅, 원 스펙트럼과 가속전압/측정 위치, 반복측정, 단일물질/혼합물/DB 외 물질을 포함한 미지 시료.

기준 등록용 데이터와 검증용 시료를 분리하고, 시료명을 가린 평가를 수행하세요. Top-1/Top-3 후보 포함률, 판정 보류율, DB 외 시료의 오판정률, 공정/장비/입자 크기별 결과를 평가해야 합니다. 데이터가 없으므로 이 패키지는 이러한 정확도 숫자를 제공하지 않습니다.

## 공개 1차 자료

다음 자료를 2026-10-13에 확인했습니다. 직접 인용 대신 용도와 한계를 요약했습니다.

- CIAAW, Abridged Standard Atomic Weights 2024: https://www.ciaaw.org/abridged-atomic-weights.htm
- JEOL, Energy dispersive X-ray spectroscopy (EDS): https://www.jeol.com/words/semterms/20121024.013500.php
- JEOL, SXES/EDS 분석 정보 비교: https://www.jeol.com/products/scientific/sem/SXES.php
- JX Advanced Metals, Sputtering Targets for Transparent Conductive Films: https://www.jx-nmm.com/english/products/sputtering/display_st/
- Corning, Display Glass Products and Technology: https://www.corning.com/worldwide/en/products/display-glass/products.html
- Dexerials, ACF for Chip On Glass: https://www.dexerials.jp/en/products/acf/a7_comp1.html
- Nitto, Polarizing Film NPF: https://form.nitto.com/us/en/products/optical/structure001/
- Oxford Instruments, EDS sample coating: https://www.oxinst.com/blogs/eds-analysis-sample-coating

## 배포 구성의 근거

- Python 3.13.16 release: https://www.python.org/downloads/release/python-31316/
- Python Windows embeddable package: https://docs.python.org/3.13/using/windows.html#the-embeddable-package
- PyPA distlib launcher: https://github.com/pypa/distlib

공식 Python x64 ZIP SHA-256: `97dae5274cc54867065e8d5a3226e48c35017ed332a0fdb0e27d5b5821961297`. 다운로드 바이트를 해당 해시와 대조했습니다. x64 GUI PE 실행기에 상대 경로 런타임 실행 선언과 Python 진입점 ZIP을 붙였습니다. 파일 구조 검증과 Linux에서 이 Python 진입점을 읽어 실행한 GUI 테스트는 Windows PE 프로세스 실행 검증을 대신하지 않습니다.
