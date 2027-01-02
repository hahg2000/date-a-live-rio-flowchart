# 约战 · 分支手册

适用于 Steam 中文版《DATE A LIVE Rio Reincarnation》，覆盖《凛祢乌托邦》《或守安装》和《凛绪轮回》。可离线查分支、定位存档、试算路线，也能把存档状态保存为长图或 PDF。

## 下载与使用

在 [GitHub Releases](https://github.com/hahg2000/date-a-live-rio-flowchart/releases/latest) 选择一个版本，均无需安装 Python。

| 版本 | 打开方式 | 功能 |
| --- | --- | --- |
| [单文件离线版](https://github.com/hahg2000/date-a-live-rio-flowchart/releases/latest/download/DALGuide-Offline.html) | 双击 HTML | 查阅流程、手动标记、路线推演和记录导入导出 |
| [Windows x64 完整版](https://github.com/hahg2000/date-a-live-rio-flowchart/releases/latest/download/DALGuide-Windows-x64.zip) | 解压到独立文件夹，运行 `DALGuide.exe` | 自动识别 Steam 中文版游戏，支持存档同步、实时跟随和独立存档助手 |

首次打开默认隐藏未看过的选项，取消勾选即可查看全部。**从 v1.0.1 起，完整版也能在没有游戏时打开离线手册。** 启动器会自动检查 Steam 游戏库，也可以手动选择中文版 `Script.pck` 或游戏安装目录。

存档联动需要版本匹配的剧本。读取普通存档、管理模板和生成存档需要 `hadp_key_full.bin`；若 Release 压缩包已内置（放在 `DALGuide.exe` 旁）可直接使用，未内置时需手动放置，本地打包可用 `--include-key` 一并打入 ZIP（详见[技术说明](docs/technical.md#生成-windows-发布附件)）。实时跟随无需掩码。详见 [Windows 使用说明](docs/Windows使用说明.txt)。

## 从源码运行

准备 Windows 和 Python 3.10+。运行 `python app/desktop.py` 可检查或更改剧本和存档路径，根目录的双击入口也会沿用这些设置。

- **要同步存档**，把已有的 `hadp_key_full.bin` 放在项目根目录，双击 [同步并打开流程图.cmd](同步并打开流程图.cmd)，保持命令窗口开启。
- **分享给其他玩家**，运行 `python app/build_guide.py --portable`，只发送 [离线版](docs/technical.md#离线初始化)生成的 `output/约战流程图-离线版.html`。普通版 HTML 含本机槽位和保存时间。

### 源码版入口

| 想做什么 | 打开哪个文件 |
| --- | --- |
| 从空白或已有存档推演 | [路线推演.html](路线推演.html) |
| 跟随游戏对话，或按推演生成 #017 | [启动实时服务.bat](启动实时服务.bat)，再打开手册 |
| 批量整理模板、连续捕获或恢复副本 | [启动存档助手.cmd](启动存档助手.cmd)，可单独运行 |

**浏览、同步、实时跟随和推演预览只读游戏存档。** 确认生成、回溯或手动改参会覆盖中转槽 #017。存档助手的「恢复到原槽位」会覆盖对应原槽。两种操作都会先备份。

[使用说明](docs/使用说明.txt) · [技术说明与测试](docs/technical.md) · [Actions 自动构建](docs/technical.md#github-actions-自动构建) · [存档反推验证](docs/early-inference.md) · [界面规范](docs/ui-spec.md)

## 致谢

- [DALTools](https://github.com/thesupersonic16/DALTools) 开源仓库：提供剧本指令格式与存档工具参考资料。
- [Steam 社区中文攻略](https://steamcommunity.com/sharedfiles/filedetails/?id=1813148351)：结局与路线整理参考。
- [小黑盒攻略](https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?h_camp=link&h_src=YXBwX3NoYXJl&link_id=5640700a25ae&new_post_share_style_v2=1)：路线与选项参考。
