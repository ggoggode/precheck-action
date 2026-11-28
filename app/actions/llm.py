"""LLM 문장 다듬기 (선택). 조치 항목과 결론은 그대로 두고 문장만 자연스럽게 고친다.

- 기본은 NoopPolisher(템플릿 문장 그대로). LLM_POLISH_ENABLED=true + anthropic 패키지 + 자격 증명이 있을 때만 AnthropicPolisher.
- 다듬은 결과는 documents.validate_document로 다시 검증하고, 실패하면 템플릿 원문으로 되돌린다.
"""
from __future__ import annotations

import logging
from typing import Protocol

from app.config import get_settings

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """당신은 커머스 기업 꼬꼬마켓 개인정보보호팀의 문서 담당자다.
주어진 문서의 문장을 담당자가 바로 보낼 수 있게 자연스럽고 정중한 한국어로 다듬어라.

반드시 지킬 것:
- '결론: ...' 문구와 판정 라벨(가능 / 조건부 가능 / 불가 / 판단 불가)은 글자 그대로 유지한다.
- 조치 항목, 조건, 사유, 확인 요청 사항을 추가하거나 삭제하지 않는다. 번호와 개수도 유지한다.
- 근거 조문 아이디(PIPA-..., ICNA-...)는 추가·삭제·변경하지 않는다.
- 표(| ... |)와 섹션 제목(■ ...)은 구조를 유지한다.
- 다듬은 문서 본문만 출력한다. 설명이나 머리말을 붙이지 않는다."""


class Polisher(Protocol):
    def polish(self, kind: str, text: str) -> str: ...


class NoopPolisher:
    def polish(self, kind: str, text: str) -> str:
        return text


class AnthropicPolisher:
    """Anthropic SDK로 문장만 다듬는다. 거절(refusal)·오류 시 원문을 돌려준다."""

    def __init__(self, model: str | None = None):
        import anthropic  # 선택 의존성: pip install -e ".[llm]"

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model or get_settings().llm_model

    def polish(self, kind: str, text: str) -> str:
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=4096,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": "low"},
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": f"[문서 종류: {kind}]\n\n{text}"}],
            )
        except self._anthropic.APIConnectionError as e:
            log.warning("LLM polish connection error, using template text: %s", e)
            return text
        except self._anthropic.APIStatusError as e:
            log.warning("LLM polish API error %s, using template text", e.status_code)
            return text
        if response.stop_reason == "refusal":
            log.warning("LLM polish refused (%s), using template text", getattr(response.stop_details, "category", None))
            return text
        polished = "".join(block.text for block in response.content if block.type == "text").strip()
        return polished or text


def get_polisher() -> Polisher:
    settings = get_settings()
    if not settings.llm_polish_enabled:
        return NoopPolisher()
    try:
        return AnthropicPolisher()
    except Exception as e:  # anthropic 미설치, 자격 증명 없음 등
        log.warning("LLM polish disabled (%s); falling back to templates", e)
        return NoopPolisher()
