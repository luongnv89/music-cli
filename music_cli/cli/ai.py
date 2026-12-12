"""AI-generated music commands.

Listing and result rendering live in ai_view.py: full prompts, ready/missing
status, elapsed time on interactive stderr during generation and a
completion panel for the real result (#195).
"""

import click

from ..config import get_config
from . import runtime
from .app import main
from .common import AliasedGroup, supports_json


@supports_json
@main.group("ai", cls=AliasedGroup, invoke_without_command=True)
@click.pass_context
def ai_group(ctx):
    """Manage AI-generated music tracks.

    \b
    Commands:
      list          - Show all AI-generated tracks (default)
      play          - Generate and play AI music
      replay <num>  - Replay a track by number
      remove <num>  - Remove a track by number
      model         - Manage AI models

    \b
    Examples:
      mc ai                    # List all AI tracks
      mc ai list               # List all AI tracks
      mc ai play               # Generate music from current context
      mc ai play -p "jazz"     # Generate with custom prompt
      mc ai replay 3           # Replay track #3
      mc ai remove 2           # Remove track #2
    """
    if ctx.invoked_subcommand is None:
        ctx.invoke(ai_list)


@supports_json
@ai_group.command("list")
def ai_list():
    """List all AI-generated tracks."""
    from .ai_view import emit_ai_list
    from .output import fail

    client = runtime.ensure_daemon()

    try:
        tracks = client.ai_list()
    except ConnectionError as e:
        fail(e)

    if isinstance(tracks, dict):
        fail(tracks["error"])
    emit_ai_list(tracks)


@ai_group.command("play")
@click.option("-p", "--prompt", help="Custom prompt for AI music generation")
@click.option(
    "--mood",
    "-M",
    type=click.Choice(
        ["happy", "sad", "excited", "focus", "relaxed", "energetic", "melancholic", "peaceful"]
    ),
    help="Mood for context-aware generation",
)
@click.option(
    "--duration",
    "-d",
    default=15,
    type=click.IntRange(min=2, max=300),
    help="Duration in seconds (model-specific; ACE Music and MiniMax support up to 300)",
)
@click.option(
    "--model",
    "-m",
    help="Model to use (e.g., musicgen-small, ace-music-v1-flash). See 'mc ai model'",
)
@click.option(
    "--lyrics",
    help="Lyrics for lyrics-conditioned models such as minimax-music3 or ace-music-v1-flash",
)
def ai_play(prompt, mood, duration, model, lyrics):
    """Generate and play AI music.

    \b
    Without options, generates music based on current context:
    - Time of day (morning, afternoon, evening, night)
    - Day of week (weekday vs weekend)
    - Current session mood (if set)

    \b
    Examples:
      mc ai play                           # Context-aware generation
      mc ai play -p "jazz piano"           # Custom prompt
      mc ai play --mood focus              # With mood
      mc ai play -d 60                     # 60 second track
      mc ai play -m musicgen-medium        # Use specific model
      mc ai play -m minimax-music3 --lyrics "[Verse]..."  # Lyrics-conditioned song
      mc ai play -m ace-music-v1-flash -d 30             # Remote ACE Music service
    """
    from .ai_view import LONGER_TIP, emit_completion, generation_progress
    from .output import fail, usage_error

    client = runtime.ensure_daemon()

    # Validate model if specified
    if model:
        config = get_config()
        if not config.validate_ai_model(model):
            available = ", ".join(config.list_ai_models(enabled_only=True))
            usage_error(
                f"Unknown or disabled model '{model}'",
                f"Available models: {available}\nSee all models with: mc ai model",
            )

    try:
        # Elapsed time on interactive stderr; erased before any result or error.
        with generation_progress("Generating AI music"):
            response = client.ai_play(
                prompt=prompt,
                duration=duration,
                mood=mood,
                model=model,
                lyrics=lyrics,
            )
    except ConnectionError as e:
        fail(e)

    if "error" in response:
        fail(response["error"])

    # Suggest a longer duration when the default was used.
    tip = LONGER_TIP if duration == 15 else None
    emit_completion(response, "Generated and playing", prompt=prompt or "context-aware", tip=tip)


