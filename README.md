# Quantum Stock Feed

**Quantum Stock Monitor**를 위한 공개 일일 양자주 뉴스 피드 저장소입니다.  
기본 브랜치(`news-feed`)에 정적 JSON 데이터와 한국어 마크다운 브리핑 리포트가 발행됩니다.

> 이 저장소는 피드 산출물 보관 및 공개 배포를 위한 데이터 저장소입니다. 실제 뉴스 수집·요약·검증 파이프라인은 별도 외부 환경에서 실행되어 `news/` 경로를 갱신합니다. 본 저장소의 검증 도구는 **읽기 전용**이며, 기존 피드 파일을 수정하거나 주기적 자동화를 실행하지 않습니다.

---

## 1. 저장소 구조

```text
.
├── news/
│   ├── latest.json                     # 최신 피드 스냅샷 (스키마 버전, 마지막 시도, 기업 목록, 최신 브리핑)
│   ├── archive/
│   │   └── YYYY-MM-DD.json             # 일별 브리핑 JSON 아카이브 (briefing 객체 단독)
│   └── reports/
│       ├── latest.md                   # 최신 한국어 마크다운 브리핑
│       └── archive/
│           └── YYYY-MM-DD.md           # 일별 한국어 마크다운 브리핑 아카이브
├── scripts/
│   └── validate_feed.py                # Python 표준 라이브러리 기반 읽기 전용 무결성 검증 CLI
├── tests/
│   └── test_validate_feed.py           # 검증 도구 단위·통합 테스트 (unittest)
└── README.md
```

---

## 2. 공개 피드 사용법

공개 저장소이므로 GitHub Raw URL로 최신 피드와 일별 아카이브를 직접 조회할 수 있습니다.

- 최신 JSON 피드:  
  `https://raw.githubusercontent.com/gksmf9023/quantum-stock-feed/news-feed/news/latest.json`
- 최신 마크다운 브리핑:  
  `https://raw.githubusercontent.com/gksmf9023/quantum-stock-feed/news-feed/news/reports/latest.md`
- 특정 날짜 JSON 아카이브:  
  `https://raw.githubusercontent.com/gksmf9023/quantum-stock-feed/news-feed/news/archive/YYYY-MM-DD.json`
- 특정 날짜 마크다운 아카이브:  
  `https://raw.githubusercontent.com/gksmf9023/quantum-stock-feed/news-feed/news/reports/archive/YYYY-MM-DD.md`

### Python 조회 예시 (표준 라이브러리)

```python
import json
from urllib.request import urlopen

URL = "https://raw.githubusercontent.com/gksmf9023/quantum-stock-feed/news-feed/news/latest.json"
with urlopen(URL, timeout=10) as resp:
    feed = json.load(resp)

briefing = feed["briefing"]
if briefing:
    print(briefing["report_date"], briefing["status"], len(briefing["items"]))
    for item in briefing["items"]:
        print(f"- [{item['importance']}] {item['headline']}")
```

### 피드 소비 시 참고 사항

- **발행 누락일 처리**: 일부 날짜에는 아카이브 파일이 생성되지 않을 수 있습니다(예: `2026-11-22`, `2026-11-23`, `2026-12-24`). 아카이브 조회 시 HTTP 404를 정상적인 누락으로 처리하고, 최신 기준일은 `news/latest.json`의 `briefing.report_date`를 참조하세요.
- **비상장 기업 티커**: `companies[].ticker`는 `null`일 수 있습니다(예: `psiquantum`).
- **목록 매니페스트 미제공**: 현재 별도의 `index.json` 매니페스트는 없으며, 전체 아카이브 파일 목록은 GitHub Contents API 또는 Git 체크아웃으로 조회합니다.

---

## 3. 모니터링 대상 기업 (`companies`)

`2026-12-28` 기준 7개 기술 분야, 16개 기업을 추적합니다.

| 기술 분야 (마크다운 표 기준) | `company_id` | 기업명 (`name`) | 티커 (`ticker`) |
|---|---|---|---|
| 이온 트랩 / Trapped Ion | `ionq` | IonQ | `IONQ` |
| 이온 트랩 / Trapped Ion | `quantinuum` | Quantinuum | `QNT` |
| 중성 원자 / Neutral Atom | `infleqtion` | Infleqtion | `INFQ` |
| 중성 원자 / Neutral Atom | `pasqal` | Pasqal | `PSQL` |
| 초전도 / Superconducting | `rigetti-computing` | Rigetti Computing | `RGTI` |
| 초전도 / Superconducting | `iqm-quantum-computers` | IQM Quantum Computers | `IQMX` |
| 양자 어닐링 / Optimization 특화 | `d-wave-quantum` | D-Wave Quantum | `QBTS` |
| 광자 / Photonic Quantum | `xanadu` | Xanadu | `XNDU` |
| 광자 / Photonic Quantum | `quantum-computing-inc` | Quantum Computing Inc. | `QUBT` |
| 광자 / Photonic Quantum | `qc-technologies` | Q/C Technologies | `QCLS` |
| 광자 / Photonic Quantum | `psiquantum` | PsiQuantum | `null` |
| 양자 소프트웨어 / 미들웨어 | `horizon-quantum` | Horizon Quantum | `HQ` |
| 양자 보안 / PQC / QRNG / 반도체 보안 | `sealsq` | SEALSQ | `LAES` |
| 양자 보안 / PQC / QRNG / 반도체 보안 | `btq-technologies` | BTQ Technologies | `BTQ` |
| 양자 보안 / PQC / QRNG / 반도체 보안 | `arqit-quantum` | Arqit Quantum | `ARQQ` |
| 양자 보안 / PQC / QRNG / 반도체 보안 | `quantum-emotion` | Quantum eMotion | `QNC` |

