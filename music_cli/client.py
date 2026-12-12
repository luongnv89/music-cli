"""Client for communicating with the music-cli daemon."""

import json
import logging
from dataclasses import dataclass
from typing import Any

from .config import get_config
from .platform import get_ipc_client
from .platform.ipc import IPCClient

logger = logging.getLogger(__name__)

# Constants
SOCKET_BUFFER_SIZE = 4096
MAX_RESPONSE_SIZE = 10 * 1024 * 1024  # 10MB limit
DEFAULT_TIMEOUT = 10.0
AI_TIMEOUT = 600.0  # 10 minutes for AI generation
YOUTUBE_TIMEOUT = 60.0  # 1 minute for YouTube URL extraction


@dataclass(frozen=True)
class PlayRequest:
    """Playback request payload for `DaemonClient.play`.

    Groups the play parameters so the client method stays under the
    argument-count gate (F-CLEAN-011) and callers pass one value.
    """

    mode: str = "radio"
    source: str | None = None
    mood: str | None = None
    auto: bool = False
    duration: int = 30
    index: int | None = None

    def to_args(self) -> dict:
        """Render the daemon's flat `play` args, omitting unset optionals."""
        args: dict = {"mode": self.mode, "auto": self.auto}
        if self.source:
            args["source"] = self.source
        if self.mood:
            args["mood"] = self.mood
        if self.duration:
            args["duration"] = self.duration
        if self.index:
            args["index"] = self.index
        return args


