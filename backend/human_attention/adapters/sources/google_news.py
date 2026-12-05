"""Keyless Google News search over the existing RSS parser."""

from urllib.parse import urlencode
from . import rss


def fetch(source, operation, config, cursor, device, h):
    language, country = config["language"], config["country"]
    edition_language = (
        "zh-Hans"
        if language == "zh-CN"
        else "zh-Hant"
        if language == "zh-TW"
        else language
    )
    query = config["target"]
    if not any(operator in query for operator in ("when:", "after:", "before:")):
        query += " when:1d"
    url = "https://news.google.com/rss/search?" + urlencode(
        {
            "q": query,
            "hl": language,
            "gl": country,
            "ceid": f"{country}:{edition_language}",
        }
    )
    return rss.fetch(source, operation, {**config, "url": url}, cursor, device, h)
