"""Help output: purpose sections, descriptions, aliases and terminal width (#191)."""

import click
import pytest
from click.testing import CliRunner

from music_cli import __version__
from music_cli.cli import main
from music_cli.cli.app import ROOT_HELP_EXAMPLES, ROOT_HELP_SECTIONS
from music_cli.cli.common import HELP_MAX_WIDTH, AliasedGroup, HelpContext, help_width

SECTION_TITLES = ["Playback", "Discover", "Create", "System"]


@pytest.fixture
def runner():
    return CliRunner()


def _walk(cmd, path):
    """Yield (path, command) for *cmd* and every visible command below it."""
    yield path, cmd
    if isinstance(cmd, click.Group):
        ctx = click.Context(cmd, info_name=path[-1])
        for name in cmd.list_commands(ctx):
            sub = cmd.get_command(ctx, name)
            if sub is not None and not sub.hidden:
                yield from _walk(sub, [*path, name])


TREE = list(_walk(main, ["mc"]))
TREE_IDS = [" ".join(path) for path, _ in TREE]


def _root_commands():
    ctx = click.Context(main, info_name="mc")
    return [n for n in main.list_commands(ctx) if not main.get_command(ctx, n).hidden]


def _sections(output):
    """Map each top-level section heading in *output* to its entry names."""
    sections, current = {}, None
    for line in output.splitlines():
        if line and not line.startswith(" ") and line.endswith(":"):
            current = sections.setdefault(line[:-1], [])
        elif current is not None and line.startswith("  ") and not line.startswith("   "):
            current.append(line.split()[0])
    return sections


class TestRootSections:
    def test_sections_in_order_after_options(self, runner):
        result = runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        headings = [h for h in _sections(result.output) if h != "Usage"]
        assert headings == ["Examples", "Options", *SECTION_TITLES]

    def test_sections_hold_their_commands(self, runner):
        result = runner.invoke(main, ["--help"])
        sections = _sections(result.output)
        for title, names in ROOT_HELP_SECTIONS:
            assert sections[title] == list(names)

    def test_every_root_command_in_exactly_one_section(self):
        mapped = [n for _, names in ROOT_HELP_SECTIONS for n in names]
        assert len(mapped) == len(set(mapped))
        assert sorted(mapped) == sorted(_root_commands())

    def test_no_flat_commands_section_at_root(self, runner):
        result = runner.invoke(main, ["--help"])
        assert "Commands:" not in result.output
        assert "Other:" not in result.output

    def test_examples_shown_and_runnable_commands(self, runner):
        result = runner.invoke(main, ["--help"])
        examples = _sections(result.output)["Examples"]
        assert examples == ["mc"] * len(ROOT_HELP_EXAMPLES)
        for line, description in ROOT_HELP_EXAMPLES:
            assert line in result.output
            assert description in result.output
            word = line.split()[1]
            assert word == "COMMAND" or word in _root_commands()

    def test_aliases_stay_hidden(self, runner):
        result = runner.invoke(main, ["--help"])
        listed = {n for names in _sections(result.output).values() for n in names}
        assert not listed & set(main._aliases)

    def test_unmapped_command_listed_under_other(self):
        group = AliasedGroup(name="g", sections=[("First", ["a"])])
        group.add_command(click.Command("a", help="A."))
        group.add_command(click.Command("b", help="B."))
        ctx = HelpContext(group, info_name="g", terminal_width=78)
        sections = _sections(group.get_help(ctx))
        assert sections["First"] == ["a"]
        assert sections["Other"] == ["b"]

    def test_subgroups_keep_a_flat_commands_section(self, runner):
        result = runner.invoke(main, ["yt", "--help"])
        assert result.exit_code == 0
        assert _sections(result.output)["Commands"] == ["clear", "list", "play", "remove"]


class TestDescriptions:
    @pytest.mark.parametrize("path,cmd", TREE, ids=TREE_IDS)
    def test_command_has_description(self, path, cmd):
        assert (cmd.help or cmd.short_help or "").strip(), f"{' '.join(path)} has no help"

    @pytest.mark.parametrize("path,cmd", TREE, ids=TREE_IDS)
    def test_options_have_descriptions(self, path, cmd):
        for param in cmd.params:
            if isinstance(param, click.Option) and not param.hidden:
                assert param.help, f"{' '.join(path)} {param.opts} has no help"

    @pytest.mark.parametrize("sub", ["list", "play", "remove", "clear"])
    def test_yt_subcommands_described_in_group_help(self, runner, sub):
        result = runner.invoke(main, ["yt", "--help"])
        line = next(ln for ln in result.output.splitlines() if ln.split()[:1] == [sub])
        assert len(line.split()) > 1, f"yt {sub} is listed without a description"


