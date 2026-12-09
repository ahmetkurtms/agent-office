# Allure ↔ RETINA Sync Dashboard

A local web dashboard that compares the Allure results a pipeline run produced with the test runs
that actually appeared in RETINA after the Allure Importer upload (task 1350088).

It works for every pipeline that uses `devops/tasks/allureImporter/publish_allure_to_retina.yml`
(E2E, Unit, Regression, NFR, Solution Integration).

## Quick start

1. **Install Python 3.10+** once ([python.org](https://www.python.org/downloads/), tick *Add python.exe to PATH*). No packages are needed; only the standard library is used.
2. **Clone** this repository (or copy just this `retina_sync_dashboard` folder anywhere).
3. **Double-click `run.bat`**. A console window starts the local server and your browser opens the dashboard.
   - PowerShell: `.\run.ps1 [-Port 8765] [-PipelineFilter unit] [-NoBrowser]`
   - macOS/Linux: `./run.sh`
   - Manually, from the folder that *contains* `retina_sync_dashboard`: `python -m retina_sync_dashboard --open`
4. **Enter your own credentials** in the *Credentials* panel, click **Save**, then **Test**. Both dots should turn green.
5. Pick a pipeline (filter e.g. `e2e` or `unit`), choose how many runs, and click **Scan**.

Close the console window (or press Ctrl+C) to stop. If port 8765 is busy, a free port is chosen and printed.

## Credentials

Each user runs the app on their own machine with their own accounts.

| What | Where to get it | Needed for |
|---|---|---|
| Azure DevOps PAT | [User settings > Personal access tokens](https://dev.azure.com/diaitads/_usersSettings/tokens), organization `diaitads`. Scopes: **Build (Read)**, **Code (Read)**, **Test Management (Read)**. Short expiry is fine. | Pipeline runs, timelines, Allure artifacts, codebase (`nxa-test-automation` main) |
| RETINA username + password, *or* `CB_AUTH_TOKEN` | Your RETINA (Codebeamer) account; it must be able to read the test-run trackers | Reading RETINA test runs |
| `CF_Authorization` cookie *(only if asked)* | Log in to retina.roche.com in the browser, DevTools > Application > Cookies > `CF_Authorization` | When RETINA is behind Cloudflare Access |

How they are handled:

- Sent only from your browser to the local server on `127.0.0.1`, and from there only to Azure DevOps / RETINA.
- Kept **in memory only**: never written to disk, the cache, logs or git. Restarting the app forgets them; **Clear** forgets them immediately.
- The server listens only on `127.0.0.1` and rejects requests that are not addressed to localhost.

Optional: instead of typing them, set environment variables before starting (useful for scripting):

| Variable | Default |
|---|---|
| `AZDO_PAT` | - |
| `RETINA_USERNAME` / `RETINA_PASSWORD` or `CB_AUTH_TOKEN` | - |
| `RETINA_CF_ACCESS_TOKEN` | - |
| `AZDO_ORG_URL` / `AZDO_PROJECT` | `https://dev.azure.com/diaitads` / `Nexus-Automation` |
| `RETINA_API_BASE` / `RETINA_WEB_BASE` | `https://retina.roche.com/cb/api/v3` / `https://retina.roche.com/cb` |
| `RETINA_CA_BUNDLE` | system certificate store |
| `CODEBASE_REPO` / `CODEBASE_BRANCH` / `CODEBASE_PATH` | `nxa-test-automation` / `main` / `/test/E2E` |
| `DASHBOARD_PIPELINE_FILTER` / `DASHBOARD_PORT` / `DASHBOARD_CACHE_DIR` | `e2e` / `8765` / `%LOCALAPPDATA%\RetinaSyncDashboard\cache` |

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Python 3.10 or newer was not found` | Install Python and tick *Add to PATH*, or install the `py` launcher. |
| *Azure DevOps rejected the PAT (401)* / *returned a sign-in page* | PAT is wrong or expired: create a new one. |
| *PAT lacks permission (403)* | Add the missing scope (Build, Code, Test Management - all Read). |
| *RETINA rejected the credentials* | Wrong user/password/token, or no read access to the tracker. |
| *RETINA is behind Cloudflare Access* | Paste a fresh `CF_Authorization` cookie value. |
| SSL / certificate errors | Set `RETINA_CA_BUNDLE` to the corporate CA bundle (`.pem`). |
| Old numbers after a code update | Tick **ignore cache** when scanning, or delete the cache folder. |

## Development

```powershell
cd devops\tools
python -m unittest discover -s retina_sync_dashboard/tests -t .
```

The package has no imports from the rest of this repository. `allure_identity.py` is a copy of
`logical_key` from `devops/scripts/merge_allure_results.py`; `tests/test_allure_identity.py` fails if they diverge
(and is skipped when the folder is used outside this repository).

## How a run is analyzed

For each category in the run's `Import_Allure_Retina` stage:

1. **Timeline** – finds the `Upload <category> to RETINA API` and `Formal Cleanup <category>` steps.
   A run is **Formal** when the cleanup step actually ran (or the upload command line has `--formality "Formal"`).
2. **Pipeline side** – downloads the `Allure_<category>` artifact and counts `*-result.json` files.
   Results with the same `fullName` + parameters are collapsed to the latest attempt (same rule as
   `merge_allure_results.py`).
   **Expected** = unique tests (Regular) or unique *passed* tests (Formal, because Formal cleanup removes the rest).
3. **RETINA side** – reads `rootTestRunItemId` from the upload log, then walks
   `GET /items/{id}/children` and counts the leaf test runs and their `Result` field.
4. **Verdict**

| Verdict | Meaning |
|---|---|
| `MATCH` | Totals (and status distribution, when readable) are equal |
| `MISMATCH` | Count or status distribution differs – see Δ and the missing / extra lists |
| `NOT_UPLOADED` | Artifact exists but the upload step was skipped |
| `UPLOAD_FAILED` | Upload step failed |
| `NO_ROOT_ID` | Upload succeeded but no `rootTestRunItemId` in the log |
| `RETINA_ERROR` | RETINA could not be read (credentials, network, permissions) |
| `SKIPPED_NO_PASSED` | Formal run with no passed tests – intentionally not synced |
| `NO_ARTIFACT` | Category produced no artifact in this run |

Completed analyses are cached per user in `%LOCALAPPDATA%\RetinaSyncDashboard\cache` (override with `DASHBOARD_CACHE_DIR`). Delete that folder to start clean. Use **Refresh** on a run to re-analyze it.

## Known assumptions to verify on the first real run

- The RETINA test-run hierarchy under the root (leaf items = one per Allure test). Check the counts on a
  known run before trusting the verdicts.
- The RETINA result field name (`Result`). If the RETINA status bar is gray (`unknown`),
  check the **Raw result values** in the detail view and extend `RESULT_FIELD_NAMES` / `RETINA_TO_ALLURE`.
- Missing / extra lists match on the last segment of the test name, so they are a best-effort hint.
