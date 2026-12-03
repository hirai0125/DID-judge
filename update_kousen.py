#!/usr/bin/env python3
"""DID判事くん：工業専用地域データ（kousen.json）の更新スクリプト

国土交通省「都市計画決定GISデータ 全国データ」のGeoJSON（都道府県別zip）から
用途地域のうち工業専用地域だけを取り出し、アプリ用の kousen.json を作ります。

・前回と同じデータ（zipのURLが変わっていない）なら何もしません。
・標準ライブラリだけで動きます（GitHub Actions でそのまま実行できます）。

使い方:  python tools/update_kousen.py [--force] [--out kousen.json]

データの使用許諾条件:
https://www.mlit.go.jp/toshi/tosiko/toshi_tosiko_tk_000087.html
（参考情報としての利用、範囲は概ねの位置、国・自治体は利用による損害の責任を負わない）
"""
import argparse, datetime, io, json, math, re, sys, time, urllib.request, zipfile

TOP = "https://www.mlit.go.jp/toshi/tosiko/toshi_tosiko_tk_000087.html"   # 説明・更新履歴
DL = "https://www.mlit.go.jp/toshi/tosiko/toshi_tosiko_tk_000182.html"    # 都道府県別ダウンロード
BASE = "https://www.mlit.go.jp"
UA = {"User-Agent": "Mozilla/5.0 (DID-hantei-kun data updater)"}


def get(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                return r.read()
        except Exception as e:
            if i == tries - 1:
                raise
            print(f"  retry {url}: {e}", file=sys.stderr)
            time.sleep(10 * (i + 1))


def parse_download_page(html):
    """[(都道府県, GeoJSONのzip URL)] を返す（表の4列目がGeoJSON形式）"""
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 4:
            continue
        pref = re.sub(r"<[^>]+>|\s", "", cells[0])
        m = re.search(r'href="([^"]+\.zip)"', cells[3])
        if pref and m:
            out.append((pref, m.group(1) if m.group(1).startswith("http") else BASE + m.group(1)))
    return out


def parse_update_date(html):
    """更新履歴のうち、GeoJSONを含む最後の日付（なければ最後の日付）"""
    m = re.search(r"更新履歴</td>\s*<td[^>]*>(.*?)</td>", html, re.S)
    if not m:
        return None
    lines = [re.sub(r"<[^>]+>", "", s).strip() for s in re.split(r"<br\s*/?>", m.group(1))]
    lines = [s for s in lines if s]
    pick = [s for s in lines if "GeoJSON" in s] or lines
    d = re.match(r"(令和\d+年\d+月\d+日)", pick[-1])
    return d.group(1) if d else None


def dp(pts, tol):
    """ダグラス・ポイカー法で点を間引く（tolは度。8e-6度≒0.8m）"""
    if len(pts) <= 4:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        L = dx * dx + dy * dy
        md, mi = 0.0, -1
        for i in range(a + 1, b):
            x, y = pts[i]
            t = ((x - x1) * dx + (y - y1) * dy) / L if L else 0.0
            t = max(0.0, min(1.0, t))
            ex, ey = x1 + t * dx - x, y1 + t * dy - y
            d = ex * ex + ey * ey
            if d > md:
                md, mi = d, i
        if md > tol * tol:
            keep[mi] = True
            stack += [(a, mi), (mi, b)]
    r = [p for p, k in zip(pts, keep) if k]
    return r if len(r) >= 4 else pts


def ring_ints(ring):
    pts = dp([(round(x, 6), round(y, 6)) for x, y, *_ in ring], 0.000008)
    out = []
    for x, y in pts:
        out += [round(x * 1e6), round(y * 1e6)]
    return out


def extract(zbytes, pref):
    feats = []
    with zipfile.ZipFile(io.BytesIO(zbytes)) as z:
        for name in z.namelist():
            if not re.search(r"_youto\.geojson$", name, re.I):
                continue
            j = json.loads(z.read(name).decode("utf-8-sig"))
            for f in j.get("features", []):
                pr = f.get("properties") or {}
                if not (str(pr.get("YoutoCode")) == "13" or "工業専用" in str(pr.get("YoutoName") or "")):
                    continue
                g = f.get("geometry") or {}
                polys = [g["coordinates"]] if g.get("type") == "Polygon" else g.get("coordinates", []) if g.get("type") == "MultiPolygon" else []
                for poly in polys:
                    rings = [ring_ints(r) for r in poly if len(r) >= 4]
                    if rings:
                        feats.append([pref, pr.get("Cityname") or "", rings])
    return feats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="kousen.json")
    ap.add_argument("--force", action="store_true", help="変化がなくても作り直す")
    a = ap.parse_args()

    links = parse_download_page(get(DL).decode("utf-8", "replace"))
    if len(links) < 47:
        sys.exit(f"ダウンロードページの都道府県が {len(links)} 件しか見つかりません（ページの形式が変わった可能性）")
    sig = "|".join(u.rsplit("/", 1)[-1] for _, u in links)
    try:
        old = json.load(open(a.out, encoding="utf-8"))
    except Exception:
        old = {}
    if old.get("sig") == sig and not a.force:
        print("変更なし（国交省のデータは前回と同じです）")
        return
    date = parse_update_date(get(TOP).decode("utf-8", "replace")) or "日付不明"

    feats = []
    for pref, url in links:
        f = extract(get(url), pref)
        print(f"{pref}: {len(f)} 区域")
        feats += f
    if len(feats) < 1000:
        sys.exit(f"工業専用地域が {len(feats)} 区域しか取れませんでした（中止）")

    out = {
        "date": date + "修正版",
        "checked": datetime.date.today().isoformat(),
        "src": "国土交通省 都市計画決定GISデータ（用途地域）を加工",
        "sig": sig,
        "f": feats,
    }
    with open(a.out, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"{a.out} を更新しました：{len(feats)} 区域（{out['date']}）")


if __name__ == "__main__":
    main()
