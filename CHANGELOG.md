# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.5.0] - 2026-12-22

### Added

- `-as` (`audio_streams`)、`-ei` (`extra_input_options`)、`-e` (`extra_output_options`) に対応
- `--ppa` で `--no-keep-bit-depth` のように `--no-` を付けて、真偽値のパラメータを無効にする指定に対応
- `-ar 48k` のような単位付きのサンプルレートに対応
- `--ppa` で `--target-level=-16` のように、フラグと値を `=` でつなぐ指定に対応

### Changed

- `sample_rate` の自動推定で、`asr` より実際のファイルのサンプルレートを優先するように変更

### Fixed

- `dry_run` を指定したときや、`threshold` により正規化が省略されたときに、正規化が完了したと表示される不具合を修正
- Linux などで、正規化後のファイルの権限が 0600 に変わる不具合を修正
- yt-dlp の `--ffmpeg-location` が正規化に使われない不具合を修正
- opus と ogg のカバー画像が正規化で失われる不具合を修正
- 44.1 kHz の音声を `-x` で opus に変換した場合に正規化が失敗する不具合を修正
- `when=pre_process` のように正規化できない時点を指定した場合に、警告なしで処理が省略される不具合を修正

## [0.4.0] - 2026-12-22

### Changed

- Python 3.15 サポートを追加
- ffmpeg-normalize の下限を 1.46.2、yt-dlp の下限を 2026.12.12 に引き上げ

### Removed

- **破壊的変更**: Python 3.10 のサポートを終了

## [0.3.2] - 2026-12-22

### Changed

- ffmpeg-normalize の下限を 1.40.0 に引き上げ

### Fixed

- 正規化に失敗したときに元ファイルが空のファイルで上書きされる不具合を修正
- `dry_run` または `replaygain` を指定したときに元ファイルが空のファイルで上書きされる不具合を修正
- `acodec` が `mp4a.40.2` などの表記の場合や、`-x` で音声形式を変換した場合に正規化が失敗する不具合を修正

## [0.3.1] - 2026-03-11

### Changed

- `_build_type_map()`をキャッシュ化してパフォーマンスを改善 (#25)
- Python 3.14サポートを追加 (#33)

## [0.3.0] - 2026-02-21

### Changed

- `when`未指定時に`after_move`をデフォルトにする (#16)

## [0.2.0] - 2026-02-21

### Added

- `_InfoDict`からメタデータを自動取得して音声パラメータを設定 (#3)

## [0.1.0] - 2026-02-16

### Added

- AudioNormalize PostProcessorプラグインの初期実装 (#1)
