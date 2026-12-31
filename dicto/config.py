"""Типизированная конфигурация Dicto, миграция whisper-config.json и валидация regex."""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Optional

from dicto.constants import (
    ALLOWED_WHISPER_MODELS,
    CONFIG_EXAMPLE_FILENAME,
    CONFIG_FILENAME,
    DEFAULT_ENGINE_NAME,
    DEFAULT_LANGUAGE,
    DEFAULT_TINYASR_BEAM,
    DEFAULT_TINYASR_LANGS,
    DEFAULT_WHISPER_MODEL,
    FORBIDDEN_LEGACY_WHISPER_MODELS,
    LEGACY_CONFIG_FILENAME,
    SUPPORTED_ENGINES,
    TINYASR_SAMPLE_RATE,
)

from dicto.postprocess.cloud import (
    CLOUD_PROVIDERS,
    DEFAULT_CLOUD_ACTION_TIMEOUT_SEC,
    DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC,
)

logger = logging.getLogger("dicto.config")


def default_cloud_providers_config() -> dict[str, dict[str, str]]:
    """Возвращает стартовую конфигурацию для всех поддерживаемых облачных провайдеров."""
    return {
        pid: {
            "api_key": "",
            "model": spec.default_model,
            "base_url": spec.default_base_url,
        }
        for pid, spec in CLOUD_PROVIDERS.items()
    }

DEFAULT_SPOKEN_PUNCTUATION: dict[str, str] = {
    r"[\s,]*(?:двоеточие)[\s,]*": ": ",
    r"[\s,]*(?:точка с запятой)[\s,]*": "; ",
    r"[\s,]*(?:восклицательный знак)": "!",
    r"[\s,]*(?:вопросительный знак)": "?",
    r"[\s,]*(?:тире|дефис)[\s,]*": " - ",
    r"[\s,]*(?:косая черта|слэш|slash)[\s,]*": "/",
    r"[\s,]*(?:кавычки)": '"',
    r"[\s,]*(?:точка)": ".",
    r"[\s,]*(?:запятая)": ", ",
}

DEFAULT_HALLUCINATION_PHRASES: list[str] = [
    "редактор субтитров",
    "[музыка]",
    "музыка",
    "субтитры",
    "подписчики",
    "продолжение следует",
    "thanks for watching",
    "thank you for watching",
]


def default_config() -> dict[str, Any]:
    """Возвращает чистую нейтральную конфигурацию по умолчанию."""
    return {
        "engine": DEFAULT_ENGINE_NAME,
        "whisper": {
            "model": DEFAULT_WHISPER_MODEL,
            "device": "auto",
            "compute_type": "auto",
            "language": DEFAULT_LANGUAGE,
            "beam_size": None,
            "initial_prompt": "",
        },
        "tinyasr": {
            "model_dir": "models/tinyasr",
            "langs": DEFAULT_TINYASR_LANGS,
            "threads": None,
            "beam": DEFAULT_TINYASR_BEAM,
        },
        "hotkeys": {
            "dictation": "ctrl+alt+d",
            "voice_edit": "ctrl+alt+f",
            "ai_lookup": "ctrl+alt+t",
        },
        "audio": {
            "sample_rate": TINYASR_SAMPLE_RATE,
            "input_device": None,
            "auto_gain": True,
            "short_text_max_words": 3,
            "pause_period_threshold": 0.4,
        },
        "text_rules": {
            "spoken_punctuation": dict(DEFAULT_SPOKEN_PUNCTUATION),
            "word_corrections": {},
            "project_terms": [],
            "vocabulary": [],
            "hallucination_phrases": list(DEFAULT_HALLUCINATION_PHRASES),
        },
        "post_processor": {
            "mode": "rules_only",
            "enabled": False,
            "model": "qwen2.5-1.5b",
            "model_path": "models/qwen2.5-1.5b-instruct-q4_k_m.gguf",
            "fallback_model_path": "models/qwen2.5-0.5b-instruct-q4_k_m.gguf",
            "device": "auto",
            "n_threads": None,
            "timeout_sec": 2.5,
            "min_overlap_ratio": 0.4,
            "system_prompt": "",
            "voice_edit": {
                "max_tokens": 1200,
                "max_selected_chars": 3500,
            },
            "ai_lookup": {
                "max_tokens": 1024,
                "default_action": "Переведи на русский язык",
            },
            "cloud": {
                "provider": "deepseek",
                "timeout_sec": DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC,
                "action_timeout_sec": DEFAULT_CLOUD_ACTION_TIMEOUT_SEC,
                "providers": default_cloud_providers_config(),
            },
        },
        "ui": {
            "language": "auto",
            "live_glass": True,
            "calm_mode": False,
            "debug_transcription": False,
        },
    }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