---

## 4. JSON 스키마 (`schema_version: 1`)

### 4.1 `news/latest.json` 최상위 구조

| 필드 | 타입 | 설명 |
|---|---|---|
| `schema_version` | `integer` | 스키마 버전. 현재 `1` |
| `last_attempt` | `object \| null` | 마지막 발행 시도 메타데이터 (`at`, `status`, `reason`). 최초 부트스트랩 직후에는 `null`일 수 있음 |
| `companies` | `array<object>` | 모니터링 대상 기업 목록 (`company_id`, `name`, `ticker`) |
| `briefing` | `object \| null` | 최신 브리핑 객체. 아카이브가 존재할 때 최신 `news/archive/YYYY-MM-DD.json`과 동일 |

#### `last_attempt` 객체

| 필드 | 타입 | 설명 |
|---|---|---|
| `at` | `string` (ISO-8601) | 마지막 발행 시도 기록 시각 (현재 데이터는 UTC `+00:00`, 마이크로초 정밀도) |
| `status` | `string` | 마지막 시도 상태 (예: `ready`, `no_updates`, `partial`, 실패 시 에러 상태 가능) |
| `reason` | `string \| null` | 상태 보충 설명 또는 실패 사유 (정상 시 `null`) |

### 4.2 `briefing` 및 `news/archive/YYYY-MM-DD.json`

`news/archive/YYYY-MM-DD.json` 파일은 `latest.json`의 `briefing` 객체만 단독 저장하며 `schema_version`, `last_attempt`, `companies`는 포함하지 않습니다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `report_date` | `string` (`YYYY-MM-DD`) | 브리핑 기준 일자(KST). 아카이브 파일명과 일치 |
| `generated_at` | `string` (ISO-8601) | 브리핑 문서 생성 시각 (타임존 포함, 현재 KST `+09:00`) |
| `window_start` | `string` (ISO-8601) | 뉴스 조사 구간 시작 시각 (타임존 포함, 현재 KST `+09:00`) |
| `window_end` | `string` (ISO-8601) | 뉴스 조사 구간 종료 시각 (타임존 포함, 현재 KST `+09:00`) |
| `status` | `string` | 발행 상태 (`ready`, `no_updates`, `partial`) |
| `checked_company_ids` | `array<string>` | 조사가 정상 완료된 기업 ID 목록 |
| `unavailable_company_ids` | `array<string>` | 조사가 미완료된 기업 ID 목록 (`checked_company_ids`와 서로소) |
| `items` | `array<object>` | 브리핑에 포함된 뉴스 항목 목록 |

### 4.3 `items[]` 및 `sources[]`

| 필드 | 타입 | 설명 |
|---|---|---|
| `items[].id` | `string` | 기사 고유 식별자 (현재 20자리 소문자 16진수 해시) |
| `items[].company_ids` | `array<string>` | 관련 기업 ID 목록 (1개 이상, `checked_company_ids`에 포함되어야 함) |
| `items[].headline` | `string` | 한국어 뉴스 헤드라인 |
| `items[].summary` | `string` | 1차 출처 기반 사실 요약 |
| `items[].analysis` | `string` | 분석자의 해석 및 유의 사항 |
| `items[].importance` | `string` | 중요도 (`high`, `normal`; 검증기는 확장 호환을 위해 `low`도 허용) |
| `items[].sources` | `array<object>` | 1개 이상의 출처 목록 |
| `sources[].title` | `string` | 출처 표시 제목 |
| `sources[].url` | `string` | 원문 절대 URL (`https://` 권장, `http://` 허용 시 경고) |
| `sources[].published_date` | `string` (`YYYY-MM-DD`) | 출처 게시일 (`report_date` 이후의 미래 날짜 불가) |

---

## 5. 발행 상태(`status`)와 시간 필드의 의미

### 5.1 발행 상태 (`briefing.status`)

| `status` | 마크다운 표기 | 의미 및 불변 조건 |
|---|---|---|
| `ready` | `상태: 조사 완료` | 모든 대상 기업 조사가 완료되었고 중요한 신규 뉴스가 1건 이상 존재 (`items >= 1`, `unavailable_company_ids == []`) |
| `no_updates` | `상태: 중요한 신규 뉴스 없음` | 모든 대상 기업 조사가 완료되었으나 중요한 신규 뉴스 없음 (`items == []`, `unavailable_company_ids == []`) |
| `partial` | `상태: 일부 조사 미완료` | 일부 기업의 조사가 완료되지 못함 (`unavailable_company_ids >= 1`, `items`는 0건 이상 가능). 마크다운 상단에 `조사 미완료:` 행이 추가됨 |

