"""Регрессионные и модульные тесты dicto.postprocess (S5)."""

from __future__ import annotations

import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from dicto.postprocess import (
    LlamaCppBackend,
    SmartPostProcessor,
    apply_rules_pipeline,
    apply_spoken_punctuation,
    capitalize_sentences,
    filter_hallucinations,
    resolve_default_n_threads,
)
from dicto.postprocess import llm as llm_mod
from dicto.postprocess import processor as proc_mod
from tests.fakes import DummyPostProcessorBackend


def test_utf8_russian_punctuation_capitalization_and_hallucinations():
    assert apply_spoken_punctuation("привет запятая как дела вопросительный знак") == "привет, как дела?"
    assert apply_spoken_punctuation("конец точка") == "конец."
    assert capitalize_sentences("привет. как дела? отлично!") == "Привет. Как дела? Отлично!"

    segs = [
        SimpleNamespace(text="Редактор субтитров А.Семкин", no_speech_prob=0.0),
        SimpleNamespace(text="редактор субтитров", no_speech_prob=0.0),
        SimpleNamespace(text="настоящая речь", no_speech_prob=0.0),
    ]
    filtered = filter_hallucinations(segs)
    assert [s.text for s in filtered] == ["Редактор субтитров А.Семкин", "настоящая речь"]


def test_rules_pipeline_skips_invalid_regex_without_crashing():
    out = apply_rules_pipeline(
        "привет запятая мир точка",
        text_rules_config={
            "spoken_punctuation": {"[broken": "X", r"[\s,]*(?:запятая)[\s,]*": ", ", r"[\s,]*(?:точка)": "."},
            "word_corrections": {"(unclosed": "Y"},
            "project_terms": [["[bad", "Z"]],
        },
        short_text_max_words=0,
    )
    assert out == "Привет, мир."


def test_rules_only_mode_makes_zero_llm_calls():
    backend = DummyPostProcessorBackend()
    sp = SmartPostProcessor(backend=backend, enabled=True, mode="rules_only")
    assert sp.initialize() is False
    res = sp.process("мне мне нужно проверить")
    assert "мне нужно проверить" in res.lower()
    assert backend.generate_calls == 0
    assert sp.is_slm_available() is False


def test_cpu_only_initialize_passes_n_gpu_layers_zero(monkeypatch):
    monkeypatch.setattr(proc_mod, "resolve_slm_gpu_layers", lambda device: 0)
    monkeypatch.setattr(proc_mod, "get_free_vram_mb", lambda: None)
    backend = DummyPostProcessorBackend()
    sp = SmartPostProcessor(backend=backend, enabled=True, mode="slm", config={"model": "qwen2.5-1.5b", "device": "auto"})
    assert sp.initialize() is True
    assert backend.last_load_kwargs["n_gpu_layers"] == 0


def test_fallback_download_uses_0_5b_filename_without_local_dir_use_symlinks(tmp_path, monkeypatch):
    download_calls = []

    def fake_hf_download(**kwargs):
        download_calls.append(kwargs)
        p = tmp_path / kwargs["filename"]
        p.write_bytes(b"gguf")
        return str(p)

    llama_calls = []

    class FakeLlama:
        def __init__(self, **kwargs):
            llama_calls.append(kwargs)

    monkeypatch.setitem(sys.modules, "llama_cpp", types.SimpleNamespace(Llama=FakeLlama))
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(hf_hub_download=fake_hf_download))
    monkeypatch.setattr(llm_mod, "DEFAULT_MODEL_DIR", str(tmp_path))

    backend = LlamaCppBackend()
    ok = backend.load(
        model_path=str(tmp_path / "missing.gguf"),
        n_ctx=4096,
        n_gpu_layers=0,
        repo_id="Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        filename="qwen2.5-0.5b-instruct-q4_k_m.gguf",
        n_threads=6,
    )
    assert ok is True
    assert len(download_calls) == 1
    assert download_calls[0]["filename"] == "qwen2.5-0.5b-instruct-q4_k_m.gguf"
    assert download_calls[0]["repo_id"] == "Qwen/Qwen2.5-0.5B-Instruct-GGUF"
    assert "local_dir_use_symlinks" not in download_calls[0]
    assert llama_calls[0]["n_threads"] == 6
    assert llama_calls[0]["n_gpu_layers"] == 0


def test_default_n_threads_has_no_cap_at_4(monkeypatch):
    monkeypatch.setattr(llm_mod.os, "cpu_count", lambda: 16)
    assert resolve_default_n_threads(None) == 8
    assert resolve_default_n_threads(12) == 12
