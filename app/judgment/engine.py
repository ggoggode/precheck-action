"""판정 결합: 사전 점검 → 사내 조회 → 쟁점별 룰 → 가장 엄격한 판정으로 결합.

결합 순서: 불가 > 판단 불가 > 조건부 가능 > 가능
- 사내 데이터에 업체·판매자가 없으면 판정하지 않고 need_info로 돌려보낸다.
- 우리 역할과 정보 출처가 안 맞으면 재확인을 요청한다.
- insufficient[]가 있거나 핵심 슬롯이 unknown이면 판단 불가 + 갈래별 결론.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

from app.config import get_settings
from app.lookup import ISSUE_LOOKUPS, InternalContext, LookupRecorder, extend_lookups, run_lookups
from app.schemas import (
    AiTraining,
    Branch,
    CounterpartyType,
    DataSource,
    Issue,
    JudgeRequest,
    LookupRecord,
    OurRole,
    PerIssueVerdict,
    StorageLocation,
    UsagePurpose,
    Verdict,
    most_severe,
)

from .evidence import resolve_evidence_ids
from .rules import RULES, SPECIAL_RISKS, RuleInput, RuleOutcome, resolve_storage


@dataclass
class Evaluation:
    """조치·문서 생성 전 단계의 판정 결과."""

    verdict: Verdict
    outcomes: list[RuleOutcome]
    per_issue: list[PerIssueVerdict]
    missing: list[str] = field(default_factory=list)
    branches: list[Branch] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    lookups: list[LookupRecord] = field(default_factory=list)
    internal_enabled: bool = True
    need_info: Optional[str] = None  # 되물을 질문. 채워지면 result 대신 need_info 응답

    @property
    def is_need_info(self) -> bool:
        return self.need_info is not None


def _role_source_mismatch(req: JudgeRequest) -> Optional[tuple[str, list[str]]]:
    """사전 점검에서 걸리면 (되물을 질문, 채워야 할 슬롯 이름)을 돌려준다."""
    s = req.slots
    role_slots = ["our_role", "data_source"]
    if s.our_role == OurRole.UNKNOWN:
        return "이 건에서 우리 회사가 위탁자(업무를 맡기는 쪽)인지 수탁자(맡은 쪽)인지 알려 주세요.", role_slots
    if s.our_role == OurRole.CONTROLLER and s.data_source == DataSource.CLIENT_COMPANY:
        return "정보 출처가 '고객사'인데 우리 역할이 '위탁자'로 돼 있습니다. 고객사로부터 위탁받은 정보라면 우리는 수탁자입니다. 어느 쪽인지 확인해 주세요.", role_slots
    if s.our_role == OurRole.PROCESSOR and s.data_source == DataSource.OWN_CUSTOMER:
        return "정보 출처가 '자체 고객'인데 우리 역할이 '수탁자'로 돼 있습니다. 우리 고객의 정보라면 우리는 위탁자입니다. 어느 쪽인지 확인해 주세요.", role_slots
    if s.counterparty == CounterpartyType.PARTNER and s.purpose == UsagePurpose.ON_BEHALF and Issue.THIRD_PARTY in req.classification.issues:
        # 채워야 할 것은 역할이 아니라 상대방의 이용 목적이다
        return "입점 판매자가 자기 목적(이벤트 등)으로 쓰는지, 우리 업무를 대행하는지에 따라 제3자 제공과 위탁이 갈립니다. 어느 쪽인지 확인해 주세요.", ["purpose"]
    return None


def _derived_issues(req: JudgeRequest, ctx: InternalContext) -> list[Issue]:
    """1번 쟁점 목록에 없어도 사내 조회 결과로 드러나는 쟁점을 추가한다."""
    extra: list[Issue] = []
    inp = RuleInput(req.slots, req.classification, ctx)
    issues = req.classification.issues
    if Issue.RE_ENTRUSTMENT in issues or Issue.ENTRUSTMENT in issues:
        storage, _ = resolve_storage(inp)
        has_overseas_risk = any(r.value == "해외 보관" for r in req.classification.risk_factors)
        if Issue.OVERSEAS_TRANSFER not in issues and (storage != StorageLocation.DOMESTIC or has_overseas_risk):
            # 보관 위치가 해외이거나 미확인(되묻기 대상)일 때만 국외 이전 룰을 돌린다
            if storage == StorageLocation.OVERSEAS or Issue.RE_ENTRUSTMENT in issues or has_overseas_risk:
                extra.append(Issue.OVERSEAS_TRANSFER)
        ai_risk = any(r.value in ("AI 활용", "AI 학습") for r in req.classification.risk_factors)
        if Issue.AI_TRAINING not in issues and (req.slots.ai_training != AiTraining.UNKNOWN or ai_risk):
            extra.append(Issue.AI_TRAINING)
    # 등록된 수탁사가 맡은 정보로 AI 학습을 하겠다면, 자기 목적 이용(제3자 제공)으로 보더라도
    # 위탁 계약의 AI 학습 조항을 함께 확인한다 (계약이 금지하면 어느 경로든 할 수 없다)
    elif (Issue.THIRD_PARTY in issues and Issue.AI_TRAINING not in issues
          and req.slots.ai_training == AiTraining.YES and ctx.found("vendor")):
        extra.append(Issue.AI_TRAINING)
    return extra


def evaluate(db: Session, req: JudgeRequest) -> Evaluation:
    settings = get_settings()
    enabled = settings.internal_enabled if req.internal_enabled is None else req.internal_enabled

    # 1) 역할·출처 사전 점검
    mismatch = _role_source_mismatch(req)
    if mismatch:
        question, slots_to_fill = mismatch
        return Evaluation(
            verdict=Verdict.UNDETERMINED, outcomes=[], per_issue=[], missing=slots_to_fill,
            need_info=question, internal_enabled=enabled,
        )

    # 2) 사내 조회 (룰 매핑)
    ctx, recorder = run_lookups(db, req.slots, req.classification, enabled=enabled)
    inp = RuleInput(req.slots, req.classification, ctx)

    # 3) 쟁점별 룰
    outcomes: list[RuleOutcome] = []
    if Issue.THIRD_PARTY in req.classification.issues and req.slots.ai_training == AiTraining.YES:
        # 상대가 등록된 수탁사인지 알아야 위탁 계약의 AI 학습 조항을 볼 수 있다
        extend_lookups(ctx, recorder, req.slots, ["vendor"])
    derived = _derived_issues(req, ctx)
    # 나중에 더한 쟁점이 쓰는 조회 (예: AI 학습 → 계약 조건)
    extend_lookups(ctx, recorder, req.slots, [n for issue in derived for n in ISSUE_LOOKUPS.get(issue, [])])
    issues = list(req.classification.issues) + derived
    for issue in issues:
        rule = RULES.get(issue)
        if rule is None:
            continue
        outcomes.append(rule(inp))

    # 사내 데이터에 업체·판매자가 없으면 판정하지 않고 되묻는다
    for o in outcomes:
        if o.need_info:
            return Evaluation(
                verdict=Verdict.UNDETERMINED, outcomes=outcomes, per_issue=[], missing=o.missing,
                need_info=o.need_info, lookups=recorder.records, internal_enabled=enabled,
            )

    # 4) 특례 대상 → 판단 불가 + 담당자 검토
    warnings: list[str] = []
    for risk, (key, reason) in SPECIAL_RISKS.items():
        if risk in req.classification.risk_factors:
            outcomes.append(RuleOutcome(issue=issues[0] if issues else Issue.PURPOSE_DEVIATION, verdict=Verdict.UNDETERMINED, condition_key=key, reason=reason, missing=["담당자 검토"]))
            warnings.append(f"담당자 검토 필요: {reason}")

    if not outcomes:
        return Evaluation(
            verdict=Verdict.UNDETERMINED, outcomes=[], per_issue=[], missing=["issues"],
            need_info="어떤 처리(위탁, 재위탁, 제3자 제공, 광고성 정보 전송 등)인지 조금 더 설명해 주세요.",
            lookups=recorder.records, internal_enabled=enabled,
        )

    # 5) per_issue 변환 + 근거 대조
    per_issue: list[PerIssueVerdict] = []
    missing: list[str] = []
    branches: list[Branch] = []
    for o in outcomes:
        cited, dropped = resolve_evidence_ids(o.condition_key, req.evidences)
        if dropped:
            warnings.append(f"[{o.issue.value}] 2번 근거 목록에 없어 인용하지 않은 조문: {', '.join(dropped)}")
        # 특례(만 14세 미만 등) 검토는 쟁점 판정이 아니라 전체 보류 사유 → per_issue에는 넣지 않고 조치·missing에만 반영
        if not o.condition_key.startswith("special."):
            per_issue.append(
                PerIssueVerdict(issue=o.issue, verdict=o.verdict, internal=o.internal, reason=o.reason, evidence_ids=cited)
            )
        missing.extend(m for m in o.missing if m not in missing)
        branches.extend(o.branches)
        warnings.extend(o.warnings)

    # 6) 결합
    verdict = most_severe(o.verdict for o in outcomes)
    if req.classification.insufficient:
        verdict = most_severe([verdict, Verdict.UNDETERMINED])
        for item in req.classification.insufficient:
            if item not in missing:
                missing.append(item)
        warnings.append("1번 판정에 부족한 정보가 있어 최종 판정을 보류한다: " + ", ".join(req.classification.insufficient))
    if not enabled:
        warnings.append("사내 현황 연동이 꺼져 있어 법적 판정만 반영했다 (비교 실험 모드).")
    for name in ctx.skipped:
        warnings.append(f"인자가 없어 건너뛴 조회: {name}")
    if req.slots.purpose == UsagePurpose.UNKNOWN and Issue.THIRD_PARTY in req.classification.issues:
        warnings.append("상대방 이용 목적(업무 대행/자기 목적)이 확인되지 않았다.")
    for e in req.evidences:
        if e.timing_warning:
            warnings.append(f"[{e.chunk_id}] {e.timing_warning}")

    return Evaluation(
        verdict=verdict, outcomes=outcomes, per_issue=per_issue, missing=missing, branches=branches,
        warnings=warnings, lookups=recorder.records, internal_enabled=enabled,
    )
