import hashlib
import json


def content_hash(data):
    return hashlib.sha256(
        json.dumps(
            {k: data.get(k) for k in ("title", "text", "author")}, sort_keys=True
        ).encode()
    ).hexdigest()
