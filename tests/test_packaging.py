"""Wheel distribution and isolated installation checks (#206).

Two layers:

* **Always on, offline.** Build the wheel from a clean copy of the sources
  (``pyproject.toml``, ``README.md``, ``LICENSE`` and ``music_cli/``), so a stale
  ``build/`` or ``*.egg-info`` in the checkout cannot leak into it, then check
  what it ships: every module, nothing else, both console scripts, and metadata
  that matches ``pyproject.toml``.
* **Opt-in, needs a package index** (``MC_TEST_WHEEL_INSTALL=1``). Install the
  wheel with its declared runtime dependencies into a fresh virtual environment
  and run the installed ``mc`` and ``music-cli`` commands from outside the
  checkout: versions, grouped help, every command group's help, the help
  examples that need no daemon, output formats, ``MC_FORMAT``/``MC_THEME`` and
  shell completion scripts.

``MC_TEST_WHEEL=<path>`` checks that wheel instead of building one (CI passes
the ``dist/*.whl`` that ``python -m build`` produced). The module imports only
the standard library, so it also runs with ``--noconftest`` where
``music_cli`` is not installed, as in the CI build job.
"""

from __future__ import annotations

import configparser
import importlib.metadata
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tomllib
import zipfile
from collections.abc import Iterator
from email.parser import Parser
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "music_cli"
ENTRY_POINT = "music_cli.cli:main"
PROGS = ("mc", "music-cli")

# Command groups shown by `mc --help`; each `-h` imports its module. The demos
# below avoid commands that start the daemon (bare `mc`, `status`, `history`, ...).
COMMANDS = (
    "play",
    "pause",
    "resume",
    "next",
    "stop",
    "status",
    "vol",
    "radio",
    "mood",
    "history",
    "yt",
    "ai",
    "studio",
    "cloud",
    "config",
    "daemon",
)

# Marker each shell's completion script must contain (as in test_shell_completion.py).
COMPLETION = {
    "mc": ("_MC_COMPLETE", "mc"),
    "music-cli": ("_MUSIC_CLI_COMPLETE", "music_cli"),
}
SOURCE_MARKERS = {
    "bash": "complete -o nosort -F _{name}_completion {prog}",
    "zsh": "compdef _{name}_completion {prog}",
    "fish": "complete --no-files --command {prog}",
}

# Settings that would change what the installed CLI prints or imports.
SCRUBBED_ENV = (
    "PYTHONPATH",
    "PYTHONHOME",
    "PYTHONSTARTUP",
    "VIRTUAL_ENV",
    "MC_FORMAT",
    "MC_THEME",
    "NO_COLOR",
    "FORCE_COLOR",
    "COLUMNS",
    "LINES",
    "TERM",
    "_MC_COMPLETE",
    "_MUSIC_CLI_COMPLETE",
)


def _pyproject() -> dict:
    with (REPO_ROOT / "pyproject.toml").open("rb") as f:
        return tomllib.load(f)


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


def _setuptools_floor(requires: list[str]) -> tuple[int, ...]:
    for req in requires:
        match = re.fullmatch(r"setuptools\s*>=\s*([\d.]+)", req.strip())
        if match:
            return _version_tuple(match.group(1))
    raise AssertionError(f"no setuptools>= floor in build-system.requires: {requires}")


def _normalize_requirement(req: str) -> tuple[str, frozenset[str], str]:
    """Name, specifier set and marker, so `a<6,>=5` equals `a>=5,<6`."""
    spec, _, marker = req.partition(";")
    spec = re.sub(r"\s+", "", spec)
    match = re.match(r"[A-Za-z0-9._-]+", spec)
    assert match, f"cannot parse requirement: {req}"
    name = match.group(0)
    clauses = frozenset(c for c in spec[len(name) :].split(",") if c)
    marker = re.sub(r"\s+", " ", marker.replace("'", '"')).strip()
    return re.sub(r"[-_.]+", "-", name).lower(), clauses, marker


def _build_wheel(out_dir: Path) -> Path:
    """Build the wheel offline from a clean copy of the sources."""
    for module in ("pip", "setuptools"):
        if importlib.util.find_spec(module) is None:
            pytest.skip(f"{module} is not installed; set MC_TEST_WHEEL to a built wheel")
    floor = _setuptools_floor(_pyproject()["build-system"]["requires"])
    if _version_tuple(importlib.metadata.version("setuptools")) < floor:
        pytest.skip("installed setuptools is older than the build-system floor")

    src = out_dir / "src"
    src.mkdir()
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(REPO_ROOT / name, src / name)
    shutil.copytree(
        REPO_ROOT / PACKAGE,
        src / PACKAGE,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
    )
    dist = out_dir / "dist"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            str(src),
            "--no-deps",
            "--no-build-isolation",
            "--no-index",
            "--disable-pip-version-check",
            "--quiet",
            "--wheel-dir",
            str(dist),
        ],
        check=True,
        timeout=300,
        cwd=out_dir,
    )
    (wheel,) = dist.glob("*.whl")
    return wheel


