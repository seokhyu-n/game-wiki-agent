"""화면 목록(SCREENS)대로 컴포넌트와 페이지를 합쳐 out/*.svg, out/*.png를 만든다.

    python build.py                 # 바뀐 화면만 (처음엔 전부)
    python build.py 2-2             # 화면 하나만 (여러 개: build.py 2-2 1-1)
    python build.py --force         # 바뀌지 않았어도 전부 다시
    python build.py --no-png        # SVG만 (Edge 없이 빠르게)
    python build.py --check         # 빌드 뒤 check_out.py 점검까지
    python build.py -j 6            # PNG를 6개씩 동시에 찍음 (기본 4)
    python build.py --out 폴더      # out/ 대신 다른 폴더에 (시험용)

페이지 파일(pages/*.svg) 규칙: <!-- content --> ~ <!-- /content --> 사이만 쓰고,
좌표는 가운데 영역 왼쪽 위가 (0,0). 제목 줄(높이 112)은 page_head가 그리므로 내용은 y=112부터.
frame "bare" 페이지는 1440×900 전체를 직접 그린다(DEPTH 표시도 직접).

바뀐 화면 찾기: 화면마다 입력(build.py · components/*.svg · 그 화면 페이지 · 갈무리 글꼴)의
해시를 out/.build_cache.json에 적어 두고, 같으면서 SVG·PNG가 다 있으면 건너뛴다.
"""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from html import escape
from pathlib import Path

from npc_names import label

