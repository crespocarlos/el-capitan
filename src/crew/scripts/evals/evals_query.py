#!/usr/bin/env python3
"""Elasticsearch access for the evals tools: the HTTP call, the score/trace queries, and `EvalRow`, one score
document normalized once at the JSON boundary (`evals_report` and `evals_diagnose` read it).

Read-only by construction: `es` posts a search body, and nothing here builds an index or document request.
Credentials come from the environment only (`ES_URL`, plus `ES_API_KEY` or `ES_USER`/`ES_PASS`).
"""

from __future__ import annotations

import base64
import json
import os
import urllib.request
from dataclasses import dataclass

PAGE_SIZE = 5000  # score documents per search; a shorter page is the last


def es_url() -> str:
    """`ES_URL`, read at call time so a caller's environment for this call is the one used."""
    return os.environ.get("ES_URL", "http://localhost:9200").rstrip("/")


def es(path: str, body: dict) -> dict:
    headers = {"content-type": "application/json"}
    if os.environ.get("ES_API_KEY"):
        headers["authorization"] = f"ApiKey {os.environ['ES_API_KEY']}"
    else:
        auth = base64.b64encode(f"{os.environ.get('ES_USER', 'elastic')}:{os.environ.get('ES_PASS', 'changeme')}".encode()).decode()
        headers["authorization"] = f"Basic {auth}"
    request = urllib.request.Request(f"{es_url()}/{path}", data=json.dumps(body).encode(), method="POST", headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def fetch_scores(since: str | None) -> list[dict]:
    """Every score document, paged with `search_after` so a large run is not truncated."""
    query = {"range": {"@timestamp": {"gte": since}}} if since else {"match_all": {}}
    out, after = [], None
    while True:
        body = {
            "size": PAGE_SIZE,
            "query": query,
            "sort": [{"@timestamp": "asc"}, {"_doc": "asc"}],
            "_source": [
                "@timestamp",
                "experiment_id",
                "experiment_name",
                "metadata.git.commit_sha",
                "example.id",
                "task.repetition_index",
                "task.trace_id",
                "evaluator.name",
                "evaluator.score",
                "evaluator.explanation",
                "evaluator.direction",
                "metadata.suite_id",
                "metadata.total_repetitions",
            ],
        }
        if after:
            body["search_after"] = after
        hits = es(".evaluation-scores*/_search", body)["hits"]["hits"]
        if not hits:
            return out
        out += [hit["_source"] for hit in hits]
        after = hits[-1]["sort"]
        if len(hits) < PAGE_SIZE:
            return out


def spans(trace_ids: list[str]) -> list[dict]:
    """The chat and tool-call spans of one trace, oldest first."""
    body = {
        "size": 5000,
        "sort": [{"@timestamp": "asc"}],
        "query": {"bool": {"filter": [{"terms": {"trace_id": trace_ids}}, {"terms": {"attributes.gen_ai.operation.name": ["chat", "execute_tool"]}}]}},
    }
    index = os.environ.get("ES_TRACE_INDEX", "traces-generic.otel-default")
    return [hit["_source"] for hit in es(f"{index}/_search", body)["hits"]["hits"]]


@dataclass
class EvalRow:
    """One scored (run, example, repetition, evaluator) cell, as every command reads it.

    The score documents vary by run — `score`, `why`, and `suite` are genuinely absent on some — so
    `None` means "the index had no value", never "zero".
    """

    commit: str
    time: str
    run: str
    exp: str
    exp_full: str
    example: str
    rep: object
    trace: object
    ev: str
    score: object
    why: str
    direction: str
    suite: object

    def to_json(self) -> dict:
        """The row as JSON, in the key order the score normalizer has always produced."""
        return {
            "commit": self.commit,
            "time": self.time,
            "run": self.run,
            "exp": self.exp,
            "exp_full": self.exp_full,
            "example": self.example,
            "rep": self.rep,
            "trace": self.trace,
            "ev": self.ev,
            "score": self.score,
            "why": self.why,
            "direction": self.direction,
            "suite": self.suite,
        }


def to_row(document: dict, prefix: str) -> EvalRow:
    """Normalize one score document; the tolerances live here and nowhere else."""
    experiment = document.get("experiment_name", document["experiment_id"])
    return EvalRow(
        commit=document["metadata"]["git"]["commit_sha"][:8],
        time=document["@timestamp"],
        run=document["experiment_id"],
        exp=experiment.removeprefix(prefix)[:34],
        exp_full=experiment,
        example=document["example"]["id"],
        rep=document["task"].get("repetition_index"),
        trace=document["task"].get("trace_id"),
        ev=document["evaluator"]["name"],
        score=document["evaluator"].get("score"),
        why=(document["evaluator"].get("explanation") or "").replace("\n", " "),
        direction=document["evaluator"].get("direction", "maximize"),
        suite=document.get("metadata", {}).get("suite_id"),
    )
