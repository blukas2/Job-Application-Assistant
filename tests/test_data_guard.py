import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parents[1] / ".github" / "hooks" / "data_guard.py"
spec = importlib.util.spec_from_file_location("data_guard", GUARD)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


@pytest.fixture
def data(tmp_path):
    root = tmp_path / "Data"
    for sub in ("Profile", "Job-Applications/Acme/inputs", "Job-Applications/Acme/outputs/cv"):
        (root / sub).mkdir(parents=True)
    (root / "Profile" / "job-history.md").write_text("x")
    return root


def cfg_for(root):
    return {"root": os.path.realpath(str(root)), "log": False, "repo_root": str(GUARD.parents[2])}


def call(tool, args, root, cwd=None):
    payload = {"toolName": tool, "toolArgs": args, "cwd": str(cwd or root)}
    return guard.decide(payload, cfg_for(root)).get("permissionDecision", "allow")


@pytest.mark.parametrize("tool", ["edit", "create", "str_replace_editor"])
def test_write_to_outputs_allowed(data, tool):
    target = data / "Job-Applications" / "Acme" / "outputs" / "cv" / "cv.md"
    assert call(tool, {"path": str(target)}, data) == "allow"


@pytest.mark.parametrize(
    "rel",
    [
        "Profile/job-history.md",
        "Profile/new.md",
        "Job-Applications/Acme/inputs/job-ad.md",
        "Job-Applications/Acme/notes.md",
        "Job-Applications/Acme/outputs-old/x.md",
        "Job-Applications/Acme/outputs/../inputs/x.md",
        "Job-Applications/Acme/outputs/../../../Profile/x.md",
        "README.md",
    ],
)
def test_write_elsewhere_in_data_denied(data, rel):
    assert call("edit", {"path": str(data / rel)}, data) == "deny"


def test_relative_path_resolved_against_cwd(data):
    assert call("edit", {"path": "x.md"}, data, cwd=data / "Profile") == "deny"
    assert call("edit", {"path": "x.md"}, data, cwd=data / "Job-Applications/Acme/outputs") == "allow"


def test_file_uri(data):
    uri = (data / "Profile" / "x.md").as_uri()
    assert call("create", {"uri": uri}, data) == "deny"


def test_path_outside_data_allowed(data, tmp_path):
    assert call("edit", {"path": str(tmp_path / "elsewhere.md")}, data) == "allow"


def test_apply_patch_headers(data):
    patch = "*** Begin Patch\n*** Update File: %s\n@@\n-a\n+b\n*** End Patch" % (data / "Profile" / "job-history.md")
    assert call("apply_patch", {"input": patch}, data) == "deny"
    assert call("apply_patch", patch, data) == "deny"
    ok = "*** Begin Patch\n*** Add File: %s\n+hi\n*** End Patch" % (
        data / "Job-Applications" / "Acme" / "outputs" / "n.md"
    )
    assert call("apply_patch", {"input": ok}, data) == "allow"
    move = ok + "\n*** Move to: %s" % (data / "Profile" / "m.md")
    assert call("apply_patch", {"input": move}, data) == "deny"


def test_patch_with_a_denied_second_file(data):
    patch = "*** Begin Patch\n*** Add File: %s\n+a\n*** Add File: %s\n+b\n*** End Patch" % (
        data / "Job-Applications" / "Acme" / "outputs" / "ok.md",
        data / "Profile" / "bad.md",
    )
    assert call("apply_patch", {"input": patch}, data) == "deny"


def test_write_without_path_denied(data):
    assert call("edit", {"old_str": "a", "new_str": "b"}, data) == "deny"


def test_content_mentioning_data_path_is_not_a_target(data):
    args = {"path": str(data / "Job-Applications/Acme/outputs/n.md"), "file_text": str(data / "Profile")}
    assert call("create", args, data) == "allow"


def test_read_tools_always_allowed(data):
    assert call("view", {"path": str(data / "Profile" / "job-history.md")}, data) == "allow"
    assert call("grep", {"pattern": "x", "path": str(data / "Profile")}, data) == "allow"


