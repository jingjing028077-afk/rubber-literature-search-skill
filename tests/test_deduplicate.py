import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from deduplicate import deduplicate, normalize_doi
from search_papers import reconstruct_abstract


def test_normalize_doi_removes_url_case_and_terminal_punctuation():
    assert normalize_doi("https://doi.org/10.1000/ABC.1.") == "10.1000/abc.1"


def test_doi_dedup_merges_query_and_source_provenance():
    records = [
        {"title": "A rubber study", "doi": "10.1000/ABC", "authors": ["Li Jing"], "year": 2020, "source_database": "OpenAlex", "matched_queries": ["query one"], "abstract": "NA"},
        {"title": "A rubber study", "doi": "https://doi.org/10.1000/abc", "authors": ["Li Jing"], "year": 2020, "source_database": "Crossref", "matched_queries": ["query two"], "abstract": "full abstract"},
    ]
    unique, duplicates = deduplicate(records)
    assert duplicates == 1
    assert unique[0]["matched_queries"] == ["query one", "query two"]
    assert unique[0]["source_database"] == "Crossref;OpenAlex"
    assert unique[0]["abstract"] == "full abstract"


def test_no_doi_requires_year_author_and_near_identical_title():
    records = [
        {"title": "Mechanical properties of natural rubber compounds", "doi": "NA", "authors": ["Wang Wei"], "year": 2021, "source_database": "OpenAlex", "matched_queries": ["a"]},
        {"title": "Mechanical properties of the natural rubber compounds", "doi": "NA", "authors": ["Wang Wei"], "year": 2021, "source_database": "OpenAlex", "matched_queries": ["b"]},
        {"title": "Mechanical properties of natural rubber compounds", "doi": "NA", "authors": ["Zhang San"], "year": 2021, "source_database": "OpenAlex", "matched_queries": ["c"]},
    ]
    unique, duplicates = deduplicate(records)
    assert duplicates == 1
    assert len(unique) == 2


def test_openalex_inverted_index_is_reconstructed_in_position_order():
    assert reconstruct_abstract({"world": [1], "Hello": [0], "!": [2]}) == "Hello world !"
