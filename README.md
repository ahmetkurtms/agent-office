# UltraCU

The team's tools in one place. Each tool has its own tab; the Home tab shows how each one is doing and holds the
connections (Navify, Azure DevOps, Retina, the codebase) that the tools use, entered once. A tool's tab opens only
once its connections work.

| Tab | What it is | Folder |
|---|---|---|
| Home | Tool summaries and the connections screen | `home/` |
| VM Dashboard | Health of the VMs and Kubernetes clusters | `vm-dashboard/` ([its README](vm-dashboard/README.md)) |
| Test Case Sync | Allure results of the pipelines vs. the test runs in Retina, and the codebase | `test-case-sync/` ([its README](test-case-sync/README.md)) |
| Agent Office | 3D office of the Dev and Test team agents | `office/` |

One server runs everything: the VM Dashboard backend (Python) serves the Home page at `/`, the dashboard at `/vm/`,
Test Case Sync at `/sync/` (it runs inside the same process) and the Agent Office at `/office/`.

## Run

Windows: double-click `start.bat` (demo data: `start-demo.bat`). macOS/Linux: `./start.command` (demo:
`./start-demo.command`). The first run sets up Python and builds the dashboard UI; it needs Python 3.10+ and
Node.js 18+. Then open http://127.0.0.1:8000.

Options are passed on to the server, for example `start.bat --port 8080`.

## Connections

The Home tab asks for every connection in one place; the tools never ask for them themselves. They are saved on this
computer only, in `vm-dashboard/data/` (git ignores it), in plain text readable by your Windows account:

| Connection | What is asked | Used by | Saved in |
|---|---|---|---|
| Navify | Control Plane API token | VM Dashboard (needed to open it) | `navify-token` |
| Azure DevOps | Organization URL, project, personal access token (Build, Code, Test Management: Read) | Test Case Sync (needed) | `credentials.json` |
| Retina | API address, user name + password (or `CB_AUTH_TOKEN`), optional `CF_Authorization` cookie | Test Case Sync (needed) | `credentials.json` |
| Codebase | Repository, branch, test folder (read through Azure DevOps) | Test Case Sync | `credentials.json` |

Addresses default to the team's own (`dev.azure.com/diaitads`, `Nexus-Automation`, `retina.roche.com`,
`nxa-test-automation@main/test/E2E`). Saving a token or password tries it once with the service: a refused one keeps
the tool's tab locked and says why; a service that cannot be reached (VPN off) does not. A saved secret is never sent
back to the browser. With demo data (`start-demo.bat`) the VM Dashboard opens without Navify.

## Agent Office

The office runs on demo data until its backend exists. It can also be opened on its own: `cd office`,
`python -m http.server 8000`, then http://127.0.0.1:8000/?demo=1. The endpoints it expects are listed at the top of
`office/index.html`:

| Endpoint | Purpose |
|---|---|
| `GET /api/agents` | Agent and room list |
| `GET /api/tokens` | Tokens used today per agent |
| `POST /api/ceo` | Send a request to the CEO agent |
| `GET /api/events` | Live events (Server-Sent Events) |

## License

See [LICENSE](LICENSE).
