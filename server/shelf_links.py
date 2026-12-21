"""Private share references only. Never send links, passcodes or cloud file identifiers to clients."""

import re, hashlib
from shelf_match import share

PATTERN = re.compile(
    r"https://pan\.quark\.cn/s/[A-Za-z0-9]{12}/?(?:\?pwd=[A-Za-z0-9]{4,12})?(?:#/list/share/[0-9a-zA-Z_-]{1,64})?"
)


def canonical(url):
    if not isinstance(url, str) or not PATTERN.fullmatch(url):
        raise ValueError("请填写有效的夸克分享链接")
    return url


def public_part(url):
    return re.sub(r"\?pwd=[A-Za-z0-9]{4,12}", "", url)


def ref(url):
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def ident(url):
    return share(public_part(url)), url.partition("#")[2].lower()


def entries(x, data):
    seen = set()
    for i, v in enumerate([r["quark"] for r in x["candidates"]] + list(data)):
        if i >= len(x["candidates"]):
            try:
                canonical(v)
            except ValueError:
                continue
        code = ident(v)
        if not code[0] or code in seen:
            continue
        seen.add(code)
        yield v, i >= len(x["candidates"])
