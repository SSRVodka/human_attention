"""Small shared logging boundary: safe fields, bounded repetition, no payloads."""

from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import json
import logging
import time
import traceback

import httpx
from . import config

_repeated = OrderedDict()


class Formatter(logging.Formatter):
    def format(self, record):
        fields = dict(getattr(record, "fields", {}))
        name = (
            record.getMessage()
            if record.name.startswith("human_attention")
            else "dependency_event"
        )
        if record.exc_info:
            fields["error"] = record.exc_info[0].__name__
            fields["trace"] = [
                f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno}:{f.name}"
                for f in traceback.extract_tb(record.exc_info[2])
            ]
        clean = {}
        for key, value in fields.items():
            numeric_usage = (
                key in {"input_tokens", "output_tokens", "estimated_tokens"}
                and type(value) is int
            )
            if not numeric_usage and any(
                s in key.lower()
                for s in (
                    "secret",
                    "token",
                    "password",
                    "query",
                    "prompt",
                    "body",
                    "cookie",
                    "authorization",
                )
            ):
                continue
            if isinstance(value, str) and ("://" in value or len(value) > 200):
                value = "ref:" + hashlib.sha256(value.encode()).hexdigest()[:12]
            clean[key] = value
        return json.dumps(
            {
                "time": datetime.fromtimestamp(
                    record.created, timezone.utc
                ).isoformat(),
                "level": record.levelname,
                "component": record.name,
                "event": name,
                **clean,
            },
            ensure_ascii=False,
            default=str,
        )


def configure():
    handler = logging.StreamHandler()
    handler.setFormatter(Formatter())
    logging.basicConfig(
        level=config.get("LOG_LEVEL", "INFO").upper(), handlers=[handler], force=True
    )
    for name in ("httpx", "httpcore", "PIL", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
        logger.setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").disabled = True


def repeat(key):
    now = time.monotonic()
    last, count = _repeated.get(key, (float("-inf"), 0))
    _repeated[key] = (last, count + 1)
    if now - last < 60:
        return None
    _repeated[key] = (now, 0)
    _repeated.move_to_end(key)
    if len(_repeated) > 256:
        _repeated.popitem(last=False)
    return count


def event(log, name, level=logging.INFO, limited=False, **fields):
    if limited:
        count = repeat((log.name, name, fields.get("route"), fields.get("status")))
        if count is None:
            return
        fields["repeated"] = count
    log.log(level, name, extra={"fields": fields})


def failure(log, name, exc, **fields):
    key = (log.name, name, fields.get("source", fields.get("task")), type(exc).__name__)
    count = repeat(key)
    if count is None:
        return
    expected = isinstance(exc, (httpx.HTTPError, TimeoutError))
    fields.update(error=type(exc).__name__, repeated=count)
    if isinstance(exc, httpx.HTTPStatusError):
        fields["status"] = exc.response.status_code
    log.log(
        logging.WARNING if expected else logging.ERROR,
        name,
        extra={"fields": fields},
        exc_info=None if expected else (type(exc), exc, exc.__traceback__),
    )


def recovered(log, name, **fields):
    scope = fields.get("source", fields.get("task"))
    keys = [k for k in list(_repeated) if k[:3] == (log.name, name, scope)]
    if keys:
        for key in keys:
            _repeated.pop(key, None)
        event(log, name + "_recovered", **fields)