### 5.2 시간 필드 의미와 주의 사항

- **`last_attempt.at` vs `briefing.*` 타임존**: 실제 발행 데이터에서 `last_attempt.at`은 UTC(`+00:00`, 마이크로초)로, `briefing`의 `generated_at`·`window_start`·`window_end`는 KST(`+09:00`, 초 단위)로 기록됩니다. 시간 비교 시 반드시 타임존 오프셋을 파싱하여 비교해야 합니다.
- **`window_start` ~ `window_end` 연속성**:
  - 정상 일일 발행 시 이전 브리핑의 `window_end`가 다음 브리핑의 `window_start`로 이어집니다.
  - 발행 누락일이 발생한 뒤 재개되면 조사 구간이 48~72시간 이상으로 확장될 수 있습니다(예: `2026-11-24`, `2026-12-25`).
  - `partial` 상태 이후 미조사 기업을 보완 재수집할 때는 `window_start`가 직전 `window_end`보다 과거로 소급되어 구간 중복이 발생할 수 있습니다(예: `2026-11-11`, `2026-11-12`).
- **`generated_at`과 `window_end`의 차이**:
  - 일반 발행에서는 두 시각이 동일하지만, 재검증·보정 커밋이 발생하면 `generated_at`이 `window_end`와 다를 수 있습니다(예: `2026-12-15`에서 +72초 차이).
  - 따라서 두 시각의 동일성을 필수 제약으로 가정하지 않아야 하며, 검증 도구도 이 차이를 **오류가 아닌 경고**로만 분류합니다.

---

## 6. 읽기 전용 검증 도구 및 테스트 실행 방법

외부 의존성 없이 Python 3 표준 라이브러리만으로 실행됩니다. 모든 검증은 읽기 전용이며 네트워크 요청을 수행하지 않습니다.

### 6.1 피드 무결성 검증 실행

```bash
# 기본 텍스트 리포트 (핵심 오류가 없으면 종료 코드 0, 경고가 있어도 0)
python3 scripts/validate_feed.py

# JSON 형식 출력
python3 scripts/validate_feed.py --json

# 경고(warning)도 실패(종료 코드 1)로 취급
python3 scripts/validate_feed.py --strict-warnings

# 다른 경로의 피드 디렉터리 검증
python3 scripts/validate_feed.py --root /path/to/quantum-stock-feed
```

### 6.2 단위·통합 테스트 실행

```bash
python3 -m unittest discover -s tests -v
```

### 6.3 오류(Error)와 경고(Warning) 분류 기준

| 구분 | 검증 항목 |
|---|---|
| **오류 (Error, exit 1)** | 필수 파일/디렉터리 누락, UTF-8/JSON 파싱 실패, `schema_version != 1`, 필수 키 누락, JSON↔Markdown 아카이브 1:1 쌍 불일치, `latest.json`/`latest.md`와 최신 아카이브 불일치, `report_date`≠파일명, 타임존 누락 또는 `window_start >= window_end`·`generated_at < window_start`, `checked_company_ids`/`unavailable_company_ids` 중복 또는 `companies` 집합 불일치, 미조사·미등록 기업 ID 참조, `status`↔`items`/`unavailable_company_ids` 모순, `headline`/`summary`/`analysis` 누락·`null`, 중복 `item.id`, 비어 있는 `sources`, 잘못된 출처 URL·동일 항목 내 중복 URL·미래 `published_date`, 마크다운 헤더/상태/표 열 개수/기사 헤드라인/출처 URL 누락 |
| **경고 (Warning, 기본 exit 0)** | 아카이브 달력 누락일(`missing_archive_dates`), `partial` 브리핑(`partial_briefing`), 재수집으로 인한 조사 구간 중복(`window_overlap`), 조사 구간 공백(`window_gap`), `generated_at != window_end` 시간 차이(`generated_at_window_end_diff`), 날짜 간 동일 출처 URL 재사용(`duplicate_source_url_across_days`), 비-HTTPS 출처 URL(`non_https_source_url`), 비표준 `item.id` 형식(`unusual_item_id_format`), `last_attempt.status != briefing.status`(`last_attempt_status_mismatch`) |

### 6.4 검증 도구의 한계

- **오프라인 정적 검증**: 외부 출처 URL의 현재 HTTP 접속 가능 여부나 원문 공시 대비 내용의 사실성·번역 품질은 확인하지 않습니다.
- **기업 마스터 변경 시 과거 아카이브 비교**: 아카이브 JSON은 당시 `companies` 스냅샷을 저장하지 않으므로, 향후 `latest.json`의 `companies` 목록이 추가·삭제되면 과거 아카이브에서 기업 집합 불일치 오류가 발생할 수 있습니다.
- **외부 발행 파이프라인 범위 밖**: 이 저장소 밖에서 동작하는 수집·생성·푸시 파이프라인의 스케줄이나 장애 원인은 본 도구로 검증할 수 없습니다.
