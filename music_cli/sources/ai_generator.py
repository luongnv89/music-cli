"""AI music generation using HuggingFace Transformers models (optional feature).

This module provides a unified interface for generating music using various
HuggingFace text-to-audio models through the strategy pattern. Model selection
is configuration-driven, allowing users to choose from multiple models like
MusicGen variants or add custom models.
"""

from __future__ import annotations

import hashlib
import logging
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..player.base import TrackInfo

if TYPE_CHECKING:
    from .ai_models import ModelStrategy

logger = logging.getLogger(__name__)

# Looping instruction appended to all AI prompts for seamless playback
LOOP_INSTRUCTION = (
    "seamlessly looping, smooth transitions, perfect for continuous playback, no abrupt endings"
)

# Flag to track if AI dependencies are available
_AI_AVAILABLE: bool | None = None


@dataclass(frozen=True)
class GenerationRequest:
    """Parameters for `AIGenerator.generate`, grouped to keep the API flat."""

    prompt: str
    duration: int = 30
    filename: str | None = None
    add_looping: bool = True
    model_id: str | None = None
    lyrics: str | None = None


def is_ai_available() -> bool:
    """Check if AI music generation dependencies are available."""
    global _AI_AVAILABLE

    if _AI_AVAILABLE is not None:
        return _AI_AVAILABLE

    try:
        import scipy  # noqa: F401
        import torch  # noqa: F401

        try:
            from transformers import AutoProcessor, MusicgenForConditionalGeneration  # noqa: F401
        except ImportError:
            # MiniMax Music 3 uses Diffusers and does not require MusicGen.
            import diffusers  # noqa: F401

        _AI_AVAILABLE = True
        logger.info("AI music generation dependencies are available")
    except ImportError as e:
        _AI_AVAILABLE = False
        logger.info(f"AI music generation not available: {e}")

    return _AI_AVAILABLE


def is_remote_model(config: Any, model_id: str | None = None) -> bool:
    """Return whether the selected configured model is endpoint-managed."""
    model = config.get_ai_models_config().get_model(model_id)
    return getattr(model, "model_type", None) == "remote"


def _get_strategy_cache():
    """Get the LRU strategy cache with configured max size.

    Returns:
        LRUStrategyCache instance.
    """
    from ..config import get_config
    from .ai_models import get_strategy_cache

    config = get_config()
    max_models = config.get_ai_cache_max_models()
    cache = get_strategy_cache(max_size=max_models)

    # Update max size if config changed
    if cache.max_size != max_models:
        cache.max_size = max_models

    return cache


def _get_strategy(model_id: str) -> ModelStrategy | None:
    """Get or create a strategy for the specified model.

    Uses an LRU cache to manage model memory. When the cache is full,
    the least recently used model is evicted and its memory is freed.

    Args:
        model_id: The model ID (e.g., 'musicgen-small').

    Returns:
        Loaded ModelStrategy instance or None if loading fails.
    """
    cache = _get_strategy_cache()

    # Return cached strategy if available and loaded
    cached = cache.get(model_id)
    if cached is not None and cached.is_loaded:
        return cached

    # Create new strategy
    try:
        from ..config import get_config
        from .ai_models import ModelRegistry

        config = get_config()
        models_config = config.get_ai_models_config()
        model_config = models_config.get_model(model_id)

        if model_config is None:
            logger.error(f"Model '{model_id}' not found in configuration")
            return None

        # MiniMax is too large to coexist safely with another model. Evict
        # incompatible cached strategies before loading the new model so GPU
        # memory is available before ensure_loaded() allocates model weights.
        model_type = model_config.model_type
        for cached_model_id in cache.get_cached_models():
            if cached_model_id == model_id:
                continue
            cached_strategy = cache.get(cached_model_id)
            if cached_strategy is None:
                continue
            cached_type = getattr(getattr(cached_strategy, "config", None), "model_type", None)
            if cached_type is None:
                cached_config = models_config.get_model(cached_model_id)
                cached_type = getattr(cached_config, "model_type", None)

            should_evict = model_type == "minimax_music3" or cached_type == "minimax_music3"
            if should_evict:
                cache.remove(cached_model_id)

        strategy = ModelRegistry.create_strategy(model_config)

        if not strategy.ensure_loaded():
            logger.error(f"Failed to load model '{model_id}'")
            return None

        # Add to LRU cache (may evict oldest model if at capacity)
        cache.put(model_id, strategy)
        return strategy

    except ValueError as e:
        logger.error(f"Failed to create strategy for model '{model_id}': {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error loading model '{model_id}': {e}")
        return None


