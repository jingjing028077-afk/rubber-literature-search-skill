#!/usr/bin/env python3
# Provenance: OpenAlex abstract reconstruction informed by nature-skills'
# nature-academic-search; adapted with type and missing-value handling.
# See THIRD_PARTY_NOTICES.md and licenses/Apache-2.0.txt.
"""Low-cost, restartable OpenAlex discovery + Crossref DOI verification.

No LLM and no full-text download are used. Raw JSON responses are retained
unchanged under literature/raw_api/ and all candidate metadata remains traceable
to its source query.
"""
import argparse
import csv
import hashlib
import json
import os
import random
import sys
import time
from decimal import Decimal, InvalidOperation
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deduplicate import NA, deduplicate, normalize_doi

OPENALEX_WORKS = "https://api.openalex.org/works"
CROSSREF_WORKS = "https://api.crossref.org/works/"
OUTPUT_FIELDS = ["paper_id", "title", "authors", "year", "journal", "doi", "abstract", "publication_type", "source_database", "landing_page_url", "open_access_status", "pdf_url", "matched_queries", "retrieval_date"]


def load_dotenv(path):
    """Read a local .env without requiring python-dotenv; never print values."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def na(value):
    return value if value not in (None, "", [], {}) else NA


def reconstruct_abstract(inverted_index):
    if not isinstance(inverted_index, dict) or not inverted_index:
        return NA
    positions = []
    for word, offsets in inverted_index.items():
        for offset in offsets or []:
            if isinstance(offset, int):
                positions.append((offset, word))
    return " ".join(word for _, word in sorted(positions)) or NA


def iso_year(work):
    return na(work.get("publication_year"))


def openalex_record(work, query, retrieved):
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    best_oa = work.get("best_oa_location") or {}
    authors = [a.get("author", {}).get("display_name") for a in work.get("authorships", []) if a.get("author", {}).get("display_name")]
    work_id = str(work.get("id") or "").rsplit("/", 1)[-1]
    return {
        "paper_id": work_id or NA,
        "title": na(work.get("title")),
        "authors": authors or NA,
        "year": iso_year(work),
        "journal": na(source.get("display_name")),
        "doi": normalize_doi(work.get("doi")) or NA,
        "abstract": reconstruct_abstract(work.get("abstract_inverted_index")),
        "publication_type": na(work.get("type")),
        "source_database": "OpenAlex",
        "landing_page_url": na(location.get("landing_page_url") or work.get("doi")),
        "open_access_status": na((work.get("open_access") or {}).get("oa_status")),
        "pdf_url": na(best_oa.get("pdf_url") or location.get("pdf_url")),
        "matched_queries": [query],
        "retrieval_date": retrieved,
    }


class APIClient:
    def __init__(self, session, timeout, retries, delay, report):
        self.session, self.timeout, self.retries, self.delay, self.report = session, timeout, retries, delay, report
        self.last_request_at = 0.0

    def get(self, url, params=None, headers=None, source="unknown"):
        for attempt in range(self.retries + 1):
            elapsed = time.monotonic() - self.last_request_at
            if elapsed < self.delay:
                time.sleep(self.delay - elapsed)
            try:
                response = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
                self.last_request_at = time.monotonic()
                self.report["requests"][source] = self.report["requests"].get(source, 0) + 1
                credit = response.headers.get("X-RateLimit-Credits-Used")
                if credit and source == "OpenAlex":
                    try:
                        totals = self.report.setdefault("credits_used", {})
                        totals[source] = str(Decimal(totals.get(source, "0")) + Decimal(credit))
                    except InvalidOperation:
                        pass
                for key in ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Credits-Used", "X-RateLimit-Reset", "x-rate-limit-limit", "x-rate-limit-interval", "x-concurrency-limit", "x-rate-limit-type"):
                    if response.headers.get(key):
                        self.report["rate_headers"].setdefault(source, {})[key] = response.headers[key]
                if response.status_code == 429:
                    retry_after = float(response.headers.get("Retry-After", "1"))
                    if "daily_budget" in response.text.lower() or attempt == self.retries:
                        self.report["errors"].append({"source": source, "status": 429, "message": "rate limit or budget exhausted; run stopped"})
                        raise RuntimeError("API rate limit or daily budget exhausted")
                    time.sleep(max(retry_after, self.delay) + random.random() * 0.2)
                    continue
                response.raise_for_status()
                return response
            except (requests.RequestException, ValueError) as exc:
                if attempt == self.retries:
                    self.report["errors"].append({"source": source, "message": type(exc).__name__, "status": getattr(getattr(exc, "response", None), "status_code", None)})
                    raise
                time.sleep((2 ** attempt) * self.delay + random.random() * 0.2)


def save_raw(raw_dir, source, run_id, label, payload):
    folder = raw_dir / source / run_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (label + ".json")
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def build_openalex_params(query, config, cursor, api_key, mailto):
    search = config["search"]
    filters = []
    if search.get("year_from") is not None:
        filters.append("from_publication_date:{}-01-01".format(search["year_from"]))
    if search.get("year_to") is not None:
        filters.append("to_publication_date:{}-12-31".format(search["year_to"]))
    params = {"search": query, "per_page": min(100, int(search["max_results_per_query"])), "cursor": cursor}
    if filters:
        params["filter"] = ",".join(filters)
    if api_key:
        params["api_key"] = api_key
    if mailto:
        params["mailto"] = mailto
    return params


def crossref_enrich(record, client, raw_dir, run_id, mailto):
    doi = normalize_doi(record.get("doi"))
    if not doi:
        return record
    headers = {"User-Agent": "RubberLiteratureV1/1.0 (mailto:{})".format(mailto)} if mailto else {"User-Agent": "RubberLiteratureV1/1.0"}
    params = {"mailto": mailto} if mailto else None
    response = client.get(CROSSREF_WORKS + quote(doi, safe=""), params=params, headers=headers, source="Crossref")
    payload = response.json()
    save_raw(raw_dir, "crossref", run_id, hashlib.sha256(doi.encode()).hexdigest()[:16], payload)
    item = payload.get("message") or {}
    enriched = dict(record)
    enriched["source_database"] = ";".join(sorted(set(str(record["source_database"]).split(";") + ["Crossref"])))
    title = (item.get("title") or [None])[0]
    journal = (item.get("container-title") or [None])[0]
    abstract = item.get("abstract")
    fields = {"title": title, "journal": journal, "abstract": abstract, "publication_type": item.get("type"), "landing_page_url": item.get("URL")}
    for key, value in fields.items():
        if enriched.get(key) in (None, "", NA) and value:
            enriched[key] = value
    if enriched.get("year") in (None, "", NA):
        parts = ((item.get("published-print") or item.get("published-online") or item.get("issued") or {}).get("date-parts") or [[None]])[0]
        enriched["year"] = parts[0] if parts and parts[0] else NA
    if enriched.get("authors") in (None, "", NA):
        names = [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in item.get("author", [])]
        enriched["authors"] = names or NA
    return enriched


def write_csv(records, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        for record in records:
            row = {field: record.get(field, NA) for field in OUTPUT_FIELDS}
            for list_field in ("authors", "matched_queries"):
                if isinstance(row[list_field], list):
                    row[list_field] = json.dumps(row[list_field], ensure_ascii=False)
            writer.writerow(row)


def missing_rates(records):
    if not records:
        return {field: "NA" for field in OUTPUT_FIELDS}
    return {field: round(sum(record.get(field) in (None, "", NA, []) for record in records) / len(records), 4) for field in OUTPUT_FIELDS}


def write_report(report, path):
    lines = ["# 文献检索报告", "", "- 运行日期：{}".format(report["run_date"]), "- 状态：{}".format(report["status"]), "- OpenAlex 原始命中：{}".format(report["openalex_records"]), "- 去重后候选：{}".format(report["unique_records"]), "- 重复记录：{}".format(report["duplicates"]), "- Crossref DOI 核验成功：{}".format(report["crossref_verified"]), "", "## 各数据库请求量", ""]
    for source, count in report["requests"].items(): lines.append("- {}：{}".format(source, count))
    lines.extend(["", "## 缺失字段比例", ""])
    for field, value in report["missing_rates"].items(): lines.append("- {}：{}".format(field, value))
    lines.extend(["", "## 接口额度与限速响应头", "", "```json", json.dumps(report["rate_headers"], ensure_ascii=False, indent=2), "```,".rstrip(","), "", "## 错误信息", ""])
    if report["errors"]:
        for error in report["errors"]: lines.append("- " + json.dumps(error, ensure_ascii=False))
    else: lines.append("- 无")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def legacy_main():
    parser = argparse.ArgumentParser(description="OpenAlex + Crossref 文献检索（不下载全文）")
    parser.add_argument("--config", type=Path, default=Path("config/search_queries.yaml"))
    parser.add_argument("--max-unique", type=int, default=None, help="覆盖配置中的去重后上限")
    parser.add_argument("--refresh-completed", action="store_true", help="重新检索已完成的检索词")
    parser.add_argument("--skip-crossref", action="store_true", help="仅用于调试；正常运行请勿使用")
    args = parser.parse_args()
    load_dotenv(Path(".env"))
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    search = config["search"]
    max_unique = args.max_unique or int(search["max_unique_candidates"])
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    retrieved = date.today().isoformat()
    raw_dir, state_path = Path("literature/raw_api"), Path("literature/state/search_state.json")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"queries": {}}
    report = {"run_date": retrieved, "status": "completed", "openalex_records": 0, "unique_records": 0, "duplicates": 0, "crossref_verified": 0, "requests": {}, "rate_headers": {}, "errors": [], "missing_rates": {}}
    client = APIClient(requests.Session(), float(search["request_timeout_seconds"]), int(search["max_retries"]), float(search["openalex_delay_seconds"]), report)
    api_key, oa_mailto, cr_mailto = os.getenv("OPENALEX_API_KEY"), os.getenv("OPENALEX_MAILTO"), os.getenv("CROSSREF_MAILTO")
    all_records = []
    try:
        for query in search["queries"]:
            fingerprint = hashlib.sha256(json.dumps({"query": query, "year_from": search.get("year_from"), "year_to": search.get("year_to"), "limit": search["max_results_per_query"]}, sort_keys=True).encode()).hexdigest()
            checkpoint = state["queries"].get(fingerprint, {})
            if checkpoint.get("complete") and not args.refresh_completed:
                all_records.extend(checkpoint.get("records", []))
                continue
            cursor = checkpoint.get("cursor", "*")
            records = checkpoint.get("records", [])
            while len(records) < int(search["max_results_per_query"]):
                params = build_openalex_params(query, config, cursor, api_key, oa_mailto)
                response = client.get(OPENALEX_WORKS, params=params, source="OpenAlex")
                payload = response.json()
                save_raw(raw_dir, "openalex", run_id, "{}_{}".format(hashlib.sha256(query.encode()).hexdigest()[:10], len(records) // 100 + 1), payload)
                works = payload.get("results", [])
                records.extend(openalex_record(work, query, retrieved) for work in works[:int(search["max_results_per_query"]) - len(records)])
                cursor = (payload.get("meta") or {}).get("next_cursor")
                state["queries"][fingerprint] = {"query": query, "cursor": cursor, "records": records, "complete": not cursor or not works}
                state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
                if not cursor or not works:
                    break
            all_records.extend(records)
    except RuntimeError as exc:
        report["status"] = "stopped_rate_limit"
        report["errors"].append({"message": str(exc)})
    unique, duplicates = deduplicate(all_records)
    unique = unique[:max_unique]
    report["openalex_records"], report["duplicates"], report["unique_records"] = len(all_records), duplicates, len(unique)
    if report["status"] == "completed" and not args.skip_crossref:
        client.delay = float(search["crossref_delay_seconds"])
        verified = []
        for record in unique:
            try:
                verified.append(crossref_enrich(record, client, raw_dir, run_id, cr_mailto))
                if normalize_doi(record.get("doi")): report["crossref_verified"] += 1
            except RuntimeError as exc:
                report["status"] = "stopped_rate_limit"
                report["errors"].append({"source": "Crossref", "message": str(exc)})
                verified.append(record)
                break
            except requests.RequestException:
                verified.append(record)
        unique = verified
    report["missing_rates"] = missing_rates(unique)
    write_csv(unique, Path("literature/candidate_papers.csv"))
    write_report(report, Path("reports/search_report.md"))
    print(json.dumps({key: report[key] for key in ("status", "openalex_records", "unique_records", "duplicates", "crossref_verified")}, ensure_ascii=False))
    return 0 if report["status"] == "completed" else 2


def main():
    # Imported lazily: replay_v11 imports the shared OpenAlex parser above.
    from replay_v11 import merge_records, process_records

    parser = argparse.ArgumentParser(description="V1.1 OpenAlex 在线检索与 Crossref 核验")
    parser.add_argument("--mode", choices=["pilot", "full"], default="pilot")
    parser.add_argument("--limit", "--max-unique", type=int, default=None)
    parser.add_argument("--config", type=Path, default=Path("config/search_queries.yaml"))
    parser.add_argument("--topics", type=Path, default=Path("config/search_topics.yaml"))
    parser.add_argument("--refresh-completed", action="store_true")
    parser.add_argument("--skip-crossref", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("literature/v1_1/online"))
    args = parser.parse_args()
    load_dotenv(Path(".env"))
    search = yaml.safe_load(args.config.read_text(encoding="utf-8"))["search"]
    topics = yaml.safe_load(args.topics.read_text(encoding="utf-8"))["topics"]
    limit = args.limit if args.limit is not None else int(search["max_unique_candidates"])
    if limit < 1:
        parser.error("--limit must be positive")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    retrieved = date.today().isoformat()
    raw_dir = Path("literature/raw_api")
    state_path = Path("literature/state/search_state.json")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"queries": {}}
    report = {"requests": {}, "rate_headers": {}, "errors": []}
    client = APIClient(requests.Session(), float(search["request_timeout_seconds"]), int(search["max_retries"]), float(search["openalex_delay_seconds"]), report)
    key, oa_mailto, cr_mailto = os.getenv("OPENALEX_API_KEY"), os.getenv("OPENALEX_MAILTO"), os.getenv("CROSSREF_MAILTO")
    records, queries, status = [], [], "completed"
    try:
        for topic, info in topics.items():
            group_limit = int(info.get("max_results", search["max_results_per_query"]))
            if group_limit < 1:
                raise ValueError("max_results must be positive")
            for query in info["queries"]:
                queries.append(query)
                fingerprint = hashlib.sha256(json.dumps({"query": query, "year_from": search.get("year_from"), "year_to": search.get("year_to"), "limit": group_limit}, sort_keys=True).encode()).hexdigest()
                checkpoint = state["queries"].get(fingerprint, {})
                if args.refresh_completed:
                    checkpoint = {}
                batch = list(checkpoint.get("records", []))
                cursor = checkpoint.get("cursor", "*")
                while len(batch) < group_limit and cursor:
                    request_search = dict(search, max_results_per_query=min(100, group_limit - len(batch)))
                    params = build_openalex_params(query, {"search": request_search}, cursor, None, oa_mailto)
                    headers = {"Authorization": "Bearer " + key} if key else None
                    response = client.get(OPENALEX_WORKS, params=params, headers=headers, source="OpenAlex")
                    payload = response.json()
                    save_raw(raw_dir, "openalex", run_id, hashlib.sha256(query.encode()).hexdigest()[:10] + "_" + str(len(batch)), payload)
                    works = payload.get("results", [])
                    batch.extend(openalex_record(work, query, retrieved) for work in works[:group_limit-len(batch)])
                    cursor = (payload.get("meta") or {}).get("next_cursor") if works else None
                    state["queries"][fingerprint] = {"query": query, "cursor": cursor, "records": batch, "complete": not cursor or len(batch) >= group_limit}
                    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
                for record in batch[:group_limit]:
                    copy = dict(record)
                    copy.update(topics=[topic], collections=[info["kind"]])
                    records.append(copy)
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        status = "stopped_error"
        report["errors"].append({"source": "OpenAlex", "message": type(exc).__name__})
        # Preserve the current query's completed pages in the output as well.
        if 'batch' in locals() and 'query' in locals() and query not in [q for r in records for q in r.get('matched_queries', [])]:
            for record in batch:
                copy = dict(record)
                copy.update(topics=[topic], collections=[info["kind"]])
                records.append(copy)
    doi_status = {}
    if status == "completed" and not args.skip_crossref:
        client.delay = float(search["crossref_delay_seconds"])
        for record in merge_records(records):
            doi = normalize_doi(record.get("doi"))
            if not doi:
                continue
            cache_name = hashlib.sha256(doi.encode()).hexdigest()[:16] + ".json"
            if any((raw_dir / "crossref").glob("*/" + cache_name)):
                continue
            try:
                crossref_enrich(record, client, raw_dir, run_id, cr_mailto)
            except RuntimeError:
                status = "stopped_rate_limit"
                break
            except requests.RequestException as exc:
                doi_status[doi] = "not_found_crossref" if getattr(getattr(exc, "response", None), "status_code", None) == 404 else "lookup_error"
                continue
    summary = process_records(records, queries, raw_dir, args.output / args.mode, args.mode, limit, {"status": status, "requests": report["requests"], "rate_headers": report["rate_headers"], "credits_used": report.get("credits_used", {}), "errors": report["errors"], "run_id": run_id}, doi_status)
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if status == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
