"""팀 API 명세서(공통 객체) 형식의 입력 모델.

1·2번이 실제로 주고받는 형식 그대로 받는다. 코드 값은 일부러 str로 열어 둔다:
모르는 값이 와도 요청 전체를 422로 거부하지 않고, 변환 단계(app/contract_adapter.py)에서 경고로 남긴다.
"""
from __future__ import annotations

from typing import Any, Optional, Union

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class SpecSlots(_Lenient):
    """2번 Slots. null = 아직 안 물어봄, "unknown" = 물어봤는데 모름."""

    issue_type: Optional[list[str]] = None
    data_origin: Optional[str] = Field(default=None, description="our_member | third_party | unknown")
    counterparty: Optional[str] = Field(
        default=None, description="domestic_vendor | foreign_vendor | internal_dept | none | unknown"
    )
    counterparty_use: Optional[str] = Field(default=None, description="delegated_only | own_use | unknown")
    purpose: Optional[str] = Field(default=None, description="service | marketing | event | analytics | legal | unknown")
    data_items: Union[str, list[str], None] = Field(
        default=None, description="general | sensitive | unique_id | financial | unknown (또는 구체 항목 목록)"
    )
    storage: Optional[str] = Field(default=None, description="domestic_no_train | foreign | ai_training | unknown")
    law_area: Optional[list[str]] = None

    # ---- 3번이 요청한 확장 슬롯 (명세서 반영 전. 이름은 2번과 확정 필요) ----
    counterparty_name: Optional[str] = Field(default=None, description="상대 업체·판매자명 (예: B고객센터, 판매자X)")
    sub_vendor_name: Optional[str] = Field(default=None, description="재위탁 시 하위 업체명 (예: 베타AI)")
    counterparty_relation: Optional[str] = Field(
        default=None, description="vendor(수탁사) | sub_vendor(수탁사의 하위 업체) | seller(입점 판매자) | third_party | unknown"
    )
    storage_location: Optional[str] = Field(default=None, description="domestic | foreign | unknown")
    ai_training: Optional[str] = Field(default=None, description="yes | no | unknown")
    purpose_detail: Optional[str] = Field(default=None, description="상대방 이용 목적 자유 문장 (예: 리뷰 이벤트)")
    collection_channel: Optional[str] = Field(default=None, description="수집 경로 (예: 회원가입). 없으면 전체")


class SpecEvidence(_Lenient):
    """LabeledEvidence = Evidence + binding / warnings / is_valid. 3번이 쓰는 필드만 선언한다."""

    chunk_id: str
    text: Optional[str] = None
    source_type: Optional[str] = None
    source_title: Optional[str] = None
    law_area: Optional[str] = None
    article: Optional[str] = None
    article_key: Optional[str] = None
    status: Optional[str] = Field(default=None, description="current | repealed | pending | superseded")
    binding: Optional[str] = Field(default=None, description="mandatory | recommended | reference | cert_req | internal")
    warnings: list[str] = Field(default_factory=list)
    is_valid: bool = True


class SpecBranch(_Lenient):
    if_: dict[str, Any] = Field(default_factory=dict, alias="if")
    type: Optional[str] = None


class SpecIssue(_Lenient):
    type: Optional[str] = Field(
        default=None,
        description="collect_use | extra_purpose | provide | entrust | re_entrust | cross_border | ad_message. 갈리면 null",
    )
    reason: Optional[str] = None
    cited_chunk_ids: list[str] = Field(default_factory=list)
    branches: list[SpecBranch] = Field(default_factory=list)


class SpecRequirement(_Lenient):
    party: Optional[str] = None
    code: Optional[str] = None
    text: Optional[str] = None
    cited_chunk_ids: list[str] = Field(default_factory=list)


class SpecInsufficient(_Lenient):
    topic: Optional[str] = None
    reason: Optional[str] = None


class SpecClassify(_Lenient):
    """1번 ClassifyResult."""

    status: Optional[str] = None
    issues: list[SpecIssue] = Field(default_factory=list)
    risk_factors: list[str] = Field(default_factory=list)
    legal_requirements: list[SpecRequirement] = Field(default_factory=list)
    insufficient: list[Union[SpecInsufficient, str]] = Field(default_factory=list)


class ReviewRequest(_Lenient):
    """POST /review 요청. 봉투 키 이름은 2번과 확정 전이라 흔한 이름을 모두 받는다."""

    session_id: str = "unknown"
    question: str = ""
    slots: SpecSlots = Field(default_factory=SpecSlots)
    classify_result: SpecClassify = Field(
        default_factory=SpecClassify,
        validation_alias=AliasChoices("classify_result", "classification", "classify"),
    )
    evidences: list[SpecEvidence] = Field(
        default_factory=list,
        validation_alias=AliasChoices("evidences", "labeled_evidences", "evidences_with_labels"),
    )
    internal_enabled: Optional[bool] = None
