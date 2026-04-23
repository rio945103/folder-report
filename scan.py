"""
フォルダ整理レポートツール
Cドライブをスキャンして、ファイル種類別集計・大容量ファイル・重複ファイルをHTMLで出力する
"""

import argparse
import hashlib
import html
import json  # ← この1行を追加
import os
import time
from collections import defaultdict
from pathlib import Path

# --- 除外フォルダ名（小文字で比較） ---
SKIP_DIRS = {
    "windows",
    "program files",
    "program files (x86)",
    ".venv",
    "node_modules",
    "__pycache__",
    "$recycle.bin",
}


def should_skip(path: Path, root: Path) -> bool:
    """除外対象かどうか判定する"""
    # ルート直下のフォルダ名で判定（C:\Windows など）
    try:
        relative = path.relative_to(root)
        top_folder = relative.parts[0].lower() if relative.parts else ""
        if top_folder in SKIP_DIRS:
            return True
    except ValueError:
        return False

    # どの階層でも .venv / node_modules / __pycache__ はスキップ
    if path.name.lower() in {".venv", "node_modules", "__pycache__"}:
        return True

    return False


def walk_files(root: Path) -> list[dict]:
    """対象パス配下のファイル情報を収集する"""
    files = []
    scanned = 0
    errors = 0

    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)

        # 除外フォルダを dirnames から除去（os.walk がそのサブツリーに入らなくなる）
        dirnames[:] = [
            d for d in dirnames if not should_skip(current / d, root)
        ]

        for fname in filenames:
            filepath = current / fname
            try:
                stat = filepath.stat()
                files.append({
                    "path": str(filepath),
                    "size": stat.st_size,
                    "ext": filepath.suffix.lower() or "(なし)",
                    "modified": stat.st_mtime,
                })
                scanned += 1
                # 進捗表示（1万ファイルごと）
                if scanned % 10000 == 0:
                    print(f"  {scanned:,} ファイル収集済み...")
            except (PermissionError, OSError):
                errors += 1

    print(f"  完了: {scanned:,} ファイル収集 / {errors:,} 件アクセス不可")
    return files


def summarize_by_ext(files: list[dict]) -> list[dict]:
    """拡張子別に件数と合計容量を集計する"""
    stats = defaultdict(lambda: {"count": 0, "size": 0})
    for f in files:
        stats[f["ext"]]["count"] += 1
        stats[f["ext"]]["size"] += f["size"]

    result = [
        {"ext": ext, "count": v["count"], "size": v["size"]}
        for ext, v in stats.items()
    ]
    # 容量の大きい順にソート
    result.sort(key=lambda x: x["size"], reverse=True)
    return result


def top_largest(files: list[dict], n: int = 20) -> list[dict]:
    """容量が大きいファイル上位N件を返す"""
    sorted_files = sorted(files, key=lambda x: x["size"], reverse=True)
    return sorted_files[:n]


def file_hash(filepath: str, block_size: int = 65536) -> str | None:
    """ファイルのSHA-256ハッシュを計算する"""
    try:
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            while True:
                block = f.read(block_size)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()
    except (PermissionError, OSError):
        return None


def find_duplicates(files: list[dict]) -> list[list[dict]]:
    """同サイズ → ハッシュ比較で重複ファイルを検出する"""
    # ステップ1: サイズでグループ化（0バイトは除外）
    size_groups = defaultdict(list)
    for f in files:
        if f["size"] > 0:
            size_groups[f["size"]].append(f)

    # 同サイズが2つ以上あるグループだけ抽出
    candidates = {s: group for s, group in size_groups.items() if len(group) >= 2}
    total = sum(len(g) for g in candidates.values())
    print(f"  ハッシュ計算対象: {total:,} ファイル（同サイズのグループ {len(candidates):,} 件）")

    # ステップ2: ハッシュ比較
    duplicates = []
    checked = 0
    for size, group in candidates.items():
        hash_map = defaultdict(list)
        for f in group:
            h = file_hash(f["path"])
            if h:
                hash_map[h].append(f)
            checked += 1
            if checked % 5000 == 0:
                print(f"  {checked:,} / {total:,} ハッシュ計算済み...")

        # 同じハッシュが2つ以上 = 重複
        for h, dup_files in hash_map.items():
            if len(dup_files) >= 2:
                duplicates.append(dup_files)

    print(f"  完了: 重複グループ {len(duplicates):,} 件検出")
    return duplicates


def format_size(size: int) -> str:
    """バイト数を人間が読みやすい形式にする"""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} PB"

