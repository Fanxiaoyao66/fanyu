[番屿主页](README.md) · 本页保留原版 anime-taste 命令行和 Agent 技能用法。[新版网页部署](SETUP.md)

<p align="center">
  <img src="assets/logo.svg" alt="anime-taste — 根据口味自动推荐动漫的 AI 推荐器" width="600">
</p>

<p align="center">
  <a href="CLI.md">English</a> · <strong>中文</strong>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-7C3AED.svg"></a>
  <img alt="Python 3.8+" src="https://img.shields.io/badge/python-3.8%2B-3776AB?logo=python&logoColor=white">
  <img alt="目录 2435 部动漫" src="https://img.shields.io/badge/%E7%9B%AE%E5%BD%95-2%2C435%20%E9%83%A8%E5%8A%A8%E6%BC%AB-EC4899">
  <a href="https://github.com/Fanxiaoyao66/quark-tracker"><img alt="姊妹项目 quark-tracker" src="https://img.shields.io/badge/%E5%A7%8A%E5%A6%B9%E9%A1%B9%E7%9B%AE-quark--tracker-A78BFA"></a>
</p>

<p align="center">
  <sub>
  <b>关键词</b>：动漫推荐 · 追番推荐 · AI 推荐动漫 · 口味画像 · 智能追番 · 番剧推荐 · anime recommender ·
  Jellyfin · AniList · TMDB · Bangumi · Infuse · 夸克网盘 · 私有部署 · AI Agent · LLM · Claude / OpenClaw 技能
  </sub>
</p>

# anime-taste（动漫口味推荐）

**从你真正看过的番里学出你的口味，再让 AI 自动推荐你会喜欢的动漫。**

