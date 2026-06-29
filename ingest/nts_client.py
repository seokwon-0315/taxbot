"""국세법령정보시스템(NTS) action.do 클라이언트.

법제처 API에 없는 본문(국세청 질의회신 등)을 NTS 내부 action.do로 직접 조회한다.
세션·인증 불필요(공개 조회). 집행기준 PDF(elevisor DRM)는 제외.
"""
import json
import time
from urllib.parse import urlparse, parse_qs

import requests

NTS_ACTION = "https://taxlaw.nts.go.kr/action.do"
_S = requests.Session()
_S.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://taxlaw.nts.go.kr/qt/USEQTA002P.do",
})


def _action(action_id: str, param: dict) -> dict:
    for attempt in range(3):
        try:
            r = _S.post(NTS_ACTION,
                        data={"actionId": action_id,
                              "paramData": json.dumps(param, ensure_ascii=False)},
                        timeout=20)
            r.raise_for_status()
            return r.json()
        except Exception:  # noqa: BLE001
            if attempt == 2:
                return {}
            time.sleep(1.0 * (attempt + 1))
    return {}


def dcmid_from_link(link: str) -> str | None:
    """법령해석상세링크(...USEQTA002P.do?ntstDcmId=...)에서 ntstDcmId 추출."""
    try:
        return parse_qs(urlparse(link).query).get("ntstDcmId", [None])[0]
    except Exception:  # noqa: BLE001
        return None


def get_inquiry_body(ntst_dcm_id: str) -> dict | None:
    """국세청 질의회신 본문 조회 → {title, gist, content}."""
    d = _action("ASIQTB002PR01", {"dcmDVO": {"ntstDcmId": ntst_dcm_id}})
    if d.get("status") != "SUCCESS":
        return None
    dvo = (d.get("data", {}).get("ASIQTB002PR01", {}) or {}).get("dcmDVO", {})
    if not isinstance(dvo, dict):
        return None
    return {
        "title": dvo.get("ntstDcmTtl", ""),
        "gist": dvo.get("ntstDcmGistCntn", ""),
        "content": dvo.get("ntstDcmCntn", ""),
        "docno": dvo.get("ntstDcmDscmCntn", ""),     # 문서번호(예: 법규재산2014-125)
        "date": dvo.get("ntstDcmRgtDt", ""),
    }
