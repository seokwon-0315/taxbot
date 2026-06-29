"""records*.jsonl → 임베딩 → numpy 벡터 스토어(store.npz).

증분(incremental) 방식: 기존 store의 벡터를 재사용하고, 새로 추가되거나 본문이
바뀐 레코드만 임베딩한다. 텍스트 해시로 변경을 감지하고, 사라진 레코드는 제거한다.
→ 문서 1개 추가 시 1개만 임베딩(전체 재임베딩 불필요).

체크포인트(_ckpt.npz)로 절전·중단 시에도 이어서 진행한다.

실행:  python -m ingest.index           # 증분(기본)
       python -m ingest.index rebuild   # 전체 재임베딩
"""
import json
import sys
import hashlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import RAW_DIR, VEC_PATH, VEC_DIR
from rag.embedder import get_embedder

CKPT = VEC_DIR / "_ckpt.npz"


def load_records() -> list[dict]:
    recs, seen = [], set()
    for path in sorted(RAW_DIR.glob("records*.jsonl")):
        for l in path.open(encoding="utf-8"):
            r = json.loads(l)
            if r["id"] in seen:          # 파일 간 id 중복 제거(첫 등장 유지)
                continue
            seen.add(r["id"])
            recs.append(r)
    return recs


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _load_store() -> dict:
    """기존 store.npz → {id: (hash|None, vector)}. 없으면 빈 dict."""
    if not VEC_PATH.exists():
        return {}
    s = np.load(VEC_PATH, allow_pickle=True)
    ids = s["ids"].tolist()
    hashes = s["hashes"].tolist() if "hashes" in s.files else [None] * len(ids)
    return {i: (h, v) for i, h, v in zip(ids, hashes, s["embeddings"])}


def main(batch: int = 64, rebuild: bool = False):
    records = load_records()
    cur_hash = {r["id"]: _hash(r["text"]) for r in records}

    prev = {} if rebuild else _load_store()      # 재사용 대상(기존 벡터)
    done: dict[str, np.ndarray] = {}              # 이번에 확정된 벡터(id→vec)
    if CKPT.exists() and not rebuild:             # 절전 중단 이어하기
        c = np.load(CKPT, allow_pickle=True)
        done = {k: v for k, v in zip(c["ids"].tolist(), c["embeddings"])}

    todo = []
    for r in records:
        rid, h = r["id"], cur_hash[r["id"]]
        if rid in done:
            continue
        pv = prev.get(rid)
        # 기존 store에 있고 해시가 같으면(또는 레거시 store에 hash 없으면 id일치로) 재사용
        if pv is not None and (pv[0] == h or pv[0] is None):
            done[rid] = np.asarray(pv[1], dtype=np.float32)
        else:
            todo.append(r)

    print(f"전체 {len(records)} | 재사용 {len(done)} | 신규·변경 {len(todo)}", flush=True)
    if todo:
        print("임베딩 모델 로딩 중...", flush=True)
        embedder = get_embedder()
        for i in range(0, len(todo), batch):
            chunk = todo[i:i + batch]
            for r, v in zip(chunk, embedder.encode([r["text"] for r in chunk])):
                done[r["id"]] = np.asarray(v, dtype=np.float32)
            ids = list(done.keys())
            np.savez(CKPT, embeddings=np.asarray([done[k] for k in ids], dtype=np.float32),
                     ids=np.asarray(ids))
            print(f"  임베딩 {min(i + batch, len(todo))}/{len(todo)} (신규분)", flush=True)

    # records 순서로 정렬 + 해시 저장(다음 증분 비교용). 사라진 레코드는 자동 제외.
    ids = [r["id"] for r in records if r["id"] in done]
    mat = np.asarray([done[k] for k in ids], dtype=np.float32)
    hashes = np.asarray([cur_hash[i] for i in ids])
    np.savez(VEC_PATH, embeddings=mat, ids=np.asarray(ids), hashes=hashes)
    CKPT.unlink(missing_ok=True)
    print(f"완료. 벡터 {mat.shape} 저장 → {VEC_PATH}", flush=True)


if __name__ == "__main__":
    main(rebuild=(len(sys.argv) > 1 and sys.argv[1] == "rebuild"))
