"""Camada de IA local: hardware, Ollama e Director."""

from .client import OllamaClient, OllamaError
from .director import DirectorService
from .hardware import HardwareDetector, HardwareProfile, choose_model
from .schemas import DirectorReply

__all__ = [
    "DirectorReply",
    "DirectorService",
    "HardwareDetector",
    "HardwareProfile",
    "OllamaClient",
    "OllamaError",
    "choose_model",
]
