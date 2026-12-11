"""게임 기획 문서 의미 검색 (실습 02 임베딩 + 코사인 유사도, 실습 06 search_docs).

- 문서: 게임 저장소 docs/ 의 .md (읽기만). 제목(#) 아래 문단을 600자 안쪽 조각으로 나눔.
- 임베딩: 내 PC에서 도는 작은 모델(fastembed · ONNX, 무료). 처음 한 번 모델을 내려받음.
  EMBED_MODEL=none 이거나 fastembed가 없으면 → 글자 3-gram 해시 벡터(모델 없이, 뜻은 약하지만 단어 겹침은 찾음).
- 저장: 기본은 메모리 안 numpy(.cache/에 벡터를 저장해 다음 실행이 빠름).
  QDRANT_URL 이 있으면 Qdrant에 넣고 찾음(":memory:" = 설치 없이 시험용).
"""
import hashlib
import os
import re
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"
DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"   # 한국어 되는 384차원 작은 모델


def docs_dir() -> Path:
    # GAME_DOCS_DIR가 있으면 그것, 없으면 GAME_REPO/docs (둘 다 없으면 이 저장소의 docs)
    repo = os.environ.get("GAME_REPO") or HERE.parent
    return Path(os.environ.get("GAME_DOCS_DIR") or f"{repo}/docs")


def read_text(p: Path) -> str:
    b = p.read_bytes().replace(b"\r\n", b"\n")
    for enc in ("utf-8", "cp949"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", errors="replace")


def make_chunks(size: int = 600) -> list[dict]:
    """docs/*.md · docs/planning/*.md · docs/claude-memory/*.md → [{path, section, text}]"""
    root = docs_dir()
    files = sorted(root.glob("*.md")) + sorted((root / "planning").glob("*.md")) + sorted((root / "claude-memory").glob("*.md"))
    out = []
    for f in files:
        rel = "docs/" + f.relative_to(root).as_posix()
        section, cur = "(처음)", ""

        def flush():
            nonlocal cur
            if cur.strip():
                out.append({"path": rel, "section": section, "text": cur.strip()})
            cur = ""

        for para in re.split(r"\n\s*\n", read_text(f)):
            head = re.match(r"^(#{1,4})\s+(.+)", para.strip())
            if head:
                flush()
                section = head.group(2).strip()[:80]
                para = para.strip()[len(head.group(0)):]   # 제목 줄 뒤 내용
                if not para.strip():
                    continue
            while len(para) > size:                          # 아주 긴 문단(표 등)은 잘라서
                flush()
                cut = para.rfind("\n", 0, size)
                cut = cut if cut > size // 3 else size
                cur = para[:cut]
                flush()
                para = para[cut:]
            if cur and len(cur) + len(para) > size:
                flush()
            cur += para + "\n\n"
        flush()
    return out


# ---------------------------------------------------------------- 임베딩
class Embedder:
    def __init__(self):
        name = os.environ.get("EMBED_MODEL", DEFAULT_MODEL)
        self.model, self.name = None, "hash-3gram"
        if name.lower() != "none":
            try:
                from fastembed import TextEmbedding
                self.model = TextEmbedding(model_name=name, cache_dir=str(CACHE / "models"))
                self.name = name
            except Exception as e:   # 모델·패키지가 없으면 해시로
                print(f"[search_docs] 임베딩 모델을 못 불러와 글자 3-gram으로 찾습니다: {e}")

    def __call__(self, texts: list[str]) -> np.ndarray:
        if self.model is None:
            return keyword_vecs(texts)
        return unit(np.array(list(self.model.embed(texts)), dtype=np.float32))


def unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=1, keepdims=True)
    return v / np.where(n == 0, 1, n)              # 길이 1로 → 내적 = 코사인 유사도


def keyword_vecs(texts: list[str]) -> np.ndarray:
    """글자 2·3-gram 해시 벡터(모델 없이) — 단어가 겹치는 정도. 실습 06 하이브리드의 BM25 자리."""
    v = np.zeros((len(texts), 8192), dtype=np.float32)
    for i, t in enumerate(texts):
        t = re.sub(r"\s+", " ", t.lower())
        for n in (2, 3):
            for j in range(len(t) - n + 1):
                g = t[j:j + n]
                if g.strip():
                    v[i, int.from_bytes(hashlib.md5(g.encode()).digest()[:4], "little") % 8192] += 1
    return unit(np.log1p(v))


# ---------------------------------------------------------------- 색인
class DocIndex:
    def __init__(self):
        self.embed = Embedder()
        self.chunks = make_chunks()
        key = hashlib.md5((self.embed.name + "".join(c["path"] + c["section"] + c["text"] for c in self.chunks)).encode()).hexdigest()[:12]
        cache = CACHE / f"index_{key}.npy"
        if cache.exists():
            self.vecs = np.load(cache)
        else:
            self.vecs = np.concatenate([self.embed([c["section"] + "\n" + c["text"] for c in self.chunks[i:i + 64]])
                                        for i in range(0, len(self.chunks), 64)])
            CACHE.mkdir(exist_ok=True)
            np.save(cache, self.vecs)
        self.kw = keyword_vecs([c["section"] + "\n" + c["text"] for c in self.chunks])   # 단어 겹침(빠름, 저장 안 함)
        self.qdrant = None
        url = os.environ.get("QDRANT_URL", "")
        if url:
            self._to_qdrant(url)

    def _to_qdrant(self, url: str):
        from qdrant_client import QdrantClient, models
        q = QdrantClient(location=":memory:") if url == ":memory:" else \
            QdrantClient(url=url, api_key=os.environ.get("QDRANT_API_KEY") or None)
        name = os.environ.get("QDRANT_COLLECTION", "village_docs")
        if q.collection_exists(name):
            q.delete_collection(name)
        q.create_collection(name, vectors_config=models.VectorParams(size=self.vecs.shape[1], distance=models.Distance.COSINE))
        q.upload_points(name, [models.PointStruct(id=i, vector=v.tolist(), payload=c)
                               for i, (v, c) in enumerate(zip(self.vecs, self.chunks))])
        self.qdrant, self.collection = q, name

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        """하이브리드: 뜻(임베딩 코사인) 0.5 + 단어 겹침(글자 n-gram 코사인) 0.5 — 실습 06의 '의미 + BM25'처럼."""
        qv = self.embed([query])[0]
        if self.qdrant is not None:      # Qdrant: 뜻으로 후보 50개 → 단어 겹침으로 다시 줄 세움
            hits = self.qdrant.query_points(self.collection, query=qv.tolist(), limit=50).points
            cand = {h.id: h.score for h in hits}
        else:
            dense = self.vecs @ qv
            cand = {int(i): float(dense[i]) for i in range(len(self.chunks))}
        kq = keyword_vecs([query])[0]
        ids = list(cand)
        kw = self.kw[ids] @ kq
        score = {i: 0.5 * cand[i] + 0.5 * float(k) for i, k in zip(ids, kw)}
        best = sorted(score, key=score.get, reverse=True)[:top_k]
        return [{"score": round(score[i], 3), "meaning": round(cand[i], 3), "src": f"{self.chunks[i]['path']}#{self.chunks[i]['section']}",
                 "text": self.chunks[i]["text"][:500]} for i in best]


_index: DocIndex | None = None


def get_index() -> DocIndex:
    global _index
    if _index is None:
        _index = DocIndex()
    return _index
