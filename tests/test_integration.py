"""実際のffmpegを使うAudioNormalizePPの統合テスト."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import mutagen
import pytest
from mutagen.flac import Picture
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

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

    def _factory(name: str, encoder: str, sample_rate: int = 48000) -> Path:
        path = tmp_path / name
        _run(
            "ffmpeg", "-f", "lavfi", "-i", "sine=frequency=440:duration=3,volume=-20dB",
            "-ar", str(sample_rate), "-c:a", encoder, str(path),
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


class TestSampleRateInference:
    """サンプルレートがファイルの実体に合わせて決まること"""

    @pytest.mark.parametrize("asr", [{}, {"asr": 48000}], ids=["missing", "different"])
    def test_sample_rate_of_actual_file_kept(self, make_pp, make_audio, asr) -> None:
        """asr が欠けているか実体と異なる場合に元のサンプルレートを維持すること"""
        path = make_audio("a.mp3", "libmp3lame", 44100)

        make_pp().run({"filepath": str(path), "ext": "mp3", "acodec": "mp3", **asr})

        assert _probe(path)["streams"][0]["sample_rate"] == "44100"
        assert _measure_loudness(path) == pytest.approx(DEFAULT_TARGET_LEVEL, abs=1.0)

    def test_extracted_opus_normalized(self, make_pp, make_audio) -> None:
        """抽出前の asr が opus で使えない値の場合にも正規化されること"""
        path = make_audio("a.opus", "libopus")

        make_pp().run({
            "filepath": str(path),
            "ext": "opus",
            "acodec": "mp4a.40.2",
            "asr": 44100,
        })

        assert _measure_loudness(path) == pytest.approx(DEFAULT_TARGET_LEVEL, abs=1.0)

    def test_sample_rate_with_unit_applied(self, make_pp, make_audio) -> None:
        """単位付きで指定したサンプルレートに変換されること"""
        path = make_audio("a.mp3", "libmp3lame")

        make_pp(["-ar", "44.1k"]).run({"filepath": str(path), "ext": "mp3"})

        assert _probe(path)["streams"][0]["sample_rate"] == "44100"


class TestExtraOptions:
    """ffmpeg の追加オプションが反映されること"""

    def test_extra_output_options_applied(self, make_pp, make_audio) -> None:
        """-e で指定した出力オプションが正規化後のファイルに反映されること"""
        path = make_audio("a.mp3", "libmp3lame")

        make_pp(["-e", "-metadata 'artist=a b'"]).run({
            "filepath": str(path),
            "ext": "mp3",
        })

        assert _probe(path)["format"]["tags"]["artist"] == "a b"


class TestFfmpegLocation:
    """yt-dlp の --ffmpeg-location が正規化にも使われること"""

    @pytest.mark.parametrize("as_file", [False, True], ids=["directory", "file"])
    def test_ffmpeg_outside_path_used(
        self, make_pp, make_audio, monkeypatch, *, as_file: bool
    ) -> None:
        """PATH に ffmpeg がなくても指定した場所の ffmpeg で正規化されること"""
        path = make_audio("a.mp3", "libmp3lame")
        loudness = _measure_loudness(path)
        ffmpeg = Path(shutil.which("ffmpeg"))
        location = ffmpeg if as_file else ffmpeg.parent
        pp = make_pp()
        pp.set_downloader(MagicMock(params={"ffmpeg_location": str(location)}))

        with monkeypatch.context() as m:
            m.setenv("PATH", str(path.parent))
            m.delenv("FFMPEG_PATH", raising=False)
            pp.run({"filepath": str(path), "ext": "mp3", "acodec": "mp3"})
            assert "FFMPEG_PATH" not in os.environ

        pp.report_warning.assert_not_called()
        assert _measure_loudness(path) != pytest.approx(loudness, abs=1.0)

    def test_exe_extension_completed(self, make_pp, tmp_path: Path) -> None:
        """yt-dlp が拡張子のないパスを返した場合に .exe のファイルが使われること"""
        executable = tmp_path / "ffmpeg.exe"
        executable.touch()

        with (
            patch.object(FFmpegPostProcessor, "executable", str(tmp_path / "ffmpeg")),
            make_pp()._ffmpeg_location_env(),
        ):
            assert os.environ["FFMPEG_PATH"] == str(executable)

    def test_existing_environment_restored(
        self, make_pp, make_audio, monkeypatch
    ) -> None:
        """利用者が設定した環境変数 FFMPEG_PATH が処理後に元の値へ戻ること"""
        path = make_audio("a.mp3", "libmp3lame")
        ffmpeg = Path(shutil.which("ffmpeg"))
        monkeypatch.setenv("FFMPEG_PATH", "no_such_ffmpeg")
        pp = make_pp()
        pp.set_downloader(MagicMock(params={"ffmpeg_location": str(ffmpeg.parent)}))

        pp.run({"filepath": str(path), "ext": "mp3", "acodec": "mp3"})

        pp.report_warning.assert_not_called()
        assert os.environ["FFMPEG_PATH"] == "no_such_ffmpeg"


class TestOggCover:
    """Ogg 系の形式でカバー画像が引き継がれること"""

    @pytest.fixture()
    def make_covered_audio(self, tmp_path: Path, make_audio):
        """カバー画像を埋め込んだ音声ファイルを生成するファクトリフィクスチャ"""

        def _factory(name: str, encoder: str) -> tuple[Path, list[str]]:
            image = tmp_path / "cover.png"
            _run(
                "ffmpeg", "-f", "lavfi", "-i", "color=red:size=16x16",
                "-frames:v", "1", str(image),
            )  # fmt: skip
            picture = Picture()
            picture.type = 3
            picture.mime = "image/png"
            picture.data = image.read_bytes()
            path = make_audio(name, encoder)
            audio = mutagen.File(path)
            audio["metadata_block_picture"] = base64.b64encode(picture.write()).decode()
            audio.save()
            return path, audio["metadata_block_picture"]

        return _factory

    @pytest.mark.parametrize(
        ("name", "encoder"), [("a.opus", "libopus"), ("a.ogg", "libvorbis")]
    )
    def test_cover_kept(
        self, make_pp, make_covered_audio, *, name: str, encoder: str
    ) -> None:
        """正規化後もカバー画像が残ること"""
        path, cover = make_covered_audio(name, encoder)

        make_pp().run({"filepath": str(path), "ext": path.suffix[1:]})

        assert mutagen.File(path).get("metadata_block_picture") == cover
        assert _measure_loudness(path) == pytest.approx(DEFAULT_TARGET_LEVEL, abs=1.0)

    def test_cover_removed_when_video_disabled(
        self, make_pp, make_covered_audio
    ) -> None:
        """映像の無効化を指定した場合にカバー画像が除かれること"""
        path, _ = make_covered_audio("a.opus", "libopus")

        make_pp(["-vn"]).run({"filepath": str(path), "ext": "opus"})

        assert "metadata_block_picture" not in mutagen.File(path)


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

    def test_skipped_file_not_reported_as_completed(self, make_pp, make_audio) -> None:
        """threshold により省略された場合に完了ではなく省略と表示されること"""
        path = make_audio("a.mp3", "libmp3lame")
        original = path.read_bytes()
        pp = make_pp(["--threshold", "50"])

        pp.run({"filepath": str(path), "ext": "mp3", "acodec": "mp3"})

        messages = [call.args[0] for call in pp.to_screen.call_args_list]
        assert "省略" in messages[-1]
        assert not any("完了" in message for message in messages)
        assert path.read_bytes() == original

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

    def test_normalized_when_mode_cannot_be_changed(self, make_pp, make_audio) -> None:
        """権限を変更できないファイルシステムでも正規化されること"""
        path = make_audio("a.mp3", "libmp3lame")
        pp = make_pp()

        with patch.object(Path, "chmod", side_effect=PermissionError):
            pp.run({"filepath": str(path), "ext": "mp3", "acodec": "mp3"})

        pp.report_warning.assert_not_called()
        assert _measure_loudness(path) == pytest.approx(DEFAULT_TARGET_LEVEL, abs=1.0)
