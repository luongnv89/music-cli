"""Shell completion for Bash, Zsh and Fish, as documented in the README (#205)."""

from pathlib import Path

import pytest
from click.testing import CliRunner

from music_cli.cli import main

README = Path(__file__).resolve().parent.parent / "README.md"

# Marker each shell's generated script must contain to register completion.
SOURCE_MARKERS = {
    "bash": "complete -o nosort -F _{name}_completion {prog}",
    "zsh": "compdef _{name}_completion {prog}",
    "fish": "complete --no-files --command {prog}",
}

PROGS = {"mc": ("_MC_COMPLETE", "mc"), "music-cli": ("_MUSIC_CLI_COMPLETE", "music_cli")}


@pytest.fixture
def runner():
    return CliRunner()


def _complete(runner, env, prog="mc"):
    var, _ = PROGS[prog]
    result = runner.invoke(main, [], prog_name=prog, env={var: env.pop("mode"), **env})
    assert result.exit_code == 0, result.output
    return result.output


@pytest.mark.parametrize("prog", sorted(PROGS))
@pytest.mark.parametrize("shell", sorted(SOURCE_MARKERS))
def test_completion_script_generates(runner, shell, prog):
    """`_MC_COMPLETE=<shell>_source mc` prints a script that registers the command."""
    _, name = PROGS[prog]
    output = _complete(runner, {"mode": f"{shell}_source"}, prog)
    assert SOURCE_MARKERS[shell].format(name=name, prog=prog) in output


def test_bash_completes_subcommands(runner):
    output = _complete(
        runner, {"mode": "bash_complete", "COMP_WORDS": "mc radio ", "COMP_CWORD": "2"}
    )
    values = {line.split(",", 1)[1] for line in output.splitlines() if line.startswith("plain,")}
    assert {"add", "list", "play", "remove", "update"} <= values


def test_bash_completes_option_choices(runner):
    output = _complete(
        runner, {"mode": "bash_complete", "COMP_WORDS": "mc --format ", "COMP_CWORD": "2"}
    )
    assert output.splitlines() == ["plain,text", "plain,json"]


def test_completion_hides_aliases(runner):
    """Hidden aliases still run but are not offered as completions."""
    output = _complete(runner, {"mode": "bash_complete", "COMP_WORDS": "mc p", "COMP_CWORD": "1"})
    values = {line.split(",", 1)[1] for line in output.splitlines()}
    assert "play" in values
    assert "pp" not in values


def test_zsh_and_fish_complete_with_descriptions(runner):
    zsh = _complete(runner, {"mode": "zsh_complete", "COMP_WORDS": "mc st", "COMP_CWORD": "1"})
    assert zsh.splitlines()[:2] == ["plain", "status"]
    fish = _complete(runner, {"mode": "fish_complete", "COMP_WORDS": "mc st", "COMP_CWORD": "st"})
    assert any(line.startswith("plain,stop\t") for line in fish.splitlines())


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_readme_documents_each_shell(shell):
    text = README.read_text(encoding="utf-8")
    assert "### Shell Completion" in text
    assert f"_MC_COMPLETE={shell}_source mc" in text
    assert "_MUSIC_CLI_COMPLETE" in text
