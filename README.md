# Private Foundry agents → Teams, on ONE shared container

**Hi Gang 👋** — this repo turns your **private Function-App-per-agent** setup
(each agent = its own function behind APIM) into **one shared Container App**
(also behind APIM) that can publish *any* number of private-network Foundry
agents to Teams — **with or without** an MCP tool that needs per-user auth.

> **TL;DR**
> - Deploy the shared platform **once** (APIM + one Container App + two Entra apps).
> - After that, **each new agent = one "publish"** → a registry row + a Teams `.zip`.
> - **No new compute per agent** — every agent shares the one container behind APIM.

---

## 🎯 What changes for you

| | Your setup today | This repo |
|---|---|---|
| Per-agent objects | Entra app + Azure Bot + Teams app **+ a Function App** | Entra app + Azure Bot + Teams app **+ a registry row** |
| Compute per agent | **one Function App each** | **none** — one shared container |
| Add an agent | deploy + wire a function | **click Publish** (or run a notebook cell) |
| Token/auth | the function mints & forwards the user token (bot-forward) | **Foundry** does the OBO (passthrough) — *or* bot-forward, your choice |

**The migration in one line:** point your agents at the shared container instead
of standing up a Function App each time. Your Databricks/Genie tool keeps working —
it just rides the shared router. (Your function's token dance = our **`oauth` mode**;
or drop it and let Foundry do the OBO = **`app` mode**.)

---

## ⚖️ Function App vs shared Container App

| Dimension | Per-agent Function App (yours) | Shared Container App (this repo) |
|---|---|---|
| Both sit behind | APIM (private) | APIM (private) |
| New agent | Entra app + Bot + **Function App** | Entra app + Bot + **registry row** |
| Compute instances | **N Function Apps** | **1 shared container** |
| Scaling to many agents | N functions to deploy/patch | 1 container, N rows |
| Per-user token | ✅ (function mints & forwards) | ✅ (Foundry passthrough **or** bot-forward) |
| Cost | N always-on/consumption apps | 1 container + shared APIM |
| Publish UX | manual per agent | **UI / notebook / (Terraform, planned)** |
| When it still wins | a single agent, or you *require* the function to mint the token | everything else |

---

## 🚀 3 ways to publish an agent

Pick whichever fits — all produce the same result (Entra app + Azure Bot + Teams channel + registry row + a Teams `.zip`):

| Option | Best for | Where |
|---|---|---|
| **Streamlit UI** | click-to-publish, non-developers | [`publish-agent/streamlit_app/`](publish-agent/streamlit_app/) |
| **Notebook** | see every step in code | [`publish-agent-via-shared-container.ipynb`](publish-agent-via-shared-container.ipynb) |
| **Terraform** (planned) | full IaC / CI | *roadmap — shared-infra module + per-agent module* |

> Both the UI and the notebook call the same tested `publisher.py`, so they behave
> identically. (An older **per-bot** PowerShell CLI also exists —
> [`publish-agent/publish-agent.ps1`](publish-agent/publish-agent.ps1) — but the
> shared route above is the recommended path.)

---

## 🔐 The auth story — and the honest caveat

There are **two boundaries**. Know which one you're on:

- **Boundary A — user identity reaches the MCP.** ✅ **Proven end-to-end in Teams.**
  Foundry runs *OAuth Identity Passthrough*, does the OBO exchange, and calls your
  MCP with a **real, per-user Entra JWT**.
- **Boundary B — the MCP uses that identity to read data *as the user*.** Works
  when the backend accepts the Entra JWT — **Databricks/Genie does** ✅. (My trial
  backend, Starburst Galaxy, is SEP-only and can't, so I stubbed it with a service
  account. That's a *backend* limit, not an architecture gap — **your Genie path
  closes it natively**.)

### "True per-user consent" vs what this repo uses

