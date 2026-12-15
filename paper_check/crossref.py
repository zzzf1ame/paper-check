"""Minimal DOI metadata client used by ``pcheck refcheck``.

Queries Crossref first (``/works/{doi}``) with polite rate limiting and a
"control DOI" connectivity self-check so network outages are never mistaken
for fabricated references. When Crossref returns 404, falls back to the
official DOI Foundation Registration Agency API (``doi.org/doiRA``) and
DataCite (``api.datacite.org/dois``) so real non-Crossref DOIs (such as arXiv,
Zenodo, or ISTIC/CNKI journals) are not falsely flagged as fabricated.
"""

import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import requests

API_BASE = "https://api.crossref.org/works/"
DOIRA_BASE = "https://doi.org/doiRA/"
DATACITE_BASE = "https://api.datacite.org/dois/"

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
    s = raw.strip().rstrip(".,;")
    s = _DOI_TAG_RE.sub("", s).strip()
    s = _DOI_PREFIX_RE.sub("", s).strip()
    s = _DOI_TAG_RE.sub("", s).strip()
    return s.rstrip(".,;")


def is_doi_like(s: str) -> bool:
    """True if the string looks like a bare DOI (``10.xxxx/suffix``)."""
    return bool(_DOI_SHAPE_RE.match(s.strip()))


class CrossrefClient:
    """Thin wrapper around Crossref with doiRA / DataCite fallback."""

    def __init__(
        self,
        mailto: Optional[str] = None,
        delay: float = 0.5,
        timeout: float = 20.0,
    ) -> None:
        self.delay = delay
        self.timeout = timeout
        self.session = requests.Session()
        ua = "paper-check/0.2.0 (https://github.com/zzzf1ame/paper-check)"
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

    def _get_datacite(self, doi: str) -> Optional[Dict[str, Any]]:
        """Fetch metadata for a DataCite-registered DOI (e.g. arXiv, Zenodo)."""
        self._throttle()
        encoded = quote(doi, safe="")
        try:
            resp = self.session.get(DATACITE_BASE + encoded, timeout=self.timeout)
        except requests.RequestException:
            return None
        if resp.status_code != 200:
            return None
        try:
            attrs = resp.json()["data"]["attributes"]
        except (ValueError, KeyError, TypeError):
            return None
        titles = attrs.get("titles") or []
        title = ""
        if titles and isinstance(titles[0], dict):
            title = titles[0].get("title") or ""
        container_obj = attrs.get("container") or {}
        container = (
            container_obj.get("title")
            if isinstance(container_obj, dict) and container_obj.get("title")
            else (attrs.get("publisher") or "")
        )
        types_obj = attrs.get("types") or {}
        work_type = (
            types_obj.get("resourceTypeGeneral") or types_obj.get("resourceType") or ""
            if isinstance(types_obj, dict)
            else ""
        )
        return {
            "ok": True,
            "registry": "DataCite",
            "title": title,
            "container": container,
            "year": attrs.get("publicationYear"),
            "type": work_type,
        }

    def _lookup_non_crossref(self, doi: str) -> Dict[str, Any]:
        """Check the DOI Foundation RA endpoint when Crossref returns 404."""
        self._throttle()
        encoded = quote(doi, safe="")
        try:
            resp = self.session.get(DOIRA_BASE + encoded, timeout=self.timeout)
        except requests.RequestException as exc:
            return {
                "ok": False,
                "error": f"not in Crossref; doiRA lookup failed ({exc.__class__.__name__})",
            }

        if resp.status_code != 200:
            return {
                "ok": False,
                "error": f"not in Crossref; doiRA HTTP {resp.status_code}",
            }

        try:
            data = resp.json()
            entry = data[0] if isinstance(data, list) and data else {}
        except (ValueError, TypeError):
            return {"ok": False, "error": "unexpected doiRA response"}

        ra = entry.get("RA")
        if not ra:
            return {
                "ok": False,
                "not_found": True,
                "error": "not found in Crossref or DOI registry",
            }

        if str(ra).lower() == "datacite":
            dc = self._get_datacite(doi)
            if dc is not None:
                return dc

        # Registered with another RA (e.g. ISTIC/CNKI/JaLC/mEDRA), or DataCite
        # metadata fetch failed transiently: the DOI itself exists.
        return {
            "ok": True,
            "registry": str(ra),
            "external_registry": True,
            "title": "",
            "container": "",
            "year": None,
            "type": "",
        }

    def get_work(self, doi: str) -> Dict[str, Any]:
        """Fetch metadata for one DOI.

        Returns a dict with one of the shapes::

            {"ok": True, "registry": "Crossref", "title": ..., "container": ..., "year": ..., "type": ...}
            {"ok": True, "registry": "ISTIC", "external_registry": True, ...}
            {"ok": False, "not_found": True, "error": "not found in Crossref or DOI registry"}
            {"ok": False, "error": "network: ConnectionError"}
        """
        self._throttle()
        encoded = quote(doi, safe="")
        try:
            resp = self.session.get(API_BASE + encoded, timeout=self.timeout)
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
                "registry": "Crossref",
                "title": titles[0] if titles else "",
                "container": containers[0] if containers else "",
                "year": year,
                "volume": msg.get("volume", ""),
                "issue": msg.get("issue", ""),
                "page": msg.get("page", ""),
                "type": msg.get("type", ""),
            }
        if resp.status_code in (400, 404):
            return self._lookup_non_crossref(doi)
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
