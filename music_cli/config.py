"""Configuration management for music-cli."""

from __future__ import annotations

import locale
import logging
import os
import tomllib
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

import tomli_w

from . import __version__
from .ai_model_catalog import ACE_MUSIC_V1_FLASH_MODEL
from .platform import get_path_provider

logger = logging.getLogger(__name__)

# Playback history cap (F-PERF-002). Shared default so the config file and
# the History class agree with youtube_history's 1000-entry bound.
DEFAULT_HISTORY_MAX_ENTRIES = 1000

# Display preferences (#203): the [display] table of config.toml. A missing
# table or key means its default, so files written before it existed need no
# migration. The command line still wins over a saved value.
DISPLAY_FORMATS = ("text", "json")
# #204: the names of music_cli.cli.style.THEMES, kept here so config stays
# free of the CLI's rendering imports (a test checks the two agree).
DISPLAY_THEMES = ("default", "mono")
DEFAULT_DISPLAY_PREFERENCES: dict[str, Any] = {
    "format": "text",
    "no_color": False,
    "theme": "default",
}


def _recursive_mapping_merge(
    defaults: Mapping[str, Any], overrides: Mapping[str, Any]
) -> dict[str, Any]:
    """Merge mappings without mutating either input."""
    merged = {key: deepcopy(value) for key, value in defaults.items()}
    for key, value in overrides.items():
        default_value = merged.get(key)
        if isinstance(default_value, Mapping) and isinstance(value, Mapping):
            merged[key] = _recursive_mapping_merge(default_value, value)
        else:
            merged[key] = deepcopy(value)
    return merged


