"""대표 시나리오 입력 빌더 (테스트·평가·데모 공용)."""
from app.schemas import (
    AiTraining,
    Classification,
    CounterpartyType,
    DataSource,
    EvidenceWithLabel,
    Issue,
    JudgeRequest,
    OurRole,
    RiskFactor,
    Slots,
    StorageLocation,
    UsagePurpose,
)

EVIDENCES = [
    EvidenceWithLabel(chunk_id="PIPA-26-6", title="제26조 ⑥ 재위탁 시 위탁자 동의", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-26-4", title="제26조 ④ 수탁자 관리·감독", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-26-2", title="제26조 ② 수탁자·위탁 업무 공개", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-26-1", title="제26조 ① 위탁 문서 체결", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-26-3", title="제26조 ③ 마케팅 위탁 고지", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-28-8-1", title="제28조의8 국외 이전", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-17-1", title="제17조 ① 제3자 제공 동의", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-18-1", title="제18조 ① 목적 외 제공 제한", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-15-1", title="제15조 ① 수집·이용", binding="의무"),
    EvidenceWithLabel(chunk_id="PIPA-30-1", title="제30조 ① 처리방침", binding="의무"),
    EvidenceWithLabel(chunk_id="ICNA-50-1", title="정보통신망법 제50조 ① 광고성 정보 사전 동의", binding="의무"),
]


def scenario1(vendor: str, sub_vendor: str, storage: StorageLocation = StorageLocation.DOMESTIC, **over) -> JudgeRequest:
    """① 고객센터 업체의 재위탁 요청 (메인 데모)."""
    slots = Slots(
        our_role=OurRole.CONTROLLER,
        data_source=DataSource.OWN_CUSTOMER,
        counterparty=CounterpartyType.SUB_VENDOR,
        counterparty_name=vendor,
        sub_vendor_name=sub_vendor,
        purpose=UsagePurpose.ON_BEHALF,
        purpose_detail="상담 내용 요약",
        data_items=["상담 녹취", "주문 정보"],
        ai_training=AiTraining.NO,
        storage_location=storage,
    )
    slots = slots.model_copy(update=over)
    return JudgeRequest(
        session_id=f"s1-{vendor}",
        question="고객센터 위탁 업체가 상담 내용을 외부 AI 요약 솔루션에 넣겠다고 재위탁 동의를 요청했어요. 승인해도 되나요?",
        slots=slots,
        classification=Classification(
            issues=[Issue.RE_ENTRUSTMENT],
            risk_factors=[RiskFactor.AI_USE],
            obligations=["재위탁 동의 여부 결정", "재수탁자 관리·감독", "처리방침 공개"],
        ),
        evidences=EVIDENCES,
    )


def scenario2(vendor: str = "D문자", channel: str | None = None) -> JudgeRequest:
    """② 장바구니 이탈 고객 쿠폰 문자."""
    return JudgeRequest(
        session_id="s2",
        question="장바구니에 담고 결제 안 한 고객한테 할인 쿠폰 문자 보내도 되나요? 발송은 외부 문자 업체가 해요.",
        slots=Slots(
            our_role=OurRole.CONTROLLER,
            data_source=DataSource.OWN_CUSTOMER,
            counterparty=CounterpartyType.VENDOR,
            counterparty_name=vendor,
            purpose=UsagePurpose.ON_BEHALF,
            purpose_detail="할인 쿠폰 문자 발송",
            data_items=["연락처"],
            collection_channel=channel,
        ),
        classification=Classification(issues=[Issue.MARKETING, Issue.ENTRUSTMENT]),
        evidences=EVIDENCES,
    )


def scenario3(partner: str = "판매자X", purpose_detail: str = "리뷰 이벤트") -> JudgeRequest:
    """③ 입점 판매자의 구매자 정보 요청."""
    return JudgeRequest(
        session_id="s3",
        question="입점 판매자가 리뷰 이벤트 하려고 구매자 연락처를 달라고 해요. 줘도 되나요?",
        slots=Slots(
            our_role=OurRole.CONTROLLER,
            data_source=DataSource.OWN_CUSTOMER,
            counterparty=CounterpartyType.PARTNER,
            counterparty_name=partner,
            purpose=UsagePurpose.OWN_PURPOSE,
            purpose_detail=purpose_detail,
            data_items=["연락처"],
        ),
        classification=Classification(issues=[Issue.THIRD_PARTY]),
        evidences=EVIDENCES,
    )
