"""Fixed login and status operations for the embedded Quark client."""

import contextlib, io, json, os, signal, stat, sys, tempfile, time, uuid
from pathlib import Path
from urllib.parse import urlencode
import requests
from quark_auto_save import Quark

CONFIG = Path(os.environ["FANYU_QUARK_CONFIG"])
PORTAL = "https://pan.quark.cn/"
CAS = "https://uop.quark.cn/cas/ajax/"
TIMEOUT = (4, 8)


def output(event, payload=""):
    print(event, payload, file=sys.__stdout__, flush=True)


def fields(value):
    return dict(kv.strip().split("=", 1) for kv in value.split(";") if "=" in kv)


def inspect(cookie, full=False):
    client = Quark(cookie, 0)
    if full:
        data = client._send_request(
            "GET", PORTAL + "account/info", params={"fr": "pc", "platform": "pc"}, timeout=TIMEOUT
        ).json()
        if not (data.get("success") and data.get("data")):
            return "unknown", {}
    r = client._send_request(
        "POST",
        client.BASE_URL + "/1/clouddrive/file/info/path_list",
        params={"pr": "ucpro", "fr": "pc"},
        json={"file_path": ["/"], "namespace": "0"},
        timeout=TIMEOUT,
    )
    data = r.json()
    code = str(data.get("code"))
    msg = str(data.get("message") or data.get("msg") or "").lower()
    if r.status_code == 200 and code == "0":
        return "valid", r.cookies
    if r.status_code in (200, 401, 403) and (
        code == "AUTH_ERROR:50051"
        or (
            code == "31004" and any(s in msg for s in ("st invalid", "invalid service ticket", "50051"))
        )
    ):
        return "expired", {}
    return "unknown", {}


def replace_cookie(old, new):
    raw = CONFIG.read_bytes()
    data = json.loads(raw)
    meta = CONFIG.stat()
    if data["cookie"][0] != old or CONFIG.is_symlink():
        return False
    data["cookie"][0] = new
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, prefix=".fanyu-", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
            if json.loads(tmp.read_bytes()) != data or CONFIG.read_bytes() != raw:
                return False
            os.fchmod(f.fileno(), stat.S_IMODE(meta.st_mode))
            os.replace(tmp, CONFIG)
        finally:
            tmp.unlink(missing_ok=True)
    return True


def login(old):
    s = requests.Session()
    s.headers.update(
        {
            "Referer": PORTAL,
            "Origin": PORTAL.rstrip("/"),
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36",
        }
    )

    def cas(action, **args):
        r = s.get(
            CAS + action,
            params=dict(client_id="532", v="1.2", request_id=str(uuid.uuid4()), **args),
            timeout=TIMEOUT,
            allow_redirects=False,
        )
        return r.json()

    token = cas("getTokenForQrcodeLogin")["data"]["members"]["token"]
    if not token:
        return "unknown"
    output(
        "qr",
        "https://su.quark.cn/4_eMHBJ?"
        + urlencode(
            dict(
                token=token,
                client_id="532",
                ssb="weblogin",
                uc_param_str="",
                uc_biz_str="S:custom|OPT:SAREA@0|OPT:IMMERSIVE@1|OPT:BACK_BTN_STYLE@0",
            )
        ),
    )
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        time.sleep(2)
        try:
            data = cas("getServiceTicketByQrcodeToken", token=token)
        except (requests.RequestException, ValueError):
            continue
        status = data.get("status")
        if status == 2000000:
            break
        if status != 50004001:
            return "timeout" if status in (50004002, 50004003, 50004004) else "unknown"
    else:
        return "timeout"
    output("verifying")
    ticket = data["data"]["members"]["service_ticket"]
    r = s.get(
        PORTAL + "account/info",
        params={"fr": "pc", "platform": "pc", "st": ticket},
        timeout=TIMEOUT,
        allow_redirects=False,
    ).json()
    if not r.get("success") or not r.get("data"):
        return "unknown"
    for _ in range(3):
        try:
            s.get(
                Quark.BASE_URL + "/1/clouddrive/config",
                params={"pr": "ucpro", "fr": "pc"},
                timeout=TIMEOUT,
                allow_redirects=False,
            )
            if "__puus" in s.cookies:
                break
        except requests.RequestException:
            continue

    def cookie():
        jar = {
            c.name: c.value
            for c in s.cookies
            if c.domain.lstrip(".") in ("quark.cn", "pan.quark.cn", "drive-pc.quark.cn")
        }
        return "; ".join(k + "=" + v for k, v in sorted(jar.items()))

    new = cookie()
    if not fields(new).get("__uid") or (old and fields(new).get("__uid") != fields(old).get("__uid")):
        return "mismatch"
    state, extra = inspect(new, True)
    if state != "valid":
        return "unknown"
    s.cookies.update(extra)
    new = cookie()
    if (
        not fields(new).get("__uid")
        or (old and fields(new).get("__uid") != fields(old).get("__uid"))
        or not fields(new).get("__puus")
    ):
        return "mismatch"
    if inspect(new, True)[0] != "valid":
        return "unknown"
    if not replace_cookie(old, new):
        return "changed"
    saved = json.loads(CONFIG.read_bytes())["cookie"][0]
    return "valid" if saved == new and inspect(saved, True)[0] == "valid" else "changed"


def main(mode):
    old = json.loads(CONFIG.read_bytes())["cookie"][0]
    status = inspect(old)[0] if old else "expired"
    if mode == "login" and status != "valid":
        return login(old)
    return status


if __name__ == "__main__":
    signal.alarm(210 if sys.argv[1] == "login" else 25)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = main(sys.argv[1])
    except Exception:
        result = "unknown"
    output(result)