class DaemonClient:
    """Client for sending commands to the daemon.

    Uses platform-appropriate IPC:
    - Linux/macOS: Unix domain sockets
    - Windows: TCP localhost
    """

    def __init__(self):
        self.config = get_config()
        self.socket_path = self.config.socket_path
        # Platform-specific IPC client (Unix sockets or TCP)
        self._ipc_client: IPCClient = get_ipc_client()

    def _default_timeout(self, command: str, args: dict) -> float:
        """Pick a timeout suited to *command* when the caller gave none."""
        # Use longer timeout for AI commands
        if command == "play" and args.get("mode") == "ai":
            return AI_TIMEOUT
        if command == "play" and args.get("mode") in ("youtube", "yt"):
            return YOUTUBE_TIMEOUT
        if command == "ai_play":
            return AI_TIMEOUT
        return DEFAULT_TIMEOUT

    def _build_request(self, command: str, args: dict) -> dict:
        """Build the framed request payload (protocol layer)."""
        return {
            "command": command,
            "args": args,
            "token": self.config.read_auth_token(),
        }

    def _round_trip(self, request: dict, timeout: float) -> bytes:
        """Send *request* over IPC and collect the raw response bytes.

        Transport layer only — connect, write, read-until-EOF, close.
        Raises ConnectionError when the daemon cannot be reached, stops
        answering within *timeout* or drops the connection.
        """
        sock = self._ipc_client.connect(self.socket_path, timeout)
        try:
            sock.sendall(json.dumps(request).encode())

            # Receive response with size limit
            response_data = b""
            while len(response_data) < MAX_RESPONSE_SIZE:
                chunk = sock.recv(SOCKET_BUFFER_SIZE)
                if not chunk:
                    break
                response_data += chunk
        except TimeoutError as e:
            raise ConnectionError(f"Daemon not responding (timeout after {timeout:g}s)") from e
        except ConnectionError:
            raise
        except OSError as e:
            raise ConnectionError(f"Connection failed: {e}") from e
        finally:
            sock.close()
        return response_data

    def _decode_response(self, response_data: bytes) -> dict[str, Any]:
        """Map raw response bytes to a result dict (protocol layer).

        Transport-level failures become error payloads instead of exceptions,
        mirroring how the daemon reports command failures.
        """
        if len(response_data) >= MAX_RESPONSE_SIZE:
            logger.warning("Response from daemon exceeded size limit")
            return {"error": "Response too large from daemon"}

        if not response_data:
            return {"error": "Empty response from daemon"}

        try:
            return json.loads(response_data.decode())
        except json.JSONDecodeError as e:
            logger.warning(f"Invalid JSON response from daemon: {e}")
            return {"error": "Invalid response from daemon"}

    def send_command(
        self, command: str, args: dict | None = None, timeout: float | None = None
    ) -> dict[str, Any]:
        """Send a command to the daemon and get response.

        Args:
            command: Command name (play, stop, pause, resume, status, etc.)
            args: Command arguments
            timeout: Socket timeout in seconds (default: 10s, AI commands: 300s)

        Returns:
            Response dictionary from daemon

        Raises:
            ConnectionError: If daemon is not running
        """
        if args is None:
            args = {}

        if timeout is None:
            timeout = self._default_timeout(command, args)

        request = self._build_request(command, args)
        response_data = self._round_trip(request, timeout)
        return self._decode_response(response_data)

    def ping(self) -> bool:
        """Check if daemon is running and responsive."""
        try:
            response = self.send_command("ping")
            return response.get("status") == "ok"
        except ConnectionError:
            return False

    def play(self, request: PlayRequest) -> dict:
        """Start playback.

        Args:
            request: Playback parameters (mode, source, mood, auto, duration, index).
        """
        return self.send_command("play", request.to_args())

    def stop(self) -> dict:
        """Stop playback."""
        return self.send_command("stop")

    def pause(self) -> dict:
        """Pause playback."""
        return self.send_command("pause")

    def resume(self) -> dict:
        """Resume playback."""
        return self.send_command("resume")

    def status(self) -> dict:
        """Get current status."""
        return self.send_command("status")

    def next_track(self) -> dict:
        """Skip to next track (auto-play mode)."""
        return self.send_command("next")

    def set_volume(self, level: int) -> dict:
        """Set volume level (0-100)."""
        return self.send_command("volume", {"level": level})

    def get_volume(self) -> int:
        """Get current volume level."""
        response = self.send_command("volume")
        return response.get("volume", 80)

    def list_radios(self) -> list[dict]:
        """List available radio stations."""
        response = self.send_command("list_radios")
        return response.get("stations", [])

    def list_history(self, limit: int = 20) -> list[dict] | dict[str, Any]:
        """List playback history, or the daemon's error payload."""
        response = self.send_command("list_history", {"limit": limit})
        if "error" in response:
            return response
        return response.get("history", [])

    def ai_list(self) -> list[dict] | dict[str, Any]:
        """List all AI-generated tracks, or the daemon's error payload."""
        response = self.send_command("ai_list")
        if "error" in response:
            return response
        return response.get("tracks", [])

    def ai_play(
        self,
        prompt: str | None = None,
        duration: int = 5,
        mood: str | None = None,
        model: str | None = None,
        lyrics: str | None = None,
    ) -> dict:
        """Generate and play AI music.

        Args:
            prompt: Custom prompt for generation (optional).
            duration: Duration in seconds.
            mood: Mood for context-based generation.
            model: Model ID to use (e.g., 'musicgen-small'). If None, uses default.
            lyrics: Optional lyrics for lyrics-conditioned models.

        Returns:
            Response dict with track info or error.
        """
        args: dict = {"duration": duration}
        if prompt:
            args["prompt"] = prompt
        if mood:
            args["mood"] = mood
        if model:
            args["model"] = model
        if lyrics is not None:
            args["lyrics"] = lyrics
        return self.send_command("ai_play", args, timeout=AI_TIMEOUT)

    def ai_replay(self, index: int, regenerate: bool = False) -> dict:
        """Replay an AI track by index.

        Args:
            index: 1-based index of the track.
            regenerate: If True, regenerate the track even if file exists.

        Returns:
            Response dict with track info or error.
        """
        args = {"index": index, "regenerate": regenerate}
        timeout = AI_TIMEOUT if regenerate else DEFAULT_TIMEOUT
        return self.send_command("ai_replay", args, timeout=timeout)

    def ai_remove(self, index: int) -> dict:
        """Remove an AI track and its audio file.

        Args:
            index: 1-based index of the track.

        Returns:
            Response dict with removed track info or error.
        """
        return self.send_command("ai_remove", {"index": index})

    def youtube_cached(self) -> dict:
        return self.send_command("youtube_history_list")

    def youtube_play(self, index: int) -> dict:
        return self.send_command("youtube_history_play", {"index": index})

    def youtube_remove(self, index: int) -> dict:
        return self.send_command("youtube_history_remove", {"index": index})

    def youtube_clear(self) -> dict:
        return self.send_command("youtube_history_clear")


def get_client() -> DaemonClient:
    """Get a daemon client instance."""
    return DaemonClient()
