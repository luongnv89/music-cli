"""`mc radio` and `mc mood` browsing (#193).

Station lists keep their categories, the original indices and complete
names; a terminal gets several columns only when every name fits. The mood
list reflows on a terminal and is unchanged on a pipe. Add, remove and update
keep their confirmations, choices, merge default and backup. Every CLI test
runs against its own config directory, never the suite's shared one.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from click.testing import CliRunner
from rich.cells import cell_len

import music_cli.config as config_module
from music_cli.cli import app as app_mod
from music_cli.cli import main
from music_cli.cli.render import render_text
from music_cli.cli.stations import (
    FlowGrid,
    build_mood_list,
    build_station_list,
    columns_that_fit,
    group_by_category,
)
from music_cli.cli.style import ColorTier, TerminalCaps
from music_cli.context.mood import MoodContext

ANSI = re.compile(r"\x1b\[[0-9;]*m")
MOODS = ["happy", "sad", "excited", "focus", "relaxed", "energetic", "melancholic", "peaceful"]
LONG_A = "Radio Paradise Main Mix Commercial Free Eclectic Alpha"
LONG_B = "Radio Paradise Main Mix Commercial Free Eclectic Beta"
CJK = ["東京ジャズ放送局", "서울 클래식 라디오", "Rádio Clube Português", "Ελληνικό Ραδιόφωνο"]


def caps(width: int) -> TerminalCaps:
    return TerminalCaps(ColorTier.MONO, unicode=True, width=width, is_tty=True)


def station(index: int, name: str, category: str = "Mixed") -> dict:
    return {
        "index": index,
        "name": name,
        "url": f"https://example.com/{index}",
        "category": category,
    }


def lines_of(text: str) -> list[str]:
    return ANSI.sub("", text).splitlines()


def assert_fits(text: str, width: int) -> None:
    for line in lines_of(text):
        assert cell_len(line) <= width, f"{line!r} is wider than {width}"


def unwrap(text: str, index: int) -> str:
    """The name of station *index*, rejoined when it wraps over several rows."""
    rows = lines_of(text)
    for n, row in enumerate(rows):
        found = re.search(rf"(?<![0-9]){index}\. ", row)
        if found:
            start = found.end()
            pieces = [re.split(r" {3,}", row[start:])[0]]  # stop at the next cell
            for follow in rows[n + 1 :]:
                if not follow.strip() or follow[:start].strip():
                    break
                pieces.append(follow[start:])
            return " ".join(piece.strip() for piece in pieces)
    raise AssertionError(f"station {index} not found")


# ---------------------------------------------------------------------------
# Renderer
# ---------------------------------------------------------------------------


class TestStationGrid:
    def test_categories_kept_in_first_seen_order(self) -> None:
        stations = [station(1, "A", "Jazz"), station(2, "B", "Rock"), station(3, "C", "Jazz")]
        assert list(group_by_category(stations)) == ["Jazz", "Rock"]
        out = render_text(build_station_list(stations, "radios.txt"), caps(80))
        assert out.index("Jazz") < out.index("Rock")
        assert "Jazz  2" in out and "Rock  1" in out

    @pytest.mark.parametrize("width", [20, 40, 60, 120])
    def test_identical_prefix_names_are_complete(self, width: int) -> None:
        stations = [station(1, LONG_A), station(2, LONG_B)]
        out = render_text(build_station_list(stations, "radios.txt"), caps(width))
        assert_fits(out, width)
        assert unwrap(out, 1) == LONG_A
        assert unwrap(out, 2) == LONG_B

    def test_multiple_columns_only_when_names_fit(self) -> None:
        stations = [station(i, f"Station {i}") for i in range(1, 7)]
        wide = lines_of(render_text(build_station_list(stations, "r"), caps(120)))
        assert any("1. Station 1" in row and "2. Station 2" in row for row in wide)
        narrow = lines_of(render_text(build_station_list(stations, "r"), caps(20)))
        for i in range(1, 7):
            assert sum(f"{i}. Station {i}" in row for row in narrow) == 1
            assert not any(f"{i}. " in row and f"{i + 1}. " in row for row in narrow)

    def test_long_name_forces_one_column(self) -> None:
        stations = [station(1, "Short"), station(2, "S" * 70)]
        out = lines_of(render_text(build_station_list(stations, "r"), caps(80)))
        assert not any("1. Short" in row and "2. " in row for row in out)
        assert any(row.endswith("2. " + "S" * 70) for row in out)

    def test_wide_characters_are_measured_in_cells(self) -> None:
        # Ten CJK characters are 20 cells: len() would fit two columns in 40.
        name = "東京" * 5
        stations = [station(1, name), station(2, name)]
        out = render_text(build_station_list(stations, "r"), caps(40))
        assert_fits(out, 40)
        assert not any("1. " in row and "2. " in row for row in lines_of(out))

    @pytest.mark.parametrize("width", [20, 50, 100])
    def test_international_names_complete_and_fit(self, width: int) -> None:
        stations = [station(i, name) for i, name in enumerate(CJK, start=1)]
        out = render_text(build_station_list(stations, "r"), caps(width))
        assert_fits(out, width)
        flat = "".join(row.replace(" ", "") for row in lines_of(out))
        for name in CJK:
            assert name.replace(" ", "") in flat

    def test_large_indices_right_aligned(self) -> None:
        stations = [station(7, "Seven"), station(99, "Ninety-nine"), station(1234, "Big")]
        out = lines_of(render_text(build_station_list(stations, "r"), caps(20)))
        assert "     7. Seven" in out
        assert "    99. Ninety-nine" in out
        assert "  1234. Big" in out

    def test_names_are_literal_not_markup(self) -> None:
        out = render_text(build_station_list([station(1, "DEF CON [bold]Radio[/]")], "r"), caps(80))
        assert "DEF CON [bold]Radio[/]" in out

    def test_empty_list_offers_actions(self) -> None:
        out = render_text(build_station_list([], "/cfg/radios.txt"), caps(80))
        assert "No stations configured" in out
        assert "/cfg/radios.txt" in out
        assert "mc radio add" in out and "mc radio update" in out

    def test_columns_that_fit(self) -> None:
        assert columns_that_fit(10, 8, 80) == 6
        assert columns_that_fit(10, 3, 80) == 3
        assert columns_that_fit(50, 8, 80) == 1
        assert columns_that_fit(10, 1, 80) == 1

    @pytest.mark.parametrize("width", [30, 80])
    def test_no_trailing_spaces(self, width: int) -> None:
        stations = [station(1, "A"), station(2, "Bbbbbbbb"), station(3, LONG_A)]
        out = render_text(build_station_list(stations, "r"), caps(width))
        assert all(row == row.rstrip() for row in lines_of(out))
        assert unwrap(out, 3) == LONG_A

    def test_empty_grid_renders_nothing(self) -> None:
        assert render_text(FlowGrid([]), caps(40)) == ""


class TestMoodGrid:
    def test_moods_are_the_eight_ids(self) -> None:
        assert MoodContext.get_all_moods() == MOODS

    @pytest.mark.parametrize("width", [20, 40, 80, 120])
    def test_all_moods_reflow_and_fit(self, width: int) -> None:
        out = render_text(build_mood_list(MOODS), caps(width))
        assert_fits(out, width)
        rows = [row for row in lines_of(out) if any(m in row.split() for m in MOODS)]
        assert sorted(word for row in rows for word in row.split()) == sorted(MOODS)
        assert len(rows) == -(-8 // columns_that_fit(len("melancholic"), 8, width - 2))

    def test_wide_terminal_uses_fewer_rows(self) -> None:
        wide = lines_of(render_text(build_mood_list(MOODS), caps(120)))
        assert any(all(m in row for m in MOODS) for row in wide)
        assert "Available moods:" in wide

    def test_actions_offered(self) -> None:
        out = render_text(build_mood_list(MOODS), caps(80))
        assert "mc mood <mood>" in out and "mc play --mood <mood>" in out

    def test_empty_moods_offer_an_action(self) -> None:
        out = render_text(build_mood_list([]), caps(80))
        assert "No moods available." in out and "mc play" in out


# ---------------------------------------------------------------------------
# Commands, on an isolated config
# ---------------------------------------------------------------------------


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_mod, "_update_checked", True)
    for name in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM", "COLORTERM"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A Config in a per-test home, so writes never reach the shared one."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    config_module._config = None
    config = config_module.get_config()
    assert str(config.radios_file).startswith(str(tmp_path))
    yield config
    config_module._config = None


def write_radios(config, text: str) -> None:
    config.radios_file.write_text(text, encoding="utf-8")
    config._radios_cache = None  # never reuse a parse from the same mtime tick


def tty(monkeypatch: pytest.MonkeyPatch, columns: int) -> None:
    monkeypatch.setattr("music_cli.cli.style._is_tty", lambda stream: True)
    monkeypatch.setenv("COLUMNS", str(columns))


SAMPLE = f"""# Chill
{LONG_A}|https://a.example
{LONG_B}|https://b.example
# 日本
{CJK[0]}|https://jp.example
"""


class TestRadioList:
    def test_pipe_lists_full_names_by_category(self, runner, cfg) -> None:
        write_radios(cfg, SAMPLE)
        result = runner.invoke(main, ["radio", "list"])
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == [
            "Available radio stations:",
            "",
            "  [Chill]",
            f"    1. {LONG_A}",
            f"    2. {LONG_B}",
            "",
            "  [日本]",
            f"    3. {CJK[0]}",
            "",
            "Total: 3 station(s)",
            "Play with: mc radio play <number>",
        ]

    def test_pipe_bundled_list_keeps_every_name(self, runner, cfg) -> None:
        result = runner.invoke(main, ["radio"])
        assert result.exit_code == 0
        stations = cfg.get_radios_categorized()
        assert len(stations) >= 100
        for s in stations:
            assert f"{s['index']:>3}. {s['name']}" in result.stdout
        assert f"Total: {len(stations)} station(s)" in result.stdout

    @pytest.mark.parametrize("columns", [40, 80, 160])
    def test_terminal_grid_fits_and_keeps_names(self, runner, cfg, monkeypatch, columns) -> None:
        tty(monkeypatch, columns)
        result = runner.invoke(main, ["radio", "list"])
        assert result.exit_code == 0, result.output
        assert_fits(result.stdout, columns)
        flat = " ".join(lines_of(result.stdout))
        for s in cfg.get_radios_categorized():
            assert f"{s['index']}." in flat
            if cell_len(s["name"]) < columns - 8:
                assert s["name"] in flat
        assert "Illinois Street Lounge [SomaFM]" in flat

    def test_terminal_long_names_wrap_complete(self, runner, cfg, monkeypatch) -> None:
        write_radios(cfg, SAMPLE)
        tty(monkeypatch, 30)
        result = runner.invoke(main, ["radio", "list"])
        assert unwrap(result.stdout, 1) == LONG_A
        assert unwrap(result.stdout, 2) == LONG_B

    def test_empty_pipe_message_unchanged(self, runner, cfg) -> None:
        write_radios(cfg, "")
        result = runner.invoke(main, ["radio", "list"])
        assert result.exit_code == 0
        assert result.stdout == (
            f"No stations configured. Add stations to: {cfg.radios_file}\nOr run: mc radio add\n"
        )

    def test_empty_terminal_offers_actions(self, runner, cfg, monkeypatch) -> None:
        write_radios(cfg, "# nothing yet\n")
        tty(monkeypatch, 80)
        result = runner.invoke(main, ["radio", "list"])
        assert result.exit_code == 0
        out = ANSI.sub("", result.stdout)
        assert "No stations configured" in out
        assert "mc radio add" in out and "mc radio update" in out


class TestRadioActions:
    def test_play_empty_suggests_actions(self, runner, cfg) -> None:
        write_radios(cfg, "")
        result = runner.invoke(main, ["radio", "play", "1"])
        assert result.exit_code == 1
        assert "No radio stations configured." in result.stderr
        assert "mc radio add" in result.stderr and "mc radio update" in result.stderr

    def test_play_invalid_points_to_list(self, runner, cfg) -> None:
        write_radios(cfg, SAMPLE)
        result = runner.invoke(main, ["radio", "play", "9"])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Error: Invalid station number. Choose between 1 and 3." in result.stderr
        assert "mc radio list" in result.stderr

    def test_remove_cancel_keeps_file(self, runner, cfg) -> None:
        write_radios(cfg, SAMPLE)
        result = runner.invoke(main, ["radio", "remove", "2"], input="n\n")
        assert result.exit_code == 0
        assert f"Station #2: {LONG_B}" in result.stdout
        assert "Remove this station?" in result.stderr
        assert "Cancelled." in result.stderr and "Cancelled." not in result.stdout
        assert cfg.radios_file.read_text(encoding="utf-8") == SAMPLE

    def test_remove_default_is_no(self, runner, cfg) -> None:
        write_radios(cfg, SAMPLE)
        result = runner.invoke(main, ["radio", "remove", "1"], input="\n")
        assert result.exit_code == 0
        assert cfg.radios_file.read_text(encoding="utf-8") == SAMPLE

    def test_remove_confirmed(self, runner, cfg) -> None:
        write_radios(cfg, SAMPLE)
        result = runner.invoke(main, ["radio", "remove", "2"], input="y\n")
        assert result.exit_code == 0
        assert f"Removed: {LONG_B}" in result.stdout
        assert LONG_B not in cfg.radios_file.read_text(encoding="utf-8")

    def test_remove_empty_suggests_actions(self, runner, cfg) -> None:
        write_radios(cfg, "")
        result = runner.invoke(main, ["radio", "remove", "1"])
        assert result.exit_code == 1
        assert "No radio stations to remove." in result.stderr
        assert "mc radio add" in result.stderr

    def test_add_cancelled_keeps_file(self, runner, cfg) -> None:
        write_radios(cfg, SAMPLE)
        result = runner.invoke(main, ["radio", "add"], input="Odd\nftp://x\nn\n")
        assert result.exit_code == 0
        assert "Cancelled." in result.stderr
        assert cfg.radios_file.read_text(encoding="utf-8") == SAMPLE

    def test_add_appends_with_next_index(self, runner, cfg) -> None:
        write_radios(cfg, SAMPLE)
        result = runner.invoke(main, ["radio", "add"], input="新しい局\nhttps://n.example\n")
        assert result.exit_code == 0
        assert "Added: 新しい局" in result.stdout
        assert "Station #4 in your list" in result.stdout


class TestRadiosEncoding:
    def test_utf8_names_round_trip_under_any_locale(self, cfg, monkeypatch) -> None:
        monkeypatch.setattr(config_module.locale, "getencoding", lambda: "cp1252")
        write_radios(cfg, SAMPLE)
        cfg.add_radio(CJK[1], "https://kr.example")
        assert cfg.get_radios()[-2:] == [
            (CJK[0], "https://jp.example"),
            (CJK[1], "https://kr.example"),
        ]
        assert cfg.remove_radio(4) == (CJK[1], "https://kr.example")
        assert cfg.radios_file.read_text(encoding="utf-8") == SAMPLE

    def test_legacy_locale_encoded_file_still_reads(self, cfg, monkeypatch) -> None:
        monkeypatch.setattr(config_module.locale, "getencoding", lambda: "cp1252")
        cfg.radios_file.write_bytes(f"# Mix\n{CJK[2]}|https://pt.example\n".encode("cp1252"))
        cfg._radios_cache = None
        assert cfg.get_radios() == [(CJK[2], "https://pt.example")]
        assert cfg.get_radios_categorized()[0]["name"] == CJK[2]

    def test_legacy_file_converted_before_utf8_appends(self, cfg, monkeypatch) -> None:
        monkeypatch.setattr(config_module.locale, "getencoding", lambda: "cp1252")
        cfg.radios_file.write_bytes("# Mix\nCafé FM|https://cafe.example\n".encode("cp1252"))
        cfg._radios_cache = None
        cfg.add_radio(CJK[0], "https://jp.example")
        cfg.add_radio("Señal Radio", "https://es.example")
        assert cfg.get_radios() == [
            ("Café FM", "https://cafe.example"),
            (CJK[0], "https://jp.example"),
            ("Señal Radio", "https://es.example"),
        ]
        assert cfg.remove_radio(2) == (CJK[0], "https://jp.example")
        assert cfg.radios_file.read_text(encoding="utf-8") == (
            "# Mix\nCafé FM|https://cafe.example\nSeñal Radio|https://es.example\n"
        )
        assert cfg.get_radios() == [
            ("Café FM", "https://cafe.example"),
            ("Señal Radio", "https://es.example"),
        ]

    def test_legacy_file_converted_before_merge(self, cfg, monkeypatch) -> None:
        monkeypatch.setattr(config_module.locale, "getencoding", lambda: "cp1252")
        cfg.radios_file.write_bytes("# Mix\nCafé FM|https://cafe.example\n".encode("cp1252"))
        cfg._radios_cache = None
        assert cfg.merge_radios() > 0
        text = cfg.radios_file.read_text(encoding="utf-8")
        assert text.startswith("# Mix\nCafé FM|https://cafe.example\n")
        assert cfg.get_radios()[0] == ("Café FM", "https://cafe.example")

    def test_legacy_file_still_reads_when_rewrite_fails(self, cfg, monkeypatch) -> None:
        monkeypatch.setattr(config_module.locale, "getencoding", lambda: "cp1252")
        legacy = "# Mix\nCafé FM|https://cafe.example\n".encode("cp1252")
        cfg.radios_file.write_bytes(legacy)
        cfg._radios_cache = None

        def read_only(self, *args, **kwargs):
            raise PermissionError("read-only")

        monkeypatch.setattr(Path, "write_text", read_only)
        assert cfg.get_radios() == [("Café FM", "https://cafe.example")]
        assert cfg.radios_file.read_bytes() == legacy

    def test_legacy_file_keeps_its_names_in_utf8_mode(self, cfg, monkeypatch) -> None:
        """In UTF-8 mode the preferred encoding is UTF-8 on a cp1252 machine (#216)."""
        monkeypatch.setattr(config_module.locale, "getpreferredencoding", lambda *a: "utf-8")
        monkeypatch.setattr(config_module.locale, "getencoding", lambda: "cp1252")
        cfg.radios_file.write_bytes("# Mix\nCafé FM|https://cafe.example\n".encode("cp1252"))
        cfg._radios_cache = None
        assert cfg.get_radios_categorized()[0]["name"] == "Café FM"
        assert cfg.get_radios() == [("Café FM", "https://cafe.example")]
        assert (
            cfg.radios_file.read_text(encoding="utf-8") == "# Mix\nCafé FM|https://cafe.example\n"
        )

    @pytest.mark.parametrize("locale_encoding", ["utf-8", "no-such-codec"])
    def test_undecodable_file_is_read_but_not_rewritten(
        self, cfg, monkeypatch, locale_encoding
    ) -> None:
        monkeypatch.setattr(config_module.locale, "getencoding", lambda: locale_encoding)
        broken = "# Mix\nCafé FM|https://cafe.example\n".encode("cp1252")
        cfg.radios_file.write_bytes(broken)
        cfg._radios_cache = None
        assert cfg.get_radios() == [("Caf\N{REPLACEMENT CHARACTER} FM", "https://cafe.example")]
        assert cfg.radios_file.read_bytes() == broken
        cfg.add_radio(CJK[0], "https://jp.example")
        assert cfg.get_radios()[-1] == (CJK[0], "https://jp.example")
        assert cfg.radios_file.read_bytes().startswith(broken)


class TestRadioUpdate:
    OLD = "# Mine\nMy Station|https://mine.example\n"

    def run(self, runner, answer: str):
        return runner.invoke(main, ["radio", "update"], input=answer)

    def test_choices_offered_on_stderr_prompt(self, runner, cfg) -> None:
        write_radios(cfg, self.OLD)
        result = self.run(runner, "k\n")
        assert "[M] Merge" in result.stdout and "[O] Overwrite" in result.stdout
        assert "[K] Keep" in result.stdout
        assert "Your choice" in result.stderr and "Your choice" not in result.stdout

    def test_default_merges(self, runner, cfg) -> None:
        write_radios(cfg, self.OLD)
        new = len(cfg.get_new_default_stations())
        result = self.run(runner, "\n")
        assert result.exit_code == 0, result.output
        assert f"Added {new} new station(s)" in result.stdout
        text = cfg.radios_file.read_text(encoding="utf-8")
        assert text.startswith(self.OLD)
        assert cfg.get_new_default_stations() == []
        assert not cfg.backup_radios_path().exists()

    def test_overwrite_backs_up(self, runner, cfg) -> None:
        write_radios(cfg, self.OLD)
        result = self.run(runner, "O\n")
        assert result.exit_code == 0, result.output
        backup = cfg.backup_radios_path()
        assert f"backed up to: {backup}" in result.stdout
        assert backup.read_text(encoding="utf-8") == self.OLD
        assert cfg.radios_file.read_text(encoding="utf-8") == cfg.DEFAULT_RADIOS

    def test_keep_changes_nothing(self, runner, cfg) -> None:
        write_radios(cfg, self.OLD)
        result = self.run(runner, "k\n")
        assert result.exit_code == 0
        assert "Kept your existing radio stations unchanged" in result.stdout
        assert cfg.radios_file.read_text(encoding="utf-8") == self.OLD
        assert not cfg.backup_radios_path().exists()

    def test_invalid_choice_reprompts(self, runner, cfg) -> None:
        write_radios(cfg, self.OLD)
        result = self.run(runner, "x\nk\n")
        assert result.exit_code == 0
        assert cfg.radios_file.read_text(encoding="utf-8") == self.OLD

    def test_up_to_date(self, runner, cfg) -> None:
        result = self.run(runner, "")
        assert result.exit_code == 0
        assert "up to date" in result.stdout


class TestMoodCommand:
    def test_pipe_output_unchanged(self, runner) -> None:
        result = runner.invoke(main, ["mood"])
        assert result.exit_code == 0
        assert result.stdout == (
            "Available moods:\n"
            + "".join(f"  - {m}\n" for m in MOODS)
            + "\nPlay directly: mc mood <mood>\nOr use with: mc play --mood <mood>\n"
        )

    @pytest.mark.parametrize("columns", [20, 80])
    def test_terminal_reflows(self, runner, monkeypatch, columns) -> None:
        tty(monkeypatch, columns)
        result = runner.invoke(main, ["moods"])
        assert result.exit_code == 0
        assert_fits(result.stdout, columns)
        words = ANSI.sub("", result.stdout).split()
        assert all(m in words for m in MOODS)
        assert "Available moods:" in result.stdout
