"""
post_processor.py - Модуль семантической постобработки распознанного текста.
Обеспечивает устранение повторов, ложных стартов, восстановление IT-терминов
и расстановку знаков вопроса через ультралегкую SLM (Qwen2.5-1.5B/0.5B-Instruct).
Полностью потокобезопасен, защищен от OOM и диалоговых галлюцинаций.
"""

from abc import ABC, abstractmethod
from typing import Optional, Dict, Any, Set
import logging
import os
import re
import time
import threading

logger = logging.getLogger("SmartPostProcessor")

DEFAULT_REPO_ID = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
DEFAULT_FILENAME = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
DEFAULT_MODEL_DIR = os.path.join(os.path.dirname(__file__), "models")
MIN_FREE_VRAM_MB = 350.0  # Порог VRAM Guard для безопасного инференса (D-01)
MIN_VRAM_PREFLIGHT_MB = 1400.0  # Pre-Flight порог для загрузки 1.5B модели (D-05)

MODEL_REGISTRY: dict[str, dict[str, Any]] = {
    "qwen2.5-1.5b": {
        "repo_id": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "n_ctx": 2048,
        "vram_mb": 1150.0,
    },
    "qwen2.5-0.5b": {
        "repo_id": "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        "filename": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "n_ctx": 4096,
        "vram_mb": 400.0,
    },
}


def resolve_model_path(path: Optional[str]) -> Optional[str]:
    """Гарантирует абсолютный путь к модели независимо от CWD процесса."""
    if not path:
        return path
    if os.path.isabs(path):
        return path
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(base_dir, path))


def get_free_vram_mb() -> float:
    """Возвращает объем свободной физической VRAM в мегабайтах."""
    try:
        import torch
        if torch.cuda.is_available():
            free_bytes, _ = torch.cuda.mem_get_info()
            return free_bytes / (1024 * 1024)
    except Exception:
        pass
    return float("inf")


# Детерминированный словарь терминов проекта (D-07/D-09)
PROJECT_TERMS = [
    (re.compile(r'\bвисперт[ -]?тайп\b', re.IGNORECASE), 'whisper-type'),
    (re.compile(r'\bвиспер[ -]?тайп\b', re.IGNORECASE), 'whisper-type'),
    (re.compile(r'\bвиспертайп\b', re.IGNORECASE), 'whisper-type'),
    (re.compile(r'\bкв[еи]н[ -]?два[ -]?точка[ -]?пять\b', re.IGNORECASE), 'Qwen 2.5'),
    (re.compile(r'\bкв[еи]н\b', re.IGNORECASE), 'Qwen'),
    (re.compile(r'\bмини[ -]?сипиэм\b', re.IGNORECASE), 'MiniCPM'),
    (re.compile(r'\bпо[ -]?иплайны\b', re.IGNORECASE), 'pipelines'),
    (re.compile(r'\bпо[ -]?иплайн\b', re.IGNORECASE), 'pipeline'),
    (re.compile(r'\bмитинг[ -]?энелист\b', re.IGNORECASE), 'Meeting Analyst'),
    (re.compile(r'\bтиэспи\b', re.IGNORECASE), 'TSP'),
    (re.compile(r'\bинтент[ -]?эмди\b', re.IGNORECASE), 'intent.md'),
    (re.compile(r'\bсингл[ -]?ливинг[ -]?план\b', re.IGNORECASE), 'Single Living Plan'),
    (re.compile(r'\bгит[ -]?коммит\b', re.IGNORECASE), 'git commit'),
    (re.compile(r'\bгит[ -]?пуш\b', re.IGNORECASE), 'git push'),
]


def apply_project_terms(text: str) -> str:
    """Детерминированная нормализация IT-терминов и названий проектов."""
    if not text:
        return text
    result = text
    for pattern, replacement in PROJECT_TERMS:
        result = pattern.sub(replacement, result)
    return result


def clean_speech_stutters(text: str) -> str:
    """
    Детерминированное устранение механических заиканий и оговорок исправления на лету.
    Мгновенно убирает повторы слов и сбивчивые формы («первые первые», «одну одно»).
    """
    if not text:
        return text
    # 1. Повторы одинаковых слов подряд через пробел: «первые первые» -> «первые», «мне мне» -> «мне»
    res = re.sub(r'\b([а-яёa-z]+)\s+\1\b', r'\1', text, flags=re.IGNORECASE)
    res = re.sub(r'\b([а-яёa-z]+)\s+\1\b', r'\1', res, flags=re.IGNORECASE)
    # 2. Оговорки согласования / исправления на лету:
    res = re.sub(r'\bодну\s+одно\b', 'одно', res, flags=re.IGNORECASE)
    res = re.sub(r'\bодно\s+одну\b', 'одну', res, flags=re.IGNORECASE)
    res = re.sub(r'\bвсю\s+весь\b', 'весь', res, flags=re.IGNORECASE)
    res = re.sub(r'\bвесь\s+всю\b', 'всю', res, flags=re.IGNORECASE)
    res = re.sub(r'\bэту\s+этот\b', 'этот', res, flags=re.IGNORECASE)
    res = re.sub(r'\bэтот\s+эту\b', 'эту', res, flags=re.IGNORECASE)
    return res


