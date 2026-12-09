# Test Case Sync

The Allure ↔ RETINA sync dashboard: for each pipeline run it compares the Allure results with the test runs that
appeared in RETINA after the upload, and with the test cases in the codebase. What it checks and how is in
[retina_sync_dashboard/README.md](retina_sync_dashboard/README.md).

## In UltraCU

UltraCU's server (`vm-dashboard/backend`, see `app/sync_tool.py`) runs this package in its own process and serves it
at `/sync/`, the **Test Case Sync** tab. It runs in *managed* mode there:

- the Azure DevOps, Retina and codebase connections come from the Home page (`vm-dashboard/data/credentials.json`);
  the dashboard's own Credentials panel is hidden and its `/api/credentials` refuses changes;
- the tab stays locked until Azure DevOps and Retina are saved on Home and were not refused when tried.
- the Cloudflare Access token for Retina comes from a pasted cookie or, after **Sign in with Cloudflare** on Home,
  from `cloudflared` (`vm-dashboard/backend/app/cfaccess.py`), renewed before each request when it changed.

Nothing to install: the package uses only Python's standard library.

## On its own

It still runs without UltraCU, asking for credentials itself and keeping them in memory only:
double-click `retina_sync_dashboard/run.bat` (it serves http://127.0.0.1:8765).

## Tests

```powershell
cd test-case-sync
python -m unittest discover -s retina_sync_dashboard/tests -t .
```

The UltraCU side is tested in `vm-dashboard/backend/tests/test_sync_tool.py`.

## Changes from the delivered package

- `server.py`: requests go through `dispatch()` (used by its own http.server and by UltraCU); `Settings(managed=True)`
  and `SyncService.set_connections()` for a host app; `/api/config` also says `managed` and the codebase.
- `clients.py`: `verify()` takes a timeout and a number of tries (UltraCU checks once, in 20 s, when Save is pressed).
- `static/index.html`: API calls are relative (`api/...`) so it works under `/sync/`; in managed mode, credential
  problems link to the Home page.
- `tests/test_server.py`: the above.
