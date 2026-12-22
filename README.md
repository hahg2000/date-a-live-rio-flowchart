# 约战 · 分支流程图

适用于 Steam 中文版《DATE A LIVE Rio Reincarnation》的本地流程图，覆盖《凛祢乌托邦》《或守安装》和《凛绪轮回》。

- 在分支目录中搜索角色、地点、选项和存档备注。
- 在流程图中定位当前存档，核对台词、角色分数和路线条件。状态面板支持保存长图和打印为 PDF。
- 在独立的路线推演视图中尝试不同选项，保留流程图上的走过标记。

## 首次运行

1. 准备 Windows、Python 3.10 或更高版本，以及本机安装的中文版游戏。日常运行只用 Python 标准库。
2. 检查 [app/build_guide.py](app/build_guide.py) 中的 `GAME` 和 `SAVES`。默认游戏目录在 D 盘的 Steam 库中。`GAME` 下应有 `Data/CHN/Script/Script.pck`。程序会对照 [prm_map.json](app/prm_map.json) 检查剧本版本。
3. 如需读取实时存档，在项目根目录放置已有的 `hadp_key_full.bin`，然后双击 **同步并打开流程图.cmd**。保持命令窗口打开，在游戏中正常保存后网页会自动刷新。按 Ctrl+C 停止监听。

只浏览流程或推演时，无需存档掩码。首次克隆后在项目根目录用 PowerShell 运行以下命令，初始化空预览并生成离线页面。已有预览会保留。

```powershell
if (-not (Test-Path -LiteralPath .\saves.json)) {
    New-Item -ItemType File -Path .\saves.json -Value '[]'
}
python -B -X utf8 app\build_guide.py --open
```

## 使用入口

| 入口 | 功能 |
| --- | --- |
| [同步并打开流程图.cmd](同步并打开流程图.cmd) | 每 1.5 秒检查普通存档和系统档的修改时间 |
| [更新并打开.cmd](更新并打开.cmd) | 只读导出一次，生成并打开网页 |
| `约战流程图.html` | 打开本机已生成的流程图，默认跟随最近保存的槽位 |
| [路线推演.html](路线推演.html) | 直接进入已生成页面的推演视图 |
| [启动存档助手.cmd](启动存档助手.cmd) | 独立管理节点副本，支持手动恢复 |

**普通流程图和监听脚本只读游戏文件。** 独立存档助手另有恢复功能。确认恢复后，助手会先备份当前内容，再写入原槽位。详见[使用说明](使用说明.txt)。

## 本地数据

仓库只提供源代码、模板、参数映射、测试和说明。游戏文件、掩码、个人存档及其副本均需留在本地。`约战流程图.html` 会嵌入本机存档时间，`saves.json`、`app/saves.js` 和匹配核对表还可能包含剧情进度。分享时请检查文件内容。存档备注和走过标记保存在当前浏览器中，可用网页底部的“导出记录”迁移。

## 开发与测试

修改 [app/web](app/web) 下的模板或脚本后，重新运行 `python -B -X utf8 app\build_guide.py`。在已配置游戏路径的环境中，可运行以下只读测试。部分测试使用可选的本地存档样本。

```powershell
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_story_index.py
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_watch_saves.py
```

浏览器回归测试另需 Node.js、Playwright 和 Chrome。生成页面后运行 `node app/tests/test_guide_ui.cjs`。

剧本指令格式核对参考 [DALTools 的 DALRR 指令定义](https://github.com/thesupersonic16/DALTools/blob/4d4766acfe75347fc73be3db9919e060bd9a935e/DALTools/DALLib/Scripting/STSCInstructions.DALRR.cs)。本项目使用自己的 Python 解析器，构建和运行均无需克隆 DALTools。
