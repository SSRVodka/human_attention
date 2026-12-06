"""Weighted admission shares; collection clocks and storage belong to callers."""

import hashlib
import heapq
from fractions import Fraction


def distribute(total, weights, spent=None, seed=""):
    spent = spent or {}
    result = dict.fromkeys(weights, 0)
    queue = [
        (Fraction(2 * spent.get(key, 0) + 1, weight),
         hashlib.sha256(f"{seed}:{key}".encode()).hexdigest(), key)
        for key, weight in weights.items()
    ]
    heapq.heapify(queue)
    for _ in range(max(0, total)):
        if not queue:
            break
        _, tie, key = heapq.heappop(queue)
        result[key] += 1
        heapq.heappush(queue, (
            Fraction(2 * (spent.get(key, 0) + result[key]) + 1, weights[key]), tie, key
        ))
    return result
