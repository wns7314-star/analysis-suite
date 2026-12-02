# AnalysisSuite v1.6.0

Windows x64용 분석 결과 통합 프로그램입니다. 분석 건에 시료와 입력 파일을 등록한 뒤 왼쪽에서 도구를 선택하면 오른쪽 작업 화면이 바뀝니다. 저장한 결과는 해당 분석 건에서 다시 열 수 있습니다.

| 도구 | 소스 경로 | 작업 |
| --- | --- | --- |
| 이미지 Excel 정리 | `modules/image` | 이미지를 시료와 위치별로 정리해 Excel로 내보내기 |
| FIB/SEM OCR | `modules/ocr` | 이미지에 표기된 측정값을 읽고 검토한 뒤 Excel로 내보내기 |
| EDS Assistant | `modules/eds` | 원소 조성과 물질 후보 검토 |
| FIB/SEM 직접 측정 | `modules/metrology` | 이미지별 스케일 바를 보정하고 길이와 각도 측정 |
| 정상부·불량부 비교 | `modules/comparison` | 정상부와 불량부 이미지의 보정된 측정값 비교 |
| 측정 데이터 분석 | `modules/statistics_tool` | DIDOV 단계별 데이터 진단, 통계, 시각화 |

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
- **측정 데이터 분석(DIDOV)**: 기본은 로컬 해석입니다. `승인 모델에 집계 요약 전달`을 직접 켜고 관리자가 `ANALYSISSUITE_AI_URL`(HTTPS)·`ANALYSISSUITE_AI_MODEL`을 설정한 경우에만 N·효과·p값·신뢰구간 4개 집계값을 보냅니다. 원본 데이터·질문 문구는 보내지 않습니다.

## 검증과 도구 추가

- 빌드 후 통합 검사를 다시 실행하려면 빌드 폴더의 `CHECK_WINDOWS.cmd`를 실행합니다. 검사 로그는 `%LOCALAPPDATA%\AnalysisSuite\selfcheck.txt`에 있습니다.
- 기존 세 도구의 회귀 검사는 소스 폴더에서 `dist\AnalysisSuite\runtime\python.exe tools\test_modules.py`로 실행합니다. 원본 사진을 사용하는 OCR 검사 3개는 해당 사진이 없으면 건너뜁니다.
- 직접 측정·정상부 비교·DIDOV의 테스트와 합성 예시는 `checks/` 아래에 있습니다. DIDOV 예시 생성 코드는 `checks/samples/DIDOV/generate.py`입니다.
- 메인 화면과 분석 건 관리는 `suite/`, 진입점은 `start.py`입니다. 도구 확장 규격은 [모듈 추가](모듈_추가.md), 전체 파일 경로는 [소스 목록](SOURCE_FILES.txt)을 참고하세요.

기준 배포본 SHA-256은 `67688f60c9974d3f33d8ebcd7a655ebb0d71d2aac2482fc6779fe9d2fd27c29c`입니다. 배포본에서 가져온 앱 소스, 테스트, UI 자산, 사용 안내 77개를 배포본 내부 파일 해시와 대조했습니다.
