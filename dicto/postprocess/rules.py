"""Детерминированные правила очистки текста, пунктуации, галлюцинаций и капитализации."""

from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Optional

from dicto.config import (
    DEFAULT_HALLUCINATION_PHRASES,
    DEFAULT_SPOKEN_PUNCTUATION,
    compile_regex_rules,
)

logger = logging.getLogger("dicto.postprocess.rules")

# Пустой словарь по умолчанию: личные термины задаются пользователем в config.json
PROJECT_TERMS: list[tuple[re.Pattern[str], str]] = []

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

# Исправленный UTF-8 regex капитализации латиницы и кириллицы
_CAPITALIZE_AFTER_PUNCT_RE = re.compile(r"([.!?]\s+)([a-zа-яё])")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,.;:!?])")


def compile_project_terms(terms: Optional[Iterable[Any]]) -> list[tuple[re.Pattern[str], str]]:
    """Компилирует пользовательский список замен терминов из config.json."""
    compiled: list[tuple[re.Pattern[str], str]] = []
    if not terms:
        return compiled
    for item in terms:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            pat_str, repl = item
        elif isinstance(item, dict):
            pat_str, repl = item.get("pattern", ""), item.get("replacement", "")
        else:
            continue
        if not isinstance(pat_str, str) or not pat_str:
            continue
        try:
            compiled.append((re.compile(pat_str, re.IGNORECASE), str(repl)))
        except re.error as exc:
            logger.warning("Пропущен некорректный regex в project_terms (%r): %s", pat_str, exc)
    return compiled


def apply_project_terms(
    text: str,
    terms: Optional[Iterable[tuple[re.Pattern[str], str]]] = None,
) -> str:
    """Нормализация пользовательских терминов (из конфига; по умолчанию — без личных правил)."""
    if not text:
        return text
    rules = list(terms) if terms is not None else PROJECT_TERMS
    result = text
    for pattern, replacement in rules:
        result = pattern.sub(replacement, result)
    return result


def apply_word_corrections(
    text: str,
    corrections: Optional[dict[str, str]] = None,
) -> str:
    """Применяет пользовательские замены слов из config.json (безопасно к битым regex)."""
    if not text or not corrections:
        return text
    result = text
    for pattern, replacement in compile_regex_rules(corrections, "text_rules.word_corrections"):
        result = pattern.sub(replacement, result)
    return result


def apply_spoken_punctuation(
    text: str,
    rules: Optional[dict[str, str]] = None,
) -> str:
    """Заменяет произнесённые знаки препинания (чистый UTF-8, расширяемо через config.json)."""
    if not text:
        return text
    mapping = rules if rules is not None else DEFAULT_SPOKEN_PUNCTUATION
    result = text
    for pattern, replacement in compile_regex_rules(mapping, "text_rules.spoken_punctuation"):
        result = pattern.sub(replacement, result)
    result = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", result)
    result = _MULTI_SPACE_RE.sub(" ", result)
    return result.strip()


def capitalize_sentences(text: str) -> str:
    """Поднимает регистр первой буквы текста и после . ! ? для латиницы и кириллицы."""
    if not text:
        return text
    stripped = text.strip()
    if not stripped:
        return text
    capped = stripped[0].upper() + stripped[1:]
    return _CAPITALIZE_AFTER_PUNCT_RE.sub(lambda m: m.group(1) + m.group(2).upper(), capped)


def filter_hallucinations(
    segments: list[Any],
    phrases: Optional[Iterable[str]] = None,
    no_speech_threshold: Optional[float] = None,
) -> list[Any]:
    """Отсеивает известные фантомные фразы ASR (чистый UTF-8)."""
    active_phrases = [p.strip().lower() for p in (phrases if phrases is not None else DEFAULT_HALLUCINATION_PHRASES) if isinstance(p, str) and p.strip()]
    valid: list[Any] = []
    for seg in segments:
        txt = str(getattr(seg, "text", "")).strip()
        if not txt:
            continue
        if no_speech_threshold is not None:
            nsp = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
            if nsp > no_speech_threshold:
                continue
        norm = txt.lower().strip(".,!?:;\"'()[] ")
        if any(norm == p or (len(p) >= 6 and p in norm and len(norm) <= len(p) + 8) for p in active_phrases):
            logger.debug("Отфильтрована галлюцинация: %r", txt)
            continue
        valid.append(seg)
    return valid


def remove_trailing_period(text: str, max_words: int = 3) -> str:
    """Убирает конечную точку у коротких фраз (<= max_words слов)."""
    if not text:
        return text
    stripped = text.strip()
    if stripped.endswith(".") and not stripped.endswith("...") and len(stripped.split()) <= max_words:
        return stripped[:-1]
    return stripped


def clean_speech_stutters(text: str) -> str:
    """Устраняет механические заикания и оговорки исправления на лету."""
    if not text:
        return text
    res = re.sub(r"\b([а-яёa-z]+)\s+\1\b", r"\1", text, flags=re.IGNORECASE)
    res = re.sub(r"\b([а-яёa-z]+)\s+\1\b", r"\1", res, flags=re.IGNORECASE)
    res = re.sub(r"\bодну\s+одно\b", "одно", res, flags=re.IGNORECASE)
    res = re.sub(r"\bодно\s+одну\b", "одну", res, flags=re.IGNORECASE)
    res = re.sub(r"\bвсю\s+весь\b", "весь", res, flags=re.IGNORECASE)
    res = re.sub(r"\bвесь\s+всю\b", "всю", res, flags=re.IGNORECASE)
    res = re.sub(r"\bэту\s+этот\b", "этот", res, flags=re.IGNORECASE)
    res = re.sub(r"\bэтот\s+эту\b", "эту", res, flags=re.IGNORECASE)
    return res


def apply_question_guard(text: str) -> str:
    """Детерминированный синтаксический Question Regex Guard (Уровень 2)."""
    if not text or not text.strip():
        return text

    stripped = text.strip()
    if stripped.endswith("?") or stripped.endswith("!"):
        return text

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", stripped) if s.strip()]
    if not sentences:
        return text

    last_clause = sentences[-1]
    if len(last_clause.split()) <= 1:
        return text

    if (
        FP_SUBJECT_REGEX.search(last_clause)
        or FP_ELLIPTIC_REGEX.search(last_clause)
        or FP_INTRO_REGEX.search(last_clause)
        or FP_EXCLAMATION_REGEX.search(last_clause)
        or FP_TERMINAL_IMPERATIVE_REGEX.search(last_clause)
        or FP_SUBORDINATE_THAT_REGEX.search(last_clause)
    ):
        return text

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
        return text + "?"

    return text


def apply_rules_pipeline(
    raw_text: str,
    text_rules_config: Optional[dict[str, Any]] = None,
    short_text_max_words: int = 3,
) -> str:
    """Полный детерминированный пайплайн правил (используется в Lite/rules_only и fallback)."""
    if not raw_text:
        return raw_text
    cfg = text_rules_config or {}
    text = apply_spoken_punctuation(raw_text, cfg.get("spoken_punctuation"))
    text = apply_word_corrections(text, cfg.get("word_corrections"))
    text = clean_speech_stutters(text)
    terms = compile_project_terms(cfg.get("project_terms"))
    if terms:
        text = apply_project_terms(text, terms)
    text = capitalize_sentences(text)
    text = apply_question_guard(text)
    if short_text_max_words > 0:
        text = remove_trailing_period(text, max_words=short_text_max_words)
    return text
