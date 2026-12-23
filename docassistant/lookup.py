"""Background knowledge from Wikipedia, for questions that a document does not answer. Free, and without a key."""
from __future__ import annotations

import re
from dataclasses import dataclass

import httpx2

from . import settings

ADDRESS = "https://en.wikipedia.org/w/api.php"
MAX_TEXT = 25_000


class LookupFailed(RuntimeError):
    """The internet could not be searched."""


@dataclass
class Article:
    title: str
    url: str
    text: str


def contact() -> str:
    """Wikipedia only answers programs that name a contact. The owner enters it, otherwise nothing is looked up."""
    return re.sub(r"[^\x21-\x7e]", "", settings.get("WIKIPEDIA_CONTACT") or "")


def harmless(phrase: str) -> bool:
    """Only general words may leave the computer, never numbers or addresses out of a document."""
    return 2 < len(phrase.strip()) <= 80 and not re.search(r"@|\d{3}|[\r\n]|https?:", re.sub(r"\b(?:19|20)\d\d\b", "", phrase))


def search(phrases: list[str], most: int = 3) -> list[Article]:
    articles: dict[str, Article] = {}
    phrases = [p.strip() for p in phrases if harmless(p)][:2]
    if not phrases or not contact():
        return []
    try:
        with httpx2.Client(timeout=10, headers={"User-Agent": f"DocumentAssistant/1.0 ({contact()})"}) as client:
            titles: list[str] = []
            found = [[hit["title"] for hit in _ask(client, list="search", srsearch=p, srlimit=most)["search"]] for p in phrases]
            for place in range(most):  # the best hit of each phrase first
                titles += [hits[place] for hits in found if place < len(hits) and hits[place] not in titles]
            for title in titles[:most]:
                for page in _ask(client, prop="extracts|info", explaintext=1, inprop="url", redirects=1, titles=title)["pages"]:
                    url, text = page.get("fullurl", ""), page.get("extract", "")
                    if text and url.startswith("https://en.wikipedia.org/"):
                        articles[url] = Article(page["title"], url, text[:MAX_TEXT])
    except (httpx2.HTTPError, KeyError, ValueError):
        raise LookupFailed from None
    return list(articles.values())


def _ask(client: httpx2.Client, **values) -> dict:
    reply = client.get(ADDRESS, params={"action": "query", "format": "json", "formatversion": 2, **values})
    reply.raise_for_status()
    return reply.json()["query"]