HERE = Path(__file__).parent
COMP = HERE / "components"
PAGES = HERE / "pages"
OUT = HERE / "out"
CACHE_NAME = ".build_cache.json"
WIDTH, HEIGHT = 1440, 900
HEADER_H, SIDEBAR_W, CHAT_W = 64, 232, 388
EDGE_CANDIDATES = [
    os.environ.get("EDGE", ""),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
HIGHLIGHT = "#2A3363"      # 선택된 메뉴 바탕 (밤 사이드바 위)
STAR = "#E2B04A"           # 별빛 금색
FONT = "'Noto Sans KR', 'Malgun Gothic', sans-serif"
PIXEL_FONT = HERE / "fonts" / "Galmuri11-Bold.ttf"   # 게임 UI 글꼴 (OFL, fonts/Galmuri_LICENSE.txt)
ITEM_ICONS = HERE / "data" / "item_icons.json"   # 게임 아이템 그림 (item_icons.py가 만듦)
FRAMES = ("full", "nochat", "bare")
SPACES = ("wiki", "studio")
HOME = {"wiki": "0-2", "studio": "0-3"}   # 공간마다 첫 화면 (로고를 누르면 가는 곳)


def sidebar_path(space):
    return COMP / f"sidebar_{space}.svg"

# frame: full = 헤더+메뉴+가운데+채팅 / nochat = 채팅 없이 가운데가 넓음 / bare = 페이지 파일만
# space: wiki = 플레이어 위키(로그인 없이) / studio = 개발자 스튜디오(개발자 로그인 뒤).
#   공간마다 메뉴(components/sidebar_<space>.svg)와 헤더(header.svg의 <!-- wiki --> / <!-- studio --> 블록)가 다름.
#   0-1 첫 화면은 로그인 없이 보이는 입구라 wiki, 00 화면 지도는 만드는 사람용 문서라 studio.
SCREENS = [
    dict(space="wiki", id="0-1", slug="login", depth=0, title="첫 화면", crumb=[],
         frame="bare", nav=None, page="login.svg"),
    dict(space="wiki", id="0-2", slug="dashboard", depth=0, title="위키 홈", crumb=["홈"],
         frame="full", nav="dashboard", page="dashboard.svg"),
    # depth 1: 왼쪽 메뉴에서 한 번
    # ---- 스튜디오(개발자 로그인 뒤). 팀 화면 4장 + 부서 상세(2-10-*)는 gen_studio_pages.py가 data/game_studio.json으로 그림
    dict(space="studio", id="0-3", slug="studio_home", depth=0, title="스튜디오 홈", crumb=["스튜디오"],
         frame="nochat", nav="studio", page="studio_home.svg"),
    dict(space="studio", id="1-16", slug="todo", depth=1, title="내 할 일", crumb=["스튜디오", "내 할 일"],
         frame="nochat", nav="todo", page="todo.svg"),
    dict(space="studio", id="1-15", slug="board", depth=1, title="작업판", crumb=["스튜디오", "작업판"],
         frame="nochat", nav="board", page="board.svg"),
    dict(space="studio", id="1-12", slug="org", depth=1, title="조직도", crumb=["스튜디오", "조직도"],
         frame="nochat", nav="org", page="org.svg"),
    dict(space="studio", id="1-13", slug="performance", depth=1, title="성과", crumb=["스튜디오", "성과"],
         frame="nochat", nav="perf", page="performance.svg"),
    dict(space="studio", id="1-14", slug="worklog", depth=1, title="작업 기록", crumb=["스튜디오", "작업 기록"],
         frame="nochat", nav="worklog", page="worklog.svg"),
    dict(space="wiki", id="1-1", slug="story", depth=1, title="이야기 진행", crumb=["홈", "이야기 진행"],
         frame="full", nav="story", page="story.svg"),
    dict(space="wiki", id="1-2", slug="villagers", depth=1, title="마을 사람들", crumb=["홈", "마을 사람들"],
         frame="full", nav="villagers", page="villagers.svg"),
    dict(space="wiki", id="1-3", slug="map", depth=1, title="지역 지도", crumb=["홈", "지역 지도"],
         frame="full", nav="map", page="map.svg"),
    dict(space="studio", id="1-7", slug="schedule", depth=1, title="데모 진행", crumb=["스튜디오", "데모 진행"],
         frame="nochat", nav="schedule", page="schedule.svg"),
    dict(space="studio", id="1-11", slug="architecture", depth=1, title="구조", crumb=["스튜디오", "구조"],
         frame="nochat", nav="arch", page="architecture.svg"),
    # 게임 정보 (도감·달력·퀘스트) — 메뉴에서 한 번
    dict(space="wiki", id="1-8", slug="codex", depth=1, title="도감", crumb=["홈", "도감"],
         frame="full", nav="codex", page="codex.svg"),
    dict(space="wiki", id="1-9", slug="calendar", depth=1, title="달력", crumb=["홈", "달력"],
         frame="full", nav="calendar", page="calendar.svg"),
    dict(space="wiki", id="1-10", slug="quests", depth=1, title="퀘스트", crumb=["홈", "퀘스트"],
         frame="full", nav="quests", page="quests.svg"),
    dict(space="studio", id="1-4", slug="agent", depth=1, title="에이전트", crumb=["스튜디오", "에이전트"],
         frame="nochat", nav="agent", page="agent.svg"),
    dict(space="studio", id="1-5", slug="settings", depth=1, title="사용자 설정", crumb=["스튜디오", "사용자 설정"],
         frame="nochat", nav="settings", page="settings.svg"),
    dict(space="studio", id="1-6", slug="admin", depth=1, title="관리자 설정", crumb=["스튜디오", "관리자 설정"],
         frame="nochat", nav="admin", page="admin.svg"),
    # depth 2: depth 1 목록에서 하나를 고름 (메뉴는 부모가 선택된 채)
    dict(space="wiki", id="2-1", slug="story_detail", depth=2, title="20층 · 물의 균열", crumb=["홈", "이야기 진행", "20층"],
         frame="full", nav="story", page="story_detail.svg"),
    # 마을 정비 (A3, 1-1 아래 "마을 정비" 띠에서 들어옴) — data/restoration.json ← GAME_DESIGN 8-6
    dict(space="wiki", id="2-7", slug="restoration", depth=2, title="마을 정비", crumb=["홈", "이야기 진행", "마을 정비"],
         frame="full", nav="story", page="restoration.svg"),
    # 바뀐 기록 (A7, 0-2 "최근 들어간 것"·스튜디오 1-7 "바뀐 기록 보기"에서 들어옴) — data/changelog.json, gen_changelog_pages.py
    # 위키 쪽 화면: 위키 메뉴에 개발 일정이 없어 메뉴는 홈(dashboard), 뒤로는 0-2
    dict(space="wiki", id="2-9", slug="changelog", depth=2, title="바뀐 기록", crumb=["홈", "바뀐 기록"],
         frame="full", nav="dashboard", page="changelog.svg"),
    # 가게 목록 (A8, 1-3 지역 지도 아래 "가게 목록" 칩에서 들어옴) — data/shops.json ← 게임 shop_panel.gd · GAME_DESIGN 5-5, gen_shop_romance_pages.py
    dict(space="wiki", id="2-11", slug="shops", depth=2, title="가게 목록", crumb=["홈", "지역 지도", "가게 목록"],
         frame="full", nav="map", page="shops.svg"),
    # 연애·결혼 단계 (A9, 1-2 "연애·결혼 단계" 칩 · NPC 상세 "결혼 가능" 배지에서 들어옴) — data/romance.json
    dict(space="wiki", id="2-12", slug="romance", depth=2, title="연애 · 결혼 단계", crumb=["홈", "마을 사람들", "연애 · 결혼 단계"],
         frame="full", nav="villagers", page="romance.svg"),
    dict(space="wiki", id="2-2", slug="npc_detail", depth=2, title="마린", crumb=["홈", "마을 사람들", "마린"],
         frame="full", nav="villagers", page="npc_detail.svg"),
    # 마을 사람 7명 상세 (1-2 카드에서 들어옴, 마린 2-2와 같은 틀)
    dict(space="wiki", id="2-2a", slug="npc_mina", depth=2, title="미나", crumb=["홈", "마을 사람들", "미나"],
         frame="full", nav="villagers", page="npc_mina.svg"),
    dict(space="wiki", id="2-2b", slug="npc_aria", depth=2, title="아리아", crumb=["홈", "마을 사람들", "아리아"],
         frame="full", nav="villagers", page="npc_aria.svg"),
    dict(space="wiki", id="2-2c", slug="npc_taro", depth=2, title="타로", crumb=["홈", "마을 사람들", "타로"],
         frame="full", nav="villagers", page="npc_taro.svg"),
    dict(space="wiki", id="2-2d", slug="npc_evan", depth=2, title="에반", crumb=["홈", "마을 사람들", "에반"],
         frame="full", nav="villagers", page="npc_evan.svg"),
    dict(space="wiki", id="2-2e", slug="npc_sera", depth=2, title="세라", crumb=["홈", "마을 사람들", "세라"],
         frame="full", nav="villagers", page="npc_sera.svg"),
    dict(space="wiki", id="2-2f", slug="npc_chief", depth=2, title=label("촌장"), crumb=["홈", "마을 사람들", label("촌장")],
         frame="full", nav="villagers", page="npc_chief.svg"),
    dict(space="wiki", id="2-2g", slug="npc_burk", depth=2, title="버크", crumb=["홈", "마을 사람들", "버크"],
         frame="full", nav="villagers", page="npc_burk.svg"),
    dict(space="wiki", id="2-3", slug="region_detail", depth=2, title="운석의 균열", crumb=["홈", "지역 지도", "남쪽 숲", "운석의 균열"],
         frame="full", nav="map", page="region_detail.svg"),
    dict(space="studio", id="2-4", slug="perm", depth=2, title="권한 관리", crumb=["스튜디오", "관리자 설정", "권한 관리"],
         frame="nochat", nav="admin", page="perm.svg"),
    dict(space="studio", id="2-5", slug="system", depth=2, title="시스템 관리", crumb=["스튜디오", "관리자 설정", "시스템 관리"],
         frame="nochat", nav="admin", page="system.svg"),
    dict(space="studio", id="2-6", slug="agents", depth=2, title="에이전트 관리", crumb=["스튜디오", "관리자 설정", "에이전트 관리"],
         frame="nochat", nav="admin", page="agents.svg"),
    # depth 3: 편집·설정 (마지막 단계)
    dict(space="studio", id="3-1", slug="perm_edit", depth=3, title="테스터 A 권한 바꾸기",
         crumb=["스튜디오", "관리자 설정", "권한 관리", "테스터 A"],
         frame="nochat", nav="admin", page="perm_edit.svg"),
    dict(space="studio", id="3-2", slug="agent_tools", depth=3, title="실습 05 에이전트 · 툴",
         crumb=["스튜디오", "관리자 설정", "에이전트 관리", "실습 05 에이전트"],
         frame="nochat", nav="admin", page="agent_tools.svg"),
    dict(space="wiki", id="3-3", slug="monsters", depth=3, title="몬스터",
         crumb=["홈", "지역 지도", "남쪽 숲", "운석의 균열", "몬스터"],
         frame="full", nav="map", page="monsters.svg"),
    # 화면 지도 (화면이 아니라 depth 없음)
    dict(space="studio", id="00", slug="sitemap", depth=None, title="화면 지도", crumb=[],
         frame="bare", nav=None, page="sitemap.svg"),
]


def _add_npc_screens(screens):
    """data/npc_screens.json(gen_npc_pages.py가 만듦)의 '2-2-<영문>' 마을 사람 화면을 2-2g 뒤에 넣는다.

    손으로 그린 8장(2-2, 2-2a~g)은 위 목록에 있으므로 건너뛴다. 파일이 없으면 그대로.
    """
    path = HERE / "data" / "npc_screens.json"
    if not path.exists():
        return screens
    extra = []
    for name, sid in json.loads(path.read_text(encoding="utf-8")).items():
        name = label(name)          # npc_screens.json 열쇠 = npcs.json id
        if not sid.startswith("2-2-"):
            continue
        slug = sid[len("2-2-"):]
        extra.append(dict(space="wiki", id=sid, slug=f"npc_{slug}", depth=2, title=name, crumb=["홈", "마을 사람들", name],
                          frame="full", nav="villagers", page=f"npc_{slug}.svg"))
    at = next(i for i, s in enumerate(screens) if s["id"] == "2-2g") + 1
    return screens[:at] + extra + screens[at:]


SCREENS = _add_npc_screens(SCREENS)


def _add_dept_screens(screens):
    """스튜디오 부서 상세(depth 2): data/game_studio.json departments마다 '2-10-<부서 id>'를 1-14 뒤에 넣는다.

    페이지 pages/dept_<부서 id>.svg는 gen_studio_pages.py가 만든다. 메뉴는 조직도(nav-org), 뒤로는 1-12.
    """
    path = HERE / "data" / "game_studio.json"
    if not path.exists():
        return screens
    extra = [dict(space="studio", id=f"2-10-{d['id']}", slug=f"dept_{d['id']}", depth=2, title=d["name"],
                  crumb=["스튜디오", "조직도", d["name"]], frame="nochat", nav="org", page=f"dept_{d['id']}.svg")
             for d in json.loads(path.read_text(encoding="utf-8")).get("departments") or []]
    at = next(i for i, s in enumerate(screens) if s["id"] == "1-14") + 1
    return screens[:at] + extra + screens[at:]


SCREENS = _add_dept_screens(SCREENS)


REPORT_PAGES = HERE / "data" / "report_pages.json"   # gen_studio_reports.py가 만듦 (2-13 보고서 읽기)


def _report_screen(p, sid=None):
    return dict(space="studio", id=sid or p["id"], slug="report" if sid else "report_" + p["id"][len("2-13-"):], depth=2,
                title=p["title"], crumb=p["crumb"], frame="nochat", nav="worklog", page="report.svg")


def _load_report_screens():
    """보고서 읽기(depth 2): 진짜 화면은 틀 2-13(= 가장 새 보고서 첫 쪽) 한 장, 쪽마다의 화면은 REPORT_SCREENS(뷰어가 틀에 본문만 끼움)."""
    if not REPORT_PAGES.exists():
        return None, []
    pages = json.loads(REPORT_PAGES.read_text(encoding="utf-8"))["pages"]
    out = [dict(_report_screen(p), item_body=p["body"]) for p in pages]
    return _report_screen(pages[0], "2-13"), out


REPORT_TEMPLATE, REPORT_SCREENS = _load_report_screens()
if REPORT_TEMPLATE:
    _at = next(i for i, s in enumerate(SCREENS) if s["id"] == "1-14") + 1
    SCREENS = SCREENS[:_at] + [REPORT_TEMPLATE] + SCREENS[_at:]

ITEM_PAGES = HERE / "data" / "item_pages.json"     # gen_item_pages.py가 만듦 (A2 아이템 상세)
CROP_STAGES = HERE / "data" / "crop_stages.json"   # 작물 자라는 단계 그림 (gen_item_pages.py)
ITEM_BODY_RE = re.compile(r"<!-- item-body -->.*?<!-- /item-body -->", re.S)


def _item_screen(p):
    return dict(space="wiki", id=p["id"], slug="item_" + p["id"][len("2-8-"):], depth=2, title=p["title"], crumb=p["crumb"],
                frame="full", nav="codex", page="item_detail.svg")


def _load_item_screens():
    """아이템 상세(depth 2): 진짜 화면은 틀 1장(template)만 SCREENS에 넣고, 나머지는 ITEM_SCREENS(뷰어가 틀에 본문만 바꿔 끼움).

    ITEM_SCREENS 화면도 id를 주면 build.py가 진짜 SVG·PNG로 만든다 (예: build.py 2-8-cod --out 폴더).
    """
    if not ITEM_PAGES.exists():
        return None, []
    data = json.loads(ITEM_PAGES.read_text(encoding="utf-8"))
    out = []
    for p in data["pages"]:
        s = _item_screen(p)
        s["item_body"] = p["body"]
        out.append(s)
    tpl = next(s for s in out if s["id"] == data["template"])
    return tpl, out


ITEM_TEMPLATE, ITEM_SCREENS = _load_item_screens()
if ITEM_TEMPLATE:
    _at = max(i for i, s in enumerate(SCREENS) if s["id"].startswith("2-2")) + 1
    SCREENS = SCREENS[:_at] + [{k: v for k, v in ITEM_TEMPLATE.items() if k != "item_body"}] + SCREENS[_at:]


VIEWER_SCREENS = ITEM_SCREENS + REPORT_SCREENS     # 진짜 파일 없이 뷰어가 틀에 본문만 바꿔 끼우는 화면


class BuildError(Exception):
    pass


def out_stem(screen):
    return f"{screen['id']}_{screen['slug']}"


# ---------------------------------------------------------------- 화면 목록 점검

def validate_screens(screens=SCREENS, selected=None):
    """빌드 전에 화면 목록이 맞는지 본다. 틀린 점을 모두 모아 BuildError로.

    페이지 파일·메뉴(nav)가 있는지는 selected(이번에 만들 화면 id들, None이면 전부)만 본다.
    """
    errors, seen_id, seen_stem = [], set(), set()
    navs = {sp: set(re.findall(r'id="nav-([a-z_]+)"', sidebar_path(sp).read_text(encoding="utf-8")))
            for sp in SPACES}
    for s in screens:
        sid = s.get("id", "?")
        if s.get("space") not in SPACES:
            errors.append(f"{sid}: space '{s.get('space')}'는 {SPACES} 중 하나여야 함")
            continue
        if sid in seen_id:
            errors.append(f"{sid}: id가 겹침")
        seen_id.add(sid)
        if out_stem(s) in seen_stem:
            errors.append(f"{sid}: 파일 이름 {out_stem(s)}가 겹침")
        seen_stem.add(out_stem(s))
        if s["frame"] not in FRAMES:
            errors.append(f"{sid}: frame '{s['frame']}'는 {FRAMES} 중 하나여야 함")
        if s["depth"] is not None and s["depth"] not in (0, 1, 2, 3):
            errors.append(f"{sid}: depth는 0~3 (지금 {s['depth']})")
        if (selected is None or sid in selected) and not (PAGES / s["page"]).exists():
            errors.append(f"{sid}: 페이지 파일 pages/{s['page']} 없음")
        if s["frame"] != "bare":
            if s["depth"] is None:
                errors.append(f"{sid}: 틀 있는 화면은 depth가 있어야 함")
            if (selected is None or sid in selected) and s["nav"] not in navs[s["space"]]:
                errors.append(f"{sid}: 메뉴 nav-{s['nav']}가 sidebar_{s['space']}.svg에 없음 "
                              f"(있는 것: {sorted(navs[s['space']])})")
    if errors:
        raise BuildError("화면 목록 오류:\n  " + "\n  ".join(errors))


# ---------------------------------------------------------------- SVG 합치기

def read_parts(path):
    text = path.read_text(encoding="utf-8")
    m = re.search(r"<style>(.*?)</style>", text, re.S)
    style = m.group(1) if m else ""
    c = re.search(r"<!-- content -->(.*?)<!-- /content -->", text, re.S)
    if not c:
        raise BuildError(f"{path.name}: <!-- content --> ~ <!-- /content --> 표시가 없음")
    d = re.search(r"<defs>(.*?)</defs>", text, re.S)
    extra = re.sub(r"<style>.*?</style>", "", d.group(1), flags=re.S).strip() if d else ""
    return style, c.group(1), extra


def highlight_nav(sidebar, nav):
    """선택된 메뉴 그룹 하나만 강조색·굵은 글로 바꾼다."""
    # 메뉴 그룹 끝 = 글(</text>) 다음의 </g>. 아이콘 <g>의 </g>에서 끊기면 글이 강조되지 않음
    m = re.search(rf'(<g id="nav-{nav}"[^>]*>.*?</text>\s*</g>)', sidebar, re.S)
    if not m:
        raise BuildError(f"메뉴 nav-{nav} 없음")
    g = m.group(1)
    g = g.replace('class="nav-hl" width="208" height="40" rx="8" fill="none"',
                  f'class="nav-hl" width="208" height="40" rx="8" fill="{HIGHLIGHT}"', 1)
    g = g.replace('class="nav-bar" x="0" y="10" width="3" height="20" rx="1.5" fill="none"',
                  f'class="nav-bar" x="0" y="10" width="3" height="20" rx="1.5" fill="{STAR}"', 1)
    g = g.replace('class="nav-icon"', 'class="nav-icon-on"').replace('class="nav"', 'class="nav-on"')
    return sidebar.replace(m.group(1), g)


def header_for(content, space):
    """header.svg에서 이 공간의 블록(<!-- wiki --> 또는 <!-- studio -->)만 남긴다."""
    for other in SPACES:
        if other != space:
            content = re.sub(rf"<!-- {other} -->.*?<!-- /{other} -->", "", content, flags=re.S)
    return content


STATUS_MARK_RE = re.compile(r'href="#st-(?:on|off|pill)"|class="[^"]*st-plan')


def wants_status_legend(screen):
    """B4: '게임에 있음 / 기획만' 범례 — 표시를 쓰는 화면 + 마을 사람 상세(2-2*) 전부."""
    if str(screen.get("id", "")).startswith("2-2"):
        return True
    page = PAGES / screen["page"]
    return page.exists() and bool(STATUS_MARK_RE.search(page.read_text(encoding="utf-8")))


def page_head(screen):
    _, content, _ = read_parts(COMP / "page_head.svg")
    if screen["depth"] < 2:
        content = re.sub(r"<!-- back -->.*?<!-- /back -->", "", content, flags=re.S)
    if not wants_status_legend(screen):
        content = re.sub(r"\s*<!-- legend:.*?<!-- /legend -->", "", content, flags=re.S)
    return (content.replace("{crumb_x}", "112" if screen["depth"] >= 2 else "32")
            .replace("{crumb}", escape("  /  ".join(screen["crumb"])))
            .replace("{title}", escape(screen["title"]))
            .replace("{depth}", str(screen["depth"])))


def place(name, content, x, y):
    return f'  <!-- ===== {name} ===== -->\n  <g transform="translate({x},{y})">{content.rstrip()}\n  </g>'


def compose(screen):
    styles, parts, defs = [], [], []

    def add(name, path, x, y, transform=None):
        style, content, extra = read_parts(path)
        if extra and extra not in defs:
            defs.append(extra)
        for line in style.strip().splitlines():
            line = line.strip()
            if line and line not in styles:
                styles.append(line)
        if transform:
            content = transform(content)
        parts.append(place(name, content, x, y))

    frame = screen["frame"]
    if frame == "bare":
        add(screen["page"], PAGES / screen["page"], 0, 0)
    else:
        page_w = WIDTH - SIDEBAR_W - (CHAT_W if frame == "full" else 0)
        parts.append(f'  <rect id="page-bg" x="{SIDEBAR_W}" y="{HEADER_H}" width="{page_w}" '
                     f'height="{HEIGHT - HEADER_H}" fill="#f4f6f9"/>')
        add("header.svg", COMP / "header.svg", 0, 0, lambda c: header_for(c, screen["space"]))
        add(sidebar_path(screen["space"]).name, sidebar_path(screen["space"]), 0, HEADER_H,
            lambda c: highlight_nav(c, screen["nav"]))
        add("page_head.svg", COMP / "page_head.svg", SIDEBAR_W, HEADER_H,
            lambda c: page_head(screen))
        body = screen.get("item_body")
        add(screen["page"], PAGES / screen["page"], SIDEBAR_W, HEADER_H,
            (lambda c: ITEM_BODY_RE.sub(lambda m: f"<!-- item-body -->{body}<!-- /item-body -->", c, count=1))
            if body is not None else None)
        if frame == "full":
            add("chat.svg", COMP / "chat.svg", WIDTH - CHAT_W, HEADER_H)

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" font-family="{FONT}">\n'
        "  <defs><style>\n    " + "\n    ".join(styles) + "\n  </style>\n  "
        + "\n  ".join(defs) + "\n  </defs>\n"
        f'  <rect id="background" width="{WIDTH}" height="{HEIGHT}" fill="#f4f6f9"/>\n'
        + "\n".join(parts) + "\n</svg>\n"
    )


