"""data/*.json 읽기 + 툴이 쓰는 찾기 함수 (MCP와 상관없는 순수 파이썬 — 시험하기 쉽게 따로 둠).

모든 결과에 src(문서 경로#절)를 붙이고, 데이터에 없으면 found=False + "문서에 없음".
"""
import json
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

SEASONS = {"봄": "spring", "여름": "summer", "가을": "autumn", "겨울": "winter",
           "spring": "spring", "summer": "summer", "autumn": "autumn", "fall": "autumn", "winter": "winter"}
SEASON_KO = {"spring": "봄", "summer": "여름", "autumn": "가을", "winter": "겨울"}
HEART_FIRST, HEART_STEP, HEARTS_MAX = 100, 50, 10   # 게임 scripts/heart_math.gd — 1번째 100점, 다음 하트부터 50점씩 더


@lru_cache(maxsize=None)
def load(name: str) -> dict:
    return json.loads((DATA_DIR / f"{name}.json").read_text(encoding="utf-8"))


def not_found(what: str, hint: str = "") -> dict:
    return {"found": False, "message": f"문서에 없음: {what}" + (f" ({hint})" if hint else "")}


def _norm(s: str) -> str:
    return (s or "").replace(" ", "").lower()


# ---------------------------------------------------------------- 마을 사람
def find_npc(name: str) -> dict:
    npcs = load("npcs")["npcs"]
    hits = [n for n in npcs if _norm(n["name"]) == _norm(name)] or \
           [n for n in npcs if _norm(name) and _norm(name) in _norm(n["name"])]
    if not hits:
        return not_found(f"'{name}'라는 마을 사람", "list_npcs로 이름을 확인하세요")
    return {"found": True, "npc": hits[0], "others": [h["name"] for h in hits[1:]] or None}


def list_npcs(job: str | None = None, region: str | None = None, marriageable: bool | None = None) -> dict:
    rows = []
    for n in load("npcs")["npcs"]:
        if job and _norm(job) not in _norm(n["job"]):
            continue
        if region and _norm(region) not in _norm(f"{n['household']} {n['lives_in']}") and \
                not any(_norm(region) == _norm(r["name"]) and n["id"] in (r["residents"] or []) for r in load("regions")["regions"]):
            continue
        if marriageable is not None and n["romanceable"] != marriageable:
            continue
        rows.append({"name": n["name"], "age": n["age"], "job": n["job"], "lives_in": n["lives_in"],
                     "romanceable": n["romanceable"],
                     "birthday": f"{n['birthday']['season_ko']} {n['birthday']['day']}" if n["birthday"] else None,
                     "src": n["src"]["profile"]})
    if not rows:
        return not_found("조건에 맞는 마을 사람", f"job={job}, region={region}, marriageable={marriageable}")
    return {"found": True, "count": len(rows), "npcs": rows}


def birthdays(season: str) -> dict:
    s = SEASONS.get(_norm(season))
    if not s:
        return not_found(f"'{season}' 계절", "봄·여름·가을·겨울 중 하나")
    shown = {n["id"]: n["name"] for n in load("npcs")["npcs"]}
    rows = [{"day": e["day"], "npc": shown.get(e["npc"], e["npc"]), "src": e["src"]}
            for e in load("calendar")["events"] if e["type"] == "birthday" and e["season"] == s]
    return {"found": True, "season": SEASON_KO[s], "count": len(rows), "birthdays": rows}


def festivals(season: str | None = None) -> dict:
    s = SEASONS.get(_norm(season)) if season else None
    if season and not s:
        return not_found(f"'{season}' 계절", "봄·여름·가을·겨울 중 하나")
    rows = [{k: e.get(k) for k in ("season_ko", "day", "type", "name", "desc", "in_game", "src")}
            for e in load("calendar")["events"] if e["type"] != "birthday" and (not s or e["season"] == s)]
    return {"found": True, "count": len(rows), "events": rows,
            "weekly": load("calendar")["weekly"]}


