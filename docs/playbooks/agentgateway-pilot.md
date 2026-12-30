# AgentGateway pilot on Phoebe

This is a parallel **internal-only** pilot, not a cutover. The three Flux Kustomizations are suspended in Git. Merging this change does not install the controller, allocate a claim, touch existing routes, or start authenticated requests. Do not unsuspend them together before preflight.

## Layout

```text
Test client (separate API key)
  -> agentgateway-pilot.ai.svc.cluster.local:8080/v1
       -> AgentgatewayModel -> Charm Hyper (DeepSeek)
                            -> LLMKube (Qwen embeddings/reranker)
                            -> OpenAI API (optional direct baseline)
                            -> CLIProxyAPI (optional, independent child)
  -> agentgateway-pilot.ai.svc.cluster.local:8081/mcp
       -> six existing MCP server endpoints
```

The existing Envoy Gateway owns ordinary network ingress and shared Gateway API CRDs. `llm.hayden.moe`, `mcp.hayden.moe`, Kanidm, the MCP auth proxy, all existing LiteLLM model/key/MCP resources and consumers are unchanged. The MCP pilot deliberately reuses operator-managed MCP workloads rather than starting duplicate Home Assistant/Miniflux credential-bearing deployments; independent workload ownership is a separate cutover requirement.

