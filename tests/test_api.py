from .scenarios import scenario1, scenario2, scenario3


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_judge_abc_comparison_and_history(client):
    verdicts = {}
    for vendor, sub in [("A고객센터", "알파AI"), ("B고객센터", "베타AI"), ("C고객센터", "감마AI")]:
        r = client.post("/judge", json=scenario1(vendor, sub).model_dump(mode="json"))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["type"] == "result"
        verdicts[vendor] = body["verdict"]
    assert verdicts == {"A고객센터": "가능", "B고객센터": "조건부 가능", "C고객센터": "불가"}

    hist = client.get("/history", params={"session_id": "s1-B고객센터"}).json()
    assert hist and hist[0]["verdict"] == "조건부 가능" and "재위탁" in hist[0]["issues"]

    assert hist[0]["counterparty_name"] == "B고객센터" and hist[0]["sub_vendor_name"] == "베타AI"
    # 쟁점별 판정과 이유도 목록에 나온다
    re_entrust = next(p for p in hist[0]["per_issue"] if p["issue"] == "재위탁")
    assert re_entrust["verdict"] == "조건부 가능" and re_entrust["reason"]
    assert hist[0]["need_info_question"] is None
    detail = client.get(f"/history/{hist[0]['id']}").json()
    assert detail["lookups"][0]["function"] == "get_vendor"

    stats = client.get("/stats/issues").json()
    assert stats["by_issue"]["재위탁"]["가능"] >= 2  # A, C(재위탁 자체는 허용)
    assert stats["overall"]["불가"] >= 1


def test_judge_need_info_not_counted_as_verdict(client):
    r = client.post("/judge", json=scenario1("없는업체", "베타AI").model_dump(mode="json"))
    assert r.json()["type"] == "need_info"
    assert client.get("/stats/issues").json()["need_info"] >= 1
    # 되물은 기록은 목록에 그때 물은 질문이 나온다
    asked = [h for h in client.get("/history").json() if h["response_type"] == "need_info"]
    assert asked and asked[0]["need_info_question"] and asked[0]["per_issue"] == []


def test_judge_scenarios_2_3(client):
    assert client.post("/judge", json=scenario2().model_dump(mode="json"), params={"save": "false"}).json()["verdict"] == "조건부 가능"
    assert client.post("/judge", json=scenario3().model_dump(mode="json"), params={"save": "false"}).json()["verdict"] == "불가"


def test_internal_endpoints(client):
    vendors = client.get("/internal/vendors").json()
    assert {v["name"] for v in vendors} >= {"A고객센터", "B고객센터", "C고객센터"}
    assert client.get("/internal/vendors/B고객센터/contract").json()["re_entrustment"] == "사전 서면 동의"
    assert client.get("/internal/vendors/없는업체").status_code == 404
    assert client.get("/internal/consents").json()["not_consented_channels"] == ["비회원 주문"]
    assert client.get("/internal/disclosures/알파AI", params={"role": "재수탁자"}).json()["disclosed"] is True


def test_tool_endpoints(client):
    defs = client.get("/tools/definitions").json()
    assert {d["name"] for d in defs} == {
        "get_vendor", "get_vendor_contract", "get_subcontractors", "get_partner", "check_policy_disclosure", "get_consent_status",
    }
    assert "재위탁" in client.get("/tools/mapping").json()["issues"]
    r = client.post("/tools/call", json={"name": "get_partner", "arguments": {"partner_name": "판매자X"}})
    assert r.json()["provision_purposes"] == ["주문 상품 배송·교환"]
    assert client.post("/tools/call", json={"name": "nope", "arguments": {}}).status_code == 404
    batch = client.post(
        "/tools/call/batch",
        json={"calls": [{"name": "get_vendor", "arguments": {"vendor_name": "A고객센터"}}, {"name": "get_vendor", "arguments": {"bad": 1}}]},
    ).json()
    assert batch[0]["ok"] is True and batch[1]["ok"] is False


def test_cors_origins_parsed_from_comma_separated_env():
    from app.config import Settings

    assert Settings(cors_allowed_origins="").cors_origins == []
    s = Settings(cors_allowed_origins="http://localhost:5173, https://precheck.example.com,")
    assert s.cors_origins == ["http://localhost:5173", "https://precheck.example.com"]
