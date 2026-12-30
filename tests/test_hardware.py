"""Тесты автоопределения железа CPU/GPU (S3)."""

from __future__ import annotations

import builtins
import subprocess
from unittest.mock import MagicMock, patch

from dicto.hardware import (
    HardwareInfo,
    detect_hardware,
    get_free_vram_mb,
    resolve_slm_gpu_layers,
    resolve_whisper_device,
)


def test_cpu_only_resolution_when_no_cuda():
    cpu_hw = HardwareInfo(has_cuda=False, source="cpu")
    assert resolve_whisper_device("auto", "auto", hardware=cpu_hw) == ("cpu", "int8")
    assert resolve_slm_gpu_layers("auto", hardware=cpu_hw) == 0


def test_cuda_resolution_when_gpu_available():
    gpu_hw = HardwareInfo(has_cuda=True, gpu_name="RTX 4060", vram_free_mb=6000.0, source="torch")
    assert resolve_whisper_device("auto", "auto", hardware=gpu_hw) == ("cuda", "int8_float16")
    assert resolve_slm_gpu_layers("auto", hardware=gpu_hw) == -1
    assert resolve_slm_gpu_layers("cpu", hardware=gpu_hw) == 0


def test_detect_hardware_without_torch_or_nvidia_smi(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name in ("torch", "ctranslate2"):
            raise ImportError(f"simulated missing {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with patch("subprocess.run", side_effect=FileNotFoundError("nvidia-smi not found")):
        hw = detect_hardware()
        assert hw.has_cuda is False
        assert get_free_vram_mb() is None


def test_detect_hardware_uses_nvidia_smi_fallback(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name in ("torch", "ctranslate2"):
            raise ImportError(f"simulated missing {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    fake_proc = MagicMock(returncode=0, stdout="NVIDIA GeForce RTX 4060, 8188, 6144\n")
    with patch("subprocess.run", return_value=fake_proc):
        hw = detect_hardware()
    assert hw.has_cuda is True
    assert hw.gpu_name == "NVIDIA GeForce RTX 4060"
    assert hw.vram_free_mb == 6144.0
    assert hw.source == "nvidia-smi"