def assert_well_formed(svg, screen):
    """잘못된 XML(글 속 &, < 등)을 PNG 찍기 전에 화면 이름·줄 번호와 함께 알려 준다."""
    try:
        ET.fromstring(svg)
    except ET.ParseError as e:
        line = e.position[0]
        src = svg.splitlines()[line - 1].strip()[:120] if line else ""
        raise BuildError(f"{out_stem(screen)}: XML 오류 {e} — 해당 줄: {src}") from None
    left = sorted(set(re.findall(r"\{(?:crumb_x|crumb|title|depth)\}", svg)))
    if left:
        raise BuildError(f"{out_stem(screen)}: 채워지지 않은 자리 {left}")


@lru_cache(maxsize=1)
def _pixel_font_bytes():
    return PIXEL_FONT.read_bytes()


def _pixel_text(svg):
    """갈무리로 그려지는 글만: class="px" 또는 <style>에서 font-family가 Galmuri인 class(.big·.floor 등)가
    자기나 조상에 있는 <text>·<tspan>의 글. (예전엔 화면의 모든 글자를 넣어 글꼴 조각이 컸음)"""
    classes = {"px"} | set(re.findall(r"\.([\w-]+)\s*\{[^}]*Galmuri", svg))
    root = ET.fromstring(svg)
    out = []

    def walk(el, on):
        on = on or bool(classes & set((el.get("class") or "").split()))
        if on and el.tag.rsplit("}", 1)[-1] in ("text", "tspan"):
            out.append(el.text or "")
        for ch in el:
            walk(ch, on)
            if on:
                out.append(ch.tail or "")
    walk(root, False)
    return "".join(out)


