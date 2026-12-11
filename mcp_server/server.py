"""마을 RPG 게임 위키 · MCP 서버 (실습 05 + 실습 06)

- 실습 05: FastMCP + Streamable HTTP. 내 PC(127.0.0.1)에서만 열림. 포트는 .env MCP_PORT(기본 8010).
- 실습 06: MCP_TOKEN 토큰 인증(없으면 서버가 시작하지 않음) + 문서 의미 검색 search_docs.
- 데이터: ../data/*.json 만 읽음(게임 저장소는 search_docs가 docs/를 읽기만 함). 모든 툴은 읽기 전용.

실행:
    .\\.venv\\Scripts\\python.exe server.py
접속:
    http://127.0.0.1:8010/mcp   (헤더 Authorization: Bearer <MCP_TOKEN>)
"""
import hmac
import os
import sys

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

import game_data as gd

load_dotenv()

HOST = "127.0.0.1"                                   # 바깥에 열지 않음(고정)
PORT = int(os.environ.get("MCP_PORT", "8010"))
MCP_TOKEN = os.environ.get("MCP_TOKEN", "")

mcp = FastMCP(
    "village-wiki",
    instructions="코지 농장·마을 RPG(village-rpg-godot) 게임 위키. 마을 사람·생일·축제·지역·균열·아이템을 찾는다. "
                 "결과의 src가 출처(문서 경로#절)다. found=false면 문서에 없는 것이니 지어내지 말 것.",
    host=HOST, port=PORT,
)


@mcp.tool()
def find_npc(name: str) -> dict:
    """마을 사람 한 명의 전부: 나이·생일·하는 일·사는 곳·성격·연애 가능·짝·관계·선물 취향·하트 이벤트·퀘스트. 예: '마린', '촌장'"""
    return gd.find_npc(name)


@mcp.tool()
def list_npcs(job: str | None = None, region: str | None = None, marriageable: bool | None = None) -> dict:
    """마을 사람 목록. 걸러내기: job(하는 일 글자 포함, 예 '가게'), region(사는 곳, 예 '해변'), marriageable(연애 가능 true/false)."""
    return gd.list_npcs(job, region, marriageable)


@mcp.tool()
def birthdays(season: str) -> dict:
    """그 계절의 생일 목록(날짜·사람). season: 봄·여름·가을·겨울(spring/summer/autumn/winter)."""
    return gd.birthdays(season)


@mcp.tool()
def festivals(season: str | None = None) -> dict:
    """축제·유성우 밤 목록(날짜·내용·게임에 있는지). season을 빼면 1년 전체. 요일 행사도 함께."""
    return gd.festivals(season)


@mcp.tool()
def find_region(name: str) -> dict:
    """지역 하나: 크기·걷는 시간·사는 사람·작은 균열·숨은 곳·설명. 예: '해변', '마을', 'beach'"""
    return gd.find_region(name)


@mcp.tool()
def rift_floor(floor: int) -> dict:
    """큰 균열 N층(1~120): 구역·층 종류(보통·쉬는·보상·보스)·어둠·광석·몬스터·보스 패턴."""
    return gd.rift_floor(floor)


@mcp.tool()
def find_item(name: str) -> dict:
    """아이템 하나: 값·분류·씨앗(계절·자라는 날)·물고기(장소·희귀도) + 아주 좋아하는 사람 + 들어가는 요리. 예: '연어', '순무 씨앗'"""
    return gd.find_item(name)


@mcp.tool()
def heart_points(hearts: float) -> dict:
    """계산 툴: 하트 수 → 호감도 점수(첫 하트 100점, 다음 하트마다 50점씩 더 · 최대 10하트 3,250점)와 0부터 대화만으로 걸리는 날 수."""
    return gd.heart_points(hearts)


@mcp.tool()
def search(text: str) -> dict:
    """data/*.json 전체에서 글자 그대로 찾기(띄어쓰기 무시). 어느 파일·어느 칸에 있는지 돌려줌."""
    return gd.search(text)


@mcp.tool()
def search_docs(query: str, top_k: int = 5) -> dict:
    """게임 기획 문서(docs/*.md) 의미 검색 — 임베딩 + 코사인 유사도. JSON에 없는 기획 이야기를 찾을 때. 결과에 문서 경로#절."""
    from docs_search import get_index
    idx = get_index()
    return {"found": True, "embedder": idx.embed.name, "store": "qdrant" if idx.qdrant else "numpy",
            "results": idx.search(query, max(1, min(top_k, 10)))}


# ---------------------------------------------------------------- 토큰 인증 (실습 06)
class BearerAuth:
    """모든 HTTP 요청에 'Authorization: Bearer <MCP_TOKEN>'이 있어야 통과."""

    def __init__(self, app, token: str):
        self.app, self.token = app, token.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            got = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(got, b"Bearer " + self.token):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                await send({"type": "http.response.body", "body": "토큰이 없거나 틀렸습니다 (MCP_TOKEN)".encode()})
                return
        await self.app(scope, receive, send)


def main():
    if not MCP_TOKEN:
        sys.exit("MCP_TOKEN이 없습니다. mcp_server/.env 에 MCP_TOKEN=... 을 넣으세요. 서버를 시작하지 않습니다.")
    if "--warm" in sys.argv:          # 문서 색인을 미리 만들어 둠(첫 search_docs가 느리지 않게)
        from docs_search import get_index
        print(f"문서 조각 {len(get_index().chunks)}개 색인 완료")
    import uvicorn
    app = BearerAuth(mcp.streamable_http_app(), MCP_TOKEN)
    print(f"MCP 서버 시작: http://{HOST}:{PORT}/mcp  (토큰 필요 · 툴 읽기 전용)")
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
