<p align="center"><img src="server/mark.svg" width="84" alt="番屿"></p>
<h1 align="center">番屿 · Fanyu</h1>
<p align="center">把想看的番、看过的番和还缺的几集放到一个页面里。</p>
<p align="center"><a href="SETUP.md">部署指南</a> · <a href="README.en.md">English</a> · <a href="CLI.zh-CN.md">原版命令行</a> · <a href="LICENSE">AGPL-3.0</a></p>

番屿是一套可以在电脑或 NAS 上运行的动漫图书馆。它从 `anime-taste` 推荐工具演进而来。可以先用内置片单浏览作品，再按需接入 Jellyfin、中文语义模型和自己的片源。

## 先打开看看

使用 Python 3.11 或 3.12，在终端运行以下命令。基础网页只用 Python 标准库。

```bash
git clone https://github.com/Fanxiaoyao66/fanyu.git
cd fanyu
python server/fanyu.py
```

打开 [http://127.0.0.1:8789](http://127.0.0.1:8789)。也可以在项目根目录运行 `docker compose up -d`。首次启动会生成 `runtime/private/access.key`，在「我的片库」输入其中的连接码即可同步收藏、最近浏览和手动已看。未连接时，收藏和浏览保存在当前浏览器。

## 可以做什么

| 你想做的事 | 番屿的做法 |
| --- | --- |
| 找一部适合今晚看的番 | 搜索中文名、原名或标签，可组合年份区间、内容标记、观看状态、评分和多个 AI 标签 |
| 看评分靠不靠谱 | 对照 AniList、MyAnimeList、Bangumi、TMDB 的评分、人数、日期和统计范围，区分全剧分与分季分 |
| 了解标签的依据 | 查看剧情、角色、短评和平台标签的证据数量。完整更新在自己的机器上运行中文 BGE |
| 找到同系列的其他季度 | 按作品和季度展示关联条目，区分已收录、缺集、片源暂缺与待核对 |
| 接着上次看 | 接入 Jellyfin 后按集显示入库和观看进度，手动已看保存在番屿 |
| 补齐缺集 | 启用夸克后可预览片源、选择字幕组、按集排队、补齐缺集，并查看传输速度和进度 |
| 根据口味找新番 | 命令行结合观看记录、明确反馈和作品相似度推荐，支持相似作品和未看库存查询 |

### 内置索引

随仓库附带的[精简索引](catalog/facts.json)对应[原公开片单](catalog/catalog_enriched.json)，包含 **2,399 个作品及分季条目、167 种标签**。其中 2,386 个条目有四站编号，2,375 个有四站评分和人数。它是一次快照，不代表片源仍然可用。

初始封面由浏览器按需从 TMDB 或 AniList 加载。简介、角色资料、评论原文、模型权重和个人观看记录不随仓库发布。[完整更新](SETUP.md#完整元数据与中文标签)会建立本地元数据和图片缓存。默认关闭网盘巡检、转存和下载。请仅接入有权使用的资源。

### 试试推荐

```bash
python server/anime_reco.py preview 6
python server/anime_reco.py similar 葬送的芙莉莲 3
python server/anime_reco.py info bgm:400602
```

没有观看记录时，预览按作品质量、标签和多样性挑选。网页的「推荐排序」以编辑精选、评分、可信度和年份为主。个性化推荐使用上面的命令行入口。

## 目录

| 位置 | 内容 |
| --- | --- |
| [server](server) | Web 前端、HTTP 服务、个人片库、Jellyfin、推荐和分集队列 |
| [server/metadata](server/metadata) | 作品匹配、评分汇总、BGE 与标签规则 |
| [server/quark](server/quark) | 可选的 quark-auto-save 接口 |
| [server/remote](server/remote) | 可选的双向 TLS 网关和登录页 |
| [src](src) · [skills](skills) | 保留的 anime-taste 命令行和 Agent 技能 |
| [tests](tests) | 运行 `python -m unittest discover -s tests -v` 进行离线测试 |

原版用户可继续使用 [中文 CLI 手册](CLI.zh-CN.md) 或 [English CLI guide](CLI.md)。原有配置文件保持独立。请勿把 `runtime/`、账号信息、Cookie、证书或个人片单提交到仓库。

## 数据与许可

源码沿用 [GNU AGPL v3](LICENSE)。作品及图片权益归原权利人所有。数据来源及运行要求见[部署指南](SETUP.md)。This product uses the TMDB API but is not endorsed or certified by TMDB.
