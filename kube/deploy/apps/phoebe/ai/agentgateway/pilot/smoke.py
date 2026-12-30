"""One-off no-billable test. Never log keys, request/response data or error bodies."""

import http.client
import json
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


def request(path, key=None, timeout=10):
    """Only connect to the internal gateway; HTTPConnection never follows redirects."""
    headers = {"Accept": "application/json"}
    if key is not None:
        headers["Authorization"] = f"Bearer {key}"
    connection = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        raw = response.read(MAX_BODY_BYTES + 1)
        check(len(raw) <= MAX_BODY_BYTES, "response-too-large")
        return response.status, raw
    finally:
        connection.close()


def models(raw):
    data = json.loads(raw)["data"]
    check(isinstance(data, list), "discovery-data-not-list")
    names = {entry["id"] for entry in data}
    check(all(isinstance(name, str) for name in names), "discovery-id-not-string")
    return names


def await_gateway(local_key, denied_key):
    """Only GET /v1/models. Never invoke any upstream model or MCP."""
    deadline = time.monotonic() + 240
    last = None
    while time.monotonic() < deadline:
        status = [-1, -1, -1, -1]
        visible_count = restricted_count = -1
        diagnostic = "pending"
        try:
            status[0], _ = request("/v1/models")
            status[1], _ = request("/v1/models", "invalid-smoke-key")
            check(not any(200 <= code < 300 for code in status[:2]), "auth-bypass-on-discovery")
            status[2], visible = request("/v1/models", local_key)
            status[3], restricted = request("/v1/models", denied_key)
            if status[2] == 200:
                visible_names = models(visible)
                visible_count = len(visible_names)
                check(visible_names <= EXPECTED, "unexpected-model-visible")
                if status[3] == 200:
                    restricted_count = len(models(restricted))
                    check(restricted_count == 0, "deny-all-model-visible")
                if status == [401, 401, 200, 200] and visible_names == EXPECTED:
                    marker("readiness-auth-discovery", "pass")
                    return
            elif status[3] == 200:
                restricted_count = len(models(restricted))
                check(restricted_count == 0, "deny-all-model-visible")
            diagnostic = "status-or-visibility-mismatch"
        except (OSError, http.client.HTTPException):
            diagnostic = "transport"
        except (ValueError, KeyError, TypeError):
            diagnostic = "response-format"
        finally:
            # Numeric statuses and counts only; no response body, model IDs or keys.
            snapshot = (tuple(status), visible_count, restricted_count, diagnostic)
            if snapshot != last:
                marker("discovery-status", f"missing={status[0]} wrong={status[1]} local={status[2]} denied={status[3]} visible_count={visible_count} denied_count={restricted_count} diagnostic={diagnostic}")
                last = snapshot
        time.sleep(5)
    raise SmokeFailure("gateway-not-ready-or-auth-discovery-failed")


def run():
    local_key = read_key("smoke-local")
    denied_key = read_key("smoke-denied")
    check(local_key != denied_key, "generator-returned-duplicate-keys")
    await_gateway(local_key, denied_key)


def finish(result):
    marker("final", result)
    try:
        Path("/dev/termination-log").write_text(result + "\n")
    except OSError:
        pass


def main():
    marker("start", "running")
    try:
        run()
    except SmokeFailure as failure:
        finish(f"failed:{failure}")
        return 1
    except Exception:
        finish("failed:transport-or-response-format")
        return 1
    finish("passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
