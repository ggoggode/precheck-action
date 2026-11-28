"""가상 커머스 기업 꼬꼬마켓의 사내 데이터 시드.

- 처리방침·위탁 현황표: 실제 공개 처리방침 구조(수탁자 / 위탁 업무 / 항목)를 따름
- 수탁사 위탁 계약: 비공개이므로 재위탁·국외 이전 조건 기준 3종(A·B·C)으로 가상 작성
- 고객 동의 현황: 수집 경로별(회원가입, 비회원 주문, 이벤트 응모)로 가상 작성

| 고객센터 업체 | 계약상 재위탁 | 계약상 국외 이전 | 재수탁 AI 업체 보관 | 재위탁 요청 판정 |
| --- | --- | --- | --- | --- |
| A고객센터 | 허용 | 허용 | 국내 (알파AI) | 가능 (처리방침 갱신) |
| B고객센터 | 사전 서면 동의 | 불가 | 국내 (베타AI, 미등록) | 조건부 가능 (서면 동의 회신) |
| C고객센터 | 허용 | 불가 | 해외 (감마AI) | 불가 (국내 보관 재협의) |

시장 조사에서 추가한 수탁사 (재위탁 없이 쟁점 하나씩을 따로 본다):

| 업체 | 특징 | 볼 수 있는 판정 |
| --- | --- | --- |
| H클라우드 | 해외 보관, 계약상 국외 이전 허용 | 국외 이전: 조건부 가능 (고지·보호조치) |
| I인증 | 본인확인, 재위탁 금지 | 재위탁: 불가 |
| J추천 | 계약상 AI 학습 허용 | AI 학습: 조건부 가능 (다른 업체는 불가) |
| K배송연동 | 등록됐지만 처리방침 미공개 | 위탁: 조건부 가능 (처리방침 개정) |
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import delete
from sqlalchemy.orm import Session

from .base import create_all, session_scope
from app.auth import ADMIN, MANAGER, hash_password
from app.config import get_settings

from .models import Consent, Partner, PolicyDisclosure, Subcontractor, User, Vendor, VendorContract

VENDORS: list[dict] = [
    {
        "name": "A고객센터",
        "service": "고객센터",
        "data_items": ["이름", "연락처", "주문 정보", "상담 녹취"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "허용", "overseas_transfer_allowed": True, "ai_training_allowed": True, "clause_ref": "제12조"},
        "subcontractors": [
            {"name": "알파AI", "service": "상담 내용 AI 요약", "storage_location": "국내", "consented_at": date(2025, 3, 2)},
        ],
    },
    {
        "name": "B고객센터",
        "service": "고객센터",
        "data_items": ["이름", "연락처", "주문 정보", "상담 녹취"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "사전 서면 동의", "overseas_transfer_allowed": False, "ai_training_allowed": False, "clause_ref": "제12조"},
        "subcontractors": [],  # 베타AI 재위탁 요청이 들어왔지만 아직 미등록
    },
    {
        "name": "C고객센터",
        "service": "고객센터",
        "data_items": ["이름", "연락처", "주문 정보", "상담 녹취"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "허용", "overseas_transfer_allowed": False, "ai_training_allowed": False, "clause_ref": "제12조"},
        "subcontractors": [
            {"name": "감마AI", "service": "상담 내용 AI 요약", "storage_location": "해외", "consented_at": None},
        ],
    },
    {
        "name": "D문자",
        "service": "문자 발송",
        "data_items": ["연락처"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "금지", "overseas_transfer_allowed": False, "ai_training_allowed": False, "clause_ref": "제9조"},
        "subcontractors": [],
    },
    {
        "name": "E택배",
        "service": "배송",
        "data_items": ["이름", "연락처", "주소"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "사전 서면 동의", "overseas_transfer_allowed": False, "ai_training_allowed": False, "clause_ref": "제10조"},
        "subcontractors": [],
    },
    {
        "name": "F결제",
        "service": "결제",
        "data_items": ["이름", "결제 정보"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "금지", "overseas_transfer_allowed": False, "ai_training_allowed": False, "clause_ref": "제8조"},
        "subcontractors": [],
    },
    {
        # 신규 문자 업체: 위탁 현황표에 등록 절차 진행 중 (위탁 계약 미체결)
        "name": "G신규문자",
        "service": "문자 발송",
        "data_items": ["연락처"],
        "storage_location": "국내",
        "status": "미등록",
        "contract": None,
        "subcontractors": [],
    },
    # ---- 시장 조사(국내 커머스 처리방침의 위탁 현황표)에서 자주 보이는 범주 ----
    {
        # 서버가 해외 리전: 재위탁 없이 위탁 단계에서 바로 국외 이전이 걸린다 (계약상 허용 → 고지·보호조치 조건)
        "name": "H클라우드",
        "service": "클라우드 인프라",
        "data_items": ["이름", "연락처", "주소", "주문 정보"],
        "storage_location": "해외",
        "contract": {"re_entrustment": "사전 서면 동의", "overseas_transfer_allowed": True, "ai_training_allowed": False, "clause_ref": "제14조"},
        "subcontractors": [],
    },
    {
        "name": "I인증",
        "service": "본인확인",
        "data_items": ["이름", "생년월일", "연락처", "본인확인값(CI/DI)"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "금지", "overseas_transfer_allowed": False, "ai_training_allowed": False, "clause_ref": "제7조"},
        "subcontractors": [],
    },
    {
        # 계약상 AI 학습 허용: 재위탁 없이 AI 학습 쟁점만 따로 볼 수 있다
        "name": "J추천",
        "service": "상품 추천·리뷰 분석",
        "data_items": ["주문 정보", "리뷰 내용", "접속 로그"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "금지", "overseas_transfer_allowed": False, "ai_training_allowed": True, "clause_ref": "제11조"},
        "subcontractors": [],
    },
    {
        # 최근 계약한 업체: 위탁 현황에는 등록됐지만 처리방침 개정 전이라 아직 공개되지 않았다
        "name": "K배송연동",
        "service": "배송 추적 연동",
        "data_items": ["이름", "연락처", "주소"],
        "storage_location": "국내",
        "contract": {"re_entrustment": "사전 서면 동의", "overseas_transfer_allowed": False, "ai_training_allowed": False, "clause_ref": "제10조"},
        "subcontractors": [],
    },
]

PARTNERS: list[dict] = [
    {"name": "판매자X", "provided_items": ["이름", "연락처", "배송지 주소"], "provision_purposes": ["주문 상품 배송·교환"]},
    {"name": "판매자Y", "provided_items": ["이름", "연락처", "배송지 주소"], "provision_purposes": ["주문 상품 배송·교환", "A/S 안내"]},
]

# 처리방침 공개 현황 — 수탁자 / 재수탁자 / 제공받는 자
POLICY_DISCLOSURES: list[dict] = [
    {"entity_name": "A고객센터", "role": "수탁자", "description": "고객 상담 및 민원 처리", "items": ["이름", "연락처", "주문 정보", "상담 녹취"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "알파AI", "role": "재수탁자", "description": "상담 내용 AI 요약 (A고객센터 재위탁)", "items": ["상담 녹취"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "B고객센터", "role": "수탁자", "description": "고객 상담 및 민원 처리", "items": ["이름", "연락처", "주문 정보", "상담 녹취"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "C고객센터", "role": "수탁자", "description": "고객 상담 및 민원 처리", "items": ["이름", "연락처", "주문 정보", "상담 녹취"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "D문자", "role": "수탁자", "description": "주문·배송 알림 및 마케팅 문자 발송", "items": ["연락처"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "E택배", "role": "수탁자", "description": "상품 배송", "items": ["이름", "연락처", "주소"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "F결제", "role": "수탁자", "description": "결제 처리 및 환불", "items": ["이름", "결제 정보"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "H클라우드", "role": "수탁자", "description": "서비스 운영 서버·데이터 보관 (해외 리전)", "items": ["이름", "연락처", "주소", "주문 정보"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "I인증", "role": "수탁자", "description": "회원 본인확인·휴대폰 인증", "items": ["이름", "생년월일", "연락처", "본인확인값(CI/DI)"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "J추천", "role": "수탁자", "description": "상품 추천 및 리뷰 분석", "items": ["주문 정보", "리뷰 내용", "접속 로그"], "revised_at": date(2025, 3, 15)},
    # K배송연동은 등록 수탁사지만 아직 처리방침에 공개되지 않았다
    {"entity_name": "판매자X", "role": "제공받는 자", "description": "주문 상품 배송·교환", "items": ["이름", "연락처", "배송지 주소"], "revised_at": date(2025, 3, 15)},
    {"entity_name": "판매자Y", "role": "제공받는 자", "description": "주문 상품 배송·교환, A/S 안내", "items": ["이름", "연락처", "배송지 주소"], "revised_at": date(2025, 3, 15)},
]

CONSENTS: list[dict] = [
    {"collection_channel": "회원가입", "marketing_consent": True, "marketing_channels": ["문자", "이메일", "앱 푸시"], "third_party_purposes": ["주문 상품 배송·교환"], "customer_count": 120_000, "consented_since": date(2024, 1, 1)},
    {"collection_channel": "비회원 주문", "marketing_consent": False, "marketing_channels": [], "third_party_purposes": ["주문 상품 배송·교환"], "customer_count": 35_000, "consented_since": date(2024, 1, 1)},
    {"collection_channel": "이벤트 응모", "marketing_consent": True, "marketing_channels": ["문자"], "third_party_purposes": [], "customer_count": 8_000, "consented_since": date(2025, 6, 1)},
]


# 시연 계정. 비밀번호는 모두 SEED_PASSWORD. 관리자는 계정·사내 데이터를 관리하고, 담당자는 검토한다
USERS: list[dict] = [
    {"employee_no": "KK0001", "name": "최관리", "dept": "정보시스템팀", "role": ADMIN},
    {"employee_no": "KK1001", "name": "김보안", "dept": "개인정보보호팀", "role": MANAGER},
    {"employee_no": "KK1002", "name": "이영희", "dept": "개인정보보호팀", "role": MANAGER},
]


def _clear(db: Session) -> None:
    for model in (Subcontractor, VendorContract, Vendor, Partner, PolicyDisclosure, Consent, User):
        db.execute(delete(model))


def seed(db: Session, *, reset: bool = True) -> None:
    if reset:
        _clear(db)
    for v in VENDORS:
        vendor = Vendor(
            name=v["name"],
            service=v["service"],
            data_items=v["data_items"],
            storage_location=v["storage_location"],
            status=v.get("status", "등록"),
            contract_start=date(2024, 1, 1),
            contract_end=date(2026, 12, 31),
        )
        if v["contract"]:
            vendor.contract = VendorContract(**v["contract"])
        for s in v["subcontractors"]:
            vendor.subcontractors.append(Subcontractor(**s))
        db.add(vendor)
    for p in PARTNERS:
        db.add(Partner(**p))
    for d in POLICY_DISCLOSURES:
        db.add(PolicyDisclosure(**d))
    for c in CONSENTS:
        db.add(Consent(**c))
    password = get_settings().seed_password
    for u in USERS:
        db.add(User(**u, password_hash=hash_password(password)))
    db.flush()


def main() -> None:
    create_all()
    with session_scope() as db:
        seed(db)
    print(f"seeded: vendors={len(VENDORS)} partners={len(PARTNERS)} disclosures={len(POLICY_DISCLOSURES)} consents={len(CONSENTS)} users={len(USERS)}")


if __name__ == "__main__":
    main()
