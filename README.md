# yt-dlp-audio-normalize

[![CI](https://github.com/9c5s/yt-dlp-audio-normalize/actions/workflows/ci.yml/badge.svg)](https://github.com/9c5s/yt-dlp-audio-normalize/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/9c5s/yt-dlp-audio-normalize/branch/master/graph/badge.svg)](https://codecov.io/gh/9c5s/yt-dlp-audio-normalize)
[![PyPI](https://img.shields.io/pypi/v/yt-dlp-audio-normalize)](https://pypi.org/project/yt-dlp-audio-normalize/)
[![Python](https://img.shields.io/pypi/pyversions/yt-dlp-audio-normalize)](https://pypi.org/project/yt-dlp-audio-normalize/)
[![License: Unlicense](https://img.shields.io/badge/license-Unlicense-blue.svg)](LICENSE)

[ffmpeg-normalize](https://github.com/slhck/ffmpeg-normalize) を使用して、ダウンロードしたファイルの音量を正規化する yt-dlp の PostProcessor プラグインです。

## 要件

- Python >= 3.11
- yt-dlp
- ffmpeg (システムにインストール済みであること)

yt-dlp の `--ffmpeg-location` で指定した ffmpeg は、正規化にも使われます。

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
```

正規化は、ファイルが最終的な保存先へ移動された後 (`after_move`) に実行されます。
実行のタイミングを `when` で指定する必要はありません。
`when=pre_process` や `when=after_video` を指定すると、処理するファイルの場所が yt-dlp から渡されないため、正規化は実行されず、警告が表示されます。

### --ppa (PostProcessor Arguments)

`--ppa` では、パラメータをフラグの形式で指定できます。
`--ppa` だけではプラグインが実行されないため、`--use-postprocessor` と併用します。

```bash
yt-dlp --use-postprocessor AudioNormalize --ppa "AudioNormalize:-t -14.0 -c:a aac -b:a 128k" URL
```

同じパラメータを両方で指定した場合は、`--ppa` の値が優先されます。

### 自動推定

次のパラメータは、指定を省略すると自動的に設定されます。

| パラメータ | 説明 | 設定される値 |
| ---------- | ---- | ------------ |
| `extension` | 拡張子 | yt-dlp の `ext` |
| `audio_codec` | 音声コーデック | 処理するファイルのコーデック (取得できない場合は yt-dlp の `acodec`) |
| `sample_rate` | サンプルレート | 処理するファイルのサンプルレート (取得できない場合は yt-dlp の `asr`、`asr` もない場合は 48000 Hz) |
| `audio_bitrate` | 音声ビットレート | yt-dlp の `abr` |

コーデック名は、`opus` なら `libopus` のように、対応する ffmpeg のエンコーダ名に変換されます。

### Python API

```python
import yt_dlp
from yt_dlp_plugins.postprocessor.audio_normalize import AudioNormalizePP

with yt_dlp.YoutubeDL(opts) as ydl:
    ydl.add_post_processor(AudioNormalizePP(), when="after_move")
    ydl.download([url])
```

## サポートされるパラメータ

`FFmpegNormalize.__init__()` のすべてのパラメータを指定できます。
`--use-postprocessor` では `target_level` のようなパラメータ名を使い、`--ppa` では `--target-level` のようなロングフラグか、後述のショートフラグを使います。

真偽値のパラメータは、`--ppa` で `--no-keep-bit-depth` のように `--no-` を付けると無効になります。

`-as` で選択しなかった音声ストリームは、`--keep-other-audio` を付けない限り出力に含まれません。

ffmpeg の追加オプションは、全体を引用符で囲んで指定します。

```bash
yt-dlp --use-postprocessor AudioNormalize --ppa "AudioNormalize:-e '-movflags +faststart'" URL
```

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
