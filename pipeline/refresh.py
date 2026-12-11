"""게임이 바뀐 뒤 이 사이트를 한 번에 최신화한다.

    .venv\\Scripts\\python.exe refresh.py                  # 전부
    .venv\\Scripts\\python.exe refresh.py --art            # 게임 그림(아이템·사람 얼굴)도 다시
    .venv\\Scripts\\python.exe refresh.py --game D:/게임/village-rpg-godot

하는 일: 게임 저장소의 커밋된 것만 임시 폴더에 복사(git clone --shared) → 거기서 자료 뽑기 → 화면 그리기 → 빌드 → 점검 → 뷰어.
- 게임 저장소는 읽기만. 커밋 안 된 수정은 들어가지 않고, 건드리지도 않음. 임시 복사본은 끝나면(실패해도) 지움.
- 게임이 글을 번역표로 옮겨 코드에 열쇠만 남았으면, 복사본 안에서 한국어로 되돌린 뒤 뽑음(korean_back).
- 한 단계라도 실패하면 거기서 멈추고 어디서 왜 멈췄는지 알려 줌(종료 코드 1).
- 게임 저장소 자리: --game → 환경 변수 GAME_REPO → 아래 CANDIDATES에서 있는 것.
- 커밋·푸시·게시는 하지 않음.
"""
import argparse
import csv
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "village-rpg-godot"          # 복사본 폴더 이름 — 스튜디오 홈에 그대로 나옴
CANDIDATES = []                     # 자주 쓰는 게임 저장소 자리를 적어 두는 곳
STEPS = [
    ("게임 문서·코드에서 자료 뽑기", "mcp_server/tools/extract_data.py"),
    ("자료 더 뽑기", "mcp_server/tools/extract_more.py"),
    ("바뀐 기록 뽑기", "mcp_server/tools/extract_changelog.py"),
    ("부서 기록 뽑기(스튜디오)", "tools/extract_game_studio.py"),
    ("마을 사람 화면", "gen_npc_pages.py"),
    ("아이템 화면", "gen_item_pages.py"),
    ("달력 화면", "gen_calendar_pages.py"),
    ("적성 탭", "gen_aptitude_tab.py"),
    ("바뀐 기록 화면", "gen_changelog_pages.py"),
    ("마을 사람 생일", "gen_villager_birthdays.py"),
    ("가게·연애 화면", "gen_shop_romance_pages.py"),
    ("스튜디오 화면", "gen_studio_pages.py"),
    ("그림 만들기(build)", "build.py"),
    ("점검", "check_out.py"),
    ("뷰어 만들기", "make_viewer.py"),
]
ART = [("게임 아이템 그림", "item_icons.py"), ("사람 얼굴 그림", "tools/make_portraits.py")]


class Stop(Exception):
    """여기서 멈춤 — 글 = 사람이 읽을 까닭."""