@ai_group.command("replay")
@click.argument("index", type=int)
def ai_replay(index):
    """Replay an AI track by its number.

    If the audio file is missing, you'll be offered to regenerate it
    using the original prompt.
    """
    from .ai_view import emit_completion, generation_progress
    from .output import confirm_err, fail
    from .render import escape_control

    client = runtime.ensure_daemon()

    try:
        _find_track(client, index, "replay")
        response = client.ai_replay(index)

        if response.get("status") == "file_missing":
            # File is missing, offer regeneration
            prompt = str(response.get("prompt") or "Unknown")
            click.echo(f"Audio file not found for track #{index}", err=True)
            click.echo(f"Original prompt: {escape_control(prompt)}", err=True)

            if not confirm_err("Regenerate with the same prompt?", default=True):
                click.echo("Cancelled.", err=True)
                return

            # Progress starts only after the prompt has been answered.
            with generation_progress("Regenerating AI music"):
                response = client.ai_replay(index, regenerate=True)

            if "error" in response:
                fail(response["error"])

            emit_completion(response, "Regenerated and playing", index=index, prompt=prompt)

        elif "error" in response:
            fail(response["error"])

        else:
            regenerated = response.get("regenerated", False)
            title = "Regenerated and playing" if regenerated else "Playing"
            emit_completion(response, title, index=index)

    except ConnectionError as e:
        fail(e)


@ai_group.group("model", cls=AliasedGroup, invoke_without_command=True)
@click.pass_context
def ai_models_group(ctx):
    """Manage AI models.

    \b
    Commands:
      list          - Show all models with download status (default)
      download      - Download a model to cache
      delete        - Delete a cached model
      default       - Set the default model

    \b
    Examples:
      mc ai model                    # List all models
      mc ai model list               # List all models
      mc ai model download musicgen-medium
      mc ai model delete musicgen-large
      mc ai model default musicgen-small
    """
    if ctx.invoked_subcommand is None:
        from .ai_models import ai_models_list

        ctx.invoke(ai_models_list)


def _find_track(client, index: int, action: str) -> dict:
    """The listed AI track numbered INDEX; exits 1 on an empty library, 2 if out of range."""
    from .output import fail, usage_error

    tracks = client.ai_list()
    if isinstance(tracks, dict):
        fail(tracks["error"])
    track = next((t for t in tracks if t.get("index") == index), None)
    if not track:
        if not tracks:
            fail(f"No AI tracks to {action}.", "Generate one with: mc ai play")
        usage_error(
            f"Invalid track number. Choose between 1 and {len(tracks)}.",
            "List the tracks with: mc ai list",
        )
    return track


@ai_group.command("remove")
@click.argument("index", type=int)
def ai_remove(index):
    """Remove an AI track and its audio file."""
    from .ai_view import ai_record, format_duration, format_played
    from .output import confirm_err, fail
    from .render import escape_control

    client = runtime.ensure_daemon()

    try:
        # First get the track info to show confirmation
        record = ai_record(_find_track(client, index, "remove"))
        prompt = str(record["prompt"] or "Unknown")
        click.echo(f"Track #{index}: {escape_control(prompt)}", err=True)
        details = (
            f"  {record['model'] or 'unknown'}, {format_duration(record['duration'])}, "
            f"created {format_played(record['timestamp'])}, {record['status']}"
        )
        click.echo(escape_control(details), err=True)

        if not confirm_err("Remove this track and its audio file?", default=False):
            click.echo("Cancelled.", err=True)
            return

        response = client.ai_remove(index)

        if "error" in response:
            fail(response["error"])

        click.echo(f"Removed: {escape_control(str(response.get('prompt') or prompt))}")

    except ConnectionError as e:
        fail(e)
