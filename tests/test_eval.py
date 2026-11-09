from evals.cases import CASES
from evals.run_eval import has_failure, run_case, summarize


def test_eval_cases_all_pass(db):
    results = [run_case(db, c) for c in CASES]
    bad = [r for r in results if has_failure(r)]
    assert not bad, [(r.id, r.actual_verdict, r.issue_ok, r.issue_total, r.lookups_actual, r.missing_actions, r.excess_actions, r.doc_problems) for r in bad]
    summary = summarize(results)
    assert summary["사내 맞춤 판정 일치율"].endswith("(100%)")
    assert summary["쟁점별 판정 정확도"].endswith("(100%)")
    assert summary["판단 보류 정확도"].endswith("(100%)")


def test_ablation_changes_verdicts(db):
    """사내 연동을 끄면 계약 조건에 따른 A/B/C 차이가 사라진다 (비교 실험 근거)."""
    results = {r.id: r for r in (run_case(db, c) for c in CASES if c.group == "계약 변형")}
    assert {results["s1-A"].actual_verdict, results["s1-B"].actual_verdict, results["s1-C"].actual_verdict} == {"가능", "조건부 가능", "불가"}
    assert results["s1-A"].ablation_verdict == results["s1-B"].ablation_verdict == results["s1-C"].ablation_verdict
