"""요청 목적이 동의받은 목적 안인지 비교한다. 판정 룰과 사내 동의 조회가 같은 기준을 쓴다."""
from __future__ import annotations

from typing import Iterable, Optional

# 요청 목적 문구에 붙는 일반어. 비교할 때는 뗀다 ("교환 처리" → "교환").
FILLER_WORDS = ("처리", "업무", "목적", "진행", "대응", "용도", "관련", "위해", "위한", "때문")


def _compact(text: str) -> str:
    return text.replace(" ", "").lower()


def purpose_core(text: str) -> str:
    r = _compact(text)
    for w in FILLER_WORDS:
        r = r.replace(w, "")
    return r


# 목적의 핵심이 되기엔 너무 일반적인 낱말. 이 낱말만 겹쳐서는 같은 목적으로 보지 않는다.
GENERIC_WORDS = ("안내", "관리", "발송", "제공", "이용", "서비스", "상품", "주문", "고객", "정보")


def purpose_keys(allowed: str) -> list[str]:
    """동의 목적 문구의 비교 기준. "주문 상품 배송·교환" → ["주문상품배송", "배송", "교환"], "A/S 안내" → ["a/s안내", "a/s"].

    '·'·','로 나뉜 목적마다 전체 문구와, 일반어가 아닌 마지막 낱말(배송·교환 같은 행위, 없으면 그 앞 낱말)을 쓴다.
    """
    keys: list[str] = []
    for unit in allowed.replace(",", "·").split("·"):
        words = [w.lower() for w in unit.split()]
        if not words:
            continue
        keys.append(_compact(unit))
        if len(words) > 1:
            head = next((w for w in reversed(words) if w not in GENERIC_WORDS and len(w) >= 2), None)
            if head:
                keys.append(head)
    return keys


def purpose_matches(requested: Optional[str], allowed: Iterable[str]) -> bool:
    """요청 목적이 동의받은 목적 안인지.

    공백·대소문자·일반어("처리" 등)를 떼고 문구끼리 서로 포함되거나, 동의 목적의 행위 낱말(배송·교환 등)이
    요청 목적에 들어 있으면 같은 목적으로 본다.
    예) "교환 처리"·"교환 상품 회수" ⊂ "주문 상품 배송·교환" → 안, "신상품 홍보"·"리뷰 이벤트" → 밖.
    """
    if not requested:
        return False
    allowed = [a for a in allowed if a]
    forms = {f for f in (_compact(requested), purpose_core(requested)) if f}
    for a in allowed:
        whole = _compact(a)
        if any(whole in r or r in whole for r in forms):
            return True
        if any(k in r for k in purpose_keys(a) for r in forms):
            return True
    return False
