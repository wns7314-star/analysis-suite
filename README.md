# AnalysisSuite v1.8.0

Windows x64용 분석 결과 통합 프로그램입니다. 분석 건에 사진·EDS 결과·측정 표를 등록하고, 필요한 도구만 골라 사용합니다. **진행 현황** 화면이 단계별 완료 여부와 다음 할 일을 보여 주고, **통합 보고서 만들기**로 저장된 결과를 Excel 또는 회사 양식 PPT(두괄식: 제목 → 결론 → 목적 → 내용)로 묶습니다.

| 단계 | 도구 | 소스 경로 | 작업 |
| --- | --- | --- | --- |
| 정리 | 이미지 Excel 정리 | `modules/image` | 사진을 파일명 순서로 배치한 사진 대장. 저장된 측정값을 사진 옆에 함께 넣기(선택) |
| 측정 | 측정값 자동 읽기 | `modules/ocr` | 사진에 표시된 치수·각도를 읽고 검토한 뒤 Excel로 저장. 확인 필요 이미지는 직접 측정으로 바로 연결 |
| 측정 | 직접 측정 | `modules/metrology` | 스케일바로 축척을 맞추고 길이·각도·면적 측정 |
| 성분 | EDS 성분 분석 | `modules/eds` | 물질 후보, 정상부·불량부 성분 비교. 의뢰 결과 PDF의 원소·함유량 표를 캡처해 붙여넣으면 로컬 OCR(`eds_ocr.py`)로 읽어 입력 |
| 비교·판단 | 정상·불량 이미지 비교 | `modules/comparison` | 두 사진을 같은 실제 크기로 비교하고 차이 저장 |
| 비교·판단 | 측정 데이터 분석 | `modules/statistics_tool` | 간단 설정 → 판단 요약(결론·근거·주의·다음 확인). 세부 DIDOV 단계는 고급 설정·상세 탭 |
| 리포트 | 데이터 리포트 | `modules/excel_insight` | 업무 엑셀을 열면 구조를 자동 판단하고 추이·항목 비교·이상값·관계를 문장과 차트로 정리. HTML·Excel·회사 양식 PPT 보고서. 단독 실행 `DataReport.exe` |

### 데이터 리포트 (다른 직무용)

분석 직무가 아닌 사람도 쓸 수 있도록 `DataReport.exe`로 따로 실행됩니다(분석 건 없이, 보고서는 엑셀 파일 옆 `데이터리포트_결과` 폴더). 엑셀 파일을 아이콘 위에 끌어다 놓아도 열립니다.

- 구조 판단: 제목 줄·병합 셀·합계 행/열·빈 행을 건너뛰고, 열마다 날짜·숫자·비율·구분·번호·메모를 판단합니다. 수량·금액은 합계, 단가·점수·비율은 평균으로 묶습니다. ‘1월 | 2월 | …’처럼 기간이 열인 표는 행으로 바꿔 읽습니다. 판단이 틀린 열은 화면에서 바꾸며, 같은 파일·시트에 다시 적용됩니다.
- 분석: 기간별 추이(직전 대비·추세·특정 항목의 튀는 값), 항목별 비중·차이, 이상값, 숫자 열 사이 관계, 두 구분의 교차표, 데이터 품질(빈 칸·형식 오류·코드 중복). 핵심 발견은 최대 5개를 문장으로 보여 줍니다.
- 분석 조건(직접 지정): 보고서 제목·목적, 분석할 행 조건(포함·제외·이상·이하·기간), 중점 지표, 합계/평균, 좋은 방향(개선/악화 표시), 목표 값(달성 여부를 가장 먼저 표시), 날짜 열, 비교 기준 열, 머리글 행. 파일·시트별로 저장되어 다시 적용되고, 모든 보고서에 ‘분석 조건’으로 적힙니다.
- 과장 방지: 평균 비교는 통계 검정(유의수준 1%)을 거치고, 기록 건수나 항목 구성이 달라져 생긴 변화, 값이 흩어져 우연일 수 있는 변화는 문장에 ‘단, …’으로 표시합니다.
- 코드: `insight_data.py`(읽기·구조), `insight_analyze.py`(분석), `insight_charts.py`(차트), `insight_report.py`(HTML·Excel·PPT), `insight_guide.py`(분석 조건), `guide_dialog.py`(분석 조건 창), `panel.py`(화면). 시험용 예제는 `checks/insight_samples.py`.