def validate_whisper_model(model_name: Any) -> str:
    """Оставляет только разрешённую модель Whisper; small/base нормализуются с warning."""
    if not isinstance(model_name, str) or not model_name.strip():
        return DEFAULT_WHISPER_MODEL
    cleaned = model_name.strip().lower()
    if cleaned in FORBIDDEN_LEGACY_WHISPER_MODELS:
        logger.warning(
            "Устаревшая модель Whisper '%s' больше не поддерживается; переключено на '%s'.",
            cleaned,
            DEFAULT_WHISPER_MODEL,
        )
        return DEFAULT_WHISPER_MODEL
    if cleaned not in ALLOWED_WHISPER_MODELS:
        logger.warning(
            "Неизвестная модель Whisper '%s'; используется '%s'.",
            cleaned,
            DEFAULT_WHISPER_MODEL,
        )
        return DEFAULT_WHISPER_MODEL
    return cleaned


def compile_regex_rules(
    mapping: Optional[dict[str, str]],
    rule_kind: str = "spoken_punctuation",
) -> list[tuple[re.Pattern[str], str]]:
    """Компилирует пользовательские regex; битые паттерны логируются и пропускаются."""
    compiled: list[tuple[re.Pattern[str], str]] = []
    if not isinstance(mapping, dict):
        return compiled
    for pattern_str, replacement in mapping.items():
        if not isinstance(pattern_str, str) or not pattern_str:
            continue
        try:
            compiled.append((re.compile(pattern_str, re.IGNORECASE), str(replacement)))
        except re.error as exc:
            logger.warning(
                "Пропущен некорректный regex в %s (%r): %s",
                rule_kind,
                pattern_str,
                exc,
            )
    return compiled


