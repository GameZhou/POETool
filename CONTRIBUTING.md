# 开发与贡献

## 在 Windows 64 位电脑上开始

准备 Git 和 VS Code。只想阅读代码或在其他编辑器工作，也可以从首页下载源码 ZIP。打算持续开发或提交 PR 时，推荐使用 Git。

1. 在 GitHub 点 **Fork**，克隆自己的仓库。维护者可以直接克隆 `https://github.com/GameZhou/POETool.git`。
2. 用 VS Code 打开包含 `pyproject.toml` 的文件夹。按 `Ctrl+Shift+P`，选择「任务: 运行任务」→「流放工坊 · 初始化开发环境」。
3. 等待终端显示 `Ready`，再运行「流放工坊 · 运行开发版」。开发版直接加载 `src/`。修改 Python 文件后重新启动即可查看效果。

初始化任务从仓库的 Release 下载固定版本的 Windows 运行时（约 408 MiB），核对 SHA-256，恢复打包种子、Python、PoB 2 和繁中资料，再按 `uv.lock` 安装开发和测试依赖。首次执行需要联网，重复执行会复用已校验的缓存。项目的 `.venv/` 和 `.workshop-dev/` 都是本机生成的。开发、测试和本地打包均可匿名完成。选择自己的编辑器或编程助手即可。

其他编辑器可在仓库根目录用 PowerShell 运行同一套流程：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_workshop_dev.ps1
$env:POE2BRAIN_POB2_DIR = (Resolve-Path .workshop-dev\ExileWorkshop\runtime\pob2).Path
.\.venv\Scripts\python.exe -m poe2brain.desktop
```

## 找到改动入口

| 想修改的功能 | 先看哪些文件（相对于 `src/poe2brain/`） | 对应测试 |
| --- | --- | --- |
| 角色导入、手动更新、上一次报告 | `desktop.py`、`desktop_character.py` | `tests/test_desktop_character.py` |
| 多技能伤害、乘区和词缀来源 | `desktop_skill_data.py`、`desktop_skill_sources.py`、`desktop_skill_view.py` | `tests/test_desktop_skills.py` |
| 装备制作、通货开销和换装 | `desktop_crafting.py`、`crafting/workshop.py`、`crafting/initial_upgrade.py` | `tests/test_desktop_crafting.py`、`tests/test_equipped_crafting.py` |
| 首次启动说明 | `desktop_first_run.py`、`desktop.py`、仓库的 `docs/zh/WORKSHOP_GUIDE.txt` | 验证首次显示、跳过后重启、侧栏重新打开 |
| 程式更新和发布 | `desktop_update.py`、仓库的 `scripts/workshop_portable/` 和 `scripts/workshop_release.py` | `tests/test_workshop_update.py` |

更完整的模块说明见 [项目结构与约定](AGENTS.md)，命令行与 MCP 接口见[引擎接口对照](docs/ENGINE_API.md)。

例如，想改进角色分析页时，可以把下面这段交给自己的编程助手，并把方括号中的内容换成实际需求：

> 请先读 AGENTS.md 和 CONTRIBUTING.md。我希望在角色分析页实现「[我想看到的效果]」。请从上表对应的桌面入口和测试开始，修改后用示例角色验证。提交前列出修改的文件、运行过的测试、结果，以及我打开工坊后应当看到的变化。

## 验证和打包

先运行改动涉及的测试，例如：

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_desktop_skills.py
```

VS Code 任务「运行离线测试」覆盖离线单元及 PoB 集成测试，跳过依赖实时行情或线上服务的 `test_live_` 用例。命令行等价操作为 `.\.venv\Scripts\python.exe -m pytest -q -k "not test_live_"`，PoB 环境变量沿用前面的设置。涉及界面时，也从「运行开发版」打开实际入口，用示例角色或公开测试数据验证。

运行「仅本地打包」会生成 `dist/workshop-release/workshop-windows.zip`。完整解压并双击「启动流放工坊.cmd」，检查实际交付效果。本地打包不会上传文件。

## 提交改动

1. 在自己的克隆里创建分支，例如 `git switch -c improve-skill-view`。
2. 修改、测试，检查 `git diff`。只提交这次改动相关的文件，例如 `git add src/poe2brain/desktop_skill_view.py`，再执行 `git commit` 和 `git push -u origin improve-skill-view`。
3. 在 GitHub 开 Pull Request，目标为 **GameZhou/POETool → main**。按模板写明解决了什么、如何验证。界面改动可附截图。草稿完成后点「Ready for review」。
4. GitHub 会为待审 PR 请求代码负责人 **@GameZhou** 审阅。PR 中的作者、提交和「Files changed」记录本次改动；维护者可评论或合并。请使用公开示例，个人角色存档、密钥和本地编辑器设置留在自己电脑上。

## 维护者发布

合并源码与发布玩家更新是两步。维护者确认本版后，在 VS Code 运行「登录 GitHub 发布账号」（每台电脑首次需要），再运行「发布工具更新」并填写发布说明。发布目标是 `GameZhou/POETool`；客户端通过公开的 Release 清单获取更新。旧版引用的未变更组件仍需保留。开发环境的压缩种子是独立资源，位置及校验值固定在 `scripts/setup_workshop_dev.ps1` 中。

## 许可

本工坊为 poe2brain 的修改版，代码和贡献遵循 [GPL-3.0-only](LICENSE) 与[署名条款](ATTRIBUTION.md)。上游的贡献者协议保存在 [CLA.md](CLA.md)，上游项目的贡献要求适用于向上游单独提交的改动。
