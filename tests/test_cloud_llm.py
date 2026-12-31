"""Тесты облачных LLM-провайдеров (DeepSeek, GLM, Qwen, Kimi, MiniMax, OpenAI, Gemini, Claude, Custom), Circuit Breaker и переключения без перезапуска."""

from __future__ import annotations

import io
import json
from unittest.mock import MagicMock, patch
import urllib.error

import pytest

from dicto.config import load_config, normalize_config, save_config
from dicto.postprocess.cloud import (
    CLOUD_PROVIDERS,
    AnthropicBackend,
    CircuitBreaker,
    CloudAPIAuthError,
    CloudCircuitOpenError,
    GeminiBackend,
    OpenAICompatibleBackend,
    create_cloud_backend,
    strip_reasoning_tags,
)
from dicto.postprocess.llm import BaseLLMBackend
from dicto.postprocess.processor import SmartPostProcessor, create_post_processor


class _FakeHTTPResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_cloud_provider_registry_covers_chinese_and_global_models():
    for expected in (
        "deepseek",
        "glm",
        "qwen",
        "kimi",
        "minimax",
        "openrouter",
        "groq",
        "openai",
        "gemini",
        "claude",
        "grok",
        "custom",
    ):
        assert expected in CLOUD_PROVIDERS, f"Провайдер {expected} отсутствует в реестре"
        spec = CLOUD_PROVIDERS[expected]
        assert spec.default_model
        assert spec.default_base_url

    # Пользователь может указать любую кастомную модель и свой URL
    backend = create_cloud_backend(
        "glm",
        api_key="sk-glm-test",
        model="glm-4.5-air-custom",
        base_url="https://api.z.ai/api/paas/v4",
    )
    assert isinstance(backend, OpenAICompatibleBackend)
    assert backend.model == "glm-4.5-air-custom"
    assert backend.base_url == "https://api.z.ai/api/paas/v4"
    assert backend.load() is True


def test_custom_provider_allows_empty_api_key_for_local_server():
    backend = create_cloud_backend(
        "custom",
        api_key="",
        model="qwen3:8b",
        base_url="http://localhost:11434/v1",
    )
    assert backend.load() is True

    captured = {}

    def _fake_urlopen(req, timeout=None, context=None):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeHTTPResponse(
            {
                "choices": [
                    {
                        "message": {"content": "<think>размышления</think>\nПривет, мир!"},
                        "finish_reason": "stop",
                    }
                ]
            }
        )

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        res = backend.generate("привет мир", system_prompt="Исправь пунктуацию.")

    assert res == "Привет, мир!"
    assert captured["url"] == "http://localhost:11434/v1/chat/completions"
    assert "Authorization" not in captured["headers"]
    assert captured["body"]["model"] == "qwen3:8b"
    assert captured["body"]["messages"][0]["role"] == "system"
    assert captured["body"]["messages"][1]["role"] == "user"


def test_deepseek_openai_compatible_request_and_reasoning_strip():
    backend = create_cloud_backend("deepseek", api_key="sk-ds-123", model="deepseek-reasoner")
    assert backend.load() is True

    captured = {}

    def _fake_urlopen(req, timeout=None, context=None):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeHTTPResponse(
            {
                "choices": [
                    {
                        "message": {"content": "<think>ok</think>Как дела?"},
                        "finish_reason": "stop",
                    }
                ]
            }
        )

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        out = backend.generate("как дела", system_prompt="SYS")

    assert out == "Как дела?"
    assert captured["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert captured["headers"].get("Authorization") == "Bearer sk-ds-123"
    assert captured["body"]["messages"] == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "как дела"},
    ]


