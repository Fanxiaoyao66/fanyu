# Fanyu · 番屿

[中文与功能截图](README.md) · [Deployment guide in Chinese](SETUP.md) · [Original anime-taste CLI](CLI.md)

Fanyu is a self-hosted anime library with a Chinese interface. Search by year range and semantic tags, compare ratings from four sites, and see which episodes you have watched or still need.

Fanyu includes **2,399 anime titles** (counting seasons separately) and **2,404 Quark Drive share links**. Connect Jellyfin and Quark Drive and [enable on-demand downloads](SETUP.md#下载与存储) to **download directly to your NAS** from a title's detail page. Choose a single episode or fill in missing episodes in one click.

**Docker can update the catalog every week** from this [community collection on WPS Docs](https://www.kdocs.cn/l/cnOBXUamMBJJ). Open [同步记录](assets/screenshots/updates.png) to browse new titles by week or inspect individual runs, source changes and titles that need review. History persists in the `/data` volume. Syncing the catalog does not download video files. Episode availability depends on the original shares.

[![Fanyu home and library](assets/screenshots/home.jpg)](assets/screenshots/home.jpg)

## Run with Docker Compose

```bash
git clone https://github.com/Fanxiaoyao66/fanyu.git
cd fanyu
docker compose up -d --build
docker compose logs fanyu
```

You can also import [compose.nas.yaml](https://raw.githubusercontent.com/Fanxiaoyao66/fanyu/main/compose.nas.yaml) into a NAS panel that supports Git builds. Both options build the image locally. Set `FANYU_DATA_PATH` (default `./runtime`) and `FANYU_MEDIA_PATH` (default `./media`) to persistent folders before starting.

1. Open [localhost:8789](http://localhost:8789) or use your NAS's private IP. Enter the single-use setup code printed in the container log and create a password of at least 12 characters. All signed-in devices share one household library and administrative privileges.
2. Open the gear menu to configure Jellyfin, Quark Drive and a TMDB v3 API key. These are optional. Check that the media mount points to the same files as Jellyfin before enabling downloads.
3. Use **后台任务** to refresh metadata, generate recommendations or enable read-only source scans. The first full refresh downloads BGE and metadata snapshots and may take several hours. Scanning and downloading are off by default.
4. Under **后台任务 → 金山文档 · 动漫库**, enable **每周自动同步** and save to sync once now and every Monday at 03:30 (UTC+8). This is off by default. Use **立即同步** for a one-time update. See the [sync and rollback guide](SETUP.md#金山文档每周同步).

Keep `/data` private. Integration credentials are stored locally in plaintext. Use an HTTPS reverse proxy for remote access, preserve the browser's Host and Origin and set `FANYU_HOSTS` to your domain name. Avoid forwarding the HTTP port to the internet.

### OVAs, specials and films

For split seasons, choose a single episode, a whole part or only its missing episodes. The detail page shows the corresponding TMDB range. Episode 1 of a second part starting at episode 14 is saved as `S02E14` for season 2. Fanyu checks the file and season boundaries before allowing a manual download. [Numbering and upgrade notes](SETUP.md#分篇下载与入库编号)

Use **查看版本** to compare individual files for an episode or film. Automatic selection favors resolution first, including cropped 4K. Fanyu recognizes romanized release titles, HDR and Dolby Vision tags, and can match external subtitles within a release.

Choose **测速** to sample one version on the NAS. Quark may save a copy to your account. Fanyu removes local test data and caches the result for ten minutes. Speed never changes the quality ranking. After 30 seconds below 5 MB/s, Fanyu shows a warning. Switching requires confirmation and restarts only that file. From the download list, cancel a single episode or the remaining batch and keep completed files.

Administrators can enable the [media recycle bin](SETUP.md#媒体回收站) under **下载与存储**. Use **管理分集** beside the episode list heading to review an episode and its subtitles before moving them to the bin. Movie downloads can reuse folders with artwork, metadata, subtitles or recycled files. Fanyu checks again before saving to avoid overwriting an existing video.

After a full metadata refresh and a read-only share scan, run **识别系列** to find related releases. Open **系列作品** on a show's detail page to preview and download each verified title separately. A season batch skips these extras. Fanyu checks the individual file inside a shared folder and keeps verified TV specials in Jellyfin's `Season 00`. See the [matching rules](SETUP.md#ova特别篇与剧场版).

**系列发现** shows partial scans and retry times. The scanner moves past a failed share and retries it separately. It checks for ordinary episodes in mixed folders, credit sequences and titles already in the catalog. Search unresolved entries by title and filter by category or reason.

Open the **待核对** tab on a title to inspect unresolved releases in that series. Local BGE compares release names with catalog titles and aliases. The review list explains the evidence and can group entries by original work. Suggestions cannot start a download.

**Batch review** separates new titles from additional sources for existing titles. See episode coverage and platform ID corrections under 系列发现. Ambiguous season numbering stays in the review queue. [Importing a local review](SETUP.md#批量核对与补源) updates catalog data and source references without queuing downloads.

Select **核对文件** to inspect folders, filenames and sizes. Choose a suggested release or enter a title, select the exact files and check the episode numbers. **确认收录** adds the title to the catalog. You can then download it from its details page. Later scans retain your choices. Undo a selection in **系列发现 → 已确认** without removing downloaded media.

## Library and playback

After connecting Jellyfin, open **我的片库** to browse movies and series in a full-page grid or list. Search and sort your library, then click a cover to resume playback. The home carousel selects up to ten titles each day using favorites, recent visits, viewing activity and tags.

The player has its own URL, a collapsible episode list, audio and subtitle selection, playback speed, a data saver and a link to Jellyfin. Switching episodes keeps a single browser history entry. Back restores the previous list and scroll position.

Fanyu relays media through the same authenticated server and reports playback progress to the configured Jellyfin account. The household shares that account. Manual library marks remain in Fanyu. Some formats and image subtitles require Jellyfin transcoding. Playback does not require Quark or download permissions.

## Screenshots

The demo uses an expanded catalog and simulated viewing and library progress.

| Season and episode status | Connections |
| --- | --- |
| [![Episode status for Frieren](assets/screenshots/detail.jpg)](assets/screenshots/detail.jpg) | [![Configure integrations](assets/screenshots/connections.jpg)](assets/screenshots/connections.jpg) |

[Filter by year and tags](assets/screenshots/filters.jpg) · [Compare ratings](assets/screenshots/ratings.jpg) · [Explore AI tags](assets/screenshots/aitags.jpg) · [Background tasks](assets/screenshots/tasks.jpg)

The [native Python version](NATIVE.md) still works without Docker. Run `python -m unittest discover -s tests -v` for the offline test suite. Only use sources you are authorized to access.

[GNU AGPL v3](LICENSE). This product uses the TMDB API but is not endorsed or certified by TMDB.
