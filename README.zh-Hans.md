# HAIGS

**H**ome **A**ssistant **I**ndependent **G**it **S**ource

<p align="center">
  <img src="logo.png" alt="HAIGS 徽标" width="192">
</p>

> [🇬🇧 English](README.md) · [🇩🇪 Deutsch](README.de.md) · 🇨🇳 简体中文 · [🇷🇺 Русский](README.ru.md) · [🇪🇸 Español](README.es.md)

一个为 Home Assistant 自定义组件准备的商店——这些组件存放在 **GitLab**、
**Gitea** 或 **Forgejo**（[Codeberg](https://codeberg.org)）上，而不是
GitHub 上——添加、发现、保持更新，自托管或公开实例皆可。

Home Assistant Marketplace（自 2026.11 起——前身为 HACS）只认识 GitHub。
HAIGS 是一个*并行*运行的独立集成：它是 GitLab、Gitea 和
Forgejo/Codeberg 的补充。**AppDaemon** 应用和 **Python 脚本**也由
HAIGS 继续管理，而 Marketplace 并不管理这些。它不是分支（fork），
也不改动任何 Marketplace 代码。

## 功能

- **熟悉的商店面板**——与 HACS 商店相同的表格、分组、搜索、筛选和
  详情页，另有一个显示平台与主机的*来源*列。
- **实例数量不限**——GitLab、Gitea 和 Forgejo 任意混搭，每个实例有
  自己的令牌和检查间隔；提供商会自动识别。
- **发现**——带有 `hacs` 主题的项目会出现在*新增*下；第二个主题
  （`hacs-plugin`、`hacs-theme`……）决定类别。
- **自定义存储库**——粘贴任意项目 URL，选择类别，安装。
- **更新**——每个已安装的存储库对应一个更新实体；优先使用发行版
  （release），以标签（tag）作为回退。
- **安全安装**——压缩包会检查路径逃逸、大小、文件数量和符号链接；
  文件先在暂存目录中就位，再原子切换，失败时回滚；卸载精确移除
  安装过的内容。
- **开发者模式**——按实例安装默认分支的最新提交，而非发行版。
- **可选的 HACS 官方目录**——在同一个商店中显示约 4000 个 HACS
  存储库，侧边栏一个入口就够。Marketplace 显示的是同一个目录；
  HAIGS 把它作为选项保留，默认关闭。
- **集成图标**来自存储库的 `brand/` 文件夹，通过 Home Assistant 的
  brands 代理加载。
- **安装后清晰的下一步**：重启提示、配置按钮，或在需要 YAML 配置时
  给出说明。

详情：[docs/features.md](docs/features.md)（英文） · 网站：<https://chance-konstruktion.github.io/ha-haigs/>

## 安装

**通过 Marketplace（Home Assistant 2026.11 及以上）**

HACS 安装器在 Home Assistant 2026.11 处停止——Marketplace 是内建的
继任者。自定义存储库需要 GitHub 连接（设备登录，只读）；Marketplace
会引导你完成设置。

1. *设置 → Marketplace → ⋮ → 自定义存储库 → 通过链接添加* →
   `https://github.com/Chance-Konstruktion/ha-haigs`，类型选择
   *集成*。
2. 下载 **HAIGS**，如提示则重启，然后继续第 3 步。

**通过 HACS（Home Assistant 至 2026.10）**

[![打开你的 Home Assistant 实例，并在 HACS 中打开此存储库。](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Chance-Konstruktion&repository=ha-haigs&category=integration)

或者手动：

1. HACS → ⋮ → *自定义存储库* →
   `https://github.com/Chance-Konstruktion/ha-haigs`，类型*集成*。
2. 下载 **HAIGS** 并重启 Home Assistant。
3. *设置 → 设备与服务 → 添加集成* → **HAIGS**。输入主机
   （gitlab.com、codeberg.org、gitea.com 或你自己的服务器），私有
   存储库还需要只读令牌。提供商保持 **auto** 即可。

   [![打开你的 Home Assistant 实例并开始配置此集成。](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=haigs)
4. **HAIGS** 出现在侧边栏。用同样的方式添加更多实例。

**手动安装：** 从 [releases 页面](https://github.com/Chance-Konstruktion/ha-haigs/releases)
下载 `haigs-vX.Y.Z.zip`，解压到你的配置目录，重启，然后继续第 3 步。

**不使用 GitHub：** HAIGS 也发布在它的本垒实例
`https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs`（公开，
无需账号）。从它的
[releases](https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs/-/releases)
下载 `haigs-vX.Y.Z.zip`，解压到配置目录并重启。要让 HAIGS 从那里
自我更新：在 HAIGS 中添加实例 `gitlab.schanz.ipv64.net`，然后
*选项 → 添加自定义存储库* →
`https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs`。

**把存储库从 HACS 迁移到 HAIGS：** 先从 HACS 移除
（HACS → 该存储库 → ⋮ → *移除*）。否则 HACS 会继续检查它，并在每次
运行时把 `no manifest at custom_components/None` 写进日志。

**语言：** HAIGS 更新实体的属性名称默认为德语
（`quelle`、`veroeffentlicht_am`、`kategorie`、`vorabversionen`、
`fehler`）。在配置对话框中或*选项 → 语言*下选择 *English*，即可得到
`source`、`published_at`、`category`、`prereleases`、`error`。

**前提条件：** Home Assistant 2025.2 或更新版本。只有私有存储库才需要
令牌（GitLab 上为 `read_api`，Gitea/Forgejo 上为只读令牌）。

## 给存储库所有者

1. 为你的项目设置主题 `hacs`。
2. 在默认分支上放置有效的 `hacs.json`：

   ```json
   {
     "name": "My integration",
     "render_readme": true,
     "homeassistant": "2025.2.0"
   }
   ```

3. 发布发行版或标签。标准的 HACS 布局
   （`custom_components/<domain>/`）无需内建压缩包即可工作；若存在
   恰好附带一个 ZIP 的发行版，则优先使用它。

更多布局和选项：[docs/features.md](docs/features.md#for-repository-owners)（英文）。

## 故障排除

见 [docs/features.md](docs/features.md#troubleshooting)（英文）——连接
测试、自签名证书、存储库消失、更新延迟。

## 开发

```bash
python -m pytest -q                                              # 核心，无需 HA
python -m pytest tests_ha -q -p pytest_homeassistant_custom_component
```

Windows 上请先设置 `PYTHONUTF8=1`。项目在自托管的 GitLab 上开发，
镜像到 GitHub；代码标识符和工程笔记为德语。参见
[ARCHITEKTUR.md](ARCHITEKTUR.md)、[CHANGELOG.md](CHANGELOG.md) 和
[MITARBEIT.md](MITARBEIT.md)。

## 许可证

[MIT](LICENSE) — Copyright (c) 2026 chance-konstruktion and the HAIGS
contributors.
