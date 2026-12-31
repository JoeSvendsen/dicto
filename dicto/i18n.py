"""Локализация интерфейса Dicto (EN / RU / ES) с автоопределением языка ОС."""

from __future__ import annotations

import locale
import os
from typing import Optional

SUPPORTED_UI_LANGUAGES = ("en", "ru", "es")

TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        "tray_panel": "Dicto — Dashboard",
        "tray_asr_menu": "ASR Engine",
        "tray_llm_menu": "AI Model",
        "tray_llm_rules_only": "Rules only (AI off)",
        "tray_llm_settings": "Configure Cloud AI...",
        "tray_calm_mode": "Calm Mode",
        "tray_open_logs": "Open Logs",
        "tray_restart": "Restart",
        "tray_quit": "Quit",
        "engine_tinyasr_label": "TinyASR (CPU, fast)",
        "engine_whisper_label": "Whisper (large-v3-turbo)",
        "status_switching": "Switching engine...",
        "status_ready_tinyasr": "Ready • TinyASR (CPU, fast)",
        "status_ready_whisper": "Ready • Whisper large-v3-turbo",
        "status_loading": "Loading model...",
        "asr_switching": "⏳ Switching...",
        "asr_loading": "○ Loading...",
        "mode_dictation": "Dictation",
        "mode_dictation_desc": "paste speech at cursor",
        "mode_voice_edit": "Voice Edit",
        "mode_voice_edit_desc": "rewrite selected text",
        "mode_ai_lookup": "AI Lookup",
        "mode_ai_lookup_desc": "explain or translate",
        "today_label": "TODAY:",
        "today_dictations": "dict.",
        "today_ai_actions": "AI actions",
        "today_saved": "min saved",
        "history_title": "HISTORY",
        "history_hint": "click to copy",
        "history_empty": "No recordings yet",
        "engines_title": "ENGINES (STT & AI)",
        "slm_disabled": "○ AI off (configure)",
        "llm_settings_title": "AI Model & Cloud API Settings",
        "llm_mode_label": "Processing Mode",
        "llm_mode_rules": "Rules only (no AI)",
        "llm_mode_local": "Local model (offline)",
        "llm_mode_cloud": "Cloud model (API)",
        "llm_local_model_label": "Local Model:",
        "llm_provider_label": "Provider:",
        "llm_model_label": "Model (choose or type any):",
        "llm_base_url_label": "API Base URL:",
        "llm_api_key_label": "API Key:",
        "llm_show_key": "Show",
        "llm_hide_key": "Hide",
        "llm_key_optional_hint": "Optional for local OpenAI-compatible servers (Ollama, LM Studio)",
        "llm_btn_test": "Test Connection",
        "llm_btn_save": "Save & Activate",
        "llm_btn_cancel": "Cancel",
        "llm_testing": "Testing connection...",
        "llm_saving": "Applying settings...",
        "vocab_title": "PERSONAL VOCABULARY ({count})",
        "vocab_hint": "comma-separated terms",
        "vocab_add_btn": "+ Add",
        "vocab_added": "✓ Added: {count}",
        "vocab_exists": "Already in vocabulary",
        "btn_calm_on": "✓ Calm",
        "btn_calm_off": "Calm Mode",
        "btn_logs": "Logs",
        "btn_restart": "⟳ Restart",
        "btn_quit": "✕ Quit",
        "ai_lookup_default_action": "Explain clearly in English",
        "ai_lookup_card_title": "✦ AI LOOKUP",
        "ai_lookup_error": "Could not get a response from the language model.",
    },
    "ru": {
        "tray_panel": "Dicto — Панель",
        "tray_asr_menu": "Движок ASR",
        "tray_llm_menu": "Модель ИИ",
        "tray_llm_rules_only": "Только правила (без ИИ)",
        "tray_llm_settings": "Настроить облачные ИИ…",
        "tray_calm_mode": "Спокойный режим (Calm Mode)",
        "tray_open_logs": "Открыть журнал",
        "tray_restart": "Перезапустить",
        "tray_quit": "Выход",
        "engine_tinyasr_label": "TinyASR (CPU, быстрый)",
        "engine_whisper_label": "Whisper (large-v3-turbo)",
        "status_switching": "Переключение движка...",
        "status_ready_tinyasr": "Готов • TinyASR (CPU, быстрый)",
        "status_ready_whisper": "Готов • Whisper large-v3-turbo",
        "status_loading": "Загрузка модели...",
        "asr_switching": "⏳ Переключение...",
        "asr_loading": "○ Загрузка...",
        "mode_dictation": "Диктовка",
        "mode_dictation_desc": "вставка речи на месте",
        "mode_voice_edit": "Voice Edit",
        "mode_voice_edit_desc": "исправление текста",
        "mode_ai_lookup": "AI Lookup",
        "mode_ai_lookup_desc": "перевод у курсора",
        "today_label": "СЕГОДНЯ:",
        "today_dictations": "диктов.",
        "today_ai_actions": "AI действий",
        "today_saved": "мин сэкономлено",
        "history_title": "ИСТОРИЯ",
        "history_hint": "кликните для копирования",
        "history_empty": "Записей пока нет",
        "engines_title": "ДВИЖКИ (РЕЧЬ И ИИ)",
        "slm_disabled": "○ ИИ выкл. (настроить)",
        "llm_settings_title": "Настройка моделей ИИ и облачных API",
        "llm_mode_label": "Режим обработки текста",
        "llm_mode_rules": "Только правила (без ИИ)",
        "llm_mode_local": "Локальная модель (офлайн)",
        "llm_mode_cloud": "Облачная модель (API)",
        "llm_local_model_label": "Локальная модель:",
        "llm_provider_label": "Провайдер:",
        "llm_model_label": "Модель (выберите или впишите любую):",
        "llm_base_url_label": "Адрес сервиса (Base URL):",
        "llm_api_key_label": "API-ключ:",
        "llm_show_key": "Показать",
        "llm_hide_key": "Скрыть",
        "llm_key_optional_hint": "Необязательно для локальных серверов (Ollama, LM Studio)",
        "llm_btn_test": "Проверить подключение",
        "llm_btn_save": "Сохранить и включить",
        "llm_btn_cancel": "Отмена",
        "llm_testing": "Проверка подключения…",
        "llm_saving": "Применение настроек…",
        "vocab_title": "ЛИЧНЫЙ СЛОВАРЬ ({count})",
        "vocab_hint": "термины через запятую",
        "vocab_add_btn": "+ В словарь",
        "vocab_added": "✓ Добавлено: {count}",
        "vocab_exists": "Уже есть в словаре",
        "btn_calm_on": "✓ Calm",
        "btn_calm_off": "Calm Mode",
        "btn_logs": "Логи",
        "btn_restart": "⟳ Перезапуск",
        "btn_quit": "✕ Выход",
        "ai_lookup_default_action": "Переведи на русский язык",
        "ai_lookup_card_title": "✦ AI АНАЛИЗ",
        "ai_lookup_error": "Не удалось получить ответ от языковой модели.",
    },
    "es": {
        "tray_panel": "Dicto — Panel",
        "tray_asr_menu": "Motor ASR",
        "tray_llm_menu": "Modelo IA",
        "tray_llm_rules_only": "Solo reglas (sin IA)",
        "tray_llm_settings": "Configurar IA en la nube...",
        "tray_calm_mode": "Modo tranquilo (Calm)",
        "tray_open_logs": "Abrir registros",
        "tray_restart": "Reiniciar",
        "tray_quit": "Salir",
        "engine_tinyasr_label": "TinyASR (CPU, rápido)",
        "engine_whisper_label": "Whisper (large-v3-turbo)",
        "status_switching": "Cambiando motor...",
        "status_ready_tinyasr": "Listo • TinyASR (CPU, rápido)",
        "status_ready_whisper": "Listo • Whisper large-v3-turbo",
        "status_loading": "Cargando modelo...",
        "asr_switching": "⏳ Cambiando...",
        "asr_loading": "○ Cargando...",
        "mode_dictation": "Dictado",
        "mode_dictation_desc": "pegar voz en el cursor",
        "mode_voice_edit": "Voice Edit",
        "mode_voice_edit_desc": "editar texto seleccionado",
        "mode_ai_lookup": "AI Lookup",
        "mode_ai_lookup_desc": "explicar o traducir",
        "today_label": "HOY:",
        "today_dictations": "dict.",
        "today_ai_actions": "acciones IA",
        "today_saved": "min ahorrados",
        "history_title": "HISTORIAL",
        "history_hint": "clic para copiar",
        "history_empty": "Aún no hay grabaciones",
        "engines_title": "MOTORES (VOZ E IA)",
        "slm_disabled": "○ IA desactivada (configurar)",
        "llm_settings_title": "Configuración de IA y API en la nube",
        "llm_mode_label": "Modo de procesamiento",
        "llm_mode_rules": "Solo reglas (sin IA)",
        "llm_mode_local": "Modelo local (offline)",
        "llm_mode_cloud": "Modelo en la nube (API)",
        "llm_local_model_label": "Modelo local:",
        "llm_provider_label": "Proveedor:",
        "llm_model_label": "Modelo (elige o escribe cualquiera):",
        "llm_base_url_label": "URL del servicio:",
        "llm_api_key_label": "Clave API:",
        "llm_show_key": "Mostrar",
        "llm_hide_key": "Ocultar",
        "llm_key_optional_hint": "Opcional para servidores locales (Ollama, LM Studio)",
        "llm_btn_test": "Probar conexión",
        "llm_btn_save": "Guardar y activar",
        "llm_btn_cancel": "Cancelar",
        "llm_testing": "Probando conexión...",
        "llm_saving": "Aplicando configuración...",
        "vocab_title": "VOCABULARIO PERSONAL ({count})",
        "vocab_hint": "términos separados por coma",
        "vocab_add_btn": "+ Añadir",
        "vocab_added": "✓ Añadido: {count}",
        "vocab_exists": "Ya está en el vocabulario",
        "btn_calm_on": "✓ Calm",
        "btn_calm_off": "Modo Calm",
        "btn_logs": "Registros",
        "btn_restart": "⟳ Reiniciar",
        "btn_quit": "✕ Salir",
        "ai_lookup_default_action": "Traduce o explica en español",
        "ai_lookup_card_title": "✦ ANÁLISIS IA",
        "ai_lookup_error": "No se pudo obtener respuesta del modelo de lenguaje.",
    },
}


def resolve_ui_language(configured: Optional[str] = "auto") -> str:
    """Возвращает код языка UI ('en', 'ru' или 'es'); при 'auto' определяет по локали ОС."""
    raw = str(configured or "auto").strip().lower()
    if raw in SUPPORTED_UI_LANGUAGES:
        return raw
    # Автоопределение по системной локали
    candidates: list[str] = []
    for env_key in ("DICTO_LANG", "LC_ALL", "LANG"):
        val = os.environ.get(env_key, "").strip().lower()
        if val:
            candidates.append(val)
    try:
        loc, _ = locale.getlocale()
        if loc:
            candidates.append(loc.lower())
    except Exception:
        pass
    for cand in candidates:
        if cand.startswith("ru") or "russian" in cand:
            return "ru"
        if cand.startswith("es") or "spanish" in cand:
            return "es"
        if cand.startswith("en") or "english" in cand:
            return "en"
    return "en"


def t(key: str, lang: str = "en", **kwargs) -> str:
    """Возвращает локализованную строку с безопасным fallback на английский."""
    code = lang if lang in TRANSLATIONS else "en"
    template = TRANSLATIONS[code].get(key) or TRANSLATIONS["en"].get(key) or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template
