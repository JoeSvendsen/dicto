"""
post_processor.py - Модуль семантической постобработки распознанного текста.
Обеспечивает устранение повторов, ложных стартов, восстановление IT-терминов
и расстановку знаков вопроса через ультралегкую SLM (Qwen2.5-0.5B-Instruct).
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

DEFAULT_REPO_ID = "Qwen/Qwen2.5-0.5B-Instruct-GGUF"
DEFAULT_FILENAME = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
DEFAULT_MODEL_DIR = os.path.join(os.path.dirname(__file__), "models")
MIN_FREE_VRAM_MB = 350.0  # Порог VRAM Guard для безопасного инференса (D-01)

# Детерминированный словарь терминов проекта (D-07/D-09)
PROJECT_TERMS = [
    (re.compile(r'\bвисперт[ -]?тайп\b', re.IGNORECASE), 'whisper-type'),
    (re.compile(r'\bвиспер[ -]?тайп\b', re.IGNORECASE), 'whisper-type'),
    (re.compile(r'\bвиспертайп\b', re.IGNORECASE), 'whisper-type'),
    (re.compile(r'\bгига[ -]?эйм\b', re.IGNORECASE), 'GigaAM'),
    (re.compile(r'\bгига[ -]?эй[ -]?эм\b', re.IGNORECASE), 'GigaAM'),
    (re.compile(r'\bгигаам\b', re.IGNORECASE), 'GigaAM'),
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


DEFAULT_SYSTEM_PROMPT = """Ты — специализированный модуль коррекции устной речи для программиста.
Твоя единственная задача — преобразовать распознанную речь в грамотный русский текст.

ПРАВИЛА ОБРАБОТКИ:
1. Устраняй заикания, повторы слов и оговорки: «мне мне» -> «мне», «первые первые» -> «первый», «одну одно» -> «одно», «всю весь» -> «весь».
2. Исправляй обрывы на полуслове и самоперебивания: если автор сбился или сразу исправил слово («мы берем... точнее нет, создаем»), убирай ошибочный вариант.
3. Сохраняй все смысловые предложения, мысли, факты и уточнения автора (например, «Ну там видеопамять относительно того, что сейчас.») — их удалять запрещено!
4. ОБЯЗАТЕЛЬНО ставь знак вопроса '?', если фраза выражает вопрос, сомнение, альтернативу («или ты просто...»), проверку («ты вообще это делал?») либо содержит вопросительные слова (как, зачем, почему, где, когда, будет ли, можно ли).
5. Восстанавливай английские IT-термины и названия:
   - висперт тайп / виспер тайп -> whisper-type
   - виспер -> Whisper
   - гига эйм / гигаам -> GigaAM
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

Исходная речь: "зачем нам использовать второй движок если гигаам быстрее."
Исправленный вариант: Зачем нам использовать второй движок, если GigaAM быстрее?

Исходная речь: "это сильно нагрузит ноутбук ну там видеопамять относительно того что сейчас."
Исправленный вариант: Это сильно нагрузит ноутбук? Ну, там видеопамять относительно того, что сейчас.

Исходная речь: "ты вообще это где-то в постпроцессинге прописывал или ты просто сказал мне что сделал а на самом деле не сделал."
Исправленный вариант: Ты вообще это где-то в постпроцессинге прописывал или ты просто сказал мне, что сделал, а на самом деле не сделал?

Исходная речь: "я сейчас специально скажу висперт тайп это название нашего проекта а гига эйм это модель от сбера."
Исправленный вариант: Я сейчас специально скажу whisper-type — это название нашего проекта, а GigaAM — это модель от Сбера.

Исходная речь: "давай запустим эти по иплайны на сервере."
Исправленный вариант: Давай запустим эти pipelines на сервере.

Исходная речь: "сделай гит коммит и отправь пуш в ветку мэйн."
Исправленный вариант: Сделай git commit и отправь push в ветку main.

