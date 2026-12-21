# Fanyu · 番屿

[中文](README.md) · [Deployment guide in Chinese](SETUP.md) · [Original anime-taste CLI](CLI.md)

Fanyu is a self-hosted anime library with a Chinese web interface. It grew out of the anime-taste recommender. Explore titles by year range, genre and semantic tags. Compare scores, vote counts and scope across AniList, MyAnimeList, Bangumi and TMDB. Connect Jellyfin to see watch progress and missing episodes.

```bash
git clone https://github.com/Fanxiaoyao66/fanyu.git
cd fanyu
python server/fanyu.py
```

Use Python 3.11 or 3.12, or run `docker compose up -d`. Open [the local shelf](http://127.0.0.1:8789) and enter the key from `runtime/private/access.key` under **我的片库** to share bookmarks, history and manual watch marks across your own devices. The default server only listens on loopback. A single installation shares one personal library.

The starter snapshot covers 2,399 works and seasons from the original public catalog. Browsers load posters on demand from TMDB or AniList. The optional Linux metadata pipeline builds a richer local catalog using BGE, synopsis text, character information and public comments. No model weights, personal viewing history or credentials are included. Inventory scans and downloads are off by default. Only use sources you are authorized to access.

Try `python server/anime_reco.py preview 6` after startup. The [original CLI](CLI.md) remains in `src/` for compatibility. Run `python -m unittest discover -s tests -v` to test without accounts.

[GNU AGPL v3](LICENSE). This product uses the TMDB API but is not endorsed or certified by TMDB.
