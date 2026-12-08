# UltraCU

The team's tools in one place. Each tool has its own tab; the Home tab shows how each one is doing and holds the
connections (Navify, Azure DevOps, Retina, the codebase) that the tools use, entered once.

| Tab | What it is | Folder |
|---|---|---|
| Home | Tool summaries and the connections screen | `home/` |
| VM Dashboard | Health of the VMs and Kubernetes clusters | `vm-dashboard/` ([its README](vm-dashboard/README.md)) |
| Agent Office | 3D office of the Dev and Test team agents | `office/` |

One server runs everything: the VM Dashboard backend (Python) serves the Home page at `/`, the dashboard at `/vm/`
and the Agent Office at `/office/`.

## Run

Windows: double-click `start.bat` (demo data: `start-demo.bat`). macOS/Linux: `./start.command` (demo:
`./start-demo.command`). The first run sets up Python and builds the dashboard UI; it needs Python 3.10+ and
Node.js 18+. Then open http://127.0.0.1:8000.

Options are passed on to the server, for example `start.bat --port 8080`.

## Connections

The Home tab asks for each tool's address, user name and token in one place. They are saved on this computer only,
in `vm-dashboard/data/` (git ignores it): the Navify token in `navify-token` (used by the VM Dashboard), the others
in `credentials.json` (for the Azure DevOps, Retina and codebase tools to come). A saved token is never sent back to
the browser.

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
