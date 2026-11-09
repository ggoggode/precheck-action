# precheck-internal — 3번 파트: 사내 현황 연동 + 판정·조치 안내

1번(처리 유형 판정)과 2번(조건 슬롯·근거)을 받아 **가상 커머스 기업 D**의 사내 현황(수탁사 계약, 재수탁 현황, 입점 판매자, 처리방침 공개, 고객 동의)과 대조하고,
담당자가 바로 쓸 수 있는 **최종 판정 / 조치 체크리스트 / 회신문 3종**을 만든다.

## 실행

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows
pip install -e ".[dev]"
cp .env.example .env
python -m app.db.seed                                 # 테이블 생성 + 가상 사내 데이터 입력
uvicorn app.api.main:app --reload                     # http://localhost:8000/docs
pytest
```

## 구조

| 경로 | 역할 |
| --- | --- |
| `app/schemas/` | 세 파트가 공유하는 Pydantic 모델 (슬롯, classification, 근거, result/need_info) |
| `app/db/` | SQLAlchemy 모델, 세션, 가상 사내 데이터 시드 |
| `app/lookup/` | 사내 조회 함수 6종, 쟁점→조회 룰 매핑, Tool Calling용 도구 정의 |
| `app/judgment/` | 쟁점별 룰, 판정 결합(불가 > 판단 불가 > 조건부 가능 > 가능), need_info |
| `app/actions/` | 조치 템플릿, 문서 3종 생성 + 생성 후 검증, 선택적 LLM 문장 다듬기 |
| `app/history/` | 판정 이력 저장, 쟁점 유형별 집계 |
| `app/api/` | FastAPI 엔드포인트 (`/judge`, `/history`, `/stats`, `/internal/*`, `/tools/*`) |
| `evals/` | 사내 맞춤 평가 (업체 A·B·C 변형, 동의 그룹 변형, 연동 on/off 비교) |
