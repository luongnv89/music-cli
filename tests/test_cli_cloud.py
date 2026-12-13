"""Tests for `mc cloud` CLI — keyring secrets and the ping probe (#134).

All HTTP traffic is faked; no test in this module touches the network or the
real OS keyring.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from click.testing import CliRunner

from music_cli.cli import main
from music_cli.cli.cloud import KEYRING_SERVICE, SUPPORTED_PROVIDERS
from music_cli.cli.cloud_view import (
    MASK,
    build_key_list,
    build_ping,
    build_smoke,
    key_records,
    mask_secret,
    ping_record,
)
from music_cli.cli.render import render_text
from music_cli.cli.style import GLYPHS, ColorTier, TerminalCaps
from music_cli.cloud import secrets

SECRET = "cli-cloud-test-secret-4e7a"  # noqa: S105 - fake value, never a real credential
CHECK = GLYPHS["ok"][0]


class FakeKeyring:
    def __init__(self):
        self._store: dict[tuple[str, str], str] = {}

    def set_password(self, service, username, password):
        self._store[(service, username)] = password

    def get_password(self, service, username):
        return self._store.get((service, username))

    def delete_password(self, service, username):
        if (service, username) not in self._store:
            raise KeyError(f"no entry for {service}/{username}")
        del self._store[(service, username)]


@pytest.fixture
def fake_keyring(monkeypatch):
    backend = FakeKeyring()
    monkeypatch.setattr("music_cli.cli.cloud._load_keyring", lambda: backend)
    return backend


@pytest.fixture
def runner():
    return CliRunner()


def records(stdout: str) -> dict[str, list[str]]:
    """Piped tab-separated records keyed by their first field."""
    return {line.split("\t")[0]: line.split("\t") for line in stdout.splitlines()}


def tty(width: int = 100, *, unicode: bool = True) -> TerminalCaps:
    return TerminalCaps(ColorTier.MONO, unicode=unicode, width=width, is_tty=True)


# ---------------------------------------------------------------------------
# `mc cloud key` — keyring round trip
# ---------------------------------------------------------------------------


class TestKeyRoundTrip:
    def test_set_then_get_reads_key_back(self, runner, fake_keyring):
        result = runner.invoke(main, ["cloud", "key", "set", "gmi"], input=SECRET + "\n")
        assert result.exit_code == 0, result.output
        assert fake_keyring.get_password(KEYRING_SERVICE, "gmi") == SECRET

        got = runner.invoke(main, ["cloud", "key", "get", "gmi"])
        assert got.exit_code == 0, got.output
        assert got.output.strip() == SECRET

    def test_set_hides_input_and_never_echoes_key(self, runner, fake_keyring):
        result = runner.invoke(main, ["cloud", "key", "set", "gmi"], input=SECRET + "\n")
        assert result.exit_code == 0
        assert SECRET not in result.output

    def test_get_missing_key_fails_without_leaking(self, runner, fake_keyring):
        result = runner.invoke(main, ["cloud", "key", "get", "gmi"])
        assert result.exit_code == 1
        assert SECRET not in result.output
        assert "No API key stored" in result.output

    def test_list_shows_providers_never_values(self, runner, fake_keyring):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        result = runner.invoke(main, ["cloud", "key", "list"])
        assert result.exit_code == 0
        assert records(result.stdout) == {
            "gmi": ["gmi", "true"],
            "openrouter": ["openrouter", "false"],
        }
        assert SECRET not in result.output

    def test_list_json_reports_stored_flags_only(self, runner, fake_keyring):
        fake_keyring.set_password(KEYRING_SERVICE, "openrouter", SECRET)
        result = runner.invoke(main, ["--format", "json", "cloud", "key", "list"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout) == [
            {"provider": "gmi", "stored": False},
            {"provider": "openrouter", "stored": True},
        ]
        assert SECRET not in result.output

    def test_get_is_raw_and_undecorated(self, runner, fake_keyring):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        result = runner.invoke(main, ["cloud", "key", "get", "gmi"])
        assert result.exit_code == 0
        assert result.stdout == SECRET + "\n"
        assert result.stderr == ""

    def test_get_rejects_json_without_printing_the_key(self, runner, fake_keyring):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        result = runner.invoke(main, ["--format", "json", "cloud", "key", "get", "gmi"])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert SECRET not in result.output
        assert "does not support --format json" in result.stderr

    def test_set_prompts_hidden_on_stderr(self, runner, fake_keyring):
        result = runner.invoke(main, ["cloud", "key", "set", "gmi"], input=SECRET + "\n")
        assert result.exit_code == 0
        assert "GMI API key" in result.stderr
        assert SECRET not in result.output  # hidden entry: the input is not echoed

    def test_delete_declined_keeps_key(self, runner, fake_keyring):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        result = runner.invoke(main, ["cloud", "key", "delete", "gmi"], input="n\n")
        assert result.exit_code == 0
        assert "Delete the stored API key?" in result.stderr
        assert result.stderr.endswith("Cancelled.\n") and result.stdout == ""
        assert fake_keyring.get_password(KEYRING_SERVICE, "gmi") == SECRET

    def test_delete_removes_key(self, runner, fake_keyring):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        result = runner.invoke(main, ["cloud", "key", "delete", "gmi"], input="y\n")
        assert result.exit_code == 0
        assert fake_keyring.get_password(KEYRING_SERVICE, "gmi") is None

    def test_unsupported_provider_rejected(self, runner, fake_keyring):
        result = runner.invoke(main, ["cloud", "key", "get", "anthropic"])
        assert result.exit_code != 0
        assert "unsupported provider" in result.output


# ---------------------------------------------------------------------------
# `mc cloud ping`
# ---------------------------------------------------------------------------


class FakeAdapter:
    def __init__(self, *, ok=True, error=None, delay=0.0):
        self.ok = ok
        self.error = error
        self.delay = delay
        self.calls: list[dict] = []
        self.closed = False
        self.api_key: str | None = None

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        if self.delay:
            await asyncio.sleep(self.delay)
        if not self.ok:
            raise RuntimeError(self.error or "boom")
        return {"text": "pong"}

    async def aclose(self):
        self.closed = True


@pytest.fixture
def patch_adapter(monkeypatch):
    """Patch the adapter factory; call with a {provider: FakeAdapter} map."""

    def _install(adapters):
        def factory(provider, api_key):
            adapter = adapters[provider]
            adapter.api_key = api_key
            return adapter

        monkeypatch.setattr("music_cli.cli.cloud._build_adapter", factory)
        return adapters

    return _install


class TestCloudPing:
    def test_reachable_reports_latency_and_exits_zero(self, runner, fake_keyring, patch_adapter):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        patch_adapter({"gmi": FakeAdapter(ok=True)})
        result = runner.invoke(main, ["cloud", "ping", "gmi"])
        assert result.exit_code == 0, result.output
        provider, status, model, latency, error = records(result.stdout)["gmi"]
        assert (provider, status, model, error) == ("gmi", "reachable", "MiniMax-H3", "")
        assert float(latency) >= 0

    def test_probe_uses_trivial_request(self, runner, fake_keyring, patch_adapter):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        adapter = FakeAdapter(ok=True)
        patch_adapter({"gmi": adapter})
        result = runner.invoke(main, ["cloud", "ping", "gmi"])
        assert result.exit_code == 0
        assert len(adapter.calls) == 1
        assert adapter.calls[0]["prompt"] == "ping"
        assert adapter.closed

    def test_adapter_receives_stored_key_but_output_never_shows_it(
        self, runner, fake_keyring, patch_adapter
    ):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        adapter = FakeAdapter(ok=True)
        patch_adapter({"gmi": adapter})
        result = runner.invoke(main, ["cloud", "ping", "gmi"])
        assert result.exit_code == 0
        assert adapter.api_key == SECRET
        assert SECRET not in result.output

    def test_unreachable_reports_error_and_exits_nonzero(self, runner, fake_keyring, patch_adapter):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        patch_adapter({"gmi": FakeAdapter(ok=False, error="HTTP 503")})
        result = runner.invoke(main, ["cloud", "ping", "gmi"])
        assert result.exit_code == 1
        row = records(result.stdout)["gmi"]
        assert row[1] == "unreachable"
        assert row[4] == "RuntimeError: HTTP 503"
        assert SECRET not in result.output

    def test_missing_key_reports_no_key_without_network(self, runner, fake_keyring):
        result = runner.invoke(main, ["cloud", "ping", "gmi"])
        assert result.exit_code == 1
        _, status, _, latency, error = records(result.stdout)["gmi"]
        assert status == "no_key"
        assert latency == ""  # nothing was sent, so no latency is reported
        assert "no API key stored" in error

    def test_timeout_names_the_limit(self, runner, fake_keyring, patch_adapter):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        adapter = FakeAdapter(delay=5)
        patch_adapter({"gmi": adapter})
        result = runner.invoke(main, ["cloud", "ping", "gmi", "--timeout", "0.01"])
        assert result.exit_code == 1
        row = records(result.stdout)["gmi"]
        assert row[1] == "unreachable"
        assert row[4] == "timed out after 0.01s"
        assert adapter.closed

    def test_key_echoed_in_adapter_error_is_masked(self, runner, fake_keyring, patch_adapter):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        patch_adapter({"gmi": FakeAdapter(ok=False, error=f"401 bad key {SECRET}")})
        result = runner.invoke(main, ["--format", "json", "cloud", "ping", "gmi"])
        assert result.exit_code == 1
        assert SECRET not in result.output
        assert json.loads(result.stdout)[0]["error"] == f"RuntimeError: 401 bad key {MASK}"

    def test_json_mixed_results_keep_exit_one(self, runner, fake_keyring, patch_adapter):
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        patch_adapter({"gmi": FakeAdapter(ok=True)})
        result = runner.invoke(main, ["--format", "json", "cloud", "ping"])
        assert result.exit_code == 1
        data = json.loads(result.stdout)
        by_provider = {r["provider"]: r for r in data}
        assert set(by_provider) == set(SUPPORTED_PROVIDERS)
        assert by_provider["gmi"]["status"] == "reachable"
        assert isinstance(by_provider["gmi"]["latency_s"], float)
        assert by_provider["openrouter"]["status"] == "no_key"
        assert by_provider["openrouter"]["latency_s"] is None
        assert SECRET not in result.output

    def test_no_argument_probes_every_provider(self, runner, fake_keyring, patch_adapter):
        for name in SUPPORTED_PROVIDERS:
            fake_keyring.set_password(KEYRING_SERVICE, name, SECRET)
        adapters = {name: FakeAdapter(ok=True) for name in SUPPORTED_PROVIDERS}
        patch_adapter(adapters)
        result = runner.invoke(main, ["cloud", "ping"])
        assert result.exit_code == 0, result.output
        rows = records(result.stdout)
        assert list(rows) == list(SUPPORTED_PROVIDERS)
        assert all(row[1] == "reachable" for row in rows.values())

    def test_unsupported_provider_rejected(self, runner, fake_keyring):
        result = runner.invoke(main, ["cloud", "ping", "nope"])
        assert result.exit_code != 0
        assert "unsupported provider" in result.output


# ---------------------------------------------------------------------------
# Terminal rendering (cloud_view)
# ---------------------------------------------------------------------------


PING_RECORDS = [
    ping_record("gmi", "MiniMax-H3", "reachable", 0.421),
    ping_record("openrouter", "minimax/minimax-m3", "no_key", None, "no API key stored"),
]


class TestCloudView:
    def test_ping_panel_shows_status_latency_and_next_step(self):
        text = render_text(build_ping(PING_RECORDS, tty()), tty())
        assert "Cloud providers" in text
        assert f"{CHECK} reachable" in text
        assert "0.42s" in text
        assert "no key" in text
        assert "1 of 2 reachable" in text
        assert "mc cloud key set openrouter" in text

    def test_ping_panel_ascii_glyphs(self):
        text = render_text(build_ping(PING_RECORDS, tty(unicode=False)), tty(unicode=False))
        assert "ok reachable" in text
        assert CHECK not in text

    def test_key_list_panel_never_shows_values(self):
        rows = key_records(["gmi"], SUPPORTED_PROVIDERS)
        text = render_text(build_key_list(rows, tty()), tty())
        assert f"{CHECK} stored" in text
        assert "not set" in text
        assert "mc cloud key set openrouter" in text
        assert "Key values are never shown." in text

    def test_key_list_panel_empty_state(self):
        rows = key_records([], SUPPORTED_PROVIDERS)
        text = render_text(build_key_list(rows, tty()), tty())
        assert "No cloud API keys stored." in text
        assert "mc cloud key set gmi" in text

    def test_terminal_key_list_through_cli(self, runner, fake_keyring, monkeypatch):
        from music_cli.cli import style as style_mod

        monkeypatch.setattr(style_mod, "get_caps", lambda err=False: tty())
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        result = runner.invoke(main, ["cloud", "key", "list"])
        assert result.exit_code == 0, result.output
        assert "Cloud API keys" in result.stdout
        assert SECRET not in result.output

    @pytest.mark.parametrize(
        "text,secret,expected",
        [
            (f"x {SECRET} y {SECRET}", SECRET, f"x {MASK} y {MASK}"),
            ("no key here", SECRET, "no key here"),
            ("unchanged", "", "unchanged"),
            (None, SECRET, None),
        ],
    )
    def test_mask_secret(self, text, secret, expected):
        assert mask_secret(text, secret) == expected


# ---------------------------------------------------------------------------
# `mc cloud --help`
# ---------------------------------------------------------------------------


class TestCloudHelp:
    def test_help_lists_subcommands_and_examples(self, runner):
        result = runner.invoke(main, ["cloud", "--help"])
        assert result.exit_code == 0
        for token in ("key", "ping", "smoke", "Examples:", "mc cloud key set gmi"):
            assert token in result.output


# ---------------------------------------------------------------------------
# music_cli.cloud.secrets wrapper
# ---------------------------------------------------------------------------


class TestSecretsModule:
    def test_store_get_delete_round_trip(self):
        backend = FakeKeyring()
        assert secrets.get_api_key("gmi", keyring_module=backend) is None
        secrets.store_api_key("gmi", SECRET, keyring_module=backend)
        assert secrets.get_api_key("gmi", keyring_module=backend) == SECRET
        secrets.delete_api_key("gmi", keyring_module=backend)
        assert secrets.get_api_key("gmi", keyring_module=backend) is None

    def test_stored_providers_lists_only_stored(self):
        backend = FakeKeyring()
        secrets.store_api_key("openrouter", SECRET, keyring_module=backend)
        assert secrets.stored_providers(keyring_module=backend) == ["openrouter"]
        assert secrets.stored_providers(keyring_module=backend, providers=("gmi",)) == []

    def test_service_matches_cli_alias(self):
        assert KEYRING_SERVICE == secrets.SERVICE

    def test_missing_keyring_raises_unavailable(self, monkeypatch):
        import builtins

        real_import = builtins.__import__

        def blocked(name, *args, **kwargs):
            if name == "keyring":
                raise ImportError("No module named 'keyring'")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", blocked)
        with pytest.raises(secrets.KeyringUnavailable):
            secrets.load_keyring()


class TestPingProgressAndErrors:
    """#200: ping shows elapsed time on stderr; key errors carry a hint line."""

    def test_probes_run_inside_progress_and_json_stays_clean(
        self, runner, fake_keyring, patch_adapter, progress_recorder
    ):
        from music_cli.cli import cloud as cloud_mod

        progress = progress_recorder(cloud_mod)
        fake_keyring.set_password(KEYRING_SERVICE, "gmi", SECRET)
        adapter = FakeAdapter(ok=True)
        patch_adapter({"gmi": adapter})
        result = runner.invoke(main, ["--format", "json", "cloud", "ping", "gmi"])
        assert result.exit_code == 0, result.output
        assert progress.labels == ["Pinging cloud providers"]
        assert progress.endings == [None]
        assert json.loads(result.stdout)[0]["status"] == "reachable"
        assert result.stderr == ""
        assert adapter.calls

    def test_missing_key_error_then_hint(self, runner, fake_keyring):
        result = runner.invoke(main, ["cloud", "key", "get", "gmi"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == (
            "Error: No API key stored for 'gmi'.\nSet one with: mc cloud key set gmi\n"
        )


# ---------------------------------------------------------------------------
# Hidden-column disclosure for ping and smoke (#201)
# ---------------------------------------------------------------------------

HIDDEN = "Hidden at this width:"
DISCLOSURE_WIDTHS = [120, 100, 80, 60]
LONG_ERROR = "ReadTimeout: the provider did not answer within the configured limit"
SLOW_PING = [
    ping_record("gmi", "MiniMax-H3", "reachable", 0.421),
    ping_record("openrouter", "minimax/minimax-m3", "unreachable", 15.0, LONG_ERROR),
]
SMOKE_RESULTS = [
    {
        "check": "m3",
        "status": "ok",
        "model": "MiniMax-M3-long-context-preview",
        "latency_s": 1.2,
        "size_bytes": None,
        "format": "text",
        "output_path": "dist/_smoke/2026-12-12/nightly-run/m3_response.txt",
        "error": None,
    },
    {
        "check": "music",
        "status": "ok",
        "model": "minimax-music3-instrumental-hd",
        "latency_s": 31.5,
        "size_bytes": 2_400_000,
        "format": "mp3",
        "output_path": "dist/_smoke/2026-12-12/nightly-run/music.mp3",
        "error": None,
    },
]


def disclosed(text: str) -> list[str]:
    """The column names a table says it hid, in the order it names them."""
    line = next((ln.strip(" │|") for ln in text.splitlines() if HIDDEN in ln), HIDDEN)
    return [name.strip() for name in line.split(HIDDEN, 1)[1].split(",") if name.strip()]


def header_row(text: str, first: str) -> str:
    return next(ln.strip(" │|") for ln in text.splitlines() if ln.strip(" │|").startswith(first))


class TestCloudDisclosure:
    """Priority columns hide highest number first and are always named (#201)."""

    # (builder, first column, every column, hide order from the column priorities,
    #  values a stacked record must keep)
    VIEWS = {
        "ping": (
            lambda caps: build_ping(SLOW_PING, caps),
            "Provider",
            ["Provider", "Status", "Latency", "Model", "Detail"],
            ["Model", "Detail"],  # Model is priority 2, Detail 1
            [LONG_ERROR, "minimax/minimax-m3"],
        ),
        "smoke": (
            lambda caps: build_smoke(SMOKE_RESULTS, "dist/_smoke/summary.json", caps),
            "Check",
            ["Check", "Status", "Time", "Size", "Format", "Model", "Output"],
            ["Output", "Model", "Format"],  # priorities 3, 2, 1
            [r["output_path"] for r in SMOKE_RESULTS] + [r["model"] for r in SMOKE_RESULTS],
        ),
    }

    @pytest.mark.parametrize("width", DISCLOSURE_WIDTHS)
    @pytest.mark.parametrize("view", list(VIEWS))
    def test_every_column_is_shown_or_named(self, view, width):
        build, first, columns, order, _ = self.VIEWS[view]
        text = render_text(build(tty(width)), tty(width))
        hidden = disclosed(text)
        header = header_row(text, first).split()
        assert set(hidden).isdisjoint(header)
        assert set(hidden) | {name for name in columns if name in header} == set(columns)
        assert set(hidden) == set(order[: len(hidden)])

    @pytest.mark.parametrize("view", list(VIEWS))
    def test_narrower_terminals_hide_more(self, view):
        build = self.VIEWS[view][0]
        counts = [len(disclosed(render_text(build(tty(w)), tty(w)))) for w in DISCLOSURE_WIDTHS]
        assert counts == sorted(counts)
        assert counts[-1] >= 1

    def test_smoke_hides_model_after_output(self):
        hidden = disclosed(render_text(build_smoke(SMOKE_RESULTS, "s.json", tty(60)), tty(60)))
        assert hidden[-2:] == ["Model", "Output"]

    def test_ping_hides_detail_after_model(self):
        hidden = disclosed(render_text(build_ping(SLOW_PING, tty(80)), tty(80)))
        assert hidden == ["Model", "Detail"]

    @pytest.mark.parametrize("width", [40, 24])
    @pytest.mark.parametrize("view", list(VIEWS))
    def test_narrow_records_keep_every_field(self, view, width):
        build, *_, kept = self.VIEWS[view]
        text = render_text(build(tty(width)), tty(width))
        assert HIDDEN not in text
        flat = "".join(ch for ch in text if not ch.isspace() and ch not in "│|")
        for value in kept:
            assert "".join(value.split()) in flat
