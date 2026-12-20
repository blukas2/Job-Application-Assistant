"""preToolUse guard for the Job Application Assistant.

Reads a Copilot hook payload on stdin and prints a permission decision on stdout.

Policy: inside the Data root, only Job-Applications/<job>/outputs/** may be written.
Profile/ and every job's inputs/ are read-only. Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from urllib.parse import unquote, urlparse

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
CONFIG_PATH = os.path.join(REPO_ROOT, "config", "data-root.local.json")
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard.log")

WRITE_TOOLS = {
    "edit", "create", "apply_patch", "str_replace_editor", "write", "write_file",
    "create_file", "edit_file", "replace_string_in_file", "multi_replace_string_in_file",
    "insert_edit_into_file", "create_directory", "delete_file", "rename_file", "move_file",
}
SHELL_TOOLS = {"bash", "powershell", "shell", "run_in_terminal", "execute"}
READ_TOOLS = {
    "view", "grep", "rg", "glob", "web_fetch", "web_search", "ask_user", "update_todo", "task",
    "read_file", "list_dir", "file_search", "grep_search", "semantic_search", "fetch_webpage",
    "read_agent", "list_agents", "write_agent", "sql", "report_intent",
}
PATH_KEYS = {
    "path", "paths", "file", "files", "filepath", "file_path", "filename", "uri", "uris",
    "target", "destination", "dest", "old_path", "new_path", "oldpath", "newpath",
    "directory", "dirpath", "dir_path", "folder",
}
PATCH_HEADER = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$", re.MULTILINE)
PATCH_MOVE = re.compile(r"^\*\*\* Move to: (.+?)\s*$", re.MULTILINE)
IS_WINDOWS = os.name == "nt"


def load_config():
    cfg = {"root": None, "log": False, "repo_root": REPO_ROOT}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
        cfg["root"] = data.get("dataRoot") or None
        cfg["log"] = bool(data.get("log", False))
    except (OSError, ValueError):
        pass
    env_root = os.environ.get("JAA_DATA_DIR")
    if env_root:
        cfg["root"] = env_root
    if cfg["root"]:
        cfg["root"] = os.path.realpath(os.path.expanduser(cfg["root"]))
    return cfg


def _norm(value):
    return os.path.normcase(value)


def _clean_part(part):
    # Windows ignores trailing dots and spaces, so "Profile." is "Profile".
    return part.rstrip(" .") if IS_WINDOWS else part


def _parse_args(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return {"input": raw}
    return raw


def _strings_under(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings_under(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings_under(item)


def _walk_paths(value, found):
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in PATH_KEYS:
                found.extend(_strings_under(item))
            else:
                _walk_paths(item, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _walk_paths(item, found)


def extract_paths(args, root=None):
    """Collect target paths from explicit path keys and apply_patch headers.

    When root is given (unknown tools), any string starting with the Data root also counts.
    """
    found = []
    _walk_paths(args, found)
    for text in _strings_under(args):
        if "*** Begin Patch" in text or PATCH_HEADER.search(text):
            found.extend(PATCH_HEADER.findall(text))
            found.extend(PATCH_MOVE.findall(text))
    if root:
        root_n = _norm(root)
        for text in _strings_under(args):
            if _norm(text.strip().strip("\"'")).startswith(root_n):
                found.append(text)
    return [p for p in dict.fromkeys(found) if p and p.strip()]


def resolve(raw, cwd):
    text = raw.strip().strip("\"'")
    if "\x00" in text:
        raise ValueError("NUL in path")
    if text.lower().startswith("file:"):
        text = unquote(urlparse(text).path)
        if IS_WINDOWS and re.match(r"^/[A-Za-z]:", text):
            text = text[1:]
    text = os.path.expanduser(_strip_device_prefix(text))
    if not os.path.isabs(text):
        text = os.path.join(cwd, text)
    return _strip_device_prefix(os.path.realpath(text))


def _strip_device_prefix(text):
    # Windows \\?\C:\x and \\.\C:\x name the same file as C:\x.
    if IS_WINDOWS:
        if text[:8].upper() == "\\\\?\\UNC\\":
            return "\\\\" + text[8:]
        if text[:4] in ("\\\\?\\", "\\\\.\\"):
            return text[4:]
    return text


def _relative_parts(real, root):
    real_n, root_n = _norm(real), _norm(root)
    try:
        if os.path.commonpath([real_n, root_n]) != root_n:
            return None
    except ValueError:
        return None
    rel = os.path.relpath(real_n, root_n)
    return [p for p in rel.split(os.sep) if p and p != "."]


def classify(real, cfg, write_tool):
    """Return None if allowed, otherwise a denial reason."""
    root = cfg["root"]
    if root:
        parts = _relative_parts(real, root)
        if parts is None:
            return None
        if IS_WINDOWS and any(":" in p for p in parts):
            return "Alternate data streams are not allowed inside the Data folder."
        parts = [_clean_part(p) for p in parts]
        if len(parts) >= 3 and parts[0] == "job-applications" and parts[2] == "outputs":
            return None
        return (
            "The Data folder is read-only except for Job-Applications/<job>/outputs/. "
            "Profile/ and inputs/ must never be modified: " + real
        )
    if write_tool and _relative_parts(real, cfg["repo_root"]) is None:
        return (
            "Data root is not configured (config/data-root.local.json or JAA_DATA_DIR), "
            "so writes outside this repository are blocked: " + real
        )
    return None


def _deny(reason):
    return {"permissionDecision": "deny", "permissionDecisionReason": reason}


def decide(payload, cfg):
    name = str(payload.get("toolName") or payload.get("tool_name") or "").lower()
    args = _parse_args(payload.get("toolArgs", payload.get("tool_input")))
    cwd = payload.get("cwd") or os.getcwd()

    if name in READ_TOOLS:
        return {}

    if name in SHELL_TOOLS:
        text = " ".join(_strings_under(args)).lower().replace("/", "\\")
        root = cfg["root"]
        if "export_cv_pdf" in text:
            return {
                "permissionDecision": "ask",
                "permissionDecisionReason": "CV PDF export writes outputs/cv/cv-tailored.pdf; confirm you asked for it.",
            }
        if "job-applications" in text or (root and _norm(root).replace("/", "\\") in text):
            return {
                "permissionDecision": "ask",
                "permissionDecisionReason": "Shell command touches the Data folder; confirm it is read-only.",
            }
        return {}

    write_tool = name in WRITE_TOOLS
    paths = extract_paths(args, root=None if write_tool else cfg["root"])
    if not paths:
        if write_tool:
            return _deny("Cannot determine which file this write targets; blocked by data guard.")
        return {}
    for raw in paths:
        try:
            reason = classify(resolve(raw, cwd), cfg, write_tool)
        except (ValueError, OSError):
            reason = "Unparseable path '%s'; blocked by data guard." % raw
        if reason:
            return _deny(reason)
    return {}


def _log(cfg, payload, decision):
    if not cfg.get("log"):
        return
    try:
        def shorten(value):
            if isinstance(value, dict):
                return {k: shorten(v) for k, v in value.items()}
            if isinstance(value, list):
                return [shorten(v) for v in value[:10]]
            return value[:120] if isinstance(value, str) else value

        entry = {
            "t": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "tool": payload.get("toolName") or payload.get("tool_name"),
            "args": shorten(_parse_args(payload.get("toolArgs", payload.get("tool_input")))),
            "decision": decision.get("permissionDecision", "default"),
        }
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    except Exception:  # logging must never affect the decision
        pass


def main():
    cfg = {"root": None, "log": False, "repo_root": REPO_ROOT}
    payload = {}
    try:
        cfg = load_config()
        payload = json.loads(sys.stdin.read() or "{}")
        decision = decide(payload, cfg)
    except Exception as exc:  # fail closed with a readable reason
        decision = _deny("Data guard error: %s: %s" % (type(exc).__name__, exc))
    _log(cfg, payload, decision)
    sys.stdout.write(json.dumps(decision))
    return 0


if __name__ == "__main__":
    sys.exit(main())
