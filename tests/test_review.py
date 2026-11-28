"""팀 API 명세서 형식(/review) 변환 테스트."""
from app.contract_adapter import convert, internal_key
from app.schemas import AiTraining, CounterpartyType, Issue, OurRole, StorageLocation
from app.schemas.contract import ReviewRequest, SpecEvidence

V = "@v2023-09-15"


def ev(key: str, article: str, law_area: str = "pipa", title: str = "개인정보 보호법", **over) -> dict:
    return {
        "chunk_id": key + V,
        "text": "조문 원문",
        "source_type": "law",
        "source_title": title,
        "law_area": law_area,
        "article": article,
        "article_key": key,
        "status": "current",
        "binding": "mandatory",
        "warnings": [],
        "is_valid": True,
        **over,
    }


EVIDENCES = [
    ev("PIPA:26:6", "제26조 제6항"),
    ev("PIPA:26:4", "제26조 제4항"),
    ev("PIPA:26:2", "제26조 제2항"),
    ev("PIPA:26:1", "제26조 제1항"),
    ev("PIPA:26:3", "제26조 제3항"),
    ev("PIPA:28의8:1", "제28조의8 제1항"),
    ev("PIPA:17:1", "제17조 제1항"),
    ev("PIPA:18:1", "제18조 제1항"),
    ev("PIPA:15:1", "제15조 제1항"),
    ev("PIPA:30:1", "제30조 제1항"),
    ev("NETWORK:50:1", "제50조 제1항", law_area="network", title="정보통신망법"),
]


def s1(vendor: str | None, sub: str | None, **slot_over) -> dict:
    """시나리오 ① 재위탁. 명세서 슬롯 + 3번이 요청한 확장 슬롯."""
    slots = {
        "issue_type": ["제공/위탁"],
        "data_origin": "our_member",
        "counterparty": "domestic_vendor",
        "counterparty_use": "delegated_only",
        "purpose": "service",
        "data_items": "general",
        "storage": "domestic_no_train",
        "law_area": ["pipa"],
        "counterparty_name": vendor,
        "sub_vendor_name": sub,
        "counterparty_relation": "sub_vendor",
        "purpose_detail": "상담 내용 요약",
    }
    slots.update(slot_over)
    return {
        "session_id": "t",
        "question": "재위탁 승인해도 되나요?",
        "slots": slots,
        "classify_result": {
            "status": "ok",
            "issues": [{"type": "re_entrust", "reason": "수탁사가 다시 맡김", "decided_by": "rule", "cited_chunk_ids": ["PIPA:26:6" + V]}],
            "risk_factors": ["ai_use"],
            "legal_requirements": [{"party": "entruster", "text": "재위탁 동의 여부 결정", "cited_chunk_ids": []}],
            "insufficient": [],
        },
        "evidences": EVIDENCES,
    }


