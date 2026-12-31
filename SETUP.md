# 用 Docker 部署番屿

[首页与截图](README.md) · [Python 基础版](NATIVE.md) · [原版命令行](CLI.zh-CN.md)

## 首次启动

使用 Linux 容器和 Docker Compose v2。一个容器同时运行网页、账号管理、推荐和后台任务。无需提供 Docker 控制套接字，也无需单独部署夸克客户端容器。Jellyfin 由你自行提供。

**在 NAS 面板操作**　新建一个有持久工作目录的 Compose 项目，粘贴 [compose.nas.yaml 原文](https://raw.githubusercontent.com/Fanxiaoyao66/fanyu/main/compose.nas.yaml)。在项目环境变量或卷映射里设置实际路径，点击构建和启动。这个模板从 GitHub 的 `main` 分支构建，需支持 Git 构建上下文。面板只支持拉取镜像时，请使用下方命令行方式。

**在终端操作**　下载代码后用仓库内的 [compose.yaml](compose.yaml) 从本地构建。首次构建需要访问 Docker Hub、Debian 软件源、PyPI 和 GitHub。

```bash
git clone https://github.com/Fanxiaoyao66/fanyu.git
cd fanyu
# 如需修改目录、端口或域名，在此目录新建 .env
docker compose up -d --build
docker compose logs fanyu
```

| 可选项目变量 | 默认值 | 说明 |
| --- | --- | --- |
| `FANYU_DATA_PATH` | `./runtime` | 映射到 `/data`，存放登录信息、收藏、索引、模型、封面和队列 |
| `FANYU_MEDIA_PATH` | `./media` | 映射到 `/media`，填写有写入权限的媒体父目录 |
| `FANYU_PORT` | `8789` | 浏览器访问的宿主机端口，容器内固定为 `8789` |
| `FANYU_HOSTS` | 空 | 使用域名时填浏览器访问的主机名，多个用英文逗号分隔，不加协议、端口和路径 |

在可信局域网访问 `http://NAS的局域网IP:8789`。从容器日志找到「番屿首次设置码」，使用它创建 12 至 128 个字符的管理密码。未完成设置时也可从数据目录的 `private/setup.code` 读取。密码创建后设置码失效。之后每台设备用同一密码登录，会话有效期 7 天。一个实例共享一套账号、观看记录和管理权限。

**远程访问**　不要将 HTTP 端口裸露到公网。反向代理请启用 HTTPS，把域名写入 `FANYU_HOSTS`，在域名根路径转发至容器并保留浏览器的 `Host`（含非标准端口）和 `Origin`。仅允许本机反代时可将端口映射改成 `"127.0.0.1:8789:8789"`。

## 服务连接

打开右上角的齿轮进入[系统设置](assets/screenshots/connections.jpg)。各服务可以分开配置。先测试，再保存。保存后服务短暂重载，浏览器自动重连。正在下载或运行资料更新时，等待任务完成再保存。

- **Jellyfin**　填入番屿容器可以访问的地址、用户名、密码和媒体库名称。共享同一 Docker 网络时可使用 `http://jellyfin:8096`，否则请填写 NAS 内网地址。容器内的 `127.0.0.1` 指向番屿自己。点「测试连接」查看媒体库，核对剧集库名称。多个电影库用英文逗号分隔。保存后自动同步，也可点「立即同步」。手动标记已看保存在番屿。
- **夸克网盘**　点「扫码登录」，在手机上确认。也可以展开「使用 Cookie 配置」，粘贴本人的单行 Cookie，保存后检查登录状态。扫码绑定会直接写入本机，续登请使用同一账号。更换账号前先解除原绑定。绑定本身不会启动巡检或下载。
- **TMDB**　填写 [API Key（v3）](https://www.themoviedb.org/settings/api)，测试通过后保存。用于元数据更新和中文集标题。没有可用中文标题时保留季集编号。

已保存的密码、Cookie 和 API Key 不会回填到浏览器。字段留空时保留原值。更换 Jellyfin 服务器或账号需要重新输入密码。

## 金山文档每周同步

Docker 镜像内置 Chromium 和定时任务，无需在 NAS 上安装浏览器、添加计划任务或开放新端口。已有部署请先[重新构建镜像](#升级与备份)，保留原来的 `/data` 挂载。

1. 打开 **系统设置 → 后台任务 → 金山文档 · 动漫库**。点「立即同步」可单独更新一次，无需绑定夸克、Jellyfin 或 TMDB。
2. 要持续更新，打开「每周自动同步」并保存。默认关闭。首次开启后自动执行，之后每周一 03:30（UTC+8）运行。错过计划时间会在启动后补跑一次。自动任务失败后，分别等待 1 小时和 6 小时重试，最多重试两次。
3. 从首页、「我的片库」或设置页进入[同步记录](assets/screenshots/updates.png)，也可以收藏本站的 `/#/updates`。选中周次后，「整周汇总」显示该周本机新增的动漫，重复同步不会重复计数。第一次同步会包含内置快照以来的差异。点单次记录可看具体变更、耗时及失败原因。

同步读取[公开动漫收藏表](https://www.kdocs.cn/l/cnOBXUamMBJJ)，用 GitHub 上的 [bangumi-data](https://github.com/bangumi-data/bangumi-data) 核对片名和季度，并尝试从 AniList 获取新作品的封面和基础资料。完整评分和 AI 标签可通过[作品资料更新](#完整元数据与中文标签)补齐。文档不完整时保留原目录，共用链接或季度不明确的条目列为「待核对」。失效状态来自另外开启的网盘巡检。同步本身不会转存或下载视频。

每次同步的记录和已读取的片单快照长期保存在 `/data/private/kdocs-weekly/history.sqlite3`，请随整个数据目录备份。需要撤回时，打开有变更的成功记录，点击「回滚」并确认。回滚只撤回该批片单和片源变更，保留媒体文件、收藏和观看记录。遇到后续修改冲突或正在下载时会阻止回滚。下次同步可能重新收录这些条目。

## 片库与播放

保存 Jellyfin 配置后，等待首次同步完成，打开「我的片库」。浏览器可以收藏本站的 `/#/library/own`。点击封面直接播放，已匹配的番剧还可点击标题，在作品详情中选集。只要 Jellyfin 账号有相应的播放权限，就可以观看已入库的媒体，无需配置夸克或开启下载。

- **观看进度**　番屿从 Jellyfin 读取续播位置，并在播放、暂停和退出时向同一账号回报进度。同一个番屿实例的家庭成员共用这个账号。「我的片库」里的手动标记只保存在番屿，播放器中的已看操作会更新 Jellyfin。
- **音轨和字幕**　优先使用浏览器可播放的格式。遇到不兼容的编码、图片字幕或复杂字幕特效，可切换兼容播放或启用字幕烧录。请先确认 Jellyfin 允许该用户转码，并留意服务端负载。
- **网络和流量**　视频、字幕和播放清单都通过当前番屿地址传输。外网反向代理需支持长连接和 HTTP Range，媒体流量会经过代理。播放器的流量面板可开启热点节流，目标为 480p，减少预加载并暂停自动连播。统计仅为此浏览器的估算值。
- **使用 Jellyfin 打开**　首次使用请填写浏览器能访问的 Jellyfin 网页地址，地址仅保存在当前浏览器中。该地址可以与容器连接 Jellyfin 的地址不同。

已有 Git 部署可在仓库目录运行 `git pull --ff-only` 和 `docker compose up -d --build`。保留原有数据挂载，更新容器时正在播放的视频会中断。

播放器按需从本站加载 [hls.js 1.7.5](https://github.com/video-dev/hls.js) 和 [assjs 0.1.11](https://github.com/weizhenye/ASS)。两个库的许可证分别保留在 [hls.min.js](server/hls.min.js) 和 [ass.min.js](server/ass.min.js) 文件开头。

## 下载与存储

假设 NAS 上的剧集目录为 `/srv/video/tv`，电影目录为 `/srv/video/movies`，Jellyfin 将 `/srv/video` 挂载为 `/library`。按下表配置即可让两个容器看到同一批文件。

| 在哪里设置 | 填写什么 |
| --- | --- |
| Compose 项目变量 `FANYU_MEDIA_PATH` | `/srv/video` |
| 番屿「剧集子目录」和「电影子目录」 | `tv` 和 `movies`，分别写入 `/media/tv` 与 `/media/movies` |
| 番屿「Jellyfin 内的剧集路径」 | `/library/tv`，用于通知 Jellyfin 刷新入库 |

两个子目录必须不同，使用一级目录名。可以用中文名，不能使用软链接。若两端均映射到 `/media`，默认 `/media/tv` 即可。请确认 Jellyfin 有读取权限，番屿有写入权限。入库通知还取决于 Jellyfin 账号的权限和媒体库路径。

配置 Jellyfin 和夸克后，在「下载与存储」开启「允许按需下载」并保存。进入作品详情，先预览片源和字幕组，再点单集或「一键补齐」。下载任务展示进度、速度和入库状态，最多同时传输两集。遇到缺源可添加备用片源。已提交的等源或追更任务可能在以后自动补齐，可在任务页面暂停。自解压包交给 7z 处理，不运行包内程序。只处理你有权保存的内容。

## 完整元数据与中文标签

首次启动加载 [精简索引](catalog/facts.json)，无需外部账号。封面由浏览器按需从 TMDB 或 AniList 加载。需要更多资料时，在[后台任务](assets/screenshots/tasks.jpg)选择以下操作。

- **作品资料与 AI 标签**　点「立即更新」或开启每日自动刷新。首次获取平台快照和 [BGE 中文模型](https://huggingface.co/Xenova/bge-small-zh-v1.5/blob/main/onnx/model_quantized.onnx)，模型依次尝试 ModelScope、Hugging Face 和 HF Mirror，只有通过固定 SHA-256 校验的文件才会用于本机处理简介、角色和短评，再建立图片缓存。请预留数 GB 磁盘空间和数小时运行时间。未提供 TMDB 密钥时会跳过需要密钥的请求。服务端可用性和条目匹配情况会影响资料覆盖率。
- **网盘巡检与系列发现**　开启低频巡检后只读分享目录，首轮每次间隔至少 5 秒。遇到验证或限流会暂停。完成元数据更新后可点「识别系列」，也可让巡检定期识别其他季度。只想补全片源时保持「允许按需下载」关闭。
- **为你推荐**　点击「生成推荐」或开启每 6 小时自动生成，刷新首页查看「推荐」。有 Jellyfin 观看数据时优先结合观看记录，暂无记录时也可生成片单。

## OVA、特别篇与剧场版

1. 在「系统设置 → 后台任务」完成一次「作品资料与 AI 标签」更新。建议配置 TMDB，用于核对特别篇的季集编号。
2. 绑定夸克后开启「网盘巡检与系列发现」。已有巡检数据的用户可以直接点「识别系列」，无需重扫已有分享。持续巡检时，番屿也会定期重新识别。
3. 打开正片详情，在「系列作品」中选中带有年份和片名的 OVA、特别篇或剧场版。点「预览片源」核对版本。开启按需下载后，可单独下载所选作品。入库后，Jellyfin 分别记录正片、特别篇和电影的观看进度。

番屿结合 AniList 的关联作品、跨平台编号、目录和文件名匹配。每部作品可对应多个清晰度或字幕组版本。下载时再次核对文件所在目录、文件名和大小，避免选错同目录的另一部电影。番屿优先选择带有中文字幕标记的版本，实际字幕以文件为准。

这一功能只自动确认能对应到单个视频的作品。特别篇使用 TMDB 的实际编号，例如 `Season 00/S00E03`，电影进入电影目录。只有正片条目、缺少独立 Bangumi 编号的 OVA 可通过 AniList 编号识别。编号有歧义、仅提供压缩包或无法区分版本时，番屿不会据此开放单片下载。混放目录的外挂字幕不会按正片集号自动搭配。

## 升级与备份

请先等现有任务结束，停止容器并备份整个数据目录，媒体目录另行备份。管理密码只保存带盐摘要。用于连接第三方服务的密码、Cookie 和密钥以明文存放在 `/data/private` 下，请限制目录和备份的访问权限。不要将数据目录共享为静态网站。

- 本地仓库部署可在项目目录执行 `git pull --ff-only` 和 `docker compose up -d --build`。NAS 面板使用远程模板时，在原项目重新构建、启动，保留相同的持久化目录。
- 从旧版 Compose 迁移时，确认原 `runtime` 目录映射到新版 `/data`，避免两个服务同时写入。旧版默认只绑定本机，新模板默认开放宿主机端口，请先检查网络范围。首次进入新版需创建管理密码，原有环境变量中的账号请在网页重新配置。旧的基础版连接码不用于网页登录。
- 需要保留基础版启动方式、外部 quark-auto-save 容器或独立双向 TLS 网关时，请参阅 [Python 基础版](NATIVE.md)。原版 CLI 数据保持独立。

## 常见问题

| 现象 | 检查方法 |
| --- | --- |
| NAS 面板提示不支持 `build` 或无法读取远程 Git | 下载源码，在项目目录使用本地 Compose 命令。检查 NAS 到各构建源的连接 |
| 访问域名返回 403 | 核对 `FANYU_HOSTS`、代理的 Host 和 Origin，修改项目环境后重建容器 |
| 可以看作品但没有下载按钮 | 检查 Jellyfin、夸克登录、媒体卷写权限和「允许按需下载」。身份或季号有歧义的条目会限制下载 |
| 后台更新失败 | 查看页面所示失败阶段，检查网络和目录剩余空间。模型无法下载时可按 [文件名和校验值](server/prepare_model.py) 将两个文件放入 `runtime/data/anime-meta/bge/` 后重试 |
| 只看到 2,399 个条目 | 这是内置快照。在「后台任务」中同步金山文档，完成后到「同步记录」查看新增作品和待核对条目 |

## 数据来源

数据处理代码使用 [Bangumi Archive](https://github.com/bangumi/Archive)、[AniList 周快照](https://github.com/eiryui/AniList-DB-Dump)、[MAL 数据](https://github.com/personalaccount5-oss/mal-anime-data)、[bangumi-data](https://github.com/bangumi-data/bangumi-data)、[bangumi-mal](https://github.com/LinkPass888/bangumi-mal)、[anime-lists](https://github.com/Fribb/anime-lists) 和 [TMDB](https://www.themoviedb.org/)。各平台的可用性、更新周期和覆盖范围可能不同。第三方作品资料、模型和图片各自适用原提供方的使用条款。

Docker 镜像使用 [quark_auto_save 客户端源码](https://github.com/Cp0204/quark_auto_save/blob/62798d127263f6aeb12e4aadc8a394f7e190f6ca/quark_auto_save.py)，构建时固定版本并验证 SHA-256。镜像中保留该客户端的 Python 源码。
