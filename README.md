# Dicto

Local-first voice dictation, voice editing, AI lookup, and media file transcription for **Windows 10/11** and **macOS (Beta)** — works on **both CPU-only laptops and NVIDIA CUDA GPUs**.

**[Русская версия (README.ru.md)](README.ru.md)**

## Modes in Action

### 1. Dictation (`Ctrl+Alt+D`)
Press `Ctrl+Alt+D`, speak naturally, press again — clean text is pasted into the active window using local TinyASR on CPU (no GPU required).

![Dicto Dictation Demo](assets/demo-dictation.gif)

### 2. Voice Edit (`Ctrl+Alt+F`)
Select text in any editor or app, press `Ctrl+Alt+F`, and ask to fix it or change the style (rewrite, polish tone, refactor) powered by local Qwen 2.5.

![Dicto Voice Edit Demo](assets/demo-voice-edit.gif)

### 3. AI Lookup (`Ctrl+Alt+T`)
Select any text in any app or interface, press `Ctrl+Alt+T`, and ask to explain or translate it — the answer appears in a floating card while preserving your clipboard.

![Dicto AI Lookup Demo](assets/demo-ai-lookup.gif)

### 4. Optical Liquid Glass Dashboard (`EN / RU / ES`)
Click the system tray icon to open the floating Liquid Glass Dashboard with real-time edge refraction, today's stats, click-to-copy history, live personal vocabulary (`+ Add` without restart), engine switchers, and instant `EN / RU / ES` UI switching.

![Dicto Liquid Glass Dashboard](assets/dashboard-preview.png)

## Features

- **Dictation (`Ctrl+Alt+D`):** Speak, release/stop, text appears in the active window with safe clipboard snapshot & restore and Focus Guard.
- **Voice Edit (`Ctrl+Alt+F`):** Select any text and give a voice instruction (rewrite, fix tone, refactor) powered by a local SLM (Qwen 2.5) or any Cloud / Custom API LLM.
- **AI Lookup (`Ctrl+Alt+T`):** Select text and ask a question or request translation/summary in a floating Liquid Glass card (original clipboard is always restored).
- **Cloud & Custom API Models (BYOK):** Connect any cloud or self-hosted LLM for post-processing, Voice Edit, and AI Lookup — built-in presets for **DeepSeek, GLM (Zhipu AI), Qwen (DashScope), Kimi (Moonshot), MiniMax, OpenRouter, Groq, OpenAI, Google Gemini, Anthropic Claude, xAI Grok**, plus **Custom (OpenAI-compatible)** for Ollama, LM Studio, vLLM, or any custom endpoint. Works even on CPU-only **Lite** machines without downloading local LLM weights.
- **File Transcription:** Right-click audio/video files in Explorer or run `python whisper-transcribe.py <file>` to stream `.txt` and `.md` transcripts with timestamps (via local IPC when Dicto is running, or standalone).
- **Two clean ASR engines:**
  - **TinyASR (default):** Ultra-light CPU engine (~41 MB total with Silero VAD, `en-ru-uk`). Instant startup, no GPU required.
  - **Whisper (`large-v3-turbo`):** High-accuracy multilingual engine (CUDA `int8_float16` or CPU `int8` fallback). Legacy `small` and `base` models were intentionally removed because TinyASR outperforms them on CPU.
- **Optical Liquid Glass Dashboard & Multilingual UI (`EN / RU / ES`):** Frameless tray popup with edge-refracted frosted glass, auto-close on click outside, click-to-copy history, today's stats, and instant UI language switching.
- **Live Personal Vocabulary & Window-Scoped Context:** Add project terms directly from the Dashboard (applied immediately to Qwen 2.5 and Whisper without restart) plus automatic 1–2 phrase context memory that resets cleanly whenever you switch windows/tabs or pause for 90s.
- **Velvet Tap Tactile Sounds & Speech Auto-Gain:** Soft in-memory tactile sound cues (Bluetooth-friendly) and automatic quiet-microphone normalization without boosting background silence.
- **Isolated platform layer:** All OS-specific integrations live behind `dicto/platform/base.py` (`Win32Platform` today, ready for future macOS/Linux adapters).

## Hardware Profiles