class TestHelpFlags:
    @pytest.mark.parametrize("path,cmd", TREE, ids=TREE_IDS)
    @pytest.mark.parametrize("flag", ["-h", "--help"])
    def test_help_exits_zero(self, runner, path, cmd, flag):
        result = runner.invoke(main, [*path[1:], flag], prog_name="mc")
        assert result.exit_code == 0, result.output
        assert result.output.startswith(f"Usage: {' '.join(path)}")

    @pytest.mark.parametrize("path,cmd", TREE, ids=TREE_IDS)
    def test_short_and_long_help_match(self, runner, path, cmd):
        short = runner.invoke(main, [*path[1:], "-h"])
        long = runner.invoke(main, [*path[1:], "--help"])
        assert short.output == long.output

    def test_help_works_with_format_json(self, runner):
        result = runner.invoke(main, ["--format", "json", "yt", "list", "--help"])
        assert result.exit_code == 0

    def test_version(self, runner):
        result = runner.invoke(main, ["--version"])
        assert result.exit_code == 0
        assert __version__ in result.output


ROOT_ALIASES = sorted(main._aliases.items())


class TestAliases:
    @pytest.mark.parametrize("alias,target", ROOT_ALIASES)
    def test_alias_help_matches_target(self, runner, alias, target):
        alias_result = runner.invoke(main, [alias, "--help"])
        target_result = runner.invoke(main, [target, "--help"])
        assert alias_result.exit_code == 0
        assert alias_result.output.splitlines()[1:] == target_result.output.splitlines()[1:]

    @pytest.mark.parametrize(
        "args",
        [
            ["yt", "cached", "--help"],
            ["ai", "models", "--help"],
            ["ai", "model", "set-default", "-h"],
        ],
    )
    def test_nested_aliases_resolve(self, runner, args):
        assert runner.invoke(main, args).exit_code == 0


class TestTerminalWidth:
    @pytest.mark.parametrize("columns", [40, 24])
    def test_root_help_fits(self, runner, columns):
        result = runner.invoke(main, ["--help"], env={"COLUMNS": str(columns)})
        assert result.exit_code == 0
        too_wide = [ln for ln in result.output.splitlines() if len(ln) > columns]
        assert not too_wide
        for title in SECTION_TITLES:
            assert f"{title}:" in result.output

    @pytest.mark.parametrize("columns", [40, 24])
    def test_narrow_help_keeps_full_descriptions(self, runner, columns):
        result = runner.invoke(main, ["--help"], env={"COLUMNS": str(columns)})
        words = " ".join(result.output.split())
        assert "List available moods, or play a mood directly." in words
        assert "Manage cloud provider credentials and services." in words

    def test_narrow_help_stacks_descriptions(self, runner):
        result = runner.invoke(main, ["--help"], env={"COLUMNS": "24"})
        lines = result.output.splitlines()
        assert lines[lines.index("  play") + 1] == "      Start playing"

    def test_wide_terminal_capped_at_click_default(self, runner):
        result = runner.invoke(main, ["--help"], env={"COLUMNS": "200"})
        assert max(len(ln) for ln in result.output.splitlines()) <= HELP_MAX_WIDTH

    def test_subcommand_help_uses_terminal_width(self, runner):
        wide = runner.invoke(main, ["cloud", "smoke", "--help"], env={"COLUMNS": "120"})
        narrow = runner.invoke(main, ["cloud", "smoke", "--help"], env={"COLUMNS": "40"})
        assert len(narrow.output.splitlines()) > len(wide.output.splitlines())

    @pytest.mark.parametrize("columns,expected", [("40", 38), ("24", 22), ("200", 78), ("", 78)])
    def test_help_width(self, monkeypatch, columns, expected):
        monkeypatch.setenv("COLUMNS", columns)
        assert help_width() == expected

    def test_explicit_terminal_width_wins(self, monkeypatch):
        monkeypatch.setenv("COLUMNS", "24")
        ctx = HelpContext(main, info_name="mc", terminal_width=60)
        assert ctx.make_formatter().width == 60
