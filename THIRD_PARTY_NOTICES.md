# Third-party notices

The implementation was informed by `nature-academic-search` in the
[nature-skills project](https://github.com/Yuan1z0825/nature-skills),
including its [deduplication guidance](https://github.com/Yuan1z0825/nature-skills/blob/main/skills/nature-academic-search/references/dedup-engine.md)
and [OpenAlex fallback script](https://github.com/Yuan1z0825/nature-skills/blob/main/skills/nature-academic-search/scripts/academic_search.py).
The upstream repository currently distributes its work under Apache License
2.0, reproduced in [licenses/Apache-2.0.txt](licenses/Apache-2.0.txt).
Upstream authors and contributors retain any applicable rights in their work.

The relevant files in this project were changed: `scripts/deduplicate.py`
adds year matching, uses a different threshold, and preserves merged
provenance; `scripts/search_papers.py` adapts abstract reconstruction with
missing-value and type handling and incorporates the project's own retrieval
workflow. The V1.1 processing path handles DOI-free records differently from
the legacy deduplicator.

The locally installed upstream copy used during initial development is no
longer available, so its exact commit and any version-specific notices cannot
be verified. The current upstream repository's root and skill-level `NOTICE`
paths returned 404 when checked; this does not establish the contents of an
earlier version. Please report any missing attribution or licensing issue to
the repository maintainer.

The MIT license at `LICENSE` applies to this project's original contributions;
it does not remove applicable third-party license conditions. API metadata and
abstracts may be subject to separate rights and are not included here.
