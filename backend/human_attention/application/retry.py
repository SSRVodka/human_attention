from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import httpx
from ..adapters.sources.timeline import GalleryError


def retry(exc, attempts):
    delay = min(3600, 30 * 2 ** min(attempts, 7))
    if isinstance(exc, httpx.HTTPStatusError):
        value = exc.response.headers.get("Retry-After", "")
        if value.isdigit():
            delay = max(delay, int(value))
        elif value:
            try:
                delay = max(
                    delay,
                    int(
                        (
                            parsedate_to_datetime(value) - datetime.now(timezone.utc)
                        ).total_seconds()
                    ),
                )
            except (ValueError, TypeError):
                pass
        return f"Upstream HTTP {exc.response.status_code}; retry scheduled", delay
    if isinstance(exc, GalleryError):
        return str(exc), delay
    # Do not put request URLs, credentials, or upstream response bodies in status/logs.
    return f"{type(exc).__name__}; retry scheduled", delay
