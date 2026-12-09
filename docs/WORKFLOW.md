# Agent Office: workflow map

This file describes the multi-agent workflow that the Agent Office UI shows. The real agents come later. For now this map
decides how the office is laid out and what each desk does.

The workflow covers **6 areas**. Each area has **two lanes**: the **Dev** team and the **Test** team.

|                        | Dev                                              | Test                                                          |
|------------------------|--------------------------------------------------|---------------------------------------------------------------|
| **Retina**             | Suggest fixes for opened bugs                    | Explain "Ready to test" fixes · Retina ↔ Azure DevOps sync check |
| **Azure DevOps**       | Suggest fixes for opened bugs (→ Codebase MR)    | Ready-to-test fixes · pipeline failure fixes · old branch/pipeline cleanup · commit pre-check |
| **Codebase**           | Fix recommendation merge request · library vulnerability check | Library vulnerability check · commit pre-check |
| **Dashboard**          | Grafana: Dev VM health                           | Grafana: Test VM health · VM health check                     |
| **New Feature**        | Development recommendations from the feature file | New test case recommendations from the feature file          |
| **Code Coverage**      | Reads the feature file and Retina (PRQ, USP)     | Coverage % · gaps · test cases that raise coverage            |

Sources outside the office: **Retina**, **Azure DevOps**, the **codebase**, **Grafana** (plus the sync tool), and **Google Drive**
(feature files).

---

## Systems

| System | Who uses it | What it holds |
|---|---|---|
| **Retina** | The customer | Opened bugs, "Ready to test" entries, published pipeline reports, a copy of the internal backlog, PRQs and USPs |
| **Azure DevOps** | Internal team | Pipelines, backlog, branches. Finished pipeline reports are published from here to Retina |
| **Codebase** | Dev and Test | Product code and test code, with their libraries and frameworks |
| **Grafana + sync tool** | Dev and Test | VM health for both teams; the sync tool shows mismatches between codebase, Azure DevOps and Retina test cases |
| **Google Drive** | Dev and Test | Feature files (Word documents) for new features |

**Why the sync matters:** some tests that ran can be seen in Azure DevOps but do not show up in Retina, so the customer
does not see them. The internal backlog is also copied to Retina so the customer can follow the development and test work.

---

## Areas

### 1. Retina
- **Dev:** read the **opened bugs** and suggest a fix for each.
  - *Now:* report the suggested fix.
  - *Later:* make the fix in the local codebase and explain what it changed.
- **Test:** read the **"Ready to test"** bugs and explain the fix.
  - *Later:* test the bug against the codebase.
- **Test, most important:** the **Retina ↔ Azure DevOps sync check**. Find test runs and backlog items that are in Azure
  DevOps but missing or different in Retina.

### 2. Azure DevOps
- **Dev:** suggest fixes for opened bugs. The suggestion goes on to the **Codebase** area as a fix merge request (the arrow
  in the diagram).
- **Test:**
  - Ready-to-test bug fixes.
  - **Pipeline failure fixes:** find failed pipelines, read why they failed, suggest (later: apply) a fix.
  - **Old branch and pipeline management:** find old branches and pipelines that should be deleted or maintained.
  - **Commit pre-check.**

### 3. Codebase
- **Dev and Test:** list the libraries and frameworks in use and check them for known vulnerabilities on public sources
  (CVE databases and similar). Report what was found.