def test_unknown_tool_touching_protected_path_denied(data):
    assert call("mystery_writer", {"target_file": str(data / "Profile" / "x.md")}, data) == "deny"
    assert call("mystery_writer", {"unknown_key": str(data / "Profile" / "x.md")}, data) == "deny"
    assert call("mystery_writer", {"unknown_key": "hello"}, data) == "allow"


def test_shell_asks_when_touching_data(data):
    assert call("powershell", {"command": "Set-Content '%s' hi" % (data / "Profile" / "x.md")}, data) == "ask"
    assert call("bash", {"command": "ls Job-Applications"}, data) == "ask"
    assert call("powershell", {"command": "git status"}, data) == "allow"


def test_shell_asks_for_cv_export_with_bare_job_name(data):
    cmd = "conda run -n job_assistant python tools\\export_cv_pdf.py \"Acme\""
    assert call("powershell", {"command": cmd}, data) == "ask"
    assert call("powershell", {"command": cmd + " --check"}, data) == "ask"
    assert call("bash", {"command": "python tools/export_cv_pdf.py Acme"}, data) == "ask"


def test_json_string_args(data):
    args = json.dumps({"path": str(data / "Profile" / "x.md")})
    assert call("edit", args, data) == "deny"


def test_unconfigured_blocks_writes_outside_repo(tmp_path):
    cfg = {"root": None, "log": False, "repo_root": str(tmp_path / "repo")}
    (tmp_path / "repo").mkdir()
    inside = guard.decide({"toolName": "edit", "toolArgs": {"path": str(tmp_path / "repo" / "a.md")}}, cfg)
    outside = guard.decide({"toolName": "edit", "toolArgs": {"path": str(tmp_path / "other" / "a.md")}}, cfg)
    assert inside == {}
    assert outside["permissionDecision"] == "deny"


@pytest.mark.skipif(os.name != "nt", reason="Windows path semantics")
def test_windows_quirks(data):
    assert call("edit", {"path": str(data / "PROFILE" / "x.md")}, data) == "deny"
    assert call("edit", {"path": str(data / "Profile.") + os.sep + "x.md"}, data) == "deny"
    assert call("edit", {"path": str(data / "Profile" / "job-history.md") + ":stream"}, data) == "deny"
    assert call("edit", {"path": str(data / "Job-Applications/Acme/OUTPUTS/x.md")}, data) == "allow"
    assert call("edit", {"path": "\\\\?\\" + str(data / "Profile" / "x.md")}, data) == "deny"


def test_junction_or_symlink_escape(data, tmp_path):
    link = data / "Job-Applications" / "Acme" / "outputs" / "escape"
    if os.name == "nt":
        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(data / "Profile")], capture_output=True
        ).returncode == 0
    else:
        try:
            os.symlink(str(data / "Profile"), str(link))
            made = True
        except OSError:
            made = False
    if not made:
        pytest.skip("cannot create link")
    assert call("edit", {"path": str(link / "x.md")}, data) == "deny"


def run_main(payload, env_root):
    env = dict(os.environ, JAA_DATA_DIR=str(env_root))
    done = subprocess.run(
        [sys.executable, str(GUARD)], input=json.dumps(payload), capture_output=True, text=True, env=env
    )
    return done.returncode, done.stdout


def test_main_end_to_end(data):
    code, out = run_main({"toolName": "edit", "toolArgs": {"path": str(data / "Profile" / "x.md")}, "cwd": str(data)}, data)
    assert code == 0 and json.loads(out)["permissionDecision"] == "deny"
    code, out = run_main({"toolName": "view", "toolArgs": {"path": "x"}}, data)
    assert code == 0 and json.loads(out) == {}


def test_main_malformed_input_denied_without_crash(data):
    env = dict(os.environ, JAA_DATA_DIR=str(data))
    done = subprocess.run([sys.executable, str(GUARD)], input="not json", capture_output=True, text=True, env=env)
    assert done.returncode == 0
    assert json.loads(done.stdout)["permissionDecision"] == "deny"
