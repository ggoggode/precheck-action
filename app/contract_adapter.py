"""팀 API 명세서 형식 → 3번 내부 형식 변환, 그리고 /review 진입점.

내부 판정 로직(app/judgment, app/actions)은 한글 값과 'PIPA-26-6' 형식의 근거 키를 그대로 쓴다.
이 모듈이 입구에서 명세서 형식을 내부 형식으로 바꾸고, 출구에서 근거 아이디를 실제 chunk_id로 되돌린다.

아직 확정되지 않아 임시로 둔 것 (README '다른 파트에 확인할 것' 참고):
- 확장 슬롯 이름 (counterparty_name 등)            → 2번과 확정
- risk_factor 코드 목록 (RISK_CODES)                → 1번 kb schemas/enums.py RiskFactor 기준
- article_key 표기 규칙 ('제28조의8', 정보통신망법)  → 1번과 확정
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

from sqlalchemy.orm import Session

from app.actions import NoopPolisher, Polisher
from app.actions.documents import EVIDENCE_ID_RE
from app.config import get_settings
from app.judgment import evidence as evidence_keys
from app.schemas import (
    AiTraining,
    Binding,
    Branch,
    Classification,
    CounterpartyType,
    DataSource,
    EvidenceWithLabel,
    Issue,
    JudgeRequest,
    JudgeResult,
    NeedInfo,
    OurRole,
    RiskFactor,
    Slots,
    StorageLocation,
    UsagePurpose,
    Verdict,
)
from app.schemas.contract import ReviewRequest, SpecEvidence, SpecIssue, SpecSlots
from app.service import judge

# ---------------- 코드 표 ----------------
ISSUE_TYPES: dict[str, Issue] = {
    "entrust": Issue.ENTRUSTMENT,
    "re_entrust": Issue.RE_ENTRUSTMENT,
    "provide": Issue.THIRD_PARTY,
    "cross_border": Issue.OVERSEAS_TRANSFER,
    "ad_message": Issue.MARKETING,
    "extra_purpose": Issue.PURPOSE_DEVIATION,
}
# 사내 룰이 없는 처리 유형. 경고만 남기고 판정에서 제외한다.
ISSUE_TYPES_NO_RULE = {"collect_use"}
# 화면·경고문에 쓰는 처리 유형 이름 (코드를 그대로 보여 주지 않는다)
ISSUE_TYPE_LABEL: dict[str, str] = {**{k: v.value for k, v in ISSUE_TYPES.items()}, "collect_use": "수집 목적 내 이용"}


def _issue_label(code: Optional[str]) -> str:
    return ISSUE_TYPE_LABEL.get(code or "", str(code))

# 1번 risk_factor 코드 → 내부 위험 요인. 1번 kb schemas/enums.py RiskFactor 기준.
# 모르는 코드는 경고만 남긴다.
RISK_CODES: dict[str, RiskFactor] = {
    # 1번 코드
    "sensitive_data": RiskFactor.SENSITIVE_INFO,
    "minor": RiskFactor.MINOR_UNDER_14,
    "regulated_sector": RiskFactor.SPECIAL_SECTOR,
    # 호환용 코드
    "ai_use": RiskFactor.AI_USE,
    "ai_training": RiskFactor.AI_TRAINING,
    "foreign_storage": RiskFactor.OVERSEAS_STORAGE,
    "overseas_storage": RiskFactor.OVERSEAS_STORAGE,
    "minor_under_14": RiskFactor.MINOR_UNDER_14,
    "special_sector": RiskFactor.SPECIAL_SECTOR,
    "sensitive_info": RiskFactor.SENSITIVE_INFO,
}
# 판정에 이미 반영되므로 따로 위험 요인으로 쓰지 않는 코드
RISK_CODES_IGNORED = {
    "no_ad_consent",          # 사내 마케팅 동의 현황을 직접 조회한다
    "recipient_own_purpose",  # 제3자 제공 쟁점과 상대방 용도(counterparty_use)로 이미 판정한다
}
# 사내 룰은 없지만 담당자에게 알려야 하는 코드
RISK_NOTES: dict[str, str] = {
    "bundled_consent": "여러 동의를 한꺼번에 받은 것으로 보인다. 동의 항목을 구분해 받았는지 확인이 필요하다.",
}

BINDINGS: dict[str, Binding] = {
    "mandatory": Binding.MANDATORY,
    "recommended": Binding.RECOMMENDED,
    "reference": Binding.REFERENCE,
    "cert_req": Binding.CERT_REQ,
    "internal": Binding.INTERNAL,
}

DATA_ORIGIN = {"our_member": DataSource.OWN_CUSTOMER, "third_party": DataSource.CLIENT_COMPANY}
ROLE_BY_ORIGIN = {"our_member": OurRole.CONTROLLER, "third_party": OurRole.PROCESSOR}
COUNTERPARTY_USE = {"delegated_only": UsagePurpose.ON_BEHALF, "own_use": UsagePurpose.OWN_PURPOSE}
RELATION = {
    "vendor": CounterpartyType.VENDOR,
    "sub_vendor": CounterpartyType.SUB_VENDOR,
    "seller": CounterpartyType.PARTNER,
    "third_party": CounterpartyType.THIRD_PARTY,
}
STORAGE_LOCATION = {"domestic": StorageLocation.DOMESTIC, "foreign": StorageLocation.OVERSEAS}
AI_TRAINING = {"yes": AiTraining.YES, "no": AiTraining.NO}
# 합쳐진 storage 슬롯 → (보관 위치, AI 학습)
STORAGE_COMBINED = {
    "domestic_no_train": (StorageLocation.DOMESTIC, AiTraining.NO),
    "foreign": (StorageLocation.OVERSEAS, AiTraining.UNKNOWN),
    "ai_training": (StorageLocation.UNKNOWN, AiTraining.YES),
}
# purpose 코드 → 요청 목적 문장. service는 범위가 넓어 동의받은 제공 목적과 비교할 수 없으므로 비워 둔다.
PURPOSE_LABEL = {"marketing": "마케팅", "event": "이벤트", "analytics": "분석", "legal": "법령 의무"}
DATA_ITEM_LABEL = {
    "general": "일반 개인정보",
    "sensitive": "민감정보",
    "unique_id": "고유식별정보",
    "financial": "결제·신용정보",
}

SLOT_LABEL = {
    "data_origin": "정보 출처",
    "counterparty": "상대방",
    "counterparty_use": "상대방 용도",
    "purpose": "목적",
    "data_items": "정보 항목",
    "storage": "보관·학습",
    "storage_location": "보관 위치",
    "ai_training": "AI 학습",
    "counterparty_relation": "상대방과의 관계",
    "purpose_relation": "당초 수집 목적과의 관련성",
}
VALUE_LABEL = {
    "our_member": "우리 회원 정보",
    "third_party": "타사에서 받은 정보",
    "domestic_vendor": "국내 업체",
    "foreign_vendor": "해외 업체",
    "internal_dept": "사내 부서",
    "delegated_only": "맡긴 일만 함",
    "own_use": "자기 용도로도 씀",
    "domestic_no_train": "국내 보관·학습 안 함",
    "foreign": "해외 보관",
    "ai_training": "AI 학습",
    "domestic": "국내",
    "yes": "함",
    "no": "안 함",
    "covered": "당초 목적에 포함",
    "related": "당초 목적과 관련",
    "unrelated": "당초 목적과 무관",
}
# 내부 슬롯 이름 → 2번이 되물을 때 쓰는 슬롯 이름
MISSING_NAME = {"our_role": "data_origin", "data_source": "data_origin", "issues": "issue_type", "purpose": "counterparty_use"}
# 명세서에는 '우리 역할' 슬롯이 없고 정보 출처(data_origin)로 역할을 정한다. 그래서 역할 대신 출처를 묻는다.
DATA_ORIGIN_QUESTION = "이 정보는 우리 회사가 직접 수집한 회원·고객 정보인가요, 다른 회사에서 받은 정보인가요?"

_TEMPLATE_KEYS: list[str] = sorted(
    {v for k, v in vars(evidence_keys).items() if k.startswith(("PIPA_", "ICNA_")) and isinstance(v, str)},
    key=len,
    reverse=True,
)
_LAW_PREFIX = {"pipa": "PIPA", "network": "ICNA"}
_PREFIX_ALIAS = {"NETWORK_ACT": "ICNA", "NETWORK": "ICNA"}


def _article_of_template(key: str) -> tuple[str, str]:
    """템플릿 키의 (법, 조). 마지막 숫자가 항이다. 'PIPA-26-6' → ('PIPA', '26'), 'PIPA-28-8-1' → ('PIPA', '28-8')."""
    parts = key.split("-")
    return parts[0], "-".join(parts[1:-1])


_TEMPLATE_ARTICLE: dict[str, tuple[str, str]] = {t: _article_of_template(t) for t in _TEMPLATE_KEYS}


def _code(value: Optional[str]) -> Optional[str]:
    """null·빈 값·unknown을 모두 '값 없음'으로 본다."""
    if value is None:
        return None
    v = value.strip().lower()
    return None if v in ("", "unknown", "null") else v


# ---------------- 근거 ----------------
def internal_key(ev: SpecEvidence) -> Optional[str]:
    """조문 키를 내부 형식으로 바꾼다. 'PIPA:26:6' / 'PIPA:26:6@v2023-09-15' / 'PIPA-26-6' → 'PIPA-26-6'."""
    raw = ev.article_key or ev.chunk_id.split("@")[0]
    parts = [p for p in re.split(r"[:\-_의\s]+", raw.strip()) if p]
    if len(parts) < 2 or not all(p.isdigit() for p in parts[1:]):
        return None  # 안내서·사례처럼 조문 구조가 없는 근거
    return "-".join([_law_prefix(parts[0], ev), *parts[1:]])


def _law_prefix(raw_prefix: str, ev: SpecEvidence) -> str:
    if (ev.source_type or "law") == "law" and (ev.law_area or "").lower() in _LAW_PREFIX:
        return _LAW_PREFIX[ev.law_area.lower()]
    # law_area가 빠져 와도 1번 문서 코드만으로 정보통신망법을 알아본다
    return _PREFIX_ALIAS.get(raw_prefix.upper(), raw_prefix.upper())


def whole_article(ev: SpecEvidence) -> Optional[tuple[str, str]]:
    """항 구분 없이 조 전체를 담은 근거면 (법, 조)를 돌려준다. 'PIPA:17' → ('PIPA', '17'), 'PIPA:28-8' → ('PIPA', '28-8').

    1번 표기에서 ':'는 항, '-'(또는 '의')는 '제28조의8' 같은 가지 조문이다. 항이 붙었거나 조문 구조가 없으면 None.
    """
    raw = (ev.article_key or ev.chunk_id.split("@")[0]).strip()
    parts = raw.split(":")
    if len(parts) != 2:
        return None
    article = parts[1].strip().replace("의", "-")
    if not re.fullmatch(r"\d+(-\d+)?", article):
        return None
    return _law_prefix(parts[0].strip(), ev), article


def _template_key_for(key: Optional[str]) -> Optional[str]:
    """조치 템플릿이 쓰는 조문 키 중 이 근거가 해당하는 것. 같은 항이거나 그 항 아래의 호이면 해당한다."""
    if not key:
        return None
    for t in _TEMPLATE_KEYS:  # 긴 키부터 봐서 'PIPA-28-8-1'이 'PIPA-28'류보다 먼저 맞게 한다
        if key == t or key.startswith(t + "-"):
            return t
    return None


def convert_evidences(evidences: list[SpecEvidence]) -> tuple[list[EvidenceWithLabel], dict[str, str], list[str]]:
    """반환: (내부 근거 목록, 내부 키 → 실제 chunk_id, 경고)."""
    out: list[EvidenceWithLabel] = []
    id_map: dict[str, str] = {}
    warnings: list[str] = []
    whole: list[tuple[SpecEvidence, EvidenceWithLabel]] = []  # 조 전체를 담은 근거
    for ev in evidences:
        status = _code(ev.status)
        if not ev.is_valid or status in ("repealed", "superseded"):
            warnings.append(f"유효하지 않은 근거라 인용에서 제외: {ev.chunk_id} ({status or 'is_valid=false'})")
            continue
        tkey = _template_key_for(internal_key(ev))
        internal_id = tkey if (tkey and tkey not in id_map) else ev.chunk_id
        if internal_id == tkey:
            id_map[tkey] = ev.chunk_id
        binding = BINDINGS.get(_code(ev.binding) or "")
        if binding is None:
            if ev.binding:
                warnings.append(f"알 수 없는 구속력 라벨 '{ev.binding}' → 참고로 처리: {ev.chunk_id}")
            binding = Binding.REFERENCE
        title = " ".join(x for x in (ev.source_title, ev.article) if x) or None
        out.append(
            EvidenceWithLabel(
                chunk_id=internal_id,
                title=title,
                text=ev.text or "",
                binding=binding,
                timing_warning="; ".join(ev.warnings) or None,
            )
        )
        if whole_article(ev):
            whole.append((ev, out[-1]))

    # 1번은 조 전체를 한 근거로 주기도 한다(예: 제17조). 그 조의 항을 가리키는 템플릿 키 중
    # 항 단위 근거가 따로 없는 것은 조 전체 근거로 인용한다.
    for ev, converted in whole:
        article = whole_article(ev)
        for t in _TEMPLATE_KEYS:
            if _TEMPLATE_ARTICLE[t] == article and t not in id_map:
                id_map[t] = ev.chunk_id
                out.append(converted.model_copy(update={"chunk_id": t, "timing_warning": None}))
    return out, id_map, warnings


# ---------------- 슬롯 ----------------
def _infer_relation(issues: list[Issue]) -> CounterpartyType:
    """관계 슬롯이 없을 때 1번 처리 유형으로 추정한다."""
    if Issue.RE_ENTRUSTMENT in issues:
        return CounterpartyType.SUB_VENDOR
    if Issue.ENTRUSTMENT in issues or Issue.MARKETING in issues:
        return CounterpartyType.VENDOR
    if Issue.THIRD_PARTY in issues:
        # 처리 유형으로는 입점 판매자인지 알 수 없다(1번 확인). 판매자 여부는 관계 슬롯(seller)으로만 정한다.
        return CounterpartyType.THIRD_PARTY
    return CounterpartyType.UNKNOWN


def convert_slots(s: SpecSlots, issues: list[Issue]) -> Slots:
    origin = _code(s.data_origin)
    storage, training = STORAGE_COMBINED.get(_code(s.storage) or "", (StorageLocation.UNKNOWN, AiTraining.UNKNOWN))
    # 따로 받은 값이 있으면 합쳐진 storage보다 우선한다
    if _code(s.storage_location):
        storage = STORAGE_LOCATION.get(_code(s.storage_location), storage)
    if _code(s.ai_training):
        training = AI_TRAINING.get(_code(s.ai_training), training)

    relation = RELATION.get(_code(s.counterparty_relation) or "") or _infer_relation(issues)

    items = s.data_items if isinstance(s.data_items, list) else ([s.data_items] if s.data_items else [])
    data_items = [DATA_ITEM_LABEL.get(i.strip().lower(), i) for i in items if _code(i)]

    detail = (s.purpose_detail or "").strip() or PURPOSE_LABEL.get(_code(s.purpose) or "")

    return Slots(
        our_role=ROLE_BY_ORIGIN.get(origin or "", OurRole.UNKNOWN),
        data_source=DATA_ORIGIN.get(origin or "", DataSource.UNKNOWN),
        counterparty=relation,
        counterparty_name=(s.counterparty_name or "").strip() or None,
        sub_vendor_name=(s.sub_vendor_name or "").strip() or None,
        purpose=COUNTERPARTY_USE.get(_code(s.counterparty_use) or "", UsagePurpose.UNKNOWN),
        purpose_detail=detail or None,
        data_items=data_items,
        ai_training=training,
        storage_location=storage,
        collection_channel=(s.collection_channel or "").strip() or None,
    )


# ---------------- 전체 변환 ----------------
@dataclass
class Converted:
    request: JudgeRequest
    id_map: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    undetermined: list[SpecIssue] = field(default_factory=list)  # type이 null이고 branches가 있는 쟁점
    undetermined_notes: list[str] = field(default_factory=list)  # 위 쟁점 때문에 insufficient에 넣은 문구


def _describe_if(cond: dict) -> str:
    parts = [f"{SLOT_LABEL.get(k, k)}: {VALUE_LABEL.get(str(v), v)}" for k, v in cond.items()]
    return ", ".join(parts) or "조건 미상"


def convert(spec: ReviewRequest) -> Converted:
    cls = spec.classify_result
    warnings: list[str] = []
    issues: list[Issue] = []
    undetermined: list[SpecIssue] = []
    undetermined_notes: list[str] = []
    insufficient: list[str] = []

    for it in cls.issues:
        code = _code(it.type)
        if code is None:
            if it.branches:
                undetermined.append(it)
                kinds = " / ".join(dict.fromkeys(_issue_label(b.type) for b in it.branches))
                note = f"처리 유형 미확정 ({kinds})"
                insufficient.append(note)
                undetermined_notes.append(note)
            else:
                insufficient.append("처리 유형 미확정")
        elif code in ISSUE_TYPES:
            if ISSUE_TYPES[code] not in issues:
                issues.append(ISSUE_TYPES[code])
        elif code in ISSUE_TYPES_NO_RULE:
            warnings.append(f"처리 유형 '{_issue_label(code)}'은(는) 사내 판정 룰이 없어 제외했다.")
        else:
            warnings.append(f"알 수 없는 처리 유형 '{it.type}'을(를) 제외했다.")

    risks: list[RiskFactor] = []
    for r in cls.risk_factors:
        code = (r or "").strip().lower()
        if code in RISK_CODES:
            if RISK_CODES[code] not in risks:
                risks.append(RISK_CODES[code])
        elif code in RISK_NOTES:
            warnings.append(f"담당자 확인 필요: {RISK_NOTES[code]}")
        elif code not in RISK_CODES_IGNORED:
            warnings.append(f"알 수 없는 risk_factor 코드 '{r}'을(를) 반영하지 않았다.")

    for item in cls.insufficient:
        if isinstance(item, str):
            insufficient.append(item)
        else:
            insufficient.append(f"{item.topic or '쟁점'} ({item.reason or '근거 부족'})")

    evidences, id_map, ev_warnings = convert_evidences(spec.evidences)
    warnings.extend(ev_warnings)

    request = JudgeRequest(
        session_id=spec.session_id,
        question=spec.question,
        slots=convert_slots(spec.slots, issues),
        classification=Classification(
            issues=issues,
            risk_factors=risks,
            obligations=[r.text for r in cls.legal_requirements if r.text],
            insufficient=insufficient,
        ),
        evidences=evidences,
        internal_enabled=spec.internal_enabled,
    )
    return Converted(request=request, id_map=id_map, warnings=warnings, undetermined=undetermined,
                     undetermined_notes=undetermined_notes)


# ---------------- 출구: 근거 아이디·슬롯 이름 되돌리기 ----------------
def _restore_ids(text: Optional[str], id_map: dict[str, str]) -> Optional[str]:
    if not text or not id_map:
        return text
    return EVIDENCE_ID_RE.sub(lambda m: id_map.get(m.group(0), m.group(0)), text)


def _unique(items) -> list[str]:
    out: list[str] = []
    for i in items:
        if i not in out:
            out.append(i)
    return out


_CITE_RE = re.compile(r"\(근거: ([^)]*)\)")


def _dedupe_citations(text: Optional[str]) -> Optional[str]:
    """조 전체 근거 하나가 여러 항의 근거로 쓰이면 같은 아이디가 겹친다. 문서에서 겹친 인용을 한 번만 남긴다."""
    if not text:
        return text
    lines: list[str] = []
    in_evidence_list = False
    seen: set[str] = set()
    for line in text.split("\n"):
        if line.startswith("■"):
            in_evidence_list = line.startswith("■ 근거 조문")
            seen = set()
        elif in_evidence_list and line.startswith("- "):
            if line in seen:
                continue
            seen.add(line)
        lines.append(_CITE_RE.sub(lambda mt: f"(근거: {', '.join(_unique(mt.group(1).split(', ')))})", line))
    return "\n".join(lines)


def _restore_missing(missing: list[str]) -> list[str]:
    out: list[str] = []
    for m in missing:
        name = MISSING_NAME.get(m, m)
        if name not in out:
            out.append(name)
    return out


def finalize(res: JudgeResult | NeedInfo, conv: Converted) -> JudgeResult | NeedInfo:
    m = conv.id_map
    res.missing = _restore_missing(res.missing)
    if isinstance(res, NeedInfo):
        if conv.request.slots.our_role == OurRole.UNKNOWN and res.missing == ["data_origin"]:
            res.question = DATA_ORIGIN_QUESTION
        return res
    for p in res.per_issue:
        p.evidence_ids = _unique(m.get(i, i) for i in p.evidence_ids)
    for a in res.actions:
        a.evidence_ids = _unique(m.get(i, i) for i in a.evidence_ids)
    for kind in ("reply", "vendor_reply", "policy_revision"):
        setattr(res.documents, kind, _dedupe_citations(_restore_ids(getattr(res.documents, kind), m)))
    res.warnings = [_restore_ids(w, m) or w for w in res.warnings]
    res.warnings.extend(w for w in conv.warnings if w not in res.warnings)
    return res


# ---------------- 진입점 ----------------
def _branch_note(vres: JudgeResult, branch_type: Optional[str]) -> str:
    """갈래 카드의 설명. 그 갈래에서 정해지는 쟁점(제3자 제공·위탁 등)의 이유를 쓴다.

    갈래의 결론은 다른 쟁점까지 합친 전체 결론이라, 이 쟁점 자체의 판정과 다르면 그 판정도 함께 적는다.
    """
    own = next((p for p in vres.per_issue if p.issue == ISSUE_TYPES.get(branch_type or "")), None)
    if own is None:  # 사내 룰이 없는 처리 유형(collect_use 등)
        return next((p.reason for p in vres.per_issue if p.verdict == vres.verdict), "")
    if own.verdict == vres.verdict:
        return own.reason
    return f"{own.issue.value} 자체는 {own.verdict.value}: {own.reason}"


def _evaluate_branches(db: Session, spec: ReviewRequest, undetermined: list[SpecIssue]) -> tuple[list[Branch], list[NeedInfo], list[str]]:
    """type이 null인 쟁점의 갈래마다 '그 조건이라면' 판정을 돌려 본다."""
    branches: list[Branch] = []
    asks: list[NeedInfo] = []
    keys: list[str] = []
    for issue in undetermined:
        for b in issue.branches:
            variant = spec.model_copy(deep=True)
            for k, v in b.if_.items():
                if k in SpecSlots.model_fields:
                    setattr(variant.slots, k, v)
                if k not in keys:
                    keys.append(k)
            variant.classify_result.issues = [
                *(i for i in spec.classify_result.issues if _code(i.type)),
                SpecIssue(type=b.type, reason=issue.reason, cited_chunk_ids=issue.cited_chunk_ids),
            ]
            vconv = convert(variant)
            vres = judge(db, vconv.request, NoopPolisher())
            kind = _issue_label(b.type)
            condition = f"{_describe_if(b.if_)} → {kind}"
            if isinstance(vres, NeedInfo):
                asks.append(finalize(vres, vconv))  # type: ignore[arg-type]
                branches.append(Branch(condition=condition, verdict=Verdict.UNDETERMINED, note=vres.question))
            else:
                branches.append(Branch(condition=condition, verdict=vres.verdict, note=_branch_note(vres, b.type)))
    return branches, asks, keys


REUSE_SLOT = "purpose_relation"
REUSE_RESOLVED_NOTE = (
    "보유 고객 정보를 광고에 다시 쓰는 요청이라, 마케팅 수신 동의를 받은 경로의 고객에게는 "
    "동의받은 목적 안의 이용으로 보았다 (동의 없는 경로는 발송 대상에서 제외)."
)
REUSE_NO_CONSENT_NOTE = (
    "보유 고객 정보를 광고에 다시 쓰는 요청인데 해당 경로에 마케팅 수신 동의가 없어, "
    "수집 목적 밖의 이용으로 보았다. 마케팅 수신 동의를 먼저 받은 고객에게만 보낼 수 있다."
)


def _is_reuse_issue(it: SpecIssue) -> bool:
    return bool(it.branches) and all(set(b.if_) == {REUSE_SLOT} for b in it.branches)


def _resolve_reuse_by_consent(
    db: Session, conv: Converted, polisher: Polisher | None
) -> tuple[JudgeRequest, JudgeResult] | None:
    """보유 고객 정보를 광고에 다시 쓰는 갈래(purpose_relation)를 사내 마케팅 동의 현황으로 확정한다.

    1번은 이 갈래를 '3번이 사내 데이터로 정한다'고 넘긴다 (kb slot_glossary: purpose_relation은 항상 분기).
    마케팅 수신 동의를 받은 경로가 있으면 그 고객에게 보내는 광고는 동의받은 목적 안의 이용(covered)이고,
    동의 없는 경로를 빼는 것은 광고성 정보 판정이 조건으로 붙인다.
    동의 경로가 하나도 없으면 수집 목적 밖의 이용(unrelated)이라 동의를 먼저 받아야 한다 — 광고성 정보 판정이
    이미 '동의 먼저'를 조건으로 붙이므로(marketing.none) 그 판정으로 확정한다.
    광고 쟁점이 없거나(통계·분석 등), 다른 갈래가 섞였거나, 수집 경로를 몰라 동의 현황을 못 보면 확정하지 않는다(None).
    """
    if not conv.undetermined or not all(_is_reuse_issue(it) for it in conv.undetermined):
        return None
    if Issue.MARKETING not in conv.request.classification.issues:
        return None
    req = conv.request.model_copy(deep=True)
    req.classification.insufficient = [i for i in req.classification.insufficient if i not in conv.undetermined_notes]
    res = judge(db, req, polisher)
    if not isinstance(res, JudgeResult):
        return None
    marketing = next((p for p in res.per_issue if p.issue == Issue.MARKETING), None)
    if marketing is None or "마케팅 동의 보유 경로" not in marketing.internal:
        return None  # 수집 경로를 몰라 동의 현황을 볼 수 없음 → 갈래 평가(되묻기)로
    consented = marketing.internal["마케팅 동의 보유 경로"] != "없음"
    res = finalize(res, replace(conv, request=req, undetermined=[], undetermined_notes=[]))
    if isinstance(res, JudgeResult):
        res.warnings.append(REUSE_RESOLVED_NOTE if consented else REUSE_NO_CONSENT_NOTE)
    return req, res


def review(db: Session, spec: ReviewRequest, polisher: Polisher | None = None) -> tuple[JudgeRequest, JudgeResult | NeedInfo]:
    """명세서 형식 요청을 판정한다. 반환: (이력 저장용 내부 요청, 응답)."""
    conv = convert(spec)
    if not conv.undetermined:
        return conv.request, finalize(judge(db, conv.request, polisher), conv)

    resolved = _resolve_reuse_by_consent(db, conv, polisher)
    if resolved is not None:
        return resolved

    branches, asks, keys = _evaluate_branches(db, spec, conv.undetermined)
    # 어느 갈래로 가도 같은 정보가 없어 판정을 못 하면, 그 정보부터 되묻는다
    if asks and len(asks) == len(branches):
        return conv.request, asks[0]

    note = "처리 유형이 조건에 따라 갈려 판정을 보류했다. 갈래별 결론을 참고."
    if conv.request.classification.issues:
        res = finalize(judge(db, conv.request, polisher), conv)
        if isinstance(res, NeedInfo):
            return conv.request, res
    else:
        enabled = get_settings().internal_enabled if spec.internal_enabled is None else spec.internal_enabled
        res = JudgeResult(verdict=Verdict.UNDETERMINED, per_issue=[], actions=[], internal_enabled=enabled)
        res.warnings.extend(conv.warnings)
    res.branches.extend(branches)
    res.missing.extend(k for k in keys if k not in res.missing)
    if note not in res.warnings:
        res.warnings.append(note)
    return conv.request, res
