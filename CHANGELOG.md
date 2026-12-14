# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.13.0] - 2026-12-14

### Breaking Changes
- Errors and recovery hints now go through one shared path and always print to stderr, with a consistent exit-code contract: `1` for runtime, daemon and remote failures, `2` for invalid input the CLI checks itself (out-of-range numbers, unknown models and similar). **Upgrade:** scripts that treated exit 1 as "invalid input" must now also check for exit 2. "No radio stations configured.", "No radio stations to remove.", "No AI tracks to remove." and "No YouTube history to remove." now start with `Error: `, some hints moved onto their own line, and `history play 0` is rejected by the argument check. On a pipe the error text is otherwise unchanged. The elapsed-time progress line (interactive stderr only, after two seconds, cleared on success, error or Ctrl+C) now also covers `cloud ping`, `cloud smoke`, `studio build`/`revise` and YouTube playback; the composing spinner and the `radio add` header no longer leak onto stdout; daemon timeouts and OS errors print an error instead of a traceback; and a declined `cloud key delete` checks the provider first and exits 0 with "Cancelled." ([#200](https://github.com/luongnv89/music-cli/issues/200)).

### Added
- Add `rich` as a runtime dependency and `music_cli/cli/style.py`, the shared terminal theme the CLI redesign builds on. It defines the semantic style roles (default text, bold titles, dim hints, per-category borders, green-to-yellow-to-red meters) and resolves the colour tier (truecolor, 256, 16 or monochrome), Unicode or ASCII glyphs and the usable width separately for stdout and stderr, honouring `--no-color`, `NO_COLOR`, `FORCE_COLOR`, `TERM=dumb` and `COLUMNS` (positive `COLUMNS`, then the terminal size, then 80, never below 20). No command output changes yet ([#187](https://github.com/luongnv89/music-cli/issues/187)).
- Add the responsive rendering components the CLI redesign will use: `music_cli/cli/render.py` (rounded panels with the title notched into the border, right-aligned key-value rows, meters that always print their number, tables that hide low-priority columns at 60+ columns and name them, stacked records below 60 columns keeping every field, frameless panels below 30 columns, action lines, empty states and errors) and `music_cli/cli/progress.py` (an elapsed-time line on interactive stderr after two seconds, erased on exit). Widths are measured in display cells, long values wrap instead of being truncated, and user text is printed literally with control characters escaped. No command output changes yet ([#188](https://github.com/luongnv89/music-cli/issues/188)).
- Add the global `--format text|json` option (default `text`) and `music_cli/cli/output.py`, the result emitters commands will use. A list is written as a JSON array and an action or status as a JSON object. The JSON is strict and ASCII-only, so it never contains raw escape sequences. On a pipe, results are written as full tab-separated records, one per line, whatever the terminal width; on a terminal they use the responsive components. Commands opt in with `supports_json`; every other command, including group default actions and hidden aliases, rejects `--format json` with a usage error (exit 2) before it writes anything. No command emits JSON yet ([#189](https://github.com/luongnv89/music-cli/issues/189)).
- Save display preferences in a `[display]` table of `config.toml`: `format` (`"text"` or `"json"`) sets the output format used when `--format` is not given, and `no_color = true` turns off colour and switches to ASCII symbols, like `--no-color`. Existing config files need no migration: a missing table or key keeps the defaults (`text`, colour on), and an invalid value is ignored with a warning. The command line wins over a saved value, and `NO_COLOR` and `FORCE_COLOR` override a saved `no_color`. A saved `json` applies only to commands that support JSON; the others print text, while an explicit `--format json` on them still exits 2. `Config.get_display_preferences()` reads the values ([#203](https://github.com/luongnv89/music-cli/issues/203)).
- Add the `MC_FORMAT` (`text` or `json`) and `MC_THEME` (`default` or `mono`) environment overrides, and a saved `theme` in the `[display]` table. The order is the command line, then the environment, then `config.toml`, then the default. The environment never changes `config.toml`. An empty value counts as unset, and an invalid one prints a warning on stderr and is ignored. `json` from `MC_FORMAT` behaves like a saved one: commands without JSON support print text, while an explicit `--format json` on them still exits 2. The `mono` theme keeps bold and dim text but drops every colour, including the meter gradient. A theme never adds colour, never changes the symbols, JSON or piped output, and `--no-color` and `NO_COLOR` still beat it ([#204](https://github.com/luongnv89/music-cli/issues/204)).
- Add remote AI music generation endpoints: the built-in `ace-music-v1-flash` profile sends the prompt to an ACE Music service, downloads the finished WAV into the normal AI library and plays it locally (`mc ai play -m ace-music-v1-flash -p "…"`), without the local `[ai]` extra. Remote profiles are configured per model (endpoint, timeout, request options) with ACE Music and JSON-to-WAV adapters, generated audio is validated and saved for local replay, and the setup is documented in `docs/ACE_MUSIC.md` ([8ac5b7b](https://github.com/luongnv89/music-cli/commit/8ac5b7b)).

### Changed
- Bare `mc` and `mc status` now show the same player dashboard (`music_cli/cli/dashboard.py`). The playback state comes first (playing, paused, stopped, loading or error), then the track, the artist when known, the source, a volume meter, the mood, the time context and auto-play. When nothing is playing it suggests `mc play`, `mc play -M focus` and `mc radio list`; when paused, `mc resume`. Only data the daemon reports is shown, so there is no progress bar. The random quote is now opt-in with `mc status --quote`, and the version and GitHub lines are gone (use `mc --version`). `mc status` and bare `mc` support `--format json` (one object), and on a pipe they print `key<TAB>value` records ([#190](https://github.com/luongnv89/music-cli/issues/190)).
- `mc --help` now groups commands by purpose (Playback, Discover, Create, System) and opens with starter examples. Every visible command and option has a description, including `yt list/play/remove/clear` and the `cloud ping`/`cloud smoke` timing options. Help is formatted for the terminal width (`COLUMNS`, else the terminal size, at most 80 columns), and when a description column would be narrower than 20 characters, each description is printed under its command or option instead of beside it. Command names, hidden aliases, `-h`, `--help` and `--version` are unchanged ([#191](https://github.com/luongnv89/music-cli/issues/191)).
- `mc config` now groups the paths music-cli actually uses into Configuration (directory, `config.toml`, radios), Library (the local music folder, history, AI tracks and music, the YouTube cache and its index) and Runtime (IPC address, PID file, `daemon.log`, auth token). On Windows the IPC address is the daemon's TCP endpoint (`tcp://127.0.0.1:44556`) instead of the unused socket path. On a terminal each group is a panel, and long paths or paths with spaces wrap without losing characters; on a pipe each path is a `group.key<TAB>value` record. `mc daemon start|stop|restart|status` prints one line per action and includes the PID when it is already known (status, stop, start of a running daemon, and the previous PID on restart). Both commands support `--format json`: `mc config` returns an object of the three groups, and `mc daemon` returns `{action, result, pid}` (plus `log` for start and restart, and `previous_pid` for restart). A newly started daemon's PID is not read back, so start and restart report `"pid": null`, and daemon start, stop and restart behave as before ([#199](https://github.com/luongnv89/music-cli/issues/199)).
- `mc radio list` (and bare `mc radio`) now shows every station's complete name under its category with its original number, right-aligned so three-digit numbers line up. On a terminal, stations go into several columns only when every full name fits the width (measured in display cells, so CJK names count double); otherwise each station gets its own line and a long name wraps under itself instead of being cut at 19 characters. Station names are printed literally, so `[SomaFM]` is not read as markup. An empty list suggests `mc radio add` and `mc radio update`, and `mc radio play` and `mc radio remove` print the same suggestion on stderr when there are no stations, or point to `mc radio list` for an invalid number. On a pipe, the list prints one full name per line, still grouped by category. `mc mood` reflows the eight moods to the terminal width, and its piped output is unchanged. Station numbers, add/remove confirmations, the update choices (merge is still the default) and the overwrite backup are unchanged. `radios.txt` is now read and written as UTF-8 on every platform, so CJK and other non-Latin station names work on Windows; a file that an older version wrote in the Windows locale encoding is converted to UTF-8 the first time it is read, and a file that is valid in neither encoding is read as far as possible and never rewritten on read ([#193](https://github.com/luongnv89/music-cli/issues/193), [#216](https://github.com/luongnv89/music-cli/issues/216)).
- `mc history` and `mc yt` now list entries in a responsive table that wraps or stacks to fit and never cuts a value: history shows the selection number, the full title (or the full source when there is no title), the source and when it was played; YouTube shows the number, full title, duration (`m:ss`, `h:mm:ss` from an hour up, or `unknown`), whether the audio is cached (with its size) or will stream again, and when it was played, followed by the cache total. Both lists support `--format json` (an array of records; an unknown duration or timestamp is `null`) and print one tab-separated record per entry on a pipe. Empty lists suggest what to run next (on stderr off a terminal). `yt remove` and `yt clear` now print their context lines on stderr with the prompts; prompts, defaults, "Cancelled." and replay selection are unchanged, and an invalid `yt remove` number also suggests `mc yt list`. `history play`, `yt play`, `yt remove` and `yt clear` still reject `--format json` ([#194](https://github.com/luongnv89/music-cli/issues/194)).
- `mc stop`, `pause`, `resume` and `next` (and their aliases `s`, `pp`, `r`, `n`) confirm on one line with the track's title and source type when the daemon reports one, e.g. `Paused: Groove Salad [radio]` after the pause glyph; `--no-color` and streams that cannot show the glyphs keep the `[stopped]`, `[paused]`, `[resumed]` and `[skip]` labels. `mc vol` shows a volume meter with the percentage on a terminal and the bare number on a pipe. All five commands (and `volume`) support `--format json`: the controls return `{action, status, track}` and `vol` returns `{"volume": N}`. A failure the daemon reports, such as `next` without auto-play, and an unreachable daemon now print `Error: …` on stderr and exit 1 instead of exiting 0; `mc vol` no longer shows 80% when the daemon reports no volume ([#192](https://github.com/luongnv89/music-cli/issues/192)).
- `mc ai list` (and bare `mc ai`) now shows every AI track in a responsive table that wraps or stacks to fit and never cuts a value: the selection number, the full prompt, the model, the duration (`m:ss`), when it was created and whether its audio is `ready` or `missing`. It supports `--format json` (an array of records with `index`, `prompt`, `model`, `duration`, `timestamp`, `file_exists` and `status`) and prints one tab-separated record per track on a pipe; an empty list suggests `mc ai play` (on stderr off a terminal). `mc ai play` and a regenerating `mc ai replay` no longer print the `composing...` animation on stdout: after two seconds an interactive stderr shows `Generating AI music` (or `Regenerating AI music`) with the elapsed time, erased when generation succeeds, fails or is interrupted (an interruption also says the daemon may still finish the track). The result is then shown in a panel with the full prompt, model, duration and file (`key<TAB>value` records on a pipe), taken from the daemon's response rather than the shortened track title. `ai replay` and `ai remove` print the full prompt (control characters escaped) on stderr with their prompts; `ai remove` also shows the model, duration, creation time and status before asking. Confirmation texts, defaults, "Cancelled." and command names are unchanged, and `ai play/replay/remove` still reject `--format json` ([#195](https://github.com/luongnv89/music-cli/issues/195)).
- `mc ai model` (and `mc ai model list`) now groups models under their type, keeps each description under the model ID, and shows availability (`downloaded`, `available` or `remote`) apart from the `default` and `disabled` flags, so one model can show all of them. Sizes say where they come from: the real size on disk for a downloaded model (`unknown` when the cache reports none, never the estimate), `~N GB est.` for a model not yet downloaded and `no local files` for a remote one. A Storage panel shows a downloaded-model meter that counts local models only, the real space used plus how many downloaded models have no known size, the estimate for the models still to download, remote and disabled counts, and the default, flagged `(not configured)` when no configured model has that ID. On a pipe each model is one tab-separated record (`id`, `type`, `status`, `default`, `enabled`, `size_gb`, `size_kind`, `description`), and an empty configuration writes its hint to stderr. `mc ai model download` prints what it is downloading on stderr, shows the elapsed time on an interactive stderr while it runs (huggingface_hub's own per-file bars are silenced there and restored afterwards) and reports the real size and the time taken; `mc ai model delete` prints the model details on stderr with its prompt; `mc ai model default` names the previous default and says when the new one is not downloaded yet. The delete confirmation, its default-model warning, "Cancelled.", command names and aliases are unchanged, and `ai model` still rejects `--format json` ([#196](https://github.com/luongnv89/music-cli/issues/196)).
- `mc studio doctor` now shows each check with a status glyph and its detail, then a "How to fix" list with the recovery hint for every check that is not OK and a count of ok, warn and fail checks; on a pipe each check is one tab-separated record (`check`, `status`, `message`, `fix`, with lowercase `ok`/`warn`/`fail`), so the hints are no longer written to stderr. `mc studio trace` shows a table that hides the node, latency and model columns as the terminal narrows and stacks one record per event when the step, time and payload hash do not fit, never shortening a timestamp or a payload hash (the old table cut hashes to 12 characters); a pipe gets one tab-separated record per event (`ts`, `step`, `model`, `node_id`, `latency_ms`, `payload_hash`, then any extra fields such as `retries`). `mc studio plan` prints `plan.yaml` exactly as stored, comments included, instead of re-serializing it. `mc studio build` and `mc studio revise` end with a summary of the project, plan ID, plan file, the output actually written (`premiere.mp4`, else `premiere.wav`), captions, node count and whether nodes were regenerated (revise also shows the intent), with `mc studio trace`/`mc studio plan` as next steps; on a pipe it is `key<TAB>value` records. All five commands support `--format json`: doctor and trace return arrays, plan the parsed plan, and build and revise the summary plus every build result field. Doctor still exits 1 on any failed check in every format, and build and revise errors, their resume and plan hints, the taste-profile line on stderr and every option are unchanged ([#198](https://github.com/luongnv89/music-cli/issues/198)).
- Interactive prompts and confirmations (`radio add/remove/update`, `yt remove/clear`, `ai replay/remove`, `ai model delete`, `cloud key set/delete`) are now written to stderr, so stdout carries only results. `cloud key delete` asks for confirmation inside the command instead of while parsing options; the prompt and `--yes` are unchanged ([#189](https://github.com/luongnv89/music-cli/issues/189)).
- `mc cloud ping`, `mc cloud smoke` and `mc cloud key list` now render as panels with status glyphs, right-aligned timings and sizes and next-step hints, print tab-separated records on a pipe and support `--format json`. `cloud ping` writes one record per provider on stdout (`provider`, `status` of `reachable`/`unreachable`/`no_key`, `model`, `latency_s`, `error`), reports `null` latency instead of `0.0` when no key is stored, says `timed out after Ns` instead of an empty `TimeoutError:`, and masks the key in adapter errors. `cloud smoke` masks errors before `summary.json` is written and prints the summary path on stderr when piped. `cloud key list` lists every supported provider with a stored flag and never a value. `key get/set/delete` and the exit codes are unchanged ([#197](https://github.com/luongnv89/music-cli/issues/197)).

### Fixed
- Restore a green CI baseline: feed `grep -q` from a here-string or process substitution in `install.sh` and `scripts/validate-dev-setup.sh` (shellcheck 0.12.0 SC2337; no behavior change), and bump the vulnerable dev pins in `constraints-dev.txt` (filelock 4.5.1, setuptools 84.2.1, virtualenv 21.17.4, packaging 26.4) so the pip-audit job passes ([#207](https://github.com/luongnv89/music-cli/issues/207)).
- Piped records (`mc history | …`, `mc yt | …` and every other tab-separated result) no longer fail with `UnicodeEncodeError` when stdout cannot encode a value, such as a CJK title on a Windows pipe using cp1252: each such character is written as a `\xNN`, `\uXXXX` or `\UXXXXXXXX` escape, which stays distinct from a literal backslash because backslashes are already doubled ([#218](https://github.com/luongnv89/music-cli/issues/218)).

### Other Changes
- Build: raise the `build-system` floor to `setuptools>=77.0`, the first release that reads the PEP 639 `license = "MIT"` expression; older releases refused to build the project. Test: add `tests/test_packaging.py`, which builds the wheel from a clean copy of the sources and checks that it ships every module and nothing else, maps `mc` and `music-cli` to `music_cli.cli:main`, and declares the runtime dependencies, Python floor, licence and version from `pyproject.toml`. With `MC_TEST_WHEEL_INSTALL=1` it installs the wheel with its declared dependencies into a fresh virtual environment and runs the installed commands from outside the checkout (versions, grouped help, every command group's help, `mc mood`, `mc radio list`, `mc config` as text, piped and JSON, `MC_FORMAT`, `MC_THEME`, the JSON rejection exit code and the Bash, Zsh and Fish completion scripts) without starting the daemon. CI's build job runs it against the wheel `python -m build` produces ([#206](https://github.com/luongnv89/music-cli/issues/206)).
- Docs: document shell completion for `mc` in the README's *Shell Completion* section and the user guide: Bash (4.4 or newer, with a note that macOS's `/bin/bash` 3.2 is too old), Zsh (after `compinit`, sourced or as `_mc` on `fpath`) and Fish (`~/.config/fish/completions/mc.fish`), each saved to a file once or generated with `eval` at shell start, plus `_MUSIC_CLI_COMPLETE` for the `music-cli` command. Tests check that the three scripts generate for both commands and complete real subcommands and option values ([#205](https://github.com/luongnv89/music-cli/issues/205)).
- Docs: document the redesigned CLI in the README: the playback dashboard in its playing, paused and stopped states and the control confirmations, an *Output Formats & Scripting* section (stdout and stderr, exit codes `0`/`1`/`2`, the JSON contract and which commands support `--format json`, tab-separated pipe records and their escaping, and a table for migrating scripts that parsed the old display strings, including the `mc cloud ping` and `mc cloud key list` output from [#197](https://github.com/luongnv89/music-cli/issues/197)), and a *Colour, Symbols & Layout* section (colour precedence, ASCII fallbacks, width, and the 60- and 30-column breakpoints). The user guide's cloud rows and output tips now match ([#202](https://github.com/luongnv89/music-cli/issues/202)).
- Test: add a terminal visualization regression matrix (`tests/test_cli_matrix.py`) that runs every command path, hidden commands and aliases included, at 120/80/60/40/24 columns with Unicode and ASCII streams, truecolor/256/16 colours, `NO_COLOR`, `--no-color`, `FORCE_COLOR` and `TERM=dumb`, and text, piped and JSON output. It checks cell bounds, hidden-column disclosure, complete narrow records, escape codes only where colour is wanted, parseable JSON, width-independent pipes, errors and prompts on stderr, empty states, help and aliases, and a guard fails when a new command is missing from the matrix. POSIX-only pseudo-terminal tests (`tests/test_cli_pty.py`) check real terminal detection, and the colour, glyph and `cloud ping`/`cloud smoke` disclosure tests are extended ([#201](https://github.com/luongnv89/music-cli/issues/201)).

## [0.12.0] - 2026-10-19

### Added
- Add the `mc studio` command group (`build`, `revise`, `plan`, `trace`, `doctor`), an AI music and video production pipeline built on the MiniMax models served by GMI Cloud. In `mc studio build <brief.yaml>` (example: `examples/neon-rain.yaml`), the new `M3Director` asks MiniMax M3 to turn the brief into a schema-validated `CreativePlan`, re-prompting with the validation errors (up to two retries) when the reply is invalid; the build then generates the music with Music 3.0 and the narration with Speech 2.8, mixes them with ffmpeg (ducking the music under the narration), writes SRT captions, and muxes an audio-only `premiere.mp4` that carries the captions as a subtitle track. Requires the `gmi` extra, FFmpeg/ffprobe, and a GMI Cloud key stored with `mc cloud key set gmi` that is authorized for the audio request queue ([#132](https://github.com/luongnv89/music-cli/issues/132), [#135](https://github.com/luongnv89/music-cli/issues/135), [#137](https://github.com/luongnv89/music-cli/issues/137), [#138](https://github.com/luongnv89/music-cli/issues/138), [#139](https://github.com/luongnv89/music-cli/issues/139), [#178](https://github.com/luongnv89/music-cli/pull/178)).
- Give every studio project an on-disk layout under `dist/<project>/` (`plan.yaml`, `manifest.yaml`, `trace.jsonl`, `captions.srt`, `nodes/`, `premiere.mp4`). Each planning, generation, probe and compose step appends a line to `trace.jsonl`; `mc studio plan <project>` pretty-prints the stored plan and `mc studio trace <project>` renders the trace as a table ([#136](https://github.com/luongnv89/music-cli/issues/136)).
- Make studio builds incremental and resumable: each finished asset is locked and recorded in `manifest.yaml`, so re-running `mc studio build` (or passing `--resume`) reuses the saved plan and the completed assets and only re-muxes the premiere when something changed, while `--force` starts over with a fresh plan. A failed build names the failing stage and prints the `mc studio build --resume …` command to run, keeping `--no-h3` or `--confirm`. `music_cli.studio.graph` adds a `ProjectGraph` dependency graph with lock/unlock-with-reason, cycle and missing-dependency checks, and a deterministic build order ([#142](https://github.com/luongnv89/music-cli/issues/142), [daca63b](https://github.com/luongnv89/music-cli/commit/daca63b)).
- Add opt-in video scenes to `mc studio build`. `--no-h3` renders captioned static scene cards locally with ffmpeg (over the brief's `cover_art` when set), and `--confirm` generates scenes with MiniMax H3 behind a per-build budget guard (default cap USD 1.00, tracked in the manifest; `--confirm` authorizes spend past the cap). The scenes are joined with ffmpeg `xfade` crossfades and the captions are burnt in to produce a video `premiere.mp4`; without either flag the build stays audio-only. When the local ffmpeg lacks `drawtext` or `librsvg`, the static path falls back to an SVG card converted with ImageMagick, then to a plain colour background ([#140](https://github.com/luongnv89/music-cli/issues/140), [#141](https://github.com/luongnv89/music-cli/issues/141), [daca63b](https://github.com/luongnv89/music-cli/commit/daca63b)).
- Add `mc studio revise <project> "<intent>"`: MiniMax M3 turns the intent into a plan diff, only the affected music and speech nodes are regenerated (locked nodes and their files stay untouched), and the audio premiere is re-mixed and re-muxed; the trace records a `plan-diff` entry and a `regenerate` entry per node ([#143](https://github.com/luongnv89/music-cli/issues/143)).
- Add `mc studio build --from-playlist <playlist>`: probes every track of a local M3U/PLS playlist with ffprobe and seeds the plan and the Constitution's `taste_profile` with abstract attributes only (tempo histogram, key distribution, mean loudness and dynamic range, read from the tracks' metadata tags); artist names, track titles and file paths never leave the machine ([#144](https://github.com/luongnv89/music-cli/issues/144)).
- Add `mc studio doctor`, a preflight that checks ffmpeg, ffprobe, the stored GMI and OpenRouter keys, the H3 budget in the latest manifest, reachability of the GMI serving endpoint and free disk space (at least 500 MB). It prints a fix hint for each check that is not OK and exits 1 only on a FAIL, so a base install without the `gmi` extra or a stored key passes with warnings ([#145](https://github.com/luongnv89/music-cli/issues/145), [#146](https://github.com/luongnv89/music-cli/issues/146)).
- Expand the bundled radio list from 41 to 100 stations across more genres (ambient, indie, eclectic, hip-hop, soul, reggae, country/folk, lounge, classical, news) and languages (German, Dutch, Portuguese, Asian, world); every stream was verified to decode audio. Existing users get the new stations with `mc radio update`. ([#180](https://github.com/luongnv89/music-cli/pull/180))
- Add `scripts/validate_radios.py`, which decodes a few seconds of every bundled stream (plus the mood/time map URLs) with ffmpeg and exits non-zero on any dead station.
- Add `mc cloud smoke`: fires one real API call at each free MiniMax model on GMI Cloud (M3 text reasoning, Music 3.0 song generation, Speech 2.8 TTS), polls the inference-engine request queue for the audio models, and writes outputs plus a timestamped latency/size/format summary under `dist/_smoke/` ([#152](https://github.com/luongnv89/music-cli/issues/152)).
- Add the `mc cloud key` command group (`set`/`get`/`delete`/`list`) storing cloud provider API keys in the OS keyring via `keyring`; providers `gmi` (GMI Cloud) and `openrouter` (OpenRouter) are supported, and keys never touch config files, environment variables, or git ([#151](https://github.com/luongnv89/music-cli/issues/151), [#134](https://github.com/luongnv89/music-cli/issues/134)).
- Add the `gmi` optional extra (`pip install 'coder-music-cli[gmi]'`) declaring `keyring>=24` and `httpx>=0.27` for the GMI Cloud / MiniMax adapter layer ([#151](https://github.com/luongnv89/music-cli/issues/151)).
- Add `mc cloud ping [provider]`: probes each supported provider (or only the named one) with a one-token chat request and reports it as reachable with its latency, or unreachable with the reason (a missing key gets a `mc cloud key set` hint); it exits 1 if any provider fails and never prints key values. The keyring logic now lives in `music_cli.cloud.secrets`, shared by `mc cloud`, `mc studio build` and `mc studio doctor` ([#134](https://github.com/luongnv89/music-cli/issues/134)).
- Add the async cloud adapter layer in `music_cli.cloud`: `GMIAdapter` (MiniMax M3, H3, Music 3.0 and Speech 2.8, with the audio models run as submit-and-poll jobs on the GMI request queue) and `OpenRouterAdapter` (MiniMax M3, M2.7 and Speech 2.8). Both make up to 3 attempts with exponential backoff on 5xx, 408, 425, 429 and network errors, send deterministic idempotency keys, support cooperative cancellation while polling, and can use an on-disk `DiskStrategyCache` that returns completed results without a request and resumes journaled queue jobs after a restart. The GMI adapter follows the live API: Bearer auth on both endpoints, `payload`-wrapped queue requests with the required audio settings, UUID-form idempotency keys, and both `completed` and `success` as terminal job states ([#133](https://github.com/luongnv89/music-cli/issues/133), [#178](https://github.com/luongnv89/music-cli/pull/178), [daca63b](https://github.com/luongnv89/music-cli/commit/daca63b)).

### Fixed
- Replace dead default stream URLs for BBC Radio 3, Radio Italia, RTL 102.5, Radio Deejay, Radio Capital and RDS; drop the offline Salsa Radio stream and the removed Anjunadeep YouTube live stream. Existing users should pick **Overwrite** in `mc radio update` to replace the dead URLs; **Merge** appends the working ones but leaves the old dead lines in place. ([#180](https://github.com/luongnv89/music-cli/pull/180))

### Documentation
- Document the `gmi` extra, `mc cloud key set gmi` and `mc cloud smoke` in the README, including a note that `mc studio build` needs a GMI Cloud key authorized for the audio request queue (a text-only key passes `mc cloud ping` but fails with `HTTP 400`); add a project layout map and list the 100 bundled stations by genre and language ([#151](https://github.com/luongnv89/music-cli/issues/151), [#152](https://github.com/luongnv89/music-cli/issues/152), [#146](https://github.com/luongnv89/music-cli/issues/146), [#178](https://github.com/luongnv89/music-cli/pull/178), [#183](https://github.com/luongnv89/music-cli/issues/183)).
- Add `docs/troubleshooting.md` entries for GMI queue `HTTP 400` errors and for completed audio jobs that were re-polled until timeout ([#178](https://github.com/luongnv89/music-cli/pull/178), [daca63b](https://github.com/luongnv89/music-cli/commit/daca63b)).

### Other Changes
- Test: add hermetic end-to-end tests for every `mc studio` command and flag (mocked adapters, no network) alongside unit suites for the studio and cloud modules ([#178](https://github.com/luongnv89/music-cli/pull/178)).
- CI: allow manual runs of the CI workflow via `workflow_dispatch` ([#178](https://github.com/luongnv89/music-cli/pull/178)); fix the `ruff format` and F841 drift in the studio build and video modules that turned the lint jobs red, and run the pre-commit `pytest-e2e` hook with `--no-cov` so its one-file subset no longer trips the suite-wide coverage floor ([#182](https://github.com/luongnv89/music-cli/issues/182)).

**Full Changelog**: https://github.com/luongnv89/music-cli/compare/v0.11.0...v0.12.0

## [0.11.0] - 2026-08-22

### Breaking Changes
- Raise the supported Python floor from `>=3.10` to `>=3.12` (`F-DEP-001`). **Upgrade:** install and run under Python 3.12+; the dead `tomli` shim (`python_version<'3.11'`) and its fallback import are removed, and standalone CI jobs move 3.11 → 3.12. **Decision rationale:** Python 3.10 reaches end-of-life on **2026-10-31**, so committing to test it until then buys nothing; `>=3.11` was rejected because the installed numpy stubs use PEP 695 `type` statements, which mypy rejects when targeting <3.12; `>=3.12` is the only value that lets all declaration sites (`requires-python`, classifiers, ruff/black target-version, mypy python_version, CI matrix) agree ([#111](https://github.com/luongnv89/music-cli/pull/111), [#58](https://github.com/luongnv89/music-cli/issues/58)).
- Migrate the `ai` and `minimax` extras to transformers 5.x: both extras now require `transformers>=5,<6`, with MusicGen, AudioLDM/Bark strategies and the MiniMax Music 3 Diffusers pipeline validated against the transformers 5.x API ([#113](https://github.com/luongnv89/music-cli/pull/113)).

**Upgrade notes:** users on Python 3.10 or 3.11 must upgrade their interpreter before installing this release (pip will refuse older interpreters via `requires-python`). If you use AI generation (`ai`) or MiniMAX (`minimax`) extras, re-install them to pick up transformers 5.x: `pip install --upgrade 'coder-music-cli[ai,minimax]'` (or run `pip install --upgrade 'transformers>=5,<6'` in an existing environment). No action is needed for radio/local/YouTube playback.

### Added
- Add `pip-audit` to the `dev` extra and a `Dependency Audit` CI job that runs `pip-audit --strict -f json` and uploads the machine-readable report, establishing the advisory baseline for milestone `M1` ([#44](https://github.com/luongnv89/music-cli/issues/44)).

### Performance
- Cap the playback history at 1000 entries (configurable via `history.max_entries` in `config.toml`), rotating the oldest entries out on write to match the YouTube history's bound; `history play N` now reads small indexes from the tail of the file instead of parsing it whole, keeping replay fast on large history files (`F-PERF-002`) ([#80](https://github.com/luongnv89/music-cli/issues/80)).
- Scan the local music library in a single pass keyed by file mtime, so unchanged tracks are no longer rescanned on every library refresh ([#81](https://github.com/luongnv89/music-cli/issues/81)).
- Store AI-generated tracks in an append-only JSONL log with transparent migration of legacy array-format stores, avoiding full-file rewrites on every generation ([#82](https://github.com/luongnv89/music-cli/issues/82)).
- Cache parsed radio stations at startup so repeated radio commands stop re-parsing the station list ([#83](https://github.com/luongnv89/music-cli/issues/83)).

### Fixed
- Fix YouTube URL detection to compare the parsed hostname instead of substring matching, so look-alike hosts such as `evil-youtube.com.attacker.net` are no longer routed to yt-dlp or filtered incorrectly; the check is shared by `RadioSource`, the daemon's radio-mode handler, and `YouTubeSource.get_track` ([#84](https://github.com/luongnv89/music-cli/issues/84)).
- Narrow installer-adjacent URL cleaning so only copy/paste corruption backslashes (before `. ? & = % -`) are stripped; legitimate URLs containing other backslashes are no longer altered before extraction ([#84](https://github.com/luongnv89/music-cli/issues/84)).
- Fix a startup liveness race in `ffplay` playback: the 0.1 s sleep-then-poll is replaced by waiting on the subprocess with a timeout, so a process that dies anywhere inside the probe window is reliably detected as a failed start, for both direct and YouTube-pipe playback ([#84](https://github.com/luongnv89/music-cli/issues/84)).
- Fail daemon startup *before* binding the IPC socket when the PID file cannot be written, instead of killing an already-listening daemon afterwards ([#84](https://github.com/luongnv89/music-cli/issues/84)).
- Fix `install.sh`: color codes are passed as `printf` arguments rather than interpolated into format strings (`SC2059`, hardening against user-controlled `INSTALL_DIR`/`EXTRAS`), and the Python version gate compares tuples instead of fragile string prefixes ([#84](https://github.com/luongnv89/music-cli/issues/84)).
- Surface daemon startup failures to the CLI via `daemon.log` instead of failing silently ([#71](https://github.com/luongnv89/music-cli/issues/71)).
- Make daemon liveness identity-checked so a stale or recycled PID file can no longer make a foreign process look like a running daemon ([#68](https://github.com/luongnv89/music-cli/issues/68)).
- Serialize daemon command handlers and track background tasks, preventing interleaved command execution and lost async work ([#67](https://github.com/luongnv89/music-cli/issues/67)).
- Replace `preexec_fn=os.setsid` with `process_group=0` when spawning `ffplay`, avoiding fork-safety issues in threaded/async contexts ([#112](https://github.com/luongnv89/music-cli/pull/112)).
- Remove the dead media-controller platform surface left behind by earlier removals ([#53](https://github.com/luongnv89/music-cli/issues/53)).
- Pin HuggingFace model revisions for reproducible downloads and un-skip the B615 check ([#49](https://github.com/luongnv89/music-cli/issues/49)).
- Fix `install.sh` venv layout detection and stop it from clobbering an unrelated existing `mc` command ([#50](https://github.com/luongnv89/music-cli/issues/50)).
- Repair the mypy CI gate so it actually runs ([#37](https://github.com/luongnv89/music-cli/issues/37)).
- Skip Unix-only YouTube-pipe `ffplay` tests on Windows ([#35](https://github.com/luongnv89/music-cli/issues/35)).
- Fix HuggingFace download compatibility and upgrade the installer flow ([#31](https://github.com/luongnv89/music-cli/pull/31)).

### Security
- Harden config defaults, IPC authentication, and file/directory permissions for the daemon socket and state ([#45](https://github.com/luongnv89/music-cli/issues/45)).
- Confine local playback to the configured music directory, rejecting paths that escape it ([#46](https://github.com/luongnv89/music-cli/issues/46)).
- Harden the documented install flow against injection and unsafe defaults ([#52](https://github.com/luongnv89/music-cli/issues/52)).
- Establish the `pip-audit` advisory baseline: the initial recorded audit surfaced one advisory (`setuptools` 79.0.1, `PYSEC-2026-3447` / `CVE-2026-59890`), fixed by pinning `setuptools==83.0.0` in `constraints-dev.txt`; a re-run reports **0 High or Critical advisories**, making `M1`'s exit condition measurable ([#44](https://github.com/luongnv89/music-cli/issues/44)).

### Documentation
- Realign the documentation with the code: the Building guide's local-install step now uses the real package name and current version (`pip install dist/coder_music_cli-<version>-py3-none-any.whl` instead of the nonexistent `music_cli-0.1.0` wheel), the PyPI keywords no longer advertise the media-controller support removed by Task 2.1 (`media-keys`, `mpris`, `now-playing` dropped), and the README Acknowledgements no longer credit pyobjc/dbus-next for that absent support (`F-DOCS-001/003/004`), followed up by a reconciliation pass over the remaining docs ([#85](https://github.com/luongnv89/music-cli/issues/85)).
- Add `CLAUDE.md` with build/test commands ([#33](https://github.com/luongnv89/music-cli/issues/33)).
- Add `AGENTS.md` with subagent definitions ([#34](https://github.com/luongnv89/music-cli/issues/34)).
- Record agent install/run/verify instructions ([#32](https://github.com/luongnv89/music-cli/issues/32)).
- Document in CONTRIBUTING that a red `main` blocks merges until fixed ([#36](https://github.com/luongnv89/music-cli/issues/36)).
- Add the modernization audit report and phased plan.

### Dependencies
- Prune orphaned dependencies, raise the `yt-dlp` floor, and fix project classifiers ([#54](https://github.com/luongnv89/music-cli/issues/54)).
- Refresh pre-commit hooks and unify ruff at 0.16.4 ([#55](https://github.com/luongnv89/music-cli/issues/55)).
- Bump actions/checkout v4→v7 and setup-python v5→v7 ([#107](https://github.com/luongnv89/music-cli/pull/107)).
- Bump artifact actions — upload v4→v7, download v4→v8 ([#108](https://github.com/luongnv89/music-cli/pull/108)).
- Bump codecov/codecov-action v4→v7 ([#109](https://github.com/luongnv89/music-cli/pull/109)).
- Bump action-gh-release v1→v3 and SHA-pin every GitHub Action ([#110](https://github.com/luongnv89/music-cli/pull/110)).

### Other Changes
- Refactor the CLI entrypoint: split `cli.py` into a per-group command package ([#76](https://github.com/luongnv89/music-cli/issues/76)).
- Refactor the daemon: split out the command registry and AI handlers ([#74](https://github.com/luongnv89/music-cli/issues/74)); decompose `_cmd_play` into per-mode handlers ([#73](https://github.com/luongnv89/music-cli/issues/73)).
- Standardize formatting on `ruff format` and group wide parameter lists ([#78](https://github.com/luongnv89/music-cli/issues/78)); remove dead code and mark ARG002 interface conformance ([#79](https://github.com/luongnv89/music-cli/issues/79)).
- Test: characterize all 19 daemon command handlers ([#70](https://github.com/luongnv89/music-cli/issues/70)); make coverage honest and enforce a 75 percent floor ([#72](https://github.com/luongnv89/music-cli/issues/72)); make the test suite hermetic ([#43](https://github.com/luongnv89/music-cli/issues/43)).
- CI: enforce a derived 53% coverage floor (superseded by the 75 percent floor above) ([#41](https://github.com/luongnv89/music-cli/issues/41)); test the Python floor the package declares ([#39](https://github.com/luongnv89/music-cli/issues/39)); pin lint tool revs, add shellcheck, arm pre-commit ([#40](https://github.com/luongnv89/music-cli/issues/40)); scope the ci workflow token to `contents: read` ([#42](https://github.com/luongnv89/music-cli/issues/42)).
- Build: commit pinned dev constraints for reproducible installs ([#38](https://github.com/luongnv89/music-cli/issues/38)).

**Full Changelog**: https://github.com/luongnv89/music-cli/compare/v0.10.1...v0.11.0

## [0.10.1] - 2026-08-17

### Fixed
- Fix `mc ai model` crashes when AI extras are not installed by lazily importing concrete AI strategy classes, allowing core AI model types to load without optional dependencies ([#29](https://github.com/luongnv89/music-cli/pull/29)).
- Fix playback state reporting when `ffplay` exits immediately by verifying spawned processes remain alive before declaring playback active and cleaning up failed startup state, including YouTube pipe playback ([#30](https://github.com/luongnv89/music-cli/pull/30)).

**Full Changelog**: https://github.com/luongnv89/music-cli/compare/v0.10.0...v0.10.1

## [0.10.0] - 2026-08-17

### Added
- Add MiniMax Music 3 lyrics-conditioned generation via the official `MiniMaxAI/MiniMax-Music3` model and Diffusers pipeline, with CLI model selection, lyrics propagation, capability validation, replay metadata, tests, and documentation ([#25](https://github.com/luongnv89/music-cli/pull/25)).

### Fixed
- Fix cross-platform daemon PID liveness checks on Windows by replacing the unsafe `os.kill(pid, 0)` probe while preserving Unix checks and stale-PID cleanup ([#26](https://github.com/luongnv89/music-cli/pull/26)).
- Make the MiniMax optional dependency PyPI-compatible by targeting the released Diffusers 0.39.x ModularPipeline integration.

### Changed
- Ignore generated Python bytecode and local issue-resolution state in source control.

**Full Changelog**: https://github.com/luongnv89/music-cli/compare/v0.9.1...v0.10.0

## [0.9.1] - 2026-07-23

### Fixed
- Fix local file playback with relative paths by resolving them against the caller's working directory ([#22](https://github.com/luongnv89/music-cli/pull/22))
- Fix `install.sh` so the `mc` command is symlinked and available after installation ([#21](https://github.com/luongnv89/music-cli/pull/21))

**Full Changelog**: https://github.com/luongnv89/music-cli/compare/v0.9.0...v0.9.1

## [0.9.0] - 2026-04-05

### Added
- Add `mc` alias and short command names for faster CLI usage (CLI v2 Phase 1)
- Add playback aliases for common actions (CLI v2 Phase 1)
- Add smart play detection and unified AI command (CLI v2 Phase 2)
- Add `history` subcommand to view recently played tracks (CLI v2 Phase 2)
- Add volume validation for playback commands (CLI v2 Phase 2)
- Add help shortcut and `NO_COLOR` environment variable support (CLI v2 Phase 3)
- Add one-liner install script (`curl | bash`) for easier installation
- Add end-to-end tests for all commands with CI matrix for Python 3.12, 3.13, and 3.14
- Add YouTube replay history tracking for CLI

### Fixed
- Fix AI timeout increased to 10 minutes and improve URL cleaning for YouTube source
- Fix Windows `PermissionError` in `test_file_exists_true` test
- Fix mypy compatibility in environments with and without `huggingface_hub` installed
- Suppress pre-existing mypy errors with `type: ignore` annotations
- Resolve CI lint failures and test mock contract bugs
- Bump `ruff-pre-commit` to v0.11.2 to match CI ruff version
- Skip `pytest-e2e` in CI pre-commit (language: system requires venv)

### Documentation
- Update all docs to reflect CLI v2 `mc` commands
- Restructure README as a landing page to convert visitors into users

### Other Changes
- Redesign logo with new Pulse Prompt identity
- Remove ASCII logo from `status` output for cleaner terminal display
- Remove web module entirely
- Separate Python and web CI workflows using path filters
- Add AI/dev tool configs to `.gitignore`
- Add OSS community health files (CONTRIBUTING, CODE_OF_CONDUCT, etc.)
- Apply pre-commit auto-fixes

## [0.8.14] - 2025-01-14

### Changed
- Remove ASCII logo from `music-cli status` output for cleaner terminal output

## [0.8.12] - 2025-01-10

### Fixed
- Fix missing mood validation for `melancholic` and `peaceful` in CLI
  - All 8 moods (happy, sad, excited, focus, relaxed, energetic, melancholic, peaceful) now work correctly

## [0.8.11] - 2025-01-08

### Changed
- Update brand color from indigo (#6366F1) to bright green (#22C55E) across all logo files
- Add ASCII art logo to `music-cli status` output (terminal chevron with sound waves)

## [0.8.10] - 2025-01-08

### Fixed
- Disable macOS media controller to fix audio quality issues caused by NSRunLoop polling interference with the asyncio event loop

## [0.8.9] - 2025-01-07

### Changed
- Add acknowledgements section to README listing open-source dependencies
- Fix ruff linting errors (use TimeoutError, import Callable from collections.abc)
- Update Python requirement to 3.10+ in CI and documentation

## [0.8.8] - 2025-01-07

### Changed
- Version bump

## [0.8.7] - 2025-01-07

### Improved
- Improve YouTube livestream playback for radio stations:
  - Pipe yt-dlp directly to ffplay for reliable HLS buffering and reconnections
  - Eliminates intermittent dropouts on YouTube livestreams
  - Falls back to direct URL playback on Windows

### Added
- Add Anjunadeep Radio as example YouTube radio station
- Add contributors section to README

## [0.8.6] - 2025-01-06

### Changed
- Auto-detect terminal width for radio list columns (1-6 columns based on terminal size)

## [0.8.5] - 2025-01-06

### Changed
- Change radio list to 4-column layout for more compact display

## [0.8.4] - 2025-01-06

### Improved
- Improve radio station list display:
  - Show stations in categorized format grouped by genre/language
  - Categories extracted from radios.txt comment structure

## [0.8.3] - 2025-01-05

### Added
- Add 5 new Nightride FM synthwave radio stations (320kbps):
  - Nightride FM (Synthwave/Retrowave/Outrun)
  - Chillsynth FM (Chillsynth/Chillwave)
  - Darksynth FM (Darksynth/Cyberpunk)
  - Datawave FM (Glitchy Synthwave/IDM)
  - Spacesynth FM (Spacesynth/Space Disco)

## [0.8.2] - 2025-01-05

### Fixed
- Fix missing mood radio mappings: all 8 moods now have working radio streams
  - Added streams for: relaxed (Groove Salad), energetic (DEF CON Radio), melancholic (Indie Pop Rocks), peaceful (Drone Zone)
  - Fixed fallback to default config when user config lacks mood mappings

## [0.8.1] - 2025-01-04

### Fixed
- Fix cached YouTube tracks not playing: reconnect options were incorrectly applied to local cached files instead of only remote streams

## [0.8.0] - 2025-01-04

### Added
- Add YouTube offline cache for automatic offline playback:
  - Automatically cache YouTube audio when played
  - Play cached tracks offline with `music-cli youtube play <num>`
  - Manage cache with `music-cli youtube` commands (list/play/remove/clear)
  - 2GB LRU cache with automatic eviction of oldest tracks
  - M4A format at 192kbps quality
  - Thread-safe cache operations
- Add `youtube` command group for cache management

## [0.7.0] - 2025-01-03

### Added
- Add YouTube audio streaming support:
  - Stream audio directly from YouTube URLs without downloading
  - Support for youtube.com, youtu.be, YouTube Shorts, and YouTube Music URLs
  - Install with: `pip install 'coder-music-cli[youtube]'`
  - Play with: `music-cli play -m youtube -s "https://youtube.com/watch?v=..."`
  - Short alias: `music-cli play -m yt -s "https://youtu.be/..."`

### Fixed
- Fix version sync between pyproject.toml and __init__.py

## [0.6.0] - 2025-01-02

### Added
- Add AI model management commands:
  - `music-cli ai models download <model>` - Download models before use
  - `music-cli ai models delete <model>` - Delete cached models to free space
  - `music-cli ai models set-default <model>` - Set default generation model
- Add model descriptions and expected sizes to `ai models` output
- Add download status tracking via HuggingFace cache inspection
- Add comprehensive AI Playbook documentation with examples

### Improved
- Improve config fallback to DEFAULT_CONFIG when user config is missing AI settings

## [0.5.0] - 2025-01-01

### Added
- Add multiple AI model support:
  - **AudioLDM models**: `audioldm-s-full-v2`, `audioldm-l-full` for sound effects and ambient audio
  - **Bark models**: `bark`, `bark-small` for speech synthesis
  - **MusicGen models**: All existing models continue to work
- Add `ai models` command to list all available AI models
- Add LRU cache for AI models with configurable size (default: 2 models)
- Add download progress bar during model downloads
- Add GPU memory management with automatic cleanup on model eviction
- Default model: `musicgen-small`

## [0.4.1] - 2024-12-30

### Added
- Add Windows 10+ support
  - Platform abstraction layer for cross-platform compatibility
  - TCP localhost IPC on Windows (Unix sockets on Linux/macOS)
  - stdin-based pause/resume on Windows (signals on Linux/macOS)
  - Windows-specific config directory (`%LOCALAPPDATA%\music-cli\`)
- Add Windows to CI test matrix

## [0.4.0] - 2024-12-28

### Added
- Add `music-cli ai` command suite for AI track management
  - `ai list` - Display all AI tracks with prompts
  - `ai play [-p "prompt"]` - Generate with context or custom prompt
  - `ai replay <num>` - Replay track (regenerates if missing)
  - `ai remove <num>` - Delete track and audio file
- Add seamless looping via prompt engineering
- Add context-aware AI generation (time of day, day of week, mood)

### Changed
- Default AI duration reduced to 5s for faster generation

## [0.3.0] - 2024-12-25

### Added
- Add radio station management (list/play/add/remove by number)
- Add 35 curated radio stations (English, French, Spanish, Italian)
- Add version-aware config with `update-radios` command
- Add inspirational quotes to status command
- Add "composing..." animation for AI generation
- Save AI-generated music to persistent directory for replay
- Show GitHub link in status output

### Changed
- Remove audiocraft dependency (use transformers only)

## [0.2.0] - 2024-12-20

### Changed
- Switch to HuggingFace Transformers for AI music generation
- Auto-loop AI-generated tracks
- Pin transformers<4.51 for MusicGen compatibility
- CI/CD improvements

## [0.1.0] - 2024-12-15

### Added
- Initial release
- Daemon-based playback
- Radio streaming, local files, AI generation
- Context-aware music selection
- Mood support
