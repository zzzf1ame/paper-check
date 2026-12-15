"""Minimal Crossref REST API client used by ``pcheck refcheck``.

The client is deliberately small: one endpoint (``/works/{doi}``), polite
rate limiting, and a "control DOI" self-check so that network problems are
never mistaken for fabricated references.
"""

import re
import time
from typing import Any, Dict, List, Optional

import requests

API_BASE = "https://api.crossref.org/works/"

# A well-known, stable DOI used as a connectivity control before any real
# checking starts. If this cannot be fetched, the network (or Crossref) is
# down and results would be misleading, so the run aborts instead of
# reporting false "DOI not found" failures.
CONTROL_DOI = "10.1038/nature14539"

_DOI_PREFIX_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.I)
_DOI_TAG_RE = re.compile(r"^doi:\s*", re.I)
_DOI_SHAPE_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def normalize_doi(raw: str) -> str:
    """Clean a user-supplied DOI string (strips URL / ``doi:`` prefixes)."""
    s = raw.strip().rstrip(".")
    s = _DOI_PREFIX_RE.sub("", s)
    s = _DOI_TAG_RE.sub("", s)
    return s


def is_doi_like(s: str) -> bool:
    """True if the string looks like a bare DOI (``10.xxxx/suffix``)."""
    return bool(_DOI_SHAPE_RE.match(s.strip()))


class CrossrefClient:
    """Thin wrapper around ``GET /works/{doi}`` with throttling."""

    def __init__(
        self,
        mailto: Optional[str] = None,
        delay: float = 0.5,
        timeout: float = 20.0,
    ) -> None:
        self.delay = delay
        self.timeout = timeout
        self.session = requests.Session()
        ua = "paper-check/0.1.0 (https://github.com/zzzf1ame/paper-check)"
        if mailto:
            ua += f" (mailto:{mailto})"
        self.session.headers["User-Agent"] = ua
        self._last_request_ts = 0.0

    # ------------------------------------------------------------------
    def _throttle(self) -> None:
        elapsed = time.time() - self._last_request_ts
        if self._last_request_ts and elapsed < self.delay:
            time.sleep(self.delay - elapsed)
        self._last_request_ts = time.time()

    def get_work(self, doi: str) -> Dict[str, Any]:
        """Fetch metadata for one DOI.

        Returns a dict with one of the shapes::

            {"ok": True,  "title": ..., "container": ..., "year": ..., "type": ...}
            {"ok": False, "not_found": True, "error": "not found in Crossref"}
            {"ok": False, "error": "network: ConnectionError"}
        """
        self._throttle()
        try:
            resp = self.session.get(API_BASE + doi, timeout=self.timeout)
        except requests.RequestException as exc:
            return {"ok": False, "error": f"network: {exc.__class__.__name__}"}

        if resp.status_code == 200:
            try:
                msg = resp.json()["message"]
            except (ValueError, KeyError):
                return {"ok": False, "error": "unexpected Crossref response"}
            titles: List[str] = msg.get("title") or []
            containers: List[str] = msg.get("container-title") or []
            year = None
            for key in ("published-print", "published-online", "issued"):
                parts = (msg.get(key) or {}).get("date-parts") or []
                if parts and parts[0]:
                    year = parts[0][0]
                    break
            return {
                "ok": True,
                "title": titles[0] if titles else "",
                "container": containers[0] if containers else "",
                "year": year,
                "type": msg.get("type", ""),
            }
        if resp.status_code in (400, 404):
            return {"ok": False, "not_found": True, "error": "not found in Crossref"}
        return {"ok": False, "error": f"HTTP {resp.status_code}"}

    # ------------------------------------------------------------------
    def check_connectivity(self, control_doi: str = CONTROL_DOI) -> Optional[str]:
        """Run the control-DOI self-check.

        Returns ``None`` when the network path to Crossref is healthy,
        otherwise a human-readable error string.
        """
        result = self.get_work(control_doi)
        if result.get("ok"):
            return None
        return (
            "control DOI {} could not be fetched ({}). The network path to "
            "Crossref looks broken, so per-DOI results would be misleading. "
            "Nothing was verified.".format(
                control_doi, result.get("error", "unknown error")
            )
        )
