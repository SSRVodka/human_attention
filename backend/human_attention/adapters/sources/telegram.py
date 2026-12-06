"""Text and captions from public Telegram channel previews."""

from bs4 import BeautifulSoup
import re
from .common import get, item, preview_url


def fetch(source, operation, config, cursor, device, h):
    channel = config["target"]
    response = get(h, f"https://t.me/s/{channel}")
    soup = BeautifulSoup(response.text, "html.parser")
    if not soup.select_one(".tgme_channel_info"):
        raise ValueError("Public Telegram channel preview unavailable")
    rows, skipped = [], 0
    for message in soup.select(".tgme_widget_message[data-post]"):
        identity = message["data-post"]
        text = message.select_one(".tgme_widget_message_text")
        stamp = message.select_one("time[datetime]")
        if not text or not text.get_text(strip=True):
            skipped += 1
            continue
        body = text.get_text("\n", strip=True)
        photo = message.select_one(".tgme_widget_message_photo_wrap")
        image = (
            re.search(r"url\(['\"]?([^'\")]+)", photo.get("style", ""))
            if photo
            else None
        )
        rows.append(
            item(
                source,
                identity,
                "article",
                body.splitlines()[0][:200],
                f"https://t.me/{identity}",
                body,
                channel,
                stamp["datetime"] if stamp else None,
                source_name=config["name"],
                image=preview_url(image[1]) if image else None,
            )
        )
    diagnostics = (
        [f"Skipped {skipped} media-only or service messages"] if skipped else []
    )
    return list(reversed(rows)), None, True, diagnostics
