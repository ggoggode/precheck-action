"""Tool Calling 보조 경로.

룰 매핑에 없는 자유 질문일 때 LLM(2번 LangGraph의 Tool 노드)이 고를 수 있도록
사내 조회 함수를 Anthropic tool 정의(JSON Schema)로 노출하고, 이름으로 실행하는 디스패처를 제공한다.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .functions import LOOKUP_FUNCTIONS, LookupRecorder

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_vendor",
        "description": "D사 위탁 현황표에서 수탁 업체를 찾는다. 등록 여부, 위탁 업무, 처리 항목, 보관 위치, 계약 기간을 돌려준다.",
        "input_schema": {
            "type": "object",
            "properties": {"vendor_name": {"type": "string", "description": "업체명 (예: B고객센터)"}},
            "required": ["vendor_name"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "get_vendor_contract",
        "description": "수탁 업체와 맺은 위탁 계약의 재위탁 조건(허용/사전 서면 동의/금지), 국외 이전·AI 학습 허용 여부를 돌려준다.",
        "input_schema": {
            "type": "object",
            "properties": {"vendor_name": {"type": "string"}},
            "required": ["vendor_name"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "get_subcontractors",
        "description": "수탁사가 재위탁한 하위 업체 목록(업무, 보관 위치, D사 동의일)을 돌려준다.",
        "input_schema": {
            "type": "object",
            "properties": {"vendor_name": {"type": "string"}},
            "required": ["vendor_name"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "get_partner",
        "description": "입점 판매자의 제공 항목과 동의받은 제공 목적을 돌려준다.",
        "input_schema": {
            "type": "object",
            "properties": {"partner_name": {"type": "string"}},
            "required": ["partner_name"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "check_policy_disclosure",
        "description": "업체·판매자가 D사 개인정보 처리방침에 수탁자/재수탁자/제공받는 자로 공개돼 있는지 확인한다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "entity_name": {"type": "string"},
                "role": {
                    "type": ["string", "null"],
                    "enum": ["수탁자", "재수탁자", "제공받는 자", None],
                    "description": "특정 역할만 확인할 때. 생략하면 모든 역할",
                },
            },
            "required": ["entity_name", "role"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "get_consent_status",
        "description": "수집 경로별 고객 동의 현황. purpose가 '마케팅'이면 마케팅 수신 동의, 그 외 문구는 제3자 제공 동의 목적과 대조한다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "collection_channel": {
                    "type": ["string", "null"],
                    "description": "회원가입 / 비회원 주문 / 이벤트 응모. null이면 전체 경로",
                },
                "purpose": {"type": "string", "description": "'마케팅' 또는 제3자 제공 목적 (예: 주문 상품 배송·교환)"},
            },
            "required": ["collection_channel", "purpose"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


def tool_names() -> list[str]:
    return [t["name"] for t in TOOL_DEFINITIONS]


def call_tool(db: Session, name: str, arguments: dict[str, Any], recorder: LookupRecorder | None = None) -> dict[str, Any]:
    """LangGraph Tool 노드가 호출. 결과는 JSON 직렬화 가능한 dict."""
    if name not in LOOKUP_FUNCTIONS:
        raise KeyError(f"unknown tool: {name}")
    rec = recorder or LookupRecorder(db)
    result = rec.call(name, **{k: v for k, v in arguments.items() if v is not None or k == "collection_channel"})
    return {"found": result.found, **dict(result)}
