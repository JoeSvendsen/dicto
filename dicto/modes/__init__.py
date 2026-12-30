"""Рабочие режимы Dicto: Dictation, Voice Edit, AI Lookup."""

from dicto.modes.ai_lookup import complete_ai_lookup, start_ai_lookup
from dicto.modes.common import begin_mode_or_warn, is_slm_ready, paste_text_with_snapshot, process_dictation_text
from dicto.modes.dictation import complete_dictation, start_dictation
from dicto.modes.voice_edit import complete_voice_edit, start_voice_edit

__all__ = [
    "begin_mode_or_warn",
    "complete_ai_lookup",
    "complete_dictation",
    "complete_voice_edit",
    "is_slm_ready",
    "paste_text_with_snapshot",
    "process_dictation_text",
    "start_ai_lookup",
    "start_dictation",
    "start_voice_edit",
]