def test_gemini_backend_uses_system_instruction_and_header_key():
    backend = create_cloud_backend("gemini", api_key="AIza-test", model="gemini-2.5-flash")
    assert isinstance(backend, GeminiBackend)
    assert backend.load() is True

    captured = {}

    def _fake_urlopen(req, timeout=None, context=None):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeHTTPResponse(
            {
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Готовый текст."}]},
                        "finishReason": "MAX_TOKENS",
                    }
                ]
            }
        )

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        out = backend.generate("готовый текст", system_prompt="SYSTEM_GEM")

    assert out == "Готовый текст."
    assert backend.last_finish_reason == "length"
    assert "AIza-test" not in captured["url"], "API-ключ Gemini не должен передаваться в URL query"
    assert captured["headers"].get("x-goog-api-key") == "AIza-test"
    assert captured["body"]["systemInstruction"] == {"parts": [{"text": "SYSTEM_GEM"}]}


def test_anthropic_backend_uses_root_system_field():
    backend = create_cloud_backend("claude", api_key="sk-ant-test", model="claude-3-5-haiku-latest")
    assert isinstance(backend, AnthropicBackend)
    assert backend.load() is True

    captured = {}

    def _fake_urlopen(req, timeout=None, context=None):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeHTTPResponse(
            {
                "content": [{"type": "text", "text": "Ответ Claude."}],
                "stop_reason": "end_turn",
            }
        )

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        out = backend.generate("запрос", system_prompt="SYSTEM_CLAUDE")

    assert out == "Ответ Claude."
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"].get("x-api-key") == "sk-ant-test"
    assert captured["body"]["system"] == "SYSTEM_CLAUDE"
    assert captured["body"]["messages"] == [{"role": "user", "content": "запрос"}]


def test_circuit_breaker_opens_after_two_failures_and_recovers():
    now = [100.0]
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout_sec=60.0, clock=lambda: now[0])

    assert cb.allow_request() is True
    cb.record_failure()
    assert cb.state == CircuitBreaker.STATE_CLOSED
    assert cb.allow_request() is True

    cb.record_failure()
    assert cb.state == CircuitBreaker.STATE_OPEN
    assert cb.allow_request() is False

    # Через 59 секунд всё ещё OPEN
    now[0] += 59.0
    assert cb.allow_request() is False

    # Через 60 секунд -> HALF_OPEN и пропускает пробный запрос
    now[0] += 2.0
    assert cb.allow_request() is True
    assert cb.state == CircuitBreaker.STATE_HALF_OPEN

    cb.record_success()
    assert cb.state == CircuitBreaker.STATE_CLOSED


def test_cloud_backend_auth_error_triggers_circuit_breaker():
    backend = create_cloud_backend("deepseek", api_key="bad-key")
    assert backend.load() is True

    http_401 = urllib.error.HTTPError(
        url="https://api.deepseek.com/v1/chat/completions",
        code=401,
        msg="Unauthorized",
        hdrs=None,
        fp=io.BytesIO(b'{"error":"invalid_api_key"}'),
    )
    with patch("urllib.request.urlopen", side_effect=http_401):
        with pytest.raises(CloudAPIAuthError):
            backend.generate("тест")
        with pytest.raises(CloudAPIAuthError):
            backend.generate("тест 2")
        # 3-й вызов мгновенно блокируется предохранителем
        with pytest.raises(CloudCircuitOpenError):
            backend.generate("тест 3")


def test_post_processor_cloud_mode_dictation_transform_lookup():
    cfg = normalize_config(
        {
            "post_processor": {
                "mode": "cloud",
                "cloud": {
                    "provider": "deepseek",
                    "providers": {
                        "deepseek": {
                            "api_key": "sk-test",
                            "model": "deepseek-chat",
                            "base_url": "https://api.deepseek.com/v1",
                        }
                    },
                },
            }
        }
    )
    pp = create_post_processor(cfg)
    assert pp.initialize() is True
    assert pp.is_cloud_active is True
    assert pp.is_slm_available() is True

    calls = []

    def _fake_generate(prompt, max_tokens=2048, temperature=0.1, system_prompt=None, timeout_sec=None):
        calls.append({"prompt": prompt, "system_prompt": system_prompt, "timeout_sec": timeout_sec})
        if "исправь" in prompt.lower():
            return "Исправленный текст."
        if "переведи" in prompt.lower():
            return "Перевод: привет"
        return "Привет, как твои дела?"

    with patch.object(pp.backend, "generate", side_effect=_fake_generate):
        dictated = pp.process("привет как твои дела")
        edited = pp.transform("текст с ашибкой", "исправь опечатки")
        looked = pp.lookup("hello", "переведи на русский")

    assert dictated == "Привет, как твои дела?"
    assert edited == "Исправленный текст."
    assert looked == "привет"
    # В облачном режиме передаётся чистый system_prompt без ChatML-обёртки
    for c in calls:
        assert c["system_prompt"] is not None
        assert "<|im_start|>" not in c["prompt"]


