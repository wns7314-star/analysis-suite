# AnalysisSuite v1.9.0

Windows x64용 분석 결과 통합 프로그램입니다. 분석 건에 사진·EDS 결과·측정 표를 등록하고, 필요한 도구만 골라 사용합니다. **진행 현황** 화면이 단계별 완료 여부와 다음 할 일을 보여 주고, **통합 보고서 만들기**로 저장된 결과를 Excel 또는 회사 양식 PPT(두괄식: 제목 → 결론 → 목적 → 내용)로 묶습니다.

| 단계 | 도구 | 소스 경로 | 작업 |
| --- | --- | --- | --- |
| 정리 | 이미지 Excel 정리 | `modules/image` | 사진을 파일명 순서로 배치한 사진 대장. 저장된 측정값을 사진 옆에 함께 넣기(선택) |
| 측정 | 측정값 자동 읽기 | `modules/ocr` | 사진에 표시된 치수·각도를 읽고 검토한 뒤 Excel로 저장. 확인 필요 이미지는 직접 측정으로 바로 연결 |
| 측정 | 직접 측정 | `modules/metrology` | 스케일바로 축척을 맞추고 길이·각도·면적 측정 |
| 성분 | EDS 성분 분석 | `modules/eds` | 물질 후보, 정상부·불량부 성분 비교. 원소·함유량 표는 Excel·결과 프로그램에서 표(텍스트)로 복사해 붙여넣거나 CSV로 입력(이미지 캡처 붙여넣기는 지원하지 않음) |
| 비교·판단 | 정상·불량 이미지 비교 | `modules/comparison` | 측정값이 표시된 정상부·불량부 사진 여러 장을 OCR로 읽어 같은 위치 값끼리 순번별 비교(평균·표준편차·Welch t-검정)하고 결론 작성(`group_compare.py`). 같은 위치 두 장은 자동 위치 맞춤 후 겹쳐 보기·밀어 보기·차이 강조와 같은 부분 측정 비교(`pair_compare.py`) |
| 비교·판단 | 측정 데이터 분석 | `modules/statistics_tool` | 화면 안 3단계 사용법(데이터 고르기 → 무엇을 볼지 고르기 → 분석 요청)과 ‘예제로 해보기’. 설정·결과·세부 근거(전문가용, DIDOV 5단계를 한글 하위 탭으로) 3개 탭 |

**시험판 — 현미경 다른 점 찾기(`modules/pattern_compare`)**: 같은 무늬가 반복되는 다른 위치의 정상 사진 여러 장과 불량 사진을 겹쳐 정상과 다르게 보이는 곳의 후보를 표시합니다. 불량 판정이 아니며, 합성 사진으로만 확인했습니다. `align.py`(위치 맞춤) → `detect.py`(정상 모습·흔들리는 폭·후보) → `session.py`(작업 상태·Excel·숫자 요약) → `panel.py`(화면) 순서입니다. 위치가 확실하지 않은 사진의 후보는 ‘확인 필요’로만, 정상으로 덮이지 않은 곳은 ‘보지 못한 곳’으로 표시합니다. 사진은 분석 건 폴더 안에서만 쓰고, 밖으로 전달할 때는 파일 이름이 없는 [숫자 요약 복사]를 씁니다. 위치 맞춤만 따로 보려면 `check_align.py`를 실행합니다. 검사는 `checks/test_pattern_align.py`·`checks/test_pattern_detect.py`입니다.

