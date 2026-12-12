"""Output of `mc studio` doctor, plan, trace, build and revise (#198).

Isolated fixtures only: the doctor checks, the build service and the brief
loader are faked, so no test here touches ffmpeg, the network or a model.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from music_cli.cli import main
from music_cli.cli.render import Column, DataTable, render_text
from music_cli.cli.studio_view import (
    build_doctor,
    build_summary,
    build_summary_view,
    build_trace,
    doctor_records,
    trace_records,
)
from music_cli.cli.style import GLYPHS, ColorTier, TerminalCaps
from music_cli.studio.build import BuildError, BuildResult
from music_cli.studio.doctor import CheckResult
from music_cli.studio.trace import (
    PLAN_FILENAME,
    TRACE_FILENAME,
    init_project_layout,
    load_plan_yaml,
)

CHECK = GLYPHS["ok"][0]
MIXED = [
    CheckResult("ffmpeg", "OK", "installed at /usr/bin/ffmpeg"),
    CheckResult("gmi key", "WARN", "no GMI Cloud API key is stored", "Run: mc cloud key set gmi"),
    CheckResult("disk space", "FAIL", "120 MB free", "Free at least 500 MB under dist/."),
]


def tty(width: int = 100, *, unicode: bool = True) -> TerminalCaps:
    return TerminalCaps(ColorTier.MONO, unicode=unicode, width=width, is_tty=True)


def squash(text: str) -> str:
    """Rendered text without whitespace or panel borders, to find wrapped values."""
    return re.sub(r"[\s│|]", "", text)


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def terminal(monkeypatch):
    from music_cli.cli import style as style_mod

    monkeypatch.setattr(style_mod, "get_caps", lambda err=False: tty())


# ---------------------------------------------------------------------------
# doctor: mixed checks with recovery hints
# ---------------------------------------------------------------------------


@pytest.fixture
def mixed_doctor(monkeypatch):
    monkeypatch.setattr("music_cli.cli.studio.run_doctor", lambda _dist: list(MIXED))


class TestDoctor:
    def test_pipe_records_carry_status_and_fix(self, runner, mixed_doctor):
        result = runner.invoke(main, ["studio", "doctor"])
        assert result.exit_code == 1
        assert [line.split("\t") for line in result.stdout.splitlines()] == [
            ["ffmpeg", "ok", "installed at /usr/bin/ffmpeg", ""],
            ["gmi key", "warn", "no GMI Cloud API key is stored", "Run: mc cloud key set gmi"],
            ["disk space", "fail", "120 MB free", "Free at least 500 MB under dist/."],
        ]

    def test_json_is_an_array_and_still_exits_one(self, runner, mixed_doctor):
        result = runner.invoke(main, ["--format", "json", "studio", "doctor"])
        assert result.exit_code == 1
        data = json.loads(result.stdout)
        assert [r["status"] for r in data] == ["ok", "warn", "fail"]
        assert data[0]["fix"] is None
        assert data[2] == {
            "check": "disk space",
            "status": "fail",
            "message": "120 MB free",
            "fix": "Free at least 500 MB under dist/.",
        }

    def test_all_ok_exits_zero(self, runner, monkeypatch):
        monkeypatch.setattr(
            "music_cli.cli.studio.run_doctor", lambda _dist: [CheckResult("ffmpeg", "OK", "ok")]
        )
        result = runner.invoke(main, ["--format", "json", "studio", "doctor"])
        assert result.exit_code == 0
        assert json.loads(result.stdout)[0]["status"] == "ok"

    def test_panel_shows_glyphs_hints_and_verdict(self):
        text = render_text(build_doctor(doctor_records(MIXED), tty()), tty())
        assert "Studio doctor" in text
        assert f"{CHECK} ok" in text
        assert "How to fix" in text
        assert "Run: mc cloud key set gmi" in text
        assert "Free at least 500 MB under dist/." in text
        assert "1 ok, 1 warn, 1 fail" in text

    def test_panel_ascii_and_narrow_keep_hints(self):
        caps = tty(40, unicode=False)
        text = render_text(build_doctor(doctor_records(MIXED), caps), caps)
        assert CHECK not in text
        assert "x fail" in text
        assert "Run:mccloudkeysetgmi" in squash(text)

    def test_ok_checks_have_no_fix_section(self):
        records = doctor_records([CheckResult("ffmpeg", "OK", "installed")])
        assert "How to fix" not in render_text(build_doctor(records, tty()), tty())

    def test_terminal_through_cli(self, runner, mixed_doctor, terminal):
        result = runner.invoke(main, ["studio", "doctor"])
        assert result.exit_code == 1
        assert "Studio doctor" in result.stdout
        assert "How to fix" in result.stdout


# ---------------------------------------------------------------------------
# trace: long traces, full timestamps and hashes
# ---------------------------------------------------------------------------


def long_trace(n: int = 25) -> list[dict]:
    records = []
    for i in range(n):
        record = {
            "ts": f"2026-12-12T10:{i:02d}:07.123456+00:00",
            "step": "generate" if i else "plan",
            "model": "MiniMax-M3",
            "node_id": f"scene-{i}",
            "latency_ms": 1200.5 + i,
            "payload_hash": hashlib.sha256(str(i).encode()).hexdigest(),
        }
        if i % 5 == 0:
            record["retries"] = i // 5
        records.append(record)
    return records


@pytest.fixture
def trace_project(tmp_path):
    proj = init_project_layout(tmp_path / "dist", "neon-rain")
    records = long_trace()
    lines = "".join(json.dumps(r) + "\n" for r in records)
    (proj / TRACE_FILENAME).write_text(lines, encoding="utf-8")
    return tmp_path / "dist", records


class TestTrace:
    def test_pipe_keeps_full_values_and_extra_fields(self, runner, trace_project):
        dist, records = trace_project
        result = runner.invoke(main, ["studio", "trace", "neon-rain", "--dist-dir", str(dist)])
        assert result.exit_code == 0, result.output
        rows = [line.split("\t") for line in result.stdout.splitlines()]
        assert len(rows) == len(records)
        for row, record in zip(rows, records, strict=True):
            assert len(row) == 7  # six core fields, then retries
            assert row[0] == record["ts"]
            assert row[5] == record["payload_hash"]
            assert row[6] == str(record.get("retries", ""))

    def test_json_is_the_full_records(self, runner, trace_project):
        dist, records = trace_project
        args = ["--format", "json", "studio", "trace", "neon-rain", "--dist-dir", str(dist)]
        result = runner.invoke(main, args)
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout) == trace_records(records)

    def test_empty_trace(self, runner, tmp_path):
        init_project_layout(tmp_path / "dist", "fresh")
        args = ["studio", "trace", "fresh", "--dist-dir", str(tmp_path / "dist")]
        assert runner.invoke(main, args).stdout == ""
        assert runner.invoke(main, ["--format", "json", *args]).stdout.strip() == "[]"
        text = render_text(build_trace([], "fresh", tty()), tty())
        assert "No trace events recorded yet." in text

    def test_wide_terminal_is_a_table_with_whole_values(self):
        records = trace_records(long_trace(3))
        text = render_text(build_trace(records, "neon-rain", tty(200)), tty(200))
        assert "Payload hash" in text.splitlines()[1]  # one header row
        for record in records:
            assert record["ts"] in text
            assert record["payload_hash"] in text
        assert "1,200.5 ms" in text
        assert "3 events" in text
        assert "mc --format json studio trace neon-rain" in text

    def test_medium_terminal_hides_low_priority_columns(self):
        records = trace_records(long_trace(3))
        text = render_text(build_trace(records, "neon-rain", tty(130)), tty(130))
        assert "Hidden at this width" in text
        for record in records:
            assert record["payload_hash"] in text

    @pytest.mark.parametrize("width", [100, 60, 40])
    def test_narrow_terminal_stacks_with_full_values(self, width):
        records = trace_records(long_trace())
        caps = tty(width)
        text = render_text(build_trace(records, "neon-rain", caps), caps)
        flat = squash(text)
        assert "…" not in text
        for record in records:
            assert f"Time{record['ts']}" in flat
            assert f"Payloadhash{record['payload_hash']}" in flat
        assert "25 events" in text

    def test_terminal_through_cli(self, runner, trace_project, terminal):
        dist, _ = trace_project
        result = runner.invoke(main, ["studio", "trace", "neon-rain", "--dist-dir", str(dist)])
        assert result.exit_code == 0, result.output
        assert "Trace: neon-rain" in result.stdout


def test_datatable_without_wrap_stacks_instead():
    columns = [Column("A"), Column("B")]
    table = DataTable(columns, [["x" * 50, "y" * 50]], wrap=False)
    assert table.layout(80, 80)[0] == "stacked"
    assert DataTable(columns, [["x" * 50, "y" * 50]]).layout(80, 80)[0] == "table"


# ---------------------------------------------------------------------------
# plan: raw YAML by default, parsed plan as JSON
# ---------------------------------------------------------------------------

PLAN_TEXT = (
    "# written by mc studio build\n"
    "plan_id: plan-001\n"
    "title: Neon Rain\n"
    "duration_seconds: 60\n"
    "scenes:\n"
    "  - id: scene-1\n"
    '    caption: "Rain: neon"\n'
)


@pytest.fixture
def plan_project(tmp_path):
    proj = init_project_layout(tmp_path / "dist", "neon-rain")
    (proj / PLAN_FILENAME).write_text(PLAN_TEXT, encoding="utf-8")
    return tmp_path / "dist", proj / PLAN_FILENAME


class TestPlan:
    def test_text_is_the_file_verbatim(self, runner, plan_project):
        dist, _ = plan_project
        result = runner.invoke(main, ["studio", "plan", "neon-rain", "--dist-dir", str(dist)])
        assert result.exit_code == 0, result.output
        assert result.stdout == PLAN_TEXT  # the comment line survives

    def test_terminal_is_also_raw_yaml(self, runner, plan_project, terminal):
        dist, _ = plan_project
        result = runner.invoke(main, ["studio", "plan", "neon-rain", "--dist-dir", str(dist)])
        assert result.stdout == PLAN_TEXT

    def test_json_serializes_the_parsed_plan(self, runner, plan_project):
        dist, plan_file = plan_project
        args = ["--format", "json", "studio", "plan", "neon-rain", "--dist-dir", str(dist)]
        result = runner.invoke(main, args)
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data == load_plan_yaml(plan_file)
        assert data["duration_seconds"] == 60
        assert data["scenes"] == [{"id": "scene-1", "caption": "Rain: neon"}]

    def test_missing_plan_still_errors_in_json(self, runner, tmp_path):
        init_project_layout(tmp_path / "dist", "empty")
        args = ["--format", "json", "studio", "plan", "empty", "--dist-dir", str(tmp_path / "dist")]
        result = runner.invoke(main, args)
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "no plan at" in result.stderr


# ---------------------------------------------------------------------------
# build and revise summaries
# ---------------------------------------------------------------------------


def make_result(dist: Path, *, mp4: bool = True, regenerated: bool = True) -> BuildResult:
    proj = dist / "neon-rain"
    return BuildResult(
        project_dir=proj,
        plan={"plan_id": "plan-001"},
        nodes=[{"id": "track-1"}, {"id": "narration-1"}],
        premiere_wav=proj / "premiere.wav",
        captions_srt=proj / "captions.srt",
        premiere_mp4=proj / "premiere.mp4" if mp4 else None,
        regenerated=regenerated,
    )


class FakeService:
    error: BuildError | None = None
    result_kwargs: dict = {}
    calls: list = []

    def __init__(self, dist_dir):
        self.dist = Path(dist_dir)

    def run(self, brief, *, force, confirm, no_h3):
        FakeService.calls.append(("run", force, confirm, no_h3))
        if FakeService.error is not None:
            raise FakeService.error
        return make_result(self.dist, **FakeService.result_kwargs)

    def revise(self, project, intent):
        FakeService.calls.append(("revise", project, intent))
        if FakeService.error is not None:
            raise FakeService.error
        return make_result(self.dist, **FakeService.result_kwargs)


@pytest.fixture
def service(monkeypatch, tmp_path):
    FakeService.error = None
    FakeService.result_kwargs = {}
    FakeService.calls = []
    monkeypatch.setattr("music_cli.cli.studio.BuildService", FakeService)
    monkeypatch.setattr(
        "music_cli.cli.studio.load_brief_from_yaml",
        lambda _path: SimpleNamespace(project_id="neon-rain", taste=None),
    )
    brief = tmp_path / "brief.yaml"
    brief.write_text("project_id: neon-rain\n", encoding="utf-8")
    return FakeService, str(brief), tmp_path / "dist"


def pipe_summary(stdout: str) -> dict[str, str]:
    return dict(line.split("\t", 1) for line in stdout.splitlines())


class TestBuildSummary:
    def test_pipe_summary_names_project_plan_and_output(self, runner, service):
        _, brief, dist = service
        result = runner.invoke(main, ["studio", "build", brief, "--dist-dir", str(dist)])
        assert result.exit_code == 0, result.output
        summary = pipe_summary(result.stdout)
        assert summary["action"] == "build"
        assert summary["project"] == "neon-rain"
        assert summary["plan_id"] == "plan-001"
        assert summary["plan_path"].endswith("plan.yaml")
        assert summary["output"].endswith("premiere.mp4")
        assert summary["node_count"] == "2"

    def test_output_falls_back_to_the_wav(self, runner, service):
        svc, brief, dist = service
        svc.result_kwargs = {"mp4": False}
        result = runner.invoke(main, ["studio", "build", brief, "--dist-dir", str(dist)])
        assert pipe_summary(result.stdout)["output"].endswith("premiere.wav")

    def test_json_has_summary_and_every_result_field(self, runner, service):
        _, brief, dist = service
        args = ["--format", "json", "studio", "build", brief, "--dist-dir", str(dist)]
        result = runner.invoke(main, args)
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        proj = dist / "neon-rain"
        assert data["project"] == "neon-rain"
        assert data["plan_path"] == str(proj / PLAN_FILENAME)
        assert data["output"] == str(proj / "premiere.mp4")
        assert data["premiere_wav"] == str(proj / "premiere.wav")
        assert data["nodes"] == [{"id": "track-1"}, {"id": "narration-1"}]

    def test_flags_still_reach_the_service(self, runner, service):
        svc, brief, dist = service
        args = ["studio", "build", brief, "--dist-dir", str(dist), "--confirm", "--force"]
        assert runner.invoke(main, args).exit_code == 0
        assert svc.calls == [("run", True, True, False)]

    def test_failure_in_json_keeps_resume_hint_on_stderr(self, runner, service):
        svc, brief, dist = service
        svc.error = BuildError("generate", "music node failed")
        args = ["--format", "json", "studio", "build", brief, "--dist-dir", str(dist), "--no-h3"]
        result = runner.invoke(main, args)
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "[generate] music node failed" in result.stderr
        assert "Resume with `mc studio build --resume --no-h3" in result.stderr

    def test_plan_failure_has_no_resume_hint(self, runner, service):
        svc, brief, dist = service
        svc.error = BuildError("plan", "invalid plan")
        result = runner.invoke(main, ["studio", "build", brief, "--dist-dir", str(dist)])
        assert result.exit_code == 1
        assert "Resume with" not in result.stderr

    def test_panel(self, tmp_path):
        summary = build_summary(make_result(tmp_path / "dist"))
        text = render_text(build_summary_view(summary, tty()), tty())
        assert "Build complete" in text
        assert "plan-001" in text
        assert "premiere.mp4" in text
        assert "mc studio trace neon-rain" in text

    def test_terminal_through_cli(self, runner, service, terminal):
        _, brief, dist = service
        result = runner.invoke(main, ["studio", "build", brief, "--dist-dir", str(dist)])
        assert result.exit_code == 0, result.output
        assert "Build complete" in result.stdout


class TestReviseSummary:
    def test_pipe_summary_includes_intent(self, runner, service):
        svc, _, dist = service
        args = ["studio", "revise", "neon-rain", "Make it faster", "--dist-dir", str(dist)]
        result = runner.invoke(main, args)
        assert result.exit_code == 0, result.output
        summary = pipe_summary(result.stdout)
        assert summary["action"] == "revise"
        assert summary["intent"] == "Make it faster"
        assert summary["regenerated"] == "true"
        assert svc.calls == [("revise", "neon-rain", "Make it faster")]

    @pytest.mark.parametrize(
        "regenerated,expected", [(True, "regenerated"), (False, "no nodes changed")]
    )
    def test_panel_reports_changes(self, tmp_path, regenerated, expected):
        result = make_result(tmp_path / "dist", regenerated=regenerated)
        summary = build_summary(result, action="revise", intent="Dawn ending")
        text = render_text(build_summary_view(summary, tty()), tty())
        assert "Revision complete" in text
        assert "Dawn ending" in text
        assert expected in text

    def test_json_unchanged_revision(self, runner, service):
        svc, _, dist = service
        svc.result_kwargs = {"regenerated": False}
        args = ["--format", "json", "studio", "revise", "neon-rain", "x", "--dist-dir", str(dist)]
        data = json.loads(runner.invoke(main, args).stdout)
        assert data["action"] == "revise"
        assert data["regenerated"] is False

    def test_failure_keeps_plan_hint(self, runner, service):
        svc, _, dist = service
        svc.error = BuildError("revise", "no plan-diff")
        args = ["studio", "revise", "neon-rain", "x", "--dist-dir", str(dist)]
        result = runner.invoke(main, args)
        assert result.exit_code == 1
        assert "Check the plan at `mc studio plan neon-rain`" in result.stderr


class TestBuildProgress:
    """build and revise show the elapsed time on stderr while the service runs (#200)."""

    @pytest.fixture
    def progress(self, progress_recorder):
        from music_cli.cli import studio as studio_mod

        return progress_recorder(studio_mod)

    def test_build_runs_inside_progress_and_json_stays_clean(self, runner, service, progress):
        svc, brief, dist = service
        args = ["--format", "json", "studio", "build", brief, "--dist-dir", str(dist)]
        result = runner.invoke(main, args)
        assert result.exit_code == 0, result.output
        assert progress.labels == ["Building neon-rain"]
        assert progress.endings == [None]
        assert json.loads(result.stdout)["project"] == "neon-rain"
        assert svc.calls == [("run", False, False, False)]

    def test_build_failure_closes_progress_then_hints_on_its_own_line(
        self, runner, service, progress
    ):
        svc, brief, dist = service
        svc.error = BuildError("generate", "music node failed")
        result = runner.invoke(main, ["studio", "build", brief, "--dist-dir", str(dist)])
        assert result.exit_code == 1
        assert progress.endings == [BuildError]
        assert result.stdout == ""
        assert result.stderr == (
            "Error: [generate] music node failed\n"
            f"Resume with `mc studio build --resume {brief}`.\n"
        )

    def test_revise_runs_inside_progress_and_json_stays_clean(self, runner, service, progress):
        _, _, dist = service
        args = ["--format", "json", "studio", "revise", "neon-rain", "x", "--dist-dir", str(dist)]
        result = runner.invoke(main, args)
        assert result.exit_code == 0, result.output
        assert progress.labels == ["Revising neon-rain"]
        assert progress.endings == [None]
        assert json.loads(result.stdout)["action"] == "revise"

    def test_revise_failure_hint_on_its_own_line(self, runner, service, progress):
        svc, _, dist = service
        svc.error = BuildError("revise", "no plan-diff")
        args = ["studio", "revise", "neon-rain", "x", "--dist-dir", str(dist)]
        result = runner.invoke(main, args)
        assert result.exit_code == 1
        assert progress.endings == [BuildError]
        assert result.stderr == (
            "Error: [revise] no plan-diff\nCheck the plan at `mc studio plan neon-rain`.\n"
        )
