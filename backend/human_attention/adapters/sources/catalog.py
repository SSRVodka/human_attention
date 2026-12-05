import html
import re
from functools import lru_cache
from .common import client, get
from .timeline import require_gallery_success


@lru_cache(maxsize=2)
def choices(source):
    # Catalogs are read-only metadata, cached until process restart.
    with client() as h:
        if source == "wallpaper":
            response = get(h, "https://api.nguaduot.cn/snake/cate/v2").json()
            require_gallery_success(response)
            return {
                kind: [
                    {"id": r["id"], "name": r["name"]}
                    for r in response["data"]
                    if r["version"] == kind
                ]
                for kind in ("how", "what")
            }
        page = get(h, "https://arxiv.org/category_taxonomy").text
        rows = re.findall(
            r"<h4[^>]*>\s*([\w.-]+)\s*<span>\((.*?)\)</span>\s*</h4>", page, re.S
        )
        if not rows:
            raise ValueError("arXiv category catalog unavailable")
        return {
            "categories": [
                {"id": key, "name": html.unescape(name)} for key, name in rows
            ]
        }
