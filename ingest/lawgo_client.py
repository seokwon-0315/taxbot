"""국가법령정보센터(law.go.kr) Open API 클라이언트.

검색(lawSearch.do)과 본문조회(lawService.do) 두 엔드포인트를 감싼다.
target: law(법령) | prec(판례) | expc(법령해석례·예규성)
"""
import time
import requests

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import LAWGO_OC, LAWGO_BASE

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "taxbot/0.1"})


def _get(path: str, params: dict) -> dict:
    params = {"OC": LAWGO_OC, "type": "JSON", **params}
    url = f"{LAWGO_BASE}/{path}"
    for attempt in range(3):
        try:
            r = SESSION.get(url, params=params, timeout=20)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    return {}


def search(target: str, query: str, display: int = 20, page: int = 1) -> list[dict]:
    """키워드 검색 결과 목록을 반환한다."""
    data = _get("lawSearch.do", {"target": target, "query": query,
                                 "display": display, "page": page})
    # 최상위 래퍼 키(LawSearch/PrecSearch/Expc 등)는 target마다 다르므로 첫 값을 사용
    root = next(iter(data.values()), {}) if isinstance(data, dict) else {}
    items = root.get(target, [])
    if isinstance(items, dict):   # 결과가 1건이면 dict로 옴
        items = [items]
    return items or []


def get_detail(target: str, *, mst: str | None = None, doc_id: str | None = None) -> dict:
    """본문(조문/판례/해석) 전체를 반환한다. MST 또는 ID 중 하나 사용."""
    params = {"target": target}
    if mst:
        params["MST"] = mst
    if doc_id:
        params["ID"] = doc_id
    return _get("lawService.do", params)