def embed_pixel_font(svg, extra=""):
    """갈무리 글(_pixel_text)이 있으면 그 글자만 갈무리에서 잘라 base64 @font-face로 넣는다.

    extra: 이 SVG에 나중에 끼워 넣을 SVG 조각(뷰어의 아이템 틀) — 그 안의 갈무리 글자도 같이 넣는다."""
    if 'class="px' not in svg:
        return svg
    import logging
    from fontTools import subset
    from fontTools.ttLib import TTFont
    logging.getLogger("fontTools").setLevel(logging.ERROR)   # 갈무리 굵기 표시 경고(무해) 숨김
    style = "".join(re.findall(r"<style>.*?</style>", svg, re.S))
    text = _pixel_text(svg) + (_pixel_text(f'<svg xmlns="http://www.w3.org/2000/svg">{style}{extra}</svg>')
                               if extra else "")
    chars = set(text) | set("0123456789DEPTH ")
    font = TTFont(io.BytesIO(_pixel_font_bytes()), recalcTimestamp=False)  # 같은 입력 → 같은 결과
    sub = subset.Subsetter(subset.Options())
    sub.populate(text="".join(sorted(chars)))
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    face = ("@font-face { font-family: 'Galmuri'; src: url(data:font/ttf;base64,"
            + base64.b64encode(buf.getvalue()).decode() + ") format('truetype'); }")
    return re.sub(r"<style>", lambda m: "<style>\n    " + face, svg, count=1)


