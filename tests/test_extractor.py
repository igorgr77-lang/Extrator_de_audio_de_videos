"""Testes automatizados para o módulo de extração de áudio."""

from __future__ import annotations

import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from extractor import (
    ExtractionCancelled,
    ExtractionError,
    ExtractionOptions,
    build_ffmpeg_command,
    compute_expected_duration,
    extract_audio,
    find_executable,
    format_duration,
    list_videos_in_folder,
    parse_timestamp,
    probe_video,
    resolve_output_path,
    validate_time_range,
)


class TestTimestampAndHelpers(unittest.TestCase):
    def test_parse_timestamp_valid(self) -> None:
        self.assertIsNone(parse_timestamp(""))
        self.assertIsNone(parse_timestamp("   "))
        self.assertAlmostEqual(parse_timestamp("45") or 0.0, 45.0)
        self.assertAlmostEqual(parse_timestamp("12.5") or 0.0, 12.5)
        self.assertAlmostEqual(parse_timestamp("12,5") or 0.0, 12.5)
        self.assertAlmostEqual(parse_timestamp("01:30") or 0.0, 90.0)
        self.assertAlmostEqual(parse_timestamp("01:02:03.5") or 0.0, 3723.5)

    def test_parse_timestamp_invalid(self) -> None:
        for bad in ("-5", "01:60", "1:2:3:4", "abc", "00:-10"):
            with self.assertRaises(ValueError):
                parse_timestamp(bad)

    def test_validate_time_range(self) -> None:
        validate_time_range(None, None)
        validate_time_range(5.0, None)
        validate_time_range(None, 10.0)
        validate_time_range(2.0, 8.0)

        with self.assertRaises(ValueError):
            validate_time_range(10.0, 10.0)
        with self.assertRaises(ValueError):
            validate_time_range(12.0, 5.0)
        with self.assertRaises(ValueError):
            validate_time_range(-1.0, 5.0)

    def test_format_duration(self) -> None:
        self.assertEqual(format_duration(None), "--:--")
        self.assertEqual(format_duration(65), "01:05")
        self.assertEqual(format_duration(3661), "01:01:01")

    def test_compute_expected_duration(self) -> None:
        self.assertAlmostEqual(compute_expected_duration(60.0, None, None) or 0.0, 60.0)
        self.assertAlmostEqual(compute_expected_duration(60.0, 10.0, None) or 0.0, 50.0)
        self.assertAlmostEqual(compute_expected_duration(60.0, 10.0, 25.0) or 0.0, 15.0)
        self.assertAlmostEqual(compute_expected_duration(20.0, 5.0, 40.0) or 0.0, 15.0)

    def test_resolve_output_path_unique_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "aula.mp4"
            video.write_bytes(b"")

            first = resolve_output_path(video, "MP3", overwrite=False)
            self.assertEqual(first, root / "aula.mp3")
            first.write_bytes(b"existing")

            second = resolve_output_path(video, "MP3", overwrite=False)
            self.assertEqual(second, root / "aula_1.mp3")

            overwritten = resolve_output_path(video, "MP3", overwrite=True)
            self.assertEqual(overwritten, root / "aula.mp3")

    def test_build_ffmpeg_command_lossless_and_trimmed(self) -> None:
        opts = ExtractionOptions(
            audio_format="WAV",
            bitrate="320k",
            start_time=5.0,
            end_time=15.0,
        )
        cmd = build_ffmpeg_command(Path("in.mp4"), Path("out.wav"), opts, "ffmpeg")
        self.assertIn("-ss", cmd)
        self.assertIn("5.000", cmd)
        self.assertIn("-t", cmd)
        self.assertIn("10.000", cmd)
        self.assertIn("pcm_s16le", cmd)
        self.assertNotIn("-b:a", cmd)

    def test_list_videos_in_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "sub"
            sub.mkdir()
            (root / "a.mp4").write_bytes(b"")
            (root / "notes.txt").write_text("hi", encoding="utf-8")
            (sub / "b.mkv").write_bytes(b"")

            flat = list_videos_in_folder(root, recursive=False)
            self.assertEqual([p.name for p in flat], ["a.mp4"])

            rec = list_videos_in_folder(root, recursive=True)
            self.assertEqual([p.name for p in rec], ["a.mp4", "b.mkv"])