def run(cmd, env=None):
    r = subprocess.run(cmd, cwd=HERE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout.decode("utf-8", "replace").strip()


def find_game(arg):
    if arg:
        tries, where = [arg], "--game에 적은 자리"
    elif os.environ.get("GAME_REPO"):
        tries, where = [os.environ["GAME_REPO"]], "환경 변수 GAME_REPO가 가리키는 자리"
    else:
        tries, where = CANDIDATES, "CANDIDATES에 적은 자리"
    for p in tries:
        if (Path(p) / "project.godot").exists():
            return Path(p)
    raise Stop(f"게임 저장소를 못 찾았어요 — {where}:\n    " + "\n    ".join(tries)
               + "\n  다른 자리라면 --game 뒤에 경로를 적거나 환경 변수 GAME_REPO를 정해 주세요.")


def copy_game(src, tmp):
    """커밋된 것만 담은 복사본. --shared라 파일 기록을 복사하지 않아 빠름."""
    dst = Path(tmp) / NAME
    try:
        code, out = run(["git", "clone", "--quiet", "--shared", str(src), str(dst)])
    except FileNotFoundError:
        raise Stop("git을 찾지 못했어요 — git이 깔려 있는지 확인해 주세요.") from None
    if code:
        raise Stop(f"게임 저장소 복사가 안 됐어요({src}):\n{tail(out)}")
    _, head = run(["git", "-C", str(dst), "log", "-1", "--format=%h · %ad · %s", "--date=format:%Y-%m-%d %H:%M"])
    return dst, head


def korean_back(copy):
    """게임이 화면 글을 번역표(locale/*.csv)로 옮긴 뒤(작업 347) 코드·자료에는 "ITEM_ACORN_NAME" 같은 열쇠만 남음.
    추출기는 한국어 글을 읽으므로, 임시 복사본 안에서만 열쇠를 번역표의 ko 글로 되돌림. 번역표가 없으면 아무 일도 안 함.
    돌려줌: (되돌린 열쇠 수, 번역표에서 못 찾은 이름 열쇠들)"""
    ko = {}
    for f in sorted((copy / "locale").glob("*.csv")):
        with open(f, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("keys") and row.get("ko"):
                    ko[row["keys"]] = row["ko"]
    if not ko:
        return 0, set()
    key = re.compile(r'"([A-Z][A-Z0-9_]+)"')
    name_key = re.compile(r"(?:ITEM|FISH|MONSTER|APTITUDE|MINE)_\w+_(?:NAME|LABEL|TITLE)")
    used, missing = set(), set()

    def one(m):
        k = m[1]
        if k in ko:
            used.add(k)
            return '"' + ko[k].replace('"', '\\"').replace("\n", "\\n") + '"'
        if name_key.fullmatch(k):
            missing.add(k)
        return m[0]

    for f in [*(copy / "scripts").rglob("*.gd"), *(copy / "autoload").rglob("*.gd"), *(copy / "data").rglob("*.tres")]:
        text = f.read_text(encoding="utf-8")
        new = key.sub(one, text)
        # const ZONES_RAW := [...] + static var ZONES(get: Loc.table("mine_data.ZONES", ZONES_RAW)) → const ZONES := [...]
        for name in re.findall(r'Loc\.table\("\w+\.(\w+)", \1_RAW\)', new):
            new = re.sub(rf"^static var {name}\b.*\n(?:\t.*\n?)*", "", new, flags=re.M)
            new = re.sub(rf"\b{name}_RAW\b", name, new)
        if new != text:
            f.write_text(new, encoding="utf-8", newline="\n")
    return len(used), missing


def remove(path):
    """임시 폴더 지우기 — git이 만든 읽기 전용 파일도."""
    def force(fn, p, _):
        try:
            os.chmod(p, stat.S_IWRITE)
            fn(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=force)
    if Path(path).exists():
        print(f"알림: 임시 폴더를 다 못 지웠어요 — 직접 지워도 돼요: {path}")


def tail(text, n=15):
    return "\n".join("    " + x for x in text.splitlines()[-n:]) or "    (아무 말 없이 멈춤)"


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="게임이 바뀐 뒤 사이트를 한 번에 최신화")
    ap.add_argument("--game", help="게임 저장소 자리 (없으면 GAME_REPO → CANDIDATES)")
    ap.add_argument("--art", action="store_true", help="게임 그림(아이템·사람 얼굴)도 다시 뽑기")
    a = ap.parse_args(argv)
    t0 = time.perf_counter()
    tmp = None
    try:
        game = find_game(a.game)
        print(f"게임 저장소: {game} (읽기만)")
        tmp = tempfile.mkdtemp(prefix="wiki_refresh_")
        copy, head = copy_game(game, tmp)
        print(f"커밋된 것만 복사함: {head}")
        n, missing = korean_back(copy)
        if n:
            print(f"번역표로 옮긴 글 {n}개를 복사본에서 한국어로 되돌림")
        if missing:
            print(f"주의: 번역표에 없는 이름 {len(missing)}개 — {', '.join(sorted(missing)[:5])}")
        env = dict(os.environ, GAME_REPO=copy.as_posix(), PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        steps = STEPS[:4] + (ART if a.art else []) + STEPS[4:]
        for i, (what, script) in enumerate(steps, 1):
            print(f"[{i}/{len(steps)}] {what} … ", end="", flush=True)
            if not (HERE / script).exists():
                print("실패")
                raise Stop(f"{i}번째 '{what}' — {script} 파일이 없어요.")
            t = time.perf_counter()
            code, out = run([sys.executable, "-X", "utf8", str(HERE / script)], env)
            if code:
                print("실패")
                raise Stop(f"{i}번째 '{what}'({script})에서 멈췄어요. 뒤 단계는 하지 않았어요. 마지막에 나온 말:\n{tail(out)}")
            last = out.splitlines()[-1] if out else ""
            print(f"됨 ({time.perf_counter() - t:.0f}초) {last[:110]}")
            for ln in out.splitlines():
                if ln.startswith(("WARN", "경고", "주의")):
                    print("      " + ln)
    except Stop as e:
        print(f"\n멈춤: {e}")
        return 1
    except KeyboardInterrupt:
        print("\n멈춤: 사용자가 멈췄어요.")
        return 1
    finally:
        if tmp:
            remove(tmp)
    print(f"다 됐어요 ({time.perf_counter() - t0:.0f}초) — out\\viewer.html을 열어 보세요. 커밋·게시는 따로.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
