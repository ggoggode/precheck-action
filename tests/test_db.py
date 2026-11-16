from sqlalchemy import select

from app.db.models import Consent, Partner, PolicyDisclosure, Vendor


def test_seed_vendors_abc(db):
    rows = {v.name: v for v in db.scalars(select(Vendor)).all()}
    assert rows["A고객센터"].contract.re_entrustment == "허용"
    assert rows["B고객센터"].contract.re_entrustment == "사전 서면 동의"
    assert rows["B고객센터"].subcontractors == []
    assert rows["C고객센터"].subcontractors[0].storage_location == "해외"
    assert rows["G신규문자"].status == "미등록" and rows["G신규문자"].contract is None


def test_seed_partner_and_consent(db):
    partner = db.scalar(select(Partner).where(Partner.name == "판매자X"))
    assert partner.provision_purposes == ["주문 상품 배송·교환"]
    member = db.scalar(select(Consent).where(Consent.collection_channel == "회원가입"))
    guest = db.scalar(select(Consent).where(Consent.collection_channel == "비회원 주문"))
    assert member.marketing_consent is True and guest.marketing_consent is False
    disclosed = db.scalars(select(PolicyDisclosure).where(PolicyDisclosure.entity_name == "알파AI")).all()
    assert disclosed[0].role == "재수탁자"
