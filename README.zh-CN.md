<p align="center">
  <a href="README.md">English</a> · <strong>中文</strong>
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
2. **一份要从中推荐的动漫目录**——一组 `名字 + 链接`，`链接`是你下载器能用的任意东西（夸克/网盘
   分享链、磁力、id…）。可以是从在线表格导出的 Word 表（`.docx`）、`.csv`（`name,link`）或
   `.json`。anime-taste 把链接当成不透明字符串原样带过去。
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
git clone https://github.com/Fanxiaoyao66/anime-taste.git
cd anime-taste
cp config.example.json config.json        # 然后编辑：TMDB key、口味来源、推送方式
pip install Pillow                        # 可选（海报长图）
```

然后要么让 AI Agent 接管（推荐），要么自己跑：

```bash
# 1) 摄取目录（路径在 config.json 的 paths.catalog_source）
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
帮我部署 "anime-taste" (https://github.com/Fanxiaoyao66/anime-taste)：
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
