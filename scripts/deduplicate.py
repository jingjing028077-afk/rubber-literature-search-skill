#!/usr/bin/env python3
# Provenance: methods informed by nature-skills' nature-academic-search
# dedup-engine; adapted with year matching and a different similarity threshold.
# See THIRD_PARTY_NOTICES.md and licenses/Apache-2.0.txt.
"""DOI-first deduplication for literature candidate records.

This module never discards retrieval provenance: source_database and
matched_queries are merged for every duplicate cluster.
"""
import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

NA = "NA"
DOI_RE = re.compile(r"(?:https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[-._;()/:a-z0-9]+)", re.I)
STOPWORDS = {"a", "an", "the", "in", "of", "for", "on", "to", "and", "with", "by", "et", "al"}


def normalize_doi(value):
    """Return a canonical lowercase DOI, or None when no DOI is supplied."""
    if not value or str(value).strip().upper() == NA:
        return None
    match = DOI_RE.search(str(value).strip())
    if not match:
        return None
    return match.group(1).rstrip(".,;:)").lower()


def normalize_title(value):
    text = unicodedata.normalize("NFKD", str(value or "")).lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(token for token in text.split() if token not in STOPWORDS)


def first_author_surname(authors):
    if isinstance(authors, str):
        try:
            authors = json.loads(authors)
        except json.JSONDecodeError:
            authors = [authors]
    if not authors:
        return ""
    name = str(authors[0]).strip().lower()
    return re.split(r"[,\s]+", name)[0]


def title_similarity(left, right):
    a, b = set(normalize_title(left).split()), set(normalize_title(right).split())
    return len(a & b) / len(a | b) if a and b else 0.0


def _as_list(value):
    if isinstance(value, list):
        return value
    if not value or value == NA:
        return []
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            return decoded if isinstance(decoded, list) else [str(decoded)]
        except json.JSONDecodeError:
            return [item.strip() for item in value.split(";") if item.strip()]
    return [str(value)]


def _merge(existing, incoming):
    """Keep the more complete record, merging only provenance/list fields."""
    def completeness(record):
        return sum(bool(record.get(k) and record.get(k) != NA) for k in
                   ("doi", "abstract", "journal", "authors", "pdf_url"))
    winner, loser = (existing, incoming) if completeness(existing) >= completeness(incoming) else (incoming, existing)
    winner = dict(winner)
    winner["source_database"] = ";".join(sorted(set(_as_list(existing.get("source_database")) + _as_list(incoming.get("source_database"))))) or NA
    winner["matched_queries"] = sorted(set(_as_list(existing.get("matched_queries")) + _as_list(incoming.get("matched_queries"))))
    for key, value in loser.items():
        if (not winner.get(key) or winner.get(key) == NA) and value not in (None, "", NA):
            winner[key] = value
    return winner


def deduplicate(records):
    """Return unique records and duplicate count.

    DOI is the primary key. DOI-free records are only merged when year and first
    author surname agree and normalized-title Jaccard similarity is >=0.95.
    """
    unique, doi_index = [], {}
    for raw in records:
        record = dict(raw)
        record["doi"] = normalize_doi(record.get("doi")) or NA
        if record.get("matched_queries") is None:
            record["matched_queries"] = []
        doi = normalize_doi(record.get("doi"))
        index = doi_index.get(doi) if doi else None
        if index is None and not doi:
            for candidate_index, candidate in enumerate(unique):
                if normalize_doi(candidate.get("doi")):
                    continue
                same_year = str(candidate.get("year", NA)) == str(record.get("year", NA)) and str(record.get("year", NA)) != NA
                same_author = first_author_surname(candidate.get("authors")) == first_author_surname(record.get("authors")) != ""
                if same_year and same_author and title_similarity(candidate.get("title"), record.get("title")) >= 0.95:
                    index = candidate_index
                    break
        if index is None:
            unique.append(record)
            if doi:
                doi_index[doi] = len(unique) - 1
        else:
            unique[index] = _merge(unique[index], record)
            merged_doi = normalize_doi(unique[index].get("doi"))
            if merged_doi:
                doi_index[merged_doi] = index
    return unique, len(records) - len(unique)


def main():
    parser = argparse.ArgumentParser(description="Deduplicate JSONL literature records")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    records = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line.strip()]
    unique, duplicates = deduplicate(records)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fields = sorted({key for record in unique for key in record})
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in unique:
            row = dict(record)
            for key in ("authors", "matched_queries"):
                if isinstance(row.get(key), list):
                    row[key] = json.dumps(row[key], ensure_ascii=False)
            writer.writerow(row)
    print(json.dumps({"input_records": len(records), "unique_records": len(unique), "duplicates": duplicates}, ensure_ascii=False))


if __name__ == "__main__":
    main()
