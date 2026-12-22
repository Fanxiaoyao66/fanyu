# 番屿 · Fanyu

[中文主页与功能预览](README.md) · [Docker 部署指南](SETUP.md) · [Python 基础版](NATIVE.md) · [原版命令行手册](CLI.zh-CN.md)

番屿内置 **2,399 部动漫**（不同季度单独计数），收录 **2,404 个夸克网盘分享链接**。连接 Jellyfin 和夸克并[开启按需下载](SETUP.md#下载与存储)后，可从作品详情页**直接下载到 NAS**，也可以按集下载或一键补齐缺集。

片单和分享链接来自社区整理的[金山文档动漫收藏表](https://www.kdocs.cn/l/cnOBXUamMBJJ)。实际可下载的集数以分享页为准。

[![番屿首页](assets/screenshots/home.jpg)](README.md)

在项目根目录运行 `docker compose up -d --build`，从容器日志获取一次性设置码，打开 [番屿](http://localhost:8789) 创建管理密码。也可以在支持 Git 构建的 NAS 面板导入 [compose.nas.yaml](compose.nas.yaml)。
