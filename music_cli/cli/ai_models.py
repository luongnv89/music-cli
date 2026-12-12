"""AI model management commands (`mc ai model ...`).

`list` writes the inventory built in ai_models_view.py. Results go to stdout;
progress, context shown before a prompt, tips and errors go to stderr.
"""

from __future__ import annotations

import sys
import time
import warnings
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import TYPE_CHECKING, Any, NoReturn

import click

from ..config import get_config
from .ai import ai_models_group

if TYPE_CHECKING:
    from ..model_manager import ModelInfo

# Tests replace this to drive the download progress line with a fake clock.
progress_factory: Callable[[str], AbstractContextManager[Any]] | None = None


def _fail(message: str, hint: str | None = None) -> NoReturn:
    """Report an error on stderr in the CLI's current format and exit 1.

    Unified error rendering belongs to #200; until then this matches the
    sibling commands' "Error: ..." line, which never wraps on a pipe.
    """
    click.echo(f"Error: {message}", err=True)
    if hint:
        click.echo(hint, err=True)
    sys.exit(1)


def _tip(command: str, description: str) -> None:
    """Suggest a next command: an action line on a terminal, stderr on a pipe."""
    from .output import echo_err
    from .render import ActionLine
    from .style import get_caps, make_console

    if get_caps().is_tty:
        make_console().print(ActionLine([(command, description)]))
    else:
        echo_err(f"Tip: {command} {description}")


def _on_disk(model: ModelInfo) -> str:
    """The real cached size of a downloaded model, never the estimate."""
    from .ai_models_view import format_size, size_of

    gb, kind = size_of(model)
    return f"{format_size(gb, kind)} on disk" if kind == "actual" else "size on disk unknown"


@contextmanager
def _quiet_hub_bars(active: bool) -> Iterator[None]:
    """Silence huggingface_hub's own bars while the elapsed-time line shows.

    Its per-file bars would write over that line on the same stderr. The
    previous setting is restored however the download ends.
    """
    if not active:
        yield
        return
    try:
        from huggingface_hub.utils import (
            are_progress_bars_disabled,
            disable_progress_bars,
            enable_progress_bars,
        )
    except ImportError:
        yield
        return
    was_disabled = are_progress_bars_disabled()
    with warnings.catch_warnings():  # HF_HUB_DISABLE_PROGRESS_BARS=0 makes it warn
        warnings.simplefilter("ignore")
        disable_progress_bars()
    try:
        yield
    finally:
        if not was_disabled:
            enable_progress_bars()


@ai_models_group.command("list")
def ai_models_list():
    """List available AI models with download status and sizes."""
    from ..model_manager import ModelManager
    from .ai_models_view import emit_inventory

    config = get_config()
    models = ModelManager(config).list_models()
    emit_inventory(models, config.get_default_ai_model())


@ai_models_group.command("download")
@click.argument("model_id")
def ai_models_download(model_id):
    """Download an AI model to the HuggingFace cache.

    An interactive terminal shows the elapsed time while the model downloads.
    This may take a while depending on model size and connection speed.

    \b
    Examples:
      mc ai model download musicgen-medium
      mc ai model download audioldm-s-full-v2
    """
    from ..model_manager import ModelManager
    from .ai_models_view import format_size, size_of
    from .output import echo_err
    from .progress import DelayedProgress, format_elapsed
    from .style import get_caps

    config = get_config()
    manager = ModelManager(config)

    is_valid, error = manager.validate_model(model_id)
    if not is_valid:
        _fail(error)

    model = manager.get_model(model_id)
    if model is None:
        _fail(f"Model '{model_id}' not found")

    if model.is_remote:
        _fail(f"Model '{model_id}' is remote-managed; no local download is needed")

    if model.is_downloaded:
        click.echo(f"Model '{model_id}' is already downloaded ({_on_disk(model)})")
        return

    gb, kind = size_of(model)
    estimate = f", {format_size(gb, kind)}" if kind == "estimated" else ""
    echo_err(f"Downloading {model_id} ({model.hf_model_id}){estimate}")
    echo_err("This may take a while depending on your connection speed.")

    # huggingface_hub reports no reliable overall progress, so show elapsed time.
    factory = progress_factory or DelayedProgress
    started = time.monotonic()
    with factory(f"Downloading {model_id}") as bar:
        # Quiet the hub's bars only where the elapsed line replaces them.
        shown = get_caps(err=True).is_tty and getattr(bar, "enabled", True)
        with _quiet_hub_bars(shown):
            success, message = manager.download_model(model_id)
    elapsed = getattr(bar, "elapsed", None)
    seconds = elapsed() if callable(elapsed) else time.monotonic() - started

    if not success:
        _fail(message)

    downloaded = manager.get_model(model_id) or model
    click.echo(f"{message} ({_on_disk(downloaded)}, took {format_elapsed(seconds)})")
    _tip(f"mc ai play -m {model_id}", "(generate with it)")


@ai_models_group.command("delete")
@click.argument("model_id")
def ai_models_delete(model_id):
    """Delete a model from the HuggingFace cache.

    This will free up disk space but you'll need to re-download
    the model to use it again.

    \b
    Examples:
      mc ai model delete musicgen-large
      mc ai model delete bark
    """
    from ..model_manager import ModelManager
    from .output import echo_err
    from .render import escape_control

    config = get_config()
    manager = ModelManager(config)

    model = manager.get_model(model_id)
    if model is None:
        available = ", ".join(m.id for m in manager.list_models())
        _fail(f"Unknown model '{model_id}'", f"Available models: {available}")

    if model.is_remote:
        _fail(f"Model '{model_id}' is remote-managed; there is no local cache to delete")

    if not model.is_downloaded:
        _fail(f"Model '{model_id}' is not downloaded.")

    # What is about to be deleted goes with the prompt, on stderr.
    echo_err(f"Model: {model_id} ({_on_disk(model)})")
    if model.description:
        echo_err(f"Description: {escape_control(model.description)}")

    # Warn if deleting default
    if model.is_default:
        click.echo("\nWarning: This is currently the default model!", err=True)

    # Confirm deletion
    if not click.confirm("\nDelete this model from cache?", default=False, err=True):
        click.echo("Cancelled.", err=True)
        return

    success, message, _ = manager.delete_model(model_id)
    if not success:
        _fail(message)
    click.echo(message)


@ai_models_group.command("default")
@click.argument("model_id")
def ai_models_set_default(model_id):
    """Set the default AI model used for generation.

    The default model is used when you don't specify -m option in 'ai play'.

    \b
    Examples:
      mc ai model default musicgen-medium
      mc ai model default audioldm-s-full-v2
    """
    from ..model_manager import ModelManager
    from .ai_models_view import format_size, size_of
    from .output import echo_err

    config = get_config()
    manager = ModelManager(config)
    previous = config.get_default_ai_model()

    success, message = manager.set_default_model(model_id)
    if not success:
        _fail(message)

    was = f" (was '{previous}')" if previous and previous != model_id else ""
    click.echo(f"{message}{was}")

    model = manager.get_model(model_id)
    if model is not None and not model.is_remote and not model.is_downloaded:
        gb, kind = size_of(model)
        size = f" ({format_size(gb, kind)})" if kind == "estimated" else ""
        echo_err(f"'{model_id}' is not downloaded yet{size}; it downloads on first use.")
        _tip(f"mc ai model download {model_id}", "(download it now)")
    else:
        _tip("mc ai play", "(generate with the default model)")
