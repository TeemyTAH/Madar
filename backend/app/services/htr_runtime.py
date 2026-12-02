"""Shared, lazy initialization for the Arabic handwriting recognition engine."""
from __future__ import annotations

import logging
from threading import Lock
from typing import Any

logger = logging.getLogger(__name__)
_ENGINE_LOCK = Lock()


class HTRRuntimeUnavailable(RuntimeError):
    """Raised when OCR was required but the inference engine could not start."""


def get_htr_engine(app: Any):
    """Return one cached HTR engine per API process, or fail with a useful cause."""
    engine = getattr(app.state, "htr_engine", None)
    if engine is not None:
        return engine

    with _ENGINE_LOCK:
        engine = getattr(app.state, "htr_engine", None)
        if engine is not None:
            return engine
        try:
            from ai_engine.htr.engine import ArabicHTREngine

            engine = ArabicHTREngine()
        except Exception as exc:
            logger.exception("Could not initialize the Arabic HTR engine")
            raise HTRRuntimeUnavailable(
                f"Arabic HTR engine initialization failed ({type(exc).__name__})."
            ) from exc
        app.state.htr_engine = engine
        return engine