def to_summary_dict(
    scan_root: str,
    ext_summary: list[dict],
    largest: list[dict],
    duplicates: list[list[dict]] | None,
    elapsed: float,
    total_files: int,
    total_size: int,
    top_dup: int,
) -> dict:
    """結果を辞書化する（JSON出力用）"""

    # 拡張子別: 人間用サイズ表記を追加
    ext_with_human = [
        {**item, "size_human": format_size(item["size"])}
        for item in ext_summary
    ]

    # 大容量Top: 人間用サイズ表記を追加
    largest_with_human = [
        {**item, "size_human": format_size(item["size"])}
        for item in largest
    ]

    # 重複: 削減可能容量が大きい順にソートして上位N件のみ出力
    if duplicates is None:
        dup_data = None
        dup_total_groups = 0
        dup_total_wasted = 0
    else:
        sorted_dups = sorted(
            duplicates,
            key=lambda g: g[0]["size"] * (len(g) - 1),
            reverse=True,
        )
        dup_total_groups = len(sorted_dups)
        dup_total_wasted = sum(g[0]["size"] * (len(g) - 1) for g in sorted_dups)

        dup_data = []
        for group in sorted_dups[:top_dup]:
            wasted = group[0]["size"] * (len(group) - 1)
            dup_data.append({
                "size": group[0]["size"],
                "size_human": format_size(group[0]["size"]),
                "count": len(group),
                "wasted_size": wasted,
                "wasted_size_human": format_size(wasted),
                "paths": [f["path"] for f in group],
            })

    return {
        "scan_root": scan_root,
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_sec": round(elapsed, 1),
        "total_files": total_files,
        "total_size": total_size,
        "total_size_human": format_size(total_size),
        "ext_summary": ext_with_human,
        "largest": largest_with_human,
        "duplicates": dup_data,
        "duplicates_total_groups": dup_total_groups,
        "duplicates_shown": len(dup_data) if dup_data else 0,
        "duplicates_total_wasted": dup_total_wasted,
        "duplicates_total_wasted_human": format_size(dup_total_wasted),
    }


