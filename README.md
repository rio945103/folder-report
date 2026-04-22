# folder-report

Cドライブのファイル・フォルダを整理するための調査ツール。

## 機能
- ファイル種類別の件数・容量の集計
- 容量が大きいファイル Top20
- 重複ファイルの一覧（SHA-256ハッシュで判定）

## 使い方

```powershell
# C:\work でテスト（まず小さいフォルダで試す）
python scan.py --path C:\work

# Cドライブ全体（時間がかかる）
python scan.py

# 重複検出をスキップして高速実行
python scan.py --skip-hash
```

## 出力
`output/report.html` にレポートが生成される。ブラウザで開いて確認。

## 除外フォルダ
- `C:\Windows`
- `Program Files` / `Program Files (x86)`
- `.venv` / `node_modules` / `__pycache__`
- `$Recycle.Bin`