"""`mc studio` — creative-compiler bookkeeping and audio-only build.

Read-only facades over :mod:`music_cli.studio.trace`:

- ``mc studio plan <project>`` — print ``dist/<project>/plan.yaml`` verbatim
  (the parsed plan as an object with ``--format json``)
- ``mc studio trace <project>`` — show ``dist/<project>/trace.jsonl`` as a
  responsive table, tab-separated records on a pipe, or a JSON array

Build entry point (issue #139, task P3.3):

- ``mc studio build <brief.yaml>`` — run the audio-only build pipeline and
  write ``dist/<project>/premiere.mp4``.

The build itself is driven by :class:`music_cli.studio.build.BuildService`;
these commands let a user inspect the on-disk project layout afterwards.
Output for doctor, plan, trace, build and revise is rendered by
:mod:`music_cli.cli.studio_view` (#198).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import click

from ..studio import trace as _trace
from ..studio.build import BuildError, BuildService, load_brief_from_yaml
from ..studio.doctor import run_doctor
from ..studio.taste import from_playlist as _from_playlist
from ..studio.trace import DEFAULT_DIST_DIR
from .app import main
from .common import AliasedGroup, supports_json

# Tests replace this to drive the progress line with a fake clock and console.
progress_factory: Callable[[str], AbstractContextManager[Any]] | None = None


def _resolve_project(project: str, dist_dir: str) -> Path:
    """Resolve ``dist/<project>/`` or fail with a clear error."""
    from .output import fail

    proj = _trace.project_dir(dist_dir, project)
    if not proj.is_dir():
        fail(
            f"no build project '{project}' under {dist_dir}/",
            "Check the project name, or pass the directory that holds it with --dist-dir.",
        )
    return proj


def _progress(label: str) -> AbstractContextManager[Any]:
    """Elapsed time on interactive stderr while a build runs (it has no progress hook)."""
    from .progress import DelayedProgress

    return (progress_factory or DelayedProgress)(label)


@main.group("studio", cls=AliasedGroup)
def studio_group() -> None:
    """Creative-compiler build pipeline (`mc studio`)."""


@supports_json
@studio_group.command("doctor")
@click.option(
    "--dist-dir",
    default=str(_trace.DEFAULT_DIST_DIR),
    show_default=True,
    help="Directory holding build projects.",
)
def studio_doctor(dist_dir: str) -> None:
    """Check dependencies and the output directory for an audio build."""
    from .studio_view import doctor_records, emit_doctor

    results = run_doctor(dist_dir)
    emit_doctor(doctor_records(results))
    if any(check.status == "FAIL" for check in results):
        raise click.exceptions.Exit(1)


@supports_json
@studio_group.command("plan")
@click.argument("project")
@click.option(
    "--dist-dir",
    default=str(_trace.DEFAULT_DIST_DIR),
    show_default=True,
    help="Directory holding build projects.",
)
def studio_plan(project: str, dist_dir: str) -> None:
    """Print plan.yaml for PROJECT (parsed plan with --format json)."""
    from .output import fail
    from .studio_view import emit_plan

    proj = _resolve_project(project, dist_dir)
    plan_file = proj / _trace.PLAN_FILENAME
    if not plan_file.exists():
        fail(f"no plan at {plan_file}", "Run a build first: mc studio build <brief.yaml>")
    emit_plan(plan_file)


@supports_json
@studio_group.command("trace")
@click.argument("project")
@click.option(
    "--dist-dir",
    default=str(_trace.DEFAULT_DIST_DIR),
    show_default=True,
    help="Directory holding build projects.",
)
def studio_trace(project: str, dist_dir: str) -> None:
    """Show the trace.jsonl decision log for PROJECT."""
    from .output import fail
    from .studio_view import emit_trace

    proj = _resolve_project(project, dist_dir)
    trace_file = proj / _trace.TRACE_FILENAME
    if not trace_file.exists():
        fail(f"no trace at {trace_file}", "Run a build first: mc studio build <brief.yaml>")
    emit_trace(_trace.load_trace(trace_file), project)


@supports_json
@studio_group.command("build")
@click.argument("brief", type=click.Path(exists=True, dir_okay=False))
@click.option(
    "--dist-dir",
    default=str(_trace.DEFAULT_DIST_DIR),
    show_default=True,
    help="Directory holding build projects.",
)
@click.option(
    "--resume",
    is_flag=True,
    default=False,
    help="Resume from the persisted plan and completed audio nodes.",
)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Regenerate every audio node, ignoring the lock state.",
)
@click.option(
    "--confirm",
    is_flag=True,
    default=False,
    help="Allow H3 scene generation to exceed the per-build budget cap.",
)
@click.option(
    "--no-h3",
    is_flag=True,
    default=False,
    help="Skip H3 and render captioned static scene visuals instead.",
)
@click.option(
    "--from-playlist",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="Path to a local playlist file (M3U/PLS). Extracts an abstract taste "
    "profile (tempo, key, loudness) to seed the Constitution. No artist or "
    "track names are included.",
)
def studio_build(
    brief: str,
    dist_dir: str,
    resume: bool,
    force: bool,
    confirm: bool,
    no_h3: bool,
    from_playlist: str | None,
) -> None:
    """Run the build for the YAML BRIEF file."""
    from .output import fail
    from .studio_view import emit_build_summary

    if resume and force:
        raise click.UsageError("--resume and --force cannot be used together")

    # Extract abstract taste profile from playlist if requested
    taste_profile: dict | None = None
    if from_playlist is not None:
        try:
            profile = _from_playlist(from_playlist)
            taste_profile = profile.to_dict()
            click.echo(
                f"taste profile: {profile.track_count} tracks, "
                f"loudness={profile.mean_loudness_db:.1f} dB, "
                f"dyn_range={profile.mean_dynamic_range_db:.1f} dB",
                err=True,
            )
        except OSError as exc:
            fail(exc)
        except Exception as exc:
            fail(f"failed to extract taste profile: {exc}")

    try:
        parsed = load_brief_from_yaml(brief)
    except BuildError as exc:
        fail(exc)

    # Merge taste profile into the brief if provided
    if taste_profile is not None:
        parsed.taste = taste_profile

    service = BuildService(dist_dir=dist_dir)
    try:
        # The taste-profile line above is already out before the progress line starts.
        with _progress(f"Building {parsed.project_id}"):
            result = service.run(parsed, force=force, confirm=confirm, no_h3=no_h3)
    except BuildError as exc:
        if exc.stage == "plan":
            fail(exc)
        resume_flags = "--resume"
        if no_h3:
            resume_flags += " --no-h3"
        elif confirm:
            resume_flags += " --confirm"
        fail(exc, f"Resume with `mc studio build {resume_flags} {brief}`.")
    emit_build_summary(result)


@supports_json
@studio_group.command("revise")
@click.argument("project")
@click.argument("intent")
@click.option(
    "--dist-dir",
    default=str(DEFAULT_DIST_DIR),
    show_default=True,
    help="Directory holding build projects.",
)
def studio_revise(project: str, intent: str, dist_dir: str) -> None:
    """Revise PROJECT by regenerating only affected nodes.

    Calls the creative director to produce a plan-diff from INTENT, then
    re-runs only the nodes that must change.  Unaffected nodes stay locked
    and their on-disk artifacts are preserved.

    Example::

        mc studio revise my-project "Change the final scene to dawn"
    """
    from .output import fail
    from .studio_view import emit_build_summary

    service = BuildService(dist_dir=dist_dir)
    try:
        with _progress(f"Revising {project}"):
            result = service.revise(project, intent)
    except BuildError as exc:
        fail(exc, f"Check the plan at `mc studio plan {project}`.")
    emit_build_summary(result, action="revise", intent=intent)
