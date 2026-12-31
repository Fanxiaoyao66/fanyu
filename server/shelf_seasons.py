"""Cross-season decisions never infer an offset from the smallest visible number."""

import re


def local_numbers(pairs, total, offset=0):
    """Use one numbering system per release, without silently dropping a conflicting tail."""
    if not pairs or not total or not offset:
        return pairs
    nums = {x for x, _ in pairs}
    if min(nums) <= 0:
        return []
    local = max(nums) <= total
    absolute = min(nums) > offset and max(nums) <= offset + total
    # A partial range fully inside both systems has no reliable interpretation.
    if local == absolute:
        return []
    if local:
        return pairs
    return [(n - offset, f) for n, f in pairs]


def marked_seasons(name):
    """Recognize unambiguous S02E13 and 2nd Season tokens in release names."""
    return {
        int(a or b)
        for a, b in re.findall(
            r"(?i)(?<![a-z0-9])(?:s0*([1-9]\d?)[. _-]*e\d{1,3}(?!\d)|([1-9]\d?)(?:st|nd|rd|th)[. _-]+season(?![a-z]))",
            name,
        )
    }


def identity_patches(selected):
    # Only replace the known obsolete crosswalk. A deliberate manual override wins.
    for key, old, right, mal in (
        ("584833", 187217, 198720, 62987),
        ("504950", 161410, 179706, 59369),
    ):
        q = selected.get(key)
        if q and q.get("al") == old:
            selected[key] = dict(q, al=right, mal=mal)
    return selected