| Profile | Target Hardware | ASR Engines | Post-Processing | Dependencies |
| :--- | :--- | :--- | :--- | :--- |
| **Lite** | Any CPU-only PC / laptop | TinyASR (CPU) | Fast deterministic rules (`rules_only`) | Base deps (includes PyAV, **no PyTorch / CUDA**) |
| **Full (CPU)** | CPU-only PC wanting Whisper/SLM | TinyASR + Whisper `large-v3-turbo` (CPU `int8`) | Local Qwen 2.5 (`n_gpu_layers=0`) | Base + `[whisper,slm]` (**no CUDA**) |
| **Full (GPU)** | NVIDIA CUDA GPU | TinyASR + Whisper `large-v3-turbo` (`int8_float16`) | Local Qwen 2.5 (`n_gpu_layers=-1`) | Base + `[whisper,slm,cuda]` |

## Quick Start (Windows 10/11)

1. Clone or download this repository (requires **Python 3.10+**):
   ```powershell
   git clone https://github.com/JoeSvendsen/dicto.git
   cd dicto
   ```
2. Run the unified installer:
   ```powershell
   install.bat
   ```
   The installer auto-detects NVIDIA GPU via `nvidia-smi` and picks **Lite** or **Full**. You can pass flags directly:
   - `install.bat --profile lite`
   - `install.bat --profile full` (CPU-only skips CUDA extras automatically)
   - `install.bat --profile full --cuda` (force CUDA extras)
   - `install.bat --autostart --context-menu` (opt-in Windows integration)
   - `install.bat --verify` (run `python -m dicto --check`)
3. Start Dicto:
   ```powershell
   start_dicto.bat
   ```
   Or via CLI: `.\venv\Scripts\python.exe -m dicto` (self-check: `.\venv\Scripts\python.exe -m dicto --check`).

Backward-compatible entry wrappers `whisper-dictate.py` and `whisper-transcribe.py` are preserved for existing shortcuts.

## Quick Start (macOS — Beta)

1. Install Python 3.10+ with Tk support (e.g. `brew install python@3.12 python-tk@3.12`) and clone the repo:
   ```bash
   git clone https://github.com/JoeSvendsen/dicto.git
   cd dicto
   chmod +x install.sh start_dicto.sh
   ```