class Config:
    """Manages music-cli configuration files and directories."""

    DEFAULT_CONFIG = {
        "version": __version__,
        "player": {
            "backend": "ffplay",
            "volume": 80,
        },
        "daemon": {
            "socket_path": "~/.config/music-cli/music-cli.sock",
            "pid_file": "~/.config/music-cli/music-cli.pid",
        },
        "context": {
            "enabled": True,
            "use_ai": False,
        },
        "history": {
            "max_entries": DEFAULT_HISTORY_MAX_ENTRIES,
        },
        "display": dict(DEFAULT_DISPLAY_PREFERENCES),
        "youtube": {
            "cache": {
                "max_size_gb": 2.0,
                "enabled": True,
                "audio_format": "m4a",
                "audio_quality": "192",
            },
        },
        "ai": {
            "default_model": "musicgen-small",
            "cache": {
                "max_models": 2,
            },
            "models": {
                # MusicGen models (Meta) - Music generation
                "musicgen-small": {
                    "hf_model_id": "facebook/musicgen-small",
                    "model_type": "musicgen",
                    "description": "Fast music generation, good quality",
                    "expected_size_gb": 2.0,
                    "default_duration": 30,
                    "max_duration": 60,
                    "min_duration": 5,
                    "tokens_per_second": 50,
                    "enabled": True,
                },
                "musicgen-medium": {
                    "hf_model_id": "facebook/musicgen-medium",
                    "model_type": "musicgen",
                    "description": "Balanced speed and quality",
                    "expected_size_gb": 3.5,
                    "default_duration": 30,
                    "max_duration": 60,
                    "min_duration": 5,
                    "tokens_per_second": 50,
                    "enabled": True,
                },
                "musicgen-large": {
                    "hf_model_id": "facebook/musicgen-large",
                    "model_type": "musicgen",
                    "description": "Best quality, slower generation",
                    "expected_size_gb": 7.0,
                    "default_duration": 20,
                    "max_duration": 45,
                    "min_duration": 5,
                    "tokens_per_second": 50,
                    "enabled": True,
                },
                "musicgen-melody": {
                    "hf_model_id": "facebook/musicgen-melody",
                    "model_type": "musicgen",
                    "description": "Melody-conditioned generation",
                    "expected_size_gb": 3.5,
                    "default_duration": 30,
                    "max_duration": 60,
                    "min_duration": 5,
                    "tokens_per_second": 50,
                    "enabled": True,
                },
                "ace-music-v1-flash": deepcopy(ACE_MUSIC_V1_FLASH_MODEL),
                # MiniMax models (MiniMaxAI) - lyrics-conditioned music generation
                "minimax-music3": {
                    "hf_model_id": "MiniMaxAI/MiniMax-Music3",
                    "model_type": "minimax_music3",
                    "description": "Long-form lyrics-conditioned music generation",
                    "expected_size_gb": 24.0,
                    "default_duration": 60,
                    "max_duration": 300,
                    "min_duration": 5,
                    "tokens_per_second": 25,
                    "enabled": True,
                    "supports_lyrics": True,
                    "requires_lyrics": True,
                },
                # AudioLDM models (CVSSP) - General audio/sound effects
                "audioldm-s-full-v2": {
                    "hf_model_id": "cvssp/audioldm-s-full-v2",
                    "model_type": "audioldm",
                    "description": "Sound effects and ambient audio",
                    "expected_size_gb": 1.5,
                    "default_duration": 10,
                    "max_duration": 30,
                    "min_duration": 2,
                    "tokens_per_second": 50,
                    "enabled": True,
                    "extra_params": {
                        "num_inference_steps": 10,
                        "guidance_scale": 2.5,
                    },
                },
                "audioldm-l-full": {
                    "hf_model_id": "cvssp/audioldm-l-full",
                    "model_type": "audioldm",
                    "description": "High-quality audio generation",
                    "expected_size_gb": 3.0,
                    "default_duration": 10,
                    "max_duration": 30,
                    "min_duration": 2,
                    "tokens_per_second": 50,
                    "enabled": True,
                    "extra_params": {
                        "num_inference_steps": 10,
                        "guidance_scale": 2.5,
                    },
                },
                # Bark models (Suno) - Speech and audio synthesis
                "bark": {
                    "hf_model_id": "suno/bark",
                    "model_type": "bark",
                    "description": "Speech synthesis and audio effects",
                    "expected_size_gb": 5.0,
                    "default_duration": 10,
                    "max_duration": 15,
                    "min_duration": 2,
                    "tokens_per_second": 50,
                    "enabled": True,
                },
                "bark-small": {
                    "hf_model_id": "suno/bark-small",
                    "model_type": "bark",
                    "description": "Faster speech synthesis",
                    "expected_size_gb": 2.0,
                    "default_duration": 10,
                    "max_duration": 15,
                    "min_duration": 2,
                    "tokens_per_second": 50,
                    "enabled": True,
                },
            },
        },
        "mood_radio_map": {
            "focus": "https://streams.ilovemusic.de/iloveradio17.mp3",
            "happy": "https://streams.ilovemusic.de/iloveradio1.mp3",
            "sad": "https://streams.ilovemusic.de/iloveradio5.mp3",
            "excited": "https://streams.ilovemusic.de/iloveradio2.mp3",
            "relaxed": "http://ice1.somafm.com/groovesalad-128-mp3",
            "energetic": "http://ice1.somafm.com/defcon-128-mp3",
            "melancholic": "http://ice1.somafm.com/indiepop-128-mp3",
            "peaceful": "http://ice1.somafm.com/dronezone-128-mp3",
        },
        "time_radio_map": {
            "morning": "https://streams.ilovemusic.de/iloveradio17.mp3",
            "afternoon": "https://streams.ilovemusic.de/iloveradio1.mp3",
            "evening": "https://streams.ilovemusic.de/iloveradio5.mp3",
            "night": "https://streams.ilovemusic.de/iloveradio9.mp3",
        },
    }

    # Default radio stations content
    DEFAULT_RADIOS = """# Radio stations for music-cli
# Add one URL per line. Lines starting with # are comments.
# Format: URL or "name|URL"

# ========== ENGLISH ==========

# Chill/Lo-fi
ChillHop|https://streams.ilovemusic.de/iloveradio17.mp3
Groove Salad [SomaFM]|http://ice1.somafm.com/groovesalad-128-mp3
Drone Zone [SomaFM]|http://ice1.somafm.com/dronezone-128-mp3
Space Station Soma|http://ice1.somafm.com/spacestation-128-mp3
Hirschmilch Chillout|http://hirschmilch.de:7000/chillout.mp3
Slow Focus [NTS]|https://stream-mixtape-geo.ntslive.net/mixtape

# Electronic
Deep House|https://streams.ilovemusic.de/iloveradio14.mp3
DEF CON Radio [SomaFM]|http://ice1.somafm.com/defcon-128-mp3
Beat Blender [SomaFM]|http://ice1.somafm.com/beatblender-128-mp3
Techno [rautemusik]|https://streams.rautemusik.fm/techno/mp3-192/

# Ambient
Ambient Sleeping Pill|https://radio.stereoscenic.com/asp-h
Deep Space One [SomaFM]|http://ice1.somafm.com/deepspaceone-128-mp3

# Pop/Hits
Top Hits|https://streams.ilovemusic.de/iloveradio1.mp3
80s Hits|https://streams.ilovemusic.de/iloveradio4.mp3
BBC Radio 1|http://as-hls-ww-live.akamaized.net/pool_01505109/live/ww/bbc_radio_one/bbc_radio_one.isml/bbc_radio_one-audio%3d128000.norewind.m3u8
BBC Radio 2|http://as-hls-ww-live.akamaized.net/pool_74208725/live/ww/bbc_radio_two/bbc_radio_two.isml/bbc_radio_two-audio%3d128000.norewind.m3u8
Radio Swiss Pop|http://stream.srg-ssr.ch/m/rsp/mp3_128

# Rock
Rock Radio|https://streams.ilovemusic.de/iloveradio3.mp3
Metal [SomaFM]|http://ice1.somafm.com/metal-128-mp3
Radio Caroline|http://sc6.radiocaroline.net:8040/stream

# Indie/Alternative
KEXP|https://kexp-mp3-128.streamguys1.com/kexp128.mp3
BBC Radio 6 Music|http://as-hls-ww-live.akamaized.net/pool_81827798/live/ww/bbc_6music/bbc_6music.isml/bbc_6music-audio%3d128000.norewind.m3u8
Indie Pop Rocks [SomaFM]|http://ice1.somafm.com/indiepop-128-mp3

# Eclectic
Radio Paradise|http://stream.radioparadise.com/mp3-192
KCRW Eclectic 24|https://streams.kcrw.com/e24_mp3
WFMU|http://stream0.wfmu.org/freeform-128k
NTS Radio 1|https://stream-relay-geo.ntslive.net/stream

# Hip-Hop/R&B
BBC Radio 1Xtra|http://as-hls-ww-live.akamaized.net/pool_92079267/live/ww/bbc_1xtra/bbc_1xtra.isml/bbc_1xtra-audio%3d128000.norewind.m3u8
Capital XTRA|https://media-ice.musicradio.com/CapitalXTRANationalMP3
100% Hip Hop [NTS]|https://stream-mixtape-geo.ntslive.net/mixtape2

# Soul/Funk
Seven Inch Soul [SomaFM]|http://ice1.somafm.com/7soul-128-mp3

# Synthwave/Retrowave
Nightride FM|https://stream.nightride.fm/nightride.mp3
Chillsynth FM|https://stream.nightride.fm/chillsynth.mp3
Darksynth FM|https://stream.nightride.fm/darksynth.mp3
Datawave FM|https://stream.nightride.fm/datawave.mp3
Spacesynth FM|https://stream.nightride.fm/spacesynth.mp3

# Jazz
Jazz [SomaFM]|http://ice1.somafm.com/secretagent-128-mp3
Jazz24|https://knkx-live-a.edge.audiocdn.com/6285_128k
Radio Swiss Jazz|http://stream.srg-ssr.ch/m/rsj/mp3_128
WWOZ New Orleans|https://wwoz-sc.streamguys1.com/wwoz-hi.mp3

# Country/Folk
Boot Liquor [SomaFM]|http://ice1.somafm.com/bootliquor-128-mp3
181.fm Kickin' Country|http://listen.181fm.com/181-kickincountry_128k.mp3
Celtic Music Radio|https://uksoutha.streaming.broadcast.radio/celtic

# Reggae
Heavyweight Reggae [SomaFM]|http://ice1.somafm.com/reggae-128-mp3

# Lounge
Illinois Street Lounge [SomaFM]|http://ice1.somafm.com/illstreet-128-mp3

# Classical
Classical|http://stream.srg-ssr.ch/m/rsc_de/mp3_128
BBC Radio 3|http://as-hls-ww-live.akamaized.net/pool_23461179/live/ww/bbc_radio_three/bbc_radio_three.isml/bbc_radio_three-audio%3d128000.norewind.m3u8
Classic FM|https://media-ice.musicradio.com/ClassicFMMP3
Venice Classic Radio|https://uk2.streamingpulse.com/ssl/vcr1

# News/Talk
BBC World Service|http://as-hls-ww-live.akamaized.net/pool_87948813/live/ww/bbc_world_service/bbc_world_service.isml/bbc_world_service-audio%3d128000.norewind.m3u8
NPR 24 Hour|https://npr-ice.streamguys1.com/live.mp3

# ========== FRENCH ==========

# French Pop
FIP Radio|http://icecast.radiofrance.fr/fip-midfi.mp3
France Inter|http://icecast.radiofrance.fr/franceinter-midfi.mp3
France Musique|http://icecast.radiofrance.fr/francemusique-midfi.mp3
FIP Rock|http://icecast.radiofrance.fr/fiprock-midfi.mp3
FIP Jazz|http://icecast.radiofrance.fr/fipjazz-midfi.mp3
FIP Electro|http://icecast.radiofrance.fr/fipelectro-midfi.mp3
Mouv|http://icecast.radiofrance.fr/mouv-midfi.mp3

# French Jazz/Groove
FIP Groove|http://icecast.radiofrance.fr/fipgroove-midfi.mp3
FIP Reggae|http://icecast.radiofrance.fr/fipreggae-midfi.mp3
TSF Jazz|https://tsfjazz.ice.infomaniak.ch/tsfjazz-high.mp3
Jazz Radio Blues|http://jazzblues.ice.infomaniak.ch/jazzblues-high.mp3

# French Eclectic
Radio Nova|https://novazz.ice.infomaniak.ch/novazz-128.mp3
Radio FG|http://radiofg.impek.com/fg

# ========== SPANISH ==========

# Latin/Salsa
Tropical 100 Salsa|http://tropical100.net:8008/stream/1/
SalsaMexico|http://colombiawebs.com.co:8106/stream/1/
Los 40 Principales|https://playerservices.streamtheworld.com/api/livestream-redirect/LOS40.mp3
Cumbias Inmortales|https://panel.retrolandigital.com/listen/cumbias_inmortales_radio/listen
Argentine Tango Radio|https://ais-edge94-nyc04.cdnstream.com/2202_128.mp3

# Spanish Pop/Rock
Radio Maria Spain|http://dreamsiteradiocp.com:8060/stream/1/
Cadena SER|https://playerservices.streamtheworld.com/api/livestream-redirect/CADENASER.mp3
Cadena 100|http://cadena100-streamers-mp3.flumotion.com/cope/cadena100.mp3
Rock FM Spain|http://flucast-bl04.flumotion.com/cope/rockfm-low.mp3

# ========== ITALIAN ==========

# Italian Radio
Radio Italia|https://radioitaliasmi.akamaized.net/hls/live/2093120/RISMI/master.m3u8
RTL 102.5|https://dd782ed59e2a4e86aabf6fc508674b59.msvdn.net/live/S97044836/tbbP8T1ZRPBL/playlist_audio.m3u8
Radio 105|https://icecast.unitedradio.it/Radio105.mp3
Virgin Radio Italy|https://icecast.unitedradio.it/Virgin.mp3
Radio Deejay|https://4c4b867c89244861ac216426883d1ad0.msvdn.net/radiodeejay/radiodeejay/master_ma.m3u8
RDS Radio|https://stream.rds.radio/audio/rds.stream_aac64/chunklist.m3u8
Radio Capital|https://4c4b867c89244861ac216426883d1ad0.msvdn.net/radiocapital/radiocapital/master_ma.m3u8

# ========== GERMAN ==========

# German Radio
Deutschlandfunk|https://st01.sslstream.dlf.de/dlf/01/128/mp3/stream.mp3
1LIVE|https://wdr-1live-live.icecastssl.wdr.de/wdr/1live/live/mp3/128/stream.mp3
Radio Bob|http://streams.radiobob.de/bob-national/mp3-192/mediaplayer
ByteFM|https://bytefm.cast.addradio.de/bytefm/main/high/stream
Klassik Radio|https://live.streams.klassikradio.de/klassikradio-deutschland/stream/mp3

# ========== DUTCH ==========

# Dutch Radio
NPO Radio 2|https://icecast.omroep.nl/radio2-bb-mp3
NPO 3FM|https://icecast.omroep.nl/3fm-bb-mp3

# ========== PORTUGUESE ==========

# Brazilian/Portuguese
Antena 1 Brasil|http://antena1.newradio.it/stream
Bossa Jazz Brasil|https://centova5.transmissaodigital.com:20104/live
Radio Comercial|https://stream-icy.bauermedia.pt/comercial.mp3
Antena 1 Fado|http://radiocast.rtp.pt/antena1fado80a.mp3

# ========== ASIAN ==========

# J-Pop/K-Pop
Listen.moe J-Pop|https://listen.moe/fallback
Listen.moe K-Pop|https://listen.moe/kpop/fallback
SBS PopAsia|https://sbs-ice.streamguys1.com/sbs-popasia-sbs-web

# Bollywood/Indian
Mirchi Top 20|https://drive.uber.radio/uber/bollywoodnow/icecast.audio
Suburbs of Goa [SomaFM]|http://ice1.somafm.com/suburbsofgoa-128-mp3

# ========== WORLD ==========

# African/Middle Eastern
LagosJump Radio|https://radio.lagosjumpradio.com/listen/lagosjump_radio/radio.mp3
Trace FM|http://stream.trace.tv/trace_fm_ci-midfi.aac
Radio Orient|https://stream.rcs.revma.com/7hnrkawf4p8uv.mp3
FIP Monde|http://icecast.radiofrance.fr/fipworld-midfi.mp3
"""

    def __init__(self, config_dir: Path | None = None):
        """Initialize config with optional custom directory.

        Uses platform-appropriate paths:
        - Linux/macOS: ~/.config/music-cli/
        - Windows: %LOCALAPPDATA%\\music-cli\\
        """
        # Get platform-specific path provider
        self._path_provider = get_path_provider()

        if config_dir is None:
            config_dir = self._path_provider.get_config_dir()
        self.config_dir = config_dir
        self.config_file = self.config_dir / "config.toml"
        self.radios_file = self.config_dir / "radios.txt"
        self.history_file = self._path_provider.get_history_file(self.config_dir)
        self.socket_path = self._path_provider.get_socket_path(self.config_dir)
        self.pid_file = self._path_provider.get_pid_file(self.config_dir)
        self.ai_music_dir = self._path_provider.get_ai_music_dir(self.config_dir)
        self.youtube_cache_dir = self._path_provider.get_youtube_cache_dir(self.config_dir)
        self.auth_token_file = self.config_dir / "daemon_token"
        self.youtube_cache_file = self.config_dir / "youtube_cache.json"
        self.ai_tracks_file = self.config_dir / "ai_tracks.json"
        self._config: dict[str, Any] = {}
        self._radios_cache: tuple[tuple[int, int], list[tuple[str, str]]] | None = None
        self._ensure_config_dir()
        self._load_config()

    def _ensure_config_dir(self) -> None:
        """Create config directory and default files if they don't exist.

        All directories are owner-only (0o700): they hold the IPC socket,
        PID file, playback history, and caches.
        """
        for directory in (self.config_dir, self.ai_music_dir, self.youtube_cache_dir):
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                # chmod is not subject to umask and also tightens
                # pre-existing directories created by older versions.
                directory.chmod(0o700)
            except OSError:
                pass  # Best effort (e.g. filesystems without POSIX modes)

        if not self.config_file.exists():
            self._write_default_config()

        if not self.radios_file.exists():
            self._write_default_radios()

        if not self.history_file.exists():
            self.history_file.touch()

    def read_auth_token(self) -> str | None:
        """Read the daemon auth token, or None if it does not exist."""
        try:
            token = self.auth_token_file.read_text().strip()
        except OSError:
            return None
        return token or None

    def write_auth_token(self, token: str) -> None:
        """Persist the daemon auth token with owner-only permissions."""
        fd = os.open(
            self.auth_token_file,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
            0o600,
        )
        with os.fdopen(fd, "w") as f:
            f.write(token)

    def _write_default_config(self) -> None:
        """Write default configuration file."""
        with self.config_file.open("wb") as f:
            tomli_w.dump(self.DEFAULT_CONFIG, f)

    def _write_default_radios(self) -> None:
        """Write default radio stations file."""
        self.radios_file.write_text(self.DEFAULT_RADIOS, encoding="utf-8")
        self._radios_cache = None

    def _read_radios_text(self) -> str:
        """Read radios.txt as UTF-8.

        Older versions wrote it in the locale encoding (cp1252 on Windows), so
        a file that is not valid UTF-8 is decoded with that encoding instead
        and rewritten once as UTF-8. Appends are UTF-8, so leaving a legacy
        file in place would mix two encodings in one file.

        A file that is not valid in the locale encoding either is read with
        U+FFFD for the bad bytes and left as it is: rewriting it would make
        the replacements permanent.
        """
        try:
            return self.radios_file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            pass
        try:
            # Not getpreferredencoding(): in Python's UTF-8 mode that answers
            # "utf-8" whatever encoding the locale, and so the old file, uses.
            text = self.radios_file.read_text(encoding=locale.getencoding())
        except (UnicodeDecodeError, LookupError):
            return self.radios_file.read_text(encoding="utf-8", errors="replace")
        try:
            self.radios_file.write_text(text, encoding="utf-8")
        except OSError as e:
            logger.warning(f"Could not convert {self.radios_file} to UTF-8: {e}")
        self._radios_cache = None
        return text

    def _load_config(self) -> None:
        """Load configuration from file."""
        try:
            with self.config_file.open("rb") as f:
                self._config = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError) as e:
            logger.warning(f"Failed to load config from {self.config_file}: {e}")
            self._config = deepcopy(self.DEFAULT_CONFIG)

    def get(self, key: str, default: Any = None) -> Any:
        """Get a config value using dot notation (e.g., 'player.volume')."""
        keys = key.split(".")
        value: Any = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return default
            if value is None:
                return default
        return value

    def set(self, key: str, value: Any) -> None:
        """Set a config value using dot notation and save."""
        keys = key.split(".")
        config = self._config
        for k in keys[:-1]:
            if k not in config:
                config[k] = {}
            config = config[k]
        config[keys[-1]] = value
        self.save()

    def save(self) -> None:
        """Save current configuration to file."""
        with self.config_file.open("wb") as f:
            tomli_w.dump(self._config, f)

    def get_radios(self) -> list[tuple[str, str]]:
        """Load radio stations from radios.txt.

        Returns list of (name, url) tuples. The parsed list is cached
        against the file's mtime and size (#83, F-PERF-004): repeated
        lookups within one play cost one ``stat`` instead of re-reading
        and re-parsing the file, while edits to radios.txt are picked up
        on the next call. Windows can give two quick writes the same
        mtime, so every write made here also drops the cache (#216).
        """
        try:
            stat = self.radios_file.stat()
        except OSError:
            self._radios_cache = None
            return []

        key = (stat.st_mtime_ns, stat.st_size)
        cached = self._radios_cache
        if cached is not None and cached[0] == key:
            return list(cached[1])

        radios: list[tuple[str, str]] = []
        for line in self._read_radios_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                name, url = line.split("|", 1)
                radios.append((name.strip(), url.strip()))
            else:
                radios.append((line, line))
        self._radios_cache = (key, radios)
        return list(radios)

    def get_radios_categorized(self) -> list[dict]:
        """Load radio stations with category information.

        Returns list of dicts with keys: index, name, url, category
        Category is extracted from comment lines in radios.txt.
        """
        radios: list[dict] = []
        if not self.radios_file.exists():
            return radios

        current_category = "Other"
        station_index = 0

        for line in self._read_radios_text().splitlines():
            line = line.strip()
            if not line:
                continue

            if line.startswith("#"):
                # Check for major category (e.g., "# ========== ENGLISH ==========")
                if "==========" in line:
                    # Extract category name between equals signs
                    category = line.replace("=", "").replace("#", "").strip()
                    if category:
                        current_category = category
                # Check for subcategory (e.g., "# Chill/Lo-fi")
                elif not line.startswith("# Format:") and not line.startswith("# Add"):
                    subcategory = line.lstrip("#").strip()
                    if subcategory and not subcategory.startswith("Format"):
                        current_category = subcategory
                continue

            # Parse station
            station_index += 1
            if "|" in line:
                name, url = line.split("|", 1)
                radios.append(
                    {
                        "index": station_index,
                        "name": name.strip(),
                        "url": url.strip(),
                        "category": current_category,
                    }
                )
            else:
                radios.append(
                    {
                        "index": station_index,
                        "name": line,
                        "url": line,
                        "category": current_category,
                    }
                )

        return radios

    def get_radio_by_index(self, index: int) -> tuple[str, str] | None:
        """Get a radio station by its 1-based index.

        Returns (name, url) tuple or None if index is invalid.
        """
        radios = self.get_radios()
        if 1 <= index <= len(radios):
            return radios[index - 1]
        return None

    def get_station_by_name(self, name: str) -> tuple[str, str] | None:
        """Look up a radio station by name (case-insensitive).

        Returns (name, url) tuple or None if not found.
        """
        for station_name, url in self.get_radios():
            if station_name.lower() == name.lower():
                return (station_name, url)
        return None

    def add_radio(self, name: str, url: str) -> None:
        """Add a new radio station to the radios.txt file."""
        if self.radios_file.exists():
            self._read_radios_text()  # convert a legacy file before appending UTF-8
        with self.radios_file.open("a", encoding="utf-8") as f:
            f.write(f"{name}|{url}\n")
        self._radios_cache = None

    def remove_radio(self, index: int) -> tuple[str, str] | None:
        """Remove a radio station by its 1-based index.

        Returns the removed (name, url) tuple or None if index is invalid.
        """
        if not self.radios_file.exists():
            return None

        lines = self._read_radios_text().splitlines()
        radios = self.get_radios()

        if not (1 <= index <= len(radios)):
            return None

        removed = radios[index - 1]

        # Find and remove the corresponding line
        radio_count = 0
        new_lines = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                radio_count += 1
                if radio_count == index:
                    continue  # Skip this line (remove it)
            new_lines.append(line)

        self.radios_file.write_text(
            "\n".join(new_lines) + "\n" if new_lines else "", encoding="utf-8"
        )
        self._radios_cache = None
        return removed

    def get_mood_radio(self, mood: str) -> str | None:
        """Get radio URL for a specific mood."""
        mood_lower = mood.lower()
        mood_map = self.get("mood_radio_map", {})
        url = mood_map.get(mood_lower)
        if url is None:
            default_map: dict[str, str] = self.DEFAULT_CONFIG.get("mood_radio_map", {})  # type: ignore[assignment]
            url = default_map.get(mood_lower)
        return url

    def get_time_radio(self, time_period: str) -> str | None:
        """Get radio URL for a time period (morning/afternoon/evening/night)."""
        time_map = self.get("time_radio_map", {})
        return time_map.get(time_period.lower())

    def get_installed_version(self) -> str | None:
        """Get the version stored in config file."""
        return self.get("version")

    def needs_update(self) -> bool:
        """Check if config was created with an older version."""
        installed = self.get_installed_version()
        if installed is None:
            return True
        return installed != __version__

    def update_version(self) -> None:
        """Update the stored version to current."""
        self.set("version", __version__)

    def get_default_radio_urls(self) -> "set[str]":  # type: ignore[valid-type]  # noqa: UP037
        """Get set of URLs from default radios."""
        urls: set[str] = set()
        for line in self.DEFAULT_RADIOS.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                _, url = line.split("|", 1)
                urls.add(url.strip())
            else:
                urls.add(line)
        return urls

    def get_user_radio_urls(self) -> "set[str]":  # type: ignore[valid-type]  # noqa: UP037
        """Get set of URLs from user's radios.txt."""
        urls: set[str] = set()
        if not self.radios_file.exists():
            return urls
        for line in self._read_radios_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                _, url = line.split("|", 1)
                urls.add(url.strip())
            else:
                urls.add(line)
        return urls

    def get_new_default_stations(self) -> list[tuple[str, str]]:
        """Get stations that are in defaults but not in user's file.

        Returns list of (name, url) tuples for new stations.
        """
        user_urls = self.get_user_radio_urls()
        new_stations = []
        for line in self.DEFAULT_RADIOS.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                name, url = line.split("|", 1)
                if url.strip() not in user_urls:  # type: ignore[attr-defined]
                    new_stations.append((name.strip(), url.strip()))
            elif line not in user_urls:  # type: ignore[attr-defined]
                new_stations.append((line, line))
        return new_stations

    def merge_radios(self) -> int:
        """Merge new default stations into user's radios.txt.

        Returns number of stations added.
        """
        new_stations = self.get_new_default_stations()
        if not new_stations:
            return 0

        # Append new stations to existing file
        with self.radios_file.open("a", encoding="utf-8") as f:
            f.write("\n# ========== NEW STATIONS (added in update) ==========\n\n")
            for name, url in new_stations:
                if name != url:
                    f.write(f"{name}|{url}\n")
                else:
                    f.write(f"{url}\n")
        self._radios_cache = None

        return len(new_stations)

    def overwrite_radios(self) -> None:
        """Replace user's radios.txt with defaults (backs up old file)."""
        if self.radios_file.exists():
            backup = self.radios_file.with_suffix(".txt.backup")
            self.radios_file.rename(backup)
        self._write_default_radios()

    def backup_radios_path(self) -> Path:
        """Get the path where radios backup would be stored."""
        return self.radios_file.with_suffix(".txt.backup")

    # AI Models Configuration Methods

    def _get_ai_config_data(self) -> dict[str, Any]:
        """Return built-in AI defaults merged with the user's configuration.

        Older config files are not rewritten on read, but they still receive
        newly supported model entries in memory. User-defined models and
        settings override the built-in defaults.
        """
        default_ai = self.DEFAULT_CONFIG.get("ai", {})
        user_ai = self.get("ai", {})
        if not isinstance(default_ai, dict):
            default_ai = {}
        if not isinstance(user_ai, dict):
            user_ai = {}

        merged: dict[str, Any] = dict(default_ai)
        default_cache: dict[str, Any] = default_ai.get("cache", {})
        user_cache = user_ai.get("cache", {})
        default_models: dict[str, Any] = default_ai.get("models", {})
        user_models = user_ai.get("models", {})
        merged["cache"] = {
            **(default_cache if isinstance(default_cache, dict) else {}),
            **(user_cache if isinstance(user_cache, dict) else {}),
        }
        merged["models"] = _recursive_mapping_merge(
            default_models if isinstance(default_models, Mapping) else {},
            user_models if isinstance(user_models, Mapping) else {},
        )
        merged.update(
            {key: value for key, value in user_ai.items() if key not in {"cache", "models"}}
        )
        return merged

    def get_ai_models_config(self):
        """Get AI models configuration with new defaults merged in."""
        from .sources.ai_models import AIModelsConfig

        return AIModelsConfig.from_dict(self._get_ai_config_data())

    def get_ai_model_config(self, model_id: str | None = None) -> dict[str, Any] | None:
        """Get configuration for a specific AI model."""
        if model_id is None:
            model_id = self.get_default_ai_model()

        models = self._get_ai_config_data().get("models", {})
        return models.get(model_id) if isinstance(models, dict) else None

    def get_default_ai_model(self) -> str:
        """Get the default AI model ID."""
        return self._get_ai_config_data().get("default_model", "musicgen-small")

    def set_default_ai_model(self, model_id: str) -> None:
        """Set the default AI model.

        Args:
            model_id: Model ID to set as default.
        """
        self.set("ai.default_model", model_id)

    def list_ai_models(self, enabled_only: bool = False) -> list[str]:
        """Get list of available AI model IDs.

        Args:
            enabled_only: If True, only return enabled models.

        Returns:
            List of model IDs.
        """
        models = self._get_ai_config_data().get("models", {})
        if not isinstance(models, dict):
            return []
        if enabled_only:
            return [mid for mid, model in models.items() if model.get("enabled", True)]
        return list(models.keys())

    def validate_ai_model(self, model_id: str) -> bool:
        """Check if a model ID is configured and enabled."""
        models = self._get_ai_config_data().get("models", {})
        if not isinstance(models, dict):
            return False
        model = models.get(model_id)
        return isinstance(model, dict) and model.get("enabled", True)

    def get_ai_cache_max_models(self) -> int:
        """Get the maximum number of AI models to keep in memory."""
        cache = self._get_ai_config_data().get("cache", {})
        return cache.get("max_models", 2) if isinstance(cache, dict) else 2

    def get_youtube_cache_config(self) -> dict[str, Any]:
        """Get YouTube cache configuration."""
        return self.get(
            "youtube.cache",
            {
                "max_size_gb": 2.0,
                "enabled": True,
                "audio_format": "m4a",
                "audio_quality": "192",
            },
        )

    def get_display_preferences(self) -> dict[str, Any]:
        """The saved [display] preferences, each falling back to its default.

        Returns ``format`` (one of DISPLAY_FORMATS), ``no_color`` (bool) and
        ``theme`` (one of DISPLAY_THEMES).
        A missing table or key gives the default; a value of the wrong type or
        outside its choices is logged and replaced by the default, never raised.
        """
        prefs = dict(DEFAULT_DISPLAY_PREFERENCES)
        saved = self.get("display", {})
        if not isinstance(saved, Mapping):
            logger.warning(f"Ignoring [display] in {self.config_file}: not a table")
            return prefs
        output_format = saved.get("format")
        if output_format is not None:
            if isinstance(output_format, str) and output_format.lower() in DISPLAY_FORMATS:
                prefs["format"] = output_format.lower()
            else:
                logger.warning(
                    f"Ignoring display.format = {output_format!r} in {self.config_file}: "
                    f"expected one of {', '.join(DISPLAY_FORMATS)}"
                )
        no_color = saved.get("no_color")
        if no_color is not None:
            if isinstance(no_color, bool):
                prefs["no_color"] = no_color
            else:
                logger.warning(
                    f"Ignoring display.no_color = {no_color!r} in {self.config_file}: "
                    "expected true or false"
                )
        theme = saved.get("theme")
        if theme is not None:
            if isinstance(theme, str) and theme.lower() in DISPLAY_THEMES:
                prefs["theme"] = theme.lower()
            else:
                logger.warning(
                    f"Ignoring display.theme = {theme!r} in {self.config_file}: "
                    f"expected one of {', '.join(DISPLAY_THEMES)}"
                )
        return prefs

    def set_display_preference(self, name: str, value: Any) -> None:
        """Validate one display preference and save it to config.toml.

        Raises ValueError for an unknown name or an invalid value. Only the
        [display] table changes; the rest of the file is written back as read.
        """
        if name == "format":
            if not isinstance(value, str) or value.lower() not in DISPLAY_FORMATS:
                raise ValueError(f"display.format must be one of {', '.join(DISPLAY_FORMATS)}")
            value = value.lower()
        elif name == "no_color":
            if not isinstance(value, bool):
                raise ValueError("display.no_color must be true or false")
        elif name == "theme":
            if not isinstance(value, str) or value.lower() not in DISPLAY_THEMES:
                raise ValueError(f"display.theme must be one of {', '.join(DISPLAY_THEMES)}")
            value = value.lower()
        else:
            raise ValueError(f"Unknown display preference: {name!r}")
        if not isinstance(self._config.get("display"), dict):
            self._config["display"] = {}
        self.set(f"display.{name}", value)


# Global config instance
_config: Config | None = None


def get_config() -> Config:
    """Get the global config instance."""
    global _config
    if _config is None:
        _config = Config()
    return _config
