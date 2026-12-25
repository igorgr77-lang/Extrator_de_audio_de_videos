"""Módulo principal de extração de áudio de vídeos usando FFmpeg."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

VIDEO_EXTENSIONS: tuple[str, ...] = (
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".wmv",
    ".flv",
    ".webm",
    ".m4v",
    ".mpeg",
    ".mpg",
    ".3gp",
    ".ts",
    ".mts",
    ".m2ts",
)

AUDIO_FORMATS: dict[str, dict[str, object]] = {
    "MP3": {
        "ext": ".mp3",
        "codec": "libmp3lame",
        "lossless": False,
        "extra_args": [],
    },
    "M4A": {
        "ext": ".m4a",
        "codec": "aac",
        "lossless": False,
        "extra_args": ["-movflags", "+faststart"],
    },
    "AAC": {
        "ext": ".aac",
        "codec": "aac",
        "lossless": False,
        "extra_args": [],
    },
    "WAV": {
        "ext": ".wav",
        "codec": "pcm_s16le",
        "lossless": True,
        "extra_args": [],
    },
    "FLAC": {
        "ext": ".flac",
        "codec": "flac",
        "lossless": True,
        "extra_args": [],
    },
    "OGG": {
        "ext": ".ogg",
        "codec": "libvorbis",
        "lossless": False,
        "extra_args": [],
    },
}

BITRATE_OPTIONS: tuple[str, ...] = ("128k", "192k", "256k", "320k")

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ExtractionError(RuntimeError):
    """Erro durante a inspeção ou extração de áudio."""


class ExtractionCancelled(RuntimeError):
    """Extração cancelada pelo usuário."""


@dataclass(frozen=True)
class VideoInfo:
    """Metadados básicos de um arquivo de vídeo."""

    path: Path
    duration: Optional[float]
    has_audio: bool
    audio_codec: Optional[str] = None


@dataclass(frozen=True)
class ExtractionOptions:
    """Configurações de extração de áudio."""

    audio_format: str = "MP3"
    bitrate: str = "192k"
    output_dir: Optional[Path] = None  # None = mesma pasta do vídeo
    start_time: Optional[float] = None  # segundos
    end_time: Optional[float] = None  # segundos
    overwrite: bool = False


def find_executable(name: str) -> Optional[str]:
    """Localiza o executável (ffmpeg/ffprobe) no PATH ou em caminhos comuns do Windows."""
    found = shutil.which(name)
    if found:
        return found

    if os.name == "nt":
        exe_name = f"{name}.exe"
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        winget_root = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            for match in winget_root.rglob(exe_name):
                if match.is_file():
                    return str(match)

        for candidate in (
            Path(r"C:\ffmpeg\bin") / exe_name,
            Path(r"C:\Program Files\ffmpeg\bin") / exe_name,
        ):
            if candidate.is_file():
                return str(candidate)

    return None


def parse_timestamp(value: str) -> Optional[float]:
    """Converte texto de tempo ('SS', 'MM:SS', 'HH:MM:SS', com decimais opcionais) para segundos.

    Retorna None para string vazia ou apenas espaços.
    Lança ValueError para formatos inválidos.
    """
    text = value.strip()
    if not text:
        return None

    # Aceita segundos diretos (ex: "90" ou "12.5" ou "12,5")
    normalized = text.replace(",", ".")
    if ":" not in normalized:
        try:
            seconds = float(normalized)
        except ValueError as exc:
            raise ValueError(
                f"Tempo inválido: '{value}'. Use HH:MM:SS, MM:SS ou segundos."
            ) from exc
        if seconds < 0:
            raise ValueError("O tempo não pode ser negativo.")
        return seconds

    parts = normalized.split(":")
    if len(parts) not in (2, 3):
        raise ValueError(
            f"Tempo inválido: '{value}'. Use HH:MM:SS, MM:SS ou segundos."
        )

    try:
        if len(parts) == 2:
            hours = 0
            minutes = int(parts[0])
            seconds = float(parts[1])
        else:
            hours = int(parts[0])
            minutes = int(parts[1])
            seconds = float(parts[2])
    except ValueError as exc:
        raise ValueError(
            f"Tempo inválido: '{value}'. Use HH:MM:SS, MM:SS ou segundos."
        ) from exc

    if hours < 0 or minutes < 0 or seconds < 0:
        raise ValueError("O tempo não pode conter valores negativos.")
    if minutes >= 60 or seconds >= 60:
        raise ValueError("Minutos e segundos devem ser menores que 60.")

    return hours * 3600 + minutes * 60 + seconds


def format_duration(seconds: Optional[float]) -> str:
    """Formata uma duração em segundos como HH:MM:SS ou MM:SS."""
    if seconds is None or seconds < 0:
        return "--:--"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def validate_time_range(
    start_time: Optional[float], end_time: Optional[float]
) -> None:
    """Valida se o intervalo de recorte é consistente."""
    if start_time is not None and start_time < 0:
        raise ValueError("O tempo de início não pode ser negativo.")
    if end_time is not None and end_time <= 0:
        raise ValueError("O tempo de fim deve ser maior que zero.")
    if start_time is not None and end_time is not None and end_time <= start_time:
        raise ValueError("O tempo de fim deve ser maior que o tempo de início.")


def list_videos_in_folder(folder: Path, recursive: bool = False) -> list[Path]:
    """Retorna os arquivos de vídeo encontrados em uma pasta, ordenados por nome."""
    if not folder.is_dir():
        return []
    iterator = folder.rglob("*") if recursive else folder.iterdir()
    videos = [
        p
        for p in iterator
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    ]
    return sorted(videos, key=lambda p: str(p).lower())


def probe_video(video_path: Path, ffprobe_path: Optional[str] = None) -> VideoInfo:
    """Inspeciona o vídeo usando ffprobe para obter duração e presença de áudio."""
    ffprobe = ffprobe_path or find_executable("ffprobe")
    if not ffprobe:
        return VideoInfo(path=video_path, duration=None, has_audio=True)

    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,codec_name",
        "-of",
        "json",
        str(video_path),
    ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_CREATE_NO_WINDOW,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return VideoInfo(path=video_path, duration=None, has_audio=True)

    if completed.returncode != 0:
        return VideoInfo(path=video_path, duration=None, has_audio=True)

    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return VideoInfo(path=video_path, duration=None, has_audio=True)

    duration: Optional[float] = None
    raw_duration = payload.get("format", {}).get("duration")
    if raw_duration is not None:
        try:
            duration = float(raw_duration)
        except (TypeError, ValueError):
            duration = None

    streams = payload.get("streams", [])
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    has_audio = len(audio_streams) > 0
    audio_codec = audio_streams[0].get("codec_name") if has_audio else None

    return VideoInfo(
        path=video_path,
        duration=duration,
        has_audio=has_audio,
        audio_codec=audio_codec,
    )


def resolve_output_path(
    video_path: Path,
    audio_format: str,
    output_dir: Optional[Path] = None,
    overwrite: bool = False,
) -> Path:
    """Calcula o caminho de saída evitando sobrescrever arquivos quando overwrite=False."""
    fmt_key = audio_format.upper()
    if fmt_key not in AUDIO_FORMATS:
        raise ValueError(f"Formato de áudio não suportado: {audio_format}")

    ext = str(AUDIO_FORMATS[fmt_key]["ext"])
    target_dir = output_dir if output_dir is not None else video_path.parent
    base_name = video_path.stem
    candidate = target_dir / f"{base_name}{ext}"

    if overwrite or not candidate.exists():
        return candidate

    counter = 1
    while True:
        numbered = target_dir / f"{base_name}_{counter}{ext}"
        if not numbered.exists():
            return numbered
        counter += 1


def build_ffmpeg_command(
    input_path: Path,
    output_path: Path,
    options: ExtractionOptions,
    ffmpeg_path: str,
) -> list[str]:
    """Monta o comando FFmpeg para extração de áudio com progresso estruturado."""
    fmt_key = options.audio_format.upper()
    if fmt_key not in AUDIO_FORMATS:
        raise ValueError(f"Formato de áudio não suportado: {options.audio_format}")

    validate_time_range(options.start_time, options.end_time)
    fmt = AUDIO_FORMATS[fmt_key]

    cmd: list[str] = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-progress",
        "pipe:1",
        "-y",
    ]

    if options.start_time is not None:
        cmd.extend(["-ss", f"{options.start_time:.3f}"])

    cmd.extend(["-i", str(input_path)])

    if options.end_time is not None:
        if options.start_time is not None:
            clip_duration = options.end_time - options.start_time
            cmd.extend(["-t", f"{clip_duration:.3f}"])
        else:
            cmd.extend(["-to", f"{options.end_time:.3f}"])

    cmd.extend(["-vn", "-c:a", str(fmt["codec"])])

    if not bool(fmt["lossless"]):
        cmd.extend(["-b:a", options.bitrate])

    extra_args = fmt["extra_args"]
    if isinstance(extra_args, list):
        cmd.extend(extra_args)

    cmd.append(str(output_path))
    return cmd


def compute_expected_duration(
    video_duration: Optional[float],
    start_time: Optional[float],
    end_time: Optional[float],
) -> Optional[float]:
    """Estima a duração esperada do áudio final para cálculo preciso da barra de progresso."""
    start = start_time or 0.0
    if end_time is not None:
        if video_duration is not None:
            effective_end = min(end_time, video_duration)
        else:
            effective_end = end_time
        return max(0.0, effective_end - start)

    if video_duration is not None:
        return max(0.0, video_duration - start)

    return None


def extract_audio(
    video_path: Path,
    options: ExtractionOptions,
    *,
    ffmpeg_path: Optional[str] = None,
    ffprobe_path: Optional[str] = None,
    video_duration: Optional[float] = None,
    progress_callback: Optional[Callable[[float], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    """Extrai o áudio de um único vídeo, reportando progresso de 0.0 a 1.0."""
    ffmpeg = ffmpeg_path or find_executable("ffmpeg")
    if not ffmpeg:
        raise ExtractionError(
            "FFmpeg não encontrado no sistema. Instale o FFmpeg para usar este programa."
        )

    if not video_path.is_file():
        raise ExtractionError(f"Arquivo não encontrado: {video_path}")

    validate_time_range(options.start_time, options.end_time)

    # Verifica se há faixa de áudio e obtém duração se ainda não conhecida
    if video_duration is None:
        info = probe_video(video_path, ffprobe_path=ffprobe_path)
        if not info.has_audio:
            raise ExtractionError("Este vídeo não possui faixa de áudio.")
        video_duration = info.duration

    if (
        video_duration is not None
        and options.start_time is not None
        and options.start_time >= video_duration
    ):
        raise ExtractionError(
            f"O tempo de início ({format_duration(options.start_time)}) "
            f"é maior ou igual à duração do vídeo ({format_duration(video_duration)})."
        )

    target_dir = options.output_dir if options.output_dir is not None else video_path.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    output_path = resolve_output_path(
        video_path=video_path,
        audio_format=options.audio_format,
        output_dir=options.output_dir,
        overwrite=options.overwrite,
    )

    cmd = build_ffmpeg_command(video_path, output_path, options, ffmpeg)
    expected_duration = compute_expected_duration(
        video_duration, options.start_time, options.end_time
    )

    stderr_lines: list[str] = []
    time_pattern = re.compile(r"^out_time_us=(\d+)$")
    cancelled = False

    with subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_CREATE_NO_WINDOW,
    ) as process:
        def _drain_stderr() -> None:
            assert process.stderr is not None
            for err_line in process.stderr:
                stderr_lines.append(err_line)

        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()

        try:
            assert process.stdout is not None
            for raw_line in process.stdout:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    break

                line = raw_line.strip()
                match = time_pattern.match(line)
                if match and expected_duration and expected_duration > 0:
                    out_seconds = int(match.group(1)) / 1_000_000.0
                    ratio = min(max(out_seconds / expected_duration, 0.0), 0.99)
                    if progress_callback:
                        progress_callback(ratio)
                elif line == "progress=end" and progress_callback:
                    progress_callback(1.0)

            process.wait()
            stderr_thread.join(timeout=2)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            stderr_thread.join(timeout=2)

        returncode = process.returncode

    if cancelled or (cancel_event is not None and cancel_event.is_set()):
        if output_path.exists():
            try:
                output_path.unlink()
            except OSError:
                pass
        raise ExtractionCancelled("Extração cancelada pelo usuário.")

    if returncode != 0:
        if output_path.exists():
            try:
                output_path.unlink()
            except OSError:
                pass
        detail = "".join(stderr_lines).strip()
        raise ExtractionError(detail or f"FFmpeg falhou com código {returncode}.")

    if progress_callback:
        progress_callback(1.0)

    return output_path
