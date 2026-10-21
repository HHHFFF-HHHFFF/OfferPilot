from types import SimpleNamespace

import pytest

from evals.rag_retrieval import (
    RetrievalCase,
    build_report,
    evaluate_retrieval,
    load_cases,
    metric_summary,
    source_name,
)


class FakeRetriever:
    def __init__(self, documents_by_query):
        self.documents_by_query = documents_by_query

    def invoke(self, query):
        return self.documents_by_query[query]


def document(source):
    return SimpleNamespace(metadata={"source": source})


def test_load_cases_loads_the_project_dataset():
    cases = load_cases()

    assert len(cases) == 18
    assert len({case.case_id for case in cases}) == len(cases)
    assert all(case.expected_sources for case in cases)
    assert {case.split for case in cases} == {"dev", "test"}
    assert sum(case.split == "dev" for case in cases) == 12
    assert sum(case.split == "test" for case in cases) == 6


def test_load_cases_rejects_duplicate_ids(tmp_path):
    cases_path = tmp_path / "invalid_cases.json"
    cases_path.write_text(
        '[{"id":"duplicate","query":"a","expected_sources":["a.md"]},'
        '{"id":"duplicate","query":"b","expected_sources":["b.md"]}]',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="重复"):
        load_cases(cases_path)


def test_source_name_uses_only_the_file_name():
    assert source_name(document(r"F:\project\data\knowledge_base\langgraph_architecture_notes.md")) == (
        "langgraph_architecture_notes.md"
    )


def test_evaluate_retrieval_calculates_recall_and_mrr():
    cases = [
        RetrievalCase("first", "q1", ("langgraph_architecture_notes.md",)),
        RetrievalCase("second", "q2", ("mcp_and_skills_notes.md",)),
        RetrievalCase("miss", "q3", ("rag_engineering_interview_qa.md",)),
    ]
    retriever = FakeRetriever(
        {
            "q1": [document("data/knowledge_base/langgraph_architecture_notes.md")],
            "q2": [document("data/knowledge_base/other.md"), document("data/knowledge_base/mcp_and_skills_notes.md")],
            "q3": [document("data/knowledge_base/other.md")],
        }
    )

    report = build_report(evaluate_retrieval(cases, retriever), k=3)

    assert report["summary"] == {"case_count": 3, "recall_at_3": 0.6667, "mrr": 0.5, "hit_count": 2}
    assert [case["case_id"] for case in report["failed_cases"]] == ["miss"]


def test_metric_summary_reports_multiple_cutoffs_and_ndcg():
    cases = [
        RetrievalCase("first", "q1", ("langgraph_architecture_notes.md",)),
        RetrievalCase("second", "q2", ("mcp_and_skills_notes.md",)),
    ]
    retriever = FakeRetriever(
        {
            "q1": [document("data/knowledge_base/langgraph_architecture_notes.md")],
            "q2": [document("data/knowledge_base/other.md"), document("data/knowledge_base/mcp_and_skills_notes.md")],
        }
    )

    summary = metric_summary(evaluate_retrieval(cases, retriever), (1, 3))

    assert summary["recall_at_1"] == 0.5
    assert summary["recall_at_3"] == 1.0
    assert summary["mrr_at_3"] == 0.75
    assert 0 < summary["ndcg_at_3"] <= 1