# Защитные экраны ложных срабатываний (False Positives Shield)
FP_SUBJECT_REGEX = re.compile(
    r"^(?:я|мы|ты|вы|он|она|они|команда|никто)\s+(?:не\s+)?(?:знаю|знаем|знаешь|знаете|знает|знают|выяснил|выяснили|уверен|уверены|помню|помним|понял|поняли|понимаю|понимаем|понимает|разобрались|вижу|видим|заметил|заметили|думаю|считаю)\b",
    re.IGNORECASE,
)
FP_ELLIPTIC_REGEX = re.compile(
    r"^(?:не\s+(?:знаю|знаем|помню|помним|уверен|уверены|в\s+курсе|понимаю|понимаем)|понятия\s+не\s+имею|без\s+понятия|трудно\s+сказать|неизвестно|непонятно|не\s+имеет\s+значения)\b",
    re.IGNORECASE,
)
FP_INTRO_REGEX = re.compile(
    r"^(?:как\s+(?:будто|раз|обычно|всегда|правило|известно|минимум|максимум|следствие|результат|вариант|видно|оказалось|выяснилось|ни\s+странно|назло|говорится|мне\s+кажется|нам\s+кажется|только|и\s+|я\b|мы\b|ты\b|вы\b|он\b|она\b|они\b|это\b)|что\s+(?:касается|характерно|интересно|удивительно|важно|главное|самое|бы\s+ни|ни\s+говори|ж\b)|потому\s+что|из-за\s+того\s+что|так\s+как|в\s+то\s+время\s+как|после\s+того\s+как|перед\s+тем\s+как)\b|^(?:когда|пока|где|куда|кто|что|какой|какая|какое|какие)\b[^.!?]+,\s+(?:то|так|там|тут|здесь|тот|та|те|я|мы|ты|вы|он|она|оно|они|это|все|всё|нужно|надо|можно|будет|стоит|давай|давайте|сразу|тогда|обязательно)\b",
    re.IGNORECASE,
)
FP_EXCLAMATION_REGEX = re.compile(
    r"^(?:как|какой)\s+(?:же|прекрасно|здорово|бы|хорошо|чудесно|красиво)\b|\b(?:только\s+не|бы\s+мог\s+подумать|бы\s+подумал)\b",
    re.IGNORECASE,
)
FP_TERMINAL_IMPERATIVE_REGEX = re.compile(
    r",\s+и\s+(?:иди|сделай|закрой|беги|ложись|отправь|передай|напиши)\b[^.!?]*[.]?$",
    re.IGNORECASE,
)
FP_SUBORDINATE_THAT_REGEX = re.compile(
    r",\s+что\s+(?:я|мы|он|она|оно|они|это|все|всё)\b",
    re.IGNORECASE,
)

# Вопросительные синтаксические конструкции
QUESTION_STARTS_REGEX = re.compile(
    r"^(?:как|зачем|почему|где|куда|откуда|когда|кто|что|сколько|чей|чья|чье|чьи|какой|какая|какое|какие|каков|какова|каково|каковы)\b",
    re.IGNORECASE,
)
MODAL_QUESTION_REGEX = re.compile(
    r"^(?:можно\s+ли|будет\s+ли|сможем\s+ли|стоит\s+ли|надо\s+ли|нужно\s+ли|есть\s+ли|было\s+ли|будут\s+ли|может\s+ли|могут\s+ли|удалось\s+ли)\b",
    re.IGNORECASE,
)
POLITE_REQUEST_REGEX = re.compile(
    r"^(?:не\s+)?(?:подскаж(?:и(?:те)?|ешь|ете)|скаж(?:и(?:те)?|ешь|ете)|поясн(?:и(?:те)?|ишь)|уточн(?:и(?:те)?|ишь)|посмотр(?:и(?:те)?|ишь)|провер(?:ь(?:те)?|ишь|ите)|знаешь|знаете)\b(?:,\s*|[^.!?;\n]{0,80}?[,:]?\s*)\b(?:где|куда|как|когда|ли|сколько|почему|какой|какая|какое|какие)\b",
    re.IGNORECASE,
)
HYPOTHESIS_QUESTION_REGEX = re.compile(
    r"^(?:а\s+что\s+если|что\s+если|а\s+если)\b",
    re.IGNORECASE,
)
TAG_QUESTION_REGEX = re.compile(
    r",\s*(?:верно|правильно|да|не\s+так\s+ли|ведь\s+так)\s*[.]?$",
    re.IGNORECASE,
)
ALTERNATIVE_TAIL_REGEX = re.compile(
    r"\b(?:или\s+(?:нет|как|что)|или\s+ты|или\s+вы)\s*[.]?$",
    re.IGNORECASE,
)
CONVERSATIONAL_QUESTION_REGEX = re.compile(
    r"\b(?:ты\s+вообще|вы\s+вообще|или\s+(?:ты|вы)\s+просто)\b",
    re.IGNORECASE,
)


def apply_question_guard(text: str) -> str:
    """
    Детерминированный синтаксический Question Regex Guard (Уровень 2).
    Анализирует структуру высказывания, отсекает ложные срабатывания (FP Shield)
    и восстанавливает знак '?' для прямых, модальных, разделительных вопросов и вежливых просьб.
    """
    if not text or not text.strip():
        return text

    stripped = text.strip()
    if stripped.endswith("?") or stripped.endswith("!"):
        return text

    # Разбиваем на предложения по границам пунктуации, чтобы анализировать финальную смысловую клаузу
    sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', stripped) if s.strip()]
    if not sentences:
        return text

    last_clause = sentences[-1]

    # Быстрый байпас: короткие реплики (<= 1 слова) не трансформируются
    words = last_clause.split()
    if len(words) <= 1:
        return text

    # 1. Защитные экраны ложных срабатываний (False Positives Shield)
    if FP_SUBJECT_REGEX.search(last_clause):
        return text
    if FP_ELLIPTIC_REGEX.search(last_clause):
        return text
    if FP_INTRO_REGEX.search(last_clause):
        return text
    if FP_EXCLAMATION_REGEX.search(last_clause):
        return text
    if FP_TERMINAL_IMPERATIVE_REGEX.search(last_clause):
        return text
    if FP_SUBORDINATE_THAT_REGEX.search(last_clause):
        return text

    # 2. Вопросительные синтаксические конструкции
    is_question = (
        QUESTION_STARTS_REGEX.search(last_clause) is not None
        or MODAL_QUESTION_REGEX.search(last_clause) is not None
        or POLITE_REQUEST_REGEX.search(last_clause) is not None
        or HYPOTHESIS_QUESTION_REGEX.search(last_clause) is not None
        or TAG_QUESTION_REGEX.search(last_clause) is not None
        or ALTERNATIVE_TAIL_REGEX.search(last_clause) is not None
        or CONVERSATIONAL_QUESTION_REGEX.search(last_clause) is not None
    )

    if is_question:
        if text.rstrip().endswith("."):
            trailing_whitespace = text[len(text.rstrip()):]
            return text.rstrip()[:-1] + "?" + trailing_whitespace
        else:
            return text + "?"

    return text


