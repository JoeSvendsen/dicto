"""Умный установщик Dicto для Windows (CPU-only и NVIDIA GPU).

Поддерживает:
- автодетект NVIDIA GPU через probe_nvidia_smi();
- профили: Lite (base deps), CPU-only Full ([whisper,slm] без [cuda]), GPU Full ([whisper,slm,cuda]);
- отказ снятых моделей Whisper (small, base);
- генерацию config.json без перезаписи существующего и с миграцией whisper-config.json;
- поставку tinyasr.dll с обязательным SHA-256 (--allow-unverified-dll для ручного URL без хеша);
- атомарную загрузку весов (.part -> os.replace) с чисткой .part при сбоях;
- opt-in автозапуск и контекстное меню проводника.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import platform as std_platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Optional, Sequence

from dicto.config import load_config, save_config
from dicto.constants import (
    ALLOWED_WHISPER_MODELS,
    AUTOSTART_APP_NAME,
    CONFIG_FILENAME,
    DEFAULT_WHISPER_MODEL,
    FORBIDDEN_LEGACY_WHISPER_MODELS,
    LEGACY_CONFIG_FILENAME,
)
from dicto.hardware import HardwareInfo, probe_nvidia_smi
from dicto.platform import get_platform

PROJECT_ROOT = Path(__file__).resolve().parent

TINYASR_REPO_URL = "https://github.com/dkaraush/tinyasr"
TINYASR_WEIGHTS_GZ_URL = "https://github.com/dkaraush/tinyasr/releases/latest/download/en-ru-uk.tzf.gz"
DEFAULT_TINYASR_DLL_URL = "https://github.com/JoeSvendsen/dicto/releases/download/v2.0.0/tinyasr.dll"
DEFAULT_TINYASR_DLL_SHA256 = "4d9da84fd71ac86b30e3893e5f4afdf160f2c4f354f026f7efbdf687335c838b"
DEFAULT_TINYASR_MACOS_RELEASES = {
    "arm64": (
        "https://github.com/JoeSvendsen/dicto/releases/download/v2.0.0/libtinyasr-macos-arm64.dylib",
        "76470d03868b86c528fb62ff67a8061e40ea0f6ce976fdc5244f2722564a8152",
    ),
    "x86_64": (
        "https://github.com/JoeSvendsen/dicto/releases/download/v2.0.0/libtinyasr-macos-x86_64.dylib",
        "1065b18813483a29c3998288323299494f558236ce96106fd87dbd1726b49e16",
    ),
}
SILERO_VAD_URL = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"
LLAMA_CPP_CU124_INDEX = "https://abetlen.github.io/llama-cpp-python/whl/cu124"


def resolve_profile(requested: str, hw: Optional[HardwareInfo]) -> str:
    req = (requested or "auto").strip().lower()
    if req in ("lite", "full"):
        return req
    return "full" if (hw is not None and hw.has_cuda) else "lite"


def validate_requested_whisper_model(model: str) -> str:
    cleaned = str(model or "").strip().lower()
    if cleaned in FORBIDDEN_LEGACY_WHISPER_MODELS or cleaned not in ALLOWED_WHISPER_MODELS:
        raise ValueError(
            f"Модель Whisper '{model}' не поддерживается. "
            f"Допустимы только: {', '.join(ALLOWED_WHISPER_MODELS)} (для лёгкого режима используйте TinyASR)."
        )
    return cleaned


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def download_file_atomic(
    url: str,
    dest: Path,
    *,
    expected_sha256: Optional[str] = None,
    decompress_gzip: bool = False,
) -> Path:
    """Скачивает файл в <dest>.part, проверяет SHA-256 и атомарно перемещает на место."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_suffix(dest.suffix + ".part")
    raw_part = dest.with_suffix(dest.suffix + ".gz.part") if decompress_gzip else part_path

    try:
        with urllib.request.urlopen(url, timeout=60) as resp, open(raw_part, "wb") as out:
            shutil.copyfileobj(resp, out)

        if decompress_gzip:
            with gzip.open(raw_part, "rb") as gz, open(part_path, "wb") as out:
                shutil.copyfileobj(gz, out)
            try:
                raw_part.unlink()
            except OSError:
                pass

        if expected_sha256:
            actual = compute_sha256(part_path)
            if actual != expected_sha256.strip().lower():
                raise ValueError(
                    f"Несовпадение SHA-256 для {dest.name}: ожидался {expected_sha256}, получен {actual}"
                )

        if part_path.stat().st_size <= 0:
            raise ValueError(f"Загруженный файл пуст: {dest.name}")

        os.replace(part_path, dest)
        return dest
    except Exception:
        for tmp in (part_path, raw_part):
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        raise


