"""Small stdlib-only client for remote audio generation endpoints."""

from __future__ import annotations

import http.client
import json
import re
import tempfile
import time
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from .ai_models.model_config import ModelConfig

_JSON_LIMIT = 1024 * 1024
_WAV_LIMIT = 256 * 1024 * 1024
_CHUNK_SIZE = 64 * 1024


class RemoteAudioError(Exception):
    """Client-safe remote generation failure."""


def _invalid_endpoint() -> RemoteAudioError:
    return RemoteAudioError("Invalid remote music endpoint configuration.")


def _unreachable() -> RemoteAudioError:
    return RemoteAudioError(
        "Cannot reach the remote music service. Check the endpoint or SSH tunnel."
    )


def _timeout() -> RemoteAudioError:
    return RemoteAudioError("Remote music service timed out.")


class RemoteClient:
    """HTTP JSON/WAV client bound to one fixed endpoint and deadline."""

    def __init__(self, endpoint: str, timeout_seconds: float):
        try:
            parts = urlsplit(endpoint)
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                raise ValueError
            if parts.username is not None or parts.password is not None:
                raise ValueError
            if parts.query or parts.fragment:
                raise ValueError
            port = parts.port
        except (ValueError, TypeError) as exc:
            raise _invalid_endpoint() from exc

        self._host = parts.hostname
        self._port = port
        self._https = parts.scheme == "https"
        self._prefix = parts.path
        self._deadline = time.monotonic() + timeout_seconds

    def remaining(self) -> float:
        """Seconds left in the whole remote generation operation."""
        return max(0.0, self._deadline - time.monotonic())

    def _remaining_or_timeout(self) -> float:
        remaining = self.remaining()
        if remaining <= 0:
            raise _timeout()
        return remaining

    def _refresh_timeout(self, connection: http.client.HTTPConnection) -> None:
        remaining = self._remaining_or_timeout()
        if connection.sock is not None:
            connection.sock.settimeout(remaining)

    def _path(self, path: str) -> str:
        suffix = path.lstrip("/")
        if not suffix:
            return self._prefix or "/"
        return f"{self._prefix.rstrip('/')}/{suffix}" if self._prefix else f"/{suffix}"

    def _response(
        self, path: str, body: dict | None, accept: str
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        timeout = self._remaining_or_timeout()
        connection_type = http.client.HTTPSConnection if self._https else http.client.HTTPConnection
        connection = connection_type(self._host, self._port, timeout=timeout)
        payload = None
        headers = {"Accept": accept}
        if body is not None:
            try:
                payload = json.dumps(body, separators=(",", ":"), allow_nan=False).encode("utf-8")
            except (TypeError, ValueError) as exc:
                connection.close()
                raise RemoteAudioError("Invalid remote music options configuration.") from exc
            headers["Content-Type"] = "application/json"
        try:
            connection.request(
                "POST" if body is not None else "GET", self._path(path), payload, headers
            )
            self._refresh_timeout(connection)
            response = connection.getresponse()
        except TimeoutError as exc:
            connection.close()
            raise _timeout() from exc
        except (OSError, http.client.HTTPException) as exc:
            connection.close()
            raise _unreachable() from exc
        except RemoteAudioError:
            connection.close()
            raise

        if not 200 <= response.status < 300:
            status = response.status
            response.close()
            connection.close()
            if status == 503:
                raise RemoteAudioError("Remote music service is still warming up. Try again later.")
            raise RemoteAudioError("Remote music service request failed.")
        return connection, response

    @staticmethod
    def _content_length(response: http.client.HTTPResponse) -> int | None:
        value = response.getheader("Content-Length")
        if value is None:
            return None
        try:
            length = int(value)
        except ValueError as exc:
            raise RemoteAudioError("Remote music service returned a malformed response.") from exc
        if length < 0:
            raise RemoteAudioError("Remote music service returned a malformed response.")
        return length

    def _chunks(
        self,
        connection: http.client.HTTPConnection,
        response: http.client.HTTPResponse,
        limit: int,
        oversize_error: RemoteAudioError,
        incomplete_error: RemoteAudioError,
    ) -> Iterator[bytes]:
        length = self._content_length(response)
        if length is not None and length > limit:
            raise oversize_error
        total = 0
        while True:
            self._refresh_timeout(connection)
            try:
                chunk = response.read1(min(_CHUNK_SIZE, limit - total + 1))
            except TimeoutError as exc:
                raise _timeout() from exc
            except (http.client.HTTPException, OSError) as exc:
                raise incomplete_error from exc
            self._remaining_or_timeout()
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise oversize_error
            yield chunk
        if length is not None and total != length:
            raise incomplete_error

    def json(self, path: str, body: dict | None = None) -> dict:
        """Read a bounded JSON object from the endpoint."""
        connection, response = self._response(path, body, "application/json")
        try:
            raw = b"".join(
                self._chunks(
                    connection,
                    response,
                    _JSON_LIMIT,
                    RemoteAudioError("Remote music service returned a malformed response."),
                    RemoteAudioError("Remote music service returned an incomplete response."),
                )
            )
            try:
                value = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RemoteAudioError("Remote music service returned invalid JSON.") from exc
            if not isinstance(value, dict):
                raise RemoteAudioError("Remote music service returned invalid JSON.")
            return value
        finally:
            response.close()
            connection.close()

    def wav(self, path: str, destination: Path, body: dict | None = None) -> None:
        """Stream a bounded WAV response atomically to ``destination``."""
        connection, response = self._response(path, body, "audio/wav")
        temporary_name = None
        try:
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                temporary = tempfile.NamedTemporaryFile("wb", delete=False, dir=destination.parent)
            except OSError as exc:
                raise RemoteAudioError("Cannot write the generated audio file.") from exc
            temporary_name = temporary.name
            total = 0
            chunks = self._chunks(
                connection,
                response,
                _WAV_LIMIT,
                RemoteAudioError("Remote music service returned invalid audio."),
                RemoteAudioError("Remote music service returned an incomplete response."),
            )
            try:
                with temporary:
                    for chunk in chunks:
                        total += len(chunk)
                        temporary.write(chunk)
            except OSError as exc:
                raise RemoteAudioError("Cannot write the generated audio file.") from exc
            if total == 0:
                raise RemoteAudioError("Remote music service returned an incomplete response.")
            _validate_wav(Path(temporary_name))
            try:
                Path(temporary_name).replace(destination)
            except OSError as exc:
                raise RemoteAudioError("Cannot write the generated audio file.") from exc
            temporary_name = None
        finally:
            response.close()
            connection.close()
            if temporary_name is not None:
                try:
                    Path(temporary_name).unlink(missing_ok=True)
                except OSError:
                    pass


def _validate_wav(path: Path) -> None:
    try:
        with wave.open(str(path), "rb") as audio:
            channels = audio.getnchannels()
            sample_width = audio.getsampwidth()
            frames = audio.getnframes()
            if (
                audio.getcomptype() != "NONE"
                or channels <= 0
                or sample_width <= 0
                or audio.getframerate() <= 0
                or frames <= 0
            ):
                raise wave.Error("invalid PCM wav")
            audio.setpos(frames - 1)
            if len(audio.readframes(1)) != channels * sample_width:
                raise wave.Error("truncated PCM wav")
    except (wave.Error, EOFError, OSError) as exc:
        raise RemoteAudioError("Remote music service returned invalid audio.") from exc


def _acemusic(client: RemoteClient, params: dict, destination: Path) -> None:
    if client.json("/api/identity").get("service") != "acemusic":
        raise RemoteAudioError("Expected an ACE Music endpoint. Check the endpoint or SSH tunnel.")
    session = client.json("/api/sessions", params)
    session_id = session.get("id")
    if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", session_id):
        raise RemoteAudioError("Remote music service returned a malformed response.")
    path = f"/api/sessions/{session_id}"
    while session.get("status") in ("created", "queued", "running"):
        delay = min(1, client.remaining())
        if delay <= 0:
            raise _timeout()
        time.sleep(delay)
        session = client.json(path)
    if session.get("status") != "complete":
        raise RemoteAudioError("Remote music service did not complete generation.")
    client.wav(path + "/wav", destination)


def _json_wav(client: RemoteClient, params: dict, destination: Path) -> None:
    params["prompt"] = params.pop("caption")
    client.wav("", destination, params)


_PROTOCOLS = {"acemusic": _acemusic, "json_wav": _json_wav}


def generate_remote(
    config: ModelConfig,
    prompt: str,
    duration: int,
    lyrics: str | None,
    destination: Path,
) -> None:
    """Generate audio through the configured remote protocol."""
    settings = config.extra_params
    if not isinstance(settings, dict):
        raise RemoteAudioError("Invalid remote music model configuration.")
    endpoint = settings.get("endpoint")
    protocol = settings.get("protocol")
    timeout_seconds = settings.get("timeout_seconds", 120)
    options = settings.get("options", {})
    if not isinstance(endpoint, str) or not endpoint:
        raise _invalid_endpoint()
    if not isinstance(protocol, str) or protocol not in _PROTOCOLS:
        raise RemoteAudioError("Invalid remote music protocol configuration.")
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, int | float)
        or not 0 < timeout_seconds <= 570
    ):
        raise RemoteAudioError("Invalid remote music timeout configuration.")
    if not isinstance(options, dict):
        raise RemoteAudioError("Invalid remote music options configuration.")
    try:
        json.dumps(options, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise RemoteAudioError("Invalid remote music options configuration.") from exc

    params = {**options, "caption": prompt, "duration": duration, "lyrics": lyrics or ""}
    client = RemoteClient(endpoint, timeout_seconds)
    _PROTOCOLS[protocol](client, params, destination)
