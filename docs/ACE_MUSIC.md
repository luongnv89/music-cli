# ACE Music V1 Flash remote generation

`ace-music-v1-flash` is a built-in **remote** music-cli model profile. It sends a generation request to an ACE Music service, waits for completion, downloads the finished WAV, stores it in the normal AI music library, and plays it locally. It is download-then-play, not live streaming.

No `[ai]` TOML section is required for the built-in profile. Add TOML only when you want to change the endpoint, timeout, static request options, or add another remote profile. Remote generation also does not require the optional local `[ai]` Python dependency extra; the base music-cli install plus `ffplay` is enough.

## Client use

```sh
mc ai play -m ace-music-v1-flash -p "warm piano focus music" -d 30
mc ai play -m ace-music-v1-flash -p "a short synth motif" -d 12 --lyrics ""
```

Optionally make ACE the default model, then restart the daemon so it reloads configuration:

```sh
mc ai model default ace-music-v1-flash
mc daemon restart
```

- Duration range: 2-300 seconds. The `mc ai play` CLI default is 15 seconds unless `-d` is supplied.
- Lyrics are optional for ACE Music and are sent as structured `lyrics`, separate from the exact prompt text.
- The prompt is sent unchanged as `caption`; music-cli does not append its local looping suffix for remote models.
- Generated files are local normal AI tracks: `mc ai list`, `mc ai replay N`, and `mc ai remove N` work as usual.
- Replay of an existing file is local and does not call the remote service. Regenerating a missing file uses the model stored in the track metadata.
- Remote models are endpoint-managed. `mc ai model download` and `mc ai model delete` intentionally do not manage local Hugging Face cache entries for them.
- Remote services may retain prompts, lyrics, or generated audio according to their own policy. Use an endpoint you control when that matters.

Restart the music-cli daemon after changing remote model configuration (`mc daemon restart`, or stop/start it with your usual commands). This does **not** require restarting an already running ACE server.

## Endpoint configuration examples

On a Mac, edit `~/.config/music-cli/config.toml`. If these tables already exist, edit the keys inside them rather than duplicating TOML table headers. These are examples only, not product defaults beyond the built-in loopback profile.

Partially override the built-in profile:

```toml
[ai.models.ace-music-v1-flash.extra_params]
endpoint = "http://127.0.0.1:23765"
timeout_seconds = 540

[ai.models.ace-music-v1-flash.extra_params.options]
seed = 123
```

Add a second independent endpoint profile:

```toml
[ai.models.my-remote-music]
model_type = "remote"
description = "My remote music endpoint"
enabled = true
supports_lyrics = true
min_duration = 2
max_duration = 300

[ai.models.my-remote-music.extra_params]
protocol = "acemusic"
endpoint = "http://127.0.0.1:23766"
timeout_seconds = 540

[ai.models.my-remote-music.extra_params.options]
seed = 123
```

`extra_params.options` is a TOML table of static JSON fields added to every request for that model, such as `seed` or a server-side `model` selector. Request-controlled keys (`caption`, `duration`, and `lyrics`) are always set by music-cli. `timeout_seconds` covers the whole remote operation, must satisfy `0 < timeout_seconds <= 570`, and defaults to 120 seconds for custom remote profiles.

For a simple JSON-to-WAV service, use `protocol = "json_wav"`; music-cli POSTs one JSON object directly to the endpoint and expects a WAV response:

```toml
[ai.models.custom-json-audio]
model_type = "remote"
supports_lyrics = true
min_duration = 2
max_duration = 300

[ai.models.custom-json-audio.extra_params]
protocol = "json_wav"
endpoint = "http://127.0.0.1:9000/generate"
timeout_seconds = 120

[ai.models.custom-json-audio.extra_params.options]
model = "custom"
```

The posted body has this shape:

```json
{"model":"custom","prompt":"exact user prompt","duration":30,"lyrics":""}
```

New protocols can be registered in the small `_PROTOCOLS` dispatch table in `music_cli/sources/remote_audio.py`; generation and daemon code only know that a model is remote, not which protocol it uses.

## ACE protocol contract

For `protocol = "acemusic"`, music-cli expects:

1. `GET /api/identity` -> JSON object with `"service": "acemusic"`.
2. `POST /api/sessions` with JSON like:
   ```json
   {"caption":"exact user prompt","duration":30,"lyrics":""}
   ```
   plus any configured `options` fields.
3. `GET /api/sessions/<id>` until the status is no longer `created`, `queued`, or `running`.
4. `"status": "complete"`, then `GET /api/sessions/<id>/wav` as a nonempty PCM WAV.

Endpoint URLs may be `http` or `https` and may include a fixed path prefix. Credentials, query strings, fragments, redirects, remote-supplied filenames, and arbitrary returned URLs are not followed.

## SSH loopback example

When the service listens on loopback on a remote host, forward the same local port:

```sh
ssh -NT -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:23765:127.0.0.1:23765 dgx
```

`dgx` is only an example SSH host alias. Then check readiness before generating:

```sh
curl --noproxy '*' -fsS http://127.0.0.1:23765/api/identity
curl --noproxy '*' -fsS http://127.0.0.1:23765/api/startup
```

A `503` generally means the service is still warming up.

## Reference server setup on Linux arm64

Upstream server documentation lives in the official repository: <https://github.com/ACE-Music/ACE-Music-V1-Flash> (see its README and `docs/`). The following was proven against upstream source commit `54cc0996633b726a1d01c7cec9e05816ef9b758e` on Ubuntu arm64 with an NVIDIA GB10. It is a configurable example, not a music-cli default, and it does not require restarting an already running server.

From a private test directory containing an upstream checkout in `src`:

```sh
cd src
uv sync --locked --python 3.13 --extra pytorch --extra vllm
cargo build --release --locked -j 4
```

Download model weights beside the checkout. Because the current `hf` CLI can treat positional include patterns unexpectedly, download the top-level `config.json` separately as well:

```sh
uvx --from huggingface-hub hf download ACE-Music/ACE-Music-V1-Flash \
  --revision 5d871e92f030e22ff9f2f8b1c61c78ffc7de6549 \
  --local-dir ../models --include 'lm/*' 'dit/*' 'decoder/*'
uvx --from huggingface-hub hf download ACE-Music/ACE-Music-V1-Flash \
  --revision 5d871e92f030e22ff9f2f8b1c61c78ffc7de6549 \
  config.json --local-dir ../models
```

Example loopback service launch from `src` (relative paths resolve to sibling `../models` and `../outputs`):

```sh
source .venv/bin/activate
ACEMUSIC_AUTO_CONFIG=0 ACEMUSIC_PYTHON="$PWD/.venv/bin/python" \
  ./target/release/acemusic serve --models "$PWD/../models" --out "$PWD/../outputs" \
  --port 23765 --backend pytorch --lm-backend vllm --precision bf16 \
  --gpu-memory-utilization 0.2 --kv-cache-memory-bytes 4294967296
```

Keep the service bound to loopback. Do not expose port 23765 publicly; use an SSH loopback tunnel when the server is on another machine.