@lru_cache(maxsize=1)
def _item_icons():
    return json.loads(ITEM_ICONS.read_text(encoding="utf-8"))["icons"] if ITEM_ICONS.exists() else {}


@lru_cache(maxsize=1)
def _crop_stages():
    return json.loads(CROP_STAGES.read_text(encoding="utf-8"))["stages"] if CROP_STAGES.exists() else {}


ATLAS_COLS = 8      # 아틀라스 한 줄에 그림 몇 개 (8·16·32 중 8이 가장 작았음, 1-8 기준)


def icon_atlas(used, icons):
    """쓰인 아이템 그림(모두 16×16일 때만)을 한 장 PNG로 묶고, 그림마다 그 칸만 보이는 <symbol>을 만든다.

    <symbol id="it-<id>" viewBox="x y 16 16"><use href="#icon-atlas"/></symbol> — 쓰는 쪽(href="#it-<id>")은 그대로.
    PNG 하나라 파일 머리(약 70바이트 × 그림 수)가 한 번만 들고, 압축도 그림끼리 같이 됨. 픽셀은 그대로(손실 없음).
    그림 크기가 다르면 None(따로 넣음)."""
    if not used or any(icons[i]["size"] != 16 for i in used):
        return None
    from item_icons import png_read, png_write     # 손실 없는 PNG 읽기·쓰기 (게임 그림 줄일 때 쓰는 것과 같음)
    n = min(ATLAS_COLS, len(used))
    w, h = n * 16, -(-len(used) // n) * 16
    px = [(0, 0, 0, 0)] * (w * h)
    for k, iid in enumerate(used):
        _, _, p = png_read(base64.b64decode(icons[iid]["png"]))
        ox, oy = (k % n) * 16, (k // n) * 16
        for y in range(16):
            px[(oy + y) * w + ox:(oy + y) * w + ox + 16] = p[y * 16:(y + 1) * 16]
    png = base64.b64encode(png_write(w, h, px)).decode()
    return (f'<image id="icon-atlas" width="{w}" height="{h}" style="image-rendering: pixelated" '
            f'href="data:image/png;base64,{png}"/>'
            + "".join(f'<symbol id="it-{iid}" viewBox="{(k % n) * 16} {(k // n) * 16} 16 16"><use href="#icon-atlas"/></symbol>'
                      for k, iid in enumerate(used)))


def embed_item_icons(svg, screen=None, extra=""):
    """href="#it-<id>"(아이템 그림)·"#st-<id>-<n>"(작물 단계 그림)이 있으면 쓰인 것만 <symbol>(base64 PNG)로 넣는다.

    같은 그림은 한 번만. extra: 나중에 끼워 넣을 글(뷰어의 아이템 틀) — 거기 쓰인 그림도 같이 넣는다."""
    used = sorted(set(re.findall(r'href="#it-(\w+)"', svg + extra)))
    stages = sorted(set(re.findall(r'href="#st-(\w+)-(\d+)"', svg + extra)))
    if not used and not stages:
        return svg
    icons, crops = _item_icons(), _crop_stages()
    missing = [i for i in used if i not in icons]
    if missing:
        raise BuildError(f"{out_stem(screen) if screen else ''}: data/item_icons.json에 그림 없음 {missing} "
                         "— python item_icons.py로 다시 만드세요")
    missing = [f"{c}-{n}" for c, n in stages if c not in crops or int(n) >= len(crops[c])]
    if missing:
        raise BuildError(f"{out_stem(screen) if screen else ''}: data/crop_stages.json에 단계 그림 없음 {missing} "
                         "— python gen_item_pages.py로 다시 만드세요")
    syms = "".join(
        f'<symbol id="it-{i}" viewBox="0 0 {icons[i]["size"]} {icons[i]["size"]}">'
        f'<image width="{icons[i]["size"]}" height="{icons[i]["size"]}" '
        f'href="data:image/png;base64,{icons[i]["png"]}"/></symbol>' for i in used)
    atlas = icon_atlas(used, icons)
    if atlas and len(atlas) < len(syms):     # 그림이 많은 화면(1-8 도감 206개)은 한 장으로 묶는 쪽이 훨씬 작음
        syms = atlas
    for c, n in stages:
        w, h = crops[c][int(n)]["size"]
        syms += (f'<symbol id="st-{c}-{n}" viewBox="0 0 {w} {h}"><image width="{w}" height="{h}" '
                 f'href="data:image/png;base64,{crops[c][int(n)]["png"]}"/></symbol>')
    svg = svg.replace("<style>\n", "<style>\n    symbol[id^=\"it-\"] image, symbol[id^=\"st-\"] image "
                      "{ image-rendering: pixelated; }\n", 1)
    return svg.replace("\n  </defs>\n", "\n  " + syms + "\n  </defs>\n", 1)


def render_svg(screen, extra=""):
    """화면 SVG. extra = 나중에 끼워 넣을 글(뷰어의 아이템 틀이 다른 아이템 본문을 그릴 때 쓸 그림·글자)."""
    svg = embed_item_icons(compose(screen), screen, extra)
    assert_well_formed(svg, screen)
    return embed_pixel_font(svg, extra)


# ---------------------------------------------------------------- PNG

def find_edge():
    for p in EDGE_CANDIDATES:
        if p and Path(p).exists():
            return p
    found = shutil.which("msedge")
    if found:
        return found
    raise BuildError("Edge(msedge.exe)를 찾지 못함 — 환경 변수 EDGE에 경로를 넣거나 --no-png로 SVG만 만드세요")


def to_png(svg_path, png_path, edge=None, retries=1):
    """Edge headless로 1440×900 PNG를 찍는다.

    화면마다 자기 임시 폴더(HTML·Edge 프로필·PNG)를 써서 동시에 여러 개 찍어도 겹치지 않고,
    다 찍힌 PNG만 out/으로 옮긴다. 실패하면 BuildError (예전 PNG는 지워 둠 — 낡은 그림이 남지 않게).
    """
    edge = edge or find_edge()
    png_path.unlink(missing_ok=True)
    last = ""
    for attempt in range(retries + 1):
        tmp = Path(tempfile.mkdtemp(prefix="svgbuild_"))
        try:
            html = tmp / "render.html"
            shot = tmp / "shot.png"
            html.write_text(
                "<!DOCTYPE html><html><head><meta charset='utf-8'><style>html,body{margin:0;overflow:hidden}"
                "</style></head><body>" + svg_path.read_text(encoding="utf-8") + "</body></html>",
                encoding="utf-8")
            try:
                r = subprocess.run([edge, "--headless", "--disable-gpu", "--hide-scrollbars",
                                    "--no-first-run", "--disable-extensions",
                                    f"--user-data-dir={tmp / 'profile'}",
                                    "--force-device-scale-factor=1", f"--window-size={WIDTH},{HEIGHT}",
                                    f"--screenshot={shot}", html.as_uri()],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
                last = f"Edge 종료 코드 {r.returncode}"
            except subprocess.TimeoutExpired:
                last = "Edge 60초 시간 초과"
            for _ in range(30):
                if shot.exists() and shot.stat().st_size > 0:
                    break
                time.sleep(0.1)
            if shot.exists() and shot.stat().st_size > 0:
                os.replace(shot, png_path)
                return png_path
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    raise BuildError(f"{png_path.name}: PNG를 못 찍음 ({retries + 1}번 시도, {last})")


# ---------------------------------------------------------------- 캐시

def _sha(*chunks):
    h = hashlib.sha256()
    for c in chunks:
        h.update(c if isinstance(c, bytes) else c.encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()


@lru_cache(maxsize=1)
def _shared_inputs_hash():
    files = ([Path(__file__)] + sorted(COMP.glob("*.svg")) + [PIXEL_FONT]
             + [f for f in (ITEM_ICONS, CROP_STAGES) if f.exists()])
    return _sha(*(f.name.encode() + b"\0" + f.read_bytes() for f in files))


def input_hash(screen):
    return _sha(_shared_inputs_hash(), json.dumps(screen, ensure_ascii=False, sort_keys=True),
                (PAGES / screen["page"]).read_bytes())


def load_cache(out):
    try:
        return json.loads((out / CACHE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(out, cache):
    tmp = out / (CACHE_NAME + ".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, out / CACHE_NAME)


# ---------------------------------------------------------------- 빌드

def write_atomic(path, text):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def select(ids):
    if not ids:
        return list(SCREENS)
    every = SCREENS + [s for s in VIEWER_SCREENS if s["id"] not in {x["id"] for x in SCREENS}]
    known = {s["id"] for s in every}
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise BuildError(f"없는 화면 id {unknown} — 있는 것: {' '.join(s['id'] for s in SCREENS)} "
                         f"(+ 아이템 상세 2-8-* {len(ITEM_SCREENS)}개 · 보고서 2-13-* {len(REPORT_SCREENS)}쪽)")
    return [s for s in every if s["id"] in ids]


def build(only=None, *, out=None, png=True, force=False, jobs=4, log=print):
    """화면을 만든다. only: 화면 id 하나(문자열) 또는 여러 개(리스트). 만든 SVG 경로 목록을 돌려준다.

    실패한 화면이 있어도 나머지는 끝까지 만들고, 마지막에 BuildError로 모아서 알린다.
    """
    out = Path(out) if out else OUT
    out.mkdir(parents=True, exist_ok=True)
    screens = select([only] if isinstance(only, str) else only)
    validate_screens(selected={s["id"] for s in screens})
    cache = load_cache(out)
    edge = find_edge() if png else None
    made, skipped, errors, to_shoot = [], 0, [], []
    t0 = time.perf_counter()

    for screen in screens:
        stem = out_stem(screen)
        svg_path, png_path = out / f"{stem}.svg", out / f"{stem}.png"
        key = input_hash(screen)
        entry = cache.get(stem, {})
        fresh = (not force and entry.get("hash") == key and svg_path.exists()
                 and (not png or (entry.get("png") and png_path.exists())))
        if fresh:
            skipped += 1
            continue
        try:
            write_atomic(svg_path, render_svg(screen))
        except BuildError as e:
            errors.append(str(e))
            cache.pop(stem, None)
            continue
        cache[stem] = {"hash": key, "png": False}
        made.append(svg_path)
        if png:
            to_shoot.append((stem, svg_path, png_path))
        else:
            log("만듦:", svg_path.name)

    def shoot(item):
        stem, svg_path, png_path = item
        to_png(svg_path, png_path, edge)
        return stem, svg_path

    if to_shoot:
        with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            futures = [pool.submit(shoot, it) for it in to_shoot]
            for f, (stem, svg_path, _) in zip(futures, to_shoot):
                try:
                    f.result()
                    cache[stem]["png"] = True
                    log("만듦:", svg_path.name, "+ png")
                except BuildError as e:
                    errors.append(str(e))

    save_cache(out, cache)
    log(f"= {len(made)}장 만듦 · {skipped}장 그대로(바뀐 것 없음) · 오류 {len(errors)} · "
        f"{time.perf_counter() - t0:.1f}초")
    if errors:
        raise BuildError("빌드 실패:\n  " + "\n  ".join(errors))
    return made


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):          # Windows 콘솔에서 한글이 깨지지 않게
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="SVG 화면 빌드")
    ap.add_argument("ids", nargs="*", help="만들 화면 id (없으면 전부)")
    ap.add_argument("--force", action="store_true", help="바뀌지 않았어도 다시 만듦")
    ap.add_argument("--no-png", action="store_true", help="PNG를 찍지 않음")
    ap.add_argument("--check", action="store_true", help="빌드 뒤 check_out 점검")
    ap.add_argument("-j", "--jobs", type=int, default=4, help="동시에 찍을 PNG 수 (기본 4)")
    ap.add_argument("--out", help="출력 폴더 (기본 out/)")
    a = ap.parse_args(argv)
    try:
        build(a.ids or None, out=a.out, png=not a.no_png, force=a.force or bool(a.ids), jobs=a.jobs)
    except BuildError as e:
        print("오류:", e, file=sys.stderr)
        return 1
    if a.check:
        import check_out
        return check_out.main(["--out", a.out] if a.out else [], png=not a.no_png)
    return 0


if __name__ == "__main__":
    sys.exit(main())