anime-taste 读取你的观看历史（比如 Jellyfin），给每部番补上
[AniList](https://anilist.co) 的细粒度标签，让 AI 给你建一个**专属口味画像**；然后用这个画像
给一份动漫目录打分，把你**还没看过**、且大概率合你胃口的番挑出来——可以定时推、随时点播、或在你
刚追完一部时自动推相似的。它只负责"推荐"这半边；下载交给姊妹项目
[**quark-tracker**](https://github.com/Fanxiaoyao66/quark-tracker)。

```
目录 (.docx/.csv/.json)  ──►  TMDB 匹配  ──►  AniList 细标签  ──┐
观看历史 (Jellyfin/文件)  ─────────────────────────────────────┤
口味画像 (AI 根据你的历史生成) ────────────────────────────────┤
                                                               ▼
                                       打分排序 → 去重 → 排除已看 → 给出推荐
                                       → 微信 / Telegram / Bark / webhook / 终端
```

> **🎁 开箱即用。** 本仓库自带一份现成目录：**2435 部动漫**（中文名 + 夸克网盘分享链），且已
> 匹配 TMDB、打好 AniList 类型/标签/评分——所以 clone 下来直接 `python3 src/recommend.py`
> 就能出真实推荐，不用自己建目录。见 [内置目录](#内置目录)。


## 2026 年 10 月更新

目录更新为 **2435 条**，相比上次公开快照净增 **91 条**，包含九月、十月增量和分享链接修订。
保留元数据来源、检查日期与可信度；只有类型兜底的条目不宣称已核实细标签。链接检查只代表
当时可读取，不保证今后始终有效。

修复 Jellyfin 并发登录竞态：每个进程使用独立 DeviceId，进程内请求复用同一身份，避免周推、
看完检测和拉取历史互相吊销 token。轮询也可错峰为 `5,35 * * * *`。

交给 quark-tracker 下载时，用户指定第 N 季就显式传 `--season N`。本次不包含个人观看记录、
口味画像或通知账号。测试：`python3 -m unittest discover -s tests -v`。


## 它能做什么

- **建的是「你的」口味模型，不是某个类型的平均值。** AI 跑 `taste-data`，看你**看完**的番和
  **弃掉**的番里 AniList 标签的分布，再问你几个校准问题，写出一份 `taste_profile.json`——
  带权重的标签簇、硬性雷点、质量门槛、老番降权。最后由你拍板确认。
- **只推你没看过的。** 库里已有的（加黑名单）自动排除；可跳过续作，免得给你推一部你压根没开坑的
  「第三季」。
- **随时点播、按类型、任意语言。** "推荐几部治愈番" / "recommend some mecha anime" → 自动把
  类型词映射到 AniList 标签，按你的口味排序。
- **按片名查找**（中文名或日文原名，模糊匹配）。
- **每周自动推**——跨口味簇的均衡搭配，挂 cron 即可。
- **看完触发**——当你追完一部**确实已完结**的番（对 TMDB 校验），自动推相似的。
- **回编号下载**——推送带编号，回复你想要的编号，把对应链接交给下载器；说「别推 3」就永久拉黑。
- **推送可插拔**——打印到终端、调用任意发送脚本（带拼好的海报长图）、或 POST 到 webhook
  （Server酱 / Bark / …）。
- **打包成 AI 技能**——`skills/anime-taste/SKILL.md` 把整套玩法写给 AI Agent
  （Claude Code、OpenClaw、Cursor…）照着驱动。

## 内置目录

`catalog/catalog.json` 是一份 **2435 部动漫**的目录，每部一个中文名 + 一个**夸克网盘分享链**；
`catalog/catalog_enriched.json` 是同一份列表、已匹配 TMDB 并打好 AniList 类型/标签/评分。
`config.json` 的默认路径就指向它，所以你可以直接出推荐：

```bash
python3 src/recommend.py        # 对全部 2435 部按示例口味画像排序，零配置
```

**出处与致谢。** 这份「名字→链接」原始列表解析自一份社区共享的 WPS/金山文档（kdocs）收藏文档：
**<https://www.kdocs.cn/l/cnOBXUamMBJJ>**（由其原作者整理维护——收集整理的功劳全归他/她，本项目
只是解析了那张表）。其中的夸克链接指向第三方网盘分享，可用性不由本项目控制。如果你是该文档的维护者、
希望重新署名或下架，请提 issue。想换成**你自己的**收藏：丢一份 `name + link` 的 `.docx`/`.csv`/
`.json` 进来、重跑管线即可（会重新生成 `catalog/`）。

## 每部番是怎么打上标签的

目录通过以下三种方法补充元数据；每条记录
的来源都写在 `al_source` 字段里：

1. **TMDB 匹配**（约 1400 部，基础轮）——每个中文名在 TMDB（zh-CN）搜索，拿到规范元数据、评分、
   年份、海报，以及最关键的**日文原名**——这是下一步要用的钥匙。
2. **AniList 按原名查**（+681）——用日文原名查 AniList，那里有全世界最细的动漫标签（异世界、治愈系、
   主角开挂、时间操控…）。一轮 + 一轮清洗原名重查（`anilist_refill`）补上了大部分长尾。AniList 用
   **中文名**搜基本搜不到——这正是要先经 TMDB 拿原名这一跳的原因。
3. **LLM + 网页查证**（+192）——剩下最难啃的（2025–26 年还没进 AniList 的新番、续作/别名混乱、
   原名是中文的国创）由 AI 阅读 MAL / AniList / Bangumi / 维基 / 萌娘百科来归类，产出同样的
   `al_genres` / `al_tags` / `al_score`（`al_source: llm_web_*`）。

当前快照：**2435 条，2432 条有海报，2418 条有细标签，2426 条有类型标签**。部分新增条目仅有 TMDB 类型兜底，保留 `al_confident: false`，不补造细标签和评分。上面的分批数字描述最初富化过程，不是当前快照统计；重跑管线可复现第 1–2 步，含糊匹配仍需复核。

## 为什么要它

通用推荐只会塞给你「最热的」或「这个类型平均水平的」那部。它不知道：你能为了一段好的男女主感情线
忍受「致郁」剧情、却受不了降智的爽番；福利/ecchi 对你是加分、血腥猎奇却是一票否决；作画拉胯的番你
会看得慢。这些细节藏在你的观看史 + 一段简短对话里。anime-taste 把它固化成一份**显式、可改的权重
模型**——而且因为是 **AI 来建、来调**，你得到的推荐能用你自己的话讲清「为什么推这部」，你也能用
大白话纠正它（「别再给我推致郁番」）。

## 前置条件（需要准备什么）

这条管线把三样东西拼到一起，缺一不可：

1. **一份观看历史**——要么是工具能访问的 **Jellyfin** 服务器（通过 API 拉看过/在看状态），要么
   一份手写的 `watched.json`（见 `examples/watched.sample.json`；每部番最少要 `name` +
   `played`/`pct`）。Infuse/Plex 用户可以导出成这个简单的 `watched.json`。
2. **一份要从中推荐的动漫目录**——*可选：仓库已自带一份 2435 部的目录（见 [内置目录](#内置目录)）*。
   想用自己的：一组 `名字 + 链接`，`链接`是你下载器能用的任意东西（夸克/网盘分享链、磁力、id…），
   形式可以是从在线表格导出的 Word 表（`.docx`）、`.csv`（`name,link`）或 `.json`。anime-taste
   把链接当成不透明字符串原样带过去。
3. **一个免费的 [TMDB API Key](https://www.themoviedb.org/settings/api)**——用来把每个名字
   解析成规范元数据和它的**日文原名**，这是查 AniList 标签的钥匙。（AniList 本身不需要 key。）

想要「AI 帮你建口味」的完整体验，还需要一个**能执行 shell 的 AI Agent**（Claude Code /
OpenClaw / Cursor…）。你也可以全手动跑脚本、自己写 `taste_profile.json`，但 Agent 才是精髓。

## 运行环境

- **Python 3.8+**——核心只用标准库。`Pillow` 可选，仅用于推送里那张拼接的海报长图
  （`pip install Pillow`）。
- **无数据库、无常驻服务。** 全是磁盘上的 JSON 文件；脚本都是一次性执行，适合挂 cron。
- **网络**：TMDB 富化这一步需要能访问 `api.themoviedb.org`——中国大陆家庭宽带通常被墙，所以**这
  一步要在服务器/NAS/VPS 上跑**。`graphql.anilist.co` 大多数网络可直连。
- **系统**：Linux / macOS / Windows。已在 Python 3.12 上测试。

## 安装

```bash
git clone https://github.com/Fanxiaoyao66/fanyu.git
cd fanyu
python3 src/recommend.py                  # 直接在内置的 2435 部目录上出推荐
```

要变成你自己的：`cp config.example.json config.json`，填好 TMDB key / 口味来源 / 推送方式，
可选 `pip install Pillow`（海报长图），然后要么让 AI Agent 接管（推荐——见 skill），要么自己跑：

```bash
# 1) （仅当用你自己的目录时）摄取目录 -> catalog/（路径在 paths.catalog_source）
python3 src/parse_catalog.py

# 2) 富化（enrich_tmdb 要在能访问 TMDB 的机器上跑，比如你的 NAS）
python3 src/enrich_tmdb.py
python3 src/enrich_anilist.py

# 3) 拉观看历史（自己写了 watched.json 就跳过）
python3 src/jf_pull.py

# 4) 建口味画像  ← AI 的活；见 skills/anime-taste/SKILL.md
python3 src/anime_taste.py taste-data        # 你看过的番的「标签指纹」
#   ...Agent 分析 + 问你几个问题 + 写出 taste_profile.json...
cp taste_profile.example.json taste_profile.json   # （或让 Agent 来写）

# 5) 推荐
python3 src/recommend.py --top 15            # 按簇查看排序
python3 src/anime_taste.py recommend 6       # 推送
python3 src/anime_taste.py recommend 治愈    # 按类型即时推
python3 src/anime_taste.py find "芙莉莲"     # 在目录里找某部
```

### 一句话让 AI 部署

让一个有 shell/SSH 权限的 Agent 来装。把这段贴给它：

```text
帮我部署 "anime-taste" (https://github.com/Fanxiaoyao66/fanyu)：
1. git clone，cp config.example.json config.json。
2. 问我：Jellyfin 地址+账号（或我会提供 watched.json）、TMDB API key、动漫目录文件在哪、想怎么
   接收推荐。
3. 跑 parse_catalog + enrich_tmdb（在能访问 TMDB 的机器上）+ enrich_anilist + jf_pull。
4. 跑 `anime_taste.py taste-data`，分析我的标签，问我 4-5 个校准问题，然后写出 taste_profile.json，
   并把每个簇的 Top 推荐给我看、让我确认。
5. 我确认后，挂一个每周 cron，并告诉我怎么随时点播推荐。
```

完整的 Agent 操作手册在 `skills/anime-taste/SKILL.md`。

## 打分怎么算的（简版）

每部富化后的番，分数 = Σ(口味簇里命中的标签权重) + 全局偏好 + 雷点负权 + 类型权重 + 质量加分
（来自 AniList/TMDB 评分）+ 老番降权。贡献最大的那个簇成为这部番的归类（用于每周搭配、消息里的
emoji/标签）。规则刻意做得**简单、显式、完全由你的 `taste_profile.json` 驱动**——没有黑箱模型，
每个数字 AI（和你）都能读、能调。

## 隐私

你的目录、观看历史、口味模型、各种凭据**都不出本机**，且默认被 git 忽略（`config.json`、
`taste_profile.json`、`data/`、任何 `*.docx`）。只有发往 TMDB/AniList 的查询会出网，且只带动漫
名字——不含任何关于你的信息。

## 姊妹项目

- [**quark-tracker**](https://github.com/Fanxiaoyao66/quark-tracker)——丢给它一个夸克分享链，
  它就把剧集下载下来、用 TMDB 改名入媒体库。anime-taste 决定**看什么**，quark-tracker 负责**下下来**。

## 许可证

[AGPL-3.0](LICENSE)。如果你把修改版作为网络服务运行，必须公开你的改动。
