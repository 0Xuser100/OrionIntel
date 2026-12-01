# Bilingual retrieval comparison

Run: https://github.com/0Xuser100/OrionIntel/actions/runs/46643975847

The CI matrix indexed 12 short English passages, including six synthetic release notes containing conflicting settings across two versions. It evaluated 24 answerable English/Egyptian Arabic questions and six unsupported requests. The complete judgments and timings are in the workflow artifacts. The default search mode remains dense; clients can opt in with `{"text":"What triggers ORN-419 in release 2.1?","mode":"hybrid","limit":3}` on the existing search endpoint.

| Store | Mode | Top 1 | Top 3 | MRR | UNKNOWN on unsupported | Retrieval p95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Qdrant | Dense | 20/24 | 24/24 | 0.910 | 6/6 | 109 ms |
| Qdrant | Hybrid | 22/24 | 24/24 | 0.951 | 6/6 | 158 ms |
| pgvector | Dense | 20/24 | 24/24 | 0.910 | 6/6 | 200 ms |
| pgvector | Hybrid | 22/24 | 24/24 | 0.951 | 6/6 | 178 ms |

Hybrid uses project-filtered PostgreSQL text search and reciprocal rank fusion. Both modes require one embedding per query. Hybrid adds one SQL query and fetches additional dense candidates. It improved the first result on balance in this hand-labeled fixture while top-three coverage stayed the same. The benchmark's unsupported-question probe uses a separate grounded generation prompt; the API does not promise abstention from this result. No paid API was used. Latency was measured in-process through the API with a single sequential pass per mode on ephemeral CPU runners. Treat the latency ordering as exploratory. For a promotion decision, measure a held-out workload across repeated concurrent runs and add a full-text index before testing large projects.
