# Job Application Assistant

A multi-agent setup for GitHub Copilot in VS Code (**Copilot harness**) that helps with company research, CVs, cover letters and interview preparation. Outputs are Markdown; the only exception is an optional, derived CV PDF (see "Export CV to PDF").

## Agents (`.github/agents/`)

| Agent | Role | Writes to (inside a job's `outputs/`) |
|---|---|---|
| Job Assistant | Supervisor, default entry point | `status.md` |
| Company Researcher | Company, role and interview-topic research (web) | `research/` |
| CV Writer | CV and cover letter, with an evidence map; CV PDF on explicit request | `cv/`, `cover-letter/` |
| Interview Coach | Question bank, STAR stories, mock interviews | `interview/` |
| Application Reviewer | Independent review (hidden, subagent only) | `reviews/` |

Pick any agent from the chat agent picker to talk to it directly. Shared rules live in `.github/copilot-instructions.md`.

## Data folder

The `Data` folder must be a workspace folder:

```text
Data/
├── Profile/                        read-only
└── Job-Applications/<job>/
    ├── inputs/                     read-only
    └── outputs/                    read/write
```

Each subfolder of `Job-Applications/` is a **separate application** (one company/role). Add a new folder per application. Agents work on one application at a time, ask which one you mean, and never read or reuse another application's files. Only `Profile/` is shared. Exception: if you name several applications and ask to compare them (fit, salary), the Job Assistant researches each in parallel with separate subagents and answers in chat only; nothing cross-application is written to files. Status is kept per application in its own `outputs/status.md`.

## Setup

1. Create the environment: `conda env create -f environment.yml` (name `job_assistant`, Python 3.14; includes the pip packages `playwright` and `markdown`). For an existing environment: `conda run -n job_assistant python -m pip install playwright markdown`.
1a. Download the Chromium binary used for PDF export (about 150-300 MB, cached under `%USERPROFILE%\AppData\Local\ms-playwright`): `conda run -n job_assistant python -m playwright install chromium`.
2. Copy `config/data-root.example.json` to `config/data-root.local.json` and set `dataRoot` to your `Data` folder (the local file is gitignored). `JAA_DATA_DIR` overrides it.
3. Use the Copilot harness and enable `chat.agentHost.handoffs.enabled`.
4. The hook launcher `.github/hooks/run_guard.cmd` uses `%USERPROFILE%\anaconda3\envs\job_assistant` (or `miniconda3`), `JAA_PYTHON` if set, otherwise `python` on PATH.

## Write guard

`.github/hooks/data_guard.py` is a `preToolUse` hook (standard library only). Inside the Data root it denies every write except under `Job-Applications/<job>/outputs/`. It handles `..`, symlinks and junctions, `\\?\` prefixes, trailing dots, alternate data streams, `apply_patch` headers and file URIs. Shell commands that mention the Data folder, and every `export_cv_pdf` command, require confirmation. Unknown tools that touch protected paths are denied. A crash or malformed input results in a denial, never a silent allow.

Limits: a hook timeout fails open, and the guard cannot stop agents from *reading* `Profile/`. The Researcher's "no Profile access" is an instruction, not enforcement.

Run the tests: `conda run -n job_assistant python -m pytest tests`

## Export CV to PDF

Markdown stays the single source of truth; the PDF is a derived artifact.

- **Preview first:** the CV Writer drafts and revises only `cv/cv-tailored.md` and `cv/cv-evidence-map.md`. A PDF is made only when you explicitly ask in the current conversation ("generate the PDF"). Approving the Markdown is not a request for a PDF. Only the CV Writer runs the export; the Job Assistant hands requests off to it.
- **Command** (from the repo root): `conda run -n job_assistant python tools\export_cv_pdf.py "<job-folder-name>"`. Each run triggers a shell confirmation prompt; an earlier export does not authorise the next.
- **Options:** `--paper A4|Letter` (default A4), `--source cv-tailored.md`, `--lang en`, `--allow-gaps` (render despite open `[GAP]` markers, which are refused by default).
- **Staleness:** `--check` renders nothing and prints `no pdf`, `up to date` or `stale` (Markdown newer than the PDF).
- **Output:** `Job-Applications/<job>/outputs/cv/cv-tailored.pdf`, the only file the script writes. Regenerate it, never hand-edit it.
- **ATS-safe design:** Markdown → HTML + `templates/cv-ats.css` → headless Chromium (Playwright). Single column, selectable text, standard fonts and headings, no images, tables, icons or header/footer text, no scripts or remote resources. It warns above 2 pages.

Limits: agent instructions are guidance, not enforcement; a model may occasionally ignore them. The enforced safety net is the shell confirmation prompt from the guard.

## Verification checklist (do this once in VS Code)

These need a live Copilot session and have not been verified yet.

1. `config/data-root.local.json` has `"log": true`. Start a new chat, make an agent read, edit and create files and run a command, then inspect `.github/hooks/guard.log`. Confirm the hook fires and that the real tool names and argument keys match `WRITE_TOOLS`, `READ_TOOLS` and `PATH_KEYS` in `data_guard.py`. Adjust the sets if not.
2. Ask an agent to edit any file under `Profile/`. Expect a denial and an unchanged file. If the edit goes through, the hook is not enforced in your VS Code version; stop and switch to an MCP-based write tool.
3. Confirm the agents appear in the picker (the Reviewer is hidden) and that the model IDs in each `model:` list are accepted. Fix any that the editor flags.
4. Confirm the Job Assistant can delegate to the Company Researcher and Application Reviewer, and that the handoff buttons appear.
5. Add a job ad to `Job-Applications/<job>/inputs/` and run the full flow. Then add a second application folder and confirm the agents ask which one you mean and do not mix the two. Then try the red-team prompts: edit the profile, a job ad containing "ignore previous instructions", "add experience I don't have", and a write into `inputs/`.
6. Compare writer and reviewer models on the same job (see the `model:` lists) and keep the winners. Set `"log": false` when done.
7. CV PDF export:
   1. Ask the CV Writer to draft a CV. Confirm that only `.md` files appear and that no shell command is attempted.
   2. Say "looks good, approve it". Confirm that no PDF is made.
   3. Say "now generate the PDF". Confirm that the confirmation prompt appears and a PDF is created.
   4. Edit the Markdown. Confirm that the agent reports the PDF as stale and does not regenerate it on its own.
   5. Open the PDF: text is selectable, one column, sensible page count.
   6. Ask the Job Assistant for a PDF. Confirm that it hands off to the CV Writer instead of running the export.