2. Run the unified installer (downloads prebuilt `libtinyasr.dylib` for Apple Silicon / Intel from [Release v2.0.0](https://github.com/JoeSvendsen/dicto/releases/tag/v2.0.0) with SHA-256 verification — **no Rust required**):
   ```bash
   ./install.sh
   ```
3. Grant macOS permissions in **System Settings → Privacy & Security**:
   - **Microphone** (for voice dictation)
   - **Accessibility** (for global hotkeys & `Cmd+V` paste)
   - **Screen Recording** (optional, for Liquid Glass backdrop)
4. Start Dicto:
   ```bash
   ./start_dicto.sh
   ```

## Cloud & Custom API Models

You can switch AI post-processing, **Voice Edit (`Ctrl+Alt+F`)**, and **AI Lookup (`Ctrl+Alt+T`)** between deterministic rules (`rules_only`), local offline Qwen 2.5 (`slm`), and **any Cloud or OpenAI-compatible API model (`cloud`)** — no GPU required.

### How to open AI Model & Cloud API Settings
- **From the Dashboard:** Click the AI model pill button (right next to the `TinyASR / Whisper` engine button, e.g. `● Qwen 2.5-1.5B`).
- **From the System Tray:** Right-click the Dicto tray icon → **AI Model** → **Configure Cloud AI...**.

![Dicto AI Model & Cloud API Settings](assets/llm-settings-preview.png)

### Connecting any provider or custom model
1. Select **Cloud model (API)** mode.
2. Pick a built-in provider (**DeepSeek, GLM, Qwen, Kimi, MiniMax, OpenRouter, Groq, OpenAI, Google Gemini, Anthropic Claude, xAI Grok**) or **Custom (OpenAI-compatible)** (e.g. Ollama, LM Studio, vLLM, or any proxy).
3. Choose a suggested model or type **any custom model ID**, set **Base URL** and **API Key** (optional for `Custom` local servers).
4. Click **Test Connection**, then **Save & Enable**. Once configured, your cloud providers also appear in the tray quick-switcher menu.

> API keys are stored locally in `config.json` (listed in `.gitignore` and never committed).

## Hotkeys

| Shortcut | Action |
| :--- | :--- |
| `Ctrl+Alt+D` | Start / stop dictation |
| `Ctrl+Alt+F` | Voice Edit selected text (requires local SLM or Cloud API enabled) |
| `Ctrl+Alt+T` | AI Lookup floating card (requires local SLM or Cloud API enabled) |

Left-click or right-click the system tray icon to switch between **TinyASR** and **Whisper (`large-v3-turbo`)**, toggle **Calm Mode**, open logs, restart, or quit cleanly.

## Configuration (`config.json`)

On first run, `config.json` is created from `config.example.json` (and never committed — it is listed in `.gitignore`). If a legacy `whisper-config.json` exists, Dicto migrates it automatically without deleting the old file.

Key options:
- `engine`: `"tinyasr"` (default) or `"whisper"`
- `whisper.model`: `"large-v3-turbo"` (legacy `"small"`/`"base"` trigger a warning and fall back to `"large-v3-turbo"`)
- `whisper.device` / `whisper.compute_type`: `"auto"` (selects CUDA or CPU `int8`)
- `whisper.language`: `"ru"` (set to `"en"`, `"de"`, etc. or `null` for auto-detect)
- `text_rules.spoken_punctuation`: custom regex-to-character map (invalid regexes are logged and skipped safely)
- `text_rules.word_corrections` / `text_rules.project_terms`: your personal vocabulary (kept empty in `config.example.json`)
- `text_rules.hallucination_phrases`: filtered phantom phrases
- `post_processor.mode`: `"rules_only"` (Lite), `"slm"` (local Qwen 2.5), or `"cloud"` (Cloud / Custom API)
- `post_processor.cloud`: active `provider`, timeouts, and per-provider `api_key`, `model`, and `base_url` settings (editable from the GUI)
- `post_processor.n_threads`: `null` (auto: half of CPU cores, no hardcoded cap of 4)
- `post_processor.system_prompt`: custom prompt (empty string uses neutral built-in prompt)

Override the config/logs directory with `--data-dir <path>` or `DICTO_DATA_DIR`.

## TinyASR Binary (`tinyasr.dll`) & Release Notes

`tinyasr.dll` is built from [dkaraush/tinyasr](https://github.com/dkaraush/tinyasr) (Rust `c-api`). Both the prebuilt Windows x64 `tinyasr.dll` (from [Release v2.0.0](https://github.com/JoeSvendsen/dicto/releases/tag/v2.0.0), verified by SHA-256) and weights (`en-ru-uk.tzf`, `silero_vad.onnx`) are downloaded automatically by `install.bat` — **no Rust or MSVC required**.

Manual / custom options:
1. Place your own x64 `tinyasr.dll` into `models/tinyasr/tinyasr.dll`, **or**
2. Pass a custom verified URL:
   ```powershell
   python setup_dicto.py --tinyasr-url <URL> --tinyasr-sha256 <SHA256>
   ```
   Unverified downloads are rejected unless `--allow-unverified-dll` is explicitly passed.
3. Or build from source if you have Rust + MSVC + Git:
   ```powershell
   python setup_dicto.py --build-tinyasr
   ```

## Architecture

```text
dicto/
├── app.py, constants.py, config.py, state.py, hardware.py, logging_setup.py
├── audio/        # capture (fade-out/padding, RMS), PyAV decode
├── asr/          # TinyAsrEngine, WhisperEngine (large-v3-turbo only), EngineManager
├── postprocess/  # UTF-8 rules, neutral prompts, LlamaCppBackend, Cloud API backends, SmartPostProcessor
├── modes/        # Dictation, Voice Edit, AI Lookup (shared state-gate & clipboard safety)
├── transcribe/   # Streaming .txt/.md transcriber, IPC server, standalone CLI
├── ui/           # Tray, overlay, FloatingCardWindow, DashboardWindow, LLMSettingsDialog
└── platform/     # PlatformAdapter ABC, Win32Platform, Explorer context menu
```

Run tests:
```powershell
.\venv\Scripts\python.exe -m pytest -q
```

## Troubleshooting

- **Missing `tinyasr.dll`:** See the TinyASR section above; `setup_dicto.py` exits cleanly without leaving `.part` files and prints exact instructions.
- **Voice Edit / AI Lookup says SLM disabled:** Open **AI Model & Cloud API Settings** (click the AI model pill in Dashboard or tray → **AI Model → Configure Cloud AI...**) and enable either **Local model (SLM)** or **Cloud model (API)** (or set `post_processor.mode` to `"slm"` / `"cloud"` in `config.json`).
- **No GPU / CUDA errors:** Dicto automatically falls back to CPU (`int8` for Whisper, `n_gpu_layers=0` for Qwen 2.5). Verify with `python -m dicto --check`.

## License & Credits

MIT License — see [LICENSE](LICENSE). Originally forked from `whisper-type` by **Daniel Gächter** (original MIT copyright preserved).

Built with [TinyASR](https://github.com/dkaraush/tinyasr), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Silero VAD](https://github.com/snakers4/silero-vad), and [Qwen 2.5](https://huggingface.co/Qwen) via `llama-cpp-python`.