# ---------------------------------------------------------------------------
# Voice Edit Mode (Ctrl+Alt+F) Core: Системный промпт и двухфазная санитизация
# ---------------------------------------------------------------------------
TRANSFORMATION_SYSTEM_PROMPT = """Ты — высокоточный локальный движок редактирования текста в реальном времени.
Твоя задача: применить голосовую инструкцию пользователя к переданному фрагменту текста.

СТРОЖАЙШИЕ ПРАВИЛА:
1. Выведи ТОЛЬКО итоговый трансформированный текст. Никаких вступлений, пояснений, комментариев, вежливостей.
2. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО добавлять мета-фразы: "Вот исправленный текст:", "Конечно:", "Изменения применены:", "Result:".
3. Если исходный текст был фрагментом кода или имел определенные отступы/переносы строк — сохрани точный стиль форматирования, отступы и синтаксис.
4. Не оборачивай результат в тройные кавычки (```), если сам исходный текст не содержал Markdown-блока кода.
5. Если инструкция просит исправить стиль, ошибки, переформулировать или изменить структуру — измени текст строго по инструкции.
6. Если инструкция противоречива или бессмысленна — верни исходный текст без изменений."""


def sanitize_transformation_response(response: str, original_text: str) -> str:
    """
    Двухфазная очистка ответа SLM:
    1. Срезание паразитных преамбул и вводных фраз.
    2. Удаление парных внешних Markdown-блоков (```lang ... ```), если оригинал их не имел.
    3. Синхронизация завершающих переводов строк (\n).
    """
    if not response:
        return original_text

    text = response.strip()

    # 1. Удаление паразитных разговорных префиксов
    text = re.sub(
        r"^(?:конечно|вот|результат|исправленный вариант|готово|изменено|here is|sure|transformed text|result)[\s\S]*?:\s*",
        "",
        text,
        flags=re.IGNORECASE
    )

    # 2. Двухфазная зачистка парных Markdown-блоков кода
    original_has_fences = original_text.strip().startswith("```")
    if not original_has_fences:
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z0-9_\-\+\#]*\s*\r?\n?", "", text)
        if text.endswith("```"):
            text = re.sub(r"\r?\n?```\s*$", "", text)

    # 3. Синхронизация концевых переносов строк
    orig_ends_with_newline = original_text.endswith("\n") or original_text.endswith("\r\n")
    if not orig_ends_with_newline:
        text = text.rstrip("\r\n")
    else:
        if not (text.endswith("\n") or text.endswith("\r\n")):
            text = text + ("\r\n" if "\r\n" in original_text else "\n")

    return text




# ---------------------------------------------------------------------------
# AI Lookup Mode (Ctrl+Alt+T) Core: Системный промпт и динамическая санитизация
# ---------------------------------------------------------------------------
LOOKUP_SYSTEM_PROMPT = """Ты — персональный русскоязычный интеллектуальный аналитик и эксперт-ассистент.
Твоя задача — проанализировать выделенный текст (CONTEXT) и выполнить устную инструкцию пользователя (INSTRUCTION).

ЖЕЛЕЗНЫЕ ПРАВИЛА (СТРОГО ОБЯЗАТЕЛЬНО):
1. ЯЗЫК ОТВЕТА — ИСКЛЮЧИТЕЛЬНО РУССКИЙ:
   - Если инструкция задана на русском языке, весь твой ответ ОБЯЗАН быть на грамотном, естественном русском языке.
   - КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО использовать любые китайские, японские или восточноазиатские иероглифы (ханьцзы). За появление любого иероглифа — немедленный штраф.
   - Не оставляй полупереведенных фраз и суржика. Все общие английские фразы и описания должны быть переведены и объяснены по-русски.
   - ИСКЛЮЧЕНИЕ ДЛЯ АНГЛИЙСКОГО: оставляй на английском ТОЛЬКО имена собственные, названия программных продуктов, брендов и ключевых сущностей (например: "Remote Agents", "Remote Control", "Google", "GitHub", "Python").

2. СМЫСЛ ИНСТРУКЦИИ:
   - Если запрос «Объясни простыми словами» (или аналогичный): объясни СУТЬ понятным языком, без заумной терминологии, не копируй сухой исходный текст. Объясни, что это такое, чем они отличаются и когда что используется.
   - Если запрос на перевод: выдай точный и связный литературный перевод на русский язык.
   - Если запрос «В чем ошибка»: укажи точную причину сбоя и конкретный способ исправления.
   - Если запрос «Выжимка» или «Саммари»: выдели главные тезисы в 2-4 маркированных пункта.

3. ФОРМАТ И ЧИСТОТА:
   - Отвечай СТРОГО по существу, лаконично и структурированно.
   - ЗАПРЕЩЕНЫ любые вежливые вступления («Конечно!», «Вот ваш перевод:», «Вот ваше объяснение:») и пустые заключения («Надеюсь, помог!»). Сразу выдавай суть ответа."""


