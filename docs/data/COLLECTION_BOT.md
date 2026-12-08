# 5. 능동 수집 봇 / Active collection bot (Phase 2)

코드: `daemon/kg_collect/` (+ 마이그레이션 `schema/migrations/0003_collection_bot.sql`). Phase 1 데몬 위에서 돈다 — 같은 서비스 DB, 같은 락/체크포인트/비용 상한/실패 큐. 사이트에 게시하지 않고(`SHOW_*` false, `build_data.py` 미실행), main에 직접 쓰지 않는다.

```
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db init          # 마이그레이션 + 타깃/레지스트리/갭 시드
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db cycle --units 80   # 1사이클 (재개 가능)
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db scoreboard    # 실측 스코어보드(JSON)
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold <file>   # 손라벨 골드 채점
```

## 구성 / Components
| 모듈 | 역할 |
|---|---|
| `discover.py` | 타깃 리스트 기반 발굴, 6개 경로: ①키워드 조합 검색(Bing News RSS) ②공식 디렉터리 ③sitemap/RSS/페이지네이션 ④엔티티 후속(새로 나온 이름) ⑤공식 사이트→SNS→예약→첨부 ⑥빈 필드 역검색. 관련도·깊이·예산 상한, 크롬 호스트(언어/후원 링크 등) 제외 |
| `evaluate.py` | 새 도메인 시험 수집 후 relevance .30 / novelty .20 / extractability .25 / originality .15 / permission .10 가중 점수. ≥0.50 + 문서 2개 + 추출 1개면 승격, <0.30 강등 → 레지스트리 성장(`sources/registry.discovered.yaml`) |
| `fetch.py`, `net.py`, `rawstore.py`, `docs_ocr.py` | HTTP로 API/피드·HTML/JSON-LD 읽기. 브라우저가 필요한 JS 셸은 보류. 페이지네이션·표·PDF(pdftotext→OCR)·이미지 OCR(tesseract kor+eng). raw ref·hash·fetched_at·extractor version 기록. 200이어도 로그인 페이지/빈 본문은 실패. 한국 언론사에만 robots.txt와 ≥5초(또는 더 긴 Crawl-delay) 적용. 모든 호스트는 동시 요청 1건, 접근 거부·로그인 벽·챌린지 응답 시 실행 범위에서 정지 |
| `extract.py`, `resolve.py` | 규칙 우선 추출(경력/재직 주장/오픈/이전/폐업/메뉴/협업)과 인식 상태(fact/claim/inference/unverified). 게스트 이벤트≠재직, 코워킹≠멘토십. 엔티티 해석은 **정규화 별칭 정확 일치만**; 동명이인은 레스토랑 문맥이 있을 때만, 아니면 `homonym_unresolved`. 새 이름은 `candidate` 타깃 |
| `gaps.py` | 필수 필드(식당: chef/opened/status_recent, 셰프: origin_kitchen/current_employer)의 빈칸 → 작업. 분류 `not_extracted / absent_in_source / inaccessible / conflict`. AI로 채우지 않음 |
| `scheduler.py` | backfill .35 / discovery .40 / refresh .25 예산 분리(discovery 하한 .30 예약). 우선순위 = novelty + gap + urgency + quality − cost − dup − fail (+ 구조화 경로 보너스). 변동 필드 1일/안정 14일 주기 |
| `apply.py` | claim/fact만 서비스 데이터에 반영. inference/unverified는 반영 안 함. 이전 vs 새 소속 변화는 `field_history` + change 이벤트 |
| `gold.py`, `scoreboard.py` | 정밀도/재현율/F1, 인식 상태 정확도, 거짓 병합률, 스코어보드 |

레이어: raw(git 밖 content-addressed) → extraction → labels → service data.

## 증거: 합성 vs 실측 (정직하게)
**합성 세계(`tests/collect_world.py`, 오프라인·결정적) — 인수 테스트 9개, `tests/test_collect_acceptance.py`:** 초기 목록에 없던 소스·타깃 발굴, 다중 페이지 + PDF + 이미지 수집, 근거 있는 갭 해소, 멱등 재실행, 이전 vs 새 소속 변화 감지, 망가진 추출기 감지(`extractor_alert`), 체크포인트 재개.
**실측(2026-10-27 KST, 실제 웹):** 위 합성 항목 중 **소속 변화 감지·추출기 경고는 실제 데이터로 입증하지 못했다**(몇 시간 안에 실제 소속이 바뀌지 않음) — 합성 데모일 뿐이다. 실제 PDF/이미지 소스도 실사이트에서는 아직 못 찾았다.

### 실측 스코어보드 (`data_store/runs/score_final.json`, git 밖)
실제 웹에 대해 `cycle --units 80`을 7회(총 562 unit, 약 3시간 KST, 폴라이트 지연 포함) 돌린 뒤. 초기 상태(`score_before`)와 비교.

