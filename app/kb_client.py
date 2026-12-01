"""지식베이스(kb) 서버 호출. 법령 최신화는 kb가 하고, action은 관리자인지 확인한 뒤 요청을 넘긴다."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

from app.config import get_settings


class KbError(Exception):
    """kb에 닿지 못했거나 kb가 오류를 돌려줬을 때."""


def _call(method: str, path: str, body: Optional[dict] = None) -> dict[str, Any]:
    s = get_settings()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{s.kb_url.rstrip('/')}{path}", data=data, method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=s.kb_timeout_seconds) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise KbError(f"kb가 요청을 거절했습니다 ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise KbError("지식베이스 서버에 연결하지 못했습니다.") from e


def start_law_sync() -> dict[str, Any]:
    """등록된 법령 전체(개인정보 보호법·시행령·정보통신망법)를 국가법령정보 API에서 다시 받는다. job_id를 돌려준다."""
    return _call("POST", "/kb/laws/sync")


def law_sync_job(job_id: str) -> dict[str, Any]:
    return _call("GET", f"/kb/jobs/{job_id}")
