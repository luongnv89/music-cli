"""Terminal visualization regression matrix over every command family (#201).

A registry names one runnable invocation per command path. The suite crosses it
with the terminal widths, glyph sets, colour settings and output formats a user
can pick, and checks properties rather than snapshots: display-cell bounds,
hidden-column disclosure, complete narrow records, escape sequences only where
colour is wanted, parseable JSON, width-independent pipes and errors on stderr.
A guard walks the command tree so a new command cannot skip the matrix.

Every service is faked here: the daemon client, the keyring, the cloud
adapters, the model manager and the studio build service. Files are written
only under tmp_path.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import click
import pytest
from click.testing import CliRunner
from rich.cells import cell_len

import music_cli.config as config_module
from music_cli.cli import app as app_mod
from music_cli.cli import main
from music_cli.cli.cloud import KEYRING_SERVICE, SUPPORTED_PROVIDERS
from music_cli.studio.build import BuildResult
from music_cli.studio.doctor import CheckResult
from music_cli.studio.trace import PLAN_FILENAME, TRACE_FILENAME, init_project_layout
from tests.test_cli_ai_output import MODELS
from tests.test_cli_cloud import FakeAdapter, FakeKeyring

WIDTHS = [120, 80, 60, 40, 24]
ESC = "\x1b"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LONG = "An extremely long track title that keeps going well past any narrow terminal width"
WIDE = LONG + " 東京 Lo-Fi"
SMOKE_OUTPUT = "dist/_smoke/music.mp3"
URL = "https://stream.example.com/a/very/long/path/to/the/stream?token=abcdefghijklmnop"


@dataclass(frozen=True)
class Case:
    """One runnable invocation of a command path and what it promises."""

    argv: tuple[str, ...]
    json: bool = False  # accepts --format json
    view: bool = False  # draws a width-managed Rich view on a terminal
    daemon: bool = False  # talks to the daemon, so its failure must reach stderr
    stdin: str | None = None
    exit_code: int = 0
    keep: tuple[str, ...] = ()  # values a narrow terminal must still show whole
    columns: tuple[str, ...] = ()  # table headers, shown or disclosed when hidden
    empty: str | None = None  # the terminal's empty-state message


def _history(title: str) -> list[dict]:
    return [
        {
            "index": 1,
            "timestamp": "2026-12-12T15:24:57.123456",
            "source": URL,
            "source_type": "radio",
            "title": title,
            "artist": "Some Artist",
            "mood": "focus",
            "context": "morning",
        },
        {"index": 2, "timestamp": None, "source": "/music/a.mp3", "source_type": "local"},
    ]


def _youtube(title: str) -> dict:
    tracks = [
        {
            "index": 1,
            "video_id": "abc",
            "url": "https://youtube.com/watch?v=abc",
            "title": title,
            "artist": "Uploader",
            "duration": 4500,
            "timestamp": "2026-12-11T08:05:00",
            "file_exists": True,
            "file_size_mb": 3.5,
        },
        {"index": 2, "title": "Short one", "url": "https://youtu.be/z", "file_exists": False},
    ]
    stats = {"count": 2, "total_size_mb": 3.5, "max_size_gb": 2.0, "usage_percent": 0.17}
    return {"tracks": tracks, "stats": stats}


def _ai_tracks(prompt: str) -> list[dict]:
    return [
        {
            "index": 1,
            "prompt": prompt,
            "duration": 30,
            "timestamp": "2026-12-12T15:24:57.123456",
            "model": "musicgen-small",
            "file_exists": True,
        },
        {"index": 2, "prompt": "jazz", "duration": None},
    ]


def _track(title: str) -> dict:
    return {
        "title": title,
        "artist": "SomaFM",
        "source": URL,
        "source_type": "radio",
        "duration": None,
        "position": 0.0,
        "metadata": {"prompt": title, "duration": 30, "model": "musicgen-small"},
    }


def _trace() -> str:
    records = [
        {
            "ts": f"2026-12-12T10:{i:02d}:07.123456+00:00",
            "step": "generate",
            "model": "MiniMax-M3",
            "node_id": f"scene-{i}",
            "latency_ms": 1200.5 + i,
            "payload_hash": f"{i:064x}",
        }
        for i in range(3)
    ]
    return "".join(json.dumps(record) + "\n" for record in records)


def _smoke(text: str) -> list[dict]:
    base = {"latency_s": 1.25, "error": None, "timestamp": "2026-12-12T10:00:00+00:00"}
    return [
        {**base, "check": "m3", "status": "ok", "model": "MiniMax-M3", "text": text},
        {
            **base,
            "check": "music",
            "status": "ok",
            "model": "minimax-music3",
            "size_bytes": 2_400_000,
            "format": "mp3",
            "output_path": SMOKE_OUTPUT,
        },
        {**base, "check": "speech", "status": "skipped", "model": "speech-02"},
    ]


class _BuildService:
    """Stands in for studio.build.BuildService and returns a finished build."""

    def __init__(self, dist_dir) -> None:
        self.dist = Path(dist_dir)

    def _result(self) -> BuildResult:
        proj = self.dist / "neon-rain"
        return BuildResult(
            project_dir=proj,
            plan={"plan_id": "plan-001"},
            nodes=[{"id": "track-1"}, {"id": "narration-1"}],
            premiere_wav=proj / "premiere.wav",
            captions_srt=proj / "captions.srt",
            premiere_mp4=proj / "premiere.mp4",
            regenerated=True,
        )

    def run(self, brief, *, force, confirm, no_h3) -> BuildResult:
        return self._result()

    def revise(self, project, intent) -> BuildResult:
        return self._result()


@contextmanager
def _no_progress(label: str) -> Iterator[None]:
    yield


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """No update notice, and no colour or width variables leaking in from the host."""
    monkeypatch.setattr(app_mod, "_update_checked", True)
    for name in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM", "COLORTERM", "WT_SESSION"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """Fake every service a command reaches, with long ASCII user text.

    world.use(text) changes the user text the views show; world.empty()
    empties every collection.
    """
    from music_cli.cli import ai_models as ai_models_mod
    from music_cli.cli import ai_view as ai_view_mod
    from music_cli.cli import cloud as cloud_mod
    from music_cli.cli import cloud_smoke as smoke_mod
    from music_cli.cli import daemon_cmds as daemon_mod
    from music_cli.cli import playback as playback_mod
    from music_cli.cli import runtime
    from music_cli.cli import studio as studio_mod

    # A per-test HOME: radio add, remove and update rewrite radios.txt.
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    # Windows reads its config dir from LOCALAPPDATA, not HOME (platform/paths.py).
    (home / "AppData" / "Local").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setattr(config_module, "_config", None)

    client = MagicMock()
    client.stop.return_value = {"status": "stopped"}
    client.pause.return_value = {"status": "paused"}
    client.resume.return_value = {"status": "playing"}
    client.next_track.return_value = {"status": "playing_next"}
    client.send_command.return_value = {"volume": 65}
    client.set_volume.side_effect = lambda level: {"volume": level}
    client.youtube_remove.return_value = {"status": "removed"}
    client.youtube_clear.return_value = {"status": "cleared"}
    client.ai_remove.return_value = {"status": "removed"}
    monkeypatch.setattr(runtime, "ensure_daemon", lambda: client)
    monkeypatch.setattr(playback_mod, "check_ffplay_available", lambda: True)

    keyring = FakeKeyring()
    for provider in SUPPORTED_PROVIDERS:
        keyring.set_password(KEYRING_SERVICE, provider, "matrix-test-secret")
    monkeypatch.setattr(cloud_mod, "_load_keyring", lambda: keyring)
    monkeypatch.setattr(cloud_mod, "_build_adapter", lambda provider, key: FakeAdapter())
    # A frozen clock, so a ping reports the same latency on every run.
    monkeypatch.setattr(cloud_mod, "time", SimpleNamespace(monotonic=lambda: 100.0))
    monkeypatch.setattr(smoke_mod, "_load_httpx", lambda: SimpleNamespace(Client=MagicMock))

    manager = MagicMock()
    manager.list_models.return_value = list(MODELS)
    manager.get_model.side_effect = {m.id: m for m in MODELS}.get
    manager.validate_model.return_value = (True, "")
    manager.delete_model.return_value = True
    manager.set_default_model.return_value = (True, "Default model set to musicgen-small")
    model_config = MagicMock()
    model_config.get_default_ai_model.return_value = "musicgen-small"
    monkeypatch.setattr("music_cli.model_manager.ModelManager", lambda config: manager)
    monkeypatch.setattr(ai_models_mod, "get_config", lambda: model_config)

    dist = tmp_path / "dist"
    proj = init_project_layout(dist, "neon-rain")
    (proj / PLAN_FILENAME).write_text("plan_id: plan-001\ntitle: Neon Rain\n", encoding="utf-8")
    (proj / TRACE_FILENAME).write_text(_trace(), encoding="utf-8")
    brief = tmp_path / "brief.yaml"
    brief.write_text("project_id: neon-rain\n", encoding="utf-8")
    monkeypatch.setattr(studio_mod, "BuildService", _BuildService)
    monkeypatch.setattr(
        studio_mod, "load_brief_from_yaml", lambda path: SimpleNamespace(project_id="neon-rain")
    )
    monkeypatch.setattr(
        studio_mod,
        "run_doctor",
        lambda dist_dir: [
            CheckResult("ffmpeg", "OK", "installed at /usr/bin/ffmpeg"),
            CheckResult("gmi key", "WARN", "no GMI Cloud API key", "Run: mc cloud key set gmi"),
        ],
    )

    # A PID with no process behind it; _terminate_daemon is faked so nothing is signalled.
    monkeypatch.setattr(daemon_mod, "get_daemon_pid", lambda: 4242)
    monkeypatch.setattr(daemon_mod, "is_daemon_running", lambda: True)
    monkeypatch.setattr(daemon_mod, "_terminate_daemon", lambda pid: None)
    monkeypatch.setattr(daemon_mod.time, "sleep", lambda seconds: None)

    # Progress lines run timers on a terminal; these runs finish at once anyway.
    for module in (cloud_mod, smoke_mod, studio_mod, ai_models_mod, ai_view_mod):
        monkeypatch.setattr(module, "progress_factory", _no_progress)

    def use(text: str) -> None:
        client.status.return_value = {
            "state": "playing",
            "track": _track(text),
            "volume": 80,
            "auto_play": False,
            "mood": "focus",
            "context": {"time_period": "morning", "day_type": "weekday", "season": "winter"},
        }
        reply = {"status": "playing", "prompt": text, "track": _track(text)}
        client.play.return_value = reply
        client.youtube_play.return_value = reply
        client.ai_play.return_value = reply
        client.ai_replay.return_value = reply
        client.list_history.side_effect = lambda limit=20: _history(text)[:limit]
        client.youtube_cached.return_value = _youtube(text)
        client.ai_list.return_value = _ai_tracks(text)
        monkeypatch.setattr(smoke_mod, "run_all_checks", lambda *a, **k: _smoke(text))

    def empty() -> None:
        client.list_history.side_effect = lambda limit=20: []
        client.youtube_cached.return_value = {"tracks": [], "stats": {}}
        client.ai_list.return_value = []
        manager.list_models.return_value = []
        for provider in SUPPORTED_PROVIDERS:
            keyring.delete_password(KEYRING_SERVICE, provider)
        (proj / TRACE_FILENAME).write_text("", encoding="utf-8")

    use(LONG)
    return SimpleNamespace(
        client=client, tmp=tmp_path, dist=dist, brief=brief, use=use, empty=empty
    )


# ---------------------------------------------------------------------------
# The registry: one runnable invocation per command path, hidden ones included
# ---------------------------------------------------------------------------

# Kept values are compared without whitespace or borders, so a wrapped value
# still matches; {title}, {tmp} and {dist} are filled in per test. Kept paths
# are joined with the OS separator, as the CLI prints them.
#
# view=False marks commands that print one-line messages with click.echo
# (action lines, confirmations, daemon results, raw plan YAML). A terminal
# soft-wraps them, so they skip the cell-bounds checks; their streams, escapes
# and --format contract are still checked. Those lines take their glyphs from
# --no-color/NO_COLOR, not from the stream encoding as the Rich views do.
TITLE_KEPT = ("{title}",)

REGISTRY: dict[str, Case] = {
    "mc": Case((), json=True, view=True, daemon=True, keep=TITLE_KEPT),
    "mc status": Case(("status",), json=True, view=True, daemon=True, keep=TITLE_KEPT),
    "mc stop": Case(("stop",), json=True, daemon=True),
    "mc pause": Case(("pause",), json=True, daemon=True),
    "mc resume": Case(("resume",), json=True, daemon=True),
    "mc next": Case(("next",), json=True, daemon=True),
    "mc vol": Case(("vol", "40"), json=True, view=True, daemon=True),
    "mc play": Case(("play",), daemon=True),
    "mc radio": Case(("radio",), view=True, keep=("ChillHop",)),
    "mc radio list": Case(("radio", "list"), view=True, keep=("ChillHop",)),
    "mc radio play": Case(("radio", "play", "1"), daemon=True),
    "mc radio add": Case(("radio", "add"), stdin="Matrix FM\nhttps://example.com/fm\n"),
    "mc radio remove": Case(("radio", "remove", "1"), stdin="n\n"),
    "mc radio update": Case(("radio", "update")),  # up to date: nothing to ask
    "mc update-radios": Case(("update-radios",)),
    "mc mood": Case(("mood",), view=True, keep=("melancholic",)),
    "mc history": Case(("history",), json=True, view=True, daemon=True, keep=TITLE_KEPT),
    "mc history list": Case(
        ("history", "list"),
        json=True,
        view=True,
        daemon=True,
        keep=("{title}", URL, "Some Artist", "radio"),
        columns=("#", "Title", "Source", "Played", "Artist", "Type"),
        empty="No playback history yet.",
    ),
    "mc history play": Case(("history", "play", "1"), daemon=True),
    "mc yt": Case(("yt",), json=True, view=True, daemon=True, keep=TITLE_KEPT),
    "mc yt list": Case(
        ("yt", "list"),
        json=True,
        view=True,
        daemon=True,
        keep=("{title}", "Uploader", "https://youtube.com/watch?v=abc"),
        columns=("#", "Title", "Duration", "Cache", "Played", "Artist", "URL"),
        empty="No YouTube history yet.",
    ),
    "mc yt play": Case(("yt", "play", "1"), daemon=True),
    "mc yt remove": Case(("yt", "remove", "1"), daemon=True, stdin="n\n"),
    "mc yt clear": Case(("yt", "clear"), daemon=True, stdin="n\n"),
    "mc ai": Case(("ai",), json=True, view=True, daemon=True, keep=TITLE_KEPT),
    "mc ai list": Case(
        ("ai", "list"),
        json=True,
        view=True,
        daemon=True,
        keep=("{title}", "musicgen-small"),
        columns=("#", "Prompt", "Model", "Duration", "Created", "Status"),
        empty="No AI-generated tracks yet.",
    ),
    "mc ai play": Case(("ai", "play"), view=True, daemon=True, keep=TITLE_KEPT),
    "mc ai replay": Case(("ai", "replay", "1"), view=True, daemon=True, keep=TITLE_KEPT),
    "mc ai remove": Case(("ai", "remove", "1"), daemon=True, stdin="n\n"),
    "mc ai model": Case(("ai", "model"), view=True, keep=("audioldm-s-full-v2",)),
    "mc ai model list": Case(
        ("ai", "model", "list"),
        view=True,
        keep=("audioldm-s-full-v2",),
        columns=("Model", "Status", "Size"),
        empty="No AI models configured.",
    ),
    "mc ai model default": Case(("ai", "model", "default", "musicgen-small")),
    "mc ai model delete": Case(("ai", "model", "delete", "musicgen-small"), stdin="n\n"),
    "mc ai model download": Case(("ai", "model", "download", "musicgen-small")),
    "mc cloud": Case(("cloud",), exit_code=2),  # a bare group asks for a command
    "mc cloud key": Case(("cloud", "key"), exit_code=2),
    "mc cloud key list": Case(
        ("cloud", "key", "list"),
        json=True,
        view=True,
        keep=("openrouter",),
        columns=("Provider", "Key"),
        empty="No cloud API keys stored.",
    ),
    "mc cloud key get": Case(("cloud", "key", "get", "gmi")),
    "mc cloud key set": Case(("cloud", "key", "set", "gmi"), stdin="matrix-test-secret\n"),
    "mc cloud key delete": Case(("cloud", "key", "delete", "gmi", "--yes")),
    "mc cloud ping": Case(
        ("cloud", "ping"),
        json=True,
        view=True,
        keep=("openrouter", "minimax/minimax-m3"),
        columns=("Provider", "Status", "Latency", "Model", "Detail"),
    ),
    "mc cloud smoke": Case(
        ("cloud", "smoke", "--output-dir", "{tmp}/smoke"),
        json=True,
        view=True,
        keep=(SMOKE_OUTPUT, "minimax-music3", "mp3"),
        columns=("Check", "Status", "Time", "Size", "Format", "Model", "Output"),
    ),
    "mc config": Case(("config",), json=True, view=True, keep=(str(Path("{tmp}", "home")),)),
    "mc daemon": Case(("daemon", "status"), json=True),
    "mc studio": Case(("studio",), exit_code=2),
    "mc studio doctor": Case(
        ("studio", "doctor", "--dist-dir", "{dist}"),
        json=True,
        view=True,
        keep=("Run: mc cloud key set gmi",),
    ),
    "mc studio plan": Case(("studio", "plan", "neon-rain", "--dist-dir", "{dist}"), json=True),
    "mc studio trace": Case(
        ("studio", "trace", "neon-rain", "--dist-dir", "{dist}"),
        json=True,
        view=True,
        keep=(f"{2:064x}", "scene-2", "MiniMax-M3"),
        columns=("Step", "Node", "Time", "Latency", "Model", "Payload hash"),
        empty="No trace events recorded yet.",
    ),
    "mc studio build": Case(
        ("studio", "build", "{tmp}/brief.yaml", "--dist-dir", "{dist}"),
        json=True,
        view=True,
        keep=(str(Path("{dist}", "neon-rain")),),
    ),
    "mc studio revise": Case(
        ("studio", "revise", "neon-rain", "calm", "--dist-dir", "{dist}"),
        json=True,
        view=True,
        keep=(str(Path("{dist}", "neon-rain")),),
    ),
}

# Hidden alias path -> the command path it forwards to.
ALIASES = {
    "mc radios": "mc radio",
    "mc youtube": "mc yt",
    "mc moods": "mc mood",
    "mc volume": "mc vol",
    "mc s": "mc stop",
    "mc pp": "mc pause",
    "mc r": "mc resume",
    "mc n": "mc next",
    "mc st": "mc status",
    "mc h": "mc history",
    "mc yt cached": "mc yt list",
    "mc ai models": "mc ai model",
    "mc ai model set-default": "mc ai model default",
}


VIEWS = [path for path, case in REGISTRY.items() if case.view]
TABLES = [path for path, case in REGISTRY.items() if case.columns]
JSON_PATHS = [path for path, case in REGISTRY.items() if case.json]
TEXT_ONLY = [path for path, case in REGISTRY.items() if not case.json and case.exit_code == 0]
DAEMON_PATHS = [path for path, case in REGISTRY.items() if case.daemon]
PROMPTING = [path for path, case in REGISTRY.items() if case.stdin is not None]
EMPTY_PATHS = [path for path, case in REGISTRY.items() if case.empty]
# These change what the next run sees (a station is added, a key is deleted).
STATEFUL = {"mc radio add", "mc cloud key delete"}
REPEATABLE = [path for path in REGISTRY if path not in STATEFUL]
# Key list always names every supported provider, stored or not.
ALWAYS_LISTED = {"mc cloud key list"}
# One rendered view per command family for the colour matrix.
FAMILY_VIEWS = [
    "mc status",
    "mc vol",
    "mc radio list",
    "mc history list",
    "mc ai list",
    "mc ai model list",
    "mc cloud key list",
    "mc config",
    "mc studio doctor",
]
# The glyph axis: the stream encoding picks the glyph set, and the user text
# is ASCII where the stream is.
GLYPH_SETS = {"unicode": ("utf-8", WIDE), "ascii": ("ascii", LONG)}
COLOUR_ON = {
    "truecolor": {"COLORTERM": "truecolor"},
    "256": {"TERM": "xterm-256color"},
    "16": {"TERM": "xterm"},
    "force-1": {"FORCE_COLOR": "1"},
    "force-2": {"FORCE_COLOR": "2"},
    "force-3": {"FORCE_COLOR": "3"},
}
COLOUR_OFF = {
    "NO_COLOR": ([], {"NO_COLOR": "1", "COLORTERM": "truecolor"}),
    "--no-color": (["--no-color"], {"COLORTERM": "truecolor"}),
    "force-0": ([], {"FORCE_COLOR": "0", "COLORTERM": "truecolor"}),
    "TERM=dumb": ([], {"TERM": "dumb"}),
}
BORDERS = set("│╭╮╰╯─┤├|+-")
HIDDEN = "Hidden at this width:"
STACK_BELOW = 60  # render.STACK_BELOW: narrower terminals stack table rows


def lines(text: str) -> list[str]:
    return ANSI.sub("", text).splitlines()


def squash(text: str) -> str:
    """*text* without escapes, whitespace or borders, so wrapped values join up."""
    return "".join(ch for ch in ANSI.sub("", text) if not ch.isspace() and ch not in BORDERS)


def terminal(monkeypatch: pytest.MonkeyPatch, width: int = 80) -> None:
    """Make stdout and stderr read as terminals *width* columns wide."""
    monkeypatch.setattr("music_cli.cli.style._is_tty", lambda stream: True)
    monkeypatch.setenv("COLUMNS", str(width))


def fill(world: SimpleNamespace, value: str, title: str = LONG) -> str:
    return value.format(tmp=world.tmp, dist=world.dist, title=title)


def run(
    world: SimpleNamespace,
    path: str,
    *flags: str,
    env: dict[str, str] | None = None,
    charset: str = "utf-8",
    argv: tuple[str, ...] | None = None,
):
    """Invoke the registry case for *path* with root *flags* before it."""
    case = REGISTRY[path]
    args = [fill(world, arg) for arg in (case.argv if argv is None else argv)]
    return CliRunner(charset=charset).invoke(
        main, [*flags, *args], input=case.stdin, env=env, prog_name="mc"
    )


def walk(cmd: click.Command, path: str):
    """Yield (path, command) for *cmd* and every command below it, hidden ones too."""
    yield path, cmd
    if isinstance(cmd, click.Group):
        ctx = click.Context(cmd, info_name=path.rsplit(" ", 1)[-1])
        for name in cmd.list_commands(ctx):
            yield from walk(cmd.get_command(ctx, name), f"{path} {name}")


def alias_argv(alias: str) -> tuple[str, ...]:
    """The target's registry argv with the alias in place of the target's path."""
    target = ALIASES[alias]
    depth = len(target.split()) - 1
    return (*alias.split()[1:], *REGISTRY[target].argv[depth:])


# ---------------------------------------------------------------------------
# Guard: no command or alias skips the matrix
# ---------------------------------------------------------------------------


class TestRegistryCoverage:
    def test_every_command_path_is_registered(self) -> None:
        tree = {path for path, _ in walk(main, "mc")}
        assert sorted(tree - set(REGISTRY)) == [], "add the new command to REGISTRY"
        assert sorted(set(REGISTRY) - tree) == [], "REGISTRY names a removed command"

    def test_every_alias_is_registered(self) -> None:
        found = {
            f"{path} {alias}": f"{path} {target}"
            for path, cmd in walk(main, "mc")
            for alias, target in getattr(cmd, "_aliases", {}).items()
        }
        assert found == ALIASES

    def test_hidden_commands_are_walked(self) -> None:
        hidden = {path for path, cmd in walk(main, "mc") if cmd.hidden}
        assert hidden == {"mc update-radios"}


# ---------------------------------------------------------------------------
# AC1 - display-cell bounds, hidden-column disclosure, complete narrow records
# ---------------------------------------------------------------------------


class TestDisplayCells:
    @pytest.mark.parametrize("glyphs", list(GLYPH_SETS))
    @pytest.mark.parametrize("width", WIDTHS)
    @pytest.mark.parametrize("path", VIEWS)
    def test_view_fits_the_width(self, world, monkeypatch, path, width, glyphs):
        charset, title = GLYPH_SETS[glyphs]
        world.use(title)
        terminal(monkeypatch, width)
        result = run(world, path, charset=charset)
        assert result.exit_code == REGISTRY[path].exit_code, result.output
        too_wide = [line for line in lines(result.stdout) if cell_len(line) > width]
        assert too_wide == []
        assert glyphs == "unicode" or result.stdout.isascii()

    @pytest.mark.parametrize("glyphs", list(GLYPH_SETS))
    @pytest.mark.parametrize("width", [w for w in WIDTHS if w < STACK_BELOW])
    @pytest.mark.parametrize("path", VIEWS)
    def test_narrow_records_are_complete(self, world, monkeypatch, path, width, glyphs):
        charset, title = GLYPH_SETS[glyphs]
        world.use(title)
        terminal(monkeypatch, width)
        out = squash(run(world, path, charset=charset).stdout)
        for value in REGISTRY[path].keep:
            assert squash(fill(world, value, title)) in out

    @pytest.mark.parametrize("width", [w for w in WIDTHS if w >= STACK_BELOW])
    @pytest.mark.parametrize("path", TABLES)
    def test_hidden_columns_are_named(self, world, monkeypatch, path, width):
        terminal(monkeypatch, width)
        out = [line.strip(" │|") for line in lines(run(world, path).stdout)]
        columns = REGISTRY[path].columns
        # No header row means the rows were stacked, which keeps every field.
        header = next((line for line in out if line.split()[:1] == [columns[0]]), "")
        disclosed = next((line for line in out if line.startswith(HIDDEN)), HIDDEN)
        hidden = {name.strip() for name in disclosed[len(HIDDEN) :].split(",") if name.strip()}
        shown = {name for name in columns if re.search(rf"(?<!\S){re.escape(name)}(?!\S)", header)}
        assert shown & hidden == set()
        assert shown | hidden == set(columns) or (header, hidden) == ("", set())

    @pytest.mark.parametrize("width", [w for w in WIDTHS if w < STACK_BELOW])
    @pytest.mark.parametrize("path", TABLES)
    def test_narrow_tables_stack_every_field(self, world, monkeypatch, path, width):
        terminal(monkeypatch, width)
        assert HIDDEN not in run(world, path).stdout


# ---------------------------------------------------------------------------
# AC2 - colour tiers, mono settings and glyph sets on real commands
# ---------------------------------------------------------------------------


class TestColour:
    @pytest.mark.parametrize("setting", list(COLOUR_ON))
    @pytest.mark.parametrize("path", FAMILY_VIEWS)
    def test_colour_tiers_style_the_view(self, world, monkeypatch, path, setting):
        terminal(monkeypatch)
        result = run(world, path, env=COLOUR_ON[setting])
        assert result.exit_code == 0, result.output
        assert ESC in result.stdout

    @pytest.mark.parametrize("setting", list(COLOUR_OFF))
    @pytest.mark.parametrize("path", FAMILY_VIEWS)
    def test_mono_settings_write_no_escapes(self, world, monkeypatch, path, setting):
        flags, env = COLOUR_OFF[setting]
        terminal(monkeypatch)
        result = run(world, path, *flags, env=env)
        assert result.exit_code == 0, result.output
        assert ESC not in result.stdout
        assert ESC not in result.stderr

    @pytest.mark.parametrize(
        ("setting", "gradient"),
        [
            ("truecolor", True),
            ("force-3", True),
            ("256", False),
            ("force-2", False),
            ("16", False),
            ("force-1", False),
        ],
    )
    @pytest.mark.parametrize("path", ["mc vol", "mc status"])
    def test_only_truecolor_draws_the_meter_gradient(
        self, world, monkeypatch, path, setting, gradient
    ):
        """24-bit meter colours on truecolor; the named meter roles on 256 and 16."""
        terminal(monkeypatch)
        out = run(world, path, env=COLOUR_ON[setting]).stdout
        assert ESC in out
        assert ("38;2;" in out) is gradient

    @pytest.mark.parametrize(
        ("flags", "env", "unicode"),
        [
            (["--no-color"], {"TERM": "xterm-256color"}, False),
            ([], {"NO_COLOR": "1"}, False),
            ([], {"TERM": "dumb"}, True),
            ([], {"FORCE_COLOR": "0"}, True),
            ([], {"COLORTERM": "truecolor"}, True),
        ],
        ids=["--no-color", "NO_COLOR", "TERM=dumb", "force-0", "truecolor"],
    )
    @pytest.mark.parametrize("path", FAMILY_VIEWS)
    def test_only_no_color_selects_ascii_glyphs(
        self, world, monkeypatch, path, flags, env, unicode
    ):
        terminal(monkeypatch)
        result = run(world, path, *flags, env=env)
        assert result.exit_code == 0, result.output
        assert result.stdout.isascii() is not unicode


# ---------------------------------------------------------------------------
# AC3 - machine output, pipes, streams, empty states, help and aliases
# ---------------------------------------------------------------------------


class TestMachineOutput:
    @pytest.mark.parametrize("path", JSON_PATHS)
    def test_json_parses_without_escapes(self, world, path):
        result = run(world, path, "--format", "json")
        assert result.exit_code == REGISTRY[path].exit_code, result.output
        assert isinstance(json.loads(result.stdout), (list, dict))
        assert ESC not in result.stdout

    @pytest.mark.parametrize("path", JSON_PATHS)
    def test_json_ignores_terminal_width_and_colour(self, world, monkeypatch, path):
        plain = run(world, path, "--format", "json").stdout
        terminal(monkeypatch, 24)
        styled = run(world, path, "--format", "json", env={"FORCE_COLOR": "3", "TERM": "xterm"})
        assert styled.stdout == plain

    @pytest.mark.parametrize("path", TEXT_ONLY)
    def test_text_only_commands_reject_json_before_output(self, world, path):
        result = run(world, path, "--format", "json")
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "does not support --format json; use --format text." in result.stderr

    @pytest.mark.parametrize("path", REPEATABLE)
    def test_pipe_ignores_width_and_colour(self, world, path):
        wide = run(world, path, env={"COLUMNS": "120"})
        assert wide.exit_code == REGISTRY[path].exit_code, wide.output
        assert ESC not in wide.stdout
        for env in ({"COLUMNS": "40"}, {"COLUMNS": "24"}, {"FORCE_COLOR": "3", "TERM": "xterm"}):
            assert run(world, path, env=env).stdout == wide.stdout

    @pytest.mark.parametrize("path", list(REGISTRY))
    def test_no_color_terminal_writes_no_escapes(self, world, monkeypatch, path):
        terminal(monkeypatch, 40)
        result = run(world, path, "--no-color", env={"COLORTERM": "truecolor"})
        assert result.exit_code == REGISTRY[path].exit_code, result.output
        assert ESC not in result.stdout
        assert ESC not in result.stderr


class _Unreachable:
    """A daemon client whose every call fails as an unreachable daemon does."""

    def __getattr__(self, name: str):
        def call(*args, **kwargs):
            raise ConnectionError("daemon not running")

        return call


class TestStreams:
    @pytest.mark.parametrize("tty", [False, True], ids=["pipe", "terminal"])
    @pytest.mark.parametrize("path", DAEMON_PATHS)
    def test_daemon_failure_reaches_stderr_only(self, world, monkeypatch, path, tty):
        from music_cli.cli import runtime

        monkeypatch.setattr(runtime, "ensure_daemon", _Unreachable)
        if tty:
            terminal(monkeypatch)
        result = run(world, path)
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "daemon not running" in ANSI.sub("", result.stderr)

    @pytest.mark.parametrize("path", PROMPTING)
    def test_prompts_stay_off_stdout(self, world, path):
        result = run(world, path)
        assert result.exit_code == REGISTRY[path].exit_code, result.output
        asked = [
            line
            for line in result.stderr.splitlines()
            for answer in REGISTRY[path].stdin.splitlines()
            if line.endswith((f": {answer}", ": "))  # a hidden answer is not echoed
        ]
        assert asked  # each prompt (and its echoed answer) went to stderr
        for line in asked:
            assert line not in result.stdout
        assert "[y/N]" not in result.stdout

    def test_radio_remove_shows_its_station_on_stdout(self, world):
        """Documented exception: radio remove prints the station it is about to
        remove on stdout before confirming on stderr. The confirmation flow is a
        preserved invariant (#201), so the matrix pins it rather than moving it."""
        result = run(world, "mc radio remove")
        assert result.stdout.startswith("Station #1: ")
        assert "\nURL: " in result.stdout
        assert "Remove this station? [y/N]" in result.stderr
        assert "Cancelled." in result.stderr


class TestEmptyStates:
    @pytest.mark.parametrize("width", [80, 24])
    @pytest.mark.parametrize("path", EMPTY_PATHS)
    def test_terminal_shows_the_empty_state(self, world, monkeypatch, path, width):
        world.empty()
        terminal(monkeypatch, width)
        result = run(world, path)
        assert result.exit_code == 0, result.output
        assert REGISTRY[path].empty in " ".join(ANSI.sub("", result.stdout).split())
        assert all(cell_len(line) <= width for line in lines(result.stdout))

    @pytest.mark.parametrize(
        "path", [p for p in EMPTY_PATHS if REGISTRY[p].json and p not in ALWAYS_LISTED]
    )
    def test_machine_output_is_empty(self, world, path):
        world.empty()
        piped = run(world, path)
        as_json = run(world, path, "--format", "json")
        assert (piped.exit_code, as_json.exit_code) == (0, 0)
        assert piped.stdout == ""
        assert json.loads(as_json.stdout) == []


class TestHelpAndAliases:
    # Out of scope: subcommand help width. This checks the exit code, the stream
    # and the "Usage: <path>" line only, not that -h fits 40 or 24 columns. Click
    # keeps the \b example blocks unwrapped, so many subcommand helps overflow a
    # narrow terminal; that is left to a follow-up. Root help width is checked
    # by the POSIX-only pseudo-terminal test.
    @pytest.mark.parametrize("flag", ["-h", "--help"])
    @pytest.mark.parametrize("path", [*REGISTRY, *ALIASES])
    def test_help_for_every_command_and_alias(self, path, flag):
        result = CliRunner().invoke(main, [*path.split()[1:], flag], prog_name="mc")
        assert result.exit_code == 0, result.output
        assert result.stdout.startswith(f"Usage: {path}")
        assert result.stderr == ""

    @pytest.mark.parametrize("alias", list(ALIASES))
    def test_alias_output_matches_its_target(self, world, alias):
        target = ALIASES[alias]
        expected = run(world, target)
        result = run(world, target, argv=alias_argv(alias))
        assert result.exit_code == expected.exit_code == REGISTRY[target].exit_code
        assert result.stdout == expected.stdout

    @pytest.mark.parametrize("alias", [a for a, t in ALIASES.items() if REGISTRY[t].json])
    def test_alias_json_matches_its_target(self, world, alias):
        target = ALIASES[alias]
        expected = run(world, target, "--format", "json")
        result = run(world, target, "--format", "json", argv=alias_argv(alias))
        assert json.loads(result.stdout) == json.loads(expected.stdout)