def post(client, body: dict) -> dict:
    r = client.post("/review?save=false", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_abc_comparison_in_spec_format(client):
    verdicts = {}
    for vendor, sub in [("A고객센터", "알파AI"), ("B고객센터", "베타AI"), ("C고객센터", "감마AI")]:
        body = post(client, s1(vendor, sub))
        assert body["type"] == "result"
        verdicts[vendor] = body["verdict"]
    assert verdicts == {"A고객센터": "가능", "B고객센터": "조건부 가능", "C고객센터": "불가"}


def test_response_cites_real_chunk_ids(client):
    body = post(client, s1("B고객센터", "베타AI"))
    cited = [i for a in body["actions"] for i in a["evidence_ids"]]
    assert cited and all(i.endswith(V) for i in cited)
    assert "PIPA:26:6" + V in cited
    assert "PIPA:26:6" + V in body["documents"]["reply"]
    assert "PIPA-26-6" not in body["documents"]["reply"]
    assert "[의무]" in body["documents"]["reply"]


def test_without_vendor_name_asks_back(client):
    """확장 슬롯 없이 명세서 슬롯만 오면 업체명을 되묻는다."""
    body = post(client, s1(None, None))
    assert body["type"] == "need_info"
    assert body["missing"] == ["counterparty_name"]


def test_unknown_origin_asks_with_spec_slot_name(client):
    body = post(client, s1("B고객센터", "베타AI", data_origin=None))
    assert body["type"] == "need_info"
    assert body["missing"] == ["data_origin"]


def test_unknown_codes_do_not_reject_request(client):
    req = s1("B고객센터", "베타AI")
    req["evidences"] = [*EVIDENCES, {"chunk_id": "ISMS:2.3.1", "source_type": "guide", "binding": "cert_req"}]
    req["classify_result"]["risk_factors"] = ["no_ad_consent", "brand_new_code"]
    req["classify_result"]["issues"].append({"type": "collect_use"})
    body = post(client, req)
    assert body["verdict"] == "조건부 가능"
    joined = " ".join(body["warnings"])
    assert "brand_new_code" in joined and "수집 목적 내 이용" in joined
    assert "no_ad_consent" not in joined and "collect_use" not in joined


def test_invalid_evidence_is_not_cited(client):
    req = s1("B고객센터", "베타AI")
    req["evidences"] = [ev("PIPA:26:6", "제26조 제6항", is_valid=False), *EVIDENCES[1:]]
    body = post(client, req)
    cited = [i for a in body["actions"] for i in a["evidence_ids"]]
    assert "PIPA:26:6" + V not in cited
    assert any("제외" in w and "PIPA:26:6" in w for w in body["warnings"])


def test_scenario2_marketing(client):
    req = s1("D문자", None, counterparty_relation="vendor", purpose="marketing", purpose_detail=None)
    req["classify_result"]["issues"] = [{"type": "ad_message"}, {"type": "entrust"}]
    req["classify_result"]["risk_factors"] = []
    body = post(client, req)
    assert body["verdict"] == "조건부 가능"
    assert any(i.startswith("NETWORK:50:1") for a in body["actions"] for i in a["evidence_ids"])


def test_scenario3_third_party(client):
    req = s1("판매자X", None, counterparty_relation="seller", counterparty_use="own_use", purpose="event", purpose_detail=None)
    req["classify_result"]["issues"] = [{"type": "provide"}]
    req["classify_result"]["risk_factors"] = []
    assert post(client, req)["verdict"] == "불가"


def test_undetermined_type_returns_branches(client):
    """1번이 type=null + branches를 주면 갈래별로 판정해 판단 불가 + 갈래별 결론을 돌려준다."""
    req = s1("판매자X", None, counterparty_relation=None, counterparty_use="unknown", purpose="event", purpose_detail=None)
    req["classify_result"]["risk_factors"] = []
    req["classify_result"]["issues"] = [
        {
            "type": None,
            "branches": [
                {"if": {"counterparty_use": "delegated_only"}, "type": "entrust"},
                {"if": {"counterparty_use": "own_use"}, "type": "provide"},
            ],
        }
    ]
    body = post(client, req)
    assert body["type"] == "result"
    assert body["verdict"] == "판단 불가"
    assert len(body["branches"]) == 2
    by_cond = {b["condition"]: b["verdict"] for b in body["branches"]}
    assert by_cond["상대방 용도: 자기 용도로도 씀 → 제3자 제공"] == "불가"
    assert "counterparty_use" in body["missing"]


def test_slot_conversion():
    spec = ReviewRequest.model_validate(s1("C고객센터", "감마AI", storage="foreign", counterparty_relation=None))
    slots = convert(spec).request.slots
    assert slots.our_role == OurRole.CONTROLLER
    assert slots.counterparty == CounterpartyType.SUB_VENDOR  # 관계 슬롯이 없으면 처리 유형으로 추정
    assert slots.storage_location == StorageLocation.OVERSEAS
    assert slots.ai_training == AiTraining.UNKNOWN
    assert slots.data_items == ["일반 개인정보"]

    split = ReviewRequest.model_validate(s1("C고객센터", "감마AI", storage="foreign", storage_location="foreign", ai_training="yes"))
    slots = convert(split).request.slots
    assert (slots.storage_location, slots.ai_training) == (StorageLocation.OVERSEAS, AiTraining.YES)
    assert convert(split).request.classification.issues == [Issue.RE_ENTRUSTMENT]


# ---------- 1번 실제 응답으로 확인된 문제 (2026-11-19) ----------
def test_unknown_origin_question_asks_about_origin_not_role(client):
    """채울 슬롯이 data_origin이면 질문도 정보 출처를 물어야 한다."""
    body = post(client, s1("B고객센터", "베타AI", data_origin=None))
    assert body["missing"] == ["data_origin"]
    assert "다른 회사에서 받은 정보" in body["question"]
    assert "수탁자" not in body["question"]


def _provide(name: str, relation: str | None, evidences: list[dict]) -> dict:
    req = s1(name, None, counterparty_relation=relation, counterparty_use="own_use", purpose="event", purpose_detail=None)
    req["classify_result"]["issues"] = [{"type": "provide"}]
    req["classify_result"]["risk_factors"] = []
    req["evidences"] = evidences
    return req


def test_whole_article_evidence_is_cited_for_its_paragraphs(client):
    """1번이 조 전체(제17조)를 한 근거로 주면, 제17조 제1항을 요구하는 쟁점·조치에 그 근거를 인용한다."""
    whole_17 = ev("PIPA:17", "제17조")
    body = post(client, _provide("판매자X", "seller", [whole_17, ev("PIPA:26:1", "제26조 제1항")]))
    issue = body["per_issue"][0]
    assert issue["issue"] == "제3자 제공"
    assert issue["evidence_ids"] == ["PIPA:17" + V]
    assert "PIPA:17" + V in body["documents"]["reply"]
    assert "PIPA-17-1" not in body["documents"]["reply"]


def test_whole_article_evidence_for_network_act(client):
    req = s1("D문자", None, counterparty_relation="vendor", purpose="marketing", purpose_detail=None)
    req["classify_result"]["issues"] = [{"type": "ad_message"}]
    req["classify_result"]["risk_factors"] = []
    req["evidences"] = [ev("NETWORK_ACT:50", "제50조", law_area="network", title="정보통신망법")]
    body = post(client, req)
    assert body["per_issue"][0]["evidence_ids"] == ["NETWORK_ACT:50" + V]

    # law_area가 빠져 와도 문서 코드(NETWORK_ACT)로 알아본다
    req["evidences"] = [{"chunk_id": "NETWORK_ACT:50" + V, "source_type": "law", "status": "current", "binding": "mandatory"}]
    assert post(client, req)["per_issue"][0]["evidence_ids"] == ["NETWORK_ACT:50" + V]


def test_paragraph_evidence_wins_over_whole_article(client):
    body = post(client, _provide("판매자X", "seller", [ev("PIPA:17", "제17조"), ev("PIPA:17:1", "제17조 제1항")]))
    assert body["per_issue"][0]["evidence_ids"] == ["PIPA:17:1" + V]


def test_whole_article_does_not_match_branch_article():
    """제28조는 제28조의8이 아니다."""
    from app.contract_adapter import convert_evidences

    _, id_map, _ = convert_evidences([SpecEvidence.model_validate(ev("PIPA:28", "제28조"))])
    assert id_map == {}
    _, id_map, _ = convert_evidences([SpecEvidence.model_validate(ev("PIPA:28-8", "제28조의8"))])
    assert id_map == {"PIPA-28-8-1": "PIPA:28-8" + V}


def test_same_chunk_is_not_cited_twice(client):
    """조 전체 근거 하나가 여러 항의 근거가 돼도 응답에는 한 번만 나온다."""
    req = s1("G신규문자", None, counterparty_relation="vendor")
    req["classify_result"]["issues"] = [{"type": "entrust"}]
    req["classify_result"]["risk_factors"] = []
    req["evidences"] = [ev("PIPA:26", "제26조")]
    body = post(client, req)
    ids = body["per_issue"][0]["evidence_ids"]
    assert ids == ["PIPA:26" + V]
    assert body["documents"]["reply"].count("- PIPA:26" + V) == 1


def test_third_party_that_is_not_a_seller_is_not_looked_up_as_seller(client):
    """입점 판매자가 아닌 제3자(제휴 카드사 등)는 '판매자 목록에 없다'고 되묻지 않고 동의·공개를 조건으로 건다."""
    for relation in ("third_party", None):
        body = post(client, _provide("제휴카드사", relation, EVIDENCES))
        assert body["type"] == "result", body
        assert body["verdict"] == "조건부 가능"
        assert body["per_issue"][0]["internal"]["제공받는 자 등록"] == "미등록"
        assert any("제3자 제공 동의" in a["text"] for a in body["actions"])
        assert body["documents"]["policy_revision"] and "제휴카드사" in body["documents"]["policy_revision"]


def test_unknown_seller_still_asks_back(client):
    body = post(client, _provide("판매자Z", "seller", EVIDENCES))
    assert body["type"] == "need_info"
    assert body["missing"] == ["counterparty_name"]


def test_branch_note_explains_the_branch_issue_not_another_issue(client):
    """갈래 카드 설명은 그 갈래의 쟁점(제공·위탁) 이유여야 한다. 함께 있는 광고성 정보 쟁점의 이유가 나오면 안 된다."""
    req = s1("D문자", None, counterparty_relation=None, counterparty_use="unknown", purpose="event", purpose_detail=None)
    req["classify_result"]["risk_factors"] = []
    req["classify_result"]["issues"] = [
        {"type": "ad_message"},
        {
            "type": None,
            "branches": [
                {"if": {"counterparty_use": "own_use"}, "type": "provide"},
                {"if": {"counterparty_use": "delegated_only"}, "type": "entrust"},
            ],
        },
    ]
    body = post(client, req)
    notes = {b["condition"]: b["note"] for b in body["branches"]}
    provide = notes["상대방 용도: 자기 용도로도 씀 → 제3자 제공"]
    entrust = notes["상대방 용도: 맡긴 일만 함 → 위탁"]
    assert "제공받는 자로 등록돼 있지 않아" in provide
    assert "수탁사" in entrust
    assert provide != entrust
    assert all("마케팅 동의" not in n for n in (provide, entrust))


def test_relation_is_not_inferred_as_seller():
    req = _provide("제휴카드사", None, EVIDENCES)
    slots = convert(ReviewRequest.model_validate(req)).request.slots
    assert slots.counterparty == CounterpartyType.THIRD_PARTY


def test_internal_key():
    assert internal_key(SpecEvidence(chunk_id="PIPA:26:6" + V, article_key="PIPA:26:6")) == "PIPA-26-6"
    assert internal_key(SpecEvidence(chunk_id="PIPA:26:6" + V)) == "PIPA-26-6"
    assert internal_key(SpecEvidence(chunk_id="PIPA-26-6")) == "PIPA-26-6"
    assert internal_key(SpecEvidence(chunk_id="x", article_key="PIPA:28의8:1")) == "PIPA-28-8-1"
    assert internal_key(SpecEvidence(chunk_id="x", article_key="NETWORK:50:1", law_area="network", source_type="law")) == "ICNA-50-1"
    assert internal_key(SpecEvidence(chunk_id="GUIDE:위탁안내서:3-2", source_type="guide")) is None


def test_kb_risk_codes_are_understood(client):
    """1번(kb) RiskFactor 코드: 판정에 반영되는 코드는 알 수 없는 코드로 경고하지 않는다."""
    req = s1("판매자X", None, counterparty_relation="seller", counterparty_use="own_use", purpose="event", purpose_detail=None)
    req["classify_result"]["issues"] = [{"type": "provide"}]
    req["classify_result"]["risk_factors"] = ["recipient_own_purpose", "bundled_consent"]
    body = post(client, req)
    joined = " ".join(body["warnings"])
    assert body["verdict"] == "불가"
    assert "알 수 없는 risk_factor" not in joined
    assert "동의 항목을 구분해" in joined


def test_sensitive_data_code_asks_for_review(client):
    req = s1("B고객센터", "베타AI")
    req["classify_result"]["risk_factors"] = ["sensitive_data"]
    body = post(client, req)
    assert body["verdict"] == "판단 불가"
    assert any("민감정보" in w for w in body["warnings"])


REUSE_BRANCHES = [
    {"if": {"purpose_relation": "covered"}, "type": "collect_use"},
    {"if": {"purpose_relation": "related"}, "type": "collect_use"},
    {"if": {"purpose_relation": "unrelated"}, "type": "extra_purpose"},
]


def test_reuse_for_ads_is_resolved_by_marketing_consent(client):
    """보유 회원 정보를 광고에 다시 쓰는 갈래는 사내 마케팅 동의 현황으로 확정한다 (판단 불가로 두지 않는다)."""
    req = s1("D문자", None, counterparty_relation="vendor", purpose="marketing", purpose_detail=None)
    req["classify_result"]["risk_factors"] = []
    req["classify_result"]["issues"] = [{"type": "ad_message"}, {"type": None, "branches": REUSE_BRANCHES}]
    body = post(client, req)
    assert body["verdict"] == "조건부 가능"
    assert body["branches"] == []
    assert "purpose_relation" not in body["missing"]
    assert any("동의받은 목적 안의 이용" in w for w in body["warnings"])


def test_reuse_for_ads_without_consent_needs_consent_first(client):
    """마케팅 동의가 없는 경로(비회원 주문) 고객에게 광고하면 수집 목적 밖의 이용 → 동의를 먼저 받는 조건부 가능."""
    req = s1(None, None, counterparty="none", counterparty_relation=None, purpose="marketing", purpose_detail=None,
             collection_channel="비회원 주문")
    req["classify_result"]["risk_factors"] = []
    req["classify_result"]["issues"] = [{"type": "ad_message"}, {"type": None, "branches": REUSE_BRANCHES}]
    body = post(client, req)
    assert body["verdict"] == "조건부 가능"
    assert body["branches"] == []
    assert any("동의를 먼저 받은" in w for w in body["warnings"])
    assert not any("동의받은 목적 안의 이용" in w for w in body["warnings"])


def test_reuse_without_ads_keeps_branches_with_korean_labels(client):
    """광고가 아닌 재이용(통계 등)은 사내 데이터로 정할 수 없어 갈래를 남긴다. 코드 대신 한글 이름을 쓴다."""
    req = s1("B고객센터", "베타AI", purpose="analytics", purpose_detail=None)
    req["classify_result"]["risk_factors"] = []
    req["classify_result"]["issues"] = [{"type": None, "branches": REUSE_BRANCHES}]
    body = post(client, req)
    assert body["verdict"] == "판단 불가"
    text = " ".join([*body["warnings"], *body["missing"], *(b["condition"] for b in body["branches"])])
    assert "collect_use" not in text and "수집 목적 내 이용" in text
    assert any(b["condition"].startswith("당초 수집 목적과의 관련성: 당초 목적에 포함") for b in body["branches"])
