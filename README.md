# UltraCU

The team's tools in one place. Each tool has its own tab; the Home tab shows how each one is doing and holds the
connections (Navify, Azure DevOps, Retina, the AI models) that the tools use, entered once. A tool's tab opens only
once its connections work.

| Tab | What it is | Folder |
|---|---|---|
| Home | Tool summaries and the connections screen | `home/` |
| VM Dashboard | Health of the VMs and Kubernetes clusters | `vm-dashboard/` ([its README](vm-dashboard/README.md)) |
| Test Case Sync | Allure results of the pipelines vs. the test runs in Retina, and the codebase | `test-case-sync/` ([its README](test-case-sync/README.md)) |
| Agent Office | 3D office of the Dev and Test team agents | `office/` |

One server runs everything: the VM Dashboard backend (Python) serves the Home page at `/`, the dashboard at `/vm/`,
Test Case Sync at `/sync/` (it runs inside the same process) and the Agent Office at `/office/`. The tools are opened
in their tabs: `/vm/` or `/sync/` opened on their own move into their tab, at the same page (a VM Dashboard page
`/vm/#/vm/<cluster>/<node>` becomes `/#vm/vm/<cluster>/<node>`, which a reload or a bookmark keeps).

## Look

Every tab uses one design language: the colours, type, radii and shadows in `ui/tokens.css`. Home, Test Case Sync and
the Agent Office link it (`/ui/tokens.css`, served by the backend); the VM Dashboard bundles it at build time. Change a
colour there, never in a tool's own stylesheet. The rules (what each colour means, status words and icons) are in the
UltraCU design system.

## Run

Windows: double-click `start.bat` (demo data: `start-demo.bat`). macOS/Linux: `./start.command` (demo:
`./start-demo.command`). The first run sets up Python and builds the dashboard UI; it needs Python 3.10+ and
Node.js 18+. Then open http://127.0.0.1:8000.

Options are passed on to the server, for example `start.bat --port 8080`.

## Connections

Every connection is entered in one place, the **Settings** tab (the gear on the right of the tab bar: appearance, tool
accounts and AI models); the tools never ask for them themselves. Its **Appearance** (follow the system, light or
dark) applies to every tab at once; the Agent Office keeps its own light look. They are saved on this computer only, in `vm-dashboard/data/` (git
ignores it), in plain text readable by your Windows account.

The first time, Home opens a **step-by-step guide**: Navify, then Azure DevOps, then Retina, then (optional) GitHub
Copilot. Each step says what the connection is for and where to get it, next to the form that saves it. Once the guide
is closed it no longer opens by itself: a **Continue setup** banner shows on Home while something the tools need is
missing, and **Open the step-by-step guide** under Settings opens it again. A locked tab's **Open the setup guide** opens
it at the step that tool needs.

| Connection | What is asked | Used by | Saved in |
|---|---|---|---|
| Navify | Control Plane API token | VM Dashboard (needed to open it) | `navify-token` |
| Azure DevOps | Organization URL, project, personal access token (Build, Code, Test Management: Read) | Test Case Sync (needed) | `credentials.json` |
| Retina | API address, user name + password (or `CB_AUTH_TOKEN`); for Cloudflare Access, **Sign in with Cloudflare** (or a pasted `CF_Authorization` cookie) | Test Case Sync (needed) | `credentials.json` |
| GitHub Copilot | **Sign in with GitHub** (GitHub CLI), or a fine-grained token with the *Copilot Requests* permission | Agent Office: Claude, Gemini and GPT models | GitHub CLI's own store, or `credentials.json` |
| Anthropic / Google / OpenAI | API keys (fallback when Copilot cannot be used) | Agent Office | `credentials.json` |

Addresses default to the team's own (`dev.azure.com/diaitads`, `Nexus-Automation`, `retina.roche.com`). The codebase
is not set here: Test Case Sync uses its own (`nxa-test-automation@main/test/E2E`). Saving a token or password tries it once with the service: a refused one keeps
the tool's tab locked and says why; a service that cannot be reached (VPN off) does not. A saved secret is never sent
back to the browser. With demo data (`start-demo.bat`) the VM Dashboard opens without Navify.

Retina sits behind Cloudflare Access. **Sign in with Cloudflare** on the Retina card uses Cloudflare's `cloudflared`
(install it once: `winget install --id Cloudflare.cloudflared`): it opens the browser to sign in, keeps the token in
its own store (`~/.cloudflared`), and the app asks it for the token whenever Retina needs one, so nothing is pasted.
When that sign-in expires, the Test Case Sync tab locks and the Retina card offers to sign in again.

The Agent Office's agents reach Claude, Gemini and GPT models through each user's GitHub Copilot licence (GitHub's
Copilot SDK; GitHub Models, the general model API, was retired in July 2026). **Sign in with GitHub** on the Home page
uses the GitHub CLI (install once: `winget install --id GitHub.cli`): it shows a one-time code to type at
github.com/login/device and keeps the token in its own store. The Anthropic, Google and OpenAI API keys are the
fallback. Each is tried once when saved. The agent runner reads them in the backend (`vm-dashboard/backend/app/ai_access.py`:
`copilot_token()`, `api_key()`); `GET /api/ai/providers` says which are connected, never a key.

## Agent Office

The office runs on demo data until its backend exists. It can also be opened on its own, from the repository root (so
it finds the shared `ui/tokens.css`): `python -m http.server 8000`, then http://127.0.0.1:8000/office/?demo=1. The endpoints it expects are listed at the top of
`office/index.html`:

| Endpoint | Purpose |
|---|---|
| `GET /api/agents` | Agent and room list |
| `GET /api/tokens` | Tokens used today per agent |
| `POST /api/ceo` | Send a request to the CEO agent |
| `GET /api/events` | Live events (Server-Sent Events) |

## License

See [LICENSE](LICENSE).
