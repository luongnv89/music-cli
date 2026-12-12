"""Cloud provider credential management and reachability probes (`mc cloud`).

Public surface (issue #134, task P1.3):

- ``mc cloud key set|get|delete|list <provider>`` — keyring-backed secret
  storage (thin facades over :mod:`music_cli.cloud.secrets`)
- ``mc cloud ping [provider]`` — one trivial request per adapter, reporting
  reachable/unreachable/no_key with latency; key values are never printed

Ping, smoke and key list render through :mod:`music_cli.cli.cloud_view` and
support ``--format json`` (#197); key get/set/delete stay text-only.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import click

from ..cloud import secrets as _secrets
from .app import main
from .common import AliasedGroup, supports_json

logger = logging.getLogger(__name__)

# Keyring namespace so credentials never touch config files, env vars, or git.
# Kept as an alias of music_cli.cloud.secrets.SERVICE (PR #155 name preserved).
KEYRING_SERVICE = _secrets.SERVICE

# Providers with credential support. Extend as adapters land (issue #131).
SUPPORTED_PROVIDERS = _secrets.PROVIDERS

# Cheapest text model per provider for the trivial ping request (audio models
# are async queue jobs — much too heavy for a reachability probe).
_PING_MODEL = {
    "gmi": "MiniMax-H3",
    "openrouter": "minimax/minimax-m3",
}

# Tests replace this to drive the progress line with a fake clock and console.
progress_factory: Callable[[str], AbstractContextManager[Any]] | None = None


def _load_keyring():
    """Return the ``keyring`` module (tests patch this seam)."""
    try:
        return _secrets.load_keyring()
    except _secrets.KeyringUnavailableError as exc:
        from .output import fail

        # The error's second line is the install command: show it as the hint.
        message, _, hint = str(exc).partition("\n")
        fail(message, hint or None)


def _validate_provider(provider: str) -> str:
    if provider not in SUPPORTED_PROVIDERS:
        supported = ", ".join(SUPPORTED_PROVIDERS)
        raise click.BadParameter(f"unsupported provider '{provider}' (supported: {supported})")
    return provider


def _stored_providers() -> list[str]:
    return _secrets.stored_providers(keyring_module=_load_keyring())


def _build_adapter(provider: str, api_key: str):
    """Build the adapter for ``provider`` (tests patch this factory)."""
    from ..cloud.gmi import GMIAdapter
    from ..cloud.openrouter import OpenRouterAdapter

    if provider == "gmi":
        return GMIAdapter(api_key)
    return OpenRouterAdapter(api_key)


async def _ping_provider(provider: str, api_key: str, timeout: float) -> dict:
    """One trivial chat request against ``provider``; never raises.

    Returns a cloud_view.ping_record: status, latency and a short error. The
    key is masked out of any error text, in case an adapter echoes it back.
    """
    from .cloud_view import mask_secret, ping_record

    model = _PING_MODEL[provider]
    adapter = _build_adapter(provider, api_key)
    start = time.monotonic()
    try:
        await asyncio.wait_for(
            adapter.chat(model=model, prompt="ping", params={"max_tokens": 1}),
            timeout,
        )
        return ping_record(provider, model, "reachable", round(time.monotonic() - start, 3))
    except Exception as exc:
        error: str | None
        if isinstance(exc, TimeoutError):  # asyncio's timeout has no message
            error = f"timed out after {timeout:g}s"
        else:
            error = mask_secret(f"{type(exc).__name__}: {exc}", api_key)
        return ping_record(
            provider, model, "unreachable", round(time.monotonic() - start, 3), error
        )
    finally:
        await adapter.aclose()


@main.group("cloud", cls=AliasedGroup)
@click.pass_context
def cloud_group(ctx):
    """Manage cloud provider credentials and services.

    Examples:

    \b
        mc cloud key set gmi          # store an API key in the OS keyring
        mc cloud key get gmi          # read a stored key back
        mc cloud key list             # providers with stored keys
        mc cloud ping                 # probe every configured provider
        mc cloud ping gmi             # probe one provider
    """


@cloud_group.group("key")
def key_group():
    """Store API keys in the system keyring (never in files or env vars)."""


@key_group.command("set")
@click.argument("provider")
def key_set(provider):
    """Securely store the API key for PROVIDER in the system keyring."""
    from .output import prompt_err

    _validate_provider(provider)
    api_key = prompt_err(f"{provider.upper()} API key", hide_input=True)
    _secrets.store_api_key(provider, api_key, keyring_module=_load_keyring())
    click.echo(f"API key for '{provider}' stored in the system keyring.")


@key_group.command("get")
@click.argument("provider")
def key_get(provider):
    """Print the stored API key for PROVIDER (use sparingly — it is a secret)."""
    from .output import fail

    _validate_provider(provider)
    value = _secrets.get_api_key(provider, keyring_module=_load_keyring())
    if value is None:
        fail(f"No API key stored for '{provider}'.", f"Set one with: mc cloud key set {provider}")
    click.echo(value)


@key_group.command("delete")
@click.option("--yes", is_flag=True, help="Confirm the action without prompting.")
@click.argument("provider")
def key_delete(provider, yes):
    """Remove the stored API key for PROVIDER from the system keyring."""
    # Asked here rather than by confirmation_option, which prompts on stdout
    # while parsing, before the --format json guard can run (#189).
    from .output import confirm_err

    _validate_provider(provider)
    if not yes and not confirm_err("Delete the stored API key?"):
        click.echo("Cancelled.", err=True)
        return
    keyring = _load_keyring()
    try:
        _secrets.delete_api_key(provider, keyring_module=keyring)
    except Exception as exc:
        from .output import fail

        fail(
            f"No stored API key found for '{provider}': {exc}",
            "See which providers have a key with: mc cloud key list",
        )
    click.echo(f"API key for '{provider}' deleted.")


@supports_json
@key_group.command("list")
def key_list():
    """List providers with a stored API key (values are never shown)."""
    from .cloud_view import emit_key_list, key_records

    emit_key_list(key_records(_stored_providers(), SUPPORTED_PROVIDERS))


@supports_json
@cloud_group.command("ping")
@click.argument("provider", required=False)
@click.option(
    "--timeout",
    default=15.0,
    show_default=True,
    type=float,
    help="Seconds to wait for each provider.",
)
def cloud_ping(provider, timeout):
    """Probe cloud adapters with a trivial request; report reachability.

    Reports reachable/unreachable plus latency for each provider (or just
    PROVIDER when given). Never prints an API key value.
    """
    if provider is not None:
        _validate_provider(provider)
        providers: tuple[str, ...] = (provider,)
    else:
        providers = SUPPORTED_PROVIDERS

    from .cloud_view import emit_ping, ping_record
    from .progress import DelayedProgress

    # Keys are read before the progress line starts, so a keyring prompt or
    # error never lands underneath it.
    keys = {name: _secrets.get_api_key(name, keyring_module=_load_keyring()) for name in providers}
    results = []
    with (progress_factory or DelayedProgress)("Pinging cloud providers"):
        for name in providers:
            api_key = keys[name]
            if api_key is None:
                error = f"no API key stored (set one with: mc cloud key set {name})"
                results.append(ping_record(name, _PING_MODEL[name], "no_key", None, error))
                continue
            results.append(asyncio.run(_ping_provider(name, api_key, timeout)))

    emit_ping(results)
    if any(res["status"] != "reachable" for res in results):
        sys.exit(1)


# Registered at the bottom so cloud_smoke's own `from .cloud import` sees the
# fully-initialized names above (issue #152).
from .cloud_smoke import register_cloud_smoke  # noqa: E402

register_cloud_smoke(cloud_group)