def build_pip_commands(
    python_exe: Path,
    profile: str,
    *,
    has_cuda: bool,
    force_cuda: bool = False,
    no_slm: bool = False,
) -> list[list[str]]:
    """Формирует список pip-команд: Lite (base), CPU Full ([whisper,slm] без [cuda]), GPU Full (CUDA wheel сначала)."""
    use_cuda = bool(has_cuda or force_cuda)
    if profile == "lite":
        return [[str(python_exe), "-m", "pip", "install", "-e", "."]]

    cmds: list[list[str]] = []
    if use_cuda and not no_slm:
        # Сначала ставим prebuilt CUDA wheel llama-cpp-python, чтобы extras [slm] не стянул CPU-версию
        cmds.append([
            str(python_exe), "-m", "pip", "install", "llama-cpp-python",
            "--prefer-binary", "--extra-index-url", LLAMA_CPP_CU124_INDEX,
        ])
    extras = ["whisper"]
    if not no_slm:
        extras.append("slm")
    if use_cuda:
        extras.append("cuda")
    cmds.append([str(python_exe), "-m", "pip", "install", "-e", f".[{','.join(extras)}]"])
    return cmds


def ensure_config_file(
    data_dir: Path,
    *,
    profile: str,
    engine: Optional[str] = None,
    has_cuda: bool = False,
    no_slm: bool = False,
) -> Path:
    """Создаёт config.json из шаблона/миграции без перезаписи уже существующего config.json."""
    cfg_path = data_dir / CONFIG_FILENAME
    if cfg_path.exists():
        print(f"Existing config preserved: {cfg_path}")
        return cfg_path

    legacy_path = data_dir / LEGACY_CONFIG_FILENAME
    if legacy_path.exists():
        cfg = load_config(data_dir)
        print(f"Migrating legacy config {legacy_path.name} -> {cfg_path.name}")
        return save_config(data_dir, cfg, target_path=cfg_path)

    cfg = load_config(data_dir)
    if profile == "lite":
        cfg["engine"] = "tinyasr"
        cfg["post_processor"]["mode"] = "rules_only"
        cfg["post_processor"]["enabled"] = False
    else:
        cfg["engine"] = engine if engine in ("tinyasr", "whisper") else ("whisper" if has_cuda else "tinyasr")
        cfg["post_processor"]["mode"] = "rules_only" if no_slm else "slm"
        cfg["post_processor"]["enabled"] = not no_slm

    cfg["whisper"]["model"] = DEFAULT_WHISPER_MODEL
    cfg["whisper"]["device"] = "auto"
    cfg["whisper"]["compute_type"] = "auto"
    return save_config(data_dir, cfg, target_path=cfg_path)


def _expected_tinyasr_lib_filename() -> str:
    """Возвращает имя нативной библиотеки TinyASR для текущей ОС (tinyasr.dll / libtinyasr.dylib)."""
    try:
        return get_platform().shared_lib_filename("tinyasr")
    except NotImplementedError:
        if sys.platform == "darwin":
            return "libtinyasr.dylib"
        if sys.platform == "win32":
            return "tinyasr.dll"
        return "libtinyasr.so"


