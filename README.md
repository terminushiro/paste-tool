# Paste Tool

PySide6で動く、ローカル専用のコピペトレイ兼Markdownライブラリです。
よく使う文章、画像、ファイル、AI作業用の前提や指示書を整理し、クリップボードへすぐ戻せます。

![画面](docs/screenshot.png)

*AIに毎回渡す前提文をタブに分けて置いたところ。*

## 主な機能

- タブごとの一時コピペスロット
- テキスト、画像、ファイルのドラッグ＆ドロップ
- Markdownベースの永続ライブラリ
- タグ、種別、状態、ピン留めによる整理
- 添付ファイルと外部ファイルへのリンク
- AI作業用コンテキストパックの生成

## 必要環境

- Windows 10/11
- Python 3.11以降

## インストール

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## 起動

```powershell
python paste_tray.py
```

Windowsでは`run.bat`からも起動できます。

## データ保存とプライバシー

データは既定で次へ保存され、Gitリポジトリ内には保存されません。

```text
%USERPROFILE%\.paste_tray\
```

保存先を変更する場合は、起動前に`PASTE_TRAY_HOME`環境変数を設定してください。

```powershell
$env:PASTE_TRAY_HOME = "D:\my-paste-data"
python paste_tray.py
```

このリポジトリには作者のクリップボード履歴、プロンプト、画像、添付ファイルを含めていません。
`.gitignore`でも`data/`、`state.json`、`assets/`などを除外しています。

## テスト

GUIを開かず、永続ライブラリの保存・読込・検索を確認できます。

```powershell
python -m unittest discover -s tests -v
python -m py_compile paste_tray.py library.py library_window.py
```

## 注意

クリップボードへ入れた機密情報はローカルに保存される場合があります。共有PCでは保存先とOSアカウントの保護を確認してください。
