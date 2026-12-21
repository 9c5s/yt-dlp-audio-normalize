# yt-dlp-audio-normalize

[![CI](https://github.com/9c5s/yt-dlp-audio-normalize/actions/workflows/ci.yml/badge.svg)](https://github.com/9c5s/yt-dlp-audio-normalize/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/9c5s/yt-dlp-audio-normalize/branch/master/graph/badge.svg)](https://codecov.io/gh/9c5s/yt-dlp-audio-normalize)
[![PyPI](https://img.shields.io/pypi/v/yt-dlp-audio-normalize)](https://pypi.org/project/yt-dlp-audio-normalize/)
[![Python](https://img.shields.io/pypi/pyversions/yt-dlp-audio-normalize)](https://pypi.org/project/yt-dlp-audio-normalize/)
[![License: Unlicense](https://img.shields.io/badge/license-Unlicense-blue.svg)](LICENSE)

[ffmpeg-normalize](https://github.com/slhck/ffmpeg-normalize) を使用した音量正規化のための yt-dlp PostProcessor プラグイン

## 要件

- Python >= 3.11
- yt-dlp
- ffmpeg (システムにインストール済みであること)

## インストール

```bash
pip install -U yt-dlp-audio-normalize
```

## 使用方法

### --use-postprocessor

```bash
# デフォルト
yt-dlp --use-postprocessor AudioNormalize URL

# パラメータを指定
yt-dlp --use-postprocessor "AudioNormalize:target_level=-14.0;audio_codec=aac" URL

# 実行タイミングを指定
yt-dlp --use-postprocessor "AudioNormalize:when=pre_process" URL
```

`when` を省略した場合、自動的に `after_move` で実行される。これにより、ファイルが最終パスに移動された後に音量正規化が行われる。

### --ppa (PostProcessor Arguments)

```bash
yt-dlp --ppa "AudioNormalize:-t -14.0 -c:a aac -b:a 128k" URL
```

`--use-postprocessor` の kwargs と `--ppa` の両方が指定された場合、PPA が優先される。

### 自動推定

ダウンロード済みファイルのメタデータから以下のパラメータが自動的に設定される:

| パラメータ | ソース | 説明 |
| ---------- | ------ | ---- |
| `extension` | `ext` | 出力ファイルの拡張子 |
| `audio_codec` | ファイルの実際のコーデック | 音声コーデック(デコーダ名→エンコーダ名に自動変換、取得できない場合は `acodec` を使用) |
| `sample_rate` | ファイルの実際のサンプルレート | サンプルレート(取得できない場合は `asr`、それもない場合は 48000 Hz を使用) |
| `audio_bitrate` | `abr` | 音声ビットレート |

ユーザーが明示的に指定した値は自動推定値より優先される。

### Python API

```python
import yt_dlp
from yt_dlp_plugins.postprocessor.audio_normalize import AudioNormalizePP

with yt_dlp.YoutubeDL(opts) as ydl:
    ydl.add_post_processor(AudioNormalizePP(), when="after_move")
    ydl.download([url])
```

## サポートされるパラメータ

`FFmpegNormalize.__init__()` のすべてのスカラーパラメータは、ロングフラグ(例: `--target-level`, `--audio-codec`)で自動的にサポートされる

真偽値のパラメータは、`--ppa` では `--no-` を付けると無効化できる(例: `--no-keep-bit-depth`)

`-as` で選択しなかった音声ストリームは、`--keep-other-audio` を付けない限り出力に含まれない

ffmpeg の追加オプションは、全体を引用符で囲んで指定する

```bash
yt-dlp --ppa "AudioNormalize:-e '-movflags +faststart'" URL
```

ffmpeg は、yt-dlp の `--ffmpeg-location` で指定した場所のものが正規化にも使われる

### ショートフラグ

| フラグ | パラメータ | 説明 |
| ------ | ----------- | ------ |
| `-nt` | `normalization_type` | 正規化タイプ |
| `-t` | `target_level` | ターゲットレベル |
| `-p` | `print_stats` | 統計情報の表示 |
| `-lrt` | `loudness_range_target` | ラウドネス範囲ターゲット |
| `-tp` | `true_peak` | トゥルーピーク |
| `-c:a` | `audio_codec` | 音声コーデック |
| `-b:a` | `audio_bitrate` | 音声ビットレート |
| `-ar` | `sample_rate` | サンプルレート |
| `-ac` | `audio_channels` | 音声チャンネル数 |
| `-koa` | `keep_original_audio` | 元の音声を保持 |
| `-as` | `audio_streams` | 正規化する音声ストリームの番号(カンマ区切り) |
| `-prf` | `pre_filter` | プリフィルター |
| `-pof` | `post_filter` | ポストフィルター |
| `-vn` | `video_disable` | 映像を無効化 |
| `-c:v` | `video_codec` | 映像コーデック |
| `-sn` | `subtitle_disable` | 字幕を無効化 |
| `-mn` | `metadata_disable` | メタデータを無効化 |
| `-cn` | `chapters_disable` | チャプターを無効化 |
| `-ei` | `extra_input_options` | ffmpeg の追加の入力オプション |
| `-e` | `extra_output_options` | ffmpeg の追加の出力オプション |
| `-ofmt` | `output_format` | 出力フォーマット |
| `-ext` | `extension` | 拡張子 |
| `-d` | `debug` | デバッグモード |
| `-n` | `dry_run` | ドライラン |
| `-pr` | `progress` | 進捗表示 |

## ライセンス

[Unlicense](LICENSE)