def _try_build_tinyasr_from_source(dest_dll: Path) -> bool:
    cargo = shutil.which("cargo")
    rustc = shutil.which("rustc")
    if not cargo or not rustc:
        return False
    import tempfile

    lib_filename = dest_dll.name
    with tempfile.TemporaryDirectory(prefix="dicto-tinyasr-build-") as tmp_dir:
        repo_dir = Path(tmp_dir) / "tinyasr"
        subprocess.run(["git", "clone", "--depth", "1", TINYASR_REPO_URL, str(repo_dir)], check=True)
        subprocess.run(
            [cargo, "rustc", "--release", "--features", "c-api", "--lib", "--crate-type", "cdylib"],
            cwd=str(repo_dir),
            check=True,
        )
        built = repo_dir / "target" / "release" / lib_filename
        if not built.exists() or built.stat().st_size <= 0:
            return False
        dest_dll.parent.mkdir(parents=True, exist_ok=True)
        part = dest_dll.with_suffix(dest_dll.suffix + ".part")
        try:
            shutil.copy2(built, part)
            os.replace(part, dest_dll)
        except Exception:
            if part.exists():
                part.unlink()
            raise
    return True


def ensure_tinyasr_dll(
    tinyasr_dir: Path,
    *,
    tinyasr_url: Optional[str] = None,
    tinyasr_sha256: Optional[str] = None,
    allow_unverified_dll: bool = False,
    build_tinyasr: bool = False,
) -> bool:
    """Цепочка поставки TinyASR (tinyasr.dll / libtinyasr.dylib): локальный -> URL+SHA-256 -> Cargo -> диагностика."""
    lib_filename = _expected_tinyasr_lib_filename()
    dest_dll = tinyasr_dir / lib_filename
    if dest_dll.exists() and dest_dll.stat().st_size > 0:
        print(f"Using existing {dest_dll}")
        return True

    url = tinyasr_url or os.environ.get("DICTO_TINYASR_DLL_URL", "").strip() or None
    sha = tinyasr_sha256 or os.environ.get("DICTO_TINYASR_DLL_SHA256", "").strip() or None
    if not url and not build_tinyasr:
        if sys.platform == "win32" and DEFAULT_TINYASR_DLL_URL and DEFAULT_TINYASR_DLL_SHA256:
            url = DEFAULT_TINYASR_DLL_URL
            sha = DEFAULT_TINYASR_DLL_SHA256
        elif sys.platform == "darwin":
            arch_key = "arm64" if std_platform.machine().lower() in ("arm64", "aarch64") else "x86_64"
            mac_rel = DEFAULT_TINYASR_MACOS_RELEASES.get(arch_key)
            if mac_rel:
                url, sha = mac_rel

    if url:
        if not sha and not allow_unverified_dll:
            print(
                f"ERROR: Downloading {lib_filename} requires --tinyasr-sha256 "
                "(or pass --allow-unverified-dll explicitly).",
                file=sys.stderr,
            )
            return False
        try:
            download_file_atomic(url, dest_dll, expected_sha256=sha)
            print(f"Downloaded {lib_filename} -> {dest_dll}")
            return True
        except Exception as exc:
            print(f"ERROR: Failed to download {lib_filename}: {exc}", file=sys.stderr)
            return False

    if build_tinyasr:
        try:
            if _try_build_tinyasr_from_source(dest_dll):
                print(f"Built {lib_filename} -> {dest_dll}")
                return True
        except Exception as exc:
            print(f"ERROR: Failed to build {lib_filename} from source: {exc}", file=sys.stderr)
            return False

    print(
        f"ERROR: {lib_filename} not found at {dest_dll}.\n"
        f"To install TinyASR without Rust:\n"
        f"  1. Place a prebuilt {lib_filename} into: {tinyasr_dir}\n"
        f"  2. Or rerun with: --tinyasr-url <URL> --tinyasr-sha256 <SHA256>\n"
        f"  3. Or install Rust and rerun with: --build-tinyasr (source: {TINYASR_REPO_URL})",
        file=sys.stderr,
    )
    return False


