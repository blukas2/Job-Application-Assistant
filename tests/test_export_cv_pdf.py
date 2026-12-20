import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "export_cv_pdf.py"
spec = importlib.util.spec_from_file_location("export_cv_pdf", TOOL)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

CV = "---\nstatus: draft\nagent: CV Writer\n---\n# Jane Doe\n\n## Experience\n\n- Built things\n"


def render_available():
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            pw.chromium.launch().close()
        return True
    except Exception:
        return False


@pytest.fixture
def data(tmp_path, monkeypatch):
    root = tmp_path / "Data"
    (root / "Job-Applications" / "Acme" / "outputs" / "cv").mkdir(parents=True)
    (root / "Job-Applications" / "Acme" / "inputs").mkdir()
    monkeypatch.setenv("JAA_DATA_DIR", str(root))
    return root


def cv_dir(data):
    return data / "Job-Applications" / "Acme" / "outputs" / "cv"


def export(*argv):
    return tool.main(list(argv))


def test_strip_front_matter():
    assert tool.strip_front_matter(CV).startswith("# Jane Doe")
    assert tool.strip_front_matter("# Jane\n\ntext\n") == "# Jane\n\ntext\n"
    assert tool.strip_front_matter("---\r\nstatus: draft\r\n---\r\n# Jane").startswith("# Jane")


def test_build_html_is_self_contained():
    out = tool.build_html("# Jane <Doe>\n\n## Skills\n\n<script>alert(1)</script>\n\n![x](http://e.com/a.png)\n", "body{color:#000}", "de")
    assert "body{color:#000}" in out
    assert "default-src 'none'; style-src 'unsafe-inline'" in out
    assert "<h2>Skills</h2>" in out
    assert "<title>Jane &lt;Doe&gt;</title>" in out
    assert '<html lang="de">' in out
    assert "<script" not in out.lower()
    assert "<img" not in out.lower()


@pytest.mark.parametrize("job", ["..", ".", "a\\b", "a/b", "", "C:\\Windows", "/etc", "Acme "])
def test_bad_job_names_rejected(data, job):
    with pytest.raises(tool.ExportError):
        tool.resolve_paths(str(data), job)


@pytest.mark.parametrize("source", ["../x.md", "a\\b.md", "cv.txt", ".."])
def test_bad_sources_rejected(data, source):
    with pytest.raises(tool.ExportError):
        tool.resolve_paths(str(data), "Acme", source)


def test_unknown_job_rejected(data):
    with pytest.raises(tool.ExportError):
        tool.resolve_paths(str(data), "Nope")


def test_resolve_paths_ok(data):
    md, pdf = tool.resolve_paths(os.path.realpath(str(data)), "Acme")
    assert md.endswith(os.path.join("outputs", "cv", "cv-tailored.md"))
    assert pdf.endswith(os.path.join("outputs", "cv", "cv-tailored.pdf"))


def test_symlink_escape_rejected(data, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "cv-tailored.md").write_text(CV, encoding="utf-8")
    cv = cv_dir(data)
    cv.rmdir()
    try:
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(cv), str(outside)], check=True, capture_output=True)
        else:
            os.symlink(str(outside), str(cv))
    except Exception:
        pytest.skip("cannot create link")
    with pytest.raises(tool.ExportError):
        tool.resolve_paths(os.path.realpath(str(data)), "Acme")


def test_missing_source_fails(data, capsys):
    assert export("Acme") == 1
    assert "not found" in capsys.readouterr().err
    assert export("Acme", "--check") == 1


def test_unconfigured_root_fails(data, monkeypatch, capsys):
    monkeypatch.delenv("JAA_DATA_DIR")
    monkeypatch.setattr(tool, "CONFIG_PATH", str(data / "missing.json"))
    assert export("Acme") == 1
    assert "not configured" in capsys.readouterr().err


def test_gap_refused_unless_allowed(data, monkeypatch, capsys):
    (cv_dir(data) / "cv-tailored.md").write_text(CV + "\n- [GAP] degree year\n", encoding="utf-8")
    assert export("Acme") == 1
    assert "[GAP]" in capsys.readouterr().err
    seen = []
    monkeypatch.setattr(tool, "render_pdf", lambda html_text, path, paper="A4": seen.append(path) or 1)
    assert export("Acme", "--allow-gaps") == 0
    assert len(seen) == 1


def test_empty_after_front_matter_fails(data, capsys):
    (cv_dir(data) / "cv-tailored.md").write_text("---\nstatus: draft\n---\n\n", encoding="utf-8")
    assert export("Acme") == 1
    assert "empty" in capsys.readouterr().err


def test_check_states(data, capsys):
    md = cv_dir(data) / "cv-tailored.md"
    pdf = cv_dir(data) / "cv-tailored.pdf"
    md.write_text(CV, encoding="utf-8")
    os.utime(md, (1000, 1000))
    assert export("Acme", "--check") == 0
    assert capsys.readouterr().out.strip() == "no pdf"
    pdf.write_bytes(b"%PDF-")
    os.utime(pdf, (2000, 2000))
    assert export("Acme", "--check") == 0
    assert capsys.readouterr().out.strip() == "up to date"
    os.utime(md, (3000, 3000))
    assert export("Acme", "--check") == 0
    assert capsys.readouterr().out.strip() == "stale"
    assert pdf.read_bytes() == b"%PDF-"


@pytest.mark.skipif(not render_available(), reason="Playwright or Chromium unavailable")
def test_end_to_end_renders_pdf(data, capsys):
    (cv_dir(data) / "cv-tailored.md").write_text(CV, encoding="utf-8")
    assert export("Acme") == 0
    pdf = (cv_dir(data) / "cv-tailored.pdf").read_bytes()
    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 1000
    assert "1 page" in capsys.readouterr().out
    assert sorted(p.name for p in cv_dir(data).iterdir()) == ["cv-tailored.md", "cv-tailored.pdf"]
