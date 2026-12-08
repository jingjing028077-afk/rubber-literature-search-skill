#!/usr/bin/env python3
"""Create a comparison from the preserved V1.0 output and V1.1 replay."""
import csv
import json
from pathlib import Path

ROOT = Path("literature")


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def main():
    old = read_csv(ROOT / "v1_0_backup/candidate_papers.csv")
    pilot = read_csv(ROOT / "v1_1/pilot/query_coverage.csv")
    full = read_csv(ROOT / "v1_1/full/query_coverage.csv")
    summaries = {mode: json.loads((ROOT / "v1_1" / mode / "summary.json").read_text(encoding="utf-8")) for mode in ("pilot", "full")}
    lines = ["# V1.0 与 V1.1 离线回放对比", "", "数据源为 V1.0 保存的 OpenAlex 原始 JSON 与 Crossref 成功响应；本次网络请求为 0。V1.0 候选覆盖直接读取备份 CSV。", "", "| 指标 | V1.0 | V1.1 pilot | V1.1 full |", "|---|---:|---:|---:|", "| 原始命中 | 200 | 200 | 200 |", "| DOI 合并数 | 7 | 7 | 7 |", "| 全局去重后 | 193 | 193 | 193 |", "| 候选保留 | 100 | 100 | 193 |", "| 未纳入候选 | 93 | 93 | 0 |", "| 疑似重复对 | 未统计 | {} | {} |".format(summaries['pilot']['suspected_pairs'], summaries['full']['suspected_pairs']), "| 候选 Crossref 已核验 | 91 | {} | {} |".format(summaries['pilot']['crossref_verified'], summaries['full']['crossref_verified']), "", "总数恒等式：200 = 7 + 193；pilot：193 = 100 + 93；full：193 = 193 + 0。", "", "| 检索词 | 获取 | 去重后覆盖 | V1.0 保留 | pilot 保留 | pilot 未保留 | full 保留 |", "|---|---:|---:|---:|---:|---:|---:|"]
    for row, complete in zip(pilot, full):
        query = row['query']
        old_count = sum(query in json.loads(r['matched_queries']) for r in old)
        lines.append("| {} | {} | {} | {} | {} | {} | {} |".format(query, row['retrieved'], row['unique'], old_count, row['retained'], row['truncated'], complete['retained']))
    lines += ["", "同一论文可命中多个检索词，因此各词覆盖数之和可以大于论文总数；每词未保留 = 每词去重后覆盖 − 每词候选覆盖。跨 DOI 疑似重复仅供人工核查，未删除。", "", "V1.0 的 Crossref 未成功响应未保存完整状态，未找到成功缓存的记录标为 not_checked，不推断为失败。article 不足以排除综述，所有文献 review_status 均为 needs_review。", ""]
    Path("reports/v1_1_comparison.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