| 지표 | 값 |
|---|---|
| 신규 유효 소스 (초기 목록 밖 호스트 중 평가 승격) | **8** — bntnews.co.kr, dailian.co.kr, fnnews.com, frame-less.co.kr, ko.wikipedia.org(참조 디렉터리), news.jkn.co.kr, sports.khan.co.kr, wikitree.co.kr (본 호스트 64개) |
| 신규 타깃 (candidate; 승격 0) | **5** — 정호영, 송훈, 임성근, 여경옥(셰프), `CIA`(식당; **오탐 가능** — Culinary Institute of America 약어일 수 있어 사람 검토 필요) |
| 필수 필드 커버리지 | 0.5877 → **0.5921** (228개 중 134 → 135) |
| 갭 해소율 | 1/94 = **1.1%** (나머지: not_extracted 49, absent_in_source 44) |
| 변화 지연 | 실측 0건 (14일 이내 기사에서 소속 변화 없음) |
| 정확도 (합성 골드 28문장) | P 1.0 / R 0.9 / F1 0.947, 인식상태 정확도 1.0, 거짓 병합 0/6 |
| 정확도 (실측 골드 58문장, **in-sample**) | P 1.0 / R 0.941 / F1 0.97, 인식상태 1.0, 거짓 병합 0/7 (튜닝 전 rules/1.0: P 0.639 / R 0.676) |
| 비용 | 562 unit (backfill 196 / discovery 225 / refresh 141), 유효 항목 28 → **20.1 unit/항목**, 신규 유효 소스당 70.2 unit |
| 수집 결과 | ok 304, fail_empty 214(주로 0건 검색), robots 10, blocked 6, login_page 2, network 10, type 4, http 3 |
| 추출 | claim 48, unverified 309 (claim/fact만 서비스 데이터에 반영) |

실측으로 입증된 것: 폴라이트 Bing News RSS 발굴 → 실제 언론 기사 수집 → 새 호스트 평가·승격 → 레지스트리 성장(`sources/registry.discovered.yaml`), 디렉터리 페이지네이션(55 fetch 중 2개 2페이지 이상), **200인데 로그인 페이지인 응답을 실패로 기록**(aitimes.kr, indinews.co.kr), 강제 종료 후 **재개**(`resumed_from=run_f2ad940b65af`), **멱등 재실행**(실제 304문서를 강제 재추출 → `new_extractions=0`, fetch/extraction/claim/evidence 행 수 불변: 553/357/129/47), 실제 갭 1건을 근거와 함께 해소.
솔직한 평가: 갭 해소와 커버리지 개선은 **미미**하다 — 언론 기사는 대부분 "출신/오픈 시점"을 필드 단위로 주지 않고, 공식 소스(레스토랑 사이트·예약 페이지) 경로는 아직 얇다. 이것이 다음 단계의 핵심 과제다.

## 한계 / Not done
- AI 추출 훅은 STUB(규칙이 못 푸는 모호 문장용; 결과는 항상 `ai_inference`).
- 실사이트 PDF/OCR 경로는 합성으로만 입증. 브라우저 경로는 JS 셸(롯데호텔 디렉터리 등)에만, 차단 우회 목적으로는 쓰지 않음.
- Instagram은 커넥터: `crawler/out/ig_blocked.flag`가 있으면 일시정지, 우회·계정전환·프록시 없음. MICHELIN은 `manual_only`.
- `gold_real.json`(58문장, git 밖)은 같은 표본으로 튜닝했으므로 after 수치는 **in-sample**(튜닝 전: P 0.639 / R 0.676).
- 변화 지연(change latency)은 14일 이내 기사에만 의미가 있고, 실측에서는 아직 0건.

## Phase 3 (2026-10-28): 공식 사이트·예약 페이지, held-out, 후보 검토, 일일 실행

PR: #42 (profile_fact/official_site schema + official/booking extractors), #43 (공식 사이트 자동 발견: seed·기사 링크·도메인 probe 검증),
#44 (후보 검토 + 약어/기관 필터 → 'CIA' 거부), #45/#46 (daily_pipeline.sh에 non-fatal 수집 1회), #47 (영문 셰프명 헤드라인 오추출 수정 + held-out 집계).

**예약 플랫폼 (robots 실측)**: app.catchtable.co.kr `Disallow: /` (검색엔진만 허용), m.place/pcmap.place.naver.com `Disallow: /`, opentable `Disallow: /`,
exploretock Cloudflare 403. → 추출기(`booking.py`)는 있지만 이 플랫폼들은 **수집하지 않는다**(우회·검색봇 사칭 없음). 해당 gap은 `inaccessible`로 분류.

**실측 before → after (cycle 1–7 → 1–10, 실제 웹)**

| 지표 | before (phase 2 끝) | after (cycle 10) |
|---|---|---|
| required-field coverage | 0.5921 | **0.6009** (initial 0.5877) |
| gap 해결(증거 있음) | 1 / 94 | **3 / 94** (2개는 공식 사이트 JSON-LD fact) |
| 검증된 공식 사이트 | 0 | 3 (seed 2, probe 1) |
| profile facts (official, 정리 후) | 0 | address 3 · chef 3 · status 3 |
| 신규 valid source (현재 promoted) | 8 | 6 (fnnews·wikitree 재평가로 강등) / new hosts seen 64→94 |
| 후보 target | 5 (CIA 포함) | 4 검토 대기, CIA 거부 |
| units spent | 562 | 760 |
| change latency | 0 changes | 0 changes (일일 실행으로 누적 예정) |

