"""3번 파트 진입점: 판정 → 조치 → 문서 → 검증 → result / need_info."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.actions import DocContext, Polisher, build_actions, get_polisher, render_all, validate_document
from app.judgment import Evaluation, evaluate
from app.schemas import Documents, JudgeRequest, JudgeResult, NeedInfo


def _polish_documents(docs: Documents, ctx: DocContext, polisher: Polisher) -> tuple[Documents, list[str]]:
    """LLM으로 문장을 다듬고 재검증. 실패하면 템플릿 원문으로 되돌린다 (최대 1회 재시도)."""
    allowed = set(ctx.cited_ids())
    warnings: list[str] = []
    out = docs.model_copy()
    for kind in ("reply", "vendor_reply", "policy_revision"):
        original = getattr(docs, kind)
        if not original:
            continue
        for attempt in range(2):
            polished = polisher.polish(kind, original)
            problems = validate_document(polished, ctx.verdict, allowed)
            if not problems:
                setattr(out, kind, polished)
                break
            if attempt == 1:
                warnings.append(f"[{kind}] 다듬은 문서가 검증에 실패해 템플릿 원문 사용: {'; '.join(problems)}")
                setattr(out, kind, original)
    return out, warnings


def to_response(req: JudgeRequest, ev: Evaluation, polisher: Polisher | None = None) -> JudgeResult | NeedInfo:
    if ev.is_need_info:
        return NeedInfo(missing=ev.missing, question=ev.need_info or "", branches=ev.branches, lookups=ev.lookups)

    actions, action_warnings = build_actions(
        req.slots, ev.outcomes, req.evidences, overall=ev.verdict, unresolved=req.classification.insufficient
    )
    ev.warnings.extend(w for w in action_warnings if w not in ev.warnings)

    ctx = DocContext(slots=req.slots, evaluation=ev, actions=actions, evidences=req.evidences)
    docs = render_all(ctx)
    polisher = polisher or get_polisher()
    docs, doc_warnings = _polish_documents(docs, ctx, polisher)

    return JudgeResult(
        verdict=ev.verdict,
        per_issue=ev.per_issue,
        actions=actions,
        documents=docs,
        missing=ev.missing,
        branches=ev.branches,
        lookups=ev.lookups,
        warnings=[*ev.warnings, *doc_warnings],
        internal_enabled=ev.internal_enabled,
    )


def judge(db: Session, req: JudgeRequest, polisher: Polisher | None = None) -> JudgeResult | NeedInfo:
    ev = evaluate(db, req)
    return to_response(req, ev, polisher)
