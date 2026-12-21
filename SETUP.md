# 部署番屿

[项目主页](README.md) · [原版 CLI](CLI.zh-CN.md)

## 基础服务

在项目根目录使用 Python 3.11 或 3.12。Windows 可用 `py -3.12`，Linux 可用 `python3`。首次启动只需要标准库。

```bash
python3 server/fanyu.py --init
python3 server/fanyu.py
```

访问 [本机页面](http://127.0.0.1:8789)。单个实例共享一个个人片库。打开「我的片库」，输入 `runtime/private/access.key` 的内容。连接码仅在第一次初始化时生成，重启后沿用原值。请单独备份整个 `runtime/`，尤其是 `private/`。旧版 CLI 的配置和观看历史不会自动导入。

```bash
# Docker Compose 也可以单独运行基础服务。在两种启动方式中选择一种。
docker compose up -d
docker compose exec fanyu cat /app/runtime/private/access.key
```

Compose 默认只映射本机端口。它将 `server/`、`catalog/` 只读挂载，`runtime/` 可写。使用 Python 命令时请将变量注入进程环境。Compose 会从仓库根目录的 `.env` 读取 [compose.yaml](compose.yaml) 已列出的变量。请避免把密钥放进命令历史、截图或公开仓库。

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `FANYU_HOME` | 仓库下的 `runtime` | 各命令共用同一绝对路径，服务账号需要读写权限 |
| `FANYU_BIND` / `FANYU_PORT` | `127.0.0.1` / `8789` | HTTP 监听地址和端口 |
| `FANYU_HOSTS` | 自动允许 localhost、回环及具体绑定地址 | 额外的 Host 名称或 IP，以逗号分隔，不带协议和端口 |
| `FANYU_NETWORKS` | `127.0.0.0/8` | 允许的来源 IPv4 网段，用逗号分隔 |
| `FANYU_CATALOG` | `catalog/catalog_enriched.json` | 仅在首次初始化时读入，支持 `name`、`link` 或 `quark` 和原版元数据字段 |

例如，使用 Python 在可信内网开放时，将 `FANYU_BIND` 设为 NAS 的具体内网地址，将 `FANYU_NETWORKS` 设为回环和实际家庭网段。在 Compose 中还需将端口映射改为对应内网地址，并在 `FANYU_HOSTS` 里加入浏览器访问的主机名或 IP。基础 HTTP 端口允许访问作品页，个人接口另需连接码。请勿将该端口直接转发到公网。

首次初始化会复制原有的公开片单到 `runtime/data/anime_catalog_enriched.json`。精简模式只收录能在 `catalog/facts.json` 中按片名匹配的条目，封面由浏览器向 TMDB 或 AniList 请求。纯自定义片单如果没有匹配项，初始化会在生成网页前停止，此时本地片单已经写入，可以按下文运行完整更新，再启动服务。

## Jellyfin 和推荐

按实际部署设置 `JELLYFIN_URL`、`JELLYFIN_USER`、`JELLYFIN_PASSWORD`。URL 要能从番屿进程访问。推荐单独使用只读媒体账号。

- `JELLYFIN_TV` 默认为 `动漫`。`JELLYFIN_MOVIES` 默认为 `动漫电影,电影`，不存在的电影库会跳过。
- `JELLYFIN_TV_PATH` 是 Jellyfin 看到的动画目录，默认 `/media/动漫`，用于下载完成后的入库通知。
- `FANYU_PLAYBACK_DB` 可指向本地 Playback Reporting 数据库，只读访问。没有该插件时仍可使用已看记录。
- 新版 CLI 将反馈写入 `runtime/data/anime_reco_state.json`。可选画像 `runtime/data/anime_taste_profile.json` 支持 `explicit_preferences.visual_anchors` 片名列表。
- 未配置通知渠道时，推荐内容输出到控制台。自有推送脚本可使用 `FANYU_WEIXIN_SEND` 或 `FANYU_OPENCLAW_SEND`、`FANYU_QQ_ACCOUNT`、`FANYU_QQ_TARGET`。提供脚本前请核对 [deliver](server/anime_reco.py) 的参数。

```bash
python3 server/anime_reco.py preview 6
python3 server/anime_reco.py similar 葬送的芙莉莲 3
python3 server/anime_reco.py library 6
python3 server/anime_reco.py like 葬送的芙莉莲
```

## 完整元数据与中文标签

以下扩展使用 Linux。完整流程会请求外部数据源并在本地存放数据库、语义向量、短评缓存和封面，请预留磁盘空间。默认 Compose 镜像仅用于基础服务。建议在同一台主机用独立 Python 环境运行扩展，并指向相同的 `FANYU_HOME`。系统需有 `curl`。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python server/fanyu.py --init
```

1. 将自行取得的 **BGE-small-zh-v1.5** 量化 ONNX 模型和配套分词器放入 `runtime/data/anime-meta/bge/`，文件名分别为 `model_quantized.onnx`、`tokenizer.json`。模型需支持 `input_ids`、`attention_mask`、`token_type_ids` 三项输入并返回 `last_hidden_state`。模型未随仓库分发。
2. 在运行环境配置自己的 `TMDB_API_KEY`，用于刷新 TMDB 详情和集标题。缺少该变量会跳过 TMDB 元数据请求。仅获取集标题时也可使用 `TMDB_BEARER_TOKEN`。
3. 依次执行刷新和构建。首次获取平台快照需要较长时间。`--weekly` 强制检查周度数据，后续常规运行可省略。`--cached` 使用已有快照和缓存，首次初始化不适用。

```bash
python server/metadata/refresh.py --weekly && python server/shelf_build.py
```

可以用系统的任务计划每天执行 `python server/metadata/refresh.py && python server/shelf_build.py`，设置工作目录为仓库根目录，使用虚拟环境的 Python 和相同的环境变量。刷新记录位于 `runtime/data/anime-meta/last-run.json`。运行时保留 Python 的断言检查。元数据匹配结果有疑问时，可在同目录的 `fixes.json` 中用原始片名映射到 Bangumi 数字 ID，`null` 表示待核对。

## 可选的网盘巡检与下载

仅用于有权访问和保存的内容。基础服务不会自动巡检、转存或下载。以下命令适用于在 Linux 主机上运行的番屿，依赖已经配置好的 quark-auto-save 实例。

1. 将 [qsync_api.py](server/quark/qsync_api.py) 放入该容器挂载的配置目录，使容器内路径为 `/app/config/qsync_api.py`。已有同名脚本时先备份核对。夸克账号由容器管理。不要公开容器配置或命令响应。
2. `FANYU_QUARK_CONTAINER` 默认是 `quark-auto-save`。运行相关命令的账号需要调用 `docker exec`，请限制该账号的使用范围。基础 Compose 没有挂载 Docker 套接字。
3. 运行 `python server/shelf_crawl.py --seed` 只建本地队列。显式设置 `FANYU_SCAN=1` 后执行 `python server/shelf_crawl.py` 启动目录巡检。初扫间隔至少 5 秒，遇限流或验证会暂停。创建 `runtime/inventory/pause` 可临时暂停，移除该标记后恢复。巡检只读目录，不创建影视下载任务。
4. 完成完整元数据更新后，运行 `python server/shelf_series.py --publish`，识别其他分季并更新网页。可让系统任务计划定期执行。仅核对结果时使用 `--test`。
5. 如需网页下载，先接好 Jellyfin，安装 `aria2c`、`ffprobe`、`7z` 和 liblzma。用 `FANYU_TV_DIR`、`FANYU_MOVIE_DIR` 指定两个不同且已存在的可写目录。`FANYU_QUARK_CATEGORY` 默认匹配网盘任务路径中的 `/动漫/`。最后设置 `FANYU_DOWNLOADS=1` 并重启服务。
6. 从详情页先预览片源，再决定单集或补齐。确认后会转存到网盘并写入媒体目录。已启用的追更或等源自动补齐可继续运行。自解压包仅通过 7z 提取，程序不会执行包内文件。中文集标题不可用时保留季集编号。

## 可选的外网入口

这是为已有 TLS 网关准备的独立入口。需要网关能出示客户端证书、保留浏览器的 Host 和 Origin，并将 HTTPS 请求通过双向 TLS 转给番屿。普通反向代理直接指向基础端口不会启用这个登录页。

- 设置 `CREDENTIALS_DIRECTORY` 为仅服务账号可读写的目录。准备该目录中的服务端证书 `server.crt`、私钥 `server.key`、用于验证网关客户端证书的 `gateway.crt`。
- 运行 `python3 server/fanyu.py --set-password` 交互设置登录密码。登录名为 `fanyu`。密码摘要存放在该目录的 `login` 文件。
- 设置 `FANYU_REMOTE_HOST` 为浏览器地址的主机部分，非标准端口也要写入，例如 `anime.example.org:9443`。启动基础服务后，同一进程额外监听 `127.0.0.1:8790`，可用 `FANYU_REMOTE_PORT` 修改。仅将该入口交给配置好的网关。未设置外网主机时不会启动此入口。

## 数据来源

数据处理代码使用 [Bangumi Archive](https://github.com/bangumi/Archive)、[AniList 周快照](https://github.com/eiryui/AniList-DB-Dump)、[MAL 数据](https://github.com/personalaccount5-oss/mal-anime-data)、[bangumi-data](https://github.com/bangumi-data/bangumi-data)、[bangumi-mal](https://github.com/LinkPass888/bangumi-mal)、[anime-lists](https://github.com/Fribb/anime-lists) 和 [TMDB](https://www.themoviedb.org/)。各平台的可用性、更新周期和覆盖范围可能不同。第三方作品资料、模型和图片各自适用原提供方的使用条款。