@pytest.fixture(scope="module")
def wheel_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    given = os.environ.get("MC_TEST_WHEEL")
    if given:
        path = Path(given).resolve()
        assert path.is_file(), f"MC_TEST_WHEEL does not name a file: {given}"
        return path
    return _build_wheel(tmp_path_factory.mktemp("wheel-build"))


@pytest.fixture(scope="module")
def wheel_files(wheel_path: Path) -> list[str]:
    with zipfile.ZipFile(wheel_path) as zf:
        return zf.namelist()


@pytest.fixture(scope="module")
def dist_info(wheel_files: list[str]) -> str:
    (name,) = {f.split("/", 1)[0] for f in wheel_files if f.split("/", 1)[0].endswith(".dist-info")}
    return name


def _read(wheel_path: Path, member: str) -> str:
    with zipfile.ZipFile(wheel_path) as zf:
        return zf.read(member).decode("utf-8")


@pytest.fixture(scope="module")
def metadata(wheel_path: Path, dist_info: str):
    return Parser().parsestr(_read(wheel_path, f"{dist_info}/METADATA"))


# ---------------------------------------------------------------------------
# The built wheel (offline)
# ---------------------------------------------------------------------------


def test_build_backend_floor_supports_spdx_license() -> None:
    """`license = "MIT"` is a PEP 639 expression, which setuptools reads from 77.0."""
    pyproject = _pyproject()
    assert isinstance(pyproject["project"]["license"], str)
    assert _setuptools_floor(pyproject["build-system"]["requires"]) >= (77, 0)


def test_wheel_ships_every_module(wheel_files: list[str]) -> None:
    expected = {
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / PACKAGE).rglob("*.py")
        if "__pycache__" not in path.parts
    }
    missing = sorted(expected - set(wheel_files))
    assert not missing, f"modules missing from the wheel: {missing}"


def test_wheel_ships_nothing_else(wheel_files: list[str], dist_info: str) -> None:
    unexpected = [
        f
        for f in wheel_files
        if not f.startswith(f"{dist_info}/")
        and not (f.startswith(f"{PACKAGE}/") and f.endswith(".py"))
    ]
    assert not unexpected, f"unexpected files in the wheel: {unexpected}"


def test_wheel_declares_both_console_scripts(wheel_path: Path, dist_info: str) -> None:
    parser = configparser.ConfigParser()
    parser.read_string(_read(wheel_path, f"{dist_info}/entry_points.txt"))
    scripts = dict(parser["console_scripts"])
    assert scripts == dict.fromkeys(PROGS, ENTRY_POINT)
    assert scripts == _pyproject()["project"]["scripts"]


def test_wheel_metadata_matches_pyproject(metadata, wheel_files: list[str], dist_info: str) -> None:
    project = _pyproject()["project"]
    assert metadata["Name"] == project["name"]
    assert metadata["Version"] == project["version"]
    assert metadata["Requires-Python"] == project["requires-python"]
    assert metadata["License-Expression"] == project["license"]
    assert f"{dist_info}/licenses/LICENSE" in wheel_files

    runtime = [r for r in metadata.get_all("Requires-Dist") or [] if "extra ==" not in r]
    assert sorted(map(_normalize_requirement, runtime)) == sorted(
        map(_normalize_requirement, project["dependencies"])
    )


def test_wheel_version_matches_package_version(metadata) -> None:
    init = (REPO_ROOT / PACKAGE / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r"^__version__\s*=\s*[\"']([^\"']+)[\"']", init, re.MULTILINE)
    assert match, "music_cli/__init__.py defines no __version__"
    assert metadata["Version"] == match.group(1)


# ---------------------------------------------------------------------------
# The installed wheel (opt-in: MC_TEST_WHEEL_INSTALL=1, needs a package index)
# ---------------------------------------------------------------------------


