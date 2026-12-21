"""実際のffmpegを使うAudioNormalizePPの統合テスト."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

# CIではffmpegの欠落をスキップではなく失敗として検出する
pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None and "CI" not in os.environ,
    reason="ffmpegがインストールされていません",
)

# ffmpeg-normalizeの既定のターゲットレベル(LUFS)
DEFAULT_TARGET_LEVEL = -23.0


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        args, check=True, capture_output=True, encoding="utf-8", errors="replace"
    )


def _measure_loudness(path: Path) -> float:
    """統合ラウドネス(LUFS)を測定する"""
    result = _run(
        "ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"
    )
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", result.stderr)[-1])


def _probe(path: Path) -> dict:
    result = _run(
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json",
        str(path),
    )  # fmt: skip
    return json.loads(result.stdout)


@pytest.fixture()
def make_audio(tmp_path: Path):
    """ターゲットレベルより小さい音量の音声ファイルを生成するファクトリフィクスチャ"""

    def _factory(name: str, encoder: str) -> Path:
        path = tmp_path / name
        _run(
            "ffmpeg", "-f", "lavfi", "-i", "sine=frequency=440:duration=3,volume=-20dB",
            "-ar", "48000", "-c:a", encoder, str(path),
        )  # fmt: skip
        return path

    return _factory


class TestCodecInference:
    """infoのacodecがファイルの実体と異なっていても正規化できること"""

    @pytest.mark.parametrize(
        ("name", "encoder", "acodec", "expected_codec"),
        [
            pytest.param("a.m4a", "aac", "mp4a.40.2", "aac", id="rfc6381"),
            pytest.param("a.mp3", "libmp3lame", "opus", "mp3", id="extracted"),
        ],
    )
    def test_normalized_with_codec_of_actual_file(
        self,
        make_pp,
        make_audio,
        *,
        name: str,
        encoder: str,
        acodec: str,
        expected_codec: str,
    ) -> None:
        """ファイルの実際のコーデックを維持してターゲットレベルに正規化されること"""
        path = make_audio(name, encoder)
        info = {"filepath": str(path), "ext": path.suffix[1:], "acodec": acodec}

        make_pp().run(info)

        assert _probe(path)["streams"][0]["codec_name"] == expected_codec
        assert _measure_loudness(path) == pytest.approx(DEFAULT_TARGET_LEVEL, abs=1.0)


class TestOriginalFilePreserved:
    """正規化結果が得られない場合に元ファイルが失われないこと"""

    def test_encode_failure_keeps_original(self, make_pp, make_audio) -> None:
        """エンコードに失敗した場合に元ファイルが保持され、警告が出ること"""
        path = make_audio("a.mp3", "libmp3lame")
        original = path.read_bytes()
        pp = make_pp(audio_codec="no_such_encoder")

        pp.run({"filepath": str(path), "ext": "mp3", "acodec": "mp3"})

        assert path.read_bytes() == original
        pp.report_warning.assert_called_once()
        assert "no_such_encoder" in pp.report_warning.call_args.args[0]
        assert list(path.parent.iterdir()) == [path]

    def test_dry_run_keeps_original(self, make_pp, make_audio) -> None:
        """dry_runの場合に元ファイルが変更されないこと"""
        path = make_audio("a.mp3", "libmp3lame")
        original = path.read_bytes()

        make_pp(ppa_args=["-n"]).run({
            "filepath": str(path),
            "ext": "mp3",
            "acodec": "mp3",
        })

        assert path.read_bytes() == original

    def test_dry_run_not_reported_as_completed(self, make_pp, make_audio) -> None:
        """dry_run の場合に完了ではなくドライランであることが表示されること"""
        path = make_audio("a.mp3", "libmp3lame")
        pp = make_pp(ppa_args=["-n"])

        pp.run({"filepath": str(path), "ext": "mp3", "acodec": "mp3"})

        messages = [call.args[0] for call in pp.to_screen.call_args_list]
        assert "ドライラン" in messages[-1]
        assert not any("完了" in message for message in messages)

    def test_replaygain_tags_original(self, make_pp, make_audio) -> None:
        """replaygainの場合に音声を保持したままタグが書き込まれること"""
        path = make_audio("a.mp3", "libmp3lame")
        loudness = _measure_loudness(path)

        make_pp(replaygain="true").run({
            "filepath": str(path),
            "ext": "mp3",
            "acodec": "mp3",
        })

        tags = {key.lower() for key in _probe(path)["format"].get("tags", {})}
        assert "replaygain_track_gain" in tags
        assert _measure_loudness(path) == pytest.approx(loudness, abs=0.1)


class TestFileAttributes:
    """正規化後も元ファイルの属性が引き継がれること"""

    @pytest.mark.skipif(os.name == "nt", reason="POSIX のファイル権限を対象とする")
    def test_file_mode_preserved(self, make_pp, make_audio) -> None:
        """元ファイルの権限が維持されること"""
        path = make_audio("a.mp3", "libmp3lame")
        path.chmod(0o644)

        make_pp().run({"filepath": str(path), "ext": "mp3", "acodec": "mp3"})

        assert path.stat().st_mode & 0o777 == 0o644
