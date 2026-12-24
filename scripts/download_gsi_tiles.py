#!/usr/bin/env python3
"""地理院タイル（淡色地図 pale）を範囲・ズーム指定でローカルへ取得する。

既定はドライラン（枚数だけ表示）。実際に取得するときだけ --apply を付ける。
出典表示は表示側で「国土地理院」等を入れること。
タイルURL形式: https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png
（地理院タイル一覧 https://maps.gsi.go.jp/development/ichiran.html で確認）

保存先の既定は app/web/tiles。共通部品の置き場で、静的配信されるため
ブラウザは /web/tiles/{z}/{x}/{y}.png をそのまま取りに行ける。
地図画面は今後ほかのページでも使う前提で、タイルは共通に置く。
タイル実体はリポジトリに入れない（.gitignore 済み）。

使い方:
  python3 scripts/download_gsi_tiles.py \
      --bbox 138.82,35.18,139.02,35.42 --zoom 11-15
  （枚数を確認したら --apply を付けて再実行）
"""
import argparse, math, sys, time, urllib.request
from pathlib import Path

def lonlat_to_tile(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(max(min(lat, 85.05112878), -85.05112878))
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bbox", required=True,
                    help="西,南,東,北（経度,緯度,経度,緯度）例: 138.82,35.18,139.02,35.42")
    ap.add_argument("--zoom", default="11-15", help="例: 11-15 または 13")
    ap.add_argument("--layer", default="pale", help="pale=淡色地図 / std=標準地図")
    default_out = Path(__file__).resolve().parent.parent / "app" / "web" / "tiles"
    ap.add_argument("--out", default=str(default_out),
                    help="保存先。既定は app/web/tiles。{z}/{x}/{y}.png の形になる")
    ap.add_argument("--sleep", type=float, default=0.2, help="取得間隔（秒）")
    ap.add_argument("--apply", action="store_true", help="実際にダウンロードする")
    a = ap.parse_args()

    west, south, east, north = (float(v) for v in a.bbox.split(","))
    if "-" in a.zoom:
        z0, z1 = (int(v) for v in a.zoom.split("-"))
        zooms = range(z0, z1 + 1)
    else:
        zooms = [int(a.zoom)]

    plan = []
    for z in zooms:
        x0, y1 = lonlat_to_tile(west, south, z)
        x1, y0 = lonlat_to_tile(east, north, z)
        count = (x1 - x0 + 1) * (y1 - y0 + 1)
        plan.append((z, x0, x1, y0, y1, count))
        print(f"z{z}: x {x0}..{x1}, y {y0}..{y1} = {count} 枚")
    total = sum(p[5] for p in plan)
    print(f"合計 {total} 枚（1枚20〜50KBとして約 {total*20//1024}〜{total*50//1024} MB）")
    if not a.apply:
        print("ドライランです。取得するには --apply を付けてください。")
        return

    out = Path(a.out)
    done = skipped = failed = 0
    for z, x0, x1, y0, y1, _ in plan:
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                dest = out / str(z) / str(x) / f"{y}.png"
                if dest.exists() and dest.stat().st_size > 0:
                    skipped += 1
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                url = f"https://cyberjapandata.gsi.go.jp/xyz/{a.layer}/{z}/{x}/{y}.png"
                req = urllib.request.Request(url, headers={"User-Agent": "DataCore-OSS personal tile fetch"})
                try:
                    with urllib.request.urlopen(req, timeout=30) as r:
                        dest.write_bytes(r.read())
                    done += 1
                except Exception as e:
                    failed += 1
                    print(f"失敗 {url}: {e}", file=sys.stderr)
                time.sleep(a.sleep)
    print(f"取得 {done} / 既存スキップ {skipped} / 失敗 {failed}")

if __name__ == "__main__":
    main()