| | True per-user consent | What this repo uses |
|---|---|---|
| Who approves the scope | **each user** clicks the AAD consent screen | granted **once for the org** (pre-authorization, or admin consent) |
| Needs an admin? | depends on tenant policy | **no** — pre-auth is an app-owner action |
| Per-user **identity** to the data | ✅ | ✅ (still a real per-user OBO JWT) |
| Per-user **approval decision** | ✅ | ❌ (approved up front, org-wide) |

**Bottom line:** the *identity* flowing to your data is genuinely per-user (real
OBO). I only skipped the per-user *approval prompt* — which is the enterprise norm
anyway (admin consent does the same). On your tenant, just click **Grant admin
consent** instead of pre-authorizing. Full detail:
[DESIGN_v2 §1–3](publish-agent/DESIGN_v2_shared-router-and-preauth.md).

---

## 🧭 How to migrate your architecture (high-level steps)

> Notation: **`na) nb)`** = the options/branches at step **`n`** — pick one.

1. **Deploy the shared platform once** — reuse your APIM + stand up **one shared Container App** and its infra (ACR, Container Apps env, storage, managed identity). → [SETUP §1–4](publish-agent/setup/SETUP_SHARED_PLATFORM.md).
2. **Create the two shared Entra apps** — the MCP **resource app** (exposes the scope) + the **OAuth client** — then grant consent:
   - **2a)** **Pre-authorize** the client on the resource app (no admin needed).
   - **2b)** *or* click **Grant admin consent** on the scope (if you have the **Cloud Application Administrator** role).
   → [`bootstrap_entra_apps.ps1`](publish-agent/setup/bootstrap_entra_apps.ps1).
3. **Point each agent's Foundry MCP tool** at that client + scope (**OAuth Identity Passthrough → Custom**). → [SETUP §8](publish-agent/setup/SETUP_SHARED_PLATFORM.md).
4. **Publish each agent** — this creates its **Entra app + Azure Bot + Teams channel + registry row** (+ a Teams `.zip`). **No new compute.** Pick how:
   - **4a)** **Streamlit UI** — click Publish. → [`streamlit_app/`](publish-agent/streamlit_app/)
   - **4b)** **Notebook** — run the cells. → [notebook](publish-agent-via-shared-container.ipynb)
   - **4c)** **Terraform** *(planned)* — IaC / CI.
5. **Install in Teams + test** — upload the `.zip`, message the agent → consent card → it answers **as the user**.
6. **Retire that agent's old Function App** once the shared route is verified.

> Deep-dive on the design first? → [`DESIGN_v2`](publish-agent/DESIGN_v2_shared-router-and-preauth.md).
> Don't have private Foundry yet? → [`INFRA_PRIVATE_FOUNDRY.md`](INFRA_PRIVATE_FOUNDRY.md).

---

## 🖼️ Diagrams worth your time ([`diagrams/`](diagrams/))

| Diagram | What it shows |
|---|---|
| [`private_foundry_to_teams_architecture`](diagrams/private_foundry_to_teams_architecture.excalidraw) | The whole picture: APIM + shared container + private Foundry. **Start here.** |
| [`traffic_flow_teams_to_foundry`](diagrams/traffic_flow_teams_to_foundry.excalidraw) | A single Teams message's path to the agent and back. |
| [`boundary_a_b_infographic`](diagrams/boundary_a_b_infographic.excalidraw) | **Boundary A vs B** + where consent/OBO happens (the auth story above). |
| [`streamlit_publisher_flow`](diagrams/streamlit_publisher_flow.excalidraw) | What "publish" actually does under the hood. |
| [`native_path_architecture`](diagrams/native_path_architecture.excalidraw) | The Function-App/native path — your current shape, for comparison. |

---

*Older per-bot design (one container per agent) is kept for reference in
[`publish-agent/DESIGN_v1_per-bot-container.md`](publish-agent/DESIGN_v1_per-bot-container.md).*
