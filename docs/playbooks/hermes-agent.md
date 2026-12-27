# Hermes Agent on Phoebe

A new, independent Hermes Agent on Phoebe, in namespace `ai`. It does not import an
existing Hermes configuration, Matrix device, virtual key, PVC, or plugin.
The Flux Kustomization `hermes-agent` is **suspended by default**: merging this PR
does not start the bot or allocate its storage.

## Architecture

- The versioned official Hermes image v1.1.1 (pinned manifest digest) owns Hermes
  itself, its Python environment, and dependency generations (Hermes PM).
  The full image includes Matrix and its E2EE dependencies.
- The init container installs a checksum-pinned mise binary and the initial
  toolchain (Node 26.15.1 and Python 3.14.9). These are for terminal tools and
  plugins, not a replacement for the Hermes-managed Python runtime. The image
  already includes uv for Hermes PM.
- A single `Recreate` Deployment uses the upstream s6 entrypoint. It needs a root
  bootstrap to run s6; the gateway and agent/plugin code run as the image's
  unprivileged Hermes user (UID/GID 10000). There is no Kubernetes API token,
  host mount, Docker socket or privileged container. The authenticated Webapp
  listener is exposed only through the external HTTPS Gateway.
- A new 15 GiB `miroir-local` claim, protected by Kopiur, holds `/opt/data`:
  sessions, memory, skills, plugin code and generated dependency environments,
  Matrix crypto state, workspace, mise config/tools/cache and the formula prefix.
  Keep an eye on disk usage: tool rebuilds and formulae can be large, and this
  whole PVC is backed up. Confirm headroom and the existing Kopiur repository is healthy
  before enabling the app.
- Network isolation allows only external Envoy pods to the Webapp port and denies
  other unsolicited inbound traffic; the
  existing Cilium label policies allow DNS, public HTTPS, the external gateway
  (for Matrix) and LiteLLM. Add narrowly scoped access for any future plugin
  which explicitly needs another internal service. Do not mount admin
  credentials or grant whole-cluster access.

The app is deliberately local to Phoebe rather than adding another unused
shared base. Its Kubernetes manifests and bootstrap files are under
`kube/deploy/apps/phoebe/ai/hermes-agent/app`.

## 1. Prepare Matrix and credentials

Use the existing Matrix homeserver at `https://matrix.hayden.moe`. Its Matrix
server name is `hayden.moe`. Create a **new, non-admin bot account**, for example
`@hermes-agent:hayden.moe`, using your existing Continuwuity account-provisioning
process. Do not reuse the existing Hermes device or your personal account.

Phoebe uses Kanidm OIDC for Continuwuity, so a local bot does not need its own
OIDC account or Element login. From your existing Matrix admin account, open the
private server-admin room and run:

```text
!admin users create hermes-agent
!admin users issue-token hermes-agent <generated-password>
```

Check `!admin users issue-token --help` if the installed version's syntax
differs. This creates a device for the bot and returns its access token; see
[Continuwuity's bot-account guidance](https://www.continuwuity.org/authentication/oidc#minting-tokens-for-non-oidc-accounts).
Use the private admin room or the server console only. Save the generated token
directly in 1Password; redact the password and token messages afterwards, but
remember redaction is not a guarantee of erasure. Never use your personal
access token. If exposed to anyone untrusted, revoke the bot's token and mint
another before deploying.

From your usual Matrix client, invite the bot to a private encrypted chat; it
will join after startup. Note its actual room ID (starts with `!`, not the
`#` alias). Element Web's room settings → Advanced shows the internal room ID;
a message permalink containing the room ID also works on mobile. Get the exact
Matrix user ID(s) authorised to talk to the bot.

In the 1Password vault `cluster-phoebe`, create a distinct item named
`app-hermes-agent` with these field labels:

| Field | Value |
| --- | --- |
| `access-token` | New bot's own Matrix access token |
| `user-id` | New bot's full Matrix user ID |
| `allowed-users` | Comma-separated full Matrix user IDs permitted to interact with the bot |
| `allowed-rooms` | Comma-separated private room IDs, not aliases |
| `recovery-key` | Optional Matrix recovery key, for the bot account's cross-signing |

Never paste these values into the Git repo. The ExternalSecret extracts the item
into `hermes-agent-matrix` in the `ai` namespace. The four required fields must
exist and be non-empty; the startup guard refuses to start otherwise. Do not use
wildcards or grant broad sender access. Hermes' Matrix adapter exempts DMs (and
two-person rooms treated as DMs) from the room allowlist, so the exact **user**
allowlist is important.

