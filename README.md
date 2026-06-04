# Publish Microsoft Foundry Agents to Microsoft Teams — Private-Network Edition

Ship a privately-networked Microsoft Foundry agent to Microsoft Teams in **two
minutes per agent**, with **zero custom bot code** and **no public exposure of
your Foundry resource**. One shared APIM + container-app translator hosts
unlimited agents across unlimited Foundry projects.

> **Demo video:** [pf_agent_to_teams.mp4](https://onedrive.cloud.microsoft/:v:/a@ub3eg2k3/S/cQrZnHlnmBskTJ-AoDHyKHKnEgUCA-ywu7iLUlywEFR5yFPyCA)
> &nbsp; — end-to-end walkthrough: pick a Foundry agent in the Streamlit UI →
> click **Publish** → sideload the `.zip` in Teams → chat with the agent.

---

## Why this exists

The new Foundry portal has a **Publish ▾ → Publish to Teams** button. It
works fine when Foundry has public ingress; it fails silently the moment you
set `publicNetworkAccess = Disabled`, because Microsoft's Bot Channel Service
runs in the public Microsoft cloud and cannot dial a private endpoint.

The standard workarounds (a Python bot in App Service per agent; YARP reverse
proxies; one Azure Bot per agent wired up by hand) all create per-agent code
+ per-agent infrastructure that has to be redeployed and debugged every time
someone publishes a new agent. **They don't scale.**

This repo replaces all of that with:

| Component | Lifetime | Who deploys |
|---|---|---|
| **Shared APIM** (External VNet) | One per tenant | Platform team, once |
| **Shared Container Apps Environment** (internal) + ACR + UAMI | One per tenant | Platform team, once |
| **Streamlit publisher UI** on Container Apps + Easy Auth | One per tenant | Platform team, once |
| **Per-agent**: Entra app + Bot Service + Teams channel + per-bot Container App + APIM operation | Per published agent | Any user via UI or CLI, ~2 min |

After the one-time setup, end users self-serve from a browser: pick a
subscription → Foundry account → project → agent → click **Publish** →
download the Teams `.zip`. No PowerShell, no Bicep, no tickets.

---

## What this repo gives you (4 prongs)

The repo ships **four independent deliverables**. You can use any subset —
e.g., if you already have private Foundry, skip prong 1; if you only want CLI
publishing, skip prong 4.

| # | Prong | When to use | Where it lives | Jump to |
|---|---|---|---|---|
| **1** | **Private Foundry infra** (Bicep) | Stand up a new private-networked Foundry account + project from scratch | [`main.bicep`](main.bicep), [`add-project.bicep`](add-project.bicep), [`modules-network-secured/`](modules-network-secured/) | [Part 1](#part-1--deploy-private-foundry-infrastructure) / [INFRA_PRIVATE_FOUNDRY.md](INFRA_PRIVATE_FOUNDRY.md) |
| **2** | **APIM + Bot bridge infra** (Bicep) | One-time per tenant — enables Teams to reach private Foundry through APIM + a translator running in an internal CAE | [`publish-agent/bootstrap.bicep`](publish-agent/bootstrap.bicep), [`publish-agent/bootstrap-translator.bicep`](publish-agent/bootstrap-translator.bicep) | [Part 2a](#part-2a--apim--bot-bridge-infra-required) |
| **3** | **CLI publisher** (`publish-agent.ps1`) | Developers, CI/CD, batch publishing — one PowerShell command per agent | [`publish-agent/publish-agent.ps1`](publish-agent/publish-agent.ps1), [`publish-agent/publish-agent.bicep`](publish-agent/publish-agent.bicep) | [Part 3 Option B](#option-b--powershell-cli-publish-agentps1) |
| **4** | **Streamlit publisher UI** | Self-serve browser publish for non-developer users; pick agent → click *Publish* → get `.zip` | [`publish-agent/streamlit_app/`](publish-agent/streamlit_app/) | [Part 2b](#part-2b--streamlit-publisher-ui-optional) + [Part 3 Option A](#option-a--browser-ui-streamlit_app) |

Prongs **3 and 4 do the same thing** — they both deploy the same
`publish-agent.bicep` per agent. Pick CLI if you're a developer; pick UI if
you want non-developers in your org to self-serve. You can deploy both.
**Prong 2 is required by both 3 and 4.** Prong 1 is independent — skip it if
you already have a private Foundry account.

---

## Architecture

```mermaid
flowchart LR
    user["Teams user<br/>(personal chat or org-installed app)"]
    bcs["Bot Framework Channel Service<br/>(Microsoft cloud, public)"]
    apim["APIM<br/>External VNet<br/>validate-jwt"]
    cae["Container Apps Environment<br/>(internal, in Foundry VNet)"]
    tx["Per-bot translator Container App<br/>(botbuilder Activity → Foundry)"]
    pe["Foundry private endpoint"]
    foundry["Foundry agent<br/>publicNetworkAccess=Disabled"]

    user --> bcs --> apim
    apim -->|"POST /bot/agents/{agentId}/messages<br/>private DNS"| cae --> tx
    tx -->|"agent SDK<br/>over private endpoint"| pe --> foundry
    foundry -->|reply| tx -->|"send Activity back"| bcs --> user
```

**Why a translator container at all?** Foundry exposes the OpenAI Assistants
v2 surface (`/threads`, `/runs`, …), not the Bot Framework Activity Protocol
that Teams speaks. The translator is a ~300-line FastAPI + botbuilder app that
receives the Teams Activity, calls the Foundry agent via the SDK, and posts
the reply back to Bot Channel Service. It runs in the **internal** Container
Apps Environment so it can reach the Foundry private endpoint while being
unreachable from the public internet.

**Why APIM in front?** Bot Channel Service can only post to public HTTPS. APIM
provides:
- the public ingress (External VNet mode: public FQDN, NIC inside the VNet),
- Bot Framework JWT validation (`iss = api.botframework.com`,
  `aud = <bot AppId>`),
- a single shared entry point regardless of how many agents are published.

---

## Repository layout

```
foundry_to_teams_privately_configured/
├── README.md                       ← you are here
├── INFRA_PRIVATE_FOUNDRY.md        Detailed reference for the private-Foundry
│                                    infra Bicep (main.bicep + add-project.bicep)
├── PRIVATE_FOUNDRY_TO_TEAMS.md     Legacy "Python bot in App Service" pattern —
│                                    kept as a fallback for tenants that can't run APIM
├── PUBLISH_TO_TEAMS_STEPS.md       Manual portal-driven walkthrough for the publish
│                                    flow (now superseded by publish-agent/ but useful
│                                    for understanding what each Azure resource does)
├── CHRONOLOGICAL_ACTION_LOG.md     Build history + dead ends (audit trail)
│
├── main.bicep / main.bicepparam    Private-Foundry infra (VNet, account, project,
│                                    cosmos, search, storage, caphosts) — see INFRA_*
├── add-project.bicep               Add additional Foundry projects to an existing account
├── modules-network-secured/        Bicep modules for the above
├── diagrams/                       Layer-by-layer deployment diagrams (PNGs)
│
└── publish-agent/                  ⭐ The Teams-publishing solution
    ├── README.md                    full setup + per-agent publish docs
    ├── bootstrap.bicep              one-time: APIM + base API + JWT policy
    ├── bootstrap-translator.bicep   one-time: CAE + ACR + UAMI for translator containers
    ├── publish-agent.bicep          per-agent: Bot + Teams channel + per-bot container
    ├── publish-agent.ps1            CLI publisher (devs / CI / batch)
    ├── translator/                  FastAPI + botbuilder translator image source
    ├── policies/                    APIM XML policy fragments
    ├── manifest/                    Teams app manifest template + icons
    └── streamlit_app/               Browser UI publisher (deploy once per tenant)
        ├── README.md                 deploy + auth + OBO details
        ├── app.py / publisher.py / discovery.py / auth.py / config.py
        ├── arm/publish-agent.json    compiled from ../publish-agent.bicep
        ├── Dockerfile + rebuild-arm.ps1
        └── .env.example
```

---

## Quick start

Three sections below — read in order if you're starting from a blank tenant,
or skip ahead if you already have private Foundry + APIM:

1. **[Part 1 — Deploy private Foundry](#part-1--deploy-private-foundry-infrastructure)** — `main.bicep`. Skip if you already have a private Foundry account.
2. **Part 2 — One-time Teams-publish setup** — done once per tenant. Split into:
    - **[Part 2a — APIM + Bot bridge infra](#part-2a--apim--bot-bridge-infra-required)** *(required for any publishing)*
    - **[Part 2b — Streamlit publisher UI](#part-2b--streamlit-publisher-ui-optional)** *(optional — only if you want the browser UI)*
3. **[Part 3 — Publish an agent](#part-3--publish-an-agent)** — done per agent, ~2 min. Two interchangeable paths: PowerShell CLI or Streamlit UI.

> **Tenant access requirements** for the platform-team person doing Parts 1–2:
> - **Owner** (or Contributor + User Access Administrator) on the target resource group
> - **Application Administrator** on the tenant (creates Entra apps for bots)
> - **Microsoft.ApiManagement**, **Microsoft.App**, **Microsoft.BotService**,
>   **Microsoft.CognitiveServices** resource providers registered
> - Quota: APIM Developer or Premium SKU; one Container Apps Environment;
>   Cognitive Services capacity for your model
>
> **Tenant access for end users** doing Part 3 from the Streamlit UI:
> - `Azure AI Developer` on the Foundry project
> - `Contributor` on the publish-target resource group
> - `Key Vault Secrets Officer` on the bot-secrets vault
> - `AcrPush` on the translator ACR
> - **No tenant-admin role required** (the Entra-app creation uses delegated
>   `Application.ReadWrite.OwnedBy`, scoped to apps the user owns)

---

### Part 1 — Deploy private Foundry infrastructure

If you already have a privately-networked Foundry account (`publicNetworkAccess
= Disabled`) with at least one project and one published agent, **skip to Part 2**.

Otherwise: see **[INFRA_PRIVATE_FOUNDRY.md](INFRA_PRIVATE_FOUNDRY.md)** for the
full deployment guide. Short version:

```powershell
az group create -n rg-foundry-private -l swedencentral
az deployment group create `
  -g rg-foundry-private `
  --template-file main.bicep `
  --parameters main.bicepparam `
  --name foundry-private-init
```

> ⚠️ **Known issue — capability-host "phantom timeout".** Bicep may hang ~52
> min on the capability-host steps even though the backend created them in
> 3–6 min. See **[PUBLISH_TO_TEAMS_STEPS.md](PUBLISH_TO_TEAMS_STEPS.md#step-0)**
> for the LIST-then-direct-PUT workaround. Do not blindly retry Bicep.

To access the new Foundry portal (`ai.azure.com`) once Foundry is private, you
need a browser session **inside the VNet**:

- **Production:** ExpressRoute / site-to-site VPN already peered to the Foundry VNet.
- **Dev / POC, password+MFA tenants:** Bastion Developer SKU + a Win11 jumpbox VM
  (see [PUBLISH_TO_TEAMS_STEPS.md § Step 0.9](PUBLISH_TO_TEAMS_STEPS.md#step-09)).
- **Dev / POC, passkey/FIDO2-only tenants:** Bastion can't pass FIDO2 through.
  Use a Point-to-Site VPN gateway instead — see
  **[../P2S_VPN_DEV_ACCESS.md](../P2S_VPN_DEV_ACCESS.md)**.

To add more Foundry projects to an existing account later: run
`add-project.bicep` (see [INFRA_PRIVATE_FOUNDRY.md](INFRA_PRIVATE_FOUNDRY.md#adding-multiple-projects-to-foundry-deployment)).

---

### Part 2a — APIM + Bot bridge infra (required)

This stands up the shared infrastructure **every published agent reuses** —
APIM for public ingress + JWT validation, and the internal Container Apps
Environment + ACR + UAMI that host per-bot translator containers. **Required
whether you use the CLI publisher (prong 3) or the Streamlit UI (prong 4).**
Done once per tenant by the platform team.

See **[publish-agent/README.md](publish-agent/README.md)** for the
full walkthrough. The two Bicep deployments are:

```powershell
cd publish-agent

# (a) APIM External VNet + Foundry private DNS link + base API + JWT policy
az deployment group create -g <rg> `
  --template-file bootstrap.bicep `
  --parameters bootstrap.bicepparam

# (b) Container Apps Environment (internal) + ACR + UAMI for translators
az deployment group create -g <rg> `
  --template-file bootstrap-translator.bicep `
  --parameters bootstrap-translator.bicepparam
```

### Part 2b — Streamlit publisher UI (optional)

**Skip this section if you only want CLI publishing (prong 3).** Deploy the
Streamlit publisher UI when you want non-developers in your org to self-serve
agent publishing from a browser.

Deploy the Streamlit publisher to Azure once, behind Easy Auth.
See **[publish-agent/streamlit_app/README.md](publish-agent/streamlit_app/README.md)**
for both target options:

| Target | When to pick | Notes |
|---|---|---|
| **Azure Container Apps** (recommended) | Default | Same CAE as the translators; Easy Auth; scales to zero. |
| **Azure App Service (Linux container)** | Tenants that have App Service Plans already and don't want to add CAE for the UI | P1v3 or better; same image, same env vars, same Easy Auth config. |

---

### Part 3 — Publish an agent

Two equivalent paths — both deploy the **same** ARM template
(`publish-agent.bicep`) and produce the same Azure resources.

#### Option A — Browser UI (`streamlit_app`)

For non-developer users in your org. Open the deployed Streamlit URL:

1. Sign in (Easy Auth → your tenant SSO).
2. Pick subscription → Foundry account → project → agent.
3. Enter a display name and (optional) icons.
4. Click **Publish**. The UI:
   - creates a SingleTenant Entra app for the bot,
   - writes a fresh client secret to Key Vault,
   - builds and pushes the per-bot translator image to ACR,
   - deploys `publish-agent.bicep` (Bot Service + Teams channel + per-bot Container App + APIM operation),
   - rewrites the APIM api-base policy to add the new bot's AppId to the validate-jwt audience list,
   - returns a downloadable `<DisplayName>.zip` Teams app package.

#### Option B — PowerShell CLI (`publish-agent.ps1`)

For developers / CI / batch. One command per agent:

```powershell
./publish-agent.ps1 `
  -ResourceGroup    rg-foundry-private `
  -ApimName         apim-foundry-tenant `
  -FoundryAccount   foundry-acct `
  -FoundryProject   default-project `
  -AgentId          asst_xxxxxxxxxxxxxxxx `
  -DisplayName      "Sales Copilot" `
  -BotShortName     sales-copilot `
  -BotSecretsKeyVaultName kv-foundry-bots
```

---

## Publishing to Teams: personal vs org / team

Once the publisher returns `<DisplayName>.zip`, **where** that package can be
installed depends on Teams admin policy in your tenant.

| Distribution | Who installs | What's required |
|---|---|---|
| **Personal sideload** (single user, 1:1 chat with bot) | The user themselves | Teams Admin Center → *Manage apps* → *Org-wide app settings* → **Allow interaction with custom apps**: ON. Users → *Apps* → *Manage your apps* → *Upload a custom app*. **No admin approval needed per app.** Great for pilots and demos. |
| **Org-wide / team install** (any user in the tenant, or pinned in policies) | A Teams admin | Teams Admin Center → *Manage apps* → *Upload new app* → upload zip. Then attach to a **Permission policy** + **Setup policy** to make it available, optionally pre-pinned, for the target users / groups. |
| **Specific team only** | A Team owner | After org-wide upload, the team owner adds it via *Manage team* → *Apps* → *More apps* → *Built for your org*. |
| **Microsoft 365 Copilot agent** (declarative agents surface) | Same as above + an M365 Copilot license on the consuming user | Manifest version ≥ 1.17 with the `copilotAgents` section. The Foundry **Publish ▾ → Publish to Teams and M365 Copilot** path produces a compatible manifest; this repo's manifest template does too. |
| **Cross-tenant** (Foundry in tenant A, Teams users in tenant B) | Admin in tenant B | The Bot's Entra app must be **MultiTenant** (not SingleTenant — change `--sign-in-audience` and update the bot's `MicrosoftAppType`). APIM stays in tenant A. See PRIVATE_FOUNDRY_TO_TEAMS.md "Cross-tenant addendum". |

> The Streamlit publisher creates the Entra app as **SingleTenant** by default
> (locks bot identity to the Foundry tenant — recommended for enterprise).
> Override only if you need cross-tenant distribution.

---

## Multi-project / multi-Foundry-account against the same APIM

The shared APIM + translator infrastructure intentionally supports unlimited
agents across unlimited projects. There are three configurations:

### 1. Same Foundry account, multiple projects — works out of the box

The APIM API forwards `POST /bot/agents/{agentId}/messages` to the per-bot
translator container, which calls Foundry by **(project endpoint, agent id)**.
Each `publish-agent.bicep` deployment plumbs its own project endpoint into the
translator container as an env var. APIM doesn't need to know which project an
agent belongs to.

→ **No extra setup.** Just publish agents from different projects via the
same Streamlit UI / CLI; each one becomes a separate Container App + Bot
Service, all routed through the same APIM API.

### 2. Multiple Foundry **accounts** in the same VNet — works with a small extension

If you have e.g. `foundry-prod` and `foundry-research` accounts both
private-endpoint'd into the same VNet:

- The CAE + ACR + APIM stay shared.
- Both accounts' private endpoints must be reachable from the CAE subnet —
  this is automatic if both are in the same VNet (or peered VNets) and have
  `privatelink.services.ai.azure.com` linked.
- The translator container talks to whichever Foundry account its env var
  `AZURE_EXISTING_AIPROJECT_ENDPOINT` points to. The Streamlit publisher sets
  this per-publish from the project the user picks.

→ **Nothing in APIM changes** — the api-base policy just trusts the
per-bot AppIds in `<value>` claims; backend routing happens in the operation
policy by rewriting to the per-bot Container App's internal FQDN.

### 3. Multiple Foundry accounts in **different VNets** — need peering or a second CAE

If the second Foundry account is in a non-peered VNet, the translator
container can't see it. Options (in order of preference):

1. **VNet peering** between the two Foundry VNets, then link the
   `privatelink.services.ai.azure.com` zone to both.
2. **Second Container Apps Environment** in the other VNet, with its own
   ACR (or a shared ACR with cross-VNet pull). APIM stays single; add a
   second APIM API or a routing policy in api-base that chooses backend by
   AppId-prefix or path-prefix.
3. **Second APIM** in the other VNet, shared Streamlit publisher that
   targets either APIM based on the chosen Foundry account.

Option 1 is by far the simplest. Use option 2/3 only if peering is forbidden
by network policy.

---

## What the translator does — and does NOT — proxy

This is the single most common source of confusion when reviewing the
architecture. **The translator sits on the chat I/O path, not the tool-execution
path.** Tool calls (file search, code interpreter, AI Search, MCP tools like
Databricks Genie / Graph / SharePoint) execute **inside the Foundry agent
runtime**, using whatever identity Foundry uses for that tool — never the
translator's identity and never the Teams user's identity.

```mermaid
flowchart LR
    user["Teams user"] -->|Activity| tx["Translator<br/>(bot identity only)"]
    tx -->|"createMessage / run<br/>(Foundry MI)"| foundry["Foundry agent runtime"]

    subgraph foundry_internal["Inside Foundry — translator is NOT involved"]
      foundry -->|"Foundry MI + RBAC"| search["AI Search<br/>(works on private endpoint)"]
      foundry -->|"Foundry MI"| files["File search / Code interpreter"]
      foundry -->|"Microsoft ApiHub SP<br/>(S2S)"| mcp["MCP tools<br/>(Genie, Graph, SharePoint, …)"]
      mcp -->|"Databricks SP +<br/>UC grants"| dbx["Databricks Genie"]
    end

    foundry -->|"final assistant message"| tx -->|Activity| user
```

### Implications

| Foundry capability | Auth used | Goes through translator? | Works behind private network? |
|---|---|---|---|
| AI Search (knowledge) | Foundry managed identity + RBAC | No | ✅ Yes (if private endpoint + RBAC set) |
| File Search | Foundry MI on attached storage | No | ✅ Yes |
| Code Interpreter | Foundry sandbox | No | ✅ Yes |
| Databricks Genie MCP | Microsoft ApiHub SP → Databricks SP | No | ⚠️ Only if Databricks SP works and ApiHub can reach Databricks |
| Graph / SharePoint MCP | ApiHub SP (or future OBO) | No | ⚠️ Same — depends on ApiHub + tool registration |
| Custom MCP servers (OBO / identity passthrough) | Per-user OAuth token | No | ❌ Not today — Foundry hosted MCP doesn't propagate Teams-user identity |

### Bottom line

- **If a tool works in the Foundry playground, it works in Teams via the
  translator with no changes.** The translator never sees the tool call.
- **If a tool fails in the Foundry playground** (e.g., the "S2S registration
  validation failed for servicePrincipal" pattern on Databricks Genie MCP),
  the translator cannot fix it — but it also doesn't make it worse.
- **All Teams users share the same downstream identity** (Foundry MI for
  first-party tools; the Microsoft-managed ApiHub SP for MCP). There is **no
  per-user row-level filtering, no user-scoped audit trail, no Unity Catalog
  user enforcement** through this path. If a customer requires those, they
  need Foundry-platform OBO maturity (currently preview / partial), not a
  translator change.
- **AI Search "just works" because it doesn't use user identity at all** —
  it's the Foundry project MI hitting the Search resource over your private
  endpoint with a pre-granted RBAC role. The same is true for File Search
  and Code Interpreter.

### Why this design

The Bot Framework Activity Protocol carries only the bot's identity and the
user's Teams `aadObjectId`; it does **not** carry an Entra access token usable
against arbitrary downstream resources. Implementing true per-user identity
passthrough would require Teams SSO + on-behalf-of token exchange inside the
translator, **and** Foundry would have to accept and forward that token to its
tool runtime — which the hosted MCP/ApiHub layer does not currently support.
Until Foundry exposes a user-identity propagation contract, the translator
correctly reflects the platform's actual capabilities by *not* pretending to
pass user identity through.

---

## Alternative architecture: Activity-Protocol-native + Teams SSO + OBO

This repo intentionally takes the **simpler, more general-purpose** path:
shared APIM, shared CAE, one stateless translator image per bot, and
**bot-identity-only auth** to Foundry. That trade-off is the right one when
your tools are first-party (AI Search, File Search, Code Interpreter) or
shared-SP MCP (e.g., Databricks Genie via ApiHub), because Foundry itself
doesn't propagate user identity to those tools today either — so per-user
auth in the translator would add complexity for **no actual gain**.

If your scenario *does* need per-user identity end-to-end (e.g., custom MCP
servers that accept OBO tokens, or future Foundry tools that enforce user-
scoped permissions), there is a different path Microsoft is moving toward:

### The "native" path

Skip the translator entirely. Use Foundry's first-party
**Agent Applications** support, which natively speaks the Bot Framework
Activity Protocol *and* propagates the Teams user's identity into the agent
run via Teams SSO + OAuth on-behalf-of (OBO) token exchange.

References (shared by **Piotr Karpala** in chat — credit for steering this
section):

- 📓 **Reference implementation:** [`publish-agent-teams/publish-agent.ipynb`](https://github.com/mattfeltonma/azure-terraform-lab-base-azfw/blob/main/workloads/microsoft-foundry/sample-code/publish-agent-teams/publish-agent.ipynb) — Matt Felton's notebook showing the native Foundry → Teams publish flow inside a Terraform-deployed Foundry lab.
- � **Digital-worker publish script (C#):** [`foundry-samples/samples/csharp/foundry-ai-teammate/scripts/publish-digital-worker.ps1`](https://github.com/microsoft-foundry/foundry-samples/blob/main/samples/csharp/foundry-ai-teammate/scripts/publish-digital-worker.ps1) — official `foundry-ai-teammate` sample showing the native publish path end-to-end.
- �📘 **Foundry docs — Agent Applications:** <https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/agent-applications> — how Foundry exposes an agent as a first-class application that Teams can address directly.
- 📘 **Teams Bot SSO overview:** <https://learn.microsoft.com/en-us/microsoftteams/platform/bots/how-to/authentication/bot-sso-overview?tabs=personal> — Teams SSO + OBO mechanics required for per-user identity flow.

### Side-by-side trade-off

| Concern | **This repo** (APIM + translator) | **Native path** (Agent Applications + SSO/OBO) |
|---|---|---|
| Per-agent code | None — shared image | None — Foundry-managed |
| Identity to Foundry | Bot AppId only (single SP per bot) | Per-user OBO token forwarded to agent run |
| Identity to tools | Whatever Foundry uses (project MI / ApiHub SP) | Same — but downstream tools that accept OBO can now enforce per-user scope |
| Private-Foundry networking | ✅ Works today (APIM External VNet + CAE internal + private endpoint) | ⚠️ Requires Foundry-side support for private-network reachability **from the Bot Channel Service publish path** — currently the gap that made this repo necessary |
| Teams SSO setup per agent | Not needed | Per-agent OAuth connection settings in the Bot resource |
| Tenant-admin involvement | One-time consent for `Application.ReadWrite.OwnedBy` on the Streamlit publisher | Per-agent admin consent for delegated scopes the agent needs against downstream APIs |
| Maturity | Production-stable (this repo) | Public-network samples solid; **private-network publish path is still maturing** |
| Best for | Private Foundry today; shared/SP-auth tools; broad multi-agent self-serve | Public Foundry, or private Foundry once first-party publish supports it; OBO-enabled custom MCP |

### Why this repo still exists

The native path is **strictly better** when it works for your scenario.
Where it falls short — and the gap this repo fills — is that the
**Publish ▾ → Publish to Teams** button in the Foundry portal silently
fails when `publicNetworkAccess = Disabled`, because Bot Channel Service
sits in the public Microsoft cloud and cannot reach a private endpoint.
This repo bridges that gap with public-fronted APIM + an internal
translator until Foundry's first-party publish flow supports private
network reachability natively.

If/when that happens, the recommended migration is:

1. Re-publish each agent through Foundry's native button.
2. Wire Teams SSO per agent as in the SSO docs above.
3. Decommission the per-bot Container App + APIM operation for that agent
   (keep the shared APIM + CAE around only for agents that still need the
   translator path, or tear them down once empty).

---

## Operational notes & known gotchas

### Container App ingress must be `external = true` (yes, really)

Counter-intuitive: even though the **Container Apps Environment** is internal
(no public IP, no public DNS), the per-bot Container App's `ingress.external`
must be `true`. If you set it to `false`, the envoy frontend in the CAE
returns `404 — This Container App is stopped or does not exist` to any client
that isn't in the same CAE (including APIM, which sits in the same VNet but
not in the same CAE).

`external: true` on an app inside an *internal* CAE means **"reachable from
the VNet via the CAE's internal load balancer FQDN"** — there is still no
public IP, no public DNS. The Bicep + ARM in this repo already do this; the
naming is just confusing.

Source: <https://learn.microsoft.com/azure/container-apps/networking?tabs=workload-profiles-env#accessibility-levels>.

### APIM `validate-jwt` does NOT split a CSV named value

A common-looking pattern that **does not work**:

```xml
<claim name="aud" match="any" separator=",">
  <value>{{allowed-bot-audiences}}</value>   <!-- a CSV of AppIds -->
</claim>
```

The `separator` attribute splits the **JWT's** multi-valued claim, not the
policy `<value>` content. APIM compares the JWT `aud` against the literal CSV
string and rejects every token with `TokenClaimValueMismatch`.

The Streamlit publisher rewrites the api-base policy on every publish to emit
**one `<value>` per AppId**:

```xml
<claim name="aud" match="any">
  <value>10cc9325-7009-44df-9ee4-8857433949f0</value>
  <value>a9336707-243e-4db9-899b-f6f4ffd46a53</value>
  <value>211b0075-5896-4b9c-a317-af805fd241c5</value>
</claim>
```

See `publish-agent/streamlit_app/publisher.py::update_api_base_policy` and
`publish-agent/policies/api-base.xml`.

### SingleTenant bots need `https://login.microsoftonline.com/{tenant}/v2.0/...`

The api-base `validate-jwt` includes two `<openid-config>` URLs:

1. `https://login.botframework.com/v1/.well-known/openidconfiguration` — for
   Bot Framework's own signing keys.
2. `https://login.microsoftonline.com/{{bot-tenant-id}}/v2.0/.well-known/openid-configuration`
   — required for SingleTenant bots; without it, APIM rejects tokens with
   `IDX10501: Signature validation failed`.

Both URLs are baked into the policy this repo deploys; the `bot-tenant-id`
named value is seeded by `bootstrap.bicep`.

### Foundry capability-host "phantom timeout"

See **[PUBLISH_TO_TEAMS_STEPS.md § Step 0](PUBLISH_TO_TEAMS_STEPS.md#step-0)**
for the LIST-then-direct-PUT workaround. Do **not** retry the Bicep blindly
— you'll get 409 Conflict on the account caphost and a second phantom timeout
on the project caphost.

### MCP tool errors are NOT translator errors — debug them in the Foundry playground first

If an agent returns "tool failed" / "S2S registration validation failed for
servicePrincipal" / "401 from Databricks" / "Genie connector unavailable" in
Teams, **reproduce it in the Foundry playground first**. Tool execution
happens entirely inside Foundry; the translator only relays the final
assistant message. Common upstream causes:

- The MCP tool's downstream SP (e.g., the Databricks SP) is not granted in the
  target SaaS — fix in Databricks account / Unity Catalog, not in this repo.
- The Microsoft-managed ApiHub SP cannot reach a private-linked downstream
  (Databricks private workspace, private Graph) — needs a network path from
  Foundry's tool runtime, which the customer's connector / VNet design owns.
- The tool requires per-user OBO (identity passthrough) that Foundry's hosted
  MCP doesn't yet propagate from Teams. No translator change fixes this; it's
  a Foundry platform gap. See the **"What the translator does NOT proxy"**
  section above.

### Rich content limits (cards, citations, files)

The translator currently maps **assistant text + simple Markdown** to a Teams
text message. The following Foundry/Assistants outputs are **not yet** mapped
to Adaptive Cards:

- File annotations / citation footnotes from File Search
- Image outputs from Code Interpreter (returned as `image_file` references in
  the run output)
- Inline tool-call traces

These come back as truncated text or are dropped silently. If a customer needs
them, the translator's `_format_assistant_message` is the extension point —
add an Adaptive Card mapper there. Tracked as a known limitation.

---

## Cost reference (per tenant)

| Component | SKU | ~Monthly |
|---|---|---|
| APIM | Developer (dev/test) | $50 |
| APIM | Premium (prod) | $2,800+ |
| Container Apps Environment | Consumption (internal) | $0 base + per-container compute |
| ACR | Basic | $5 |
| Per-bot Container App | Consumption, scale-to-zero | ~$0–$2 idle, ~$0.000024/vCPU-s active |
| Azure Bot Service | F0 | $0 |
| Streamlit publisher Container App | Consumption | $0–$5 (scales to zero off-hours) |
| Key Vault | Standard | $0.03 + ~$0.001/op |

A tenant publishing 100 agents that each handle 10k messages/mo lands around
**$70–$100/mo** on the Developer APIM SKU. The same shape on the "one App
Service per bot" pattern would be **$1,300+/mo** in App Service Plans alone.

---

## Contributing

This repo is an internal Microsoft sample; PRs welcome via fork. Please:

- Run `./publish-agent/streamlit_app/rebuild-arm.ps1` if you change
  `publish-agent.bicep`, and commit the regenerated
  `streamlit_app/arm/publish-agent.json`.
- Keep `policies/api-base.xml` and `publisher.py::update_api_base_policy` in
  sync — both must emit the same JWT validation shape.
- Run any new infra changes through the **[PUBLISH_TO_TEAMS_STEPS.md](PUBLISH_TO_TEAMS_STEPS.md)**
  smoke test (Web Chat first, then Teams sideload).

## License

[MIT](LICENSE).
