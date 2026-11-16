"""세 파트(1·2·3번)가 공유하는 열거형. 슬롯 이름·허용 값은 여기서 고정한다."""
from enum import Enum
from typing import Iterable


class Verdict(str, Enum):
    POSSIBLE = "가능"
    CONDITIONAL = "조건부 가능"
    IMPOSSIBLE = "불가"
    UNDETERMINED = "판단 불가"


# 엄격한 순서: 불가 > 판단 불가 > 조건부 가능 > 가능
_SEVERITY = {
    Verdict.IMPOSSIBLE: 3,
    Verdict.UNDETERMINED: 2,
    Verdict.CONDITIONAL: 1,
    Verdict.POSSIBLE: 0,
}


def most_severe(verdicts: Iterable[Verdict]) -> Verdict:
    vs = list(verdicts)
    if not vs:
        return Verdict.UNDETERMINED
    return max(vs, key=lambda v: _SEVERITY[v])


class Issue(str, Enum):
    """1번이 판정하는 처리 유형(쟁점)."""

    ENTRUSTMENT = "위탁"
    RE_ENTRUSTMENT = "재위탁"
    THIRD_PARTY = "제3자 제공"
    OVERSEAS_TRANSFER = "국외 이전"
    MARKETING = "광고성 정보"
    AI_TRAINING = "AI 학습 활용"
    PURPOSE_DEVIATION = "목적 외 이용"


class RiskFactor(str, Enum):
    """1번이 찾는 이탈 요인."""

    AI_USE = "AI 활용"
    OVERSEAS_STORAGE = "해외 보관"
    AI_TRAINING = "AI 학습"
    MINOR_UNDER_14 = "만 14세 미만"
    SPECIAL_SECTOR = "특례 업종"
    SENSITIVE_INFO = "민감정보"


class Binding(str, Enum):
    """2번이 근거에 붙이는 구속력 라벨."""

    MANDATORY = "의무"
    RECOMMENDED = "권고"
    REFERENCE = "참고"
    CERT_REQ = "인증요건"
    INTERNAL = "사내 기준"


# ---- 2번 슬롯 값 ----
class OurRole(str, Enum):
    CONTROLLER = "위탁자"
    PROCESSOR = "수탁자"
    PROVIDER = "제공자"
    UNKNOWN = "unknown"


class DataSource(str, Enum):
    OWN_CUSTOMER = "자체 고객"
    CLIENT_COMPANY = "고객사"
    UNKNOWN = "unknown"


class CounterpartyType(str, Enum):
    VENDOR = "수탁사"
    SUB_VENDOR = "수탁사의 하위 업체"
    PARTNER = "입점 판매자"
    THIRD_PARTY = "제3자"
    UNKNOWN = "unknown"


class UsagePurpose(str, Enum):
    ON_BEHALF = "업무 대행"
    OWN_PURPOSE = "자기 목적"
    UNKNOWN = "unknown"


class AiTraining(str, Enum):
    YES = "함"
    NO = "안 함"
    UNKNOWN = "unknown"


class StorageLocation(str, Enum):
    DOMESTIC = "국내"
    OVERSEAS = "해외"
    UNKNOWN = "unknown"