진행 현황·사진·측정값 대장·Excel 보고서는 `suite/case_results.py`, PPT 보고서는 `suite/case_pptx.py`, 판단 요약 문구는 `modules/statistics_tool/data_verdict.py`에 있습니다.

## Windows 빌드와 실행

1. Windows x64에 CPython 3.12.10 64비트를 설치합니다. 설치 옵션에 Tcl/Tk, pip, Python Launcher를 포함합니다.
2. 소스 폴더에서 `BUILD_WINDOWS.cmd`를 실행합니다. 인터넷 연결과 GUI 데스크톱 세션이 필요합니다.
3. 통합 검사를 통과하면 `dist/AnalysisSuite`가 생성됩니다. 이 폴더에서 `AnalysisSuite.exe`를 실행합니다. 다시 빌드할 때는 `BUILD_WINDOWS.cmd --output dist/AnalysisSuite-next`처럼 새 경로를 지정합니다.
4. 배포할 때는 빌드 폴더 전체를 복사합니다. 사용 안내는 [시작하기](시작하기.html)에 있습니다.

`tools/build_windows.py`는 배포본 런처와 `requirements.txt`의 패키지 버전을 기반으로 Windows 패키지를 다시 만듭니다. 공식 Qt 휠을 설치하므로 배포본 크기는 기존 배포본과 다를 수 있습니다. OCR 도구 단독 PyInstaller 사양은 `modules/ocr/DisplayMeasurementAutomator.spec`입니다.

## 보안·오프라인 원칙

회사 이미지·측정값은 PC 밖으로 나가지 않아야 합니다. 이를 위해 다음을 지킵니다.

- **OCR(RapidOCR)**: RapidOCR 패키지에 포함된 로컬 ONNX 모델만 사용하고, 모델 자동 다운로드는 하지 않습니다. 과거 대화에서 RapidOCR를 보류했던 이유(외부 연결 가능성)는 다음 두 가지로 해소했습니다.
  - ONNX Runtime 원격 진단(텔레메트리)은 Windows에서는 환경변수만으로 꺼지지 않으므로 `onnxruntime.disable_telemetry_events()`를 호출합니다. 끌 수 없으면 OCR을 시작하지 않습니다.
  - `modules/ocr/tests/test_offline_policy.py`는 네트워크를 차단한 상태에서 OCR 판독이 정상 동작하는지 확인합니다.
- **EDS**: 로컬 서버는 `127.0.0.1`에만 열립니다. 참고 문헌 링크는 사용자가 눌렀을 때만 열립니다.
- **측정 데이터 분석(DIDOV)**: 모든 해석을 프로그램 안의 규칙으로 계산합니다. GPT 버전에 있던 선택형 외부 AI 연결 기능은 회사망에서 사용할 수 없어 제거했습니다.

## 검증과 도구 추가

- 빌드 후 통합 검사를 다시 실행하려면 빌드 폴더의 `CHECK_WINDOWS.cmd`를 실행합니다. 검사 로그는 `%LOCALAPPDATA%\AnalysisSuite\selfcheck.txt`에 있습니다.
- 기존 세 도구의 회귀 검사는 소스 폴더에서 `dist\AnalysisSuite\runtime\python.exe tools\test_modules.py`로 실행합니다. 원본 사진을 사용하는 OCR 검사 3개는 해당 사진이 없으면 건너뜁니다.
- 직접 측정·정상부 비교·DIDOV의 테스트와 합성 예시는 `checks/` 아래에 있습니다. DIDOV 예시 생성 코드는 `checks/samples/DIDOV/generate.py`입니다.
- 메인 화면과 분석 건 관리는 `suite/`, 진입점은 `start.py`입니다. 도구 확장 규격은 [모듈 추가](모듈_추가.md), 전체 파일 경로는 [소스 목록](SOURCE_FILES.txt)을 참고하세요.

기준 배포본 SHA-256은 `67688f60c9974d3f33d8ebcd7a655ebb0d71d2aac2482fc6779fe9d2fd27c29c`입니다. 배포본에서 가져온 앱 소스, 테스트, UI 자산, 사용 안내 77개를 배포본 내부 파일 해시와 대조했습니다.
