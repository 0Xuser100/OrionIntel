# Retrieval smoke benchmark

Run `python evals/retrieval.py` from the repository root for a deterministic word-overlap baseline. Six short English support passages each have an English and an Egyptian Arabic query. Ties use descending passage text. Zero overlap returns no match.

For pgvector or Qdrant, upload the six individual text files from `evals/corpus` to an empty project. Process and index them, keeping each short passage in one chunk. Wait for successful completion, then run:

```sh
python evals/retrieval.py --endpoint http://localhost:8000/api/v1/nlp/index/search/1 -k 3
```

Replace 1 with the indexed project ID. Hit rate counts queries whose expected passage appears in the top k. Mean reciprocal rank rewards earlier hits. Each case has one relevant passage. The API currently returns text and score, so matching uses the complete fixture sentence. HTTP failures abort the run. Compare both backends using identical chunks and embeddings. This small, public smoke set tests retrieval mechanics and cross-language behavior. Use a larger held-out dataset for product quality claims.
