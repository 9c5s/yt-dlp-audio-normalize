"""ffmpeg-normalizeで音量を正規化するyt-dlp PostProcessorプラグイン

使用方法:
    --use-postprocessor "AudioNormalize:target_level=-14.0;audio_codec=aac"
    --use-postprocessor AudioNormalize --ppa "AudioNormalize:-t -14.0 -c:a aac"

--ppa だけではプラグインが実行されないため、--use-postprocessor と併用する

whenを省略した場合、yt-dlpのデフォルト(post_process)ではなくafter_moveで実行される。
これにより、ファイルが最終パスに移動された後に音声正規化が行われる。
when=post_processを明示指定した場合も、省略時と同様にafter_moveへ再配置される。
yt-dlpがwhenをPPに渡す前にpopするため、省略と明示指定を区別できない。
pre_process等の他のwhen値を指定した場合は再配置されず、ファイルの場所が渡されない
ため、警告を表示して正規化を省略する。
"""

from __future__ import annotations

import contextlib
import functools
import os
import shlex
import shutil
import tempfile
import types
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Literal,
    Union,
    cast,
    get_args,
    get_origin,
    get_type_hints,
)

import mutagen
from ffmpeg_normalize import FFmpegNormalize, FFmpegNormalizeError
from mutagen.ogg import OggFileType
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.postprocessor.ffmpeg import (  # pyright: ignore[reportMissingTypeStubs]
    FFmpegPostProcessor,
)
from yt_dlp.utils import PostProcessingError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from yt_dlp.extractor.common import _InfoDict  # pyright: ignore[reportPrivateUsage]


def _parse_stream_indices(value: str) -> list[int]:
    """カンマ区切りのストリーム番号を整数のリストに変換する"""
    return [int(index) for index in value.split(",")]


