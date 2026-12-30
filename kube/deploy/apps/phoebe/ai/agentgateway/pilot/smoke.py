"""One-off no-billable test. Never log keys, request/response data or error bodies."""

import http.client
import json
import math
from pathlib import Path
import time

HOST = "agentgateway-pilot.ai.svc.cluster.local"
PORT = 8080
KEY_DIR = Path("/keys")
EMBED = "qwen3-embedding-0.6b"
RERANK = "qwen3-reranker-0.6b"
EXPECTED = {EMBED, RERANK}
MAX_BODY_BYTES = 1024 * 1024


class SmokeFailure(Exception):
    """Only fixed diagnostics, never exception or response contents."""


def marker(phase, result):
    print(f"AGENTGATEWAY_PILOT_SMOKE phase={phase} result={result}", flush=True)


def check(test, reason):
    if not test:
        raise SmokeFailure(reason)


def read_key(group):
    record = json.loads((KEY_DIR / group).read_text())
    value = record["key"]
    check(isinstance(value, str) and len(value) >= 32 and value.isalnum(), "invalid-generated-key")
    check(record["metadata"]["group"] == group, "wrong-key-group")
    return value


def request(path, key=None, body=None, timeout=10):
    """Only connect to the internal gateway; HTTPConnection never follows redirects."""
    headers = {"Accept": "application/json"}
    if key is not None:
        headers["Authorization"] = f"Bearer {key}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    connection = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        connection.request("POST" if body is not None else "GET", path,
                           body=json.dumps(body) if body is not None else None,
                           headers=headers)
        response = connection.getresponse()
        raw = response.read(MAX_BODY_BYTES + 1)
        check(len(raw) <= MAX_BODY_BYTES, "response-too-large")
        return response.status, raw
    finally:
        connection.close()


def models(raw):
    return {entry["id"] for entry in json.loads(raw)["data"]}


def await_gateway(local_key, denied_key):
    """Readiness without upstream invocations; reject unexpected exposure immediately."""
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        try:
            missing, _ = request("/v1/models")
            wrong, _ = request("/v1/models", "invalid-smoke-key")
            # Never accept a 2xx for an unauthenticated request, even during startup.
            check(not (200 <= missing < 300 or 200 <= wrong < 300), "auth-bypass-on-discovery")
            valid, visible = request("/v1/models", local_key)
            denied, restricted = request("/v1/models", denied_key)
            if valid == 200:
                visible_names = models(visible)
                check(visible_names <= EXPECTED, "unexpected-model-visible")
                if denied == 200:
                    check(not models(restricted), "deny-all-model-visible")
                if (missing, wrong, valid, denied) == (401, 401, 200, 200) and visible_names == EXPECTED:
                    marker("readiness-auth-discovery", "pass")
                    return
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            # Startup convergence may include connection refused, empty or non-JSON responses.
            pass
        time.sleep(5)
    raise SmokeFailure("gateway-not-ready-or-auth-discovery-failed")


def finite_number(value):
    return type(value) in (float, int) and math.isfinite(value)


def run():
    local_key = read_key("smoke-local")
    denied_key = read_key("smoke-denied")
    check(local_key != denied_key, "generator-returned-duplicate-keys")
    await_gateway(local_key, denied_key)

    # The only inference targets are exact cluster-local models. A deny-policy failure
    # can at worst invoke the local embedding model, not a paid or external service.
    embed = {"model": EMBED, "input": "AgentGateway synthetic readiness check"}
    denied, _ = request("/v1/embeddings", denied_key, embed, timeout=30)
    check(denied == 403, "valid-but-denied-key-not-rejected")
    marker("model-authorization", "pass")

    status, raw = request("/v1/embeddings", local_key, embed, timeout=60)
    check(status == 200, "embedding-http-failure")
    vectors = json.loads(raw)["data"]
    check(len(vectors) == 1, "embedding-count-mismatch")
    vector = vectors[0]["embedding"]
    check(len(vector) == 1024 and all(finite_number(x) for x in vector), "embedding-dimension-or-type")
    marker("qwen-embedding-1024", "pass")

    status, raw = request("/v1/rerank", local_key, {
        "model": RERANK, "query": "synthetic fruit query", "documents": ["apple", "chair"], "top_n": 2,
    }, timeout=60)
    check(status == 200, "rerank-http-failure")
    results = json.loads(raw)["results"]
    check(len(results) == 2 and {entry["index"] for entry in results} == {0, 1}
          and all(finite_number(entry["relevance_score"]) for entry in results), "rerank-response-shape")
    marker("qwen-rerank", "pass")


def main():
    marker("start", "running")
    try:
        run()
    except SmokeFailure as failure:
        # SmokeFailure is constructed only with fixed diagnostic strings above.
        marker("final", f"failed:{failure}")
        return 1
    except Exception:
        # Do not log exceptions or tracebacks; parser/HTTP errors can contain private payloads.
        marker("final", "failed:transport-or-response-format")
        return 1
    marker("final", "passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
