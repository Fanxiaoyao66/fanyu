"""Read one public, virtualized KDocs table in a fresh, isolated Chromium."""

import json
import sys
import os
import time
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

URL = "https://www.kdocs.cn/l/cnOBXUamMBJJ"
SAMPLE = r"""() => {
 const root=document.querySelector('.otl-main-editor'), box=document.querySelector('.otl-scroll-container')
 if(!root||!box)return null
 const rows=[],heads=[]
 for(const a of root.querySelectorAll('table a[href]')){
  const raw=a.getAttribute('href')||''
  if(!raw.startsWith('https://pan.quark.cn/s/'))continue
  const cell=a.closest('td,th')
  if(!cell)continue
  const text=cell.innerText.trim().replace(/\s+/g,' '), own=a.innerText.trim().replace(/\s+/g,' ')
  const title=cell.querySelectorAll('a[href*="pan.quark.cn/s/"]').length>1 ? own : text
  if(title)rows.push([title,raw])
 }
 for (const h of root.querySelectorAll('h1,h2')) heads.push(h.innerText.trim().replace(/\s+/g,' '))
 return {rows,heads,y:box.scrollTop,height:box.scrollHeight,view:box.clientHeight}
}"""
ALLOWED = ("wps.cn", "wpscdn.cn", "kdocs.cn", "wps.com", "wpscdn.com")


def route(req):
    target = urlsplit(req.request.url)
    if (
        target.scheme == "https"
        and target.hostname
        and any(target.hostname == h or target.hostname.endswith("." + h) for h in ALLOWED)
        and req.request.resource_type not in {"media", "image", "font"}
    ):
        return req.continue_()
    return req.abort()


def read():
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.environ.get(
                "FANYU_KDOCS_BROWSER", "/usr/bin/chromium-headless-shell"
            ),
            headless=True,
            args=["--disable-dev-shm-usage", "--disable-background-networking"],
        )
        try:
            page = browser.new_page(
                locale="zh-CN",
                viewport={"width": 1450, "height": 1650},
                accept_downloads=False,
                service_workers="block",
            )
            page.context.route("**/*", route)
            page.goto(URL, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_selector(
                '.otl-main-editor table a[href*="pan.quark.cn/s/"]', timeout=45000, state="attached"
            )
            page.evaluate("document.querySelector('.otl-scroll-container').scrollTop=0")
            rows = {}
            heads = set()
            stable = 0
            empty = 0
            for _ in range(150):
                page.wait_for_timeout(480)
                snap = page.evaluate(SAMPLE)
                if not snap or not snap["rows"]:
                    empty += 1
                    if empty > 8:
                        raise ValueError("missing document content")
                    continue
                empty = 0
                heads.update(snap["heads"])
                before = len(rows)
                for title, url in snap["rows"]:
                    if len(title) > 240 or len(url) > 180 or len(rows) > 10000:
                        raise ValueError("unexpected table")
                    rows[(title, url)] = None
                if snap["y"] + snap["view"] >= snap["height"] - 2:
                    stable = stable + 1 if before == len(rows) else 0
                    if stable >= 3:
                        return {
                            "url": URL,
                            "title": page.title(),
                            "time": int(time.time()),
                            "complete": True,
                            "headings": sorted(heads),
                            "rows": list(rows),
                        }
                else:
                    stable = 0
                    page.evaluate(
                        "() => {const b=document.querySelector('.otl-scroll-container');b.scrollBy(0,b.clientHeight*.75)}"
                    )
            raise ValueError("incomplete document")
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        print(json.dumps(read(), ensure_ascii=False))
    except Exception as exc:
        sys.exit("KDocs public page not ready: " + type(exc).__name__)
