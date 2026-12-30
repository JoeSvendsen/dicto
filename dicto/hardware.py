"""Автоопределение аппаратных возможностей (GPU/CUDA/VRAM) без обязательного torch."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("dicto.hardware")


@dataclass(frozen=True)
class HardwareInfo:
    has_cuda: bool
    gpu_name: Optional[str] = None
    vram_total_mb: Optional[float] = None
    vram_free_mb: Optional[float] = None
    source: str = "none"


def probe_nvidia_smi(timeout_sec: float = 3.0) -> Optional[HardwareInfo]:
    """Опрашивает nvidia-smi без падения на системах без драйверов NVIDIA."""
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        first_line = proc.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        name = parts[0] if parts else "NVIDIA GPU"
        total_mb = float(parts[1]) if len(parts) > 1 and parts[1] else None
        free_mb = float(parts[2]) if len(parts) > 2 and parts[2] else None
        return HardwareInfo(
            has_cuda=True,
            gpu_name=name,
            vram_total_mb=total_mb,
            vram_free_mb=free_mb,
            source="nvidia-smi",
        )
    except (FileNotFoundError, OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.debug("nvidia-smi недоступен: %s", exc)
        return None


def detect_hardware() -> HardwareInfo:
    """Определяет наличие CUDA через torch (если установлен), ctranslate2 или nvidia-smi."""
    # 1. PyTorch (опциональный)
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            free_bytes, total_bytes = torch.cuda.mem_get_info()
            gpu_name = None
            try:
                gpu_name = torch.cuda.get_device_name(0)
            except Exception:
                gpu_name = "CUDA GPU"
            return HardwareInfo(
                has_cuda=True,
                gpu_name=gpu_name,
                vram_total_mb=total_bytes / (1024 * 1024),
                vram_free_mb=free_bytes / (1024 * 1024),
                source="torch",
            )
    except Exception as exc:
        logger.debug("torch CUDA probe skipped: %s", exc)

    # 2. CTranslate2 (если установлен faster-whisper)
    try:
        import ctranslate2  # type: ignore

        if ctranslate2.get_cuda_device_count() > 0:
            smi = probe_nvidia_smi()
            if smi is not None:
                return smi
            return HardwareInfo(has_cuda=True, gpu_name="CUDA GPU", source="ctranslate2")
    except Exception as exc:
        logger.debug("ctranslate2 CUDA probe skipped: %s", exc)

    # 3. Системный fallback через nvidia-smi
    smi = probe_nvidia_smi()
    if smi is not None:
        return smi

    return HardwareInfo(has_cuda=False, source="cpu")


def get_free_vram_mb() -> Optional[float]:
    """Возвращает свободную VRAM в МБ либо None, если GPU/сведения недоступны."""
    hw = detect_hardware()
    if not hw.has_cuda:
        return None
    return hw.vram_free_mb


def resolve_whisper_device(
    device: str = "auto",
    compute_type: str = "auto",
    hardware: Optional[HardwareInfo] = None,
) -> tuple[str, str]:
    """Определяет пару (device, compute_type) для WhisperEngine."""
    hw = hardware if hardware is not None else detect_hardware()
    req_dev = (device or "auto").strip().lower()
    req_ct = (compute_type or "auto").strip().lower()

    if req_dev == "auto":
        resolved_dev = "cuda" if hw.has_cuda else "cpu"
    else:
        resolved_dev = req_dev

    if resolved_dev == "cuda" and not hw.has_cuda and req_dev == "auto":
        resolved_dev = "cpu"

    if req_ct == "auto":
        resolved_ct = "int8_float16" if resolved_dev == "cuda" else "int8"
    else:
        resolved_ct = req_ct

    return resolved_dev, resolved_ct


def resolve_slm_gpu_layers(
    device: str = "auto",
    hardware: Optional[HardwareInfo] = None,
) -> int:
    """Возвращает n_gpu_layers для llama.cpp: -1 для CUDA, 0 для CPU."""
    hw = hardware if hardware is not None else detect_hardware()
    req_dev = (device or "auto").strip().lower()
    if req_dev == "cpu":
        return 0
    if req_dev == "cuda":
        return -1
    return -1 if hw.has_cuda else 0
