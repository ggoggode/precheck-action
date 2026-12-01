# precheck-internal — 3번 파트: 사내 현황 연동 + 판정·조치 안내

1번(처리 유형 판정)과 2번(조건 슬롯·근거)을 받아 **가상 커머스 기업 꼬꼬마켓**의 사내 현황(수탁사 계약, 재수탁 현황, 입점 판매자, 처리방침 공개, 고객 동의)과 대조하고,
담당자가 바로 쓸 수 있는 **최종 판정 / 조치 체크리스트 / 회신문 3종**을 만든다.

> 1번은 "법적으로 무슨 유형이고 어떤 조문이 걸리는가"까지, 3번은 "우리 회사에선 결국 되는가, 뭘 해야 하는가"를 담당

## 빠른 시작 (로컬, SQLite)

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows (macOS/Linux: source .venv/bin/activate)
pip install -e ".[dev]"
cp .env.example .env
python -m app.db.seed                                 # 테이블 생성 + 가상 사내 데이터 입력
uvicorn app.api.main:app --reload                     # http://localhost:8000/docs
pytest                                                # 44개 테스트
python -m evals.run_eval                              # 사내 맞춤 평가 16문항
```

## Docker (PostgreSQL)

```bash
docker compose up --build                             # db(PostgreSQL 16) + api(:8000), 시작 시 alembic upgrade + 시드
```

AWS에서는 같은 이미지를 ECS/EC2에 올리고 `DATABASE_URL`만 RDS로 바꾸면 된다. 1번 pgvector와 같은 DB를 쓸 때는 `DB_SCHEMA=internal`로 사내 데이터 스키마를 분리한다.

## 구조

| 경로 | 역할 |
| --- | --- |
| `app/schemas/` | 세 파트가 공유하는 Pydantic 모델 (슬롯, classification, 근거, result/need_info) |
| `app/db/` | SQLAlchemy 모델 9종, 세션, 가상 사내 데이터 시드 (`alembic/`에 마이그레이션) |
| `app/lookup/` | 사내 조회 함수 6종, 쟁점→조회 룰 매핑, Tool Calling용 도구 정의·디스패처 |
| `app/judgment/` | 쟁점별 룰, 판정 결합(불가 > 판단 불가 > 조건부 가능 > 가능), need_info·갈래별 결론, 근거 대조 |
| `app/actions/` | 조치 템플릿(쟁점×사내 조건), 문서 3종 생성 + 생성 후 검증, 선택적 LLM 문장 다듬기 |
| `app/service.py` | 진입점 `judge(db, request)` → `JudgeResult` 또는 `NeedInfo` |
| `app/history/` | 판정 이력 저장, 쟁점 유형별 집계, 검토별 담당자 처리 기록(처리 상태·최종 판정·요청자·메모) |
| `app/api/` | FastAPI (`/judge`, `/history`, `/reviews/*`, `/stats/issues`, `/internal/*`, `/tools/*`) |
| `app/demo_scenarios.py` | 대표 시나리오 ①②③ 입력 빌더 (테스트·평가·데모 공용) |
| `evals/` | 사내 맞춤 평가 (계약 3종·동의 그룹 변형, 7개 지표, 연동 on/off 비교) |

## 흐름

```
JudgeRequest(slots, classification, evidences)
  → 역할·출처 사전 점검 (안 맞으면 need_info)
  → 룰 매핑으로 사내 조회 (issues[]/risk_factors[] → get_vendor_contract, get_consent_status …)
  → 쟁점별 룰 → 업체·판매자 미등록이면 need_info
  → 가장 엄격한 판정으로 결합 (+ insufficient/특례 → 판단 불가 + 갈래별 결론)
  → 조치 템플릿 펼치기 (항목마다 근거 chunk_id, 2번 근거 목록에 없는 조문은 제외)
  → 문서 3종 생성 → (LLM 문장 다듬기) → 결론·근거 검증, 실패 시 템플릿 원문
  → judgment_logs 저장
```

## 다른 파트와 주고받는 것

| 방향 | 내용 | 모델 |
| --- | --- | --- |
| 2번 → 3번 | 슬롯 (우리 역할, 정보 출처, 상대방, 이용 목적, 정보 항목, 학습·보관, 수집 경로) | `app.schemas.Slots` |
| 1번 → 3번 | `issues[]`, `risk_factors[]`, `obligations`, `insufficient[]` | `app.schemas.Classification` |
| 2번 → 3번 | 근거 + 구속력(의무/권고/참고) + 시점 경고 | `app.schemas.EvidenceWithLabel` |
| 3번 → 2번 | `result` (최종 판정) 또는 `need_info` (되묻기) | `app.schemas.JudgeResponse` |
| 2번 Tool 노드 → 3번 | `GET /tools/definitions`, `POST /tools/call` | Anthropic tool 형식 |

### 요청 예시 (시나리오 ①, 업체 B)

```bash
curl -X POST localhost:8000/judge -H "content-type: application/json" -d '{
  "session_id": "demo",
  "question": "고객센터 위탁 업체가 상담 내용을 외부 AI 요약 솔루션에 넣겠다고 재위탁 동의를 요청했어요. 승인해도 되나요?",
  "slots": {"our_role": "위탁자", "data_source": "자체 고객", "counterparty": "수탁사의 하위 업체",
            "counterparty_name": "B고객센터", "sub_vendor_name": "베타AI", "purpose": "업무 대행",
            "purpose_detail": "상담 내용 요약", "data_items": ["상담 녹취", "주문 정보"],
            "ai_training": "안 함", "storage_location": "국내"},
  "classification": {"issues": ["재위탁"], "risk_factors": ["AI 활용"]},
  "evidences": [{"chunk_id": "PIPA-26-6", "title": "제26조 ⑥", "binding": "의무"},
                {"chunk_id": "PIPA-26-4", "binding": "의무"}, {"chunk_id": "PIPA-26-2", "binding": "의무"}]
}'
```

같은 요청에서 `counterparty_name`만 A고객센터 / B고객센터 / C고객센터로 바꾸면 **가능 / 조건부 가능 / 불가**로 판정이 바뀐다 (`tests/test_api.py::test_judge_abc_comparison_and_history`).

## 팀 API 명세서 형식으로 부르기 (`POST /review`)

1·2번은 팀 API 명세서(공통 객체: `Slots`, `LabeledEvidence`, `ClassifyResult`) 형식 그대로 `POST /review`를 부른다.
`app/contract_adapter.py`가 입구에서 내부 형식으로 바꾸고, 응답의 근거 아이디는 요청으로 받은 실제 `chunk_id`(`PIPA:26:6@v...`)로 되돌린다.
`/judge`는 내부 형식(한글 값) 그대로 받는 엔드포인트로 남아 있다. 요청·응답 예시: `docs/sample_review_s1_B.json`.

| 명세서 | 내부 처리 |
| --- | --- |
| `data_origin` | 정보 출처 + 우리 역할 추론 (`our_member` → 위탁자, `third_party` → 수탁자) |
| `counterparty_use` / `purpose` | 업무 대행·자기 목적 / 요청 목적 문장 |
| `storage` (한 칸) | 보관 위치 + AI 학습으로 분리. `storage_location`, `ai_training`이 따로 오면 그쪽 우선 |
| `issues[].type` | `entrust`·`re_entrust`·`provide`·`cross_border`·`ad_message`·`extra_purpose` → 쟁점. `collect_use`는 룰 없음(경고) |
| `issues[].type = null` + `branches` | 갈래마다 판정을 돌려 `판단 불가` + 갈래별 결론 |
| `evidences[].article_key` | 조치 템플릿의 조문 키와 대조 (버전 무시). `is_valid=false`·폐지 근거는 인용 제외 |
| 모르는 코드 값 | 요청을 거부하지 않고 `warnings`에 남김 |

명세서에 아직 없어 3번이 확장으로 받는 슬롯: `counterparty_name`, `sub_vendor_name`, `counterparty_relation`(`vendor`/`sub_vendor`/`seller`/`third_party`), `storage_location`, `ai_training`, `purpose_detail`, `collection_channel`.

### 다른 파트에 확인할 것

- [ ] (2번) 확장 슬롯 이름·값 확정, 업체명 자유 입력 되묻기
- [ ] (2번) `/review` 요청 봉투 키 이름 (`slots` / `classify_result` / `evidences`), 응답 형식(한글 판정 값) 수용 여부
- [ ] (1번) `risk_factors` 코드 전체 목록 (`RISK_CODES`는 임시)
- [ ] (1번) `article_key` 표기 규칙: '제28조의8', 정보통신망법 접두어, 근거 단위(조/항/호)

## 로그인·권한 (`/auth`, `/admin`)

| 사번 | 이름 | 부서 | 역할 |
| --- | --- | --- | --- |
| KK0001 | 최관리 | 정보시스템팀 | 관리자 (admin) |
| KK1001 | 김보안 | 개인정보보호팀 | 담당자 (manager) |
| KK1002 | 이영희 | 개인정보보호팀 | 담당자 (manager) |

- 비밀번호는 모두 `SEED_PASSWORD`. `python -m app.db.seed`가 만든다 (비밀번호는 PBKDF2 해시로만 저장)
- `POST /auth/login` (사번·비밀번호) → httpOnly 쿠키 `kk_session` 발급, `GET /auth/me`, `POST /auth/logout`
- 쿠키 토큰은 `AUTH_SECRET`으로 서명한다. session도 같은 키로 확인한다
- session → action 호출은 `X-Service-Token`(= `SERVICE_TOKEN`)으로, 검토를 요청한 사람의 사번은 `X-Actor-Id`로 보낸다 (이력의 `created_by`)
- 비활성화한 계정은 이미 받은 쿠키로도 바로 막힌다

| API | 로그인 안 함 | 담당자 | 관리자 | 서버(session) |
| --- | --- | --- | --- | --- |
| `/review`, `/history`, `/reviews`, `/stats`, `/internal/*`, `/tools/*` | 401 | 가능 | 가능 | 가능 |
| `/admin/users` (계정 목록·추가·변경·비밀번호 초기화) | 401 | 403 | 가능 | 403 |
| `/admin/laws/sync` (법령 최신화 시작·진행 상태, kb에 넘김) | 401 | 403 | 가능 | 403 |
| `/internal/vendors` 추가·수정, 재수탁사 추가·수정·삭제 | 401 | 403 | 가능 | 403 |
| `/internal/changes` (사내 현황 변경 이력) | 401 | 403 | 가능 | 403 |

관리자는 자기 계정을 막거나 담당자로 바꿀 수 없고, 사용 중인 관리자가 한 명은 남아야 한다.

## 담당자 처리 기록 (`/reviews`)

검토 한 건(세션)에 담당자가 남기는 처리 상태·최종 판정, 요청자, 메모를 저장한다. 판정 이력과는 `session_id`로 묶이고, 판정 이력이 아직 없는 세션(되묻기 중)에도 남길 수 있다.

| API | 내용 |
| --- | --- |
| `GET /reviews` | 처리 기록이나 메모가 있는 검토 전체 |
| `GET /reviews/{session_id}` | 한 건. 기록이 없으면 빈 기록(`process: null`, `memos: []`) |
| `PUT /reviews/{session_id}/process` | `{status, final_verdict, saved_by}` 저장. 저장 시각은 서버가 넣는다 |
| `PUT /reviews/{session_id}/requester` | `{requester}` 저장. 비우면 지운다 |
| `GET` / `POST /reviews/{session_id}/memos` | 메모 목록(오래된 것부터) / 추가 `{author, text, tag}` |

- `status`: `답변 대기` / `검토 중` / `요청자 확인 중` / `답변 완료`. 저장한 적이 없으면 `process`가 `null`이고 답변 대기로 본다.
- `final_verdict`: 판정 값(`가능` / `조건부 가능` / `불가` / `판단 불가`) 또는 `null`.
- `tag`: `확인 필요` / `승인 근거` / `참고`.
- `GET /history`의 각 기록에 `process_status`, `final_verdict`, `requester`가 함께 나온다. `?status=`(여러 번 가능), `?q=`(질문·요청자·상대 업체), `?offset=`으로 거르고 넘긴다.
- 로컬 SQLite는 서버를 다시 켜면 새 테이블이 만들어진다. PostgreSQL은 `alembic upgrade head`.

## 사내 현황 관리 (`/internal` 수정, `/internal/changes`)

수탁사, 위탁 계약 조건, 재수탁사, 처리방침 공개 여부를 화면에서 고친다. 판정은 요청마다 이 값을 다시 읽으므로 고치면 다음 검토부터 반영된다.

| API | 내용 |
| --- | --- |
| `GET /internal/vendors` | 수탁사 목록. 계약 조건, `data_items`, `clause_ref`, `disclosed`, `subcontractor_details` 포함 |
| `POST /internal/vendors` | 추가 `{name, service, data_items, storage_location, status, contract, disclosed}` |
| `PATCH /internal/vendors/{name}` | 보낸 값만 변경 `{service, data_items, storage_location, status, contract, disclosed}` |
| `POST /internal/vendors/{name}/subcontractors` | 재수탁사 추가 `{name, service, storage_location, consented_at, disclosed}` |
| `PATCH` / `DELETE /internal/vendors/{name}/subcontractors/{sub_name}` | 재수탁사 변경 / 삭제 |
| `GET /internal/changes` | 변경 이력, 최신순 (관리자). `?vendor=`, `?limit=`, `?offset=` |

- `contract`: `{re_entrustment, overseas_transfer_allowed, ai_training_allowed, clause_ref}` 전체를 보낸다. `re_entrustment`는 `허용` / `사전 서면 동의` / `금지`.
- `storage_location`: `국내` / `해외`. `status`: `등록` / `미등록` / `종료`.
- 수탁사 이름은 바꿀 수 없고 수탁사는 지우지 않는다 (판정 이력이 이름으로 기억한다). 거래가 끝나면 `종료`로 바꾼다.
- 이름은 공백·대소문자를 무시하고 겹치면 409. `등록` 상태인데 계약 조건이 없으면 400.
- `disclosed`는 처리방침에 그 이름이 공개됐는지다. 업체 이름에 붙으므로 같은 재수탁사를 쓰는 수탁사끼리 함께 바뀐다.
- 변경 이력은 바뀐 항목만 `[{field, before, after}]`로 남는다. 같은 값으로 저장하면 남지 않는다. 시드를 다시 넣어도 이력은 지워지지 않는다.
- 입점 판매자와 동의 현황은 아직 조회만 된다.

## 설정 (.env)

| 변수 | 기본 | 설명 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./precheck.sqlite3` | PostgreSQL: `postgresql+psycopg://user:pw@host:5432/db` |
| `DB_SCHEMA` | `internal` | PostgreSQL에서 사내 데이터 스키마 |
| `INTERNAL_ENABLED` | `true` | 사내 현황 연동 on/off (요청별 `internal_enabled`로 재정의 가능) |
| `LLM_POLISH_ENABLED` | `false` | 문서 문장 LLM 다듬기. `pip install -e ".[llm]"` + Anthropic 자격 증명 필요 |
| `LLM_MODEL` | `claude-opus-5-5` | 다듬기 모델 |
| `AUTH_SECRET` | 개발용 값 | 로그인 토큰 서명 키. session과 같은 값. 배포 때 반드시 바꾼다 |
| `SERVICE_TOKEN` | 개발용 값 | session이 action을 부를 때 쓰는 서버 토큰. session과 같은 값. 배포 때 반드시 바꾼다 |
| `AUTH_COOKIE_SECURE` | `false` | HTTPS로 배포하면 `true` |
| `AUTH_TOKEN_HOURS` | `12` | 로그인 유지 시간 |
| `SEED_PASSWORD` | `kkokko1234!` | seed가 만드는 시연 계정 비밀번호 |
| `KB_URL` | `http://localhost:8000` | 법령 최신화를 맡기는 지식베이스(kb) 서버 주소 |

## 평가 (`python -m evals.run_eval`)

| 지표 | 현재 (초안 16문항) |
| --- | --- |
| 사내 맞춤 판정 일치율 | 13/13 |
| 쟁점별 판정 정확도 | 20/20 |
| 조회 정확도 | 16/16 |
| 조치 누락률 / 과잉률 | 0/17 / 0/33 |
| 문서 일관성 | 27/27 |
| 판단 보류 정확도 | 6/6 |
| 비교 실험: 연동 off 판정 일치율 | 7/13 (A·B·C 차이가 사라짐) |

※ 평가 문항은 사내 데이터를 만들지 않은 팀원이 작성하는 것이 원칙. `evals/cases.py`는 형식·기준선 초안.

## 아직 정해야 할 것

- [ ] 근거 `chunk_id` 실제 값 (현재 `PIPA-26-6` 같은 형식 예시) — 1번 지식베이스 기준으로 `app/judgment/evidence.py` 갱신
- [ ] 슬롯 이름·허용 값(`app/schemas/common.py`)을 1·2번과 공통 패키지로 공유
- [ ] 2번 `messages` 응답에 `result` 타입 추가, `need_info.question`으로 되묻기 흐름 연결
- [ ] 재위탁 "계약상 허용"을 위탁자 동의로 볼 수 있는지 1번 근거로 확인 (`re_entrustment.allowed` 룰)
- [ ] 처리방침 원본으로 쓸 커머스 기업 선정 후 `app/db/seed.py` 공개 현황 교체