작업 화면 초기화는 현재 분석 건을 처음 상태로 되돌립니다(`Project.reset_work`: 원본 등록·결과·EDS 이력 비움, 결과와 EDS 이력은 `초기화 전 보관/<날짜>`로 이동, 원본 파일·EDS 자재 기준은 유지). 각 도구의 무거운 라이브러리는 3초 이상 누른 것이 없을 때만 백그라운드에서 미리 불러오고(`suite/warmup.py`), 누르면 멈췄다가 다시 이어 갑니다. 미리 불러온 도구는 처음 열 때도 바로 열립니다. EDS 화면은 PC에 설치된 Microsoft Edge를 앱 모드(주소창 없음, 전용 프로필)로 띄워 작업 영역 안에 붙입니다(`modules/eds/edge_view.py`). 단독 EDS가 Edge로 빨리 열리던 것과 같은 방식이며, 프로그램에 들어 있는 브라우저 엔진(Qt Chromium, 약 200 MB)을 매번 읽고 보안 검사하는 시간이 없습니다. EDS는 열 때 시작합니다(환경 변수 `ANALYSIS_PRELAUNCH=1`이면 라이브러리를 다 불러오고 10초 이상 쉬는 동안 미리 띄워 둠). 창이 0.5초 넘게 답하지 못하면 사용자 설정 폴더의 `반응기록.log`에 시각·길이·화면 종류만 남깁니다(이 PC에만, 파일 이름·경로 없음). Edge가 없거나 붙지 않으면 내장 화면(샌드박스·GPU 끔, `embedded_view.py`)으로 한 번 더 시도하고, 그래도 안 되면 기본 브라우저로 열기를 제공합니다. EDS 상단 오른쪽에 화면 종류와 표시까지 걸린 시간이 나오고, 마우스를 올리면 단계별 시간을 볼 수 있습니다.

**Run · TAT 현황은 별도 프로그램(RunTAT)입니다.** MES 일정 Excel에서 목표 일수를 넘었거나 넘을 것 같은 LOT을 먼저 보여 줍니다. 진입점은 `run_tat.py`, 코드는 `runtat/app/`, 검사는 `checks/test_runtat.py`, 계산 규칙과 손계산 검사는 `runtat/stage0`~`stage2`입니다. `BUILD_RUNTAT.cmd`로 `dist/RunTAT`를 만들고 `RunTAT.exe`를 실행합니다. 메모·열 맞추기는 이전과 같은 `%LOCALAPPDATA%\AnalysisSuite\runtat`을 쓰고, 보고용 그림은 `문서\RunTAT`에 저장합니다. 화면 스타일과 파일 저장 함수(`suite/theme.py`·`core.py`·`boot.py`)만 함께 씁니다.

진행 현황·사진·측정값 대장·Excel 보고서는 `suite/case_results.py`, PPT 보고서는 `suite/case_pptx.py`, 판단 요약 문구는 `modules/statistics_tool/data_verdict.py`에 있습니다.

## Windows 빌드와 실행

1. Windows x64에 CPython 3.12.10 64비트를 설치합니다. 설치 옵션에 Tcl/Tk, pip, Python Launcher를 포함합니다.
2. 소스 폴더에서 `BUILD_WINDOWS.cmd`를 실행합니다. 인터넷 연결과 GUI 데스크톱 세션이 필요합니다.
3. 통합 검사를 통과하면 `dist/AnalysisSuite`가 생성됩니다. 이 폴더에서 `AnalysisSuite.exe`를 실행합니다. 다시 빌드할 때는 `BUILD_WINDOWS.cmd --output dist/AnalysisSuite-next`처럼 새 경로를 지정합니다.
4. 배포할 때는 단일 EXE를 만듭니다: `py -3.12 tools\build_windows.py --zip dist\AnalysisSuite.zip --onefile dist\AnalysisSuite_Windows_x64.exe` (RunTAT는 `--product RunTAT` 추가). 받은 사람은 이 파일 하나만 실행합니다. EXE는 검사한 ZIP을 담고 있다가 처음 실행할 때 `%LOCALAPPDATA%\<프로그램>\program`에 풀고 그곳에서 시작하므로, 문서관리 시스템(U-dock)의 보기용 폴더에서 실행하거나 실행 뒤 파일이 지워져도 됩니다. 실행기는 `tools/onefile_main.cs`(Windows에 들어 있는 C# 컴파일러로 빌드), 확인은 `tools/check_onefile.py`입니다. 사용 안내는 [시작하기](시작하기.html)에 있습니다.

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

## 화면 스타일 출처
- 색·모서리·그림자 값은 [Astryx](https://github.com/meta/astryx) Butter 테마(기본, `ANALYSIS_THEME`로 stone·matcha 선택 가능)(MIT License, Copyright (c) 2026 Meta Platforms, Inc.)의 토큰을 참고했습니다. 코드는 가져오지 않았고 값만 Tk 테마(`suite/theme.py`)와 EDS 화면(`modules/eds/web/astryx.css`)에 옮겼습니다.
