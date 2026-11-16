"""3번이 2번으로 돌려주는 출력: result 또는 need_info."""
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, Field

from .common import Issue, Verdict


class LookupRecord(BaseModel):
    """실행한 사내 조회 기록 (조회 정확도 평가·이력 저장용)."""

    function: str
    args: dict[str, Any] = Field(default_factory=dict)
    found: bool
    result: dict[str, Any] = Field(default_factory=dict)


class PerIssueVerdict(BaseModel):
    issue: Issue
    verdict: Verdict
    internal: dict[str, str] = Field(default_factory=dict, description="판정에 쓴 사내 조건")
    reason: str = ""
    evidence_ids: list[str] = Field(default_factory=list)


class Action(BaseModel):
    step: int
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class Documents(BaseModel):
    reply: Optional[str] = Field(default=None, description="현업 회신문")
    vendor_reply: Optional[str] = Field(default=None, description="수탁사 재위탁 승인·거절 회신문")
    policy_revision: Optional[str] = Field(default=None, description="처리방침 개정 문구")


class Branch(BaseModel):
    """판단 불가 시 갈래별 결론. 예: 보관 위치가 국내라면 조건부 가능, 해외라면 불가."""

    condition: str
    verdict: Verdict
    note: str = ""


class JudgeResult(BaseModel):
    type: Literal["result"] = "result"
    verdict: Verdict
    per_issue: list[PerIssueVerdict]
    actions: list[Action]
    documents: Documents = Field(default_factory=Documents)
    missing: list[str] = Field(default_factory=list, description="판단 불가일 때 확인 필요 항목")
    branches: list[Branch] = Field(default_factory=list, description="판단 불가일 때 갈래별 결론")
    lookups: list[LookupRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    internal_enabled: bool = True


class NeedInfo(BaseModel):
    type: Literal["need_info"] = "need_info"
    missing: list[str] = Field(description="확인 필요 항목 (슬롯 이름 또는 설명)")
    question: str = Field(description="2번이 사용자에게 되물을 문장")
    branches: list[Branch] = Field(default_factory=list)
    lookups: list[LookupRecord] = Field(default_factory=list)


JudgeResponse = Annotated[Union[JudgeResult, NeedInfo], Field(discriminator="type")]