def render_html(
    scan_root: str,
    ext_summary: list[dict],
    largest: list[dict],
    duplicates: list[list[dict]] | None,
    elapsed: float,
    total_files: int,
    total_size: int,
) -> str:
    """結果をHTMLに変換する"""

    # --- 全体サマリー ---
    summary_html = f"""
    <div class="summary">
        <h2>概要</h2>
        <p>スキャン対象: <code>{html.escape(scan_root)}</code></p>
        <p>ファイル数: <strong>{total_files:,}</strong> / 合計容量: <strong>{format_size(total_size)}</strong></p>
        <p>処理時間: {elapsed:.1f} 秒</p>
    </div>
    """

    # --- 拡張子別集計テーブル ---
    ext_rows = ""
    for item in ext_summary:
        ext_rows += f"""
        <tr>
            <td>{html.escape(item['ext'])}</td>
            <td class="num">{item['count']:,}</td>
            <td class="num">{format_size(item['size'])}</td>
        </tr>"""

    ext_html = f"""
    <details class="section">
        <summary>ファイル種類別 集計（{len(ext_summary):,} 種類）</summary>
        <table>
            <thead><tr><th>拡張子</th><th>件数</th><th>容量</th></tr></thead>
            <tbody>{ext_rows}</tbody>
        </table>
    </details>
    """

    # --- 大容量ファイル Top20 テーブル ---
    large_rows = ""
    for i, item in enumerate(largest, 1):
        large_rows += f"""
        <tr>
            <td class="num">{i}</td>
            <td class="path">{html.escape(item['path'])}</td>
            <td class="num">{format_size(item['size'])}</td>
        </tr>"""

    large_html = f"""
    <details class="section">
        <summary>容量が大きいファイル Top20</summary>
        <table>
            <thead><tr><th>#</th><th>パス</th><th>容量</th></tr></thead>
            <tbody>{large_rows}</tbody>
        </table>
    </details>
    """

    # --- 重複ファイル一覧 ---
    if duplicates is None:
        dup_html = """
        <details class="section">
            <summary>重複ファイル（スキップ）</summary>
            <p>--skip-hash が指定されたためスキップしました。</p>
        </details>
        """
    elif not duplicates:
        dup_html = """
        <details class="section">
            <summary>重複ファイル（0 件）</summary>
            <p>重複ファイルは見つかりませんでした。</p>
        </details>
        """
    else:
        dup_blocks = ""
        # 重複グループを容量の大きい順にソート
        duplicates_sorted = sorted(duplicates, key=lambda g: g[0]["size"], reverse=True)
        for idx, group in enumerate(duplicates_sorted, 1):
            size_str = format_size(group[0]["size"])
            paths = "".join(
                f"<li class='path'>{html.escape(f['path'])}</li>"
                for f in group
            )
            wasted = format_size(group[0]["size"] * (len(group) - 1))
            dup_blocks += f"""
            <div class="dup-group">
                <h3>グループ {idx}（{size_str} × {len(group)} ファイル / 削減可能: {wasted}）</h3>
                <ul>{paths}</ul>
            </div>"""

        total_wasted = sum(g[0]["size"] * (len(g) - 1) for g in duplicates)
        dup_html = f"""
        <details class="section">
            <summary>重複ファイル（{len(duplicates):,} グループ / 削減可能: {format_size(total_wasted)}）</summary>
            {dup_blocks}
        </details>
        """

    # --- HTML全体 ---
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <title>フォルダ整理レポート - {html.escape(scan_root)}</title>
    <style>
        body {{
            font-family: "Segoe UI", "Meiryo", sans-serif;
            max-width: 1100px;
            margin: 0 auto;
            padding: 20px;
            background: #f8f9fa;
            color: #333;
        }}
        h1 {{
            border-bottom: 3px solid #0d6efd;
            padding-bottom: 10px;
        }}
        h2 {{
            color: #0d6efd;
            margin-top: 30px;
        }}
        .summary {{
            background: #fff;
            padding: 15px 20px;
            border-radius: 8px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        .section {{
            background: #fff;
            padding: 15px 20px;
            border-radius: 8px;
            margin-top: 20px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        summary {{
            font-size: 1.3em;
            font-weight: bold;
            color: #0d6efd;
            cursor: pointer;
            padding: 5px 0;
        }}
        summary:hover {{
            color: #0a58ca;
        }}
        table {{
            border-collapse: collapse;
            width: 100%;
            margin-top: 10px;
        }}
        th, td {{
            border: 1px solid #dee2e6;
            padding: 8px 12px;
            text-align: left;
        }}
        th {{
            background: #e9ecef;
        }}
        .num {{
            text-align: right;
            white-space: nowrap;
        }}
        .path {{
            word-break: break-all;
            font-size: 0.9em;
        }}
        .dup-group {{
            border-left: 4px solid #ffc107;
            padding-left: 12px;
            margin: 15px 0;
        }}
        .dup-group h3 {{
            font-size: 0.95em;
            color: #555;
        }}
        .dup-group ul {{
            margin: 5px 0;
            padding-left: 20px;
        }}
        .dup-group li {{
            font-size: 0.9em;
            margin: 2px 0;
        }}
    </style>
</head>
<body>
    <h1>フォルダ整理レポート</h1>
    {summary_html}
    {ext_html}
    {large_html}
    {dup_html}
    <footer style="margin-top:30px; color:#888; font-size:0.85em;">
        生成日時: {time.strftime('%Y-%m-%d %H:%M:%S')}
    </footer>
</body>
</html>"""


def main():
    parser = argparse.ArgumentParser(description="フォルダ整理レポートツール")
    parser.add_argument("--path", default="C:\\", help="スキャン対象パス（デフォルト: C:\\）")
    parser.add_argument("--output", default="output/report.html", help="出力先（デフォルト: output/report.html）")
    parser.add_argument("--skip-hash", action="store_true", help="重複ファイル検出をスキップする")
    parser.add_argument("--json", action="store_true", help="JSON形式で出力する（出力先は output/report.json）")
    parser.add_argument("--top-dup", type=int, default=100, help="JSON出力時に含める重複グループ数（容量大きい順、デフォルト100）")
    args = parser.parse_args()

    scan_root = Path(args.path).resolve()

    # JSON指定時は出力先を変更（既存のreport.htmlを上書きしない）
    if args.json:
        output_path = Path("output/report.json")
    else:
        output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"スキャン開始: {scan_root}")
    start = time.time()

    # 1. ファイル収集
    print("\n[1/4] ファイル収集中...")
    files = walk_files(scan_root)

    if not files:
        print("ファイルが見つかりませんでした。")
        return

    total_size = sum(f["size"] for f in files)

    # 2. 拡張子別集計
    print("[2/4] 拡張子別集計中...")
    ext_summary = summarize_by_ext(files)

    # 3. 大容量ファイル Top20
    print("[3/4] 大容量ファイル抽出中...")
    largest = top_largest(files, 20)

    # 4. 重複検出
    duplicates = None
    if args.skip_hash:
        print("[4/4] 重複検出: スキップ")
    else:
        print("[4/4] 重複ファイル検出中...")
        duplicates = find_duplicates(files)

    # 5. 出力
    elapsed = time.time() - start

    if args.json:
        data = to_summary_dict(
            scan_root=str(scan_root),
            ext_summary=ext_summary,
            largest=largest,
            duplicates=duplicates,
            elapsed=elapsed,
            total_files=len(files),
            total_size=total_size,
            top_dup=args.top_dup,
        )
        output_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    else:
        report = render_html(
            scan_root=str(scan_root),
            ext_summary=ext_summary,
            largest=largest,
            duplicates=duplicates,
            elapsed=elapsed,
            total_files=len(files),
            total_size=total_size,
        )
        output_path.write_text(report, encoding="utf-8")

    print(f"\nレポート出力: {output_path.resolve()}")
    print(f"処理時間: {elapsed:.1f} 秒")

if __name__ == "__main__":
    main()