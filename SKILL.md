---
name: rubber-literature-search
description: Search OpenAlex and verify candidate DOIs with Crossref for rubber formulation, processing, and properties, using the bundled reproducible Python workflow. Use for configuring or running this literature-search workflow, reviewing results, or replaying saved API responses; not for full-text extraction or declaring experimental data approved.
---

# Rubber literature search

Use the bundled scripts and configuration to run a traceable, low-cost search without using an LLM for routine retrieval. Read [README.md](README.md) for setup, commands, outputs, and known limitations.

- Run commands from the skill directory; create a local virtual environment and keep API credentials in a private `.env` or environment variables.
- Configure topics and per-query result limits in `config/search_topics.yaml`, and years and request controls in `config/search_queries.yaml`. Use pilot for round-robin selection and full for all deduplicated results.
- Run the offline tests before network retrieval. Online requests consume API budget; stop on quota exhaustion and do not purchase credit or enable a paid plan. Ask before initiating network retrieval if the user has not authorized it.
- Preserve raw API responses and provenance; merge matching DOI records, retain all matched queries, and flag cross-DOI suspected duplicates for human review. Missing abstract, DOI, or PDF link alone is not grounds for exclusion.
- Treat topic labels as search categories, not proof that a paper is an original experimental study. Never infer complete formulations from titles or abstracts. Human review is needed before data extraction or acceptance.
- Do not include credentials, private contact details, papers, or historical research outputs when sharing the code. Check rights and licenses before publishing third-party code or metadata.