ОГРАНИЧЕНИЯ:
- Язык вывода — строго русский (за исключением восстанавливаемых английских IT-терминов). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО переводить русские фразы на английский язык!
- Если фраза содержит вопрос, в конце ОБЯЗАТЕЛЕН знак вопроса '?'.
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
        return output["choices"][0]["text"].strip()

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

    def __init__(self, responses: Optional[Dict[str, str]] = None):
        self.responses = responses or {}
        self._loaded = False
        self.generate_calls = 0

    def load(self, model_path: Optional[str] = None, n_ctx: int = 4096, n_gpu_layers: int = -1) -> bool:
        self._loaded = True
        return True

    def generate(self, prompt: str, max_tokens: int = 2048, temperature: float = 0.1) -> str:
        self.generate_calls += 1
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
    - Аппаратный VRAM Guard (D-01)
    - Байпас одиночных слов (0 ms latency) (D-04)
    - Защиту от диалоговых галлюцинаций через Semantic Overlap Guard (D-03)
    - Синхронный прогрев при инициализации (D-04)
    - Детерминированную нормализацию IT-терминов до и после LLM (D-07/D-09)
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
        min_overlap_ratio: float = 0.40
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
        
        self._ready_event = threading.Event()
        self._infer_lock = threading.Lock()

    @property
    def is_ready(self) -> bool:
        """Потокобезопасная проверка готовности сервиса к работе (D-02)."""
        return self._ready_event.is_set() and self.backend.is_loaded

    def initialize(self) -> bool:
        """Последовательная загрузка и обязательный предпрогрев (D-02, D-04)."""
        logger.info("Запуск последовательной инициализации SmartPostProcessor...")
        success = self.backend.load(self.model_path, n_ctx=self.n_ctx)
        if success:
            self.warmup()
            self._ready_event.set()
            logger.info("SmartPostProcessor успешно инициализирован и прогрет.")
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
        try:
            import torch
            if torch.cuda.is_available():
                free_bytes, total_bytes = torch.cuda.mem_get_info()
                free_mb = free_bytes / (1024 * 1024)
                if free_mb < MIN_FREE_VRAM_MB:
                    logger.warning(f"[VRAM-GUARD] Недостаточно VRAM: доступно {free_mb:.1f} MB (требуется {MIN_FREE_VRAM_MB} MB). Fallback.")
                    return False
        except Exception:
            pass  # Если torch недоступен, не блокируем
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
        """
        if not self.enabled or not self.is_ready or not raw_text or not raw_text.strip():
            return raw_text

        text_clean = raw_text.strip()

        # 1. Быстрый байпас одиночных слов (D-04): 0 ms latency
        words = text_clean.split()
        if len(words) == 1 and not text_clean.endswith("?"):
            return clean_speech_stutters(apply_project_terms(raw_text))

        # 2. Неблокирующий захват замка инференса (D-05)
        if not self._infer_lock.acquire(blocking=False):
            logger.warning("[POST-PROC-BUSY] Инференс занят предыдущей задачей. Мгновенный откат к сырому тексту.")
            return clean_speech_stutters(apply_project_terms(raw_text))

        try:
            # 3. Аппаратная проверка VRAM Guard (D-01)
            if not self._check_vram_guard():
                return clean_speech_stutters(apply_project_terms(raw_text))

            prompt = self._build_prompt(text_clean)
            
            # 4. Вызов генерации
            candidate = self.backend.generate(prompt, max_tokens=self.max_tokens, temperature=self.temperature)
            candidate = candidate.strip().strip('"').strip("'")

            # 5. Санитарная валидация: защита от пустых строк и циклического раздувания
            if not candidate or len(candidate) > len(text_clean) * 3:
                logger.warning(f"[POST-PROC-REJECT] Раздувание вывода: '{candidate}'. Возврат оригинала.")
                return clean_speech_stutters(apply_project_terms(raw_text))

            # 6. Алгоритмический Semantic Overlap Guard (D-03)
            overlap = self._calculate_overlap(text_clean, candidate)
            if overlap < self.min_overlap_ratio:
                logger.warning(
                    f"[POST-PROC-CHATBOT-TRAP] Обнаружена галлюцинация чат-бота (Overlap {overlap:.2f} < {self.min_overlap_ratio}). "
                    f"Кандидат: '{candidate}'. Возврат оригинала."
                )
                return clean_speech_stutters(apply_project_terms(raw_text))

            # 7. Финальная детерминированная постобработка: очистка заиканий, терминов и знака вопроса
            candidate = clean_speech_stutters(candidate)
            candidate = apply_project_terms(candidate)

            # Эвристика вопросительной интонации (если вопрос в конце потерян)
            question_triggers = [" или ты просто ", " или нет", " или это ", " ты вообще ", " вы вообще "]
            candidate_lower = candidate.lower()
            if any(trig in candidate_lower for trig in question_triggers) and not candidate.endswith("?"):
                candidate = candidate.rstrip(".") + "?"

            return candidate

        except Exception as e:
            logger.error(f"Сбой SmartPostProcessor: {e}. Безопасный возврат сырого текста.")
            return clean_speech_stutters(apply_project_terms(raw_text))
        finally:
            self._infer_lock.release()

    def toggle(self) -> bool:
        """Переключение активности модуля."""
        self.enabled = not self.enabled
        return self.enabled


def create_post_processor(config: Optional[dict] = None) -> SmartPostProcessor:
    """Фабричная функция создания SmartPostProcessor из словаря конфигурации."""
    cfg = config or {}
    sp_cfg = cfg.get("smart_post_processing", {})
    backend_name = sp_cfg.get("backend", "llama_cpp")
    model_path = sp_cfg.get("model_path", None)
    enabled = sp_cfg.get("enabled", True)
    timeout_sec = sp_cfg.get("timeout_sec", 2.5)
    temperature = sp_cfg.get("temperature", 0.1)
    n_ctx = sp_cfg.get("n_ctx", 4096)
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
        min_overlap_ratio=min_overlap
    )
