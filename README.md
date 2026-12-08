# Agent Office

A 3D office view for multi-agent workflows. Each agent sits at a desk, wakes up when it gets work and goes back to sleep
when it is done. Messages between agents show up in the side feed and as envelopes flying between desks.

## Run the demo

```bash
cd frontend
python -m http.server 8000
```

Open http://127.0.0.1:8000/?demo=1. Demo mode uses sample agents and needs no backend.

## Backend API

The frontend expects these endpoints (details at the top of `frontend/index.html`):

| Endpoint | Purpose |
|---|---|
| `GET /api/agents` | Agent and room list |
| `GET /api/tokens` | Tokens used today per agent |
| `POST /api/ceo` | Send a request to the CEO agent |
| `GET /api/events` | Live events (Server-Sent Events) |

## License

See [LICENSE](LICENSE).
