<p align="center"><img src="server/mark.svg" width="76" alt="番屿"></p>
<h1 align="center">番屿 · Fanyu</h1>
<p align="center">一座自托管的动漫图书馆。挑一部想看的番，看看上次停在哪集，把缺的几集补齐。</p>
<p align="center"><a href="#docker-部署">Docker 部署</a> · <a href="#功能预览">功能预览</a> · <a href="SETUP.md">配置指南</a> · <a href="README.en.md">English</a> · <a href="CLI.zh-CN.md">原版 CLI</a></p>

番屿内置 **2,399 部动漫**（不同季度单独计数），收录 **2,404 个夸克网盘分享链接**。连接 Jellyfin 和夸克并[开启按需下载](SETUP.md#下载与存储)后，就能从作品详情页**直接下载到 NAS**，也可以单选某一集或一键补齐缺集。

**Docker 版支持每周自动更新动漫库。** 番屿从社区维护的[金山文档动漫收藏表](https://www.kdocs.cn/l/cnOBXUamMBJJ)同步新番和备用片源，在「同步记录」里可以[按周查看新增动漫](#每周新增了哪些动漫)。感谢原作者持续整理。实际可下载的集数以分享页为准。

[![番屿首页，精选推荐、搜索、类型和番剧海报墙](assets/screenshots/home.jpg)](assets/screenshots/home.jpg)

## Docker 部署

在 NAS 的容器管理器中新建 Compose 项目，导入 [compose.nas.yaml](https://raw.githubusercontent.com/Fanxiaoyao66/fanyu/main/compose.nas.yaml)，确认数据和媒体目录后启动。需要支持从 Git 构建镜像。已有 Docker Compose 的用户也可以直接运行以下命令。

```bash
git clone https://github.com/Fanxiaoyao66/fanyu.git
cd fanyu
docker compose up -d --build
docker compose logs fanyu
```

1. 打开 `http://NAS的局域网IP:8789`，本机可用 [localhost:8789](http://localhost:8789)。
2. 从容器日志复制一次性设置码，创建至少 12 个字符的管理密码。一个实例供一个家庭共享，登录后收藏、浏览记录与手动已看可跨设备同步。
3. 点右上角齿轮，在网页里配置 **Jellyfin、夸克和 TMDB**。也可以先跳过账号配置，直接浏览片库。
4. 需要每周更新时，打开 **系统设置 → 后台任务 → 金山文档 · 动漫库**，开启「每周自动同步」并保存。首次开启后同步一次，此后每周一 03:30（UTC+8）更新。默认关闭，也可以单独点「立即同步」。

首次部署会联网构建镜像。默认用 `./runtime` 持久化配置和索引，`./media` 存放媒体。启用下载前请先[核对 Jellyfin 的目录映射](SETUP.md#下载与存储)。默认关闭网盘巡检和媒体下载。远程访问请使用 HTTPS。

## 功能预览

以下是实际网页截图。首页和详情用更新过资料的片库展示，入库和观看进度为演示数据。点击图片可查看原图。

### 每周新增了哪些动漫

从首页或「我的片库」打开 **同步记录**，选择周次，在「新增动漫」里点击海报就能查看详情。同一周多次同步会合并去重，也能点开单次记录，查看片源更新、失效链接、待核对条目和失败原因。

同步只更新片单和片源，不会自动下载视频。记录随数据目录长期保留，可[查看同步规则与回滚方法](SETUP.md#金山文档每周同步)。

[![同步记录中按周查看新增动漫和片源更新](assets/screenshots/updates.png)](assets/screenshots/updates.png)

### 从片库直接播放

连接 Jellyfin 后，打开「我的片库」就能在独立页面浏览已入库的剧集和电影。可以按名称搜索、按最近观看或评分排序，也能在海报和列表间切换。首页每天精选最多 10 部作品，参考收藏、最近浏览、观看记录和标签，点击「换一换」可立即刷新。

点击封面进入独立播放页。桌面端可以收起选集栏，手机端在视频下方选集。支持续播、字幕和音轨切换、倍速、热点节流以及使用 Jellyfin 打开。换集后按一次返回，就能回到先前的列表位置。详见[播放和进度同步](SETUP.md#片库与播放)。

### 一眼看出还差哪几集

《葬送的芙莉莲》第一季共 28 集，已入库 26 集。第 6 集看到 42%，第 7、12 集缺失。点击单集可以排队，也可以预览片源、选择字幕组，再一次补齐缺集。切换上方的季度卡片就能查看下一季。

**查看版本** 会列出单集或电影的可选文件。默认画质优先，能识别裁边 4K、杜比视界、HDR、原盘和 Remux 等标记。也可以指定文件下载，并自动匹配同一发行目录中的外挂字幕。罗马音片名会和官方别名、电影标题及季号一起核对。

管理员可以在「下载与存储」开启[媒体回收站](SETUP.md#媒体回收站)，默认关闭。剧集详情页的「管理分集」在分集列表标题旁，电影可单独移入回收站。重新下载电影时，保留下来的海报、简介、字幕和回收站文件不会挡住下载。番屿会在写入前再次检查，避免覆盖已有视频。

<p align="center"><a href="assets/screenshots/detail.jpg"><img src="assets/screenshots/detail.jpg" width="720" alt="葬送的芙莉莲详情，系列分季、Jellyfin 分集进度和补集入口"></a></p>

### 从正片找到 OVA 和剧场版

开启[网盘巡检与系列发现](SETUP.md#ova特别篇与剧场版)后，番屿会从同一分享中识别相关作品。比如打开《紫罗兰永恒花园》，在「系列作品」里可以分别查看 OVA、2019 年外传和 2020 年剧场版。点击对应卡片可预览片源、单独下载。「补齐系列」只处理正片季度，不会顺带下载这些作品。

打开 **系列发现** 可以查看已读、部分可读和重试进度。单个链接出错会先跳过，其他链接继续巡检。番屿会核对合集里的正片、片头片尾和已收录作品。剩下的疑点可以按片名、类型和原因筛选，点击片名即可查看原作。

在作品详情的 **待核对** 标签页里，可以看到同系列还没确认的 OVA、特别篇、电影和季度。番屿用本地 BGE 对比片名和别名，结合系列关系、年份和集数，显示建议片名与依据。打开「系列发现 → 待核对」还能按原作浏览，或筛选较强线索。候选片名只供核对，不会触发下载。

点击 **核对文件**，对照网盘目录、文件名和大小，选择候选作品或手填片名。勾选对应文件、检查集号后点击 **确认收录**，即可在新作品页按需下载。后续巡检保留你的选择。需要改选时，到「系列发现 → 已确认」撤销原记录，已经下载的视频会保留。[查看操作说明](SETUP.md#手动核对和收录)

### 按年份、题材和口味找番

可以只选一个内容标记，也可以叠加年份区间、作品形式、评分、观看状态和多个 AI 标签。比如先选 2015 至 2025 年，再从「成长与选择」里挑「逆境成长」。

[![展开年份区间、成长与选择标签的筛选页](assets/screenshots/filters.jpg)](assets/screenshots/filters.jpg)

### 看懂评分和标签

以《孤独摇滚！》为例，四站评分列出人数、日期和统计范围，全剧分单独标注。点开 AI 标签，可以追溯「乐队演奏」「作画好评」分别有几条剧情或短评支持。

| 四站评分与作品资料 | 本地 BGE 标签与依据 |
| --- | --- |
| [![孤独摇滚的 AniList、MyAnimeList、Bangumi 和 TMDB 评分](assets/screenshots/ratings.jpg)](assets/screenshots/ratings.jpg) | [![孤独摇滚的 AI 标签和证据数量](assets/screenshots/aitags.jpg)](assets/screenshots/aitags.jpg) |

### 在网页里接入自己的服务

Jellyfin 同步媒体库和观看进度。夸克支持扫码绑定、续登和 Cookie 配置。TMDB 提供作品资料和中文集标题，查不到标题时保留季集编号。设置页可以分别开启资料更新、只读巡检和个性化推荐。

| 服务连接 | 后台任务 |
| --- | --- |
| [![Jellyfin 连接测试、夸克扫码和 TMDB 设置](assets/screenshots/connections.jpg)](assets/screenshots/connections.jpg) | [![作品资料、AI 标签、系列巡检及个性化推荐](assets/screenshots/tasks.jpg)](assets/screenshots/tasks.jpg) |

## 数据与兼容性

- [内置快照](catalog/facts.json)覆盖 167 种标签。封面按需加载，片源可用性随时间变化。开启[完整更新](SETUP.md#完整元数据与中文标签)后，在本机获取并处理简介、角色资料、公开短评和图片。
- 番屿从 `anime-taste` 演进而来。可继续使用 [Python 基础版](NATIVE.md)、[原版中文 CLI](CLI.zh-CN.md) 和 [English CLI](CLI.md)。已有安装请先阅读[升级说明](SETUP.md#升级与备份)。
- 仅接入有权使用的资源。请勿公开配置目录、账号、Cookie、证书或个人片单。源码使用 [GNU AGPL v3](LICENSE)，第三方资料与图片权利归各自权利人所有。[数据来源](SETUP.md#数据来源)

This product uses the TMDB API but is not endorsed or certified by TMDB.
