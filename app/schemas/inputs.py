"""1번·2번에서 3번으로 들어오는 입력."""
from typing import Optional

from pydantic import BaseModel, Field

from .common import (
    AiTraining,
    Binding,
    CounterpartyType,
    DataSource,
    Issue,
    OurRole,
    RiskFactor,
    StorageLocation,
    UsagePurpose,
)


class Slots(BaseModel):
    """2번이 채우는 조건 슬롯. 값이 확인되지 않으면 unknown."""

    our_role: OurRole = OurRole.UNKNOWN
    data_source: DataSource = DataSource.UNKNOWN
    counterparty: CounterpartyType = CounterpartyType.UNKNOWN
    counterparty_name: Optional[str] = Field(
        default=None, description="직접 상대 업체·판매자명 (예: B고객센터, 판매자X)"
    )
    sub_vendor_name: Optional[str] = Field(
        default=None, description="재위탁 시 재수탁(하위) 업체명 (예: 베타AI)"
    )
    purpose: UsagePurpose = UsagePurpose.UNKNOWN
    purpose_detail: Optional[str] = Field(
        default=None, description="상대방 이용 목적 상세 (예: 리뷰 이벤트, 상담 내용 요약)"
    )
    data_items: list[str] = Field(default_factory=list, description="정보 항목 (예: 연락처, 상담 녹취)")
    ai_training: AiTraining = AiTraining.UNKNOWN
    storage_location: StorageLocation = StorageLocation.UNKNOWN
    collection_channel: Optional[str] = Field(
        default=None, description="자사 고객 수집 경로 (예: 회원가입, 비회원 주문). 없으면 전체"
    )


class Classification(BaseModel):
    """1번의 처리 유형 판정."""

    issues: list[Issue] = Field(default_factory=list)
    risk_factors: list[RiskFactor] = Field(default_factory=list)
    obligations: list[str] = Field(default_factory=list)
    insufficient: list[str] = Field(default_factory=list, description="판정에 부족한 정보 항목")


class EvidenceWithLabel(BaseModel):
    """2번이 넘기는 근거 + 구속력 + 시점 경고."""

    chunk_id: str
    title: Optional[str] = None
    text: str = ""
    binding: Binding = Binding.REFERENCE
    timing_warning: Optional[str] = Field(default=None, description="개정 전·후 시점 경고")


class JudgeRequest(BaseModel):
    session_id: str
    question: str
    slots: Slots = Field(default_factory=Slots)
    classification: Classification = Field(default_factory=Classification)
    evidences: list[EvidenceWithLabel] = Field(default_factory=list)
    internal_enabled: Optional[bool] = Field(
        default=None, description="사내 현황 연동 on/off 재정의 (비교 실험용). None이면 설정값"
    )