def sanitize_lookup_response(raw_text: str) -> str:
    """
    Санитизация ответа SLM в режиме AI Lookup:
    1. Срезание преамбул ("Вот перевод:", "Перевод:", "Ответ:", "Analysis:", "Here is...").
    2. Алгоритмический фильтр CJK иероглифов (защита от китайских галлюцинаций Qwen).
    3. Очистка внешних обрамляющих кавычек, если модель обернула весь ответ.
    4. Нормализация пробелов и переносов строк.
    """
    if not raw_text:
        return ""
    text = raw_text.strip()
    text = re.sub(
        r"^(?:вот\s+(?:ваш\s+)?(?:перевод|ответ|анализ)|конечно(?:\s*!)?|перевод|ответ|результат|here\s+is(?:\s+the)?(?:\s+translation)?|sure|analysis)[\s\S]*?:\s*",
        "",
        text,
        flags=re.IGNORECASE
    )
    # Фильтрация китайских иероглифов
    if re.search(r'[一-鿿]', text):
        text = re.sub(r'[一-鿿]+', '', text)
        text = re.sub(r'[ 	]{2,}', ' ', text)

    if (text.startswith('"') and text.endswith('"')) or (text.startswith('«') and text.endswith('»')):
        text = text[1:-1].strip()
    return text.strip()


def calculate_lookup_max_tokens(selected_text: str, instruction: str, base_max_tokens: int = 1024) -> int:
    """Динамический расчет max_tokens под AI Lookup с защитой от переполнения VRAM."""
    sel_words = len(selected_text.split())
    inst_words = len(instruction.split())
    estimated = int(sel_words * 2.0) + int(inst_words * 2.5) + 256
    return min(base_max_tokens, max(128, estimated))


DEFAULT_SYSTEM_PROMPT = """Ты — специализированный модуль коррекции устной речи для программиста.
Твоя единственная задача — преобразовать распознанную речь в грамотный русский текст.

ПРАВИЛА ОБРАБОТКИ:
1. Устраняй заикания, повторы слов и оговорки: «мне мне» -> «мне», «первые первые» -> «первый», «одну одно» -> «одно», «всю весь» -> «весь».
2. Исправляй обрывы на полуслове и самоперебивания: если автор сбился или сразу исправил слово («мы берем... точнее нет, создаем»), убирай ошибочный вариант.
3. Сохраняй все смысловые предложения, мысли, факты и уточнения автора (например, «Ну там видеопамять относительно того, что сейчас.») — их удалять запрещено!
4. Ставь знак вопроса '?' ТОЛЬКО тогда, когда предложение по логике и смыслу действительно является вопросом: прямой вопрос («зачем нам второй движок?»), альтернативный вопрос («ты проверял или нет?», «или ты просто...»), разделительный переспрос («мы встречаемся завтра, верно?»), вежливый вопрос-просьба («подскажи, где...», «не подскажешь, сколько...»). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО ставить знак вопроса '?' в обычных утвердительных и сложноподчиненных предложениях только из-за наличия союзных слов (как, как будто, где, когда, что, почему, кто) — например: «Как будто модель даже не думает и ставит знаки там, где не надо.», «Когда мы закончим, я напишу.», «Я знаю, как это работает.» — здесь на конце ОБЯЗАНА стоять точка '.'.
5. Восстанавливай английские IT-термины и названия:
   - висперт тайп / виспер тайп -> whisper-type
   - виспер -> Whisper
   - квен / квин -> Qwen
   - мини сипиэм -> MiniCPM
   - по иплайны -> pipelines
   - пайплайны -> пайплайны
   - митинг энелист -> Meeting Analyst
   - тиэспи -> TSP
   - гит коммит -> git commit
   - гит пуш -> git push
   - джемини четыре аргон -> Gemini 4 Argon
   - интент эмди -> intent.md
   - сингл ливинг план -> Single Living Plan
   - пул реквест -> pull request
   - вев / вэнв -> venv

ПРИМЕРЫ:
Исходная речь: "нам нужно усилить усилить эту часть архитектуры."
Исправленный вариант: Нам нужно усилить эту часть архитектуры.

Исходная речь: "должен быть первые первые вот этот транш собрать всю весь контекст с этим связанный."
Исправленный вариант: Должен быть первый вот этот транш, собрать весь контекст, с этим связанный.

Исходная речь: "произношу одну одно слово потом понимаю что оно не правильно."
Исправленный вариант: Произношу одно слово, потом понимаю, что оно неправильно.

Исходная речь: "зачем нам использовать второй движок если whisper работает стабильно."
Исправленный вариант: Зачем нам использовать второй движок, если Whisper работает стабильно?

Исходная речь: "это сильно нагрузит ноутбук ну там видеопамять относительно того что сейчас."
Исправленный вариант: Это сильно нагрузит ноутбук? Ну, там видеопамять относительно того, что сейчас.

Исходная речь: "ты вообще это где-то в постпроцессинге прописывал или ты просто сказал мне что сделал а на самом деле не сделал."
Исправленный вариант: Ты вообще это где-то в постпроцессинге прописывал или ты просто сказал мне, что сделал, а на самом деле не сделал?

Исходная речь: "подскажи где лежит конфигурационный файл."
Исправленный вариант: Подскажи, где лежит конфигурационный файл?

Исходная речь: "не подскажешь сколько сейчас времени."
Исправленный вариант: Не подскажешь, сколько сейчас времени?

Исходная речь: "мы встречаемся завтра в десять верно."
Исправленный вариант: Мы встречаемся завтра в десять, верно?

Исходная речь: "я сейчас специально скажу висперт тайп это название нашего проекта."
Исправленный вариант: Я сейчас специально скажу whisper-type — это название нашего проекта.

Исходная речь: "давай запустим эти по иплайны на сервере."
Исправленный вариант: Давай запустим эти pipelines на сервере.

Исходная речь: "сделай гит коммит и отправь пуш в ветку мэйн."
Исправленный вариант: Сделай git commit и отправь push в ветку main.

ОГРАНИЧЕНИЯ:
- Язык вывода — строго русский (за исключением восстанавливаемых английских IT-терминов). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО переводить русские фразы на английский язык!
- Ставь знак вопроса '?' только в реальных по смыслу вопросах; в повествовательных и сложноподчиненных утверждениях обязательно сохраняй точку '.'.
- Никогда не обрезай и не удаляй предложения — обрабатывай и сохраняй всё надиктованное сообщение целиком.
- НЕ отвечай на вопросы. НЕ вступай в диалог.
- ЗАПРЕЩЕНО добавлять комментарии («Вот исправление:»), теги reasoning или кавычки.
- Выводи ТОЛЬКО исправленный текст."""


