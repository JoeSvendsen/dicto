"""Абстрактный бэкенд LLM и реализация LlamaCppBackend (фикс 0.5b fallback и n_threads)."""

from __future__ import annotations

import gc
import logging
import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("dicto.postprocess.llm")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_REPO_ID = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
DEFAULT_FILENAME = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
DEFAULT_MODEL_DIR = str(PROJECT_ROOT / "models")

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


def resolve_default_n_threads(n_threads: Optional[int] = None) -> int:
    """Вычисляет число потоков без скрытого потолка min(4, ...)."""
    if isinstance(n_threads, int) and not isinstance(n_threads, bool) and n_threads > 0:
        return n_threads
    return max(1, (os.cpu_count() or 2) // 2)


class BaseLLMBackend(ABC):
    """Абстрактный бэкенд инференса языковой модели."""

    @abstractmethod
    def load(
        self,
        model_path: Optional[str] = None,
        n_ctx: int = 4096,
        n_gpu_layers: int = 0,
        **kwargs: Any,
    ) -> bool:
        pass

    @abstractmethod
    def generate(
        self,
        prompt: str,
        max_tokens: int = 2048,
        temperature: float = 0.1,
        system_prompt: Optional[str] = None,
        timeout_sec: Optional[float] = None,
    ) -> str:
        pass

    @abstractmethod
    def unload(self) -> None:
        pass

    @property
    @abstractmethod
    def is_loaded(self) -> bool:
        pass


class LlamaCppBackend(BaseLLMBackend):
    """Бэкенд на базе llama-cpp-python (GGUF) с поддержкой CPU и CUDA."""

    def __init__(self, repo_id: str = DEFAULT_REPO_ID, filename: str = DEFAULT_FILENAME):
        self.repo_id = repo_id
        self.filename = filename
        self._llm = None
        self._loaded = False
        self.last_finish_reason: Optional[str] = None

    def load(
        self,
        model_path: Optional[str] = None,
        n_ctx: int = 4096,
        n_gpu_layers: int = 0,
        repo_id: Optional[str] = None,
        filename: Optional[str] = None,
        n_threads: Optional[int] = None,
        **kwargs: Any,
    ) -> bool:
        try:
            import llama_cpp
        except ImportError:
            logger.error("Библиотека llama-cpp-python не установлена. Запустите установку с профилем slm/full.")
            return False

        target_repo = repo_id or self.repo_id
        target_filename = filename or self.filename
        if not model_path or not os.path.exists(model_path):
            os.makedirs(DEFAULT_MODEL_DIR, exist_ok=True)
            target_path = os.path.join(DEFAULT_MODEL_DIR, target_filename)
            if not os.path.exists(target_path):
                logger.info("Загрузка чекпоинта %s с Hugging Face Hub (%s)...", target_filename, target_repo)
                try:
                    from huggingface_hub import hf_hub_download

                    model_path = hf_hub_download(
                        repo_id=target_repo,
                        filename=target_filename,
                        local_dir=DEFAULT_MODEL_DIR,
                    )
                except Exception as e:
                    logger.error("Не удалось загрузить веса с HF Hub: %s", e)
                    return False
            else:
                model_path = target_path

        effective_threads = resolve_default_n_threads(n_threads)
        try:
            logger.info(
                "Инициализация LlamaCppBackend: %s (n_ctx=%d, n_gpu_layers=%d, n_threads=%d)",
                model_path,
                n_ctx,
                n_gpu_layers,
                effective_threads,
            )
            self._llm = llama_cpp.Llama(
                model_path=model_path,
                n_ctx=n_ctx,
                n_gpu_layers=n_gpu_layers,
                n_threads=effective_threads,
                verbose=False,
            )
            self._loaded = True
            return True
        except Exception as e:
            logger.error("Сбой при загрузке модели в llama-cpp: %s", e)
            self._loaded = False
            return False

    def generate(
        self,
        prompt: str,
        max_tokens: int = 2048,
        temperature: float = 0.0,
        top_k: int = 20,
        top_p: float = 0.9,
        repeat_penalty: float = 1.02,
        system_prompt: Optional[str] = None,
        timeout_sec: Optional[float] = None,
    ) -> str:
        if not self._loaded or self._llm is None:
            raise RuntimeError("Бэкенд не инициализирован.")

        output = self._llm(
            prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            top_k=top_k,
            top_p=top_p,
            repeat_penalty=repeat_penalty,
            stop=["Input:", "Исходная речь:", "<|im_end|>", "###", "<|endoftext|>"],
            echo=False,
        )
        choice = output["choices"][0]
        self.last_finish_reason = choice.get("finish_reason")
        return choice["text"].strip()

    def unload(self) -> None:
        if self._llm is not None:
            close_fn = getattr(self._llm, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass
            del self._llm
            self._llm = None
        self._loaded = False
        gc.collect()
        import sys

        torch_mod = sys.modules.get("torch")
        if torch_mod is not None:
            try:
                if torch_mod.cuda.is_available():
                    torch_mod.cuda.empty_cache()
                    if hasattr(torch_mod.cuda, "ipc_collect"):
                        torch_mod.cuda.ipc_collect()
            except Exception:
                pass

    @property
    def is_loaded(self) -> bool:
        return self._loaded
