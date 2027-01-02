# AgentGateway pilot on Phoebe

This is a parallel **internal-only** pilot, not a cutover. The controller and core pilot are enabled in Git; the optional CLIProxyAPI child remains suspended. Do not change existing clients or unsuspend CLIProxyAPI before the discovery gate and provider preflight pass.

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

The dedicated GatewayClass/controller name isolates the pilot from Envoy; the controller's deploy/write RoleBinding is restricted to `ai`, and discovery selects only `ai`. **Review the chart RBAC before activation:** it still has cluster-wide read/list/watch on Secrets and status writes for Gateway API/AgentGateway resources (a chart limitation). The data-plane pods do not mount the default service-account token, only the explicit xDS audience token needed for TLS-authenticated config delivery. The Gateway-generated Service is ClusterIP; no external route, NodePort, LoadBalancer or public management UI is configured. Cilium permits the dedicated smoke Job (LLM listener only), xDS, metrics, the named upstreams and ports, and host probes/port-forward. No live consumer has the test-client label.

## Credentials and preflight

The core pilot needs no new 1Password item or manual API key generation. ESO's existing [`pw` ClusterGenerator](../../kube/deploy/core/external-secrets/external-secrets/config/clustergenerator.yaml) produces two independent 32-character passwords; the rewrite pattern is already used by the Dragonfly ResourceSet. `CreatedOnce` + immutable target keeps them stable under reconcile. `smoke-local` can call **only the two cluster-local Qwen models**, while `smoke-denied` can authenticate but has no model or MCP entitlement. The generated JSON entries carry group metadata. Both raw test credentials must be readable by the test client (a gateway-only digest would not let the client authenticate); the single Secret is mounted read-only only into the Job, never exported or reflected. Do not copy these credentials to other clients or display them in logs. The ESO target contains only the two JSON entries, not the intermediate generator output. AgentGateway receives the corresponding Secret from its controller. If the Secret is intentionally deleted and regenerated, rerun the smoke Job with a new versioned name.

The previously declared per-application model groups (`hermes`, `openclaw`, `honcho`, `silo`, etc.) stay as future access policy definitions but no keys are created for them until the relevant client migration is separately approved. The `pilot` and `mcp` groups also have no credentials in this revision; no smoke key can call a paid provider or any MCP. No wildcard, model migration or automatic provider failover is configured. Existing LiteLLM virtual keys are not copied. The upstream Charm Hyper, Context7 and Miniflux secrets are drawn from existing 1Password items using new, independently named ExternalSecrets.

Before enabling anything:

- Check the live Gateway API CRD bundle and the active Flux root (`kubernetes/flux/cluster`), the current Envoy controller, and the two new chart artifacts. The assumed Kubernetes/Gateway API versions must agree with the supported range.
- **Accept the controller RBAC explicitly, or keep it suspended.** The pinned v1.8.1 [Secret informer](https://github.com/agentgateway/agentgateway/blob/v1.8.1/controller/pkg/agentgateway/plugins/collection.go) uses a filtered client without a namespace-scoped API watch; the [namespace filter](https://github.com/agentgateway/agentgateway/blob/v1.8.1/controller/pkg/pluginsdk/collections/discovery.go) operates on returned objects, and [the Secret field selector](https://github.com/agentgateway/agentgateway/blob/v1.8.1/controller/pkg/apiclient/filters.go) only excludes Helm release and service-account token Secret types. The [chart RBAC](https://github.com/agentgateway/agentgateway/blob/v1.8.1/controller/install/helm/agentgateway/templates/role.yaml) documents cluster-wide watch requirements. `rbac.gatewayNamespaces` scopes the deployment write bindings only; discovery selectors do **not** prevent the controller from reading Secrets from other namespaces at the API boundary. There is no supported Helm setting to scope the Secret watch to `ai`; replacing cluster-wide list/watch with an `ai` Role would break informer reconciliation. Do not treat namespace discovery as a security boundary or weaken auth to make a restricted controller start. A namespace-scoped informer implementation or standalone proxy design would need separate review if the broad grant is unacceptable.
- Review current cluster memory/headroom. The optional CLI proxy uses a new 1Gi mirrored claim; verify the Miroir pool has free data and metadata space and that Kopiur's `hetzner` repository has a recent successful backup. Do not copy or reuse LiteLLM's token claim.
- The core pilot does not require an OpenAI API key. Both the direct OpenAI baseline and CLI proxy are in the separate optional child; the discovery-only smoke checks do not invoke local or paid providers. Do not use any existing external-provider or MCP credentials in the automated smoke checks.

## Activate and verify in stages

Make separate reviewed Git changes to `ks.yaml`; an imperative Flux resume will be overwritten by the parent.

1. Unsuspend `agentgateway-pilot-controller` only. Check both HelmReleases, GatewayClass and controller readiness. Confirm both existing Envoy Gateways and their HTTPRoutes remain healthy.
2. Unsuspend `agentgateway-pilot`. Do **not** change existing client base URLs. Check the four ExternalSecrets report `Ready=True`; inspect only their status, not secret values. Check that the generated Service is ClusterIP, Gateways/HTTPRoutes and all AgentgatewayModels/Backends/Policies report successful reconciliation (`Accepted`/`ResolvedRefs` or the appropriate conditions), and proxy readiness. The named `agentgateway-pilot-smoke-v3` Job is a Flux health check. It waits up to four minutes for authenticated, correctly filtered `/v1/models` discovery. It never makes embedding, rerank, generation, or MCP requests; the test proves discovery visibility, not downstream model inference or per-model request authorization. A failed Job leaves the Flux Kustomization not ready; do not activate any consumers. The Job has no service-account token, no Kubernetes RBAC, no external route, and only the pilot LLM Service network access. No paid model or MCP is invoked.

Useful read-only checks:

```sh
kubectl get crd gateways.gateway.networking.k8s.io -o jsonpath='{.metadata.annotations.gateway\.networking\.k8s\.io/bundle-version}{"\n"}'
kubectl -n ai get kustomizations,helmreleases,externalsecrets
kubectl get gatewayclass agentgateway-pilot
kubectl -n ai get gateway agentgateway-pilot -o yaml
kubectl -n ai get agentgatewaymodels,agentgatewaybackends,agentgatewaypolicies,httproutes
kubectl -n ai get svc agentgateway-pilot -o wide
kubectl -n ai get svc qwen3-embedding-0-6b qwen3-reranker-0-6b mcp-hass mcp-miniflux mcp-victorialogs mcp-victoriametrics
kubectl -n kguardian get svc kguardian-llm-bridge
kubectl -n ai get job agentgateway-pilot-smoke-v3
kubectl -n ai logs job/agentgateway-pilot-smoke-v3
```

The one-off Job is Git-managed and is not recreated every reconcile. Its retained logs have fixed markers (`AGENTGATEWAY_PILOT_SMOKE phase=... result=...`) with only numeric HTTP statuses and visibility counts, never model IDs, responses or credentials. A fixed final marker is also written to the termination log where permitted. Query the VictoriaLogs stream for that marker and the `ai` namespace / `agentgateway-pilot-smoke-v3` pod prefix; only a final `result=passed` marker for the current Job, or a fresh `kube_job_status_succeeded{namespace="ai",job_name="agentgateway-pilot-smoke-v3"}` value of 1, confirms completion. Check telemetry freshness; missing metrics/logs do not establish success. `kube_job_status_failed` or a final failed marker identifies a blocked pilot. To repeat the test after backend reference, code or secret changes, bump the Job name and Flux healthCheck together in Git, with the ConfigMap hash selecting the exact new script. Do not print or extract the generated keys.

For approved future tests, project a new, distinct, appropriately scoped test key and network permission via a separate Git change. A local `kubectl -n ai port-forward svc/agentgateway-pilot 18080:8080 18081:8081` does not expose a public route. The existing job deliberately cannot access the MCP listener. Never use smoke keys for actual consumers. The native MCP OAuth integration and external routing remain separate tasks.

After a separate reviewed access-provisioning change and explicit permission for any billable test, send only synthetic prompts and compare behavior to the relevant current consumer:

| Model or endpoint | Required check |
| --- | --- |
| `gpt-5.4-nano` (optional direct OpenAI API baseline, if the optional child is active and the project has access) | `/v1/responses`, SSE event completion, tool call arguments and results, multistep session behavior |
| `deepseek-v4-flash`, `deepseek-v4.1-flash` | `/v1/chat/completions`, streaming, reasoning fields, tool calls, errors |
| MCP `/mcp` | Initialize, list tools/resources for all six targets, then approved harmless read-only calls; no Home Assistant writes or Miniflux mutations |

MCP aggregation is stateful and fail-closed if a target is missing. All six targets need to initialize. Tool prefixes/IDs, rich errors, resource URIs and transport/session semantics may differ from LiteLLM, so validate ChatGPT connector compatibility before changing `mcp.hayden.moe`. The native Kanidm MCP OAuth replacement is a future task; keep the existing auth proxy and its current owner-only access unchanged.

## Optional CLIProxyAPI

The optional `agentgateway-cliproxy` child is separate and suspended. It uses the official `eceasy/cli-proxy-api:v8.1.41` image, pinned to its multi-arch digest, one non-root replica, a separate gateway-to-proxy token, no Kubernetes token, and a 1Gi Kopiur/mirrored PVC solely for `/data/auths` (not shared with LiteLLM). ESO renders the config into a Secret; the process copies it to ephemeral storage and disables the management API, control panel, discovery, debug/request logs, and retry rounds. The only configured upstream is `https://api.openai.com/v1` via an authorized API key; only the gateway can access port 8317 over the pod network. The startup gate refuses a restored credential store containing any files. No login, account token, subscription endpoint or credential import is included.

To test the proxy **using the official API**, create a second 1Password item `app-agentgateway-cliproxy` with distinct `gatewayKey` and `openaiApiKey` (an authorized project API key). Once AgentGateway is healthy and backup/capacity preflight passes, unsuspend this one Kustomization in a reviewed commit. The direct OpenAI `gpt-5.4-nano` baseline and provider-native `Responses` model `cliproxy-gpt-5.4-nano` are testing-only but remain inaccessible until a separate reviewed client credential with the existing `pilot` group is provisioned. The CLI proxy name is an alias for the actual `gpt-5.4-nano` model; verify that your API project can use that model before doing any billable test. The CLIProxy API-key backend expects `disable-codex-cloaking` on the individual key, not the group. Verify the pod, 1Gi claim and snapshot policy, then compare the direct API and the proxy with identical synthetic streaming/tool-call tests. Management routes must return 404. Any credential rotation should be verified before spending API credits.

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

The active Flux parent was rendered before/after against main at `62747aec60d9bcda0bb6db0d3679961e1b0f88a6` (Hermes enabled), using the declared Phoebe cluster-info values and strict substitution: 454 → 457 resources, precisely three new **suspended** Kustomizations, no changed or removed existing objects. Each child rendered independently (controller 5, pilot 22, CLI proxy 12 resources). The Job references the generated script ConfigMap and one immutable ESO Secret. The Gateway API 1.6.1, ESO 2.15.0 ExternalSecret and Kubernetes 1.37.1 Job schemas also validated. Both pinned OCI charts were fetched and templated; the 11 AgentGateway custom objects matched their actual packaged OpenAPI schemas (not a live Kubernetes admission/CEL test). CLIProxyAPI's published Linux v8.1.41 binary passed an offline dummy-key loopback test: no key → 401, valid key → model discovery with only the configured alias, management → 404, and a mock Responses stream sent `/v1/responses` with the expected upstream model and dummy provider key. No subscription credential, live cluster or real provider was used. Actual policy reconciliation, effective network access, live upstream/model/streaming behavior, backup restoration and MCP sessions remain to be verified on Phoebe after review.

The original v1 smoke used local model requests. v2 deliberately makes only four `GET /v1/models` requests per convergence attempt and logs fixed redacted statuses and counts; do not invoke Qwen models during the pilot or treat discovery as inference validation. A new Job name and Flux healthCheck select the revised code. The optional CLIProxyAPI child remains suspended.

The v2 pilot authenticated correctly but the authorized key received zero models. The custom backend refs used the dotted client-visible model IDs instead of the generated Kubernetes Service names, which are `qwen3-embedding-0-6b` and `qwen3-reranker-0-6b`. AgentGateway v1.8.1 rejects dotted Service names during route translation. v3 corrects only the two Service references and reruns the identical discovery-only script. Keep the dotted model IDs and authorization groups unchanged. Before proceeding, confirm the live Service ports and current-generation model conditions (`Accepted` and `ResolvedRefs`), and the v3 result. Expected responses are 401/401/200/200 and model counts 2/0; discovery does not verify inference.

## Separate owner-only Sign in with ChatGPT login stage

The new `agentgateway-siwc-login` Flux child is a **login-only holding deployment**. It owns a separately named 1Gi mirrored/Kopiur-backed claim (`agentgateway-siwc`), not the legacy LiteLLM or API-only CLIProxy claim. Only the owner with existing Kubernetes exec access can initiate commands. There is no Service, model route, admin API, or proxy server; outbound pod access is limited to DNS and `auth.openai.com:443` under the existing cluster policies. No upstream inference is performed. Review storage and repository health before rollout. The backed-up PVC contains renewable credentials and must be kept private, including restores.

CLIProxyAPI v8.1.41 requires a valid existing Codex credential before its explicit [Sign in with ChatGPT binding](https://github.com/router-for-me/CLIProxyAPI/blob/v8.1.41/internal/cmd/siwc_bind.go). The latter requests the direct plan-use scope and stores the approved SIWC registration and host ID on Phoebe. It is not a request to serve arbitrary inference through the original Codex credential. Review the [supported plan-use flow](https://developers.openai.com/siwc/token-sharing-open-source) and approve only the intended account/workspace and usage. Never paste passwords, device codes, callback URLs, auth JSON, or tokens in chat/logs.

After Flux reports the login deployment Ready, use the phone's authenticated Kubernetes terminal over VPN:

```sh
kubectl -n ai rollout status deploy/agentgateway-siwc-login
kubectl -n ai exec -it deploy/agentgateway-siwc-login -- sh /config/device-login.sh
```

Open the official OpenAI device verification page printed by the command and approve your own sign-in. If device authorization is disabled or not available, stop rather than work around account policy. After completion, start the dedicated plan-sharing authorization:

```sh
kubectl -n ai exec -it deploy/agentgateway-siwc-login -- sh /config/plan-bind.sh
```

Open the printed authorization URL in your phone browser; review the requested direct plan-use scope. The pinned CLI supports pasting the resulting loopback callback URL into **its own private interactive terminal prompt** if the phone cannot reach the callback. Alternatively, with another terminal on the phone and the CLI listening, forward the callback only to local loopback:

```sh
kubectl -n ai port-forward --address 127.0.0.1 deploy/agentgateway-siwc-login 1455:1455
```

The bind command must explicitly report success. Do not copy the resulting files to other workloads or enable the management server. Report only whether sign-in succeeded, not its contents. No provider traffic can reach this login pod. Keep the existing API-only `agentgateway-cliproxy` child suspended. A separate reviewed runtime change must stop the login pod before attaching its PVC, verify the SIWC grant fail-closed, restrict inference to the official Responses endpoint and explicitly supported models, and ensure the original outer Codex grant cannot be selected for general inference. Confirm exact plan/model entitlements and usage controls before any authorized test; no consumer migration follows from sign-in alone.