class BaseLLMBackend(ABC):
    """Абстрактный бэкенд инференса языковой модели."""

    @abstractmethod
    def load(self, model_path: Optional[str] = None, n_ctx: int = 4096, n_gpu_layers: int = -1) -> bool:
        """Загрузка весов модели в VRAM с поддержкой автоскачивания (D-08)."""
        pass

    @abstractmethod
    def generate(self, prompt: str, max_tokens: int = 2048, temperature: float = 0.1) -> str:
        """Синхронная генерация ответа."""
        pass

    @abstractmethod
    def unload(self) -> None:
        """Освобождение VRAM и выгрузка контекста."""
        pass

    @property
    @abstractmethod
    def is_loaded(self) -> bool:
        """Флаг готовности модели."""
        pass


class LlamaCppBackend(BaseLLMBackend):
    """
    Высокопроизводительный бэкенд на базе llama-cpp-python (GGUF Q4_K_M).
    Поддерживает автоматическую загрузку с HF Hub и аппаратное ускорение cuBLAS.
    """

    def __init__(self, repo_id: str = DEFAULT_REPO_ID, filename: str = DEFAULT_FILENAME):
        self.repo_id = repo_id
        self.filename = filename
        self._llm = None
        self._loaded = False
        self.last_finish_reason: Optional[str] = None

    def load(self, model_path: Optional[str] = None, n_ctx: int = 4096, n_gpu_layers: int = -1) -> bool:
        try:
            import llama_cpp
        except ImportError:
            logger.error("Библиотека llama-cpp-python не установлена! Запустите установку prebuilt wheels.")
            return False

        if not model_path or not os.path.exists(model_path):
            os.makedirs(DEFAULT_MODEL_DIR, exist_ok=True)
            target_path = os.path.join(DEFAULT_MODEL_DIR, self.filename)
            if not os.path.exists(target_path):
                logger.info(f"Загрузка чекпоинта {self.filename} с Hugging Face Hub ({self.repo_id})...")
                try:
                    from huggingface_hub import hf_hub_download
                    model_path = hf_hub_download(
                        repo_id=self.repo_id,
                        filename=self.filename,
                        local_dir=DEFAULT_MODEL_DIR,
                        local_dir_use_symlinks=False
                    )
                except Exception as e:
                    logger.error(f"Не удалось загрузить веса с HF Hub: {e}")
                    return False
            else:
                model_path = target_path

        try:
            logger.info(f"Инициализация LlamaCppBackend: {model_path} (n_ctx={n_ctx}, n_gpu_layers={n_gpu_layers})")
            self._llm = llama_cpp.Llama(
                model_path=model_path,
                n_ctx=n_ctx,
                n_gpu_layers=n_gpu_layers,
                n_threads=4,
                verbose=False
            )
            self._loaded = True
            return True
        except Exception as e:
            logger.error(f"Сбой при загрузке модели в llama-cpp: {e}")
            self._loaded = False
            return False

    def generate(self, prompt: str, max_tokens: int = 2048, temperature: float = 0.1) -> str:
        if not self._loaded or self._llm is None:
            raise RuntimeError("Бэкенд не инициализирован.")
        
        output = self._llm(
            prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            top_p=0.9,
            stop=["Исходная речь:", "<|im_end|>", "###", "<|endoftext|>"],
            echo=False
        )
        choice = output["choices"][0]
        self.last_finish_reason = choice.get("finish_reason")
        return choice["text"].strip()

    def unload(self) -> None:
        if self._llm is not None:
            del self._llm
            self._llm = None
        self._loaded = False
        import gc
        gc.collect()

    @property
    def is_loaded(self) -> bool:
        return self._loaded


class DummyPostProcessorBackend(BaseLLMBackend):
    """Тестовый мок-бэкенд для Ahead-of-Time TDD верификации."""

    def __init__(self, responses: Optional[Dict[str, str]] = None, finish_reason: str = "stop"):
        self.responses = responses or {}
        self._loaded = False
        self.generate_calls = 0
        self.last_finish_reason: Optional[str] = finish_reason
        self.last_max_tokens: Optional[int] = None

    def load(self, model_path: Optional[str] = None, n_ctx: int = 4096, n_gpu_layers: int = -1) -> bool:
        self._loaded = True
        return True

    def generate(self, prompt: str, max_tokens: int = 2048, temperature: float = 0.1) -> str:
        self.generate_calls += 1
        self.last_max_tokens = max_tokens
        # Поддержка распознавания Voice Edit промптов
        match_ve = re.search(r'<instruction>\s*(.*?)\s*</instruction>', prompt, re.DOTALL)
        if match_ve:
            inst = match_ve.group(1).strip()
            if inst in self.responses:
                return self.responses[inst]
        # Извлекаем пользовательскую реплику из секции <|im_start|>user
        match = re.search(r'<\|im_start\|>user\s*?\n\s*?Исходная речь:\s*"(.*?)"', prompt, re.DOTALL)
        if match:
            user_text = match.group(1).strip()
            if user_text in self.responses:
                return self.responses[user_text]
        for k, v in self.responses.items():
            if f'Исходная речь: "{k}"' in prompt:
                return v
        return "Тестовый очищенный текст"

    def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded


