import re
import xml.etree.ElementTree as ET
from .common import get, item


def fetch(source, operation, config, cursor, device, h):
    cursor = cursor or {}
    topics = [t.strip() for t in config["topics"].split(",") if t.strip()]
    mode = config.get("query_mode", "auto")
    query = " OR ".join(
        (
            "cat:"
            if mode == "categories"
            or (mode == "auto" and re.fullmatch(r"[a-z-]+\.[A-Z]+", t))
            else "all:"
        )
        + t
        for t in topics
    )
    start = cursor.get("start", 0)
    response = get(
        h,
        "https://export.arxiv.org/api/query",
        params={
            "search_query": query,
            "start": start,
            "max_results": 40,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        },
    )
    root = ET.fromstring(response.text)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    data = []
    for entry in root.findall("a:entry", ns):
        read = lambda name: " ".join((entry.findtext("a:" + name, "", ns)).split())
        external = re.sub(r"v\d+$", "", read("id").split("/abs/")[-1])
        if external == "http://arxiv.org/api/errors":
            raise ValueError("arXiv rejected the search query")
        data.append(
            item(
                source,
                external,
                "paper",
                read("title"),
                "https://arxiv.org/abs/" + external,
                read("summary"),
                ", ".join(
                    a.findtext("a:name", "", ns) for a in entry.findall("a:author", ns)
                ),
                read("published"),
                updated=read("updated"),
            )
        )
    return data, {"start": start + len(data)}, len(data) < 40