- **Dev:** turn fixes into a **recommendation merge request** (vulnerability fixes and bug fixes from areas 1 and 2).
- **Test:** **commit pre-check** (see [Commit pre-check](#commit-pre-check)).

### 4. Dashboard
- **Dev and Test:** Grafana views of **VM health**, one dashboard for Dev VMs and one for Test VMs. An existing tool is used
  for this.
- **Test:** VM health check.
- The **sync tool** shows mismatches between codebase, Azure DevOps and Retina test cases.

### 5. New Feature Implementation
A new feature starts as a **feature file** (Word document) on **Google Drive**.
- **Dev:** read the feature file, especially the requirements, and give **development recommendations**.
- **Test:** read the same file and recommend **new test cases**.

### 6. Code Coverage
Most important for the Test team.
- **Inputs:** feature files (Google Drive), **PRQs (product requirements) and USPs on Retina**, and the codebase.
- **Test:**
  - give a **test coverage percentage**;
  - find **gaps** in coverage;
  - recommend test cases that raise coverage;
  - check the Dev codebase, then implement the matching tests.
- **Dev:** reads the feature file and Retina PRQs and USPs (see open questions).

---

## Handoffs between areas

| From | To | What moves |
|---|---|---|
| Retina / Azure DevOps (Dev) | Codebase (Dev) | Suggested bug fix → fix merge request |
| Codebase (Dev) | Retina / Azure DevOps (Test) | Fix ready → "Ready to test" explanation |
| Azure DevOps (pipelines) | Retina | Finished pipeline reports (published by the pipeline itself, not by an agent) |
| Google Drive (feature file) | New Feature, Code Coverage | Requirements |
| Sync tool / Dashboard | Retina (Test) | Mismatch list for the sync check |

In the UI these handoffs can be shown as the envelopes that already fly between desks.

---

## Now and later

| Step | Now | Later |
|---|---|---|
| Opened bugs | Report a suggested fix | Make the fix locally and explain it |
| Ready to test | Explain the fix | Test it on the codebase |
| Failed pipelines | Report cause and suggested fix | Apply the fix |
| Old branches/pipelines | List what should be deleted | Delete after approval |
| Vulnerabilities | Report | Open a recommendation merge request |

**Office rules ([CLAUDE.md](../CLAUDE.md)):** publishing, sending mail and spending money belong to the user. Agents write
to `output/<agent>/`. Any step that changes an outside system (deleting branches, fixing pipelines, writing to Retina,
opening a merge request) needs the user's approval or an explicit permission for that agent.

---

## Commit pre-check

A script that runs on `git commit` or `git push` (a git hook). It checks either the whole codebase or only the changed
files for test-code mistakes that have caused problems before:

- **Malformed scenario outlines:** a `Scenario Outline` that is not written correctly (for example, missing or broken
  `Examples`).
- **Duplicate test IDs:** a unique test ID that is already used somewhere else.

If it finds an issue, it reports it (and blocks the commit or push; see open questions). It shows up in **Codebase (Test)**
and **Azure DevOps (Test)**, and both are the same script.

---

## UI decisions

| Topic | Decision |
|---|---|
| **Office layout** | One office: the CEO in the middle, the **Dev team**'s six rooms (one per area) along one long side and the **Test team**'s six along the other. Each side is in its team's colour (Dev blue, Test green), with the team's name written once, faintly, along its long edge. |
| **Triggers** | Mixed. Some work starts from the CEO, some agents run on a schedule. The UI should show each agent's trigger. |
| **Talking to agents** | The message box talks to the **CEO** by default; the picker on its left can pick one agent instead (grouped by team), to ask it something directly, for example the Branch Keeper which branches can go. Work is still handed out by the CEO. |
| **Waiting for you** | Merging, deleting and publishing stay with the user. What an agent prepares for that (a merge request draft, a branch cleanup list, test runs to publish to Retina, a pipeline fix) shows as **N waiting for you** in the office's top bar; the list opens on click and each item is marked **Done** once handled. |
| **Diagram highlights** | Mean nothing. All items are equal. |
| **Room names** | The Code Coverage area is called **Test Coverage** on the Test team's side. |
| **Other tools** | The UltraCU Home has a tab per tool: **VM Dashboard**, **Test Case Sync** (placeholder until the tool is added) and **Agent Office**. The office only shows the agents; VM health lives in the VM Dashboard tab. |
| **Access** | Retina and Azure DevOps both have APIs. The **Connections** section on the Home page collects the API keys and credentials. |

**Credentials on the setup page:** keys are sent to the backend and stored there (outside the repo, not in
`localStorage`). The page shows only whether each key is set, never its value. Keys are never put in agent prompts,
logs or `output/` (see the secrets rule in [CLAUDE.md](../CLAUDE.md)).

---

## Open questions

1. **Code Coverage, Dev lane:** what does the Dev team get out of this area? (Not decided yet.)
2. **USP:** what it stands for is unknown. PRQ = product requirements.
3. **Test Case Sync:** where does the tool live, and is it added like the VM Dashboard (its own folder, shown in a
   frame under its Home tab)?
4. **Commit pre-check:** should it block the commit/push when it finds an issue, or only warn? Does it run on commit,
   on push, or both?
