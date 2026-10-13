---
name: anime-taste
description: >
  Learn a user's anime taste from their watch history and recommend anime they'll
  actually like. Use when the user wants anime recommendations ("recommend me some
  anime", "what should I watch next", "any good isekai/romance/healing shows?"),
  wants to (re)build or tune their taste profile, or asks to find a specific title in
  their catalog. Pairs with a downloader (e.g. quark-tracker) to actually fetch picks.
  Triggers: recommend anime, what to watch, build my taste, anime taste, 推荐动漫,
  追番推荐, 口味画像.
---

# anime-taste — taste-driven anime recommender (AI driver)

You (the agent) turn a user's watch history into a personal **taste profile**, then
score a **catalog** of anime against it and surface the best unwatched picks. The
deterministic math lives in `src/`; your job is the judgement: build/tune the profile,
read the ranked output, apply final sense-checks, write human reasons, and (optionally)
hand picks to a downloader.

All scripts read `config.json` (copy from `config.example.json`). Run them with
`python3 src/<script>.py`. Pass `--config <path>` if it's not at the repo root.

## Data flow

```
catalog source (.docx/.csv/.json)  ──parse_catalog──►  catalog.json
                                                          │ enrich_tmdb   (canonical meta + JP original name)
                                                          ▼
                                                       catalog_tmdb.json
                                                          │ enrich_anilist (fine tags/genres/score)
                                                          ▼
                                                       catalog_enriched.json ──┐
your watch history (Jellyfin / watched.json) ──jf_pull──► watched.json ───────┤
your taste model (YOU build this) ───────────────────────► taste_profile.json ┤
                                                                               ▼
                                                            recommend / anime_taste.py
                                                                 (ranked picks, by cluster)
```

## First-time setup (once)

> **A ready catalog already ships** at `catalog/catalog_enriched.json` (2,435 anime with
> Quark links, already tagged), and `config.json` defaults point at it. If the user is fine
> using it, **skip steps 2–3** and go straight to building the taste profile — recommend
> works immediately. Do steps 2–3 only when the user brings their own catalog.

1. `cp config.example.json config.json` and fill in: TMDB key (free, required only if you
   re-enrich your own catalog), the taste source (Jellyfin URL+login, or `type:"file"` + a
   hand-written `watched.json`), and how to deliver picks (`notify`).
2. *(own catalog only)* Put it at `paths.catalog_source` (a Word/CSV/JSON list of
   `name + share-link`). Run `python3 src/parse_catalog.py` → `catalog.json`.
3. *(own catalog only)* Enrich (the slow part; do it once and on catalog updates):
   - `python3 src/enrich_tmdb.py` — **must run where api.themoviedb.org is reachable**
     (in mainland China, run on the NAS/VPS, not a home connection).
   - `python3 src/enrich_anilist.py` — runs anywhere; no key.
4. Pull watch history: `python3 src/jf_pull.py` (skip if you wrote `watched.json` by hand).

## Build the taste profile (your most important job)

The recommender is only as good as `taste_profile.json`. **Do not hand the user the
example profile** — build theirs:

1. Run `python3 src/anime_taste.py taste-data`. It returns, as JSON: every watched show
   with its AniList tags, plus `tag_frequency` / `genre_frequency` weighted by
   engagement (finished = 1.0, in-progress = 0.6).
2. Infer clusters and weights:
   - The high-frequency tags among **finished** shows → positive weights, grouped into
     2–4 **clusters** (e.g. an "isekai/action" cluster and a "romance/slice-of-life"
     cluster often emerge). Put the strongest signals at the top of each cluster.
   - Tags common in **dropped / low-% / disliked** shows → `negative_tags`.
   - Set `global_tags` for cross-cutting prefs (e.g. protagonist gender).
3. **Interview the user for the things data can't tell you** (3–6 short questions), e.g.:
   "Is fanservice/ecchi a plus or a turn-off?", "Do you avoid tragedy/gore?",
   "Older shows OK or only recent?", "Any genres that are an instant no?" Fold answers
   into weights, `negative_tags`, `year_penalty`, and `quality_gate`.
4. Write `taste_profile.json` (schema = `taste_profile.example.json`; the `_*` keys are
   docs and are ignored). Keep your reasoning in your reply, not in the file.
5. **Calibrate**: run `python3 src/recommend.py --top 15` and show the user the top of
   each cluster. Ask "do these look right?" Adjust weights until they say yes. This
   loop is the whole game — a profile the user signs off on is the deliverable.

## Recommend

- **On-demand**: `python3 src/anime_taste.py recommend [genre] [N]`
  - no args → top picks across clusters; `recommend isekai 5` → 5 isekai-leaning picks;
    free-text genre words map via `genre_synonyms` in the profile (any language).
  - It excludes everything watched/blocked/recently-pushed, delivers via `notify`, and
    records the batch so the user can reply with numbers.
- **Find a specific title**: `python3 src/anime_taste.py find "<title>"` → JSON
  candidates `[{i,name,year,original_name,link}]` (fuzzy, by name/original name). Use for
  "do I have X / I want to watch X".
- **Map a reply**: when the user answers a pushed list with numbers,
  `python3 src/anime_taste.py dl <num...>` → `[{name, link}]` for those picks.
- **Always add value on top of the math**: when you present picks, write a one-line
  reason per show tied to the user's taste ("dungeon-crawl isekai with an OP lead — your
  top cluster"), and drop anything that's a bad fit despite a high score (you can see the
  tags). The script ranks; you curate.