class SmartPostProcessor:
    """
    Архитектурно защищенный оркестратор постобработки.
    Реализует:
    - Потокобезопасность через non-blocking threading.Lock (D-05)
    - Аппаратный VRAM Guard и Pre-Flight Check (D-01, D-05)
    - Байпас одиночных слов (0 ms latency) (D-04)
    - Защиту от диалоговых галлюцинаций через Semantic Overlap Guard (D-03)
    - Синхронный прогрев при инициализации (D-04)
    - Детерминированную нормализацию IT-терминов до и после LLM (D-07/D-09)
    - Двухуровневый синтаксический Question Regex Guard (Tier 2, безусловный терминальный шлюз)
    """

    def __init__(
        self,
        backend: BaseLLMBackend,
        model_path: Optional[str] = None,
        enabled: bool = True,
        timeout_sec: float = 2.5,
        n_ctx: int = 4096,
        temperature: float = 0.1,
        max_tokens: int = 2048,
        system_prompt: Optional[str] = None,
        min_overlap_ratio: float = 0.40,
        config: Optional[dict] = None,
    ):
        self.backend = backend
        self.model_path = model_path
        self.enabled = enabled
        self.timeout_sec = timeout_sec
        self.n_ctx = n_ctx
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self.min_overlap_ratio = min_overlap_ratio
        self.config = config or {}

        self.active_model = self.config.get("model", "qwen2.5-1.5b")
        self.active_path = resolve_model_path(self.model_path or self.config.get("model_path", "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"))
        self.fallback_path = resolve_model_path(self.config.get("fallback_model_path", "models/qwen2.5-0.5b-instruct-q4_k_m.gguf"))
        self.effective_n_ctx = self.n_ctx

        ve_cfg = self.config.get("voice_edit", {})
        self.voice_edit_max_tokens = int(ve_cfg.get("max_tokens", self.config.get("voice_edit_max_tokens", 1200)))
        self.max_selected_chars = int(ve_cfg.get("max_selected_chars", self.config.get("max_selected_chars", 3500)))
        ai_cfg = self.config.get("ai_lookup", {})
        self.lookup_max_tokens = int(ai_cfg.get("max_tokens", self.config.get("lookup_max_tokens", 1024)))
        self.lookup_default_action = ai_cfg.get("default_action", "Переведи на русский язык")
        
        self._ready_event = threading.Event()
        self._infer_lock = threading.Lock()

    @property
    def is_ready(self) -> bool:
        """Потокобезопасная проверка готовности сервиса к работе (D-02)."""
        return self._ready_event.is_set() and self.backend.is_loaded

    def initialize(self) -> bool:
        """Последовательная загрузка и обязательный предпрогрев (D-02, D-04, D-05, D-06)."""
        logger.info("Запуск последовательной инициализации SmartPostProcessor...")

        target_model = self.config.get("model", "qwen2.5-1.5b")
        model_path = resolve_model_path(self.model_path or self.config.get("model_path", "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"))
        fallback_path = resolve_model_path(self.config.get("fallback_model_path", "models/qwen2.5-0.5b-instruct-q4_k_m.gguf"))

        active_model = target_model
        active_path = model_path

        # 2. VRAM Pre-Flight Check
        free_vram = get_free_vram_mb()
        if target_model == "qwen2.5-1.5b":
            if free_vram < MIN_VRAM_PREFLIGHT_MB:
                logger.warning(
                    "[VRAM-PREFLIGHT-FALLBACK] Свободно лишь %.1f МБ VRAM (< %.1f МБ). "
                    "Превентивное переключение на qwen2.5-0.5b во избежание паники CUDA-аллокатора.",
                    free_vram, MIN_VRAM_PREFLIGHT_MB
                )
                active_model = "qwen2.5-0.5b"
                active_path = fallback_path

        # 3. Проверка физического наличия файла весов (только для LlamaCppBackend)
        if isinstance(self.backend, LlamaCppBackend) and active_path and not os.path.exists(active_path):
            if active_model != "qwen2.5-0.5b" and fallback_path and os.path.exists(fallback_path):
                logger.warning(
                    "[FALLBACK] Модель %s не найдена по пути %s. Откат на %s.",
                    active_model, active_path, fallback_path
                )
                active_model = "qwen2.5-0.5b"
                active_path = fallback_path

        # 4. Динамическое определение n_ctx из реестра
        effective_n_ctx = MODEL_REGISTRY.get(active_model, {}).get("n_ctx", self.n_ctx)

        self.active_model = active_model
        self.active_path = active_path
        self.effective_n_ctx = effective_n_ctx

        # 5. Инициализация бэкенда с защитой от сбоев
        success = False
        try:
            success = self.backend.load(active_path, n_ctx=effective_n_ctx)
        except Exception as exc:
            logger.error("[LLAMA-INIT-ERROR] Сбой инициализации %s: %s. Попытка аварийного отката.", active_model, exc)
            if active_model != "qwen2.5-0.5b" and fallback_path and os.path.exists(fallback_path):
                active_model = "qwen2.5-0.5b"
                active_path = fallback_path
                effective_n_ctx = MODEL_REGISTRY["qwen2.5-0.5b"]["n_ctx"]
                self.active_model = active_model
                self.active_path = active_path
                self.effective_n_ctx = effective_n_ctx
                try:
                    success = self.backend.load(active_path, n_ctx=effective_n_ctx)
                except Exception as exc2:
                    logger.error("[LLAMA-FALLBACK-ERROR] Аварийный откат на 0.5b не удался: %s", exc2)
                    success = False
            else:
                success = False

        if success:
            self.warmup()
            self._ready_event.set()
            logger.info("SmartPostProcessor успешно инициализирован и прогрет (%s, n_ctx=%d).", active_model, effective_n_ctx)
            return True
        else:
            logger.error("Не удалось загрузить бэкенд SmartPostProcessor.")
            self._ready_event.clear()
            return False

    def warmup(self) -> None:
        """Синхронный прогрев весов и cuBLAS графов на 1 токене (D-04)."""
        if not self.backend.is_loaded:
            return
        t0 = time.time()
        try:
            dummy_prompt = self._build_prompt("Тест.")
            _ = self.backend.generate(dummy_prompt, max_tokens=1, temperature=self.temperature)
            logger.info(f"Фоновый прогрев (warmup) завершен за {time.time() - t0:.2f}s.")
        except Exception as e:
            logger.warning(f"Ошибка во время warmup: {e}")

    def _check_vram_guard(self) -> bool:
        """Проверка запаса свободной физической VRAM (D-01)."""
        free_mb = get_free_vram_mb()
        if free_mb < MIN_FREE_VRAM_MB:
            logger.warning(f"[VRAM-GUARD] Недостаточно VRAM: доступно {free_mb:.1f} MB (требуется {MIN_FREE_VRAM_MB} MB). Fallback.")
            return False
        return True

    def _calculate_overlap(self, input_text: str, output_text: str) -> float:
        """
        Вычисление коэффициента семантического пересечения токенов (D-03).
        Оценивает максимальное сохранение относительно входа и выхода,
        поддерживая удаление ложных стартов и отсекая ответы чат-бота.
        """
        def tokenize(s: str) -> Set[str]:
            words = re.findall(r'[a-zA-Zа-яА-Я0-9]+', s.lower())
            return {w[:5] for w in words if len(w) > 2}

        in_tokens = tokenize(input_text)
        out_tokens = tokenize(output_text)
        if not in_tokens or not out_tokens:
            return 1.0
        intersection = in_tokens.intersection(out_tokens)
        return max(len(intersection) / len(in_tokens), len(intersection) / len(out_tokens))

    def calculate_max_tokens(self, word_count: int) -> int:
        """Динамический расчет max_tokens под длину фразы для устранения latency (H-03)."""
        return min(self.max_tokens, max(64, int(word_count * 3.5) + 40))

    def _build_prompt(self, raw_text: str) -> str:
        """Формирование контекстного запроса с Few-Shot защитой (D-03)."""
        return (
            f"<|im_start|>system\n{self.system_prompt}<|im_end|>\n"
            f"<|im_start|>user\n"
            f"Исходная речь: \"{raw_text}\"\n"
            f"Исправленный вариант:<|im_end|>\n"
            f"<|im_start|>assistant\n"
        )

    def process(self, raw_text: str, audio_duration: float = 0.0) -> str:
        """
        Основная точка входа нормализации текста.
        Гарантирует 0 ms оверхед на одиночных словах, защиту от зависания пула потоков
        и мгновенный fallback на raw_text при любых нештатных ситуациях.
        Вызов apply_question_guard является безусловным терминальным шлюзом во всех ветках возврата (D-04).
        """
        if not self.enabled or not self.is_ready or not raw_text or not raw_text.strip():
            return apply_question_guard(raw_text)

        text_clean = raw_text.strip()

        # 1. Быстрый байпас одиночных слов (D-04): 0 ms latency
        words = text_clean.split()
        if len(words) == 1 and not text_clean.endswith("?"):
            return apply_question_guard(clean_speech_stutters(apply_project_terms(raw_text)))

        # 2. Неблокирующий захват замка инференса (D-05)
        if not self._infer_lock.acquire(blocking=False):
            logger.warning("[POST-PROC-BUSY] Инференс занят предыдущей задачей. Мгновенный откат к сырому тексту.")
            return apply_question_guard(clean_speech_stutters(apply_project_terms(raw_text)))

        try:
            # 3. Аппаратная проверка VRAM Guard (D-01)
            if not self._check_vram_guard():
                return apply_question_guard(clean_speech_stutters(apply_project_terms(raw_text)))

            prompt = self._build_prompt(text_clean)
            
            # 4. Вызов генерации с динамическим max_tokens (D-02 / H-03)
            word_count = len(text_clean.split())
            effective_max_tokens = self.calculate_max_tokens(word_count)
            candidate = self.backend.generate(prompt, max_tokens=effective_max_tokens, temperature=self.temperature)
            candidate = candidate.strip().strip('"').strip("'")

            # 4.1. Защита от срезания текста по finish_reason == 'length' (H-03)
            finish_reason = getattr(self.backend, "last_finish_reason", None)
            if finish_reason == "length":
                logger.warning(
                    f"[POST-PROC-TRUNCATED] SLM output truncated (max_tokens={effective_max_tokens}, finish_reason='length'). "
                    f"Falling back to raw transcription."
                )
                return apply_question_guard(clean_speech_stutters(apply_project_terms(raw_text)))

            # 5. Санитарная валидация: защита от пустых строк и циклического раздувания
            if not candidate or len(candidate) > len(text_clean) * 3:
                logger.warning(f"[POST-PROC-REJECT] Раздувание вывода: '{candidate}'. Возврат оригинала.")
                return apply_question_guard(clean_speech_stutters(apply_project_terms(raw_text)))

            # 6. Алгоритмический Semantic Overlap Guard (D-03)
            overlap = self._calculate_overlap(text_clean, candidate)
            if overlap < self.min_overlap_ratio:
                logger.warning(
                    f"[POST-PROC-CHATBOT-TRAP] Обнаружена галлюцинация чат-бота (Overlap {overlap:.2f} < {self.min_overlap_ratio}). "
                    f"Кандидат: '{candidate}'. Возврат оригинала."
                )
                return apply_question_guard(clean_speech_stutters(apply_project_terms(raw_text)))

            # 7. Финальная детерминированная постобработка: очистка заиканий, терминов и синтаксический Question Guard
            candidate = clean_speech_stutters(candidate)
            candidate = apply_project_terms(candidate)

            return apply_question_guard(candidate)

        except Exception as e:
            logger.error(f"Сбой SmartPostProcessor: {e}. Безопасный возврат сырого текста.")
            return apply_question_guard(clean_speech_stutters(apply_project_terms(raw_text)))
        finally:
            self._infer_lock.release()

    def calculate_transform_max_tokens(self, selected_text: str, instruction: str) -> int:
        """Динамический расчет max_tokens под Voice Edit с лимитом voice_edit_max_tokens (D-03)."""
        sel_words = len(selected_text.split())
        inst_words = len(instruction.split())
        estimated_tokens = int(sel_words * 1.5) + int(inst_words * 2.0) + 128
        return min(self.voice_edit_max_tokens, max(128, estimated_tokens))

    def transform(
        self,
        selected_text: str,
        instruction: str,
        timeout_sec: Optional[float] = None
    ) -> str:
        """
        Трансформация выделенного текста по голосовой инструкции (Voice Edit Mode).
        Защищен от OOM (D-03), гонок инференса (D-02) и Markdown-артефактов (D-05).
        """
        if not selected_text or not selected_text.strip():
            return selected_text
        if not instruction or not instruction.strip():
            return selected_text

        # 1. Защита VRAM: усечение до safe limit
        if len(selected_text) > self.max_selected_chars:
            logger.warning(
                "[VOICE-EDIT-VRAM] Длина выделения (%d) превышает %d. Безопасное усечение.",
                len(selected_text), self.max_selected_chars
            )
            selected_text = selected_text[:self.max_selected_chars]

        # 2. Неблокирующий захват замка инференса
        acquired = self._infer_lock.acquire(blocking=False)
        if not acquired:
            logger.warning("[VOICE-EDIT-BUSY] Замок инференса занят. Fallback к исходному тексту.")
            return selected_text

        try:
            max_tok = self.calculate_transform_max_tokens(selected_text, instruction)
            user_content = (
                f"<source_text>\n{selected_text}\n</source_text>\n\n"
                f"<instruction>\n{instruction}\n</instruction>"
            )
            prompt = (
                f"<|im_start|>system\n{TRANSFORMATION_SYSTEM_PROMPT}<|im_end|>\n"
                f"<|im_start|>user\n{user_content}<|im_end|>\n"
                f"<|im_start|>assistant\n"
            )
            raw_result = self.backend.generate(
                prompt=prompt,
                max_tokens=max_tok,
                temperature=0.1,
            )
            return sanitize_transformation_response(raw_result, selected_text)
        except Exception as e:
            logger.error("[VOICE-EDIT-ERROR] Ошибка трансформации SLM: %s. Возврат оригинала.", e)
            return selected_text
        finally:
            self._infer_lock.release()

    def is_slm_available(self) -> bool:
        """Проверяет доступность и готовность модели SLM к инференсу (D-05)."""
        return bool(self.enabled and self.is_ready and self.backend and self.backend.is_loaded)

    def lookup(
        self,
        selected_text: str,
        instruction: str = "",
        default_action: str = "Переведи на русский язык",
        lock_timeout: float = 5.0
    ) -> str:
        """
        Выполняет инференс SLM для режима AI Lookup с защитой _infer_lock (D-05) и VRAM Guard.
        """
        if not selected_text or not selected_text.strip():
            return "Текст не выделен."

        if not self.is_slm_available():
            logger.warning("[AI-LOOKUP-UNAVAILABLE] SLM модель не готова или отключена.")
            return "Ассистент недоступен (модель не загружена)."

        clean_instruction = instruction.strip() if instruction and instruction.strip() else default_action

        if len(selected_text) > self.max_selected_chars:
            logger.warning(
                "[AI-LOOKUP-VRAM] Длина выделения (%d) превышает %d. Усечение.",
                len(selected_text), self.max_selected_chars
            )
            selected_text = selected_text[:self.max_selected_chars]

        acquired = self._infer_lock.acquire(blocking=True, timeout=lock_timeout)
        if not acquired:
            logger.warning("[AI-LOOKUP-TIMEOUT] Таймаут захвата замка SLM (%.1fc).", lock_timeout)
            return "Ошибка: модель занята другой задачей (таймаут ожидания)."

        try:
            max_tok = calculate_lookup_max_tokens(selected_text, clean_instruction, self.lookup_max_tokens)
            user_content = (
                f"<context>\n{selected_text}\n</context>\n\n"
                f"<instruction>\n{clean_instruction}\n</instruction>"
            )
            prompt = (
                f"<|im_start|>system\n{LOOKUP_SYSTEM_PROMPT}<|im_end|>\n"
                f"<|im_start|>user\n{user_content}<|im_end|>\n"
                f"<|im_start|>assistant\n"
            )
            raw_result = self.backend.generate(
                prompt=prompt,
                max_tokens=max_tok,
                temperature=0.1,
            )
            return sanitize_lookup_response(raw_result)
        except Exception as e:
            logger.error("[AI-LOOKUP-ERROR] Ошибка инференса SLM: %s", e)
            return f"Ошибка при анализе текста: {e}"
        finally:
            self._infer_lock.release()

    def toggle(self) -> bool:
        """Переключение активности модуля."""
        self.enabled = not self.enabled
        return self.enabled


