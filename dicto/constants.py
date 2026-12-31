"""Единый источник констант Dicto (без внешних зависимостей)."""

APP_NAME = "Dicto"
APP_VERSION = "2.0.0"

# Имена мьютексов защиты от повторного запуска (общие для демона и CLI)
SINGLE_INSTANCE_MUTEX_NAME = "Dicto_SingleInstance_Mutex"
STANDALONE_MUTEX_NAME = "Dicto_StandaloneTranscribe_Mutex"

# Имя автозапуска в реестре Windows
AUTOSTART_APP_NAME = "Dicto"

# Локальный IPC-сервер файловой транскрибации
IPC_HOST = "127.0.0.1"
IPC_PORT = 48123
IPC_READY_TIMEOUT_SEC = 12.0
IPC_RETRY_INITIAL_DELAY_SEC = 0.05
IPC_RETRY_MAX_DELAY_SEC = 0.5
IPC_MAX_PAYLOAD_BYTES = 65536

# Модели и движки распознавания речи
DEFAULT_ENGINE_NAME = "tinyasr"
SUPPORTED_ENGINES = ("tinyasr", "whisper")
DEFAULT_WHISPER_MODEL = "large-v3-turbo"
ALLOWED_WHISPER_MODELS = ("large-v3-turbo",)
FORBIDDEN_LEGACY_WHISPER_MODELS = ("small", "base")
DEFAULT_WHISPER_BEAM_CUDA = 3
DEFAULT_WHISPER_BEAM_CPU = 1
DEFAULT_WHISPER_INITIAL_PROMPTS = {
    "ru": "Привет! Давай обсудим задачу, проверим детали и запишем всё грамотно, с правильной пунктуацией.",
    "en": "Hello! Let's discuss the task, check the details, and write everything clearly with proper punctuation.",
}
DEFAULT_LANGUAGE = "ru"
DEFAULT_TINYASR_LANGS = "ru,en"
DEFAULT_TINYASR_BEAM = 4
TINYASR_SAMPLE_RATE = 16000

# Параметры завершения работы
SHUTDOWN_TIMEOUT_SEC = 5.0

# Имена файлов конфигурации и логов
CONFIG_FILENAME = "config.json"
LEGACY_CONFIG_FILENAME = "whisper-config.json"
CONFIG_EXAMPLE_FILENAME = "config.example.json"
LOG_FILENAME = "dicto.log"
CRASH_LOG_FILENAME = "dicto_crash.log"
HISTORY_LOG_FILENAME = "dicto-history.log"
LEGACY_HISTORY_LOG_FILENAME = "whisper-history.log"

# Контекстное меню проводника Windows (сохраняем ключ, чтобы не плодить дубли)
CONTEXT_MENU_KEY_NAME = "WhisperTranscribe"
CONTEXT_MENU_LABEL = "Транскрибировать (Dicto)"
MEDIA_EXTENSIONS = (
    ".mp3", ".m4a", ".wav", ".ogg", ".opus", ".flac",
    ".aac", ".wma", ".mp4", ".mkv", ".mov", ".webm",
)