## Automate (optional)

`weekly` and `watch` are built for cron:
- `python3 src/anime_taste.py weekly` — a per-cluster mix, delivered + remembered.
- `python3 src/anime_taste.py watch --init` once to baseline, then
  `python3 src/anime_taste.py watch` on a timer — when the user **finishes a show that
  has actually ended** (TMDB status), it pushes similar picks.
Example: `0 20 * * 5  cd /path/anime-taste && python3 src/anime_taste.py weekly` (Fri 20:00).

## Download the picks (optional, separate concern)

anime-taste only recommends; it carries each pick's `link` through untouched. To actually
download, hand that link to your downloader. If the catalog uses Quark share links, the
sibling project **quark-tracker** (https://github.com/Fanxiaoyao66/quark-tracker) takes a
share link and downloads + renames into a media library. Keep the two concerns separate:
recommend here, fetch there.

## Maintenance

- "Don't recommend X again" → `python3 src/anime_taste.py block "<name>"`.
- Catalog changed → re-run `parse_catalog` then the two enrich steps (enrichment is
  idempotent; only re-fetches what's there). Then recommendations pick up new titles.
- Taste drifted → re-run `taste-data` and tune `taste_profile.json`.

## Notes & gotchas

- **AniList tags are the engine.** Fine tags improve ranking; genre-only fallbacks remain less precise. Preserve
  `al_source`/`al_confident` and do not invent fine tags or ratings. AniList search by Chinese name ~fails — that's why stage 1
  (TMDB) gets the **Japanese original name** first and stage 2 keys AniList on it.
- TMDB from mainland China is blocked on home ISPs; run `enrich_tmdb` on a server.
- Delivery is pluggable: `notify.type` = `none` (print), `command` (run any sender with
  `{message}`/`{image}` — a local poster-grid file), or `webhook` (text only).
- Never commit `config.json`, `taste_profile.json`, `data/`, or the user's catalog —
  they hold credentials / personal data (already in `.gitignore`).

## Season-specific downloader handoff

When a user asks for a specific season, preserve the season in the handoff:
`quark_ctl.py autodl --link <link> --name <show> --season N` (background execution).
The catalog title is only a hint about share contents. Use the downloader's read-only
audit, existing-library checks and requested-season guards. Do not silently download
all seasons from a collection or rerun a season already downloaded and monitored.