class TestRealFFmpegExtraction(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ffmpeg = find_executable("ffmpeg")
        cls.ffprobe = find_executable("ffprobe")
        if not cls.ffmpeg:
            raise unittest.SkipTest("FFmpeg não disponível para testes de integração.")

        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp_dir.name)
        cls.sample_video = cls.base / "sample.mp4"
        cls.silent_video = cls.base / "silent.mp4"

        # Gera vídeo sintético de 4 segundos com vídeo + áudio senoidal 440Hz
        subprocess.run(
            [
                cls.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=160x120:d=4",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=4",
                "-c:v",
                "mpeg4",
                "-c:a",
                "aac",
                "-shortest",
                str(cls.sample_video),
            ],
            check=True,
        )

        # Gera vídeo sintético sem trilha de áudio
        subprocess.run(
            [
                cls.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=160x120:d=2",
                "-c:v",
                "mpeg4",
                str(cls.silent_video),
            ],
            check=True,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        if hasattr(cls, "tmp_dir"):
            cls.tmp_dir.cleanup()

    def test_probe_video(self) -> None:
        info = probe_video(self.sample_video, ffprobe_path=self.ffprobe)
        self.assertTrue(info.has_audio)
        self.assertIsNotNone(info.duration)
        assert info.duration is not None
        self.assertAlmostEqual(info.duration, 4.0, delta=0.5)

        silent_info = probe_video(self.silent_video, ffprobe_path=self.ffprobe)
        self.assertFalse(silent_info.has_audio)

    def test_extract_mp3_full(self) -> None:
        out_dir = self.base / "out_mp3"
        progress_values: list[float] = []
        out_path = extract_audio(
            self.sample_video,
            ExtractionOptions(audio_format="MP3", bitrate="192k", output_dir=out_dir),
            ffmpeg_path=self.ffmpeg,
            ffprobe_path=self.ffprobe,
            progress_callback=progress_values.append,
        )
        self.assertTrue(out_path.is_file())
        self.assertEqual(out_path.suffix, ".mp3")
        self.assertGreater(out_path.stat().st_size, 1000)
        self.assertTrue(progress_values)
        self.assertEqual(progress_values[-1], 1.0)

        out_info = probe_video(out_path, ffprobe_path=self.ffprobe)
        self.assertTrue(out_info.has_audio)
        self.assertAlmostEqual(out_info.duration or 0.0, 4.0, delta=0.5)

    def test_extract_wav_trimmed(self) -> None:
        out_dir = self.base / "out_wav"
        out_path = extract_audio(
            self.sample_video,
            ExtractionOptions(
                audio_format="WAV",
                output_dir=out_dir,
                start_time=1.0,
                end_time=3.0,
            ),
            ffmpeg_path=self.ffmpeg,
            ffprobe_path=self.ffprobe,
        )
        self.assertTrue(out_path.is_file())
        self.assertEqual(out_path.suffix, ".wav")
        out_info = probe_video(out_path, ffprobe_path=self.ffprobe)
        self.assertAlmostEqual(out_info.duration or 0.0, 2.0, delta=0.3)

    def test_silent_video_raises_error(self) -> None:
        with self.assertRaises(ExtractionError):
            extract_audio(
                self.silent_video,
                ExtractionOptions(audio_format="MP3", output_dir=self.base / "out_err"),
                ffmpeg_path=self.ffmpeg,
                ffprobe_path=self.ffprobe,
            )

    def test_cancelled_extraction_cleans_up(self) -> None:
        cancel = threading.Event()
        cancel.set()
        out_dir = self.base / "out_cancel"
        with self.assertRaises(ExtractionCancelled):
            extract_audio(
                self.sample_video,
                ExtractionOptions(audio_format="MP3", output_dir=out_dir),
                ffmpeg_path=self.ffmpeg,
                ffprobe_path=self.ffprobe,
                cancel_event=cancel,
            )
        self.assertFalse((out_dir / "sample.mp3").exists())


if __name__ == "__main__":
    unittest.main()
