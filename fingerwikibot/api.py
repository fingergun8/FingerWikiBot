import time
from getpass import getpass
from pathlib import Path
import requests

URL = "https://commons.wikimedia.org/w/api.php"
BOT = "FingerWikiBot"


def check():
    if Path("STOP").exists():
        raise SystemExit("STOP")


def pause(seconds):
    end = time.monotonic() + seconds
    while True:
        check()
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.3, left))


class API:
    def __init__(self, cfg):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "FingerWikiBot/0.1 (https://commons.wikimedia.org/wiki/User:FingerWiki)"
            }
        )
        self.last = 0

    def call(self, action="query", **args):
        post = action != "query"
        params = dict(
            action=action,
            format="json",
            formatversion=2,
            maxlag=self.cfg["maxlag"],
            **args,
        )
        for i in range(self.cfg["retries"] + 1):
            pause(self.last + self.cfg["request_seconds"] - time.monotonic())
            self.last = time.monotonic()
            delay = max(5 * 2**i, self.cfg.get("edit_seconds", 15) if post else 0)
            try:
                r = self.session.request(
                    "POST" if post else "GET",
                    URL,
                    **({"data": params} if post else {"params": params}),
                    timeout=(10, 45),
                    allow_redirects=False,
                )
                if r.status_code == 429 or 500 <= r.status_code < 600:
                    code = str(r.status_code)
                    wait = r.headers.get("Retry-After", "")
                    if wait.isdigit():
                        delay = max(delay, int(wait))
                else:
                    r.raise_for_status()
                    data = r.json()
                    if "error" not in data:
                        if data.get("warnings"):
                            raise RuntimeError(str(data["warnings"]))
                        return data
                    code = data["error"]["code"]
                    if code not in (
                        "maxlag",
                        "ratelimited",
                        "readonly",
                        "internal_api_error_DBConnectionError",
                    ):
                        raise RuntimeError(code)
            except requests.HTTPError:
                raise
            except requests.RequestException:
                code = "network"
            if (
                i == self.cfg["retries"]
                or post
                and code not in ("429", "maxlag", "ratelimited", "readonly")
            ):
                raise RuntimeError(code)
            print("Retry", code, delay, flush=True)
            pause(delay)

    def members(self, root, kind, limit, cursor):
        return self.call(
            list="categorymembers", cmtitle=root, cmtype=kind, cmlimit=limit, **cursor
        )

    def pages(self, titles):
        if sum(len(t.encode("utf8")) for t in titles) > 2300:
            mid = len(titles) // 2
            if not mid:
                raise ValueError("title too long")
            return self.pages(titles[:mid]) | self.pages(titles[mid:])
        pages = {}
        cursor = {}
        while True:
            data = self.call(
                titles="|".join(titles),
                prop="revisions|categories",
                cllimit=500,
                rvslots="main",
                rvprop="content|ids|user",
                **cursor,
            )
            for p in data["query"]["pages"]:
                base = pages.setdefault(p["title"], dict(p, categories=[]))
                base["categories"].extend(c["title"] for c in p.get("categories", []))
            if "continue" not in data:
                if set(titles) != set(pages):
                    raise RuntimeError("incomplete page response")
                return pages
            cursor = data["continue"]

    def login(self):
        name = input("FingerWikiBot@BotPassword name: ")
        if not name.startswith(BOT + "@"):
            raise SystemExit("Wrong account")
        token = self.call(meta="tokens", type="login")["query"]["tokens"]["logintoken"]
        result = self.call("login", lgname=name, lgpassword=getpass(), lgtoken=token)
        if (
            result["login"]["result"] != "Success"
            or self.call(meta="userinfo")["query"]["userinfo"]["name"] != BOT
        ):
            raise SystemExit("Login failed")
        self.token = self.call(meta="tokens")["query"]["tokens"]["csrftoken"]

    def edit(self, title, text, rev, summary):
        r = self.call(
            "edit",
            title=title,
            text=text,
            baserevid=rev,
            nocreate=1,
            assertuser=BOT,
            summary=summary,
            token=self.token,
            **{"assert": "user"},
        )["edit"]
        if r.get("result") != "Success" or r.get("oldrevid") != rev or "nochange" in r:
            raise RuntimeError("verify revision manually")
        return r["newrevid"]
