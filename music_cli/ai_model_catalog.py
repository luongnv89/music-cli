"""Shared built-in AI model entries."""

from typing import Any

ACE_MUSIC_V1_FLASH_MODEL: dict[str, Any] = {
    "hf_model_id": "ACE-Music/ACE-Music-V1-Flash",
    "revision": "5d871e92f030e22ff9f2f8b1c61c78ffc7de6549",
    "model_type": "remote",
    "description": "ACE Music V1 Flash",
    "min_duration": 2,
    "max_duration": 300,
    "default_duration": 30,
    "enabled": True,
    "supports_lyrics": True,
    "extra_params": {
        "protocol": "acemusic",
        "endpoint": "http://127.0.0.1:23765",
        "timeout_seconds": 540,
    },
}