def test_post_processor_reconfigure_two_phase_commit_and_unload():
    class _DummyLocalBackend(BaseLLMBackend):
        def __init__(self) -> None:
            self._loaded = True
            self.unloaded = False

        def load(self, model_path=None, n_ctx=4096, n_gpu_layers=0, **kwargs) -> bool:
            self._loaded = True
            return True

        def generate(self, prompt, max_tokens=2048, temperature=0.1, system_prompt=None, timeout_sec=None) -> str:
            return prompt

        def unload(self) -> None:
            self._loaded = False
            self.unloaded = True

        @property
        def is_loaded(self) -> bool:
            return self._loaded

    local = _DummyLocalBackend()
    pp = SmartPostProcessor(backend=local, enabled=True, mode="slm")
    pp._ready_event.set()

    # 1. Неудачное переключение (нет API-ключа) не должно ломать локальный бэкенд
    bad_cfg = normalize_config(
        {
            "post_processor": {
                "mode": "cloud",
                "cloud": {"provider": "deepseek", "providers": {"deepseek": {"api_key": ""}}},
            }
        }
    )
    ok, _msg = pp.reconfigure(bad_cfg)
    assert ok is False
    assert pp.backend is local
    assert local.unloaded is False
    assert pp.is_slm_available() is True

    # 2. Успешное переключение на GLM выгружает локальный бэкенд и активирует облако
    good_cfg = normalize_config(
        {
            "post_processor": {
                "mode": "cloud",
                "cloud": {
                    "provider": "glm",
                    "providers": {
                        "glm": {
                            "api_key": "sk-glm-valid",
                            "model": "glm-4.5-flash",
                            "base_url": "https://open.bigmodel.cn/api/paas/v4",
                        }
                    },
                },
            }
        }
    )
    ok2, msg2 = pp.reconfigure(good_cfg)
    assert ok2 is True
    assert "GLM" in msg2
    assert local.unloaded is True
    assert pp.is_cloud_active is True
    assert pp.active_provider == "glm"
    assert pp.active_model == "glm-4.5-flash"


def test_config_roundtrip_preserves_cloud_providers(tmp_path):
    cfg = normalize_config(
        {
            "post_processor": {
                "mode": "cloud",
                "cloud": {
                    "provider": "qwen",
                    "providers": {
                        "qwen": {
                            "api_key": "sk-qwen-secret",
                            "model": "qwen3-max-custom",
                            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                        }
                    },
                },
            }
        }
    )
    save_config(tmp_path, cfg)
    loaded = load_config(tmp_path)
    assert loaded["post_processor"]["mode"] == "cloud"
    assert loaded["post_processor"]["enabled"] is True
    assert loaded["post_processor"]["cloud"]["provider"] == "qwen"
    qwen_cfg = loaded["post_processor"]["cloud"]["providers"]["qwen"]
    assert qwen_cfg["api_key"] == "sk-qwen-secret"
    assert qwen_cfg["model"] == "qwen3-max-custom"
    assert qwen_cfg["base_url"] == "https://dashscope.aliyuncs.com/compatible-mode/v1"


def test_strip_reasoning_tags_helper():
    assert strip_reasoning_tags("<think>step 1\nstep 2</think>\nИтоговый ответ.") == "Итоговый ответ."
    assert strip_reasoning_tags("Обычный ответ.") == "Обычный ответ."