**정확도**: in-sample real gold P 1.0 / R 0.941 (튜닝셋). **held-out** (cycle 8–10 문서 30문장, 17 항목, 규칙 동결 후 수집, 작성자 단독 라벨):
**P 0.667 / R 0.353 / F1 0.462**, epistemic 1.0. 과적합 확인 — 영문 헤드라인, '팝업 오픈'(collab로 오분류), '현업 셰프 + 식당' 병기 누락이 주 원인.
held-out은 튜닝에 쓰지 않았다(다음 개선 후 새 held-out 필요). 공식 사이트 chef 추출은 7개 중 2개만 정답이어서 #47로 수정(사후 판정, 블라인드 아님).

## Phase 4 (2026-10-28): rules/1.3 + 새 held-out v2

rules/1.3 (일반 규칙): '팝업'은 collab이 아니라 매장 형식(opening에 `venue_format=popup`, 셰프가 팝업을 '운영했다'면 career),
'갈라/와인/페어링 디너·행사 개최'는 collab, 셰프+식당 병기(관계 동사 없음)는 약한 employment_claim(`ambiguity=side_by_side_mention`),
영문 헤드라인 규칙(Former X → career, X Opens R → opening, R's/At R … Chef X → employment_claim).

| 평가셋 | rules/1.2 | rules/1.3 |
|---|---|---|
| 구 held-out (cycle 8–10, **이제 튜닝에 사용 → dev셋**) | P 0.667 / R 0.353 | P 1.0 / R 0.882 (in-sample, 의미 없음) |
| gold_real (in-sample) | P 1.0 / R 0.941 | P 0.889 / R 0.941 (병기 규칙 FP 3) |
| **새 held-out v2** (cycle 11 신규 79문서, 대상 언급 27문장 전수, 규칙 동결 후 라벨 선작성, 9항목) | – | **P 0.0 / R 0.0** (FP 1, FN 9) |

v2 실패 원인: 성씨 약칭 공지시('손 셰프' → 손종원) 미지원 4, '이타닉가든·라망시크레 … 이끈/겸하고 있다' 다중 식당 열거 미지원 4,
"'Lysée(리제)'의 이은지(Eunji Lee) 셰프" 괄호 병기 미지원 1, '본연' 오탐(일반명사와 같은 식당명) 1.
동명이인 음성 샘플(뮤지컬 배우 김호영, 구청장 박준희, 밴드 멤버 이준용)은 모두 정상적으로 무추출. 샘플이 작고(9항목) 한 인물 기사에 몰려 있다.

## Phase 5 (2026-11-02): rules/1.5 + 새 held-out v4

rules/1.5 (일반 규칙, dev셋 = gold_real·held-out v1·v3 오류에서 도출): '오픈' 뒤 헤드라인 문장부호(…·!?’” 등) 허용,
따옴표 이름이 오픈 동사 바로 앞에 오면('X 셰프 ‘R’ 오픈', '‘R’ 7일 오픈') 업종 명사 없이도 새 매장명으로 인식,
collab 단서는 같은 헤드라인 절(—, …, | 로 구분) 안에서만 opening을 막음, 레지스트리에 없는 'N스타/레스토랑 ‘R’'은 collab의 식당으로 기록.

| 평가셋 (--registry) | rules/1.4 | rules/1.5 |
|---|---|---|
| held-out v3 (**이제 dev셋**) | P 0.667 / R 0.8 / F1 0.727 | P 0.714 / R 1.0 / F1 0.833 |
| gold_real (dev) | F1 0.765 | F1 0.853 |
| held-out v1 (dev) | F1 0.882 | F1 0.914 |
| held-out v2 | F1 0.429 | F1 0.429 |
| **새 held-out v4** (11-01·11-02 일일 수집 17문서, 대상 언급 40문장, 기존 gold와 헤드라인 중복 12문장 제외, 라벨 선작성, 10항목) | P 0.778 / R 0.7 / F1 0.737 | **P 0.889 / R 0.8 / F1 0.842** |

v4 남은 오류(다음 개선 후보, 튜닝 금지 → 다음 held-out으로 검증): 'R 엄태철 셰프와 ○○ 출시' 같은 협업 키워드 없는 제품 협업(병기 employment_claim로 오분류),
'팝업 레스토랑 ‘R’을 연다'('연다' 미지원).

## Phase 6 (2026-11-06): rules/1.6 — 제품 협업·팝업 opening

셰프가 명시된 문장의 셰프컬렉션·브랜드/제품 출시를 collab으로 추출하고 병기 employment_claim을 억제한다.
미등록 인접 인용 식당명과 `식당 NAME가` 행사 주어도 collab에 연결한다. 팝업/레스토랑/식당/다이닝의 매장 목적어가
`을/를 연다` 또는 `을/를 열고`이면 opening이며, 디너/만찬/행사/이벤트/갈라는 제외한다. 기존 갈라 디너 collab은 유지한다.

합성 문장만으로 구현·검증한 뒤, 기존 라벨을 변경하지 않은 held-out v5(15문장, 정답 12항목)에 아래 명령을 실행했다.
동일 DB/명령으로 변경 전·후를 실측했으며, 요청서의 대략적인 baseline 대신 실제 실행 수치를 기록한다. 개별 오류를 보고 추가 튜닝하지 않았다.

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold data_store/gold/gold_heldout_v5.json --registry
```

| 평가셋 (--registry) | rules/1.5 (before) | rules/1.6 (after) |
|---|---|---|
| held-out v5 | P 0.818 / R 0.750 / F1 0.783 | **P 0.857 / R 1.000 / F1 0.923** |
| TP / FP / FN | 9 / 2 / 3 | 12 / 2 / 0 |
| 인식상태 정확도 | 1.000 | 1.000 |

검증: 요청된 rules/1.5·1.6 + collect_extraction 59개 통과; rules/1.3·1.4 포함 72개 통과.

## Phase 7 (2026-11-07): rules/1.7 — type/event nouns are not venues

`팝업 레스토랑을 연다`처럼 매장 유형 명사만 목적어인 opening과, `레스토랑 출범이`처럼 사건 명사를 collab 파트너로 붙이는 FP를 막는다.
`clean_venue`가 유형·사건 명사(레스토랑/식당/다이닝/출범/론칭 등)를 거절하고, collab은 셰프 또는 실제 식당명이 있을 때만 만든다. 합성 문장(`tests/test_extract_rules_17.py`)만으로 구현·검증한 뒤 held-out에는 추가 튜닝하지 않았다.

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold data_store/gold/gold_heldout_v5.json --registry
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold data_store/gold/gold_heldout_v6.json --registry
```

| 평가셋 (--registry) | rules/1.6 (before) | rules/1.7 (after) |
|---|---|---|
| held-out v5 | P 0.857 / R 1.000 / F1 0.923 | **P 1.000 / R 1.000 / F1 1.000** |
| TP / FP / FN | 12 / 2 / 0 | 12 / 0 / 0 |
| 인식상태 정확도 | 1.000 | 1.000 |
| **새 held-out v6** (11-06 저녁 수집·11-07 크롤 문장 15개, 정답 17항목, 라벨 선작성) | – | **P 0.786 / R 0.647 / F1 0.710** |

v6 남은 오류(다음 개선 후보, 튜닝 금지 → 다음 held-out으로 검증): 갈라 디너 문장에서 셰프명 미부착 collab, 단축형 '문 셰프' 공지시 없는 mentorship/career, 레지스트리 짧은 별칭('모수')으로 '모수 서울' 고용 주장 표면형 불일치.
검증: rules/1.5·1.6·1.7 + collect_extraction 70개 통과; held-out v4 (--registry) P/R/F1 1.0 유지.

## Phase 8 (2026-11-08): rules/1.8 — collab names the participant beside the cue

협업·공동작업·팝업이 문장에서 가장 먼저 나온 셰프/식당을 붙였다. 앞 절의 방관자(`A가 사회를 보고 B가 R과 협업한다`)가 기록되고, 동사 옆 참가자는 빠졌다. 짧은 식당명(1–3음절)은 `의` 뒤에 보통 명사가 오면 빠지는데, `의 갈라 디너`처럼 행사 명사가 뒤따라도 같이 빠져 장소가 없는 collab가 됐다.

`surface_at`은 단서 앞에서 가장 가까운 이름을 고르고, `A와 B가`처럼 접속된 주어는 기존과 같이 그 묶음의 첫 이름을 유지한다. 다른 절의 이름은 묶음에 넣지 않는다. `의` 뒤가 역할이거나 행사 명사(갈라/디너/만찬/협업 등)이면 짧은 식당명을 유지하고, `의 맛` 같은 보통 명사는 그대로 버린다. 셰프 없는 행사 collab(`한빛에서 갈라 디너가 열린다`)는 그대로 둔다.

이번 변경은 v6에 적힌 세 오류(셰프명 미부착 갈라, 공지시 없는 단축형, 짧은 별칭 표면형)를 보고 규칙을 맞추지 않았다. 단축형 공지시와 별칭 표면은 그대로다. `겸하고 있다`만 있는 이중 고용과 과거 `이끌었다`는 이번 범위 밖이다. collab는 이벤트로 남고 employment/mentorship로 바뀌지 않는다. PR #77의 provenance 생략 해시는 건드리지 않았다. `EXTRACTOR_VERSION`이 `rules/1.8`이므로 다음 수집은 버전이 다른 문서만 다시 추출한다.

합성 회귀(`tests/test_extract_rules_18.py`)와 rules/1.3–1.7 + `collect_extraction` 90개 통과. provenance 해시 테스트 2개 통과. 이 환경에는 `data_store/kg_service.db`가 없어 게시된 `--registry` 점수는 재현하지 못했다. 레지스트리 없는 채점(gold 파일의 빈 타깃)은 변경 전후가 같다. 이것은 게시 baseline이 아니다.

| 채점 | v5 | v6 |
|---|---|---|
| 게시 baseline (--registry, rules/1.7) | P/R/F1 1.000 | P 0.786 / R 0.647 / F1 0.710 |
| 이 환경, 레지스트리 없음, rules/1.7과 1.8 동일 | P 1.000 / R 0.750 / F1 0.857 (기대 12, 오류 3) | P 0.714 / R 0.294 / F1 0.417 (기대 17, 오류 14) |

부모 검증(읽기 전용, 실서비스 DB):

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold data_store/gold/gold_heldout_v5.json --registry
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold data_store/gold/gold_heldout_v6.json --registry
```

## 일일 추출기 지표 (2026-11-29)

일일 `COLLECT_METRICS`의 **기본** 추출기 점수(`accuracy.korean_rules`, role=`test`)는 2026-12-04부터 held-out v11이다(아래 Phase 12). 2026-12-03에는 held-out v10이었다(Phase 11). 2026-12-02에는 held-out v9였다(Phase 10). 2026-11-30~12-01에는 held-out v8이었다(Phase 9). 2026-11-29~30에는 held-out v7이었다. `tests/fixtures/gold_heldout_v7.json`, 26문장, 2026-11-28T00Z 이후 수집 문서에서 뽑아 추출기를 돌리기 전에 라벨을 달았다. 서비스 DB 레지스트리 채점 기준 현재 **P 0.615 / R 0.400 / F1 0.485**.

규칙을 만들 때 쓴 합성 골드 28문장(`tests/fixtures/gold_synthetic.json`, P 1.0 / R 0.9 / F1 0.947)은 `accuracy.korean_rules_dev`(role=`dev`)로만 병기한다. 이 점수는 일일 지표의 대표값이 아니다. 위의 Phase 2 스코어보드 표에 적힌 합성 골드 점수는 그때의 실측 기록이며, 같은 파일을 쓴 dev 점수다.

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold tests/fixtures/gold_heldout_v7.json --registry
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db daily-summary --rules tests/fixtures/gold_heldout_v7.json --dev tests/fixtures/gold_synthetic.json
```

## Phase 9 (2026-11-30): rules/1.11 — a shared title over a name list names every collab participant

`A·B 셰프와 공동 개발한 상품`, `A·B·C 셰프와 스페셜 디너`처럼 한 직함을 여러 이름이 공유하면, 이전에는 직함 바로 앞 이름(또는 레지스트리에 있는 이름) 하나만 collab에 붙었다. 미등록 이름이 앞에 있으면 뒤 이름만 남았다. 2026-11-22~11-28T00Z 수집 문서(held-out 아님)에서 레지스트리 셰프가 든 `A·B 셰프` / `A, B 셰프` 목록 문장이 약 290개였다.

collab 단서(guest_event) 앞 40자 안, 같은 절의 공유 직함 목록이면 목록의 모든 이름에 collab을 만든다. 가운뎃점 목록은 미등록 인명(성씨·이름 형태)도 받는다. 쉼표 목록은 마지막 이름 앞의 모든 이름이 레지스트리 셰프일 때만 받는다(`오설록, X 셰프와`처럼 브랜드·연예인이 섞이기 때문). `셰프 컬렉션`·`셰프들`은 제외. 공동 근무(co_worker, `A와 B가 함께 일했다`)는 rules/1.8대로 첫 이름 하나만 남긴다. 합성 문장(`tests/test_extract_rules_111.py`)만으로 만들었다.

새 held-out v8을 일일 기본 지표(role=`test`)로 등록했다. `tests/fixtures/gold_heldout_v8.json`, 2026-11-29T00Z 이후 수집 문서 266개에서 문서당 한 문장, 26문장(공유 직함 목록 형태 8 + 무작위 18, seed 20261130), 정답 36항목. 추출기를 돌리기 전에 라벨을 달았다. v7은 이번 규칙을 고르기 전에 오류 목록을 읽었으므로 은퇴시키고 참고값으로만 적는다.

| 평가셋 (--registry) | rules/1.10 (before) | rules/1.11 (after) |
|---|---|---|
| **held-out v8** (새 기본, 정답 36) | P 0.667 / R 0.222 / F1 0.333 | P 0.667 / R 0.222 / F1 0.333 |
| held-out v7 (참고, 오염됨) | P 0.615 / R 0.400 / F1 0.485 | P 0.688 / R 0.550 / F1 0.611 |
| held-out v6 / v5 / v4 / real | 0.774 / 0.917 / 0.800 / 0.676 (F1) | 변화 없음 |
| synthetic (dev) | P 1.0 / R 0.9 / F1 0.947 | 변화 없음 |

v8에서는 변화가 없다. v8의 공유 직함 목록은 collab 단서가 아닌 문장(`R의 A·B 셰프가 참여한다`, `A·B 셰프가 R을 개점했다`)에 있었다. 이 규칙의 효과는 v8로 입증되지 않았다. 고용·오픈 쪽 공유 직함 목록은 v8 오류를 읽은 뒤에 알게 됐으므로, 고친다면 다음 held-out(v9)으로 검증해야 한다.

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold tests/fixtures/gold_heldout_v8.json --registry
```

## Phase 10 (2026-12-02): rules/1.12 — 'R의 X 셰프' is the chef's affiliation in any sentence

v8 오류 **범주**(문장 자체가 아니라 범주만)에서 반복된 것: 등록 식당 R 뒤 `R의 X 셰프` / `R의 A·B 셰프` 소속 표현이 있어도 같은 문장에 행사·협업·오픈 단서가 있으면 employment_claim이 전혀 나오지 않았고(side-by-side 규칙이 그런 문장을 건너뜀), 한 문장의 두 번째 이후 `R2의 Y 셰프` 쌍과 이름 목록의 나머지 이름도 빠졌다. 또 짧은 식당명 뒤 `의 A·B 셰프`는 일반 단어 용법(`본연의 맛`)으로 오판돼 식당 언급 자체가 지워졌다.

rules/1.12: 등록 식당 R(닫는 따옴표 허용) + `의 ` + 셰프 이름(또는 공유 직함 목록, rules/1.11 검증 재사용) + 직함이면 이름마다 employment_claim(R)을 만든다. 행사·협업 문장에서도 만들지만 행사 자체는 고용이 되지 않는다(소속 표현만). `전/前 R의`, 직함 뒤 `출신/였/이었/에서/시절`, `셰프 컬렉션/클래스/들`은 제외. `is_common_word_use`는 `R의 A·B 셰프`를 `R의 A 셰프`처럼 식당으로 본다. 합성 문장(`tests/test_extract_rules_112.py`)만으로 만들었다.

새 held-out v9를 일일 기본 지표(role=`test`)로 등록했다. `tests/fixtures/gold_heldout_v9.json`, 2026-11-30T01Z 이후 수집 문서(레지스트리 언급 1,113개, 이전 골드 fetch_id와 25자 창이 겹치는 문장 제외)에서 문서당 한 문장, 26문장(소속 표현 형태 8 + 무작위 18, seed 20261202), 정답 22항목. 추출기를 돌리기 전에 라벨을 달았다. v8은 이번 규칙을 고르기 전에 오류 범주를 읽었으므로 은퇴시키고 참고값으로만 적는다.

| 평가셋 (--registry) | rules/1.11 (before) | rules/1.12 (after) |
|---|---|---|
| **held-out v9** (새 기본, 정답 22) | P 0.500 / R 0.227 / F1 0.312 | **P 0.583 / R 0.318 / F1 0.412** |
| held-out v8 (참고, 범주 열람) | P 0.667 / R 0.222 / F1 0.333 | P 0.778 / R 0.389 / F1 0.519 |
| held-out v7 / v6 / v5 / v4 (F1) | 0.611 / 0.774 / 0.917 / 0.800 | 변화 없음 |
| gold_real (F1) | 0.676 | 0.667 (FP 1: `‘밍글스’의 강민구 셰프를 초청해 갈라 디너` — gold_real은 v4 이전 라벨로 초청 행사의 소속 표현을 고용으로 보지 않음; v4~v9 규약과 다름) |
| synthetic (dev, 자체 타깃) | P 1.0 / R 0.9 / F1 0.947 | 변화 없음 |

v8 quote_fidelity 0.833→0.667은 200자 초과 문장의 인용 창(`_quote`)이 전체 span과 달라 생기는 지표 특성이며, 새 기록이 그런 긴 문장에서 늘었기 때문이다.

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold tests/fixtures/gold_heldout_v9.json --registry
```

## Phase 11 (2026-12-03): rules/1.13 — glued '다.' is a sentence boundary

2026-12-02 대량 크롤의 셰프 언급 문서 315개(중복 제거)를 읽기 전에 `sha1(fetch_id)` 홀짝으로 나눴다. 설계용 절반(152개)에서만 미스를 읽었다. 반복 패턴: 본문 텍스트에서 `<p>`/`<br>` 사이 공백이 사라져 `밝혔다.김 셰프는`처럼 `다.` 뒤에 다음 문장이 붙는다(설계 문서 40개, 6개 호스트). 붙은 문장은 앞 문장의 협업·모델·행사 단서를 물려받는다. 그래서 `X 셰프는 R을 운영하고 있다`가 employment_claim 대신 collab(X, R)이 되고, 다른 문장의 단서로 relocation/opening 오탐이 생겼다.

rules/1.13: `SENT_SPLIT`가 한글+`다.` 바로 뒤에 한글·여는 따옴표·`[`·`(`·숫자가 오면 공백이 없어도 문장을 나눈다. 소수점, URL, `다.”`, 말줄임표는 그대로 둔다. 테스트는 지어낸 문장만 쓴다(`tests/test_extract_rules_113.py`).

새 held-out v10을 일일 기본 지표(role=`test`)로 등록했다. `tests/fixtures/gold_heldout_v10.json`은 2026-12-02T00Z 이후 수집 문서 중 설계에 쓰지 않은 절반에서 문서당 한 단위씩 26개를 뽑았다(seed 20261203). 구성은 붙은 `다.` 경계를 포함한 단위 10개와 무작위 16개이고 정답은 16항목이다. 이전 골드 fetch_id와 25자 창이 겹치는 문장, 설계 절반 문서와 25자 창이 겹치는 문장(타 매체 전재본)은 뺐다. 단위는 1.13 이전 분할 기준이다. 라벨은 추출기를 돌리기 전에 달았다. v9는 이번 설계에서 열람하지 않았다.

| 평가셋 (--registry) | rules/1.12 (before) | rules/1.13 (after) |
|---|---|---|
| **held-out v10** (새 기본, 정답 16) | P 0.000 / R 0.000 / F1 0.000 | **P 0.083 / R 0.062 / F1 0.071** |
| held-out v9 (정답 22) | P 0.583 / R 0.318 / F1 0.412 | 변화 없음 |
| held-out v8 (참고) | P 0.778 / R 0.389 / F1 0.519 | P 0.850 / R 0.472 / F1 0.607 |
| held-out v7 (F1) | 0.611 | 변화 없음 |
| gold_real (F1) | 0.667 | 변화 없음 |
| synthetic (dev, 자체 타깃) | P 1.0 / R 0.9 / F1 0.947 | 변화 없음 |

v10 점수가 낮은 원인(측정 후 오류 범주만 열람했고 규칙에는 반영하지 않음): 등록되지 않은 성씨(`후`)가 들어간 이름의 단축형, 대학 특강·제품 협업 참여 셰프의 chef-only collab 누락, 한 문장의 여러 `R의 X 셰프` 쌍 누락, 별칭과 상호의 표기 차이(`마마리`/`마마리마켓`).

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold tests/fixtures/gold_heldout_v10.json --registry
```

## Phase 12 (2026-12-04): rules/1.14 — surnames, lecture/product collab, 'R의 X 셰프' lists, venue-suffix scoring

2026-12-03T00Z 이후 수집한 셰프 언급 문서 68개(이전 골드 fetch_id 제외, 중복 제거)를 읽기 전에 `sha1(fetch_id)` 홀짝으로 나눴다. 설계용 절반(39개)에서만 미스를 읽었다. 규칙은 지어낸 문장(`tests/test_extract_rules_114.py`)으로 검증했고 held-out 문장은 규칙에 쓰지 않았다.

- (a) 성씨 목록에 후·팽·감·갈·계·궁·담·묵·옹·판·풍·피 추가(`후덕죽`처럼 미등록 이름의 탐지).
- (b) collab 단서에 `특강`·`초청 강연`·`마스터/쿠킹/원데이 클래스`·`메뉴/레시피 개발`·`X 디너/행사에는 … 참여`·`자선/연말 디너` 추가, 제품 협업 `셰프와 함께 개발한/만든/선보인` 추가.
- (c) 한 문장에 `R의 X 셰프` 쌍이 둘 이상이면 레지스트리에 없는 R도 employment_claim으로 추출(단일 쌍은 그대로 미추출, `대학/협회/호텔…`류 R 제외). 쉼표·`R의`로 이어진 셰프 목록은 셰프마다 chef-only collab. 셰프 여럿이 각자 업장을 가진 문장에서는 가까운 업장을 협업 상대로 붙이지 않는다.
- (d) 점수 계산(`gold.py`)에서 업장명 끝의 일반 접미사(`마켓·키친·레스토랑·식당·다이닝·…점·서울`)를 골드와 추출 양쪽에서 똑같이 떼고 비교한다(`마마리` = `마마리마켓`). 기본 2자 이상 유지. 개별 문항 예외 없음.

새 held-out v11(`tests/fixtures/gold_heldout_v11.json`, 26문장, 정답 23)은 설계에 쓰지 않은 절반(29문서)에서 문서당 한 문장씩 뽑아 추출기 실행 전에 라벨을 달았고 일일 기본 지표(role=`test`)로 등록했다.

| 평가셋 (--registry) | rules/1.13 (before) | rules/1.14 (after) |
|---|---|---|
| **held-out v11** (새 기본, 정답 23) | P 0.500 / R 0.304 / F1 0.378 | **P 0.611 / R 0.478 / F1 0.537** |
| held-out v10 | P 0.083 / R 0.062 / F1 0.071 | P 0.429 / R 0.375 / F1 0.400 |
| held-out v9 | P 0.583 / R 0.318 / F1 0.412 | 변화 없음 |
| held-out v8 | P 0.850 / R 0.472 / F1 0.607 | P 0.889 / R 0.667 / F1 0.762 |
| held-out v7 (F1) | 0.611 | 변화 없음 |
| gold_real | P 0.657 / R 0.676 / F1 0.667 | P 0.750 / R 0.794 / F1 0.771 |
| synthetic (dev) | P 1.0 / R 0.9 / F1 0.947 | 변화 없음 |

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold tests/fixtures/gold_heldout_v11.json --registry
```

## Phase 13 (2026-12-05): held-out v12 as the daily primary; rules/1.15 candidate measured and held back

2026-12-04T00Z 이후 수집한 셰프 언급 문서 156개(이전 골드 fetch_id 제외, content_hash 중복 제거)를 읽기 전에 `sha1(fetch_id)` 홀짝으로 나눴다. 설계용 절반(83개)에서만 미스를 읽었다.

새 held-out v12(`tests/fixtures/gold_heldout_v12.json`, 56문장, 정답 44)는 설계에 쓰지 않은 절반(73문서)에서 문서당 한 문장씩(seed 20261205, 레지스트리 언급 우선 42/56, 이전 골드·설계 절반과 25자 창 공유 문장 제외) 뽑아 추출기 실행 전에 라벨을 달았고 일일 기본 지표(role=`test`)로 등록했다. v11은 참고 셋으로 남긴다.

설계 절반에서 고른 일반 규칙 후보 rules/1.15 — (a) collab 단서 `손잡은/손잡아/손을 잡았…`, (b) opening 관형형 `오픈한`, (c) `레스토랑 ‘R’의 X (오너) 셰프`(따옴표·업장 유형 명사가 있는 미등록 단일 쌍) → employment_claim — 는 held-out에서 개선이 없어(아래 표) 병합하지 않았다. 버전을 올리면 rules/1.14 문서 8,454건이 다시 추출 대기열에 들어가는데, 측정 이득이 0인 상태에서 그 비용을 쓸 이유가 없다(PR은 초안으로 남김).

| 평가셋 (--registry) | rules/1.14 (현행) | rules/1.15 후보 |
|---|---|---|
| **held-out v12** (새 기본, 정답 44) | P 0.625 / R 0.455 / F1 0.526 | 변화 없음 |
| held-out v11 | P 0.611 / R 0.478 / F1 0.537 | 변화 없음 |
| held-out v10 | P 0.357 / R 0.312 / F1 0.333 | 변화 없음 |
| held-out v9 | P 0.533 / R 0.364 / F1 0.432 | 변화 없음 |
| held-out v8 | P 0.893 / R 0.694 / F1 0.781 | 변화 없음 |
| gold_real | P 0.750 / R 0.794 / F1 0.771 | P 0.711 / R 0.794 / F1 0.750 (`‘알렌’의 서현민 셰프와 협업` employment_claim 2건; gold_real은 이전 규약) |
| synthetic (dev) | P 1.0 / R 0.9 / F1 0.947 | 변화 없음 |

v12 미스 범주(측정 후 범주만 열람, 규칙에는 미반영 — 다음 회차에 새 설계 절반에서 재확인할 것): 이벤트 문장에서 셰프 단독 collab 대신 주최 업장을 협업 상대로 붙임, 따옴표 별칭(`‘반찬셰프’`)·`스타`·`우승자`를 업장으로 읽음, 괄호 영문 병기(`‘R(English)’`)에서 영문을 org로 사용, 따옴표 없는 미등록 `R의 X 셰프` 단일 쌍, 사진 캡션의 `R의 X 셰프`.

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold tests/fixtures/gold_heldout_v12.json --registry
```

## Phase 14 (2026-12-08): rules/1.15 — 셰프 본인 업장은 협업 상대가 아니다 / 따옴표 수식어는 업장이 아니다; held-out v13을 일일 기본으로

2026-12-05T01Z 이후 수집한 셰프 언급 문서 215개(이전 골드 fetch_id 제외, content_hash 중복 제거)를 읽기 전에 `sha1(fetch_id)` 홀짝으로 나눴다(짝수=설계 114, 홀수=held-out 101). 설계 절반에서만 미스를 읽었다.

설계 절반에서 반복된 미스(일반 규칙으로 반영, 테스트 문장은 모두 창작):
- (a) `R의 X 셰프와 협업` / `‘R’의 오너 셰프 X와` / `‘R’ X 오너 셰프와 갈라 디너`: R은 X의 소속(employment_claim)인데 collab 상대 업장으로 붙었다(`밍글스의 강민구 셰프 등과 협업`, `‘에빗’의 오너 셰프`, `‘밍글스’ 강민구 오너 셰프와 갈라 디너`). 이제 employment_claim(X, R) + 셰프 단독 collab. 주최 업장이 따로 쓰인 경우(`‘R’이 X 셰프와`, `‘R’, X 셰프와`, `R에서`)는 그대로 collab 업장.
- (b) 셰프 앞 따옴표 수식어(`‘미슐랭 2스타’`, `‘중식의 살아있는 전설’`)를 업장으로 읽음 → `EPITHET`으로 제외.

held-out v13(`tests/fixtures/gold_heldout_v13.json`, 60문장, 정답 44)은 held-out 절반에서 문서당 한 문장씩(seed 20261208, 레지스트리 언급 우선, 이전 골드·설계 절반과 25자 창 공유 문장 제외) 뽑아 추출기 실행 전에 라벨을 달았고(라벨 파일 sha1 고정 후 측정) 일일 기본 지표(role=`test`)로 등록했다.

| 평가셋 (--registry) | rules/1.14 | rules/1.15 |
|---|---|---|
| **held-out v13** (새 기본, 정답 44) | P 0.485 / R 0.364 / F1 0.416 | P 0.515 / R 0.386 / F1 0.442 |
| held-out v12 | P 0.625 / R 0.455 / F1 0.526 | P 0.688 / R 0.500 / F1 0.579 |
| held-out v11 | P 0.611 / R 0.478 / F1 0.537 | P 0.722 / R 0.565 / F1 0.634 |
| held-out v10 | P 0.357 / R 0.312 / F1 0.333 | 변화 없음 |
| held-out v9 | P 0.583 / R 0.318 / F1 0.412 | P 0.750 / R 0.409 / F1 0.529 |
| held-out v8 | P 0.893 / R 0.694 / F1 0.781 | 변화 없음 |
| gold_real (이전 규약: 본인 업장을 collab 상대로 라벨) | P 0.722 / R 0.765 / F1 0.743 | P 0.694 / R 0.735 / F1 0.714 |
| synthetic (dev, registry 없이) | P 1.0 / R 0.9 / F1 0.947 | 변화 없음 |

설계 절반에서 남은 미스(이번 규칙 미반영): 외국인 이름 절단(`이시가와`→`이시가`, `조셉 리저우드`→`조셉`), 레지스트리의 잡음 업장 대상(`스타 레스토랑`, `흑백요리사2`가 active restaurant로 등록돼 collab 상대로 잡힘).

```sh
PYTHONPATH=daemon python3 -m kg_collect --db data_store/kg_service.db gold tests/fixtures/gold_heldout_v13.json --registry
```
