import json

import pytest

import assemble
import run
import smoke_test
from _artifacts import atomic_artifact_writer, latest_artifact


def write_report(directory, filename, label, date):
    path = directory / filename
    path.write_text(
        f"# Account structure audit: {label} ({date})\n"
        + "\n".join(smoke_test.FINGERPRINTS[1:]),
        encoding="utf-8",
    )
    return path


def test_artifact_selection_matches_literal_label_and_calendar_date(tmp_path):
    for name in (
        "account_map_foo[1]_2026-01-30.json",
        "account_map_foo[1]_2026-01-31.json",
        "account_map_foo[1]_2026-02-31.json",
        "account_map_foo[1]_2026-W06-1.json",
        "account_map_foo[1]_20260201.json",
        "account_map_foo[1]_other_2026-02-01.json",
        "account_map_foo1_2026-02-01.json",
    ):
        (tmp_path / name).touch()
    (tmp_path / "account_map_foo[1]_2026-03-01.json").symlink_to(
        tmp_path / "account_map_foo1_2026-02-01.json"
    )

    assert latest_artifact(tmp_path, "account_map", "foo[1]", ".json") == (
        tmp_path / "account_map_foo[1]_2026-01-31.json",
        "2026-01-31",
    )
    assert latest_artifact(tmp_path, "account_map", "foo", ".json") is None


@pytest.mark.parametrize("label", ["", ".", "..", "../foo", "/foo", "a\\b", "C:foo", "a\0b"])
def test_run_rejects_path_labels_before_reading_credentials(monkeypatch, label):
    def unexpected_credentials(*args):
        pytest.fail("Credentials must not be accessed for an invalid filename label.")

    monkeypatch.setattr(run, "load_credentials", unexpected_credentials)
    with pytest.raises(ValueError, match="filename label"):
        run.run_phase_1(label)


@pytest.mark.parametrize(
    ("label", "date"),
    [("foo_other", "2026-01-31"), ("foo", "2026-01-30")],
)
def test_assemble_rejects_mismatched_map_identity(tmp_path, monkeypatch, label, date):
    map_path = tmp_path / "account_map_foo_2026-01-31.json"
    map_path.write_text(json.dumps({"client_id": label, "audit_date": date}), encoding="utf-8")
    monkeypatch.setattr(assemble, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(assemble.sys, "argv", ["assemble.py", "foo"])

    with pytest.raises(SystemExit, match="does not match its filename"):
        assemble.main()
    assert list(tmp_path.iterdir()) == [map_path]


def test_smoke_ignores_prefix_matches_and_checks_header_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(smoke_test, "OUTPUT", tmp_path)
    write_report(tmp_path, "audit_foo_other_2026-02-01.md", "foo_other", "2026-02-01")
    write_report(tmp_path, "audit_foo_2026-02-01_final.md", "foo", "2026-02-01")
    assert not smoke_test.smoke("foo")

    write_report(tmp_path, "audit_foo_2026-01-31.md", "foo_other", "2026-01-31")
    assert not smoke_test.smoke("foo")
    write_report(tmp_path, "audit_foo_2026-01-31.md", "foo", "2026-01-31")
    assert smoke_test.smoke("foo")


def test_atomic_artifact_writer_keeps_competing_writes_separate(tmp_path):
    path = tmp_path / "audit_foo_2026-01-31.md"
    path.write_text("original", encoding="utf-8")

    with atomic_artifact_writer(path) as first:
        first.write("first ")
        with atomic_artifact_writer(path) as second:
            second.write("second")
            assert path.read_text(encoding="utf-8") == "original"
        assert path.read_text(encoding="utf-8") == "second"
        first.write("finished")

    assert path.read_text(encoding="utf-8") == "first finished"
    with pytest.raises(RuntimeError, match="failed to render"):
        with atomic_artifact_writer(path) as failed:
            failed.write("incomplete")
            raise RuntimeError("failed to render")
    assert path.read_text(encoding="utf-8") == "first finished"
    assert list(tmp_path.iterdir()) == [path]
