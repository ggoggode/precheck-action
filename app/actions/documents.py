"""문서 3종 생성 + 생성 후 검증.

| 문서 | 대상 | 내용 |
| --- | --- | --- |
| reply | 질문한 부서 | 결론, 이유, 해야 할 일, 근거 조문 |
| vendor_reply | 수탁사 | 재위탁 승인 조건 또는 거절 사유, 요구 사항 |
| policy_revision | 개인정보 담당자 | 추가할 수탁자·재수탁자 항목, 개정 전후 비교 |

문서 속 결론이 판정과 다르거나 근거 목록에 없는 조문을 인용하면 (LLM 다듬기 결과를 버리고) 템플릿 원문으로 되돌린다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.judgment import Evaluation, RuleOutcome
from app.schemas import Action, Documents, EvidenceWithLabel, Issue, Slots, Verdict

from .templates import needs_policy_revision

EVIDENCE_ID_RE = re.compile(r"\b(?:PIPA|ICNA)-[0-9]+(?:-[0-9]+)*\b")
VERDICT_LABELS = [v.value for v in Verdict]


@dataclass
class DocContext:
    slots: Slots
    evaluation: Evaluation
    actions: list[Action]
    evidences: list[EvidenceWithLabel]

    @property
    def verdict(self) -> Verdict:
        return self.evaluation.verdict

    def evidence_title(self, chunk_id: str) -> str:
        for e in self.evidences:
            if e.chunk_id == chunk_id:
                return f"{chunk_id} {e.title or ''}".strip() + (f" [{e.binding.value}]" if e.binding else "")
        return chunk_id

    def cited_ids(self) -> list[str]:
        ids: list[str] = []
        for p in self.evaluation.per_issue:
            ids.extend(i for i in p.evidence_ids if i not in ids)
        for a in self.actions:
            ids.extend(i for i in a.evidence_ids if i not in ids)
        return ids

    def outcome(self, issue: Issue) -> RuleOutcome | None:
        return next((o for o in self.evaluation.outcomes if o.issue == issue), None)


# ---------- 템플릿 ----------
def render_reply(ctx: DocContext) -> str:
    ev = ctx.evaluation
    lines = [f"[사전 점검 회신] 결론: {ctx.verdict.value}", ""]
    lines.append("■ 이유")
    for p in ev.per_issue:
        internal = ", ".join(f"{k}: {v}" for k, v in p.internal.items())
        lines.append(f"- ({p.issue.value}) {p.verdict.value}. {p.reason}" + (f" [사내 현황: {internal}]" if internal else ""))
    if ev.missing:
        lines += ["", "■ 확인 필요 항목", *[f"- {m}" for m in ev.missing]]
    if ev.branches:
        lines += ["", "■ 갈래별 결론", *[f"- {b.condition} → {b.verdict.value}" + (f" ({b.note})" if b.note else "") for b in ev.branches]]
    lines += ["", "■ 해야 할 일"]
    if ctx.actions:
        lines += [f"{a.step}. {a.text}" + (f" (근거: {', '.join(a.evidence_ids)})" if a.evidence_ids else "") for a in ctx.actions]
    else:
        lines.append("- 추가 조치 없음")
    lines += ["", "■ 근거 조문", *[f"- {ctx.evidence_title(i)}" for i in ctx.cited_ids()]]
    # 내부 경고(warnings)는 회신문에 싣지 않는다. 판정 JSON의 warnings로만 전달한다.
    return "\n".join(lines)


def render_vendor_reply(ctx: DocContext) -> str | None:
    o = ctx.outcome(Issue.RE_ENTRUSTMENT)
    if o is None:
        return None
    vendor = ctx.slots.counterparty_name or "귀사"
    sub = ctx.slots.sub_vendor_name or "재수탁 예정 업체"
    overseas = ctx.outcome(Issue.OVERSEAS_TRANSFER)
    ai = ctx.outcome(Issue.AI_TRAINING)
    overall = ctx.verdict

    if overall == Verdict.IMPOSSIBLE:
        reasons = [p.reason for p in ctx.evaluation.per_issue if p.verdict == Verdict.IMPOSSIBLE]
        body = [
            f"{vendor} 귀중",
            "",
            f"귀사가 요청하신 {sub}에 대한 재위탁 건을 검토한 결과, 다음 사유로 승인이 어렵습니다. 결론: {overall.value}",
            "",
            "■ 거절 사유",
            *[f"- {r}" for r in reasons],
            "",
            "■ 재협의 시 필요한 사항",
        ]
        if overseas and overseas.verdict == Verdict.IMPOSSIBLE:
            body.append("- 당사 고객 정보의 보관·처리 위치를 국내로 한정")
        if o.condition_key == "re_entrustment.prohibited":
            body.append("- 위탁 계약의 재위탁 금지 조항 개정 협의")
        if ai and ai.verdict == Verdict.IMPOSSIBLE:
            body.append("- 당사 고객 정보의 모델 학습 이용 금지")
        body += ["", "주식회사 꼬꼬마켓 개인정보보호팀"]
        return "\n".join(body)

    if overall == Verdict.UNDETERMINED:
        return "\n".join(
            [
                f"{vendor} 귀중",
                "",
                f"귀사가 요청하신 {sub}에 대한 재위탁 건은 아래 사항이 확인된 뒤 승인 여부를 회신드리겠습니다. 결론: {overall.value}",
                "",
                "■ 확인 요청 사항",
                *[f"- {m}" for m in ctx.evaluation.missing],
                "",
                "주식회사 꼬꼬마켓 개인정보보호팀",
            ]
        )

    conditional = overall == Verdict.CONDITIONAL
    title = "재위탁 서면 동의" if conditional else "재위탁 승인"
    body = [
        f"{vendor} 귀중",
        "",
        f"귀사가 요청하신 {sub}에 대한 재위탁 건을 아래 조건으로 {'동의' if conditional else '승인'}합니다. 결론: {overall.value}",
        "",
        f"■ {title} 조건",
        f"- 재위탁 업무: {ctx.slots.purpose_detail or '위탁 업무 범위 내 처리'}",
        f"- 처리 항목: {', '.join(ctx.slots.data_items) or '위탁 계약서상 항목'}",
        f"- 보관 위치: {o.internal.get('보관 위치', '국내')} 유지 (국외 이전 금지)",
        f"- 모델 학습 이용: {'금지' if not (ai and ai.condition_key == 'ai_training.allowed' and ctx.slots.ai_training.value == '함') else '계약에 명시된 범위 내'}",
        f"- {sub}에 대한 관리·감독 계획(접근 권한, 보관 기간, 파기 확인)을 회신일로부터 14일 내 제출",
        "- 재수탁 계약서 사본 제출 및 당사 처리방침 재수탁자 공개에 협조",
        "",
        "주식회사 꼬꼬마켓 개인정보보호팀",
    ]
    return "\n".join(body)


def render_policy_revision(ctx: DocContext) -> str | None:
    # 최종 판정이 불가·판단 불가면 업체를 처리방침에 추가하기로 정해진 것이 아니므로 개정 문구도 만들지 않는다
    if not needs_policy_revision(ctx.evaluation.outcomes, ctx.verdict):
        return None
    slots = ctx.slots
    rows: list[tuple[str, str, str, str]] = []  # (구분, 업체, 업무/목적, 항목)
    items = ", ".join(slots.data_items) or "위탁 계약서상 항목"
    for o in ctx.evaluation.outcomes:
        if o.condition_key.startswith("re_entrustment") and o.condition_key in ("re_entrustment.allowed", "re_entrustment.written_consent"):
            rows.append(("재수탁자", slots.sub_vendor_name or "재수탁 업체", f"{slots.purpose_detail or '위탁 업무 일부'} ({slots.counterparty_name} 재위탁)", items))
        elif o.condition_key in ("entrustment.not_registered", "entrustment.not_disclosed"):
            rows.append(("수탁자", slots.counterparty_name or "수탁사", slots.purpose_detail or "위탁 업무", items))
        elif o.condition_key in ("third_party.not_disclosed", "third_party.not_registered"):
            rows.append(("제공받는 자", slots.counterparty_name or "제공받는 자", slots.purpose_detail or "제공 목적", items))
    if not rows:
        return None
    lines = ["[개인정보 처리방침 개정 문구 (안)]", "", "■ 개정 전", "- 해당 항목 없음", "", "■ 개정 후 (추가 행)", "| 구분 | 업체 | 위탁 업무 / 제공 목적 | 항목 |", "| --- | --- | --- | --- |"]
    lines += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} |" for r in rows]
    lines += ["", "■ 비고", "- 개정일을 처리방침 하단 시행일에 반영하고 변경 사항을 공지합니다.", f"- 적용 결론: {ctx.verdict.value}"]
    return "\n".join(lines)


def render_all(ctx: DocContext) -> Documents:
    return Documents(
        reply=render_reply(ctx),
        vendor_reply=render_vendor_reply(ctx),
        policy_revision=render_policy_revision(ctx),
    )


# ---------- 검증 ----------
def validate_document(text: str, verdict: Verdict, allowed_ids: set[str]) -> list[str]:
    """결론 불일치·근거 밖 조문 인용을 찾아 문제 목록을 돌려준다 (비어 있으면 통과)."""
    problems: list[str] = []
    if f"결론: {verdict.value}" not in text:
        problems.append(f"문서에 '결론: {verdict.value}' 문구가 없음")
    # 다른 판정 라벨이 결론으로 쓰였는지
    for label in VERDICT_LABELS:
        if label != verdict.value and f"결론: {label}" in text:
            problems.append(f"판정과 다른 결론 '{label}' 포함")
    cited = set(EVIDENCE_ID_RE.findall(text))
    extra = sorted(cited - allowed_ids)
    if extra:
        problems.append(f"근거 목록에 없는 조문 인용: {', '.join(extra)}")
    return problems


def validate_documents(docs: Documents, verdict: Verdict, allowed_ids: set[str]) -> dict[str, list[str]]:
    report: dict[str, list[str]] = {}
    for kind in ("reply", "vendor_reply", "policy_revision"):
        text = getattr(docs, kind)
        if text:
            problems = validate_document(text, verdict, allowed_ids)
            if problems:
                report[kind] = problems
    return report
