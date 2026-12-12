"""Remote audio transport and daemon integration tests."""

from __future__ import annotations

import http.client
import io
import json
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from music_cli.ai_tracks import AITracksManager
from music_cli.config import Config
from music_cli.model_manager import ModelManager
from music_cli.sources.ai_models.model_config import ModelConfig
from music_cli.sources.remote_audio import RemoteAudioError, generate_remote
from tests.test_daemon_commands import _command_roundtrip, _make_command_daemon


def wav_bytes(frames: int = 16) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


class RemoteState:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.identity = "acemusic"
        self.session_id = "test-session"
        self.initial_status = "queued"
        self.poll_status = "complete"
        self.post_status = 200
        self.wav = wav_bytes()
        self.pause = 0.0


@pytest.fixture
def remote_server():
    state = RemoteState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format, *args):
            return

        def body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(length) or b"{}")

        def send_json(self, value: dict, status: int = 200) -> None:
            raw = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def send_wav(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(state.wav)))
            self.end_headers()
            self.wfile.write(state.wav)

        def do_GET(self) -> None:
            state.requests.append({"method": "GET", "path": self.path})
            if self.path.endswith("/api/identity"):
                self.send_json({"service": state.identity})
            elif self.path.endswith(f"/api/sessions/{state.session_id}/wav"):
                self.send_wav()
            elif self.path.endswith(f"/api/sessions/{state.session_id}"):
                self.send_json({"id": state.session_id, "status": state.poll_status})
            else:
                self.send_json({"error": "not found"}, 404)

        def do_POST(self) -> None:
            data = self.body()
            state.requests.append({"method": "POST", "path": self.path, "json": data})
            if state.pause:
                time.sleep(state.pause)
            if self.path.endswith("/api/sessions"):
                if state.post_status != 200:
                    self.send_json({"error": "secret server detail"}, state.post_status)
                else:
                    self.send_json({"id": state.session_id, "status": state.initial_status})
            elif self.path.endswith("/json-wav/"):
                self.send_wav()
            else:
                self.send_json({"error": "not found"}, 404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    state.port = server.server_address[1]
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def remote_config(endpoint: str, protocol: str = "acemusic", **extra) -> ModelConfig:
    return ModelConfig(
        id="remote-test",
        hf_model_id="remote-test",
        model_type="remote",
        extra_params={
            "protocol": protocol,
            "endpoint": endpoint,
            "timeout_seconds": extra.pop("timeout_seconds", 5),
            **extra,
        },
    )


def test_acemusic_transport_preserves_prefix_prompt_options_and_writes_valid_wav(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    remote_server.initial_status = "complete"
    config = remote_config(
        f"http://127.0.0.1:{remote_server.port}/prefix",
        options={"seed": 42, "model": "flash"},
    )
    destination = tmp_path / "out.wav"

    generate_remote(config, "exact prompt, unchanged", 12, "la la", destination)

    post = next(r for r in remote_server.requests if r["method"] == "POST")
    assert post["path"] == "/prefix/api/sessions"
    assert post["json"] == {
        "seed": 42,
        "model": "flash",
        "caption": "exact prompt, unchanged",
        "duration": 12,
        "lyrics": "la la",
    }
    assert remote_server.requests[-1]["path"] == "/prefix/api/sessions/test-session/wav"
    with wave.open(str(destination), "rb") as audio:
        assert audio.getnframes() > 0


def test_json_wav_protocol_posts_exact_body_to_endpoint_prefix(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    config = remote_config(
        f"http://127.0.0.1:{remote_server.port}/json-wav/",
        protocol="json_wav",
        options={"model": "custom"},
    )
    destination = tmp_path / "custom.wav"

    generate_remote(config, "custom caption", 9, "words", destination)

    assert remote_server.requests == [
        {
            "method": "POST",
            "path": "/json-wav/",
            "json": {
                "model": "custom",
                "prompt": "custom caption",
                "duration": 9,
                "lyrics": "words",
            },
        }
    ]
    assert destination.exists()


def test_wrong_identity_sends_no_generation_prompt(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    remote_server.identity = "other-service"
    config = remote_config(f"http://127.0.0.1:{remote_server.port}")

    with pytest.raises(RemoteAudioError, match="Expected an ACE Music endpoint"):
        generate_remote(config, "secret prompt", 5, None, tmp_path / "out.wav")

    assert not any(r["method"] == "POST" for r in remote_server.requests)


@pytest.mark.parametrize("failure", ["failed", "stopped", "paused", "pausing", "malformed"])
def test_acemusic_noncomplete_statuses_are_safe_errors(
    tmp_path: Path, remote_server: RemoteState, failure: str
) -> None:
    remote_server.initial_status = failure
    config = remote_config(f"http://127.0.0.1:{remote_server.port}")

    with pytest.raises(RemoteAudioError, match="did not complete generation"):
        generate_remote(config, "prompt", 5, None, tmp_path / "out.wav")


def test_503_invalid_and_truncated_wav_leave_no_final_or_temp_files(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    config = remote_config(f"http://127.0.0.1:{remote_server.port}")
    remote_server.post_status = 503
    with pytest.raises(RemoteAudioError, match="warming up"):
        generate_remote(config, "prompt", 5, None, tmp_path / "out.wav")

    remote_server.post_status = 200
    remote_server.initial_status = "complete"
    for bad in (b"not a wav", wav_bytes()[:-1]):
        remote_server.wav = bad
        with pytest.raises(RemoteAudioError):
            generate_remote(config, "prompt", 5, None, tmp_path / "out.wav")
    assert list(tmp_path.iterdir()) == []


def test_acemusic_invalid_session_id_is_rejected_before_polling(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    remote_server.session_id = "../bad"
    config = remote_config(f"http://127.0.0.1:{remote_server.port}")

    with pytest.raises(RemoteAudioError, match="malformed response"):
        generate_remote(config, "prompt", 5, None, tmp_path / "out.wav")

    assert [(r["method"], r["path"]) for r in remote_server.requests] == [
        ("GET", "/api/identity"),
        ("POST", "/api/sessions"),
    ]
    assert not (tmp_path / "out.wav").exists()


def test_wav_body_deadline_expires_before_file_is_published(
    tmp_path: Path, remote_server: RemoteState, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote_server.initial_status = "complete"
    config = remote_config(f"http://127.0.0.1:{remote_server.port}", timeout_seconds=2)
    clock = [100.0]
    real_read1 = http.client.HTTPResponse.read1

    def advancing_read1(response: http.client.HTTPResponse, amount: int) -> bytes:
        chunk = real_read1(response, amount)
        if chunk and response.getheader("Content-Type") == "audio/wav":
            clock[0] += 3.0
        return chunk

    fake_time = SimpleNamespace(monotonic=lambda: clock[0], sleep=time.sleep)
    monkeypatch.setattr("music_cli.sources.remote_audio.time", fake_time)
    monkeypatch.setattr(http.client.HTTPResponse, "read1", advancing_read1)

    with pytest.raises(RemoteAudioError, match="timed out"):
        generate_remote(config, "prompt", 5, None, tmp_path / "out.wav")

    assert list(tmp_path.iterdir()) == []


def test_remote_timeout_and_invalid_configuration_are_safe(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    remote_server.initial_status = "complete"
    remote_server.pause = 0.4
    config = remote_config(f"http://127.0.0.1:{remote_server.port}", timeout_seconds=0.1)
    with pytest.raises(RemoteAudioError, match="timed out"):
        generate_remote(config, "prompt", 5, None, tmp_path / "out.wav")

    bad = remote_config("https://user:secret@example.com")
    with pytest.raises(RemoteAudioError, match="Invalid remote music endpoint"):
        generate_remote(bad, "prompt", 5, None, tmp_path / "out.wav")


def write_remote_config(config_dir: Path, port: int, *, disabled: bool = False) -> None:
    enabled = "false" if disabled else "true"
    (config_dir / "config.toml").write_text(
        f"""
[ai]
default_model = "ace-music-v1-flash"

[ai.models.ace-music-v1-flash]
enabled = {enabled}

[ai.models.ace-music-v1-flash.extra_params]
endpoint = "http://127.0.0.1:{port}/prefix"
timeout_seconds = 10

[ai.models.ace-music-v1-flash.extra_params.options]
seed = 123

[ai.models.custom-remote]
model_type = "remote"
description = "Custom JSON WAV"
supports_lyrics = true

[ai.models.custom-remote.extra_params]
protocol = "json_wav"
endpoint = "http://127.0.0.1:{port}/json-wav/"
timeout_seconds = 10

[ai.models.custom-remote.extra_params.options]
model = "custom"
""".lstrip()
    )


def real_remote_daemon(tmp_path: Path, port: int, *, disabled: bool = False):
    config_dir = tmp_path / "cfg"
    config_dir.mkdir(parents=True)
    write_remote_config(config_dir, port, disabled=disabled)
    daemon = _make_command_daemon(tmp_path)
    daemon.config = Config(config_dir=config_dir)
    daemon.ai_tracks = AITracksManager(tmp_path / "ai_tracks.json")
    return daemon


async def test_daemon_default_remote_generation_and_stored_model_regeneration(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    daemon = real_remote_daemon(tmp_path, remote_server.port)

    with patch("music_cli.sources.ai_generator.is_ai_available", return_value=False):
        response = await _command_roundtrip(
            daemon,
            "ai_play",
            {"prompt": "exactly this prompt", "duration": 12, "lyrics": "sing this"},
        )

    assert response["status"] == "playing"
    source = Path(response["track"]["source"])
    with wave.open(str(source), "rb") as audio:
        assert audio.getnframes() > 0
    posts = [r for r in remote_server.requests if r["method"] == "POST"]
    assert posts[0]["path"] == "/prefix/api/sessions"
    assert posts[0]["json"] == {
        "seed": 123,
        "caption": "exactly this prompt",
        "duration": 12,
        "lyrics": "sing this",
    }
    stored = daemon.ai_tracks.get_by_index(1)
    assert stored is not None
    assert stored.model == "ace-music-v1-flash"
    assert stored.file_path == str(source)

    requests_before_replay = len(remote_server.requests)
    replayed = await _command_roundtrip(daemon, "ai_replay", {"index": 1})
    assert replayed["status"] == "playing"
    assert len(remote_server.requests) == requests_before_replay

    remote_server.initial_status = "complete"
    daemon.config.set_default_ai_model("custom-remote")
    source.unlink()
    regenerated = await _command_roundtrip(daemon, "ai_replay", {"index": 1, "regenerate": True})
    assert regenerated["status"] == "playing"
    assert regenerated["regenerated"] is True
    posts = [r for r in remote_server.requests if r["method"] == "POST"]
    assert len(posts) == 2
    assert posts[1]["path"] == "/prefix/api/sessions"
    assert posts[1]["json"]["caption"] == "exactly this prompt"


async def test_daemon_second_remote_profile_json_wav_uses_exact_endpoint(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    daemon = real_remote_daemon(tmp_path, remote_server.port)

    response = await _command_roundtrip(
        daemon,
        "ai_play",
        {"prompt": "profile two", "duration": 7, "lyrics": "words", "model": "custom-remote"},
    )

    assert response["status"] == "playing"
    assert remote_server.requests[-1] == {
        "method": "POST",
        "path": "/json-wav/",
        "json": {"model": "custom", "prompt": "profile two", "duration": 7, "lyrics": "words"},
    }


async def test_daemon_invalid_remote_wav_is_not_persisted(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    remote_server.initial_status = "complete"
    remote_server.wav = b"not a wav"
    daemon = real_remote_daemon(tmp_path, remote_server.port)

    response = await _command_roundtrip(daemon, "ai_play", {"prompt": "bad audio", "duration": 5})

    assert response["error"] == "Remote music service returned invalid audio."
    assert daemon.ai_tracks.count() == 0
    assert list(daemon.config.ai_music_dir.iterdir()) == []


async def test_daemon_remote_guards_invalid_disabled_and_local_dependency_hint(
    tmp_path: Path, remote_server: RemoteState
) -> None:
    daemon = real_remote_daemon(tmp_path, remote_server.port)
    invalid = await _command_roundtrip(daemon, "ai_play", {"prompt": "x", "model": "ghost"})
    assert "Unknown or disabled model" in invalid["error"]

    disabled = real_remote_daemon(tmp_path / "disabled", remote_server.port, disabled=True)
    response = await _command_roundtrip(disabled, "ai_play", {"prompt": "x"})
    assert response["error"] == "No enabled AI model is configured"

    (tmp_path / "local").mkdir()
    local = _make_command_daemon(tmp_path / "local")
    local.config = Config(config_dir=tmp_path / "local-cfg")
    with patch("music_cli.sources.ai_generator.is_ai_available", return_value=False):
        response = await _command_roundtrip(local, "ai_play", {"prompt": "x"})
    assert "Install with" in response["error"]


def test_remote_profile_defaults_and_generator_availability(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        '[ai]\ndefault_model = "ace-music-v1-flash"\n\n[ai.models.custom-remote]\nmodel_type = "remote"\n'
    )
    config = Config(config_dir=tmp_path)
    model = config.get_ai_models_config().get_model("ace-music-v1-flash")
    assert model is not None
    assert model.model_type == "remote"
    assert model.hf_model_id == "ACE-Music/ACE-Music-V1-Flash"

    custom = config.get_ai_models_config().get_model("custom-remote")
    assert custom is not None
    assert custom.hf_model_id == "custom-remote"

    from music_cli.sources.ai_generator import AIGenerator, is_remote_model

    assert is_remote_model(config) is True
    with patch("music_cli.sources.ai_generator.is_ai_available", return_value=False):
        assert AIGenerator(output_dir=tmp_path / "out", config=config).available is True


def test_remote_model_manager_cache_guards_and_listing(tmp_path: Path) -> None:
    config = Config(config_dir=tmp_path)
    manager = ModelManager(config)
    model = manager.get_model("ace-music-v1-flash")

    assert model is not None
    assert model.is_remote is True
    assert model.is_downloaded is False
    ok, message = manager.download_model("ace-music-v1-flash")
    assert ok is False
    assert "remote-managed" in message
    ok, message, freed = manager.delete_model("ace-music-v1-flash")
    assert (ok, freed) == (False, 0)
    assert "remote-managed" in message

    from music_cli.cli.ai_models import ai_models_list

    with patch("music_cli.cli.ai_models.get_config", return_value=config):
        result = CliRunner().invoke(ai_models_list)
    assert result.exit_code == 0
    # A pipe gets one tab-separated record per model: id, type, status, ...
    ace = next(line for line in result.output.splitlines() if line.startswith("ace-music-v1-flash"))
    fields = ace.split("\t")
    assert fields[1:3] == ["remote", "remote"]
    assert "downloaded" not in fields and "available" not in fields
