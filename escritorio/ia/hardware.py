"""Detecção de RAM/VRAM e escolha automática do modelo local."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class HardwareProfile:
    ram_gb: float
    vram_gb: float
    gpu_name: str
    recommended_model: str
    selected_model: str
    source: str

    def to_dict(self) -> dict[str, str | float]:
        return asdict(self)


MODEL_CANDIDATES = (
    "qwen3:8b",
    "llama3.1:8b",
    "qwen3:4b",
    "llama3.2:3b",
    "qwen2.5:3b",
    "qwen2.5:1.5b",
)


def choose_model(ram_gb: float, vram_gb: float, installed_models: Iterable[str] = ()) -> tuple[str, str]:
    """Escolhe um modelo pela capacidade e, se existir, pela lista instalada.

    Retorna ``(recomendado, selecionado)``. ``selecionado`` só é preenchido
    quando o modelo está instalado no Ollama.
    """
    # Normaliza nomes instalados: remove sufixos após ':' e primeiro '-'
    # Ex: "qwen3:4b-instruct" -> base "qwen3:4b"
    def _base_name(model: str) -> str:
        if ':' in model:
            base, rest = model.split(':', 1)
            if '-' in rest:
                rest = rest.split('-', 1)[0]
            return f"{base}:{rest}"
        return model

    if vram_gb >= 8.0:
        recommended = "qwen3:8b"
    elif vram_gb >= 4.0 or ram_gb >= 8.0:
        recommended = "qwen3:4b"
    elif ram_gb >= 6.0:
        recommended = "llama3.2:3b"
    elif ram_gb >= 4.0:
        recommended = "qwen2.5:1.5b"
    else:
        recommended = "qwen2.5:1.5b"

    installed_raw = [name.strip() for name in installed_models if name.strip()]
    installed_bases = {_base_name(m): m for m in installed_raw}

    ordered = [recommended] + [name for name in MODEL_CANDIDATES if name != recommended]

    # 1. Match exato
    for name in ordered:
        if name in installed_raw:
            return recommended, name
    # 2. Match por base (ignora -instruct, -chat, etc.)
    for name in ordered:
        if name in installed_bases:
            return recommended, installed_bases[name]
    # 3. Qualquer modelo instalado (fallback)
    if installed_raw:
        return recommended, installed_raw[0]
    return recommended, ""


class HardwareDetector:
    """Detecta o hardware sem instalar nada ou usar serviço externo."""

    async def detect_async(self) -> HardwareProfile:
        """Executa a detecção fora do loop principal da interface."""

        return await asyncio.to_thread(self.detect)

    def detect(self) -> HardwareProfile:
        ram_gb = self._detect_ram()
        vram_gb, gpu_name, source = self._detect_gpu()
        recommended, selected = choose_model(ram_gb, vram_gb)
        return HardwareProfile(
            ram_gb=round(ram_gb, 1),
            vram_gb=round(vram_gb, 1),
            gpu_name=gpu_name,
            recommended_model=recommended,
            selected_model=selected,
            source=source,
        )

    @staticmethod
    def _detect_ram() -> float:
        try:
            import psutil

            return psutil.virtual_memory().total / (1024**3)
        except Exception:
            try:
                pages = os.sysconf("SC_PHYS_PAGES")
                page_size = os.sysconf("SC_PAGE_SIZE")
                return (pages * page_size) / (1024**3)
            except (AttributeError, ValueError, OSError):
                return 0.0

    @staticmethod
    def _detect_gpu() -> tuple[float, str, str]:
        nvidia_smi = shutil.which("nvidia-smi")
        if nvidia_smi:
            creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            try:
                process = subprocess.run(
                    [
                        nvidia_smi,
                        "--query-gpu=name,memory.total",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=6,
                    check=False,
                    creationflags=creation_flags,
                )
                if process.returncode == 0 and process.stdout.strip():
                    name, memory = process.stdout.strip().splitlines()[0].split(",", 1)
                    return float(memory.strip()) / 1024.0, name.strip(), "nvidia-smi"
            except (OSError, ValueError, subprocess.SubprocessError):
                pass

        # Fallback para adaptadores Windows. AdapterRAM pode ser truncado em 4 GB
        # por drivers antigos; por isso o resultado recebe a etiqueta "estimativa".
        wmic = shutil.which("wmic")
        if wmic:
            creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            try:
                process = subprocess.run(
                    [wmic, "path", "win32_VideoController", "get", "Name,AdapterRAM", "/format:csv"],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                    creationflags=creation_flags,
                )
                rows = [line.strip() for line in process.stdout.splitlines() if line.strip()]
                for row in rows:
                    parts = [part.strip() for part in row.split(",")]
                    if len(parts) >= 3 and parts[2].isdigit():
                        name = parts[2]
                        raw_bytes = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
                        if raw_bytes:
                            return raw_bytes / (1024**3), name, "estimativa-windows"
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        return 0.0, "GPU não identificada", "não-detectada"