def create_post_processor(config: Optional[dict] = None) -> SmartPostProcessor:
    """Фабричная функция создания SmartPostProcessor из словаря конфигурации."""
    cfg = config or {}
    sp_cfg = dict(cfg.get("smart_post_processing", {}))
    if "voice_edit" in cfg:
        sp_cfg["voice_edit"] = cfg["voice_edit"]
    if "ai_lookup" in cfg:
        sp_cfg["ai_lookup"] = cfg["ai_lookup"]
    backend_name = sp_cfg.get("backend", "llama_cpp")
    model_path = sp_cfg.get("model_path", None)
    enabled = sp_cfg.get("enabled", True)
    timeout_sec = sp_cfg.get("timeout_sec", 2.5)
    temperature = sp_cfg.get("temperature", 0.1)
    n_ctx = sp_cfg.get("n_ctx", 2048)
    max_tokens = sp_cfg.get("max_tokens", 2048)
    min_overlap = sp_cfg.get("min_overlap_ratio", 0.40)

    if backend_name == "dummy":
        backend = DummyPostProcessorBackend()
    else:
        backend = LlamaCppBackend()

    return SmartPostProcessor(
        backend=backend,
        model_path=model_path,
        enabled=enabled,
        timeout_sec=timeout_sec,
        n_ctx=n_ctx,
        temperature=temperature,
        max_tokens=max_tokens,
        min_overlap_ratio=min_overlap,
        config=sp_cfg,
    )
