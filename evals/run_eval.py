"""사내 맞춤 평가 실행.

| 지표 | 방법 |
| --- | --- |
| 사내 맞춤 판정 일치율 | result 문항에서 최종 판정이 정답과 일치한 비율 |
| 쟁점별 판정 정확도 | 기대 쟁점 판정 각각이 일치한 비율 |
| 조회 정확도 | 필요한 조회를 빠짐없이, 불필요한 조회 없이 수행한 문항 비율 |
| 조치 누락·과잉률 | 기대 조치 문구 중 빠진 비율 / 금지 문구가 들어간 조치 비율 |
| 문서 일관성 | 결론 불일치·근거 밖 조문 인용이 없는 문서 비율 |
| 판단 보류 정확도 | need_info·판단 불가 정답 문항에서 단정하지 않은 비율 |
| 비교 실험 | 사내 현황 연동 on/off 최종 판정 일치율 차이 |

실행: python -m evals.run_eval [--db] [--json report.json]
  --db   .env의 DATABASE_URL을 사용 (기본은 시드된 인메모리 SQLite)
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.actions import NoopPolisher, validate_documents
from app.actions.documents import DocContext
from app.judgment import evaluate
from app.schemas import JudgeResult, NeedInfo
from app.service import to_response

from .cases import CASES, EvalCase


@dataclass
class CaseResult:
    id: str
    group: str
    expected_type: str
    actual_type: str
    expected_verdict: str | None
    actual_verdict: str | None
    verdict_ok: bool | None
    issue_total: int
    issue_ok: int
    lookups_expected: list[str]
    lookups_actual: list[str]
    lookups_ok: bool
    missing_actions: list[str]
    excess_actions: list[str]
    action_total: int
    doc_problems: dict[str, list[str]] = field(default_factory=dict)
    doc_total: int = 0
    hold_ok: bool | None = None
    ablation_verdict: str | None = None


def _memory_session() -> Session:
    from app.db.base import Base
    from app.db import models  # noqa: F401
    from app.db.seed import seed

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = Session(eng)
    seed(s)
    s.commit()
    return s


def run_case(db: Session, case: EvalCase, polisher=None) -> CaseResult:
    polisher = polisher or NoopPolisher()
    ev = evaluate(db, case.request)
    res = to_response(case.request, ev, polisher)
    actual_type = res.type
    actual_verdict = res.verdict.value if isinstance(res, JudgeResult) else None

    # 최종 판정
    verdict_ok = None
    if case.expected_type == "result":
        verdict_ok = actual_type == "result" and actual_verdict == case.verdict

    # 쟁점별
    issue_ok = 0
    if isinstance(res, JudgeResult):
        got = {p.issue.value: p.verdict.value for p in res.per_issue}
        issue_ok = sum(1 for k, v in case.per_issue.items() if got.get(k) == v)

    # 조회
    actual_lookups = sorted({r.function for r in res.lookups})
    lookups_ok = set(actual_lookups) == set(case.lookups)

    # 조치
    missing_actions: list[str] = []
    excess_actions: list[str] = []
    action_total = 0
    if isinstance(res, JudgeResult):
        texts = [a.text for a in res.actions]
        action_total = len(texts)
        missing_actions = [k for k in case.action_keywords if not any(k in t for t in texts)]
        excess_actions = [t for t in texts if any(f in t for f in case.forbidden_keywords)]

    # 문서
    doc_problems: dict[str, list[str]] = {}
    doc_total = 0
    if isinstance(res, JudgeResult):
        ctx = DocContext(slots=case.request.slots, evaluation=ev, actions=res.actions, evidences=case.request.evidences)
        doc_problems = validate_documents(res.documents, res.verdict, set(ctx.cited_ids()))
        doc_total = sum(1 for k in ("reply", "vendor_reply", "policy_revision") if getattr(res.documents, k))

    # 판단 보류
    hold_ok = None
    if case.expected_type == "need_info":
        hold_ok = actual_type == "need_info"
    elif case.verdict == "판단 불가":
        hold_ok = actual_verdict == "판단 불가"

    # 비교 실험: 사내 연동 off
    ablation_verdict = None
    if case.expected_type == "result":
        req_off = case.request.model_copy(update={"internal_enabled": False})
        off = to_response(req_off, evaluate(db, req_off), polisher)
        ablation_verdict = off.verdict.value if isinstance(off, JudgeResult) else "need_info"

    return CaseResult(
        id=case.id, group=case.group, expected_type=case.expected_type, actual_type=actual_type,
        expected_verdict=case.verdict, actual_verdict=actual_verdict, verdict_ok=verdict_ok,
        issue_total=len(case.per_issue), issue_ok=issue_ok,
        lookups_expected=sorted(case.lookups), lookups_actual=actual_lookups, lookups_ok=lookups_ok,
        missing_actions=missing_actions, excess_actions=excess_actions, action_total=action_total,
        doc_problems=doc_problems, doc_total=doc_total, hold_ok=hold_ok, ablation_verdict=ablation_verdict,
    )


def _rate(num: int, den: int) -> str:
    return f"{num}/{den} ({(num / den * 100):.0f}%)" if den else "n/a"


def summarize(results: list[CaseResult]) -> dict:
    result_cases = [r for r in results if r.expected_type == "result"]
    verdict_ok = sum(1 for r in result_cases if r.verdict_ok)
    issue_total = sum(r.issue_total for r in results)
    issue_ok = sum(r.issue_ok for r in results)
    lookups_ok = sum(1 for r in results if r.lookups_ok)
    kw_total = sum(len(CASE_INDEX[r.id].action_keywords) for r in results)
    kw_missing = sum(len(r.missing_actions) for r in results)
    act_total = sum(r.action_total for r in results)
    act_excess = sum(len(r.excess_actions) for r in results)
    doc_total = sum(r.doc_total for r in results)
    doc_bad = sum(len(r.doc_problems) for r in results)
    hold_cases = [r for r in results if r.hold_ok is not None]
    hold_ok = sum(1 for r in hold_cases if r.hold_ok)
    ablation_ok = sum(1 for r in result_cases if r.ablation_verdict == r.expected_verdict)
    return {
        "cases": len(results),
        "사내 맞춤 판정 일치율": _rate(verdict_ok, len(result_cases)),
        "쟁점별 판정 정확도": _rate(issue_ok, issue_total),
        "조회 정확도": _rate(lookups_ok, len(results)),
        "조치 누락률": _rate(kw_missing, kw_total),
        "조치 과잉률": _rate(act_excess, act_total),
        "문서 일관성": _rate(doc_total - doc_bad, doc_total),
        "판단 보류 정확도": _rate(hold_ok, len(hold_cases)),
        "비교 실험(연동 off 판정 일치율)": _rate(ablation_ok, len(result_cases)),
    }


CASE_INDEX = {c.id: c for c in CASES}


def has_failure(r: CaseResult) -> bool:
    return bool(
        r.verdict_ok is False
        or r.hold_ok is False
        or r.issue_ok < r.issue_total
        or not r.lookups_ok
        or r.missing_actions
        or r.excess_actions
        or r.doc_problems
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", action="store_true", help=".env의 DATABASE_URL 사용")
    parser.add_argument("--json", help="상세 결과를 JSON 파일로 저장")
    args = parser.parse_args(argv)

    if args.db:
        from app.db import get_sessionmaker

        db = get_sessionmaker()()
    else:
        db = _memory_session()

    results = [run_case(db, c) for c in CASES]
    summary = summarize(results)

    print(f"{'문항':22} {'정답':10} {'결과':10} {'판정':4} {'쟁점':5} {'조회':4} {'조치 누락/과잉':12} {'문서':4} {'연동off'}")
    for r in results:
        exp = r.expected_verdict or r.expected_type
        act = r.actual_verdict or r.actual_type
        mark = "-" if r.verdict_ok is None else ("O" if r.verdict_ok else "X")
        print(
            f"{r.id:22} {exp:10} {act:10} {mark:4} {r.issue_ok}/{r.issue_total:<3} "
            f"{'O' if r.lookups_ok else 'X':4} {len(r.missing_actions)}/{len(r.excess_actions):<10} "
            f"{'O' if not r.doc_problems else 'X':4} {r.ablation_verdict or '-'}"
        )
    print()
    for k, v in summary.items():
        print(f"{k}: {v}")

    failures = [r for r in results if has_failure(r)]
    if failures:
        print("\n[불일치 상세]")
        for r in failures:
            print(f"- {r.id}: verdict={r.actual_verdict!r} issues={r.issue_ok}/{r.issue_total} lookups={r.lookups_actual} missing={r.missing_actions} excess={r.excess_actions} docs={r.doc_problems}")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"summary": summary, "results": [asdict(r) for r in results]}, f, ensure_ascii=False, indent=2)
        print(f"\nsaved: {args.json}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
