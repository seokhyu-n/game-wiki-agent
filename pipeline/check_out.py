"""out/ 결과 점검: python check_out.py [--out 폴더] [--no-png]  (문제 있으면 이유 출력 후 종료 코드 1)

FAIL = 고쳐야 함 / WARN = 알아 두면 좋음(종료 코드에는 영향 없음)
"""
import argparse
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from build import CACHE_NAME, HEIGHT, HIGHLIGHT, OUT, SCREENS, VIEWER_SCREENS, WIDTH, out_stem

NS = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}href"
MAX_SVG_KB = 200     # 이보다 크면 경고 (글꼴을 통째로 넣는 실수 등)


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def check(screen, out=OUT, png=True):
    """화면 하나를 점검해 (오류 목록, 경고 목록)을 돌려준다."""
    errors, warns = [], []
    stem = out_stem(screen)
    svg, png_path = out / f"{stem}.svg", out / f"{stem}.png"
    if not svg.exists():
        return [f"{stem}: SVG 없음"], warns
    try:
        root = ET.parse(svg).getroot()
    except ET.ParseError as e:
        return [f"{stem}: XML 오류 {e}"], warns
    if (root.get("width"), root.get("height")) != (str(WIDTH), str(HEIGHT)):
        errors.append(f"{stem}: 크기가 {WIDTH}x{HEIGHT} 아님")
    if png:
        if not png_path.exists():
            errors.append(f"{stem}: PNG 없음")
        elif png_size(png_path) != (WIDTH, HEIGHT):
            errors.append(f"{stem}: PNG 크기 {png_size(png_path)}")
        elif png_path.stat().st_mtime + 1 < svg.stat().st_mtime:
            errors.append(f"{stem}: PNG가 SVG보다 오래됨 (다시 찍어야 함)")

    raw = svg.read_text(encoding="utf-8")
    all_ids = [el.get("id") for el in root.iter() if el.get("id")]
    ids = set(all_ids)
    dup = sorted({i for i in all_ids if all_ids.count(i) > 1})
    if dup:
        warns.append(f"{stem}: id가 겹침 {dup[:8]}{' …' if len(dup) > 8 else ''}")
    for ref in sorted(set(re.findall(r"url\(#([^)]+)\)", raw))):
        if ref not in ids:
            errors.append(f"{stem}: url(#{ref})가 가리키는 정의 없음")
    hrefs = {(el.get("href") or el.get(XLINK) or "") for el in root.iter()}
    for ref in sorted(h[1:] for h in hrefs if h.startswith("#")):
        if ref not in ids:
            errors.append(f"{stem}: href=\"#{ref}\"가 가리키는 정의 없음")
    known = {s["id"] for s in SCREENS} | {s["id"] for s in VIEWER_SCREENS}   # 아이템 상세·보고서는 뷰어가 틀로 그림
    for go in sorted(set(re.findall(r'data-go="([^"]*)"', raw))):
        if go not in known:
            errors.append(f"{stem}: data-go=\"{go}\"는 없는 화면")
    if screen["space"] == "studio" and 'data-placeholder="true"' in raw:
        errors.append(f"{stem}: 아직 자리표(준비 중) — gen_studio_pages.py를 돌렸는지")
    left = sorted(set(re.findall(r"\{(?:crumb_x|crumb|title|depth)\}", raw)))
    if left:
        errors.append(f"{stem}: 채워지지 않은 자리 {left}")
    if 'class="px' in raw and "font-family: 'Galmuri'" not in raw:
        errors.append(f"{stem}: 갈무리 글꼴이 안 붙음")
    kb = svg.stat().st_size / 1024
    if kb > MAX_SVG_KB:
        warns.append(f"{stem}: SVG가 {kb:.0f}KB (기준 {MAX_SVG_KB}KB)")

    texts = "".join(t.text or "" for t in root.iter(f"{NS}text"))
    texts += "".join(t.text or "" for t in root.iter(f"{NS}tspan"))
    if screen["depth"] is not None and f"DEPTH {screen['depth']}" not in texts:
        errors.append(f"{stem}: 'DEPTH {screen['depth']}' 글 없음")
    if screen["frame"] != "bare":
        # 공간(space)마다 메뉴가 두 벌: sidebar_wiki.svg / sidebar_studio.svg (<g id="sidebar" data-space="...">)
        side = next((g for g in root.iter(f"{NS}g") if g.get("id") == "sidebar"), None)
        got = side.get("data-space") if side is not None else None
        if got != screen["space"]:
            errors.append(f"{stem}: 메뉴가 '{got}' 것 (이 화면은 space '{screen['space']}')")
        badge = "header-studio-badge" in ids
        if badge != (screen["space"] == "studio"):
            errors.append(f"{stem}: 헤더가 공간과 안 맞음 (STUDIO 배지 {'있음' if badge else '없음'}, space "
                          f"'{screen['space']}')")
        if screen["title"] not in texts:
            errors.append(f"{stem}: 제목 '{screen['title']}'이 화면에 없음")
        nav = next((g for g in root.iter(f"{NS}g") if g.get("id") == f"nav-{screen['nav']}"), None)
        if nav is None:
            errors.append(f"{stem}: 메뉴 nav-{screen['nav']} 없음")
        elif not any(r.get("fill") == HIGHLIGHT for r in nav.iter(f"{NS}rect")):
            errors.append(f"{stem}: 메뉴 nav-{screen['nav']}가 강조되지 않음")
        elif not any(t.get("class") == "nav-on" for t in nav.iter(f"{NS}text")):
            errors.append(f"{stem}: 메뉴 nav-{screen['nav']} 글이 굵게(nav-on) 바뀌지 않음")
        others = [g.get("id") for g in root.iter(f"{NS}g")
                  if (g.get("id") or "").startswith("nav-") and g.get("id") != f"nav-{screen['nav']}"
                  and any(r.get("fill") == HIGHLIGHT for r in g.iter(f"{NS}rect"))]
        if others:
            errors.append(f"{stem}: 다른 메뉴도 강조됨 {others}")
    return errors, warns


def leftovers(out=OUT):
    """화면 목록에 없는 out/ 파일·임시 파일 (화면 이름을 바꾼 뒤 남은 옛 그림 등)."""
    known = {out_stem(s) for s in SCREENS}
    keep = {"viewer.html", CACHE_NAME}
    return sorted(p.name for p in out.iterdir()
                  if p.is_file() and p.name not in keep
                  and not (p.suffix in (".svg", ".png") and p.stem in known))


def main(argv=None, png=True):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="out/ 결과 점검")
    ap.add_argument("--out", help="점검할 폴더 (기본 out/)")
    ap.add_argument("--no-png", action="store_true", help="PNG 점검 건너뜀")
    a = ap.parse_args(argv)
    out = Path(a.out) if a.out else OUT
    png = png and not a.no_png
    errors, warns = [], []
    for s in SCREENS:
        e, w = check(s, out, png)
        errors += e
        warns += w
    extra = leftovers(out)
    if extra:
        warns.append(f"화면 목록에 없는 파일 {extra}")
    for w in warns:
        print("WARN", w)
    for e in errors:
        print("FAIL", e)
    if errors:
        return 1
    print(f"OK {len(SCREENS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
