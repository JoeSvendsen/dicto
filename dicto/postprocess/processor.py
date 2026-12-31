"""Оркестратор постобработки SmartPostProcessor (rules_only | slm | cloud, CPU/GPU, VRAM Guard)."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Any, Optional, Set

from dicto.hardware import get_free_vram_mb as _hw_get_free_vram_mb
from dicto.hardware import resolve_slm_gpu_layers
from dicto.postprocess.cloud import (
    DEFAULT_CLOUD_ACTION_TIMEOUT_SEC,
    DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC,
    BaseCloudBackend,
    create_cloud_backend,
    get_provider_spec,
)
from dicto.postprocess.llm import (
    DEFAULT_MODEL_DIR,
    MODEL_REGISTRY,
    BaseLLMBackend,
    LlamaCppBackend,
)
from dicto.postprocess.prompts import (
    DEFAULT_SYSTEM_PROMPT,
    LOOKUP_SYSTEM_PROMPT,
    TRANSFORMATION_SYSTEM_PROMPT,
    build_system_prompt,
    calculate_lookup_max_tokens,
    sanitize_dictation_response,
    sanitize_lookup_response,
    sanitize_transformation_response,
)
from dicto.postprocess.rules import (
    apply_project_terms,
    apply_question_guard,
    clean_speech_stutters,
    compile_project_terms,
)

logger = logging.getLogger("dicto.postprocess")

MIN_FREE_VRAM_MB = 350.0
MIN_VRAM_PREFLIGHT_MB = 1400.0


def resolve_model_path(path: Optional[str]) -> Optional[str]:
    if not path:
        return path
    if os.path.isabs(path):
        return path
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.abspath(os.path.join(base_dir, path))


def get_free_vram_mb() -> Optional[float]:
    """Возвращает свободную физическую VRAM в МБ или None, если GPU недоступна."""
    return _hw_get_free_vram_mb()


class SmartPostProcessor:
    """Потокобезопасный оркестратор постобработки (rules_only или SLM)."""

    def __init__(
        self,
        backend: Optional[BaseLLMBackend],
        model_path: Optional[str] = None,
        enabled: bool = True,
        timeout_sec: float = 2.5,
        n_ctx: int = 4096,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        system_prompt: Optional[str] = None,
        min_overlap_ratio: float = 0.40,
        config: Optional[dict] = None,
        mode: str = "slm",
    ):
        self.backend = backend
        self.model_path = model_path
        self.mode = mode if mode in ("rules_only", "slm", "cloud") else "slm"
        self.enabled = enabled if self.mode in ("slm", "cloud") else False
        self.timeout_sec = timeout_sec
        self.n_ctx = n_ctx
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.config = config or {}
        cloud_cfg = self.config.get("cloud") if isinstance(self.config.get("cloud"), dict) else {}
        self.cloud_timeout_sec = float(cloud_cfg.get("timeout_sec", DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC))
        self.cloud_action_timeout_sec = float(cloud_cfg.get("action_timeout_sec", DEFAULT_CLOUD_ACTION_TIMEOUT_SEC))
        self.active_provider: Optional[str] = (
            str(cloud_cfg.get("provider", "")).strip().lower() if self.mode == "cloud" else None
        )
        cfg_prompt = self.config.get("system_prompt")
        self._base_system_prompt = system_prompt or (cfg_prompt if cfg_prompt else DEFAULT_SYSTEM_PROMPT)
        vocab = self.config.get("vocabulary")
        if isinstance(vocab, str):
            vocab = [part.strip() for part in vocab.split(",") if part.strip()]
        deduped_vocab: list[str] = []
        seen_vocab: set[str] = set()
        if isinstance(vocab, (list, tuple)):
            for item in vocab:
                term = str(item or "").strip()
                if term and term.lower() not in seen_vocab:
                    seen_vocab.add(term.lower())
                    deduped_vocab.append(term)
        self.vocabulary: list[str] = deduped_vocab
        self.system_prompt = build_system_prompt(self._base_system_prompt, self.vocabulary)
        self.min_overlap_ratio = min_overlap_ratio
        self.device = str(self.config.get("device", "auto"))
        self.n_threads = self.config.get("n_threads", None)
        self._compiled_terms = compile_project_terms(self.config.get("project_terms"))

        self.active_model = self.config.get("model", "qwen2.5-1.5b")
        if self.mode == "cloud" and isinstance(self.backend, BaseCloudBackend):
            self.active_model = self.backend.model
            self.active_provider = self.backend.provider_id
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
        return bool(self._ready_event.is_set() and self.backend is not None and self.backend.is_loaded)

    def _apply_det_rules(self, text: str) -> str:
        res = clean_speech_stutters(text)
        res = apply_project_terms(res, self._compiled_terms if self._compiled_terms else None)
        return apply_question_guard(res)

    def _load_backend_for_model(self, model_key: str, model_path: Optional[str], n_ctx: int, n_gpu_layers: int) -> bool:
        if self.backend is None:
            return False
        meta = MODEL_REGISTRY.get(model_key, {})
        try:
            return self.backend.load(
                model_path,
                n_ctx=n_ctx,
                n_gpu_layers=n_gpu_layers,
                repo_id=meta.get("repo_id"),
                filename=meta.get("filename"),
                n_threads=self.n_threads,
            )
        except TypeError:
            # Совместимость со сторонними простыми mock-бэкендами без **kwargs
            return self.backend.load(model_path, n_ctx=n_ctx)

    @property
    def is_cloud_active(self) -> bool:
        return bool(self.mode == "cloud" and getattr(self.backend, "is_cloud", False))

    def get_status_info(self) -> dict[str, Any]:
        """Возвращает текущее состояние активного ИИ-движка для UI."""
        if self.mode == "cloud":
            pid = self.active_provider or str(self.config.get("cloud", {}).get("provider", "deepseek"))
            spec = get_provider_spec(pid)
            return {
                "mode": "cloud",
                "enabled": bool(self.enabled),
                "ready": bool(self.is_ready),
                "model": str(self.active_model or spec.default_model),
                "provider": pid,
                "provider_name": spec.name,
                "is_cloud": True,
            }
        if self.mode == "slm" and self.enabled:
            return {
                "mode": "slm",
                "enabled": True,
                "ready": bool(self.is_ready),
                "model": str(self.active_model or "qwen2.5-1.5b"),
                "provider": "local",
                "provider_name": "Local",
                "is_cloud": False,
            }
        return {
            "mode": "rules_only",
            "enabled": False,
            "ready": False,
            "model": "rules_only",
            "provider": None,
            "provider_name": "",
            "is_cloud": False,
        }

    def initialize(self) -> bool:
        if self.mode == "rules_only" or self.backend is None:
            logger.info("SmartPostProcessor работает в режиме rules_only (SLM отключена).")
            self._ready_event.clear()
            return False

        if self.mode == "cloud" or getattr(self.backend, "is_cloud", False):
            logger.info("Инициализация облачного SmartPostProcessor (%s / %s)...", self.active_provider, self.active_model)
            try:
                ok = bool(self.backend.load())
            except Exception as exc:
                logger.error("Ошибка инициализации облачного бэкенда: %s", exc)
                ok = False
            if ok:
                self._ready_event.set()
                logger.info("Облачный SmartPostProcessor готов (%s / %s).", self.active_provider, self.active_model)
                return True
            self._ready_event.clear()
            return False

        logger.info("Запуск последовательной инициализации SmartPostProcessor...")
        target_model = self.config.get("model", "qwen2.5-1.5b")
        model_path = resolve_model_path(self.model_path or self.config.get("model_path", "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"))
        fallback_path = resolve_model_path(self.config.get("fallback_model_path", "models/qwen2.5-0.5b-instruct-q4_k_m.gguf"))

        active_model = target_model
        active_path = model_path

        n_gpu_layers = resolve_slm_gpu_layers(self.device)
        free_vram = get_free_vram_mb()

        # VRAM Pre-Flight Check: на CUDA учитываем свободную VRAM; None (CPU-only) НЕ трактуем как бесконечность!
        if n_gpu_layers != 0 and target_model == "qwen2.5-1.5b" and free_vram is not None and free_vram < MIN_VRAM_PREFLIGHT_MB:
            logger.warning(
                "[VRAM-PREFLIGHT-FALLBACK] Свободно лишь %.1f МБ VRAM (< %.1f МБ). Переключение на qwen2.5-0.5b.",
                free_vram,
                MIN_VRAM_PREFLIGHT_MB,
            )
            active_model = "qwen2.5-0.5b"
            active_path = fallback_path

        if isinstance(self.backend, LlamaCppBackend) and active_path and not os.path.exists(active_path):
            if active_model != "qwen2.5-0.5b" and fallback_path and os.path.exists(fallback_path):
                logger.warning("[FALLBACK] Модель %s не найдена. Откат на qwen2.5-0.5b.", active_model)
                active_model = "qwen2.5-0.5b"
                active_path = fallback_path

        effective_n_ctx = MODEL_REGISTRY.get(active_model, {}).get("n_ctx", self.n_ctx)
        self.active_model = active_model
        self.active_path = active_path
        self.effective_n_ctx = effective_n_ctx

        success = False
        try:
            success = self._load_backend_for_model(active_model, active_path, effective_n_ctx, n_gpu_layers)
        except Exception as exc:
            logger.error("[LLAMA-INIT-ERROR] Сбой инициализации %s: %s. Откат на qwen2.5-0.5b.", active_model, exc)
            if active_model != "qwen2.5-0.5b" and fallback_path:
                active_model = "qwen2.5-0.5b"
                active_path = fallback_path
                effective_n_ctx = MODEL_REGISTRY["qwen2.5-0.5b"]["n_ctx"]
                self.active_model = active_model
                self.active_path = active_path
                self.effective_n_ctx = effective_n_ctx
                try:
                    success = self._load_backend_for_model(active_model, active_path, effective_n_ctx, n_gpu_layers)
                except Exception as exc2:
                    logger.error("[LLAMA-FALLBACK-ERROR] Откат на 0.5b не удался: %s", exc2)
                    success = False

        if success:
            self.warmup()
            self._ready_event.set()
            logger.info("SmartPostProcessor инициализирован (%s, n_ctx=%d, n_gpu_layers=%d).", active_model, effective_n_ctx, n_gpu_layers)
            return True

        logger.error("Не удалось загрузить бэкенд SmartPostProcessor.")
        self._ready_event.clear()
        return False

    def unload(self) -> None:
        self._ready_event.clear()
        if self.backend is not None:
            try:
                self.backend.unload()
            except Exception as exc:
                logger.warning("Ошибка выгрузки бэкенда SLM: %s", exc)

    def warmup(self) -> None:
        if self.backend is None or not self.backend.is_loaded:
            return
        t0 = time.time()
        try:
            dummy_prompt = self._build_prompt("Тест.")
            _ = self.backend.generate(dummy_prompt, max_tokens=1, temperature=self.temperature)
            logger.info("Warmup завершен за %.2fs.", time.time() - t0)
        except Exception as e:
            logger.warning("Ошибка во время warmup: %s", e)

    def _check_vram_guard(self) -> bool:
        if resolve_slm_gpu_layers(self.device) == 0:
            return True
        free_mb = get_free_vram_mb()
        if free_mb is None:
            return True
        if free_mb < MIN_FREE_VRAM_MB:
            logger.warning("[VRAM-GUARD] Недостаточно VRAM: доступно %.1f MB (< %.1f MB).", free_mb, MIN_FREE_VRAM_MB)
            return False
        return True

    def _calculate_overlap(self, input_text: str, output_text: str) -> float:
        def tokenize(s: str) -> Set[str]:
            words = re.findall(r"[a-zA-Zа-яА-Я0-9]+", s.lower())
            return {w[:5] for w in words if len(w) > 2}

        in_tokens = tokenize(input_text)
        out_tokens = tokenize(output_text)
        if not in_tokens or not out_tokens:
            return 1.0
        intersection = in_tokens.intersection(out_tokens)
        return max(len(intersection) / len(in_tokens), len(intersection) / len(out_tokens))

    def calculate_max_tokens(self, word_count: int) -> int:
        return min(self.max_tokens, max(64, int(word_count * 3.5) + 40))

    def add_vocabulary_term(self, term: str) -> bool:
        """Мгновенно добавляет термин в словарь и пересобирает системный промпт без перезапуска."""
        clean = str(term or "").strip()
        if not clean:
            return False
        if any(existing.lower() == clean.lower() for existing in self.vocabulary):
            return False
        self.vocabulary.append(clean)
        self.system_prompt = build_system_prompt(self._base_system_prompt, self.vocabulary)
        return True

    def _build_dictation_user_prompt(self, raw_text: str, recent_context: Optional[list[str]] = None) -> str:
        ctx_block = ""
        if recent_context:
            lines = "\n".join(f"- {p}" for p in recent_context if p and p.strip())
            if lines:
                ctx_block = (
                    "Recent context (ONLY for topic and terminology, DO NOT repeat in output):\n"
                    f"{lines}\n\n"
                )
        return f'{ctx_block}Input: "{raw_text}"\nOutput:'

    def _build_prompt(self, raw_text: str, recent_context: Optional[list[str]] = None) -> str:
        user_body = self._build_dictation_user_prompt(raw_text, recent_context=recent_context)
        return (
            f"<|im_start|>system\n{self.system_prompt}<|im_end|>\n"
            f"<|im_start|>user\n"
            f"{user_body}<|im_end|>\n"
            f"<|im_start|>assistant\n"
        )

    def _generate_with_backend(
        self,
        *,
        chatml_prompt: str,
        user_prompt: str,
        system_prompt: str,
        max_tokens: int,
        temperature: float,
        cloud_timeout_sec: float,
    ) -> str:
        if self.backend is None:
            raise RuntimeError("Бэкенд постобработки не инициализирован.")
        if getattr(self.backend, "is_cloud", False):
            return self.backend.generate(
                user_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                system_prompt=system_prompt,
                timeout_sec=cloud_timeout_sec,
            )
        return self.backend.generate(chatml_prompt, max_tokens=max_tokens, temperature=temperature)

    def process(
        self,
        raw_text: str,
        audio_duration: float = 0.0,
        recent_context: Optional[list[str]] = None,
    ) -> str:
        if not raw_text or not raw_text.strip():
            return apply_question_guard(raw_text)

        if self.mode == "rules_only" or not self.enabled or not self.is_ready:
            return self._apply_det_rules(raw_text)

        text_clean = raw_text.strip()
        if self._compiled_terms:
            text_clean = apply_project_terms(text_clean, self._compiled_terms)
        words = text_clean.split()
        if len(words) == 1 and not text_clean.endswith("?"):
            return self._apply_det_rules(raw_text)

        if not self._infer_lock.acquire(blocking=False):
            logger.warning("[POST-PROC-BUSY] Инференс занят. Откат к правилам.")
            return self._apply_det_rules(raw_text)

        try:
            if not self.is_cloud_active and not self._check_vram_guard():
                return self._apply_det_rules(raw_text)

            user_prompt = self._build_dictation_user_prompt(text_clean, recent_context=recent_context)
            prompt = self._build_prompt(text_clean, recent_context=recent_context)
            effective_max_tokens = self.calculate_max_tokens(len(words))
            candidate = self._generate_with_backend(
                chatml_prompt=prompt,
                user_prompt=user_prompt,
                system_prompt=self.system_prompt,
                max_tokens=effective_max_tokens,
                temperature=self.temperature,
                cloud_timeout_sec=self.cloud_timeout_sec,
            )
            candidate = sanitize_dictation_response(candidate)

            if getattr(self.backend, "last_finish_reason", None) == "length":
                logger.warning("[POST-PROC-TRUNCATED] SLM output truncated. Fallback.")
                return self._apply_det_rules(raw_text)

            if not candidate or len(candidate) > len(text_clean) * 3:
                logger.warning("[POST-PROC-REJECT] Некорректная длина вывода. Возврат оригинала.")
                return self._apply_det_rules(raw_text)

            overlap = self._calculate_overlap(text_clean, candidate)
            if overlap < self.min_overlap_ratio:
                logger.warning("[POST-PROC-CHATBOT-TRAP] Overlap %.2f < %.2f.", overlap, self.min_overlap_ratio)
                return self._apply_det_rules(raw_text)

            return self._apply_det_rules(candidate)
        except Exception as e:
            logger.error("Сбой SmartPostProcessor: %s. Безопасный возврат правил.", e)
            return self._apply_det_rules(raw_text)
        finally:
            self._infer_lock.release()

    def calculate_transform_max_tokens(self, selected_text: str, instruction: str) -> int:
        sel_words = len(selected_text.split())
        inst_words = len(instruction.split())
        return min(self.voice_edit_max_tokens, max(128, int(sel_words * 1.5) + int(inst_words * 2.0) + 128))

    def transform(self, selected_text: str, instruction: str, timeout_sec: Optional[float] = None) -> str:
        if not selected_text or not selected_text.strip():
            return selected_text
        if not instruction or not instruction.strip():
            return selected_text
        if not self.is_slm_available():
            return selected_text

        if len(selected_text) > self.max_selected_chars:
            logger.warning("[VOICE-EDIT-VRAM] Длина выделения (%d) превышает %d. Усечение.", len(selected_text), self.max_selected_chars)
            selected_text = selected_text[: self.max_selected_chars]

        if not self._infer_lock.acquire(blocking=False):
            logger.warning("[VOICE-EDIT-BUSY] Замок инференса занят.")
            return selected_text

        try:
            max_tok = self.calculate_transform_max_tokens(selected_text, instruction)
            user_content = f"<source_text>\n{selected_text}\n</source_text>\n\n<instruction>\n{instruction}\n</instruction>"
            prompt = (
                f"<|im_start|>system\n{TRANSFORMATION_SYSTEM_PROMPT}<|im_end|>\n"
                f"<|im_start|>user\n{user_content}<|im_end|>\n"
                f"<|im_start|>assistant\n"
            )
            raw_result = self._generate_with_backend(
                chatml_prompt=prompt,
                user_prompt=user_content,
                system_prompt=TRANSFORMATION_SYSTEM_PROMPT,
                max_tokens=max_tok,
                temperature=0.1,
                cloud_timeout_sec=self.cloud_action_timeout_sec,
            )
            return sanitize_transformation_response(raw_result, selected_text)
        except Exception as e:
            logger.error("[VOICE-EDIT-ERROR] Ошибка трансформации SLM: %s.", e)
            return selected_text
        finally:
            self._infer_lock.release()

    def is_slm_available(self) -> bool:
        return bool(
            self.mode in ("slm", "cloud")
            and self.enabled
            and self.is_ready
            and self.backend is not None
            and self.backend.is_loaded
        )

    def reconfigure(self, app_config: dict[str, Any]) -> tuple[bool, str]:
        """Безопасная смена режима/модели на лету (Two-Phase Commit + Drain старого бэкенда)."""
        pp_cfg = dict(app_config.get("post_processor", {})) if isinstance(app_config.get("post_processor"), dict) else {}
        new_mode = str(pp_cfg.get("mode", "rules_only")).strip().lower()
        if new_mode not in ("rules_only", "slm", "cloud"):
            new_mode = "rules_only"

        new_backend: Optional[BaseLLMBackend] = None
        new_model = str(pp_cfg.get("model", "qwen2.5-1.5b"))
        new_provider: Optional[str] = None
        new_enabled = False
        new_path = self.active_path
        new_ctx = self.effective_n_ctx

        cloud_cfg = pp_cfg.get("cloud") if isinstance(pp_cfg.get("cloud"), dict) else {}
        new_cloud_timeout = float(cloud_cfg.get("timeout_sec", DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC))
        new_cloud_action_timeout = float(cloud_cfg.get("action_timeout_sec", DEFAULT_CLOUD_ACTION_TIMEOUT_SEC))

        if new_mode == "cloud":
            pid = str(cloud_cfg.get("provider", "deepseek")).strip().lower()
            providers_map = cloud_cfg.get("providers") if isinstance(cloud_cfg.get("providers"), dict) else {}
            pcfg = providers_map.get(pid) if isinstance(providers_map.get(pid), dict) else {}
            candidate = create_cloud_backend(
                pid,
                api_key=str(pcfg.get("api_key", "")),
                model=str(pcfg.get("model", "")),
                base_url=str(pcfg.get("base_url", "")),
                timeout_sec=new_cloud_timeout,
            )
            if not candidate.load():
                return False, f"Не удалось активировать облачный провайдер {candidate.provider_name}: проверьте ключ, адрес и модель."
            new_backend = candidate
            new_model = candidate.model
            new_provider = candidate.provider_id
            new_enabled = True
        elif new_mode == "slm":
            candidate_local = LlamaCppBackend()
            target_path = resolve_model_path(pp_cfg.get("model_path", "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"))
            n_gpu_layers = resolve_slm_gpu_layers(str(pp_cfg.get("device", self.device)))
            meta = MODEL_REGISTRY.get(new_model, {})
            eff_ctx = int(meta.get("n_ctx", self.n_ctx))
            try:
                ok = candidate_local.load(
                    target_path,
                    n_ctx=eff_ctx,
                    n_gpu_layers=n_gpu_layers,
                    repo_id=meta.get("repo_id"),
                    filename=meta.get("filename"),
                    n_threads=pp_cfg.get("n_threads", self.n_threads),
                )
            except Exception as exc:
                logger.error("Ошибка загрузки локальной модели %s: %s", new_model, exc)
                ok = False
            if not ok:
                return False, f"Не удалось загрузить локальную модель {new_model}."
            new_backend = candidate_local
            new_path = target_path
            new_ctx = eff_ctx
            new_enabled = True
        else:
            new_mode = "rules_only"
            new_backend = None
            new_enabled = False

        # Фаза 2: дожидаемся завершения текущего инференса и атомарно переключаем ссылку
        old_backend: Optional[BaseLLMBackend] = None
        with self._infer_lock:
            old_backend = self.backend
            self.backend = new_backend
            self.mode = new_mode
            self.enabled = new_enabled
            self.active_model = new_model
            self.active_provider = new_provider
            self.active_path = new_path
            self.effective_n_ctx = new_ctx
            self.cloud_timeout_sec = new_cloud_timeout
            self.cloud_action_timeout_sec = new_cloud_action_timeout
            self.config = pp_cfg
            if new_enabled and new_backend is not None and new_backend.is_loaded:
                self._ready_event.set()
            else:
                self._ready_event.clear()

        if old_backend is not None and old_backend is not new_backend:
            try:
                old_backend.unload()
            except Exception as exc:
                logger.warning("Ошибка выгрузки предыдущего бэкенда LLM: %s", exc)

        if new_mode == "cloud":
            spec = get_provider_spec(new_provider or "custom")
            return True, f"Активна облачная модель: {spec.name} ({new_model})"
        if new_mode == "slm":
            return True, f"Активна локальная модель: {new_model}"
        return True, "ИИ-постобработка отключена (только правила)"

    def lookup(
        self,
        selected_text: str,
        instruction: str = "",
        default_action: str = "Переведи на русский язык",
        lock_timeout: float = 5.0,
    ) -> str:
        if not selected_text or not selected_text.strip():
            return "Текст не выделен."
        if not self.is_slm_available():
            logger.warning("[AI-LOOKUP-UNAVAILABLE] SLM модель не готова или отключена.")
            return "Ассистент недоступен (модель не загружена)."

        clean_instruction = instruction.strip() if instruction and instruction.strip() else default_action
        if len(selected_text) > self.max_selected_chars:
            selected_text = selected_text[: self.max_selected_chars]

        if not self._infer_lock.acquire(blocking=True, timeout=lock_timeout):
            return "Ошибка: модель занята другой задачей (таймаут ожидания)."

        try:
            max_tok = calculate_lookup_max_tokens(selected_text, clean_instruction, self.lookup_max_tokens)
            user_content = f"<context>\n{selected_text}\n</context>\n\n<instruction>\n{clean_instruction}\n</instruction>"
            prompt = (
                f"<|im_start|>system\n{LOOKUP_SYSTEM_PROMPT}<|im_end|>\n"
                f"<|im_start|>user\n{user_content}<|im_end|>\n"
                f"<|im_start|>assistant\n"
            )
            raw_result = self._generate_with_backend(
                chatml_prompt=prompt,
                user_prompt=user_content,
                system_prompt=LOOKUP_SYSTEM_PROMPT,
                max_tokens=max_tok,
                temperature=0.1,
                cloud_timeout_sec=self.cloud_action_timeout_sec,
            )
            return sanitize_lookup_response(raw_result)
        except Exception as e:
            logger.error("[AI-LOOKUP-ERROR] Ошибка инференса SLM: %s", e)
            return f"Ошибка при анализе текста: {e}"
        finally:
            self._infer_lock.release()

    def toggle(self) -> bool:
        self.enabled = not self.enabled
        return self.enabled


def create_post_processor(config: Optional[dict] = None) -> SmartPostProcessor:
    """Фабричная функция создания SmartPostProcessor из новой или legacy-конфигурации."""
    cfg = config or {}
    if isinstance(cfg.get("post_processor"), dict):
        sp_cfg = dict(cfg["post_processor"])
    else:
        sp_cfg = dict(cfg.get("smart_post_processing", {}))

    if "voice_edit" in cfg and "voice_edit" not in sp_cfg:
        sp_cfg["voice_edit"] = cfg["voice_edit"]
    if "ai_lookup" in cfg and "ai_lookup" not in sp_cfg:
        sp_cfg["ai_lookup"] = cfg["ai_lookup"]
    if isinstance(cfg.get("text_rules"), dict) and "project_terms" in cfg["text_rules"]:
        sp_cfg.setdefault("project_terms", cfg["text_rules"]["project_terms"])

    # Собираем общий словарь терминов из text_rules.vocabulary, whisper.initial_prompt и project_terms
    vocab_terms: list[str] = []
    if isinstance(cfg.get("text_rules"), dict):
        raw_vocab = cfg["text_rules"].get("vocabulary")
        if isinstance(raw_vocab, list):
            vocab_terms.extend(str(x).strip() for x in raw_vocab if str(x).strip())
        elif isinstance(raw_vocab, str):
            vocab_terms.extend(p.strip() for p in raw_vocab.split(",") if p.strip())
    if isinstance(cfg.get("whisper"), dict):
        init_prompt = str(cfg["whisper"].get("initial_prompt") or "").strip()
        if init_prompt:
            vocab_terms.extend(p.strip() for p in init_prompt.split(",") if p.strip())
    if isinstance(sp_cfg.get("project_terms"), list):
        for item in sp_cfg["project_terms"]:
            if isinstance(item, (list, tuple)) and len(item) == 2 and str(item[1]).strip():
                vocab_terms.append(str(item[1]).strip())
            elif isinstance(item, dict) and str(item.get("replacement", "")).strip():
                vocab_terms.append(str(item["replacement"]).strip())
    if vocab_terms:
        sp_cfg.setdefault("vocabulary", vocab_terms)

    enabled = bool(sp_cfg.get("enabled", False))
    mode = str(sp_cfg.get("mode", "slm" if enabled else "rules_only")).strip().lower()
    backend: Optional[BaseLLMBackend] = None
    if mode == "cloud":
        enabled = True
        cloud_cfg = sp_cfg.get("cloud") if isinstance(sp_cfg.get("cloud"), dict) else {}
        pid = str(cloud_cfg.get("provider", "deepseek")).strip().lower()
        providers_map = cloud_cfg.get("providers") if isinstance(cloud_cfg.get("providers"), dict) else {}
        pcfg = providers_map.get(pid) if isinstance(providers_map.get(pid), dict) else {}
        backend = create_cloud_backend(
            pid,
            api_key=str(pcfg.get("api_key", "")),
            model=str(pcfg.get("model", "")),
            base_url=str(pcfg.get("base_url", "")),
            timeout_sec=float(cloud_cfg.get("timeout_sec", DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC)),
        )
    elif mode == "slm":
        backend = LlamaCppBackend()

    return SmartPostProcessor(
        backend=backend,
        model_path=sp_cfg.get("model_path"),
        enabled=enabled,
        timeout_sec=float(sp_cfg.get("timeout_sec", 2.5)),
        n_ctx=int(sp_cfg.get("n_ctx", 2048)),
        temperature=float(sp_cfg.get("temperature", 0.0)),
        max_tokens=int(sp_cfg.get("max_tokens", 2048)),
        min_overlap_ratio=float(sp_cfg.get("min_overlap_ratio", 0.40)),
        config=sp_cfg,
        mode=mode,
    )
