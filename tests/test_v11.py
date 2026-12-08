import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from replay_v11 import merge_records, round_robin, suspected_pairs, coverage


def record(pid, doi, q, title="Rubber strength test", author="Jane Smith", year=2020):
    return {"paper_id": pid, "doi": doi, "title": title, "authors": [author], "year": year, "matched_queries": [q], "topics": ["basic"], "collections": ["experimental"]}


def test_round_robin_distributes_selection():
    records = [record(str(i), "10.1234/" + str(i), "a" if i < 5 else "b") for i in range(10)]
    selected = round_robin(records, ["a", "b"], 4)
    assert [r["matched_queries"][0] for r in selected] == ["a", "b", "a", "b"]


def test_cross_doi_duplicates_are_only_flagged():
    a = record("a", "10.1234/a", "a", "Rubber strength: test")
    b = record("b", "10.1234/b", "b", "Rubber strength test")
    unique = merge_records([a, b])
    assert len(unique) == 2
    assert len(suspected_pairs(unique)) == 1


def test_counts_and_overlapping_query_provenance():
    raw = [record("a", "10.1234/a", "a"), record("a", "10.1234/a", "b"), record("c", "10.1234/c", "b")]
    unique = merge_records(raw)
    selected = round_robin(unique, ["a", "b"], 1)
    assert len(raw) == len(unique) + 1
    assert len(unique) == len(selected) + 1
    stats = coverage(raw, unique, selected, ["a", "b"])
    assert stats[0]["retained"] == 1 and stats[1]["retained"] == 1
    assert stats[1]["truncated"] == 1
