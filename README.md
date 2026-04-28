# ZIP → PDF

ZIP 파일 안의 HTML 문서를 PDF로 변환하는 Python GUI 프로그램.
Headless Chromium(Playwright)으로 렌더링하므로 JS·CSS·프레임 기반의 복잡한 HTML(예: JDK 공식 문서)도 충실하게 변환됩니다.

## 요구 사항

- Python 3.10+
- macOS / Linux / Windows
- 의존 패키지: `playwright`, `pypdf`

## 설치

```bash
pip install playwright pypdf
playwright install chromium
```

> `playwright install chromium`은 Headless Chromium 바이너리를 한 번만 받아둡니다.

## 실행

```bash
python3 zip2pdf.py
```

## 사용법

1. **ZIP file**: 변환할 ZIP 파일 선택. 선택 즉시 안의 HTML 개수가 로그에 표시됩니다.
2. **Output PDF**: 저장할 PDF 경로. ZIP을 고르면 같은 이름의 `.pdf`로 자동 채워집니다.
3. **Mode**: 변환 방식 선택
   - **Merge all HTML files into one PDF**: ZIP 안의 모든 HTML을 하나의 PDF로 병합
   - **Single HTML file only**: 드롭다운에서 하나의 HTML만 선택해 변환
4. **Convert** 버튼 클릭. 진행률 바 + 실시간 로그가 표시됩니다.

### Mode 1 — Merge all

전체 HTML을 정렬된 순서(`index.html`이 맨 앞)로 PDF로 만들어 하나로 합칩니다.

JDK 문서처럼 HTML이 수만 개인 경우 ZIP 전체를 병합하면 비현실적으로 오래 걸리고 PDF가 거대해집니다. 이때 **Subfolder filter**로 범위를 좁힙니다.

#### Subfolder filter 사용 예

ZIP 내부 구조 예시:

```
docs/
├── index.html
├── api/
│   ├── index.html
│   ├── java.base/
│   ├── java.sql/
│   └── java.net.http/
└── specs/
    ├── jls/
    └── jvms/
```

| 입력값 | 변환 대상 |
|---|---|
| (빈칸) | ZIP 전체 HTML |
| `docs/api/java.base` | `java.base` 모듈 문서만 |
| `docs/api` | 전체 API 레퍼런스 |
| `docs/specs/jls` | Java Language Spec만 |

ZIP 내부를 미리 살펴보려면:

```bash
unzip -l your-archive.zip | head -50
```

### Mode 2 — Single HTML

ZIP을 선택하면 콤보박스에 안의 HTML 목록이 채워집니다(`index.html` 우선). 하나를 골라 단일 PDF로 출력합니다.

## 출력 형식

- 페이지 크기: A4
- 여백: 상하좌우 1cm
- 배경 인쇄(`print_background`): on
- 페이지 로드 대기: `networkidle` (60초 타임아웃, 실패 시 `load`로 폴백)

## 동작 원리

1. ZIP을 임시 폴더에 압축 해제
2. 모드에 따라 변환 대상 HTML 파일 목록 결정
3. Headless Chromium으로 각 HTML을 `file://` URL로 열어 PDF로 출력
4. 여러 개면 `pypdf`로 단일 PDF로 병합
5. 임시 폴더 정리

## 주의 사항

- 매우 큰 ZIP(JDK 전체 문서 등)을 통째로 병합하면 시간이 매우 오래 걸리고, 결과 PDF가 수 GB가 될 수 있습니다. **Subfolder filter** 또는 **Single 모드**를 적극 활용하세요.
- 외부 리소스(원격 CSS·이미지)에 의존하는 페이지는 네트워크 환경에 따라 렌더링이 달라질 수 있습니다.
- ZIP 내부 일부 HTML이 깨져 있어도 해당 파일만 건너뛰고 나머지를 계속 변환합니다(로그에 `! Skipped`로 기록).

## 파일

- `zip2pdf.py` — 메인 GUI 스크립트
- `README.md` — 이 문서
