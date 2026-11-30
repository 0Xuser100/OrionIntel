"""Run from repo root: python evals/retrieval.py [-h]. Standard library only."""
import argparse
import json
import os
import re
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
WORDS = re.compile(r"\w+")
CORPUS = ROOT / "corpus"


def lexical(query, passages, k):
    terms = set(WORDS.findall(query.casefold()))
    ranked = []
    for passage in passages:
        overlap = len(terms.intersection(WORDS.findall(passage.casefold())))
        if overlap:
            ranked.append((overlap, passage))
    return [text for _, text in sorted(ranked, reverse=True)[:k]]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def remote(endpoint, query, k):
    payload = json.dumps({"text": query, "limit": k}).encode()
    request = Request(endpoint, data=payload, headers={"Content-Type": "application/json"})
    token = os.getenv("ORION_ACCESS_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with build_opener(NoRedirect()).open(request, timeout=30) as response:
        return [row["text"] for row in json.load(response)["results"][:k]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", help="Full /api/v1/nlp/index/search/{project_id} URL")
    parser.add_argument("-k", type=int, default=3)
    args = parser.parse_args()
    if args.k < 1:
        parser.error("k must be positive")
    cases = json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))
    passages = {p.stem: p.read_text(encoding="utf-8").strip() for p in CORPUS.glob("*.txt")}
    rows = []
    for case in cases:
        query = case["query"]
        expected = passages[case["source"]]
        hits = remote(args.endpoint, query, args.k) if args.endpoint else lexical(query, passages.values(), args.k)
        rank = next((i for i, hit in enumerate(hits, 1) if expected in hit), None)
        rows.append({**case, "rank": rank})
    summary = {}
    for language in sorted({row["language"] for row in rows}):
        ranks = [row["rank"] for row in rows if row["language"] == language]
        summary[language] = {"queries": len(ranks), "hit_rate": sum(bool(r) for r in ranks) / len(ranks),
                             "mrr": sum(1 / r for r in ranks if r) / len(ranks)}
    print(json.dumps({"mode": "api" if args.endpoint else "word_overlap", "k": args.k,
                      "summary": summary, "cases": rows}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
