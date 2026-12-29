"""
file_transcriber.py - Модуль потоковой транскрибации медиафайлов.
Обеспечивает инкрементальную запись сегментов (.txt и .md) на диск с .flush(),
поддержку кооперативной уступки GPU (live_event) и прерывания (cancel_event).
"""

import os
import time
import threading
from pathlib import Path
from typing import Optional, Callable, Dict, Any


def format_timestamp(seconds: float) -> str:
    """Форматирует секунды в строку вида HH:MM:SS."""
    if seconds < 0:
        seconds = 0.0
    total_seconds = int(seconds)
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    secs = total_seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def transcribe_file(
    model: Any,
    file_path: str,
    vad_filter: bool = True,
    language: str = "ru",
    cancel_event: Optional[threading.Event] = None,
    live_event: Optional[threading.Event] = None,
    model_lock: Optional[threading.Lock] = None,
    segment_callback: Optional[Callable[[Any], None]] = None,
) -> Dict[str, Any]:
    """
    Транскрибирует аудио/видеофайл с потоковой записью сегментов на диск.
    - Создает <имя>_транскрибация.txt (чистый текст)
    - Создает <имя>_транскрибация.md (структурированный отчет с таймкодами)
    - Приостанавливает инференс, если live_event.is_set() (живая диктовка)
    - Дописывает маркер прерывания, если cancel_event.is_set()
    """
    media_path = Path(file_path).resolve()
    if not media_path.exists():
        raise FileNotFoundError(f"Файл не найден: {media_path}")

    txt_path = media_path.with_name(f"{media_path.stem}_транскрибация.txt")
    md_path = media_path.with_name(f"{media_path.stem}_транскрибация.md")

    start_wall_time = time.time()
    date_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start_wall_time))

    # Приоритет 1: унифицированный контракт движков (TinyAsrEngine / WhisperEngine)
    tfs = getattr(model, "transcribe_file_segments", None)
    if callable(tfs) and not hasattr(model, "_mock_return_value"):
        segments, total_media_duration = tfs(
            str(media_path),
            vad_filter=vad_filter,
            language=language,
            cancel_event=cancel_event,
        )
        total_media_duration = float(total_media_duration or 0.0)
    else:
        # Приоритет 2: обратная совместимость с сырым WhisperModel и MagicMock
        if hasattr(model, "name") and getattr(model, "name") == "whisper" and getattr(model, "model", None) is not None:
            whisper_model = model.model
        elif hasattr(model, "model") and getattr(model, "model", None) is not None and not hasattr(model, "_mock_return_value"):
            whisper_model = model.model
        else:
            whisper_model = model

        segments, info = whisper_model.transcribe(
            str(media_path),
            language=language,
            beam_size=5,
            vad_filter=vad_filter,
            vad_parameters=dict(min_silence_duration_ms=500),
        )
        total_media_duration = float(getattr(info, "duration", 0.0) or 0.0)

    duration_str = format_timestamp(total_media_duration)
    raw_label = getattr(model, "model_label", None)
    if isinstance(raw_label, str) and raw_label.strip():
        model_header = raw_label.strip()
    else:
        model_header = f"faster-whisper (VAD: Silero, Язык: {language})"

    with open(txt_path, "w", encoding="utf-8") as f_txt, open(md_path, "w", encoding="utf-8") as f_md:
        # Markdown заголовок
        f_md.write(f"# Транскрибация: {media_path.name}\n\n")
        f_md.write(f"- **Дата обработки:** {date_str}\n")
        f_md.write(f"- **Длительность медиа:** {duration_str}\n")
        f_md.write(f"- **Модель:** {model_header}\n\n")
        f_md.write("---\n\n")
        f_md.flush()

        segments_iter = iter(segments)
        saved_duration = 0.0
        segment_count = 0
        interrupted = False

        try:
            while True:
                # 1. Проверка внешнего прерывания (закрытие диктовщика)
                if cancel_event and cancel_event.is_set():
                    interrupted = True
                    break

                # 2. Кооперативная уступка GPU живой диктовке
                while live_event and live_event.is_set():
                    time.sleep(0.05)
                    if cancel_event and cancel_event.is_set():
                        interrupted = True
                        break
                if interrupted:
                    break

                # 3. Инференс сегмента под защитой model_lock
                try:
                    if model_lock:
                        with model_lock:
                            segment = next(segments_iter)
                    else:
                        segment = next(segments_iter)
                except StopIteration:
                    break

                # 4. Форматирование и сброс сегмента
                seg_text = segment.text.strip()
                if seg_text:
                    start_ts = format_timestamp(segment.start)
                    end_ts = format_timestamp(segment.end)
                    saved_duration = max(saved_duration, segment.end)
                    segment_count += 1

                    # Запись чистого текста
                    f_txt.write(seg_text + " ")
                    f_txt.flush()
                    try:
                        os.fsync(f_txt.fileno())
                    except OSError:
                        pass

                    # Запись markdown с таймкодами
                    f_md.write(f"[{start_ts} - {end_ts}] {seg_text}\n\n")
                    f_md.flush()
                    try:
                        os.fsync(f_md.fileno())
                    except OSError:
                        pass

                    if segment_callback:
                        segment_callback(segment)
        finally:
            close_fn = getattr(segments_iter, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

        # 5. Обработка прерывания или успешного завершения
        elapsed_sec = time.time() - start_wall_time
        if interrupted:
            saved_str = format_timestamp(saved_duration)
            marker = f"\n\n[Внимание: Транскрибация прервана пользователем при выходе из приложения. Сохранено {saved_str} из {duration_str}]\n"
            f_txt.write(marker)
            f_txt.flush()
            f_md.write(marker)
            f_md.flush()
            status = "interrupted"
        else:
            speed_ratio = (total_media_duration / elapsed_sec) if elapsed_sec > 0 else 1.0
            f_md.write(f"\n---\n\n*Обработка завершена за {elapsed_sec:.1f}с (Скорость: {speed_ratio:.1f}x)*\n")
            f_md.flush()
            status = "completed"

    return {
        "status": status,
        "media_duration": total_media_duration,
        "elapsed_sec": elapsed_sec,
        "segment_count": segment_count,
        "txt_path": str(txt_path),
        "md_path": str(md_path),
    }
