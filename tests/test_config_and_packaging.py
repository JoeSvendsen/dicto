"""Тесты конфигурации, упаковки и констант Dicto (S1, S3)."""

import json
import tomllib
from pathlib import Path

from dicto import constants

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_config_example_valid_and_clean():
    cfg_path = PROJECT_ROOT / "config.example.json"
    assert cfg_path.exists()
    raw = cfg_path.read_text(encoding="utf-8")
    data = json.loads(raw)

    assert data["engine"] == "tinyasr"
    assert data["whisper"]["model"] == "large-v3-turbo"
    assert data["whisper"]["device"] == "auto"
    assert data["whisper"]["compute_type"] == "auto"
    assert data["whisper"]["language"] == "ru"
    assert data["post_processor"]["mode"] == "rules_only"
    assert data["post_processor"]["enabled"] is False
    assert data["post_processor"]["n_threads"] is None
    assert data["text_rules"]["word_corrections"] == {}
    assert data["text_rules"]["project_terms"] == []

    # Проверка отсутствия личных токенов и битых кодировок
    forbidden_tokens = [
        "TryoTrix",
        "Meeting Analyst",
        "Single Living Plan",
        "intent.md",
        "Gemini 4 Argon",
        "RTX 4060",
        "CLAUDE.md",
        "РґРІРѕ",
    ]
    for token in forbidden_tokens:
        assert token not in raw, f"Личный или повреждённый токен найден в config.example.json: {token}"

    # Проверка отсутствия снятых моделей small/base
    assert data["whisper"]["model"] not in ("small", "base")
    assert '"small"' not in raw
    assert '"base"' not in raw


def test_constants_disallow_legacy_whisper_models():
    assert constants.DEFAULT_ENGINE_NAME == "tinyasr"
    assert constants.ALLOWED_WHISPER_MODELS == ("large-v3-turbo",)
    assert "small" not in constants.ALLOWED_WHISPER_MODELS
    assert "base" not in constants.ALLOWED_WHISPER_MODELS
    assert "small" in constants.FORBIDDEN_LEGACY_WHISPER_MODELS
    assert "base" in constants.FORBIDDEN_LEGACY_WHISPER_MODELS
    assert constants.IPC_PORT == 48123
    assert constants.IPC_MAX_PAYLOAD_BYTES == 65536


def test_pyproject_dependencies_and_extras():
    pp_path = PROJECT_ROOT / "pyproject.toml"
    assert pp_path.exists()
    data = tomllib.loads(pp_path.read_text(encoding="utf-8"))

    base_deps = " ".join(data["project"]["dependencies"]).lower()
    assert "av>=" in base_deps, "PyAV (av) обязан входить в базовые зависимости для Lite"
    assert "torch" not in base_deps

    extras = data["project"]["optional-dependencies"]
    for name in ("whisper", "slm", "cuda", "full", "dev"):
        assert name in extras, f"Отсутствует extra-профиль: {name}"


def test_gitignore_protects_runtime_configs_and_artifacts():
    gi_text = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    lines = {line.strip() for line in gi_text.splitlines() if line.strip()}
    for required in ("config.json", "whisper-config.json", "dicto*.log", "build/", "dist/", "*.egg-info/"):
        assert required in lines, f"В .gitignore отсутствует правило: {required}"


def test_license_preserves_original_mit_attribution():
    lic = (PROJECT_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in lic
    assert "Daniel Gächter" in lic


def test_config_migration_from_legacy_whisper_config(tmp_path):
    from dicto.config import load_config, save_config

    legacy_path = tmp_path / "whisper-config.json"
    legacy_path.write_text(
        json.dumps(
            {
                "calm_mode": True,
                "whisper_model": "small",
                "smart_post_processing": {"enabled": True, "model": "qwen2.5-0.5b"},
            }
        ),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg["ui"]["calm_mode"] is True
    assert cfg["whisper"]["model"] == "large-v3-turbo"
    assert cfg["post_processor"]["enabled"] is True
    assert cfg["post_processor"]["mode"] == "slm"
    assert cfg["post_processor"]["model"] == "qwen2.5-0.5b"
    assert legacy_path.exists(), "Старый whisper-config.json не должен удаляться при чтении"

    saved = save_config(tmp_path, cfg)
    assert saved.name == "config.json"
    assert saved.exists()


def test_config_normalizes_legacy_base_and_skips_invalid_regex(caplog):
    from dicto.config import compile_regex_rules, normalize_config

    cfg = normalize_config({"whisper": {"model": "base"}})
    assert cfg["whisper"]["model"] == "large-v3-turbo"

    rules = compile_regex_rules({"[unclosed": "X", r"\bок\b": "OK"}, "test_rules")
    assert len(rules) == 1
    assert rules[0][1] == "OK"

    cfg_slm = normalize_config({"post_processor": {"enabled": True}})
    assert cfg_slm["post_processor"]["mode"] == "slm"
    assert cfg_slm["post_processor"]["enabled"] is True

