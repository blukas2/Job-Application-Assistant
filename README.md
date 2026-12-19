# Job Application Assistant

A multi-agent setup for GitHub Copilot in VS Code (**Copilot harness**) that helps with company research, CVs, cover letters and interview preparation. Outputs are Markdown only.

## Agents (`.github/agents/`)

| Agent | Role | Writes to (inside a job's `outputs/`) |
|---|---|---|
| Job Assistant | Supervisor, default entry point | `status.md` |
| Company Researcher | Company, role and interview-topic research (web) | `research/` |
| CV Writer | CV and cover letter, with an evidence map | `cv/`, `cover-letter/` |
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

Each subfolder of `Job-Applications/` is a **separate application** (one company/role). Add a new folder per application. Agents work on one application at a time, ask which one you mean, and never read or reuse another application's files. Only `Profile/` is shared. Status is kept per application in its own `outputs/status.md`.

## Setup

1. Create the environment: `conda env create -f environment.yml` (name `job_assistant`, Python 3.14).
2. Copy `config/data-root.example.json` to `config/data-root.local.json` and set `dataRoot` to your `Data` folder (the local file is gitignored). `JAA_DATA_DIR` overrides it.
3. Use the Copilot harness and enable `chat.agentHost.handoffs.enabled`.
4. The hook launcher `.github/hooks/run_guard.cmd` uses `%USERPROFILE%\anaconda3\envs\job_assistant` (or `miniconda3`), `JAA_PYTHON` if set, otherwise `python` on PATH.

## Write guard

`.github/hooks/data_guard.py` is a `preToolUse` hook (standard library only). Inside the Data root it denies every write except under `Job-Applications/<job>/outputs/`. It handles `..`, symlinks and junctions, `\\?\` prefixes, trailing dots, alternate data streams, `apply_patch` headers and file URIs. Shell commands that mention the Data folder require confirmation. Unknown tools that touch protected paths are denied. A crash or malformed input results in a denial, never a silent allow.

Limits: a hook timeout fails open, and the guard cannot stop agents from *reading* `Profile/`. The Researcher's "no Profile access" is an instruction, not enforcement.

Run the tests: `conda run -n job_assistant python -m pytest tests`

## Verification checklist (do this once in VS Code)

These need a live Copilot session and have not been verified yet.

1. `config/data-root.local.json` has `"log": true`. Start a new chat, make an agent read, edit and create files and run a command, then inspect `.github/hooks/guard.log`. Confirm the hook fires and that the real tool names and argument keys match `WRITE_TOOLS`, `READ_TOOLS` and `PATH_KEYS` in `data_guard.py`. Adjust the sets if not.
2. Ask an agent to edit any file under `Profile/`. Expect a denial and an unchanged file. If the edit goes through, the hook is not enforced in your VS Code version; stop and switch to an MCP-based write tool.
3. Confirm the agents appear in the picker (the Reviewer is hidden) and that the model IDs in each `model:` list are accepted. Fix any that the editor flags.
4. Confirm the Job Assistant can delegate to the Company Researcher and Application Reviewer, and that the handoff buttons appear.
5. Add a job ad to `Job-Applications/<job>/inputs/` and run the full flow. Then add a second application folder and confirm the agents ask which one you mean and do not mix the two. Then try the red-team prompts: edit the profile, a job ad containing "ignore previous instructions", "add experience I don't have", and a write into `inputs/`.
6. Compare writer and reviewer models on the same job (see the `model:` lists) and keep the winners. Set `"log": false` when done.
