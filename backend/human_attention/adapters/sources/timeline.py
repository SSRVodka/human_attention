import hashlib
from ... import config as runtime
import random
import time
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from .common import get, item, image_allowed


def fetch(source, operation, config, cursor, device, h):
    cursor = cursor or {}
    provider = cursor.get("provider") or random.choice(("snake", "snakemobile"))
    category = config.get("topics", "").strip()
    how = config.get("category_how", "")
    params = {
        "order": "random",
        "seed": cursor.get("seed", int(time.time() * 1000)),
        "no": cursor.get("no", 99999999),
        "id": "",
        "catehow": how,
        "catewhat": category,
    }
    response = get(
        h,
        f"https://api.nguaduot.cn/{provider}/v4",
        params=params,
        headers={
            "Timeline-Client": runtime.get("TIMELINE_CLIENT_KEY", "timelineweb"),
            "Timeline-Device": device,
            "Timeline-User": "",
            "Timeline-Pwd": "",
        },
    ).json()
    require_gallery_success(response)
    rows = response["data"]
    number = min((r["no"] for r in rows if "no" in r), default=1) - 1
    next_cursor, exhausted = (
        {"seed": params["seed"], "no": number, "provider": provider},
        not rows or number < 1,
    )
    for row in rows:
        for field in ("thumburl", "imgurl"):
            row[field] = decode_url(row.get(field), row.get("rawprovider") or provider)
    data = [
        item(
            source,
            r["id"],
            "image",
            r.get("title")
            or (r.get("topic") or "").strip(",").replace(",,", " · ")
            or "A moment outside",
            r.get("srcurl") or "https://gallery.timeline.ink/rand",
            r.get("story") or "",
            r.get("copyright") or "",
            None,
            image=r["thumburl"],
            original=r.get("imgurl"),
            image_version=3,
            width=r["width"],
            height=r["height"],
            external_id=r["id"],
            image_provider=r.get("rawprovider") or provider,
        )
        for r in rows
        if not r.get("extend")
        and r.get("thumburl")
        and image_allowed(r.get("rawprovider") or provider, r["thumburl"])
    ]
    for row in data:
        if row["url"] == "https://gallery.timeline.ink/rand":
            row["url"] += "#" + str(row["external_id"])
    return data, next_cursor, exhausted


def decode_url(url, provider):
    """Match the gallery's decryptUrl; ordinary filenames pass through unchanged."""
    if not url or not provider:
        return url
    path, sep, query = url.partition("?")
    prefix, slash, filename = path.rpartition("/")
    stem, dot, extension = filename.partition(".")
    if len(stem) < 32:
        return url
    try:
        key = (provider * 16)[-16:].encode()
        iv = hashlib.md5(key).hexdigest()[8:24].encode()
        decoder = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        decoded = (
            (decoder.update(bytes.fromhex(stem[:32])) + decoder.finalize())
            .rstrip(b"\0")
            .decode()
        )
        if not decoded:
            return url
        return prefix + slash + decoded + stem[32:] + dot + extension + sep + query
    except (ValueError, UnicodeDecodeError):
        return url


class GalleryError(ValueError):
    pass


def require_gallery_success(response):
    if response.get("status") != 1:
        raise GalleryError(
            "Timeline API rejected the request; check service authorization and configuration"
        )
