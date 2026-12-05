import random
from collections import defaultdict


def mix(rows, seed, previous=None):
    """Randomize within days, avoiding the preceding source whenever possible."""
    rng = random.Random(str(seed))
    days = defaultdict(lambda: defaultdict(list))
    for row in rows:
        days[row["collection_day"]][row["source"]].append(row)
    result = []
    for day in sorted(days, key=lambda d: str(d or ""), reverse=True):
        groups = days[day]
        for group in groups.values():
            if group and group[0].get("source_kind") in ("arxiv", "github"):
                group.sort(key=lambda r: str(r.get("published") or ""))
            else:
                rng.shuffle(group)
        last = (
            previous["source"]
            if previous and str(previous["collection_day"] or "") == str(day or "")
            else None
        )
        while groups:
            choices = [source for source in groups if source != last] or list(groups)
            source = rng.choice(choices)
            result.append(groups[source].pop())
            last = source
            if not groups[source]:
                del groups[source]
    return result