class Installed:
    """A fresh virtual environment with the wheel and its runtime dependencies."""

    def __init__(self, root: Path) -> None:
        self.venv = root / "venv"
        self.home = root / "home"
        self.bin = self.venv / ("Scripts" if os.name == "nt" else "bin")
        self.env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_ENV}
        self.env.update(
            {
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "XDG_CONFIG_HOME": str(self.home / ".config"),
                "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
                "PYTHONIOENCODING": "utf-8",
                "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            }
        )

    def exe(self, name: str) -> str:
        path = shutil.which(name, path=str(self.bin))
        assert path, f"{name} is not installed in {self.bin}"
        return path

    def run(
        self, prog: str, *args: str, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.exe(prog), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.home,
            env={**self.env, **(env or {})},
            stdin=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )


@pytest.fixture(scope="module")
def installed(wheel_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Installed]:
    if os.environ.get("MC_TEST_WHEEL_INSTALL") != "1":
        pytest.skip("set MC_TEST_WHEEL_INSTALL=1 to install the wheel (needs a package index)")
    inst = Installed(tmp_path_factory.mktemp("wheel-install"))
    for path in (inst.home, inst.home / ".config", inst.home / "AppData" / "Local"):
        path.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-m", "venv", str(inst.venv)], check=True, timeout=300, env=inst.env
    )
    pip = [inst.exe("python"), "-m", "pip"]
    subprocess.run(
        [*pip, "install", "--quiet", str(wheel_path)], check=True, timeout=900, env=inst.env
    )
    subprocess.run([*pip, "check"], check=True, timeout=120, env=inst.env)
    yield inst
    # Every demo here must run without the daemon: commands such as `mc history`
    # or `mc status` start one, which would outlive the test run.
    pid_file = next(inst.home.rglob("music-cli.pid"), None)
    if pid_file is not None:
        pid = int(pid_file.read_text(encoding="utf-8").strip() or 0)
        if pid:
            os.kill(pid, signal.SIGTERM)
        pytest.fail(f"an installed-CLI demo started the daemon (pid {pid})")


def test_installed_package_is_the_wheel(installed: Installed, metadata) -> None:
    code = (
        "import importlib.metadata, music_cli; "
        "print(music_cli.__file__); print(importlib.metadata.version('coder-music-cli'))"
    )
    result = installed.run("python", "-I", "-c", code)
    assert result.returncode == 0, result.stderr
    module_file, version = result.stdout.splitlines()
    assert Path(module_file).resolve().is_relative_to(installed.venv.resolve())
    assert version == metadata["Version"]


@pytest.mark.parametrize("prog", PROGS)
def test_installed_version(installed: Installed, metadata, prog: str) -> None:
    result = installed.run(prog, "--version")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"{prog}, version {metadata['Version']}"


@pytest.mark.parametrize("prog", PROGS)
def test_installed_help_is_grouped(installed: Installed, prog: str) -> None:
    result = installed.run(prog, "--help")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(f"Usage: {prog} ")
    for heading in ("Examples:", "Options:", "Playback:", "Discover:", "Create:", "System:"):
        assert heading in result.stdout
    for command in COMMANDS:
        assert re.search(rf"^  {command}\s", result.stdout, re.MULTILINE), command


@pytest.mark.parametrize("command", COMMANDS)
def test_installed_command_help(installed: Installed, command: str) -> None:
    result = installed.run("mc", command, "-h")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(f"Usage: mc {command}")


def test_installed_mood_demo(installed: Installed) -> None:
    result = installed.run("mc", "mood")
    assert result.returncode == 0, result.stderr
    assert "focus" in result.stdout.split()


def test_installed_radio_list_demo(installed: Installed) -> None:
    result = installed.run("mc", "radio", "list")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()


def test_installed_config_json(installed: Installed) -> None:
    result = installed.run("mc", "--format", "json", "config")
    assert result.returncode == 0, result.stderr
    assert result.stdout.isascii()
    data = json.loads(result.stdout)
    assert set(data) == {"configuration", "library", "runtime"}
    # The isolated home, never the developer's real configuration.
    config_file = Path(data["configuration"]["config_file"]).resolve()
    assert config_file.is_relative_to(installed.home.resolve())


def test_installed_config_piped_records(installed: Installed) -> None:
    result = installed.run("mc", "config")
    assert result.returncode == 0, result.stderr
    assert "\x1b" not in result.stdout
    keys = {line.split("\t", 1)[0] for line in result.stdout.splitlines()}
    assert "configuration.config_file" in keys


def test_installed_mc_format_override(installed: Installed) -> None:
    result = installed.run("mc", "config", env={"MC_FORMAT": "json"})
    assert result.returncode == 0, result.stderr
    assert "configuration" in json.loads(result.stdout)


def test_installed_mc_theme_override(installed: Installed) -> None:
    result = installed.run("mc", "mood", env={"MC_THEME": "mono"})
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert "focus" in result.stdout.split()


def test_installed_rejects_json_for_text_only_command(installed: Installed) -> None:
    result = installed.run("mc", "--format", "json", "mood")
    assert result.returncode == 2
    assert result.stdout == ""
    assert "does not support --format json" in result.stderr


@pytest.mark.parametrize("shell", sorted(SOURCE_MARKERS))
@pytest.mark.parametrize("prog", PROGS)
def test_installed_completion_script(installed: Installed, prog: str, shell: str) -> None:
    var, name = COMPLETION[prog]
    result = installed.run(prog, env={var: f"{shell}_source"})
    assert result.returncode == 0, result.stderr
    assert SOURCE_MARKERS[shell].format(name=name, prog=prog) in result.stdout
