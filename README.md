# 게임 위키 자동 최신화

1인 개발 게임 **Sprout Diary**의 위키를 명령 하나로 최신화하는 프로젝트입니다.
FDE 부트캠프 과제: 사람이 손으로 하던 일을 에이전트 방식으로 바꾸기

만든 사람: 서석현

## As-Is: 게임 변경마다 위키 수작업
![As-Is](images/as_is.png)

## To-Be: 명령 하나로 위키 최신화
![To-Be](images/to_be.png)

- 게임 저장소는 읽기만 하고, 커밋된 내용만 임시 폴더에 복사해서 사용
- 한 단계라도 실패하면 그 자리에서 중단
- 마지막 확인과 공개는 사람이 결정
- 실제로 한 번 돌려 잰 시간: 84초 (화면 74장, 15단계)

## 팀 분업
![팀 분업](images/team.png)

## 위키 화면 예시
![감자 화면](images/wiki_item.png)

현재 사이트는 클릭형 시안이고, 서버 배포 전입니다.

## 폴더 구성
| 위치 | 내용 |
|---|---|
| `pipeline/refresh.py` | 15단계를 차례로 실행하는 최신화 명령 |
| `pipeline/build.py` | 화면(SVG, PNG) 만들기 |
| `pipeline/check_out.py` | 만든 화면 자동 검사 |
| `mcp_server/` | 게임 정보를 찾아 주는 MCP 서버. 도구 10개, 읽기 전용 |
| `data/` | MCP 서버를 돌려 볼 수 있는 작은 예시 자료 |

`pipeline/`은 코드 공개용입니다. 아직 공개하지 않은 게임 내용이 들어 있는 원본 자료와 화면 파일, 일부 단계의 코드를 뺐기 때문에 이 저장소만으로는 실행되지 않습니다.

## MCP 서버 실행
Windows PowerShell 기준입니다.

```powershell
cd mcp_server
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

`.env`의 `MCP_TOKEN`에 긴 무작위 글자를 넣은 뒤 실행합니다.

```powershell
.\.venv\Scripts\python server.py
```

- 주소: `http://127.0.0.1:8010/mcp`. 내 PC에서만 열리고 토큰이 있어야 접속됩니다.
- `search_docs`는 `.env`의 `GAME_DOCS_DIR`에 문서(.md) 폴더를 적어야 쓸 수 있습니다.
