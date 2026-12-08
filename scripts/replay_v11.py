#!/usr/bin/env python3
"""Offline replay of saved V1.0 API responses; no network requests."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

import yaml
from deduplicate import NA, normalize_doi, normalize_title, title_similarity
from search_papers import openalex_record

FIELDS = ["paper_id", "title", "authors", "year", "journal", "doi", "abstract", "publication_type", "source_database", "landing_page_url", "open_access_status", "pdf_url", "matched_queries", "retrieval_date", "topics", "collections", "abstract_status", "doi_verification_status", "pdf_status", "suspected_duplicate_status", "review_status"]


def author_key(record):
    authors = record.get("authors")
    if not isinstance(authors, list) or not authors:
        return ""
    return normalize_title(authors[0])


def merge_records(records):
    """Merge identical DOI; do not merge uncertain DOI-free records."""
    result, index = [], {}
    for original in records:
        r = dict(original)
        doi = normalize_doi(r.get("doi"))
        if doi and doi in index:
            existing = result[index[doi]]
            for key in ("matched_queries", "topics", "collections"):
                existing[key] = list(dict.fromkeys(existing[key] + r[key]))
            for key, value in r.items():
                if existing.get(key) in (None, "", NA, []) and value not in (None, "", NA, []):
                    existing[key] = value
        else:
            if doi:
                index[doi] = len(result)
            result.append(r)
    return result


def suspected_pairs(records):
    pairs = []
    for i, a in enumerate(records):
        for j in range(i + 1, len(records)):
            b = records[j]
            if normalize_doi(a.get("doi")) == normalize_doi(b.get("doi")):
                continue
            if not author_key(a) or author_key(a) != author_key(b):
                continue
            if str(a.get("year")) in ("NA", "None", "") or str(a.get("year")) != str(b.get("year")):
                continue
            similarity = title_similarity(a.get("title"), b.get("title"))
            if similarity >= 0.90:
                pairs.append((i, j, similarity))
    return pairs


def round_robin(records, queries, limit):
    selected, seen, offsets = [], set(), {q: 0 for q in queries}
    buckets = {q: [i for i, r in enumerate(records) if q in r["matched_queries"]] for q in queries}
    while len(selected) < limit:
        progressed = False
        for q in queries:
            bucket = buckets[q]
            while offsets[q] < len(bucket) and bucket[offsets[q]] in seen:
                offsets[q] += 1
            if offsets[q] < len(bucket):
                i = bucket[offsets[q]]
                offsets[q] += 1
                seen.add(i)
                selected.append(records[i])
                progressed = True
                if len(selected) == limit:
                    break
        if not progressed:
            break
    return selected


def write_csv(path, records, fields=FIELDS):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for record in records:
            writer.writerow({k: json.dumps(record[k], ensure_ascii=False) if isinstance(record.get(k), list) else record.get(k, NA) for k in fields})


def load_replay(config, raw_dir, state_path):
    state = json.loads(state_path.read_text(encoding="utf-8"))
    entries = {entry["query"]: entry for entry in state["queries"].values()}
    records, queries = [], []
    for topic, info in config["topics"].items():
        for query in info["queries"]:
            queries.append(query)
            if query not in entries:
                raise ValueError("No saved state for query: " + query)
            matches = sorted((raw_dir / "openalex").glob("*/" + hashlib.sha256(query.encode()).hexdigest()[:10] + "_*.json"))
            if not matches:
                raise ValueError("No raw OpenAlex response for query: " + query)
            works = []
            for path in matches:
                works.extend(json.loads(path.read_text(encoding="utf-8")).get("results", []))
            for work in works[:int(info["max_results"])]:
                dates = [r.get("retrieval_date") for r in entries[query].get("records", []) if r.get("paper_id") == str(work.get("id", "")).rsplit("/", 1)[-1]]
                record = openalex_record(work, query, dates[0] if dates else NA)
                record.update(topics=[topic], collections=[info["kind"]])
                records.append(record)
    return records, queries


def enrich_saved(records, raw_dir):
    cache = {}
    for path in (raw_dir / "crossref").glob("*/*.json"):
        obj = json.loads(path.read_text(encoding="utf-8"))
        item = obj.get("message") or {}
        doi = normalize_doi(item.get("DOI"))
        if doi:
            cache[doi] = item
    for r in records:
        doi = normalize_doi(r.get("doi"))
        item = cache.get(doi)
        r["doi_verification_status"] = "verified_crossref" if item else ("not_checked" if doi else "no_doi")
        if item:
            r["source_database"] = "Crossref;OpenAlex"
            for key, value in (("abstract", item.get("abstract")), ("journal", (item.get("container-title") or [None])[0])):
                if r.get(key) in (None, "", NA) and value:
                    r[key] = value
        r["abstract_status"] = "available" if r.get("abstract") not in (None, "", NA) else "not_reported"
        r["pdf_status"] = "link_available" if r.get("pdf_url") not in (None, "", NA) else "not_reported"
        r["suspected_duplicate_status"] = "no_pair_detected"
        r["review_status"] = "needs_review"


def coverage(raw, unique, selected, queries):
    rows = []
    for q in queries:
        got = sum(q in r["matched_queries"] for r in raw)
        distinct = sum(q in r["matched_queries"] for r in unique)
        retained = sum(q in r["matched_queries"] for r in selected)
        rows.append({"query": q, "retrieved": got, "duplicates_within_query": got - distinct, "unique": distinct, "retained": retained, "truncated": distinct - retained})
    return rows


def process_records(raw, queries, raw_dir, out, mode, limit, extra=None, doi_status=None):
    """Shared online/offline aggregation, status, selection, and reporting."""
    unique = merge_records(raw)
    enrich_saved(unique, raw_dir)
    for record in unique:
        doi = normalize_doi(record.get("doi"))
        if record["doi_verification_status"] == "not_checked" and doi_status and doi in doi_status:
            record["doi_verification_status"] = doi_status[doi]
    pairs = suspected_pairs(unique)
    for i, j, _ in pairs:
        unique[i]["suspected_duplicate_status"] = unique[j]["suspected_duplicate_status"] = "needs_review"
    selected = round_robin(unique, queries, limit) if mode == "pilot" else list(unique)
    write_csv(out / "all_deduplicated.csv", unique)
    write_csv(out / "candidate_papers.csv", selected)
    for kind in ("experimental", "methods_reference"):
        write_csv(out / (kind + ".csv"), [r for r in selected if kind in r["collections"]])
    write_csv(out / "suspected_duplicates.csv", [{"paper_id_a": unique[i]["paper_id"], "paper_id_b": unique[j]["paper_id"], "doi_a": unique[i]["doi"], "doi_b": unique[j]["doi"], "title_a": unique[i]["title"], "title_b": unique[j]["title"], "similarity": score} for i,j,score in pairs], ["paper_id_a", "paper_id_b", "doi_a", "doi_b", "title_a", "title_b", "similarity"])
    stats = coverage(raw, unique, selected, queries)
    write_csv(out / "query_coverage.csv", stats, ["query", "retrieved", "duplicates_within_query", "unique", "retained", "truncated"])
    summary = {"mode": mode, "raw": len(raw), "doi_merged": len(raw)-len(unique), "unique": len(unique), "retained": len(selected), "truncated": len(unique)-len(selected), "suspected_pairs": len(pairs), "crossref_verified": sum(r["doi_verification_status"] == "verified_crossref" for r in selected), "consistency": len(raw) == len(unique) + (len(raw)-len(unique)) and len(unique) == len(selected) + (len(unique)-len(selected))}
    if extra:
        summary.update(extra)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# 文献数量流转", "", "- 原始命中：{}；DOI 合并：{}；去重后：{}；候选：{}；未纳入：{}。".format(summary["raw"], summary["doi_merged"], summary["unique"], summary["retained"], summary["truncated"]), "- 数量一致：{}；疑似重复对：{}。".format(summary["consistency"], summary["suspected_pairs"]), "", "| 检索词 | 获取 | 词内重复 | 去重后覆盖 | 保留 | 未保留 |", "|---|---:|---:|---:|---:|---:|"]
    lines.extend("| {query} | {retrieved} | {duplicates_within_query} | {unique} | {retained} | {truncated} |".format(**row) for row in stats)
    lines.extend(["", "同一文献可命中多个检索词，各词覆盖数不可相加作为总文献数。", "", "## 请求和错误", "", "```json", json.dumps(extra or {}, ensure_ascii=False, indent=2), "```", ""])
    (out / "search_report.md").write_text("\n".join(lines), encoding="utf-8")
    return summary


def main():
    p = argparse.ArgumentParser(description="V1.1 离线回放，无网络访问")
    p.add_argument("--mode", choices=["pilot", "full"], default="pilot")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--config", type=Path, default=Path("config/search_topics.yaml"))
    p.add_argument("--raw-dir", type=Path, default=Path("literature/raw_api"))
    p.add_argument("--state", type=Path, default=Path("literature/v1_0_backup/search_state.json"))
    p.add_argument("--output", type=Path, default=Path("literature/v1_1"))
    args = p.parse_args()
    if args.limit < 1:
        p.error("--limit must be positive")
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    raw, queries = load_replay(config, args.raw_dir, args.state)
    summary = process_records(raw, queries, args.raw_dir, args.output / args.mode, args.mode, args.limit)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
