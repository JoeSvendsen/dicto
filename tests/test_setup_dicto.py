"""Тесты установщика setup_dicto.py (S9)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import setup_dicto
from dicto.hardware import HardwareInfo


def test_resolve_profile_auto_lite_and_full():
    assert setup_dicto.resolve_profile("auto", None) == "lite"
    assert setup_dicto.resolve_profile("auto", HardwareInfo(has_cuda=False)) == "lite"
    assert setup_dicto.resolve_profile("auto", HardwareInfo(has_cuda=True, gpu_name="RTX 4060")) == "full"
    assert setup_dicto.resolve_profile("lite", HardwareInfo(has_cuda=True)) == "lite"
    assert setup_dicto.resolve_profile("full", HardwareInfo(has_cuda=False)) == "full"


def test_pip_commands_skip_cuda_on_cpu_full_and_include_on_gpu():
    py = Path("python.exe")
    lite_cmds = setup_dicto.build_pip_commands(py, "lite", has_cuda=False)
    assert len(lite_cmds) == 1
    assert "cuda" not in " ".join(lite_cmds[0])

    cpu_full_cmds = setup_dicto.build_pip_commands(py, "full", has_cuda=False)
    joined_cpu = " ".join(" ".join(c) for c in cpu_full_cmds)
    assert ".[whisper,slm]" in joined_cpu
    assert "cuda" not in joined_cpu

    gpu_full_cmds = setup_dicto.build_pip_commands(py, "full", has_cuda=True)
    assert "cu124" in " ".join(gpu_full_cmds[0]), "CUDA wheel должен ставиться ДО extras [slm]"
    assert ".[whisper,slm,cuda]" in " ".join(gpu_full_cmds[1])


def test_lite_profile_rejects_whisper_engine():
    rc = setup_dicto.main(["--profile", "lite", "--engine", "whisper", "--skip-pip", "--skip-downloads"])
    assert rc == 2


def test_rejects_small_and_base_whisper_models():
    for m in ("small", "base"):
        with pytest.raises(ValueError):
            setup_dicto.validate_requested_whisper_model(m)
        rc = setup_dicto.main(["--whisper-model", m, "--skip-pip", "--skip-downloads"])
        assert rc == 2


def test_ensure_config_preserves_existing_and_migrates_legacy(tmp_path):
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps({"engine": "whisper", "custom": 42}), encoding="utf-8")
    out = setup_dicto.ensure_config_file(tmp_path, profile="lite")
    assert out == cfg_path
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["custom"] == 42

    legacy_dir = tmp_path / "legacy"
    legacy_dir.mkdir()
    (legacy_dir / "whisper-config.json").write_text(json.dumps({"calm_mode": True, "whisper_model": "small"}), encoding="utf-8")
    migrated = setup_dicto.ensure_config_file(legacy_dir, profile="lite")
    data = json.loads(migrated.read_text(encoding="utf-8"))
    assert data["ui"]["calm_mode"] is True
    assert data["whisper"]["model"] == "large-v3-turbo"
    assert (legacy_dir / "whisper-config.json").exists()


def test_tinyasr_dll_all_branches_and_sha256_verification(tmp_path):
    art_dir = tmp_path / "tinyasr"
    art_dir.mkdir()

    # 1. Без URL (при отключённом default release) и без build -> False + нет .part файлов
    with patch.object(setup_dicto, "DEFAULT_TINYASR_DLL_URL", ""):
        assert setup_dicto.ensure_tinyasr_dll(art_dir) is False
    assert not list(art_dir.glob("*.part"))

    # 2. Ручной URL без SHA-256 и без --allow-unverified-dll -> отказ
    assert setup_dicto.ensure_tinyasr_dll(art_dir, tinyasr_url="https://example.invalid/tinyasr.dll") is False

    # 3. Несовпадение SHA-256 -> отказ и очистка .part
    payload = b"MZ-fake-dll-bytes"
    wrong_sha = "0" * 64
    good_sha = hashlib.sha256(payload).hexdigest()

    class FakeResp:
        def __init__(self, data: bytes):
            self._data = data
            self._pos = 0

        def read(self, n=-1):
            if n < 0:
                out = self._data[self._pos:]
                self._pos = len(self._data)
                return out
            out = self._data[self._pos:self._pos + n]
            self._pos += len(out)
            return out

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with patch("urllib.request.urlopen", return_value=FakeResp(payload)):
        assert setup_dicto.ensure_tinyasr_dll(
            art_dir,
            tinyasr_url="https://example.invalid/tinyasr.dll",
            tinyasr_sha256=wrong_sha,
        ) is False
    assert not (art_dir / "tinyasr.dll").exists()
    assert not list(art_dir.glob("*.part"))

    # 4. Совпадение SHA-256 -> успех
    with patch("urllib.request.urlopen", return_value=FakeResp(payload)):
        assert setup_dicto.ensure_tinyasr_dll(
            art_dir,
            tinyasr_url="https://example.invalid/tinyasr.dll",
            tinyasr_sha256=good_sha,
        ) is True
    assert (art_dir / "tinyasr.dll").read_bytes() == payload

    # 5. Повторный вызов переиспользует локальный файл без сети
    with patch("urllib.request.urlopen", side_effect=AssertionError("Network must not be called")):
        assert setup_dicto.ensure_tinyasr_dll(art_dir) is True


def test_main_lite_returns_nonzero_when_tinyasr_dll_missing(tmp_path):
    with (
        patch.object(setup_dicto, "probe_nvidia_smi", return_value=None),
        patch.object(setup_dicto, "DEFAULT_TINYASR_DLL_URL", ""),
    ):
        rc = setup_dicto.main([
            "--profile", "lite",
            "--skip-pip",
            "--tinyasr-dir", str(tmp_path / "empty_tinyasr"),
            "--data-dir", str(tmp_path / "data"),
        ])
    assert rc != 0
