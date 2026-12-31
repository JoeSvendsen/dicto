"""Облачные LLM-бэкенды Dicto (OpenAI-compatible, DeepSeek, GLM, Qwen, Kimi, MiniMax, Gemini, Claude, Custom)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import re
import socket
import ssl
import threading
import time
from typing import Any, Optional
import urllib.error
import urllib.request

from dicto.postprocess.llm import BaseLLMBackend

logger = logging.getLogger("dicto.postprocess.cloud")

DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC = 8.0
DEFAULT_CLOUD_ACTION_TIMEOUT_SEC = 20.0
DEFAULT_CIRCUIT_FAILURE_THRESHOLD = 2
DEFAULT_CIRCUIT_RECOVERY_SEC = 60.0

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)


class CloudBackendError(Exception):
    """Базовое исключение облачного LLM-бэкенда."""


class CloudAPIAuthError(CloudBackendError):
    """Ошибка авторизации (неверный или отсутствующий API-ключ)."""


class CloudAPIRateLimitError(CloudBackendError):
    """Превышен лимит запросов или квота провайдера (HTTP 429)."""


class CloudAPITimeoutError(CloudBackendError):
    """Таймаут сетевого запроса к облачному провайдеру."""


class CloudCircuitOpenError(CloudBackendError):
    """Предохранитель разомкнут после серии ошибок — запрос пропущен."""


@dataclass(frozen=True)
class CloudProviderSpec:
    """Описание облачного LLM-провайдера."""

    id: str
    name: str
    protocol: str  # "openai" | "gemini" | "anthropic"
    default_base_url: str
    default_model: str
    suggested_models: tuple[str, ...]
    requires_api_key: bool = True
    extra_headers: tuple[tuple[str, str], ...] = ()


CLOUD_PROVIDERS: dict[str, CloudProviderSpec] = {
    "deepseek": CloudProviderSpec(
        id="deepseek",
        name="DeepSeek",
        protocol="openai",
        default_base_url="https://api.deepseek.com/v1",
        default_model="deepseek-chat",
        suggested_models=("deepseek-chat", "deepseek-reasoner"),
    ),
    "glm": CloudProviderSpec(
        id="glm",
        name="GLM (Zhipu AI / Z.AI)",
        protocol="openai",
        default_base_url="https://open.bigmodel.cn/api/paas/v4",
        default_model="glm-4.5-flash",
        suggested_models=("glm-4.5-flash", "glm-4.5-air", "glm-4.5", "glm-4-flash"),
    ),
    "qwen": CloudProviderSpec(
        id="qwen",
        name="Qwen (Alibaba DashScope)",
        protocol="openai",
        default_base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        default_model="qwen-plus",
        suggested_models=("qwen-plus", "qwen-turbo", "qwen-max", "qwen3-32b"),
    ),
    "kimi": CloudProviderSpec(
        id="kimi",
        name="Kimi (Moonshot AI)",
        protocol="openai",
        default_base_url="https://api.moonshot.ai/v1",
        default_model="kimi-k2-0711-preview",
        suggested_models=("kimi-k2-0711-preview", "moonshot-v1-8k", "moonshot-v1-32k"),
    ),
    "minimax": CloudProviderSpec(
        id="minimax",
        name="MiniMax",
        protocol="openai",
        default_base_url="https://api.minimax.io/v1",
        default_model="MiniMax-M1",
        suggested_models=("MiniMax-M1", "MiniMax-Text-01"),
    ),
    "openrouter": CloudProviderSpec(
        id="openrouter",
        name="OpenRouter",
        protocol="openai",
        default_base_url="https://openrouter.ai/api/v1",
        default_model="deepseek/deepseek-chat-v3-0324",
        suggested_models=(
            "deepseek/deepseek-chat-v3-0324",
            "google/gemini-2.5-flash",
            "openai/gpt-4o-mini",
            "anthropic/claude-3.5-haiku",
            "z-ai/glm-4.5-air",
        ),
        extra_headers=(
            ("HTTP-Referer", "https://github.com/dicto-ai/dicto"),
            ("X-Title", "Dicto AI"),
        ),
    ),
    "groq": CloudProviderSpec(
        id="groq",
        name="Groq",
        protocol="openai",
        default_base_url="https://api.groq.com/openai/v1",
        default_model="llama-3.3-70b-versatile",
        suggested_models=("llama-3.3-70b-versatile", "llama-3.1-8b-instant", "qwen/qwen3-32b"),
    ),
    "openai": CloudProviderSpec(
        id="openai",
        name="OpenAI",
        protocol="openai",
        default_base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        suggested_models=("gpt-4o-mini", "gpt-4.1-mini", "gpt-4.1-nano", "gpt-4o"),
    ),
    "gemini": CloudProviderSpec(
        id="gemini",
        name="Google Gemini",
        protocol="gemini",
        default_base_url="https://generativelanguage.googleapis.com/v1beta",
        default_model="gemini-2.5-flash",
        suggested_models=("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"),
    ),
    "claude": CloudProviderSpec(
        id="claude",
        name="Anthropic Claude",
        protocol="anthropic",
        default_base_url="https://api.anthropic.com/v1",
        default_model="claude-3-5-haiku-latest",
        suggested_models=("claude-3-5-haiku-latest", "claude-sonnet-4-20250514", "claude-3-7-sonnet-latest"),
    ),
    "grok": CloudProviderSpec(
        id="grok",
        name="xAI Grok",
        protocol="openai",
        default_base_url="https://api.x.ai/v1",
        default_model="grok-3-mini-fast",
        suggested_models=("grok-3-mini-fast", "grok-3-mini", "grok-2-latest"),
    ),
    "custom": CloudProviderSpec(
        id="custom",
        name="Custom (OpenAI-compatible)",
        protocol="openai",
        default_base_url="http://localhost:11434/v1",
        default_model="qwen2.5:7b",
        suggested_models=("qwen2.5:7b", "deepseek-chat", "glm-4.5-flash"),
        requires_api_key=False,
    ),
}

CLOUD_PROVIDER_ORDER: tuple[str, ...] = tuple(CLOUD_PROVIDERS.keys())


def get_provider_spec(provider_id: str) -> CloudProviderSpec:
    """Возвращает спецификацию провайдера по ID (или custom, если неизвестен)."""
    key = str(provider_id or "").strip().lower()
    return CLOUD_PROVIDERS.get(key, CLOUD_PROVIDERS["custom"])


def strip_reasoning_tags(text: str) -> str:
    """Удаляет скрытые теги рассуждений (<think>...</think>) из ответов reasoning-моделей."""
    if not text:
        return ""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    return cleaned.strip()


class CircuitBreaker:
    """Потокобезопасный предохранитель (CLOSED -> OPEN -> HALF_OPEN) для сетевых запросов."""

    STATE_CLOSED = "CLOSED"
    STATE_OPEN = "OPEN"
    STATE_HALF_OPEN = "HALF_OPEN"

    def __init__(
        self,
        *,
        failure_threshold: int = DEFAULT_CIRCUIT_FAILURE_THRESHOLD,
        recovery_timeout_sec: float = DEFAULT_CIRCUIT_RECOVERY_SEC,
        clock: Any = time.monotonic,
    ) -> None:
        self.failure_threshold = max(1, int(failure_threshold))
        self.recovery_timeout_sec = max(1.0, float(recovery_timeout_sec))
        self._clock = clock
        self._lock = threading.Lock()
        self._state = self.STATE_CLOSED
        self._failure_count = 0
        self._opened_at = 0.0

    @property
    def state(self) -> str:
        with self._lock:
            if self._state == self.STATE_OPEN:
                if (self._clock() - self._opened_at) >= self.recovery_timeout_sec:
                    self._state = self.STATE_HALF_OPEN
            return self._state

    def allow_request(self) -> bool:
        with self._lock:
            if self._state == self.STATE_CLOSED:
                return True
            if self._state == self.STATE_OPEN:
                if (self._clock() - self._opened_at) >= self.recovery_timeout_sec:
                    self._state = self.STATE_HALF_OPEN
                    return True
                return False
            # HALF_OPEN: пропускаем пробный запрос
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failure_count = 0
            self._state = self.STATE_CLOSED

    def record_failure(self) -> None:
        with self._lock:
            self._failure_count += 1
            if self._state == self.STATE_HALF_OPEN or self._failure_count >= self.failure_threshold:
                self._state = self.STATE_OPEN
                self._opened_at = self._clock()

    def reset(self) -> None:
        with self._lock:
            self._failure_count = 0
            self._state = self.STATE_CLOSED
            self._opened_at = 0.0


class BaseCloudBackend(BaseLLMBackend):
    """Базовый облачный бэкенд на стандартной библиотеке urllib с Circuit Breaker."""

    is_cloud: bool = True

    def __init__(
        self,
        *,
        provider_id: str,
        model: str,
        api_key: str = "",
        base_url: str = "",
        timeout_sec: float = DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC,
        requires_api_key: bool = True,
        extra_headers: tuple[tuple[str, str], ...] = (),
        failure_threshold: int = DEFAULT_CIRCUIT_FAILURE_THRESHOLD,
        recovery_timeout_sec: float = DEFAULT_CIRCUIT_RECOVERY_SEC,
    ) -> None:
        spec = get_provider_spec(provider_id)
        self.provider_id = str(provider_id or spec.id).strip().lower()
        self.provider_name = spec.name
        self.model = str(model or spec.default_model).strip()
        self.api_key = str(api_key or "").strip()
        self.base_url = str(base_url or spec.default_base_url).strip().rstrip("/")
        self.timeout_sec = max(1.0, float(timeout_sec))
        self.requires_api_key = bool(requires_api_key)
        self.extra_headers = dict(extra_headers or spec.extra_headers)
        self.circuit_breaker = CircuitBreaker(
            failure_threshold=failure_threshold,
            recovery_timeout_sec=recovery_timeout_sec,
        )
        self._loaded = False
        self.last_finish_reason: Optional[str] = None

    def load(
        self,
        model_path: Optional[str] = None,
        n_ctx: int = 4096,
        n_gpu_layers: int = 0,
        **kwargs: Any,
    ) -> bool:
        if not self.base_url:
            logger.error("Облачный провайдер '%s': не указан базовый URL.", self.provider_id)
            self._loaded = False
            return False
        if not self.model:
            logger.error("Облачный провайдер '%s': не указано имя модели.", self.provider_id)
            self._loaded = False
            return False
        if self.requires_api_key and not self.api_key:
            logger.error("Облачный провайдер '%s': не указан API-ключ.", self.provider_id)
            self._loaded = False
            return False
        self.circuit_breaker.reset()
        self._loaded = True
        logger.info("Облачный бэкенд готов: provider=%s model=%s", self.provider_id, self.model)
        return True

    def unload(self) -> None:
        self._loaded = False
        self.circuit_breaker.reset()

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def _http_post_json(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        timeout_sec: float,
    ) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "DictoAI/2.0",
        }
        req_headers.update(self.extra_headers)
        req_headers.update(headers)

        req = urllib.request.Request(url=url, data=body, headers=req_headers, method="POST")
        ssl_ctx = ssl.create_default_context() if url.lower().startswith("https://") else None
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec, context=ssl_ctx) as resp:
                raw_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            if exc.code in (401, 403):
                raise CloudAPIAuthError(f"Ошибка авторизации (HTTP {exc.code}): проверьте API-ключ.") from exc
            if exc.code == 429:
                raise CloudAPIRateLimitError(f"Превышен лимит запросов (HTTP 429): {err_body}") from exc
            raise CloudBackendError(f"Ошибка облачного API (HTTP {exc.code}): {err_body}") from exc
        except (socket.timeout, TimeoutError) as exc:
            raise CloudAPITimeoutError(f"Таймаут ответа облака ({timeout_sec:.1f}с).") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise CloudAPITimeoutError(f"Таймаут подключения к облаку ({timeout_sec:.1f}с).") from exc
            raise CloudBackendError(f"Сетевая ошибка облачного API: {exc.reason}") from exc

        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise CloudBackendError(f"Некорректный JSON от облачного API: {exc}") from exc

        if not isinstance(parsed, dict):
            raise CloudBackendError("Неожиданный формат ответа облачного API.")
        return parsed

    def _send_request(
        self,
        *,
        prompt: str,
        system_prompt: Optional[str],
        max_tokens: int,
        temperature: float,
        timeout_sec: float,
    ) -> tuple[str, Optional[str]]:
        raise NotImplementedError

    def generate(
        self,
        prompt: str,
        max_tokens: int = 2048,
        temperature: float = 0.1,
        system_prompt: Optional[str] = None,
        timeout_sec: Optional[float] = None,
    ) -> str:
        if not self._loaded:
            raise RuntimeError("Облачный бэкенд не инициализирован.")
        if not self.circuit_breaker.allow_request():
            raise CloudCircuitOpenError("Облачный бэкенд временно приостановлен после серии ошибок.")

        eff_timeout = max(1.0, float(timeout_sec if timeout_sec is not None else self.timeout_sec))
        try:
            text, finish_reason = self._send_request(
                prompt=prompt,
                system_prompt=system_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                timeout_sec=eff_timeout,
            )
            self.last_finish_reason = finish_reason
            self.circuit_breaker.record_success()
            return strip_reasoning_tags(text)
        except CloudBackendError:
            self.circuit_breaker.record_failure()
            raise
        except Exception as exc:
            self.circuit_breaker.record_failure()
            raise CloudBackendError(f"Сбой облачного бэкенда: {exc}") from exc

    def test_connection(self, timeout_sec: float = 10.0) -> tuple[bool, str]:
        """Выполняет короткий тестовый запрос для проверки ключа, URL и модели."""
        if not self.base_url:
            return False, "Не указан адрес сервиса."
        if not self.model:
            return False, "Не указано название модели."
        if self.requires_api_key and not self.api_key:
            return False, "Не указан API-ключ."

        was_loaded = self._loaded
        self._loaded = True
        self.circuit_breaker.reset()
        t0 = time.monotonic()
        try:
            reply = self.generate(
                prompt="Reply with one word: OK",
                system_prompt="You are a concise assistant. Reply with OK only.",
                max_tokens=16,
                temperature=0.0,
                timeout_sec=timeout_sec,
            )
            elapsed = time.monotonic() - t0
            preview = (reply or "OK")[:40]
            return True, f"Подключение успешно ({elapsed:.1f}с): {preview}"
        except CloudAPIAuthError:
            return False, "Неверный API-ключ или нет доступа к модели."
        except CloudAPIRateLimitError:
            return False, "Превышен лимит запросов или исчерпан баланс аккаунта."
        except CloudAPITimeoutError:
            return False, f"Сервис не ответил за {timeout_sec:.0f}с. Проверьте сеть или адрес."
        except CloudBackendError as exc:
            return False, str(exc)
        finally:
            self._loaded = was_loaded


class OpenAICompatibleBackend(BaseCloudBackend):
    """Универсальный адаптер для OpenAI, DeepSeek, GLM, Qwen, Kimi, MiniMax, OpenRouter, Groq, Grok, Custom."""

    def _resolve_endpoint(self) -> str:
        url = self.base_url.rstrip("/")
        if url.endswith("/chat/completions"):
            return url
        return f"{url}/chat/completions"

    def _send_request(
        self,
        *,
        prompt: str,
        system_prompt: Optional[str],
        max_tokens: int,
        temperature: float,
        timeout_sec: float,
    ) -> tuple[str, Optional[str]]:
        messages: list[dict[str, str]] = []
        if system_prompt and system_prompt.strip():
            messages.append({"role": "system", "content": system_prompt.strip()})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
            "stream": False,
        }
        headers: dict[str, str] = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        data = self._http_post_json(self._resolve_endpoint(), payload, headers, timeout_sec)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise CloudBackendError("Пустой ответ от OpenAI-совместимого API (нет choices).")
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        content = message.get("content")
        if isinstance(content, list):
            # Некоторые провайдеры возвращают список блоков [{"type": "text", "text": "..."}]
            parts = [str(item.get("text", "")) for item in content if isinstance(item, dict) and item.get("text")]
            text = "".join(parts)
        else:
            text = str(content or "")
        finish_reason = first.get("finish_reason")
        return text, str(finish_reason) if finish_reason is not None else None


class GeminiBackend(BaseCloudBackend):
    """Адаптер Google Gemini REST API с изолированным systemInstruction."""

    def _resolve_endpoint(self) -> str:
        url = self.base_url.rstrip("/")
        model_id = self.model.removeprefix("models/")
        if url.endswith(":generateContent"):
            return url
        return f"{url}/models/{model_id}:generateContent"

    def _send_request(
        self,
        *,
        prompt: str,
        system_prompt: Optional[str],
        max_tokens: int,
        temperature: float,
        timeout_sec: float,
    ) -> tuple[str, Optional[str]]:
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": float(temperature),
                "maxOutputTokens": int(max_tokens),
            },
        }
        if system_prompt and system_prompt.strip():
            payload["systemInstruction"] = {"parts": [{"text": system_prompt.strip()}]}

        headers = {"x-goog-api-key": self.api_key} if self.api_key else {}
        data = self._http_post_json(self._resolve_endpoint(), payload, headers, timeout_sec)
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise CloudBackendError("Пустой ответ от Gemini API (нет candidates).")
        first = candidates[0] if isinstance(candidates[0], dict) else {}
        content = first.get("content") if isinstance(first.get("content"), dict) else {}
        parts = content.get("parts") if isinstance(content.get("parts"), list) else []
        text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict) and p.get("text"))
        raw_finish = str(first.get("finishReason") or "").upper()
        finish_reason = "length" if raw_finish == "MAX_TOKENS" else (raw_finish.lower() or None)
        return text, finish_reason


class AnthropicBackend(BaseCloudBackend):
    """Адаптер Anthropic Claude Messages API с корневым полем system."""

    ANTHROPIC_VERSION = "2023-06-01"

    def _resolve_endpoint(self) -> str:
        url = self.base_url.rstrip("/")
        if url.endswith("/messages"):
            return url
        return f"{url}/messages"

    def _send_request(
        self,
        *,
        prompt: str,
        system_prompt: Optional[str],
        max_tokens: int,
        temperature: float,
        timeout_sec: float,
    ) -> tuple[str, Optional[str]]:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_prompt and system_prompt.strip():
            payload["system"] = system_prompt.strip()

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": self.ANTHROPIC_VERSION,
        }
        data = self._http_post_json(self._resolve_endpoint(), payload, headers, timeout_sec)
        content = data.get("content")
        if not isinstance(content, list) or not content:
            raise CloudBackendError("Пустой ответ от Anthropic API (нет content).")
        text = "".join(
            str(block.get("text", ""))
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
        stop_reason = str(data.get("stop_reason") or "").lower()
        finish_reason = "length" if stop_reason == "max_tokens" else (stop_reason or None)
        return text, finish_reason


def create_cloud_backend(
    provider_id: str,
    *,
    api_key: str = "",
    model: str = "",
    base_url: str = "",
    timeout_sec: float = DEFAULT_CLOUD_DICTATION_TIMEOUT_SEC,
    protocol: Optional[str] = None,
) -> BaseCloudBackend:
    """Создаёт подходящий облачный бэкенд по ID провайдера и настройкам."""
    spec = get_provider_spec(provider_id)
    eff_protocol = str(protocol or spec.protocol).strip().lower()
    eff_model = str(model or spec.default_model).strip()
    eff_base_url = str(base_url or spec.default_base_url).strip()

    common_kwargs: dict[str, Any] = {
        "provider_id": spec.id if provider_id in CLOUD_PROVIDERS else str(provider_id or "custom").strip().lower(),
        "model": eff_model,
        "api_key": api_key,
        "base_url": eff_base_url,
        "timeout_sec": timeout_sec,
        "requires_api_key": spec.requires_api_key,
        "extra_headers": spec.extra_headers,
    }
    if eff_protocol == "gemini":
        return GeminiBackend(**common_kwargs)
    if eff_protocol == "anthropic":
        return AnthropicBackend(**common_kwargs)
    return OpenAICompatibleBackend(**common_kwargs)