def clear_strategy_cache() -> None:
    """Clear the strategy cache and unload all models."""
    from .ai_models import clear_global_cache

    clear_global_cache()
    logger.info("Strategy cache cleared")


class AIGenerator:
    """Generates music using HuggingFace text-to-audio models.

    This class provides a high-level interface for generating music from text
    prompts using configurable HuggingFace models. It handles model selection,
    prompt enhancement, and file output.

    Attributes:
        output_dir: Directory where generated audio files are saved.
    """

    def __init__(
        self,
        output_dir: Path | None = None,
        config: Any | None = None,
    ):
        """Initialize AI generator.

        Args:
            output_dir: Directory to save generated audio files.
                       Defaults to a temp directory.
            config: Config instance for model settings (optional).
        """
        if output_dir is None:
            output_dir = Path(tempfile.gettempdir()) / "music-cli-ai"
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Store config reference
        if config is None:
            from ..config import get_config

            config = get_config()
        self._config = config

    @property
    def available(self) -> bool:
        """Check whether the default generation path is available."""
        if is_remote_model(self._config):
            return True
        return is_ai_available()

    def get_default_model(self) -> str:
        """Get the default model ID from configuration."""
        return self._config.get_default_ai_model()

    def list_models(self, enabled_only: bool = True) -> list[str]:
        """Get list of available model IDs.

        Args:
            enabled_only: If True, only return enabled models.

        Returns:
            List of model IDs.
        """
        return self._config.list_ai_models(enabled_only=enabled_only)

    def _validated_model_for(self, model_id: str | None, lyrics: str | None) -> Any | None:
        """Resolve and vet the configured model for a generation request.

        Returns the model configuration, or ``None`` (after logging) when the
        model is unknown/disabled or the lyrics contract is violated.
        """
        configured_model = self._config.get_ai_models_config().get_model(model_id)
        if configured_model is None:
            logger.error("Model '%s' is not configured or enabled", model_id)
            return None
        if lyrics is not None and not configured_model.supports_lyrics:
            logger.error("Model '%s' does not support lyrics", model_id)
            return None
        if configured_model.requires_lyrics and (not lyrics or not lyrics.strip()):
            logger.error("Model '%s' requires non-empty lyrics", model_id)
            return None
        return configured_model

    @staticmethod
    def _filename_for(request: GenerationRequest) -> str:
        """Build the collision-resistant output name shared by all generators."""
        if request.filename is not None:
            return request.filename
        hash_input = f"{request.prompt}\0{request.lyrics or ''}{time.time()}"
        short_hash = hashlib.md5(  # noqa: S324
            hash_input.encode(), usedforsecurity=False
        ).hexdigest()[:8]
        return f"ai_music_{short_hash}.wav"

    @staticmethod
    def _track_for(
        request: GenerationRequest,
        output_path: Path,
        duration: int,
        model_id: str,
        hf_model_id: str,
    ) -> TrackInfo:
        """Build generation metadata consistently for local and remote models."""
        return TrackInfo(
            source=str(output_path),
            source_type="ai",
            title=f"AI: {request.prompt[:40]}...",
            metadata={
                "prompt": request.prompt,
                "duration": duration,
                "model": model_id,
                "hf_model_id": hf_model_id,
                "lyrics": request.lyrics,
            },
        )

    def generate(self, request: GenerationRequest) -> TrackInfo | None:
        """Generate music from a text request.

        Args:
            request: Generation parameters (prompt, duration, filename,
                add_looping, model_id, lyrics). Models that require lyrics
                reject an omitted or empty value.

        Returns:
            TrackInfo for the generated audio, or None if generation failed.

        Raises:
            RemoteAudioError: If a remote model reports a client-safe generation failure.
        """
        model_id = request.model_id
        if model_id is None:
            model_id = self.get_default_model()

        configured_model = self._validated_model_for(model_id, request.lyrics)
        if configured_model is None:
            return None

        filename = self._filename_for(request)
        output_path = self.output_dir / filename

        if getattr(configured_model, "model_type", None) == "remote":
            from .remote_audio import generate_remote

            duration = configured_model.clamp_duration(request.duration)
            generate_remote(configured_model, request.prompt, duration, request.lyrics, output_path)
            logger.info(f"Generated audio saved to: {output_path}")
            return self._track_for(
                request, output_path, duration, model_id, configured_model.hf_model_id
            )

        if not is_ai_available():
            logger.warning("AI dependencies not available")
            return None

        # Get or create strategy for this model
        strategy = _get_strategy(model_id)
        if strategy is None:
            logger.error(f"Failed to get strategy for model '{model_id}'")
            return None

        try:
            import scipy.io.wavfile

            # Clamp duration to model's allowed range
            model_config = strategy.config
            duration = model_config.clamp_duration(request.duration)

            # Enhance prompt with looping instructions for seamless playback
            enhanced_prompt = request.prompt
            if request.add_looping:
                enhanced_prompt = f"{request.prompt}, {LOOP_INSTRUCTION}"

            logger.info(f"Generating {duration}s with {model_id}: {enhanced_prompt[:50]}...")

            # Generate audio using strategy. Omit the optional keyword when it
            # is unused so third-party strategies with the legacy two-argument
            # method remain compatible.
            generation_kwargs = {}
            if request.lyrics is not None:
                generation_kwargs["lyrics"] = request.lyrics
            audio, sample_rate = strategy.generate_audio(
                enhanced_prompt, duration, **generation_kwargs
            )

            # Save to file
            scipy.io.wavfile.write(str(output_path), sample_rate, audio)

            logger.info(f"Generated audio saved to: {output_path}")

            return self._track_for(
                request, output_path, duration, model_id, model_config.hf_model_id
            )

        except Exception as e:
            logger.error(f"Failed to generate music: {e}")
            import traceback

            traceback.print_exc()
            return None

    def generate_for_context(
        self,
        mood_prompt: str | None = None,
        temporal_prompt: str | None = None,
        duration: int = 30,
        model_id: str | None = None,
        lyrics: str | None = None,
    ) -> TrackInfo | None:
        """Generate context-appropriate music.

        Args:
            mood_prompt: Mood-based prompt component.
            temporal_prompt: Time-based prompt component.
            duration: Duration in seconds.
            model_id: Model to use (optional).

        Returns:
            TrackInfo for the generated audio.
        """
        prompts = []

        if mood_prompt:
            prompts.append(mood_prompt)
        if temporal_prompt:
            prompts.append(temporal_prompt)

        if not prompts:
            prompts.append("ambient background music")

        full_prompt = ", ".join(prompts)
        return self.generate(
            GenerationRequest(
                prompt=full_prompt, duration=duration, model_id=model_id, lyrics=lyrics
            )
        )

    def cleanup_old_files(self, max_age_hours: int = 24) -> int:
        """Clean up old generated files.

        Args:
            max_age_hours: Maximum age of files to keep.

        Returns:
            Number of files deleted.
        """
        deleted = 0
        cutoff = time.time() - (max_age_hours * 3600)

        for f in self.output_dir.glob("ai_music_*.wav"):
            if f.stat().st_mtime < cutoff:
                try:
                    f.unlink()
                    deleted += 1
                except OSError:
                    pass

        return deleted


# Provide helpful error message if AI is not available
def get_ai_install_instructions() -> str:
    """Get instructions for installing AI dependencies."""
    return """
AI music generation requires additional dependencies.
Install the standard model support with:

    pip install 'coder-music-cli[ai]'

For MiniMax Music 3, install its isolated runtime instead:

    pip install 'coder-music-cli[minimax]'

Or install the standard dependencies manually:

    pip install torch transformers scipy

MiniMax Music 3 additionally requires Diffusers 0.39.x,
CUDA, bfloat16 support, and at least 24GB of VRAM. Model weights download on
first use.
"""
