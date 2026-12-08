import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import search_papers


class Response:
    status_code = 200
    headers = {}
    text = ""

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


def work(number, doi):
    return {"id": "https://openalex.org/W" + str(number), "title": "Rubber " + str(number), "doi": "https://doi.org/" + doi, "publication_year": 2020, "authorships": [{"author": {"display_name": "Jane Smith"}}]}


@pytest.mark.parametrize("mode,expected", [("pilot", 2), ("full", 3)])
def test_online_entry_with_mocked_api_and_cache(tmp_path, monkeypatch, mode, expected):
    monkeypatch.chdir(tmp_path)
    Path("config").mkdir()
    Path("config/search_queries.yaml").write_text(yaml.safe_dump({"search": {"year_from": 2015, "year_to": None, "max_results_per_query": 2, "max_unique_candidates": 2, "request_timeout_seconds": 1, "max_retries": 0, "openalex_delay_seconds": 0, "crossref_delay_seconds": 0}}))
    Path("config/search_topics.yaml").write_text(yaml.safe_dump({"topics": {"basic": {"kind": "experimental", "max_results": 2, "queries": ["first", "second"]}}}))
    calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        calls.append((url, params))
        if url == search_papers.OPENALEX_WORKS:
            results = [work(1, "10.1234/a"), work(2, "10.1234/b")] if params["search"] == "first" else [work(1, "10.1234/a"), work(3, "10.1234/c")]
            return Response({"results": results, "meta": {"next_cursor": None}})
        doi = url.rsplit("/", 1)[-1].replace("%2F", "/")
        return Response({"message": {"DOI": doi}})

    monkeypatch.setattr(search_papers.requests.Session, "get", get)
    monkeypatch.setattr(sys, "argv", ["search_papers.py", "--mode", mode])
    assert search_papers.main() == 0
    summary = json.loads(Path("literature/v1_1/online", mode, "summary.json").read_text())
    assert (summary["raw"], summary["doi_merged"], summary["unique"], summary["retained"]) == (4, 1, 3, expected)
    assert summary["crossref_verified"] == expected
    assert summary["consistency"] is True
    assert len(calls) == 5
    calls.clear()
    assert search_papers.main() == 0
    assert calls == []


def test_online_pagination_and_exhaustion_preserves_first_page(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("config").mkdir()
    search = {"year_from": None, "year_to": None, "max_results_per_query": 2, "max_unique_candidates": 2, "request_timeout_seconds": 1, "max_retries": 0, "openalex_delay_seconds": 0, "crossref_delay_seconds": 0}
    Path("config/search_queries.yaml").write_text(yaml.safe_dump({"search": search}))
    Path("config/search_topics.yaml").write_text(yaml.safe_dump({"topics": {"basic": {"kind": "experimental", "max_results": 2, "queries": ["first"]}}}))
    calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        calls.append(params["cursor"])
        if len(calls) == 1:
            return Response({"results": [work(1, "10.1234/a")], "meta": {"next_cursor": "next"}})
        response = Response({})
        response.status_code = 429
        response.text = "daily_budget"
        return response

    monkeypatch.setattr(search_papers.requests.Session, "get", get)
    monkeypatch.setattr(sys, "argv", ["search_papers.py", "--mode", "full"])
    assert search_papers.main() == 2
    summary = json.loads(Path("literature/v1_1/online/full/summary.json").read_text())
    assert calls == ["*", "next"]
    assert summary["raw"] == 1 and summary["status"] == "stopped_error"
    assert json.loads(Path("literature/state/search_state.json").read_text())["queries"]
