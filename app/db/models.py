"""사내 데이터 테이블 (가상 커머스 기업 꼬꼬마켓).

| 테이블 | 내용 |
| --- | --- |
| vendors | 수탁사 (고객센터·배송·문자·결제) |
| vendor_contracts | 위탁 계약 조건 (재위탁, 국외 이전, AI 학습) |
| subcontractors | 재수탁 현황 |
| partners | 입점 판매자 (제공 항목·동의받은 제공 목적) |
| policy_disclosures | 처리방침 공개 현황 (수탁자·재수탁자·제공받는 자) |
| consents | 고객 동의 현황 (수집 경로별) |
| judgment_logs | 판정 이력 |
| review_processes | 검토(세션)별 담당자 처리: 처리 상태, 최종 판정, 요청자 |
| review_memos | 검토(세션)별 담당자 메모 |
| users | 로그인 계정 (사번, 부서, 역할: 관리자 admin / 개인정보 담당자 manager) |
| internal_changes | 사내 현황 변경 이력 (누가 언제 무엇을 어떤 값에서 어떤 값으로) |
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Vendor(Base):
    __tablename__ = "vendors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    service: Mapped[str] = mapped_column(String(50), comment="위탁 업무: 고객센터·배송·문자 발송·결제")
    data_items: Mapped[list] = mapped_column(JSON, default=list, comment="처리 항목")
    storage_location: Mapped[str] = mapped_column(String(10), comment="국내 / 해외")
    status: Mapped[str] = mapped_column(String(20), default="등록", comment="등록 / 미등록(검토 중) / 종료")
    contract_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    contract_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    contract: Mapped[Optional["VendorContract"]] = relationship(back_populates="vendor", uselist=False)
    subcontractors: Mapped[list["Subcontractor"]] = relationship(back_populates="vendor")


class VendorContract(Base):
    __tablename__ = "vendor_contracts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), unique=True)
    re_entrustment: Mapped[str] = mapped_column(
        String(30), comment="재위탁 조건: 허용 / 사전 서면 동의 / 금지"
    )
    overseas_transfer_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_training_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    clause_ref: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="계약서 조항 번호")

    vendor: Mapped["Vendor"] = relationship(back_populates="contract")


class Subcontractor(Base):
    __tablename__ = "subcontractors"
    __table_args__ = (UniqueConstraint("vendor_id", "name", name="uq_subcontractor_vendor_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    name: Mapped[str] = mapped_column(String(100), index=True, comment="재수탁 업체명")
    service: Mapped[str] = mapped_column(String(100), comment="재위탁 업무")
    storage_location: Mapped[str] = mapped_column(String(10), comment="국내 / 해외")
    consented_at: Mapped[Optional[date]] = mapped_column(
        Date, nullable=True, comment="위탁자(D사) 동의일. None이면 동의 전(요청 중)"
    )

    vendor: Mapped["Vendor"] = relationship(back_populates="subcontractors")


class Partner(Base):
    __tablename__ = "partners"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    provided_items: Mapped[list] = mapped_column(JSON, default=list, comment="제공 항목")
    provision_purposes: Mapped[list] = mapped_column(JSON, default=list, comment="동의받은 제공 목적")
    status: Mapped[str] = mapped_column(String(20), default="입점")


class PolicyDisclosure(Base):
    __tablename__ = "policy_disclosures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_name: Mapped[str] = mapped_column(String(100), index=True)
    role: Mapped[str] = mapped_column(String(20), comment="수탁자 / 재수탁자 / 제공받는 자")
    description: Mapped[str] = mapped_column(Text, comment="위탁 업무 또는 제공 목적")
    items: Mapped[list] = mapped_column(JSON, default=list, comment="공개된 처리 항목")
    revised_at: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class Consent(Base):
    __tablename__ = "consents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection_channel: Mapped[str] = mapped_column(String(50), unique=True, comment="회원가입 / 비회원 주문 등")
    marketing_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    marketing_channels: Mapped[list] = mapped_column(JSON, default=list, comment="수신 동의 채널: 문자, 이메일, 앱 푸시")
    third_party_purposes: Mapped[list] = mapped_column(JSON, default=list, comment="제3자 제공 동의 목적")
    customer_count: Mapped[int] = mapped_column(Integer, default=0, comment="해당 경로 고객 수(가상)")
    consented_since: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class JudgmentLog(Base):
    __tablename__ = "judgment_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    question: Mapped[str] = mapped_column(Text)
    slots: Mapped[dict] = mapped_column(JSON, default=dict)
    classification: Mapped[dict] = mapped_column(JSON, default=dict)
    lookups: Mapped[list] = mapped_column(JSON, default=list)
    response_type: Mapped[str] = mapped_column(String(20), comment="result / need_info")
    verdict: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True)
    per_issue: Mapped[list] = mapped_column(JSON, default=list)
    response: Mapped[dict] = mapped_column(JSON, default=dict)
    internal_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True, comment="검토를 요청한 사람의 사번")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class ReviewProcess(Base):
    """검토 한 건(세션)에 담당자가 남기는 처리 기록. 판정 이력과는 session_id로 묶인다.

    되묻기 중이라 판정 이력이 아직 없는 세션에도 요청자를 남길 수 있어 judgment_logs를 참조하지 않는다.
    """

    __tablename__ = "review_processes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    requester: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="누가 물어봤는지 (예: 마케팅팀 홍길동)")
    status: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, index=True, comment="답변 대기 / 검토 중 / 요청자 확인 중 / 답변 완료. None이면 아직 저장 전(답변 대기)"
    )
    final_verdict: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, comment="담당자가 정한 최종 판정")
    saved_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="처리 상태를 저장한 사람")
    saved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, comment="처리 상태를 저장한 시각")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ReviewMemo(Base):
    __tablename__ = "review_memos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    author: Mapped[str] = mapped_column(String(100))
    text: Mapped[str] = mapped_column(Text)
    tag: Mapped[str] = mapped_column(String(20), comment="확인 필요 / 승인 근거 / 참고")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_no: Mapped[str] = mapped_column(String(20), unique=True, index=True, comment="사번 (로그인 아이디)")
    name: Mapped[str] = mapped_column(String(50))
    dept: Mapped[str] = mapped_column(String(50))
    role: Mapped[str] = mapped_column(String(20), comment="admin(관리자) / manager(개인정보 담당자)")
    password_hash: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class InternalChange(Base):
    """사내 현황(수탁사·계약 조건·재수탁사·처리방침 공개)을 누가 언제 어떻게 바꿨는지.

    계약 조건이 바뀌면 판정이 달라지므로, 바꾼 사람과 바꾸기 전·후 값을 지우지 않고 남긴다.
    대상은 이름으로 적는다. 대상이 삭제돼도 이력은 남아야 해서 다른 테이블을 참조하지 않는다.
    """

    __tablename__ = "internal_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_type: Mapped[str] = mapped_column(String(20), comment="수탁사 / 재수탁사")
    target_name: Mapped[str] = mapped_column(String(100), index=True, comment="바뀐 대상의 이름")
    vendor_name: Mapped[str] = mapped_column(String(100), index=True, comment="대상이 속한 수탁사 (수탁사면 자기 이름)")
    action: Mapped[str] = mapped_column(String(10), comment="추가 / 수정 / 삭제")
    changes: Mapped[list] = mapped_column(JSON, default=list, comment="[{field, before, after}] 바뀐 항목만")
    actor_id: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True, comment="바꾼 사람의 사번")
    actor_name: Mapped[str] = mapped_column(String(50), default="", comment="바꾼 당시의 이름")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