E2EE is required by default, rather than silently falling back to no encryption.
If the bot has a recovery key, provide it for cross-signing. Otherwise follow
the [Matrix setup and E2EE guide](https://github.com/NousResearch/hermes-agent/blob/v1.1.1/apps/docs/content/en/user-guide/messaging/matrix.md).
Persist the device's crypto store; if it is lost, generate a fresh bot access
token/device as directed upstream rather than reusing a stale crypto identity.

No separate LiteLLM password is required: the new `LiteLLMVirtualKey` named
`hermes-agent` creates `hermes-agent-litellm` with key `api-key`. Initially it is
limited to `gpt-6.1-luna` and `gpt-6.2-sol`, with Luna as the default. The PR adds
both aliases to the existing LiteLLM proxy; both use the Responses API via a
named Hermes custom provider (`transport: codex_responses`). Confirm the proxy's
upstream account supports both aliases and test both after enabling the app.
The model declarations can reconcile independently of the suspended Hermes app.

## 2. Enable and verify

Use the repo's existing mise toolchain on your workstation:

```sh
mise install
mise run kubeconfig phoebe
export KUBECONFIG="$PWD/kube/clusters/phoebe/kubeconfig"
```

Once the secrets are prepared, storage checked, and the gateway log redaction
is reconciled (see **Mobile access** below), change `spec.suspend: true`
to `false` in `kube/deploy/apps/phoebe/ai/hermes-agent/ks.yaml` and merge that
change. (Suspending Flux after deployment does **not** stop an existing bot.)

```sh
flux reconcile kustomization cluster-apps -n flux-system --with-source
flux reconcile kustomization hermes-agent -n ai --with-source
flux get kustomizations -n ai
kubectl -n ai get kanidmoauth2client hermes-agent
kubectl -n ai wait --for=condition=Ready externalsecret/hermes-agent-matrix --timeout=5m
kubectl -n ai get pvc hermes-agent
kubectl -n ai rollout status deployment/hermes-agent --timeout=10m
kubectl -n ai logs deployment/hermes-agent -c bootstrap
kubectl -n ai logs deployment/hermes-agent -c gateway --tail=100
kubectl -n ai exec deployment/hermes-agent -c gateway -- hermes gateway status
```

The first bootstrap downloads the pinned mise binary and the configured tools.
Subsequent restarts reuse the tools on the PVC. If startup fails, inspect the
appropriate container log; don't expose the Secret values.

From your authorised Matrix account, send a harmless message to the bot in the
private encrypted room. Check that the response is encrypted, that the selected
model works and that an unlisted sender cannot trigger a turn. Use `hermes model`
to select Sol, test a turn, then switch back to Luna if desired. In the intended
private room, set the notification destination with `!sethome` (or `/sethome` if
your client passes it through), if you want cron/heartbeat notifications there.
Do not set a public room as the notification destination.

### Mobile access (Hermes Webapp and Kanidm)

The new gateway Webapp is served at `https://hermes-agent.hayden.moe` through
Phoebe's existing external HTTPS listener. The old Hermes hostname and OIDC
client are untouched. The gateway's legacy dashboard (9119) and OpenAI-style
API server remain disabled. No second login proxy is used: the mobile app's
native auth and WebSocket requests need to reach Hermes itself.

The existing `kanidm/public` component provisions a public PKCE (S256) client
`hermes-agent` and an owner-only group containing `hayden`. It registers only
`https://hermes-agent.hayden.moe/auth/callback` as the callback. There is no
OIDC client secret to create or copy. A pod scheduling gate waits for the
client to reconcile. Every admitted OIDC user has full owner access to this
agent; do not broaden the group to household or general users. Hermes verifies
the issuer and client audience itself.

The Webapp listener listens on port 9120 within the pod and the ClusterIP
Service routes only that port. Only the external Envoy pods may connect; the
matching dataplane egress policy is limited to 9120. `dashboard.trusted_proxies`
uses Phoebe's bounded pod CIDR because Envoy replica IPs are dynamic; the
port-scoped ingress policy restricts which pods may forward headers. The HTTPS
route explicitly sets the canonical forwarding headers and strips an arbitrary
prefix. Envoy's shared access log uses `%PATH(NQ:ORIG_OR_PATH)%` so OAuth codes
and WebSocket bearer tokens in query strings are not recorded (paths without
queries remain logged). Verify the updated Envoy configuration is accepted and
reconciled before enabling Hermes. Do not expose port 9120 directly.

After rollout, first check from an unauthenticated browser or curl:

```sh
curl -fsS https://hermes-agent.hayden.moe/api/status | jq '{auth_required, auth_providers}'
curl -sS -o /dev/null -w '%{http_code}\n' https://hermes-agent.hayden.moe/api/auth/me
```

Expect the status probe to show `auth_required: true` and `self-hosted` as the
only sign-in provider. The unauthenticated request must return HTTP 401. Verify the login redirects to Kanidm, sets Secure cookies, and rejects
an account that is not assigned to the app (do not create a test user just for
this). Verify an unauthenticated WebSocket cannot open a chat and that a harmless
canary query to the Hermes hostname is absent from gateway log **query strings**.
If any of these checks fail, disable the HTTPRoute and investigate before use.

On Hermes Mobile, choose **Connect to a Self-Hosted Server**, enter
`https://hermes-agent.hayden.moe` and follow the sign-in flow using your Kanidm
account. Check one harmless chat and confirm it appears in the shared gateway
sessions. Matrix can still be used independently. Push notifications may need
the optional mobile connector plugin; do not enable it until reviewed.
See the [pinned Webapp authentication guide](https://github.com/NousResearch/hermes-agent/blob/v1.1.1/apps/docs/content/en/user-guide/features/webapp-auth.md#self-hosted-oidc)
and [mobile guide](https://github.com/NousResearch/hermes-agent/blob/v1.1.1/apps/docs/content/en/user-guide/mobile.md).

## 3. Mise and Homebrew

Open a shell as the **Hermes user**, not root. Kubernetes exec defaults to the
container's root bootstrap UID, so explicitly drop privileges:

```sh
kubectl -n ai exec -it deployment/hermes-agent -c gateway -- \
  /command/s6-setuidgid hermes /usr/bin/env HOME=/opt/data /bin/bash -l
cd /opt/data
mise --version
mise ls
mise bootstrap --only tools
mise exec -- node --version
mise exec -- python --version
```

The initial global mise config is seeded into
`/opt/data/.config/mise/config.toml`, and the default global toolchain is
installed by the init container. Login shells find its shims automatically.
In a non-login script or plugin, use `mise exec -- <command>` for managed
tools rather than relying on PATH. Do not use mise to replace Hermes's own
internal interpreter or apply `pip install` to the sealed application venv.

Add further tools to the persistent global configuration using `mise use -g`
with reviewed tool names and versions. Run `mise bootstrap --only tools` again;
both the config and installed tools are retained on pod replacement. Keep signature
and checksum verification enabled.

Mise installs Homebrew formulae directly using its native `brew` bootstrap
manager; there is no Homebrew checkout, Brewfile, or `brew` executable needed.
The standard formula prefix `/home/linuxbrew/.linuxbrew` is backed by the PVC,
with the directory prepared by the init container as the Hermes user. Keep
sudo disabled (the seed sets `settings.system_packages.sudo = false`). The
seeded `[bootstrap.packages]` contains `"brew:tree" = "latest"` as an example.
Review the package list before installing:

```sh
mise bootstrap --only packages,tools --dry-run
mise bootstrap --only packages,tools
mise bootstrap packages status
tree --version
```

To persist and install another formula, or explicitly upgrade formulae:

```sh
mise bootstrap packages use -g brew:jq
mise bootstrap packages upgrade --manager brew --dry-run
mise bootstrap packages upgrade --manager brew
```

The formula prefix's `bin` and `sbin` are already on login shell PATH; no
`brew shellenv` is needed. Formulae are optional, not installed on each pod
start (the init container runs only the native `tools` phase). If a formula
requires OS packages not present in the base image, use a reviewed derivative
image rather than granting the agent root. See the [native brew bootstrap docs](https://mise.jdx.dev/bootstrap/packages/brew.html).

## 4. Install a plugin (including Heartbeat 2.0)

Choose the actual source and review it first; no third-party plugin is
preinstalled or implicitly trusted by this deployment. Use the same
non-root shell from above:

```sh
# The following are placeholders for the supplied plugin repository and commit.
hermes plugins install owner/repo --ref <reviewed-full-commit-sha> --no-enable
hermes plugins list

# After reviewing the installed manifest and code, enable its actual plugin name.
hermes plugins enable <plugin-name>
hermes plugins list
```

Run the interactive prompts for Python dependencies and capability requests
yourself. Do not use `--force` to bypass a plugin security check. For native
plugins packaged as directories, Hermes also discovers
`$HERMES_HOME/plugins/<name>/plugin.yaml`; enable the registered name explicitly.
See the pinned [Hermes plugin guide](https://github.com/NousResearch/hermes-agent/blob/v1.1.1/apps/docs/content/en/user-guide/features/plugins.md).

### Optional: HeartBeat 2.0 specifically

[HeartBeat 2.0](https://github.com/electricsheephq/heartbeat2) is also listed in the
[Hermes Marketplace](https://hermesagent.com/marketplace/heartbeat2). Its upstream
v0.6.5 tag was resolved to the following commit on 27 December 2026; review the
source before enabling it, or use a newer release after reviewing it.

```sh
hermes plugins install electricsheephq/heartbeat2 --ref 93f9f0307a3089669762de02e7c013414e454d13 --no-enable
hermes plugins enable heartbeat2
```

When you explicitly want it to initiate gateway turns, merge this setting into
the **existing** `plugins` section in `/opt/data/config.yaml`; don't overwrite the
enabled plugin list or other entries.

```yaml
plugins:
  entries:
    heartbeat2:
      allow_gateway_injection: true
      settings:
        agent_can_create: ask_first
        own_time_hours: 0
        dm_only: true
        max_model_wakes_per_day: 4
        max_messages_per_day: 2
```

Keep own time off initially and review the plugin's budgets and quiet hours
with `hermes plugins config heartbeat2`. For silent wakes, upstream recommends
`display.interim_assistant_messages: false` and
`display.platforms.matrix.tool_progress: off`. Matrix rooms treated as DMs have
additional controls in HeartBeat; only enable active roles in intended private
conversations. Restart, check `/pulse` (or `!pulse`) and schedule one harmless
five-minute reminder in the authorised encrypted DM before trusting background
work. `/pulse off` stops the plugin's work in that chat. Neither plugin installation
nor proactive turns are enabled by this PR.

Hermes may install approved Python plugin dependencies via its PM-managed
generations under `/opt/data/installs`, and Node dependencies into the plugin
directory. Code, configuration, dependency selections and state persist on the
PVC. Plugin installation does not require the agent to edit the container image
or receive the Docker socket. Changes to `config.yaml` or `mise.toml`
seeds are intentionally applied only to new state; deliberately edit the
persisted files on an existing agent or migrate them in a follow-up change.

After installing/enabling a plugin, restart the gateway if the plugin needs it:

```sh
kubectl -n ai rollout restart deployment/hermes-agent
kubectl -n ai rollout status deployment/hermes-agent --timeout=10m
kubectl -n ai exec deployment/hermes-agent -c gateway -- hermes plugins list
kubectl -n ai exec deployment/hermes-agent -c gateway -- hermes gateway status
```

Verify the plugin survives the restart, that it can send a test notification to
the intended Matrix room, and that disabled plugins do not load.

## 5. Stop, upgrade and recover

To stop the new bot without removing its data, set `spec.replicas: 0` in its
Deployment in Git and reconcile it. Re-enable with `1`. Never run two instances
against the same Matrix device and PVC. Do not delete the Flux Kustomization to
stop the bot; pruning could remove the PVC.

Update the official image digest/tag together in the init container (the gateway
uses its YAML anchor). Review migration notes for the new release and verify
the backup before upgrading. Keep the existing persisted state and Matrix crypto
store. The pinned mise version/checksums are maintained in `bootstrap.sh`; update
all architecture checksums in the same commit.

This setup is intentionally separate from the existing Hermes definition and
does not remove or alter it.
