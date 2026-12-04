"""Read-only marketplace discovery via the public web index, not marketplace APIs."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import unescape
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

import httpx

_SEARCH_URL = "https://html.duckduckgo.com/html/"
_RESULT = re.compile(
    r'<a\b[^>]*class="[^"]*\bresult__a\b[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_TAG = re.compile(r"<[^>]+>")
_WEB_INDEX_HOSTS = {"duckduckgo.com", "www.duckduckgo.com", "html.duckduckgo.com"}
_MAX_RESPONSE_BYTES = 512 * 1024


@dataclass(frozen=True)
class Marketplace:
    name: str
    site: str
    hosts: frozenset[str]
    homepage: str


MARKETPLACES = {
    "allegro": Marketplace(
        "Allegro", "allegro.pl", frozenset({"allegro.pl", "www.allegro.pl"}), "https://allegro.pl/"
    ),
    "onliner": Marketplace(
        "Onlíner", "catalog.onliner.by", frozenset({"catalog.onliner.by"}), "https://catalog.onliner.by/"
    ),
    "kufar": Marketplace(
        "Kufar", "kufar.by", frozenset({"kufar.by", "www.kufar.by", "re.kufar.by"}), "https://www.kufar.by/"
    ),
    "avito": Marketplace(
        "Avito", "avito.ru", frozenset({"avito.ru", "www.avito.ru", "m.avito.ru"}), "https://www.avito.ru/"
    ),
}


def _result_url(href: str, market: Marketplace) -> str | None:
    href = unescape(href).strip()
    if any(ord(ch) < 33 or ord(ch) == 127 or ch == "\\" for ch in href):
        return None
    try:
        parsed = urlsplit(urljoin(_SEARCH_URL, href))
        if parsed.hostname in _WEB_INDEX_HOSTS and parsed.path.rstrip("/") == "/l":
            href = parse_qs(parsed.query).get("uddg", [""])[0]
            if any(ord(ch) < 33 or ord(ch) == 127 or ch == "\\" for ch in href):
                return None
            parsed = urlsplit(href)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in market.hosts
            or parsed.netloc.lower() != parsed.hostname
            or parsed.path in ("", "/")
        ):
            return None
        return urlunsplit(("https", parsed.hostname, parsed.path, "", ""))
    except ValueError:
        return None


async def search_marketplace(
    market: Marketplace,
    args: dict,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    raw_query = args.get("query")
    if not isinstance(raw_query, str) or not (1 <= len(raw_query.strip()) <= 160):
        return "ERROR: query must contain 1–160 characters."
    # Keep words, not search operators. Still enforce the domain for every returned link.
    query = " ".join(re.findall(r"\w+(?:[.-]\w+)*", raw_query))
    if not query:
        return "ERROR: query must contain words or numbers."
    limit = args.get("max_results", 5)
    if type(limit) is not int or not 1 <= limit <= 10:
        return "ERROR: max_results must be an integer between 1 and 10."

    result = {
        "marketplace": market.name,
        "source": "public_web_index",
        "status": "search_unavailable",
        "site_url": market.homepage,
        "notice": "Indexed links only. Listings, prices and availability are not verified.",
        "results": [],
    }

    def dump() -> str:
        return json.dumps(result, ensure_ascii=False)

    try:
        async with httpx.AsyncClient(
            timeout=8.0, transport=transport, follow_redirects=False, trust_env=False,
            headers={"User-Agent": "Mozilla/5.0 (compatible; JarvisOS/1.0)"},
        ) as client:
            async with client.stream("GET", _SEARCH_URL, params={"q": f"site:{market.site} {query}"}) as response:
                if response.status_code != 200:
                    return dump()
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=16384):
                    if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
                        return dump()
                    body.extend(chunk)
        page = body.decode("utf-8", errors="replace")
    except httpx.HTTPError:
        return dump()

    if "anomaly-modal" in page or "challenge-form" in page:
        return dump()
    seen: set[str] = set()
    hits = result["results"]
    for href, title in _RESULT.findall(page):
        link = _result_url(href, market)
        title = " ".join(unescape(_TAG.sub("", title)).split())[:200]
        if not link or not title or link in seen:
            continue
        seen.add(link)
        hits.append({"title": title, "url": link})
        if len(hits) == limit:
            break
    if hits:
        result["status"] = "ok"
    elif "no-results" in page or _RESULT.search(page):
        result["status"] = "no_indexed_matches"
    return dump()