def ensure_tinyasr_weights(tinyasr_dir: Path) -> bool:
    model_path = tinyasr_dir / "en-ru-uk.tzf"
    vad_path = tinyasr_dir / "silero_vad.onnx"
    try:
        if not model_path.exists() or model_path.stat().st_size <= 0:
            download_file_atomic(TINYASR_WEIGHTS_GZ_URL, model_path, decompress_gzip=True)
        if not vad_path.exists() or vad_path.stat().st_size <= 0:
            download_file_atomic(SILERO_VAD_URL, vad_path)
        return True
    except Exception as exc:
        print(f"ERROR: Failed to download TinyASR weights: {exc}", file=sys.stderr)
        return False


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Dicto Windows Setup")
    parser.add_argument("--profile", choices=("auto", "lite", "full"), default="auto")
    parser.add_argument("--cuda", action="store_true", help="Force installing CUDA runtime extras")
    parser.add_argument("--engine", choices=("tinyasr", "whisper"), default=None)
    parser.add_argument("--whisper-model", default=DEFAULT_WHISPER_MODEL)
    parser.add_argument("--no-slm", action="store_true")
    parser.add_argument("--autostart", action="store_true")
    parser.add_argument("--context-menu", action="store_true")
    parser.add_argument("--tinyasr-url", default=None)
    parser.add_argument("--tinyasr-sha256", default=None)
    parser.add_argument("--allow-unverified-dll", action="store_true")
    parser.add_argument("--build-tinyasr", action="store_true")
    parser.add_argument("--tinyasr-dir", type=Path, default=None)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--skip-pip", action="store_true")
    parser.add_argument("--skip-downloads", action="store_true")
    parser.add_argument("--verify", action="store_true")
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        validate_requested_whisper_model(args.whisper_model)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    hw = probe_nvidia_smi()
    has_cuda = bool(hw is not None and hw.has_cuda)
    use_cuda = bool(has_cuda or args.cuda)
    profile = resolve_profile(args.profile, hw)
    if profile == "lite" and args.engine == "whisper":
        print(
            "ERROR: Profile 'lite' does not install Whisper. Use --profile full --engine whisper instead.",
            file=sys.stderr,
        )
        return 2
    print(f"Detected GPU: {hw.gpu_name if has_cuda and hw else 'CPU-only'}")
    print(f"Selected profile: {profile.upper()} (CUDA extras: {'yes' if (profile == 'full' and use_cuda) else 'no'})")

    plat = get_platform()
    data_dir = args.data_dir.resolve() if args.data_dir else plat.get_app_data_dir(PROJECT_ROOT)
    tinyasr_dir = args.tinyasr_dir.resolve() if args.tinyasr_dir else (PROJECT_ROOT / "models" / "tinyasr")

    if not args.skip_pip:
        python_exe = Path(sys.executable)
        for cmd in build_pip_commands(python_exe, profile, has_cuda=has_cuda, force_cuda=args.cuda, no_slm=args.no_slm):
            print("Running:", " ".join(cmd))
            proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), check=False)
            if proc.returncode != 0:
                print(f"ERROR: pip command failed with code {proc.returncode}", file=sys.stderr)
                return proc.returncode

    cfg_path = ensure_config_file(
        data_dir,
        profile=profile,
        engine=args.engine,
        has_cuda=use_cuda,
        no_slm=args.no_slm,
    )
    print(f"Config ready: {cfg_path}")

    needs_tinyasr = profile == "lite" or (args.engine == "tinyasr") or (args.engine is None and not use_cuda)
    if needs_tinyasr and not args.skip_downloads:
        if not ensure_tinyasr_dll(
            tinyasr_dir,
            tinyasr_url=args.tinyasr_url,
            tinyasr_sha256=args.tinyasr_sha256,
            allow_unverified_dll=args.allow_unverified_dll,
            build_tinyasr=args.build_tinyasr,
        ):
            return 1
        if not ensure_tinyasr_weights(tinyasr_dir):
            return 1

    if args.autostart:
        pythonw = Path(sys.executable).parent / "pythonw.exe"
        launcher = pythonw if pythonw.exists() else Path(sys.executable)
        plat.set_autostart(AUTOSTART_APP_NAME, f'"{launcher}" -m dicto', True)

    if args.context_menu:
        pythonw = Path(sys.executable).parent / "pythonw.exe"
        launcher = pythonw if pythonw.exists() else Path(sys.executable)
        plat.register_context_menu(launcher, PROJECT_ROOT / "whisper-transcribe.py")

    if args.verify:
        verify_cmd = [sys.executable, "-m", "dicto", "--check"]
        if args.data_dir:
            verify_cmd.extend(["--data-dir", str(data_dir)])
        proc = subprocess.run(verify_cmd, cwd=str(PROJECT_ROOT), check=False)
        return proc.returncode

    print("Setup complete. Run start_dicto.bat (or: python -m dicto) to start Dicto.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
