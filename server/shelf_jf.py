from shelf_match import *
import urllib.parse, urllib.request, urllib.error
from settings import JF_TV, JF_MOVIES, JF_ROOT, JF_MOV_ROOT
import anime_reco as jf

jf._DEVMODE = "shelf-sync"


class Client:
    def __init__(self):
        self.token = self.uid = None

    def logout(self):
        if self.token:
            try:
                jf.jf_req("/Sessions/Logout", self.token, {}, "POST", 1)
            except Exception:
                pass
        self.token = self.uid = None

    def refresh_import(self, tid, season, folder, files):
        # Only refresh a season whose exact container path and provider id were matched.
        if not self.token or not files:
            return False
        if folder in ("", "..", ".") or Path(folder).name != folder:
            return False
        if season is None:
            root = JF_MOV_ROOT / folder
            sid = None
        else:
            root = JF_ROOT / folder / ("Season %02d" % season)
            sid = getattr(self, "show_paths", {}).get((str(root.parent), str(tid)))
        reqpath = "/Library/Media/Updated"
        body = json.dumps(
            {"Updates": [{"Path": str(root / f.name), "UpdateType": "Created"} for f in files]}
        ).encode()
        if sid:
            data = jf.jf_req(
                "/Shows/" + sid + "/Seasons?UserId=" + self.uid + "&Fields=Path",
                self.token,
                _tries=1,
            )
            matches = [
                s["Id"]
                for s in data["Items"]
                if s.get("IndexNumber") == season and s.get("Path", "").rstrip("/") == str(root)
            ]
            if len(matches) == 1:
                reqpath = (
                    "/Items/"
                    + matches[0]
                    + "/Refresh?Recursive=true&MetadataRefreshMode=Default&ImageRefreshMode=Default&ReplaceAllMetadata=false&ReplaceAllImages=false"
                )
                body = b""
        r = urllib.request.Request(
            jf.JF + reqpath,
            data=body,
            headers={"X-Emby-Token": self.token, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(r, timeout=8) as res:
            return 200 <= res.status < 300

    def load(self, idx):
        if not self.token:
            self.token, self.uid = jf.jf_auth()

        def call(path):
            return jf.jf_req("/Users/" + self.uid + "/" + path, self.token, _tries=1)

        def fetch(v, kind):
            result = []
            while True:
                q = urllib.parse.urlencode(
                    dict(
                        ParentId=v["Id"],
                        Recursive="true",
                        IncludeItemTypes=kind,
                        Fields="SeriesId,Path"
                        if kind == "Episode"
                        else "ProviderIds,OriginalTitle,Path",
                        EnableImages="false",
                        EnableUserData="true",
                        SortBy="SortName",
                        SortOrder="Ascending",
                        StartIndex=len(result),
                        Limit=1250,
                    )
                )
                d = call("Items?" + q)
                result.extend(d["Items"])
                if len(result) >= d["TotalRecordCount"]:
                    break
                if not d["Items"]:
                    raise ValueError("Partial library")
            if len({x["Id"] for x in result}) != len(result):
                raise ValueError("Partial pages")
            return result

        try:
            views = {v["Name"]: v for v in call("Views")["Items"]}
            if JF_TV not in views:
                raise ValueError("Missing Jellyfin TV library")
            movies = [
                movie
                for name in JF_MOVIES
                if name in views
                for movie in fetch(views[name], "Movie")
            ]
            shows = fetch(views[JF_TV], "Series")
            episodes = fetch(views[JF_TV], "Episode")
            from shelf_media import visible

            movies, episodes = visible(movies), visible(episodes)
            play = {}
            data, extra, n = mapped(idx, movies, shows, episodes, play)
            self.spanning_items = {str(r["Id"]) for r in episodes if
                  (r.get("IndexNumberEnd") or 0) > (r.get("IndexNumber") or 0)}
            self.media_paths = {str(v["Id"]): v.get("Path", "") for v in movies + episodes}
            self.play_index = {"uid": self.uid, "items": play}
            self.show_paths = {
                ((r.get("Path") or "").rstrip("/"), provider(r)): r["Id"]
                for r in shows
                if r.get("Path") and provider(r)
            }
            return dict(
                library=data,
                films=extra,
                time=datetime.datetime.now().isoformat(timespec="seconds"),
                stats=dict(films=len(movies), shows=len(shows), matched=n),
            )
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                self.token = self.uid = None
            raise


if __name__ == "__main__":
    idx = catalog()
    j = Client()
    try:
        state = j.load(idx)
        print(
            state["stats"],
            collections.Counter(
                (
                    "movie" if x["movie"] else "season",
                    "watched" if x["done"] else "started" if x["start"] else "local",
                )
                for x in state["library"].values()
            ),
        )
        print("links", collections.Counter(len(x["candidates"]) for x in idx.values()))
        print(
            "sample",
            [
                (idx[k]["n"], s["count"], s["total"], s.get("planned"))
                for k, s in state["library"].items()
                if k in idx and s["done"]
            ][:4],
        )
        print("movies linked", sum(v["key"] in idx for v in state["films"]))
        print(
            "needed",
            [
                (idx[k]["n"], s["total"], s.get("planned"))
                for k, s in state["library"].items()
                if k in idx and not s["done"] and s["total"] == s["count"]
            ][:6],
        )
    finally:
        j.logout()