def normalize_config(raw: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Нормализует новую и legacy-структуру конфига без мутации входного словаря."""
    data = default_config()
    if not isinstance(raw, dict):
        return data

    # Обратная совместимость со старыми ключами первого поколения
    legacy_asr = raw.get("asr") if isinstance(raw.get("asr"), dict) else {}
    legacy_sp = raw.get("smart_post_processing") if isinstance(raw.get("smart_post_processing"), dict) else {}

    # Поддержка секций
    merged = _deep_merge(data, raw)

    # Engine
    engine_val = raw.get("engine") or raw.get("engine_name") or legacy_asr.get("engine") or merged.get("engine")
    if isinstance(engine_val, str) and engine_val.strip().lower() in SUPPORTED_ENGINES:
        merged["engine"] = engine_val.strip().lower()
    else:
        merged["engine"] = DEFAULT_ENGINE_NAME

    # TinyASR legacy keys
    for src_key, dst_key in (
        ("tinyasr_dir", "model_dir"),
        ("tinyasr_langs", "langs"),
        ("tinyasr_threads", "threads"),
        ("tinyasr_beam", "beam"),
    ):
        if src_key in legacy_asr and legacy_asr[src_key] is not None:
            merged["tinyasr"][dst_key] = legacy_asr[src_key]
        elif src_key in raw and raw[src_key] is not None:
            merged["tinyasr"][dst_key] = raw[src_key]

    # Whisper legacy keys + обязательная валидация модели (REQ-4)
    raw_whisper = raw.get("whisper") if isinstance(raw.get("whisper"), dict) else {}
    whisper_model_val = raw_whisper.get("model")
    if whisper_model_val is None:
        whisper_model_val = raw.get("whisper_model") or raw_whisper.get("model_size")
    merged["whisper"]["model"] = validate_whisper_model(whisper_model_val)
    merged["whisper"].pop("model_size", None)

    # Calm mode legacy top-level (только если в новом ui.calm_mode нет явного значения)
    raw_ui = raw.get("ui") if isinstance(raw.get("ui"), dict) else {}
    if "calm_mode" in raw and isinstance(raw["calm_mode"], bool) and "calm_mode" not in raw_ui:
        merged["ui"]["calm_mode"] = raw["calm_mode"]

    raw_pp = raw.get("post_processor") if isinstance(raw.get("post_processor"), dict) else {}
    raw_hotkeys = raw.get("hotkeys") if isinstance(raw.get("hotkeys"), dict) else {}

    # Smart post processing legacy section (не перезаписывает новые значения)
    if legacy_sp:
        if "enabled" in legacy_sp and isinstance(legacy_sp["enabled"], bool) and "post_processor" not in raw:
            merged["post_processor"]["enabled"] = legacy_sp["enabled"]
            merged["post_processor"]["mode"] = "slm" if legacy_sp["enabled"] else "rules_only"
        for k in ("model", "model_path", "fallback_model_path", "n_ctx", "max_tokens", "temperature", "timeout_sec", "min_overlap_ratio"):
            if k in legacy_sp and k not in raw_pp:
                merged["post_processor"][k] = legacy_sp[k]

    # Legacy top-level voice_edit / ai_lookup (не перезаписывает новые секции и не тащит hotkey внутрь)
    for section in ("voice_edit", "ai_lookup"):
        if isinstance(raw.get(section), dict):
            legacy_sec = {k: v for k, v in raw[section].items() if k != "hotkey"}
            existing_new = raw_pp.get(section) if isinstance(raw_pp.get(section), dict) else {}
            merged["post_processor"][section] = _deep_merge(
                _deep_merge(merged["post_processor"].get(section, {}), legacy_sec),
                existing_new,
            )
            if "hotkey" in raw[section] and section not in raw_hotkeys:
                merged["hotkeys"][section] = raw[section]["hotkey"]

    # Убираем устаревшие дублирующиеся ключи из нормализованного словаря
    for legacy_key in ("calm_mode", "engine_name", "whisper_model", "asr", "smart_post_processing", "voice_edit", "ai_lookup"):
        merged.pop(legacy_key, None)

    # Синхронизация post_processor.enabled и mode (если enabled=true без явного mode -> slm)
    if "mode" not in raw_pp and isinstance(raw_pp.get("enabled"), bool):
        merged["post_processor"]["mode"] = "slm" if raw_pp["enabled"] else "rules_only"

    # Validate mode
    pp_mode = str(merged["post_processor"].get("mode", "rules_only")).strip().lower()
    if pp_mode not in ("rules_only", "slm", "cloud"):
        logger.warning("Неизвестный post_processor.mode='%s'; используется 'rules_only'.", pp_mode)
        pp_mode = "rules_only"
    merged["post_processor"]["mode"] = pp_mode
    if pp_mode == "cloud":
        merged["post_processor"]["enabled"] = True

    # Нормализация секции cloud
    cloud_cfg = merged["post_processor"].get("cloud")
    if not isinstance(cloud_cfg, dict):
        cloud_cfg = {}
    cloud_defaults = {
        "provider": "deepseek",
        "timeout_sec": DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC,
        "action_timeout_sec": DEFAULT_CLOUD_ACTION_TIMEOUT_SEC,
        "providers": default_cloud_providers_config(),
    }
    cloud_merged = _deep_merge(cloud_defaults, cloud_cfg)
    raw_provider = str(cloud_merged.get("provider", "deepseek")).strip().lower()
    if not raw_provider:
        raw_provider = "deepseek"
    cloud_merged["provider"] = raw_provider
    merged["post_processor"]["cloud"] = cloud_merged

    # Pre-validate text_rules regexes (warning only, preserve raw dict)
    tr = merged.get("text_rules", {})
    if isinstance(tr, dict):
        compile_regex_rules(tr.get("spoken_punctuation"), "text_rules.spoken_punctuation")
        compile_regex_rules(tr.get("word_corrections"), "text_rules.word_corrections")

    return merged


def resolve_config_path(data_dir: Path, explicit_path: Optional[Path] = None) -> Path:
    """Выбирает путь чтения: явный -> config.json -> существующий whisper-config.json."""
    if explicit_path is not None:
        return Path(explicit_path)
    primary = Path(data_dir) / CONFIG_FILENAME
    if primary.exists():
        return primary
    legacy = Path(data_dir) / LEGACY_CONFIG_FILENAME
    if legacy.exists():
        logger.info("Обнаружен старый конфиг %s; выполняется авточтение с миграцией при сохранении в %s.", legacy, primary)
        return legacy
    return primary


def load_config(data_dir: Path, explicit_path: Optional[Path] = None) -> dict[str, Any]:
    """Загружает и нормализует конфигурацию; при битом JSON пишет ошибку и возвращает дефолт."""
    cfg_path = resolve_config_path(data_dir, explicit_path)
    if not cfg_path.exists():
        example = Path(data_dir) / CONFIG_EXAMPLE_FILENAME
        if example.exists():
            try:
                raw_example = json.loads(example.read_text(encoding="utf-8"))
                return normalize_config(raw_example)
            except Exception as exc:
                logger.warning("Не удалось прочитать %s: %s", example, exc)
        return default_config()

    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        return normalize_config(raw)
    except Exception as exc:
        logger.error("Ошибка чтения конфига %s: %s. Используются настройки по умолчанию.", cfg_path, exc)
        return default_config()


def save_config(data_dir: Path, config: dict[str, Any], target_path: Optional[Path] = None) -> Path:
    """Атомарно сохраняет конфиг в config.json (tempfile + os.replace)."""
    dst = Path(target_path) if target_path is not None else (Path(data_dir) / CONFIG_FILENAME)
    dst.parent.mkdir(parents=True, exist_ok=True)
    normalized = normalize_config(config)
    payload = json.dumps(normalized, ensure_ascii=False, indent=2)

    fd, tmp_name = tempfile.mkstemp(prefix=".dicto_cfg_", suffix=".tmp", dir=str(dst.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(payload)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_name, dst)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return dst
