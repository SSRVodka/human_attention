"""Text and captions from public Telegram channel previews."""

from bs4 import BeautifulSoup
from .common import get, item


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
            )
        )
    diagnostics = (
        [f"Skipped {skipped} media-only or service messages"] if skipped else []
    )
    return list(reversed(rows)), None, True, diagnostics