AgentGateway v1.8.1 supports Kubernetes 1.32–1.37 and Gateway API 1.5–1.7 ([version matrix](https://agentgateway.dev/docs/kubernetes/latest/release-notes/versions/)). Envoy Gateway 1.10.1 in Ops uses Gateway API 1.6.1 ([Envoy matrix](https://gateway.envoyproxy.io/news/releases/matrix/)). Reuse the installed CRDs; the official [`agentgateway-crds`](https://github.com/agentgateway/agentgateway/tree/v1.8.1/controller/install/helm/agentgateway-crds) chart installs only the four `agentgateway.dev` CRDs. Both OCI charts are pinned, and their digests match the published artifacts. Do not apply a second shared Gateway API bundle.

The dedicated GatewayClass/controller name isolates the pilot from Envoy; the controller's deploy/write RoleBinding is restricted to `ai`, and discovery selects only `ai`. **Review the chart RBAC before activation:** it still has cluster-wide read/list/watch on Secrets and status writes for Gateway API/AgentGateway resources (a chart limitation). The data-plane pods do not mount the default service-account token, only the explicit xDS audience token needed for TLS-authenticated config delivery. The Gateway-generated Service is ClusterIP; no external route, NodePort, LoadBalancer or public management UI is configured. Cilium permissions cover only pilot test clients, xDS, metrics, the named upstreams and ports, and host probes/port-forward. No live consumer has the test-client label.

## Credentials and preflight

Use distinct high-entropy (at least 32 characters) client keys in the `cluster-phoebe` 1Password vault, never Git, chat, shell history or request logs. In item `app-agentgateway-pilot`, create these fields:

| Field | Role |
| --- | --- |
| `pilotKey` | Operator testing, access to the pilot models and MCP |
| `hermesAgentKey` | Reserved for the new Hermes instance (no GPT entitlement until mapping is validated) |
| `hermesKey` | Legacy Hermes, DeepSeek models |
| `openclawKey` | OpenClaw, DeepSeek models |
| `kguardianKey` | Reserved for KGuardian (no GPT entitlement yet) |
| `honchoKey` | DeepSeek Flash and Qwen embeddings |
| `siloKey` | Qwen reranker |
| `mcpKey` | MCP only |

Generate each key separately. ESO projects the client credentials into an AgentGateway Secret as SHA-256 hashes with group metadata; under-length keys become invalid rather than authorizing empty keys. Model resources allow exact names and per-model groups, and the MCP HTTPRoute allows only `pilot` and `mcp` groups. No wildcard, model migration or automatic provider failover is configured. The existing LiteLLM virtual keys are not copied. The upstream Charm Hyper, Context7 and Miniflux secrets are drawn from existing 1Password items using new, independently named ExternalSecrets.

Before enabling anything:

- Check the live Gateway API CRD bundle and the active Flux root (`kubernetes/flux/cluster`), the current Envoy controller, and the two new chart artifacts. The assumed Kubernetes/Gateway API versions must agree with the supported range.
- Review controller RBAC and current cluster memory/headroom. The optional CLI proxy uses a new 1Gi mirrored claim; verify the Miroir pool has free data and metadata space and that Kopiur's `hetzner` repository has a recent successful backup. Do not copy or reuse LiteLLM's token claim.
- Create the 1Password fields, verify they are nonempty/distinct, and review the outbound data destinations. The core pilot does not require an OpenAI API key. Both the direct OpenAI baseline and CLI proxy are in the separate optional child so that you can test the existing local/Charm/MCP paths without buying API credits.

## Activate and verify in stages

Make separate reviewed Git changes to `ks.yaml`; an imperative Flux resume will be overwritten by the parent.

1. Unsuspend `agentgateway-pilot-controller` only. Check both HelmReleases, GatewayClass and controller readiness. Confirm both existing Envoy Gateways and their HTTPRoutes remain healthy.
2. Unsuspend `agentgateway-pilot`. Do **not** change existing client base URLs. Check the four ExternalSecrets report `Ready=True`; inspect only their status, not secret values. Check that the generated Service is ClusterIP, Gateways/HTTPRoutes and all AgentgatewayModels/Backends/Policies report successful reconciliation (`Accepted`/`ResolvedRefs` or the appropriate conditions), and proxy readiness. Do not use any route while credential or policy status is unresolved. Existing MCP and LLMKube service readiness is required for those corresponding tests, not for the controller or direct API baseline.

Useful read-only checks:

```sh
kubectl get crd gateways.gateway.networking.k8s.io -o jsonpath='{.metadata.annotations.gateway\.networking\.k8s\.io/bundle-version}{"\n"}'
kubectl -n ai get kustomizations,helmreleases,externalsecrets
kubectl get gatewayclass agentgateway-pilot
kubectl -n ai get gateway agentgateway-pilot -o yaml
kubectl -n ai get agentgatewaymodels,agentgatewaybackends,agentgatewaypolicies,httproutes
kubectl -n ai get svc agentgateway-pilot -o wide
kubectl -n ai get svc qwen3-embedding-0.6b qwen3-reranker-0.6b mcp-hass mcp-miniflux mcp-victorialogs mcp-victoriametrics
kubectl -n kguardian get svc kguardian-llm-bridge
kubectl -n ai port-forward svc/agentgateway-pilot 18080:8080 18081:8081
```

From the test workstation use an SDK or MCP Inspector with the client key from 1Password. The base URL is `http://127.0.0.1:18080/v1`; MCP is `http://127.0.0.1:18081/mcp`. These loopback forwards are not public URLs. For in-cluster tests, use a temporary pod in `ai` labelled `agentgateway-pilot-client: "true"` with the narrowly scoped test credential. Start with **negative** tests: missing/wrong key must be rejected, Honcho cannot call the direct GPT model, the MCP-only key cannot invoke models, and model keys cannot access MCP. A policy failure or unexpected authorization result blocks all migration. None of these negative tests should contact a billable provider.

After explicit permission for any billable test, send only synthetic prompts and compare behavior to the relevant current consumer:

| Model or endpoint | Required check |
| --- | --- |
| `gpt-5.4-nano` (optional direct OpenAI API baseline, if the optional child is active and the project has access) | `/v1/responses`, SSE event completion, tool call arguments and results, multistep session behavior |
| `deepseek-v4-flash`, `deepseek-v4.1-flash` | `/v1/chat/completions`, streaming, reasoning fields, tool calls, errors |
| `qwen3-embedding-0.6b` | `/v1/embeddings`: vectors must have 1024 dimensions and match existing Honcho semantics |
| `qwen3-reranker-0.6b` | `/v1/rerank`: validate Silo-compatible response shape, ordering and scores |
| MCP `/mcp` | Initialize, list tools/resources for all six targets, then approved harmless read-only calls; no Home Assistant writes or Miniflux mutations |

MCP aggregation is stateful and fail-closed if a target is missing. All six targets need to initialize. Tool prefixes/IDs, rich errors, resource URIs and transport/session semantics may differ from LiteLLM, so validate ChatGPT connector compatibility before changing `mcp.hayden.moe`. The native Kanidm MCP OAuth replacement is a future task; keep the existing auth proxy and its current owner-only access unchanged.

## Optional CLIProxyAPI

The optional `agentgateway-cliproxy` child is separate and suspended. It uses the official `eceasy/cli-proxy-api:v8.1.41` image, pinned to its multi-arch digest, one non-root replica, a separate gateway-to-proxy token, no Kubernetes token, and a 1Gi Kopiur/mirrored PVC solely for `/data/auths` (not shared with LiteLLM). ESO renders the config into a Secret; the process copies it to ephemeral storage and disables the management API, control panel, discovery, debug/request logs, and retry rounds. The only configured upstream is `https://api.openai.com/v1` via an authorized API key; only the gateway can access port 8317 over the pod network. The startup gate refuses a restored credential store containing any files. No login, account token, subscription endpoint or credential import is included.

To test the proxy **using the official API**, create a second 1Password item `app-agentgateway-cliproxy` with distinct `gatewayKey` and `openaiApiKey` (an authorized project API key). Once AgentGateway is healthy and backup/capacity preflight passes, unsuspend this one Kustomization in a reviewed commit. The direct OpenAI `gpt-5.4-nano` baseline and provider-native `Responses` model `cliproxy-gpt-5.4-nano` are both testing-only. The CLI proxy name is an alias for the actual `gpt-5.4-nano` model; verify that your API project can use that model before doing any billable test. The CLIProxy API-key backend expects `disable-codex-cloaking` on the individual key, not the group. Verify the pod, 1Gi claim and snapshot policy, then compare the direct API and the proxy with identical synthetic streaming/tool-call tests. Management routes must return 404. Any credential rotation should be verified before spending API credits.

CLIProxyAPI advertises a third-party Codex OAuth integration, but a ChatGPT subscription is not an API key and it does not by itself establish authorization to serve general agents through it. The pilot has no OAuth account, no subscription token import, no quota workarounds, and no claim that particular ChatGPT models are exposed. A future subscription-backed connection requires explicit permitted provisioning, review of the provider's [terms](https://openai.com/en-GB/policies/eu-terms-of-use/) and [supported Codex access](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan), exact model/transport verification and a separate reviewed configuration/egress change. Leave the startup credential-store guard and API-only routing in place until then. Handle any approved renewable credentials privately and verify that the backed-up store is readable/restorable by Kopiur (UID/GID 1000); protect restore access just as tightly as live credentials.

## Cutover and rollback gates

This is not yet a full LiteLLM replacement. Before a separate migration PR:

- Confirm all actual clients, including the suspended or legacy Hermes/OpenClaw/Honcho/Mimi/Memini/Silo manifests, KGuardian, the MCP auth proxy and external users of `llm.hayden.moe` (not all callers are represented in Git). Re-provision per-client Secrets and exact allowlists; preserve the new Hermes default `gpt-6.1-luna` and alternate `gpt-6.2-sol` only after that upstream demonstrably supports both. Do not silently remap models, grant extra capabilities or treat the two test aliases as substitutes.
- Compare model discovery, streaming Responses with genuine tool calling (including compact/continuation behavior), optional reasoning and image-generation support, error/retry behavior, the existing ChatGPT stream-recovery callback, response cache, session headers, model metadata, virtual-key budgets and observability. Current `gpt-image-2` is intentionally not exposed by the pilot. AgentGateway metrics are scraped via the chart's ServiceMonitor/PodMonitor; compare token counts and status metrics before migrating dashboards. The pilot is not a port of LiteLLM's durable spend ledger/UI or cache.
- Move operator-managed MCP workloads and the LLMKube auto-registration dependency to independent Git declarations before removing the LiteLLM operator. Preserve the MCP owner/role boundaries, existing auth and downstream CA requirements. Native MCP OAuth via Kanidm needs protocol discovery/registration/token/group compatibility testing before replacing the separate MCP auth proxy.
- Provision a separate authenticated external route only if needed, preserving `network/external` Envoy ingress and explicitly validating authorization. Do not expose the CLI proxy or controller.
- Move one consumer at a time behind narrowly scoped new network permissions. Verify its functionality, then monitor errors, latency and quotas. Keep the existing endpoint/credentials as rollback; revert consumer configs rather than sharing keys or switching providers invisibly.
- Do not delete LiteLLM's database, mTLS credentials, Redis/Dragonfly cache configuration, PVC, snapshots, operator-generated MCP services or operator CRDs until all consumers are confirmed and the rollback period/retention is agreed. Existing LiteLLM upgrade work is independent.

For rollback of a running pilot (not merely suspending Flux), remove the pilot routes/models and disable their credentials first, scale down/withdraw the pilot workload in a reviewed Git change, and retain the independent backup/claim until recovery or intentional teardown is confirmed. Never delete or prune the old LiteLLM resources as part of pilot rollback.

## Offline validation

The active Flux parent was rendered before/after using the declared Phoebe cluster-info values and strict substitution: 454 → 457 resources, precisely three new **suspended** Kustomizations, no changed or removed existing objects. Each child rendered independently. Both pinned OCI charts were fetched and templated; the 11 AgentGateway custom objects matched their actual packaged OpenAPI schemas (not a live Kubernetes admission/CEL test). CLIProxyAPI's published Linux v8.1.41 binary passed an offline dummy-key loopback test: no key → 401, valid key → model discovery with only the configured alias, management → 404, and a mock Responses stream sent `/v1/responses` with the expected upstream model and dummy provider key. No subscription credential, live cluster or real provider was used. Actual policy reconciliation, effective network access, live upstream/model/streaming behavior, backup restoration and MCP sessions remain to be verified on Phoebe after review.