# ---------------------------------------------------------------- 지역 · 균열
def find_region(name: str) -> dict:
    regs = load("regions")["regions"]
    hit = next((r for r in regs if _norm(r["name"]) == _norm(name) or _norm(r["game_id"] or "-") == _norm(name)), None) or \
          next((r for r in regs if _norm(name) and _norm(name) in _norm(r["name"])), None)
    if not hit:
        return not_found(f"'{name}' 지역", "지역: " + ", ".join(r["name"] for r in regs))
    return {"found": True, "region": hit}


def rift_floor(floor: int) -> dict:
    rift = load("rift")
    if not 1 <= floor <= rift["big_rift"]["floors"]:
        return not_found(f"큰 균열 {floor}층", "1~120층")
    z = rift["zones"][(floor - 1) // rift["big_rift"]["zone_length"]]
    kind = "보통 층"
    if floor % 20 == 0:
        kind = "보스 층"
    elif floor % 20 == 10:
        kind = "보상 층(몬스터 없음, 상자 한 번)"
    elif floor % 5 == 0:
        kind = "쉬는 층(돌·광석만)"
    out = {"found": True, "floor": floor, "floor_kind": kind, "zone": z["zone"], "zone_name": z["name"],
           "zone_floors": z["floors"], "darkness": z["darkness"], "ores": z["ores"],
           "monsters": [] if kind != "보통 층" else z["monsters"],
           "special_floor_chance": "보통 층이면 특별한 층이 될 수 있음(석탄 8%·희귀 광석 4%·둥지 4%·별빛 샘 3%)" if kind == "보통 층" else None,
           "src": z["src"] + " · " + rift["big_rift"]["src"]}
    if kind == "보스 층":
        out["boss"] = z["boss"]
        out["unlocks_small_rift"] = z["small_rift_unlocked"]
    return out


def find_item(name: str) -> dict:
    its = load("items")["items"]
    hits = [i for i in its if _norm(i["name"]) == _norm(name) or _norm(i["id"]) == _norm(name)] or \
           [i for i in its if _norm(name) and _norm(name) in _norm(i["name"])]
    if not hits:
        return not_found(f"'{name}' 아이템")
    first = hits[0]
    lovers = [n["name"] for n in load("npcs")["npcs"] if first["name"] in (n["loved_gifts"] or [])]
    recipes = [r["name"] for r in load("recipes")["recipes"] if any(x["id"] == first["id"] for x in (r["ingredients"] or []))]
    return {"found": True, "item": first, "loved_by": lovers or None, "used_in_recipes": recipes or None,
            "others": [h["name"] for h in hits[1:10]] or None}


# ---------------------------------------------------------------- 계산 · 찾기
def heart_points(hearts: float) -> dict:
    if hearts < 0 or hearts > HEARTS_MAX:
        return {"found": False, "message": f"하트는 0~{HEARTS_MAX} 사이"}

    def need(h):
        return HEART_FIRST * h + HEART_STEP * h * (h - 1) // 2
    whole = int(hearts)
    points = round(need(whole) + (hearts - whole) * (HEART_FIRST + HEART_STEP * whole))   # 하트 중간은 다음 하트까지의 비율
    return {"found": True, "hearts": hearts, "affinity": points,
            "rule": f"첫 하트 {HEART_FIRST}점, 다음 하트마다 {HEART_STEP}점씩 더 · 최대 {HEARTS_MAX}하트 {need(HEARTS_MAX)}점 · 하루 첫 대화 +5",
            "talks_needed_from_zero": -(-points // 5),
            "src": load("npcs")["heart_rules"]["src"]}


def _walk(obj, path, out, needle, file):
    if isinstance(obj, dict):
        for k, v in obj.items():
            _walk(v, f"{path}.{k}", out, needle, file)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _walk(v, f"{path}[{i}]", out, needle, file)
    elif isinstance(obj, str) and needle in _norm(obj):
        out.append({"file": f"data/{file}.json", "path": path, "text": obj[:200]})


def search(text: str, limit: int = 20) -> dict:
    needle = _norm(text)
    if not needle:
        return not_found("빈 검색어")
    out = []
    for f in sorted(p.stem for p in DATA_DIR.glob("*.json")):
        _walk(load(f), "", out, needle, f)
    if not out:
        return not_found(f"'{text}'", "data/*.json 어디에도 없음 — search_docs로 원문 문서를 찾아 보세요")
    return {"found": True, "count": len(out), "results": out[:limit]}
