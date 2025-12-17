"""Interactive setup helpers for yuketang-grader.

Goal: make it easier for non-technical users to create a working config.json.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from yuketang.utils import atomic_write_json


@dataclass(frozen=True)
class ParsedCurl:
    url: Optional[str] = None
    headers: Dict[str, str] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.headers is None:
            object.__setattr__(self, "headers", {})


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if (value.startswith("'") and value.endswith("'")) or (
        value.startswith('"') and value.endswith('"')
    ):
        return value[1:-1]
    return value


def parse_curl_text(curl_text: str) -> ParsedCurl:
    """Parse a 'Copy as cURL' snippet (best-effort).

    Supports common formats like:
      curl 'https://.../path' -H 'Cookie: ...' -H 'classroom-id: ...'
    """
    text = curl_text.replace("\\\n", " ").replace("\n", " ")

    url_match = re.search(r"\bcurl\b\s+(['\"])(.+?)\1", text)
    url = url_match.group(2).strip() if url_match else None

    headers: Dict[str, str] = {}
    for m in re.finditer(r"(?:-H|--header)\s+(['\"])(.+?)\1", text):
        header_line = m.group(2).strip()
        if ":" not in header_line:
            continue
        name, value = header_line.split(":", 1)
        name = name.strip().lower()
        value = value.strip()
        headers[name] = value

    return ParsedCurl(url=url, headers=headers)


def extract_ids_from_url(url: str) -> Dict[str, str]:
    """Extract Yuketang IDs from known API URL patterns."""
    # statistic/{exerciseId}/{skuId}/subjective/{subjectiveId}/
    m = re.search(
        r"/exercise/statistic/(?P<exercise>\d+)/(?P<sku>\d+)/subjective/(?P<subj>\d+)/",
        url,
    )
    if m:
        return {
            "EXERCISE_ID": m.group("exercise"),
            "SKU_ID": m.group("sku"),
            "SUBJECTIVE_ID": m.group("subj"),
        }

    # get_subject_answer_info/{exerciseId}/{subjectiveId}/{userId}/?sku_id={skuId}
    m = re.search(
        r"/exercise/get_subject_answer_info/(?P<exercise>\d+)/(?P<subj>\d+)/\d+/",
        url,
    )
    if m:
        result = {
            "EXERCISE_ID": m.group("exercise"),
            "SUBJECTIVE_ID": m.group("subj"),
        }
        sku = re.search(r"[?&]sku_id=(\d+)", url)
        if sku:
            result["SKU_ID"] = sku.group(1)
        return result

    # correct_subject_answer_info/{exerciseId}/{subjectiveId}/{userId}/
    m = re.search(
        r"/exercise/correct_subject_answer_info/(?P<exercise>\d+)/(?P<subj>\d+)/\d+/",
        url,
    )
    if m:
        return {
            "EXERCISE_ID": m.group("exercise"),
            "SUBJECTIVE_ID": m.group("subj"),
        }

    return {}


def build_config_from_curl(curl_text: str) -> Dict[str, Any]:
    """Build a partial config dict (uppercase keys) from curl snippet."""
    parsed = parse_curl_text(curl_text)
    config: Dict[str, Any] = {}

    if parsed.url:
        config["YUKETANG_BASE_URL"] = _infer_base_url(parsed.url)
        config.update(extract_ids_from_url(parsed.url))

    cookie = parsed.headers.get("cookie")
    if cookie:
        config["COOKIE"] = cookie

    csrf = parsed.headers.get("x-csrftoken") or parsed.headers.get(
        "x-csrftoken".lower()
    )
    if csrf:
        config["CSRF_TOKEN"] = csrf

    classroom_id = parsed.headers.get("classroom-id")
    if classroom_id:
        config["CLASSROOM_ID"] = classroom_id

    university_id = parsed.headers.get("university-id") or parsed.headers.get("uv_id")
    if university_id:
        config["UNIVERSITY_ID"] = university_id

    return config


def _infer_base_url(url: str) -> str:
    m = re.match(r"^(https?://[^/]+)", url.strip())
    return m.group(1) if m else "https://oucbk.yuketang.cn"


def write_config_json(path: str | Path, config: Dict[str, Any]) -> Path:
    out = Path(path).expanduser().resolve()
    atomic_write_json(out, config)
    return out