class AudioNormalizePP(PostProcessor):
    """ffmpeg-normalizeで音量を正規化するyt-dlp PostProcessorプラグイン

    --ppa "AudioNormalize:ARGS" でffmpeg-normalizeのパラメータを上書きできる
    --use-postprocessor "AudioNormalize:key=value" でもパラメータを指定できる
    FFmpegNormalize.__init__の全パラメータを長形式フラグでサポートし、
    短縮フラグも提供する
    bool型パラメータは値なしフラグとして指定可能(例: --dual-mono)
    --no- を付けると無効化できる(例: --no-keep-bit-depth)
    PPA引数が指定された場合、--use-postprocessor経由のkwargsより優先される

    whenを省略した場合、set_downloaderでpost_processからafter_moveへ自動的に
    再配置される。これにより、ファイルが最終パスに移動された後に正規化が実行される。
    when=post_processを明示指定した場合も同様にafter_moveへ移動する。
    yt-dlpがwhenをPPに渡す前にpopするため、省略と明示指定を区別できない。
    after_move以外のwhen(例: pre_process)を指定した場合は、post_processリストに
    存在しないため再配置は発動しない。
    """

    # 短縮フラグ→パラメータ名のマッピング(自動導出不可能なもののみ)
    # https://slhck.info/ffmpeg-normalize/usage/cli-options/
    _SHORT_FLAGS: ClassVar[dict[str, str]] = {
        # 正規化
        "-nt": "normalization_type",
        "-t": "target_level",
        "-p": "print_stats",
        # EBU R128
        "-lrt": "loudness_range_target",
        "-tp": "true_peak",
        # 音声エンコード
        "-c:a": "audio_codec",
        "-b:a": "audio_bitrate",
        "-ar": "sample_rate",
        "-ac": "audio_channels",
        "-koa": "keep_original_audio",
        "-as": "audio_streams",
        # フィルタ
        "-prf": "pre_filter",
        "-pof": "post_filter",
        # 映像/字幕/メタデータ
        "-vn": "video_disable",
        "-c:v": "video_codec",
        "-sn": "subtitle_disable",
        "-mn": "metadata_disable",
        "-cn": "chapters_disable",
        # 入出力オプション
        "-ei": "extra_input_options",
        "-e": "extra_output_options",
        # 出力形式
        "-ofmt": "output_format",
        "-ext": "extension",
        # 実行制御
        "-d": "debug",
        "-n": "dry_run",
        "-pr": "progress",
    }

    # アノテーションから変換方法を導出できないパラメータの変換関数
    _TYPE_OVERRIDES: ClassVar[dict[str, Callable[[str], Any]]] = {
        "audio_bitrate": str,  # 型注釈はfloatだが実際はstr("192k"等)を受け付ける
        "sample_rate": str,  # 型注釈は数値だが実際は str ("48k" 等) を受け付ける
        "audio_streams": _parse_stream_indices,
        "extra_input_options": shlex.split,
        "extra_output_options": shlex.split,
    }

    # yt-dlpのデコーダ名 -> ffmpegエンコーダ名の変換マッピング
    # 名前が一致するコーデック(aac, flac等)はマッピング不要
    _CODEC_MAP: ClassVar[dict[str, str]] = {
        "opus": "libopus",
        "vorbis": "libvorbis",
        "mp3": "libmp3lame",
    }

    # デフォルトのサンプルレート(Hz)
    _DEFAULT_SAMPLE_RATE: ClassVar[int] = 48000

    def __init__(self, downloader: Any = None, **kwargs: str) -> None:  # noqa: ANN401
        """AudioNormalizePPを初期化する

        Args:
            downloader: yt-dlpのダウンローダーインスタンス
            **kwargs: --use-postprocessor経由のパラメータ(全て文字列)
        """
        super().__init__(downloader)
        self._kwargs = kwargs

    def set_downloader(self, downloader: Any = None) -> None:  # noqa: ANN401
        """ダウンローダーを設定し、post_processからafter_moveへ再配置する

        yt-dlpは--use-postprocessorでwhenが未指定の場合、post_processに登録する。
        音声正規化はファイル移動後に実行すべきため、post_processに登録されている
        場合はafter_moveへ自動的に移動する。

        when=post_processの明示指定でも再配置が発動する。yt-dlpがwhenを
        pp_def.pop('when', 'post_process')でPPに渡す前に取り除くため、
        省略と明示指定を区別できない。after_move以外のwhen(例: pre_process)を
        指定した場合はpost_processリストに存在しないため再配置されない。
        """
        super().set_downloader(downloader)
        if downloader is None:
            return
        pps = getattr(downloader, "_pps", None)
        if pps is None:
            return
        post_list = pps.get("post_process")
        if post_list is not None and self in post_list:
            post_list.remove(self)
            pps.setdefault("after_move", []).append(self)

    @staticmethod
    def _extract_scalar_type(hint: object) -> type | None:
        """型ヒントからスカラー型を抽出する list型の場合はNoneを返す"""
        if isinstance(hint, type) and hint in (str, float, int, bool):
            return hint
        origin = get_origin(hint)
        if origin is Literal:
            first = get_args(hint)[0]
            return type(first) if isinstance(first, (str, int, float, bool)) else str
        if origin is list:
            return None
        if origin is types.UnionType or origin is Union:
            for arg in get_args(hint):
                if arg is not type(None):
                    return AudioNormalizePP._extract_scalar_type(arg)
        return str

    @staticmethod
    @functools.cache
    def _build_param_map() -> dict[str, tuple[str, Callable[[str], Any]]]:
        """PPA引数フラグから(パラメータ名, 変換関数)へのマッピングを自動構築する

        __init__の型アノテーションから長形式フラグと型を自動生成し、
        短縮フラグと型オーバーライドをマージする
        """
        hints = get_type_hints(FFmpegNormalize.__init__)
        param_map: dict[str, tuple[str, Callable[[str], Any]]] = {}
        for param_name, hint in hints.items():
            if param_name == "return":
                continue
            converter = AudioNormalizePP._TYPE_OVERRIDES.get(
                param_name, AudioNormalizePP._extract_scalar_type(hint)
            )
            if converter is None:
                continue
            long_flag = "--" + param_name.replace("_", "-")
            param_map[long_flag] = (param_name, converter)
        for flag, param_name in AudioNormalizePP._SHORT_FLAGS.items():
            long_flag = "--" + param_name.replace("_", "-")
            if long_flag in param_map:
                param_map[flag] = param_map[long_flag]
        return param_map

    @staticmethod
    @functools.cache
    def _build_type_map() -> dict[str, Callable[[str], Any]]:
        """パラメータ名から変換関数への逆引きマップを構築する

        _build_param_map()のフラグ→(パラメータ名, 変換関数)マッピングを元に、
        パラメータ名→変換関数のマッピングを構築する
        同一パラメータ名に複数フラグが対応する場合は最初の型を採用する
        """
        type_map: dict[str, Callable[[str], Any]] = {}
        for name, typ in AudioNormalizePP._build_param_map().values():
            type_map.setdefault(name, typ)
        return type_map

    @staticmethod
    def _infer_defaults(information: _InfoDict) -> dict[str, Any]:
        """_InfoDictからFFmpegNormalizeのデフォルト値を推定する

        入力ファイルの拡張子と音声コーデックに基づいて、extension, audio_codec,
        sample_rate, audio_bitrate のデフォルト値を決定する
        戻り値は_normalize_fileで辞書アンパック({**defaults, **user_kwargs})により
        ユーザー指定値とマージされるため、ユーザー指定値が優先される

        sample_rate: asr (実際のファイルから取得した値を優先) があればその値を使い、
            なければ_DEFAULT_SAMPLE_RATEにフォールバック
        audio_bitrate: abr(kbps, float)を"Nk"形式の文字列に変換する
            なければスキップ

        Args:
            information: yt-dlpの情報辞書
        """
        defaults: dict[str, Any] = {}
        ext = information.get("ext")
        if ext:
            defaults["extension"] = ext
        acodec = information.get("acodec")
        if acodec and acodec != "none":
            defaults["audio_codec"] = AudioNormalizePP._CODEC_MAP.get(acodec, acodec)
        asr = information.get("asr")
        defaults["sample_rate"] = (
            AudioNormalizePP._DEFAULT_SAMPLE_RATE if asr is None else asr
        )
        abr = information.get("abr")
        if abr is not None:
            defaults["audio_bitrate"] = f"{int(abr)}k"
        return defaults

    def run(self, information: _InfoDict) -> tuple[list[str], _InfoDict]:
        """ダウンロード済みファイルの音量を正規化する"""
        filepath = information.get("filepath")
        if filepath:
            self._normalize_file(filepath, information)
        else:
            msg = (
                "ファイルの場所が渡されないため、音量を正規化できません。"
                "when の指定を省略してください"
            )
            self.report_warning(msg)
        return [], information

    def _build_normalize_kwargs(self) -> dict[str, Any]:
        """PPAの引数とCLI kwargsをFFmpegNormalizeのコンストラクタ引数に変換する

        --use-postprocessor経由のkwargsを基本値とし、
        PPA引数が存在する場合はそちらで上書きする(PPA優先)
        """
        kwargs = self._kwargs_from_cli()
        kwargs.update(self._kwargs_from_ppa())
        return kwargs

    @staticmethod
    def _convert(converter: Callable[[str], Any], value: str) -> Any:  # noqa: ANN401
        """文字列をパラメータの値に変換する"""
        if converter is bool:
            return value.lower() in ("true", "1", "yes")
        return converter(value)

    def _kwargs_from_cli(self) -> dict[str, Any]:
        """--use-postprocessor経由のkwargsを型変換して返す

        kwargsのキーはパラメータ名(target_level)だけでなく、
        短縮フラグ(-t)や長形式フラグ(--target-level)も受け付ける
        """
        if not self._kwargs:
            return {}
        kwargs: dict[str, Any] = {}
        param_map = self._build_param_map()
        type_map = self._build_type_map()
        for key, str_val in self._kwargs.items():
            # フラグ形式(-t, -c:a, --target-level等)の解決を試みる
            mapping = param_map.get(key)
            if mapping:
                param_name, typ = mapping
            else:
                typ = type_map.get(key)
                if typ is None:
                    continue
                param_name = key
            try:
                kwargs[param_name] = self._convert(typ, str_val)
            except (ValueError, TypeError):
                msg = f"無効なパラメータです: {key}={str_val}"
                self.report_warning(msg)
        return kwargs

    def _kwargs_from_ppa(self) -> dict[str, Any]:
        """PPA引数をパースしてFFmpegNormalizeのコンストラクタ引数に変換する"""
        kwargs: dict[str, Any] = {}
        args = cast(
            "list[str]",
            self._configuration_args(self.pp_key()),  # type: ignore[attr-defined]
        )
        param_map = self._build_param_map()
        args_iter = iter(args)
        for arg in args_iter:
            if arg.startswith("--no-"):
                positive = param_map.get(arg.replace("--no-", "--", 1))
                if positive and positive[1] is bool:
                    kwargs[positive[0]] = False
                continue
            flag, separator, joined_value = arg.partition("=")
            mapping = param_map.get(flag)
            if not mapping:
                # 未知のフラグはスキップする
                # 値付きフラグの場合その値も次のイテレーションでキーとして処理されるが、
                # param_mapのキーは全て"-"で始まるため通常の値は再びここでスキップされる
                continue
            param_name, converter = mapping
            if converter is bool and not separator:
                kwargs[param_name] = True
                continue
            value = joined_value if separator else next(args_iter, None)
            if value is None:
                self.report_warning(f"引数の値がありません: {flag}")
                continue
            try:
                kwargs[param_name] = self._convert(converter, value)
            except (ValueError, TypeError):
                self.report_warning(f"無効な引数値です: {flag} {value}")
        return kwargs

    def _probe_audio(self, filepath: str) -> dict[str, Any]:
        """ファイルの実際の acodec と asr を取得する 取得できない項目は含めない"""
        downloader = cast("Any", self)._downloader  # noqa: SLF001
        prober = cast("Any", FFmpegPostProcessor(downloader))
        audio: dict[str, Any] = {}
        with contextlib.suppress(PostProcessingError):
            acodec = prober.get_audio_codec(filepath)
            if acodec:
                audio["acodec"] = acodec
        with contextlib.suppress(PostProcessingError):
            streams = prober.get_metadata_object(filepath).get("streams", [])
            rates = [
                int(stream.get("sample_rate", 0))
                for stream in streams
                if stream.get("codec_type") == "audio"
            ]
            if rates and rates[0]:
                audio["asr"] = rates[0]
        return audio

    @contextlib.contextmanager
    def _ffmpeg_location_env(self) -> Generator[None]:
        """yt-dlp の --ffmpeg-location を ffmpeg-normalize に環境変数で伝える"""
        downloader = cast("Any", self)._downloader  # noqa: SLF001
        executable = cast("Any", FFmpegPostProcessor(downloader)).executable
        if executable in (None, "ffmpeg"):
            yield
            return
        # yt-dlp は Windows でも拡張子のないパスを返す場合がある
        path = Path(executable).absolute()
        if not path.is_file():
            path = path.with_name(f"{path.name}.exe")
        original = os.environ.get("FFMPEG_PATH")
        os.environ["FFMPEG_PATH"] = str(path)
        try:
            yield
        finally:
            if original is None:
                del os.environ["FFMPEG_PATH"]
            else:
                os.environ["FFMPEG_PATH"] = original

    @staticmethod
    def _run_ffmpeg_normalize(
        input_path: str, output_path: str, norm_kwargs: dict[str, Any]
    ) -> bool:
        """正規化を実行し、ファイル単位の失敗を例外として送出する

        Returns:
            音量が目標に近く、正規化が省略された場合は True
        """
        norm = FFmpegNormalize(**norm_kwargs)
        norm.add_media_file(input_path, output_path)
        # 個々のファイルの失敗は例外にならず、status に記録される
        norm.run_normalization()
        for media_file in norm.media_files:
            if media_file.status == "error":
                raise FFmpegNormalizeError(media_file.error)
        return any(media_file.status == "skipped" for media_file in norm.media_files)

    @staticmethod
    def _copy_ogg_cover(source: Path, target: Path) -> None:
        """正規化で失われる Ogg 系のカバー画像を引き継ぐ"""
        if source.suffix.lower() not in {".ogg", ".opus"}:
            return
        key = "metadata_block_picture"
        original, normalized = (
            cast("Any", mutagen).File(path) for path in (source, target)
        )
        both_ogg = all(isinstance(f, OggFileType) for f in (original, normalized))
        if both_ogg and key in original:
            normalized[key] = original[key]
            normalized.save()

    @staticmethod
    def _replace_file(source: Path, target: Path) -> None:
        """置換先の権限を維持したままファイルを置換する"""
        mode = target.stat().st_mode
        shutil.move(source, target)
        # 権限の変更を許可しないファイルシステムがある
        with contextlib.suppress(OSError):
            target.chmod(mode)

    def _normalize_file(self, filepath: str, information: _InfoDict) -> None:
        """指定されたファイルの音量を正規化する

        一時ファイルに正規化した結果を出力し、成功した場合のみ元ファイルを置換する
        _infer_defaultsで推定したデフォルト値を適用するが、
        ユーザーが明示指定した値(CLI/PPA)を優先する
        """
        path = Path(filepath)
        if not path.exists():
            msg = f"ファイルが存在しません: {filepath}"
            self.report_warning(msg)
            return

        msg = f"音量正規化を開始します: {path.name}"
        self.to_screen(msg)  # pyright: ignore[reportCallIssue]

        try:
            fd, tmp_path = tempfile.mkstemp(suffix=path.suffix, dir=path.parent)
            os.close(fd)
        except OSError:
            self.report_warning("一時ファイルの作成に失敗しました")
            return

        try:
            # information は RFC 6381 表記 (mp4a.40.2 等) や音声抽出前の値の場合がある
            information = cast(
                "_InfoDict", {**information, **self._probe_audio(filepath)}
            )
            norm_kwargs = {
                **self._infer_defaults(information),
                **self._build_normalize_kwargs(),
            }
            with self._ffmpeg_location_env():
                skipped = self._run_ffmpeg_normalize(str(path), tmp_path, norm_kwargs)
            # dry_run や replaygain では出力ファイルが書き込まれない
            if Path(tmp_path).stat().st_size > 0:
                if not norm_kwargs.get("video_disable"):
                    self._copy_ogg_cover(path, Path(tmp_path))
                self._replace_file(Path(tmp_path), path)
            if norm_kwargs.get("dry_run"):
                msg = f"ドライランのため、ファイルは変更していません: {path.name}"
            elif skipped:
                msg = f"音量が目標に近いため、正規化を省略しました: {path.name}"
            else:
                msg = f"音量正規化が完了しました: {path.name}"
            self.to_screen(msg)  # pyright: ignore[reportCallIssue]
        except (FFmpegNormalizeError, mutagen.MutagenError, OSError) as e:
            self.report_warning(f"音量正規化に失敗しました: {e}")
        finally:
            Path(tmp_path).unlink(missing_ok=True)
