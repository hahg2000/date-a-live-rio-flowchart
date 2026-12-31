# 分支手册技术说明

[返回 README](../README.md) · [操作手册](使用说明.txt) · [反推算法与验证结果](early-inference.md) · [界面规范](ui-spec.md)

## 目录与数据流

路径均相对于仓库根目录。Windows 双击入口保留在根目录，Python 命令从根目录执行。源码版使用 Python 3.10+ 标准库。存档联动需要匹配的中文版剧本。

| 路径 | 职责 |
| --- | --- |
| [app/runtime_paths.py](../app/runtime_paths.py) | Steam 库检测、路径配置、剧本版本校验 |
| [app/build_guide.py](../app/build_guide.py) | 剧本索引、内置离线索引和 HTML 打包 |
| [app/watch_saves.py](../app/watch_saves.py) | 只读扫描普通槽与系统档，发布本机快照 |
| [app/web/](../app/web/) | 手册和独立存档助手各自的 HTML、样式与脚本 |
| [app/live_server.py](../app/live_server.py)、[app/live_probe.py](../app/live_probe.py) | 本机实时接口和只读进程探针 |
| [app/save_assistant.py](../app/save_assistant.py)、[app/template_catalog.py](../app/template_catalog.py) | 模板管理、捕获、节点匹配与手动恢复 |
| [app/checkpoint_manager.py](../app/checkpoint_manager.py)、[app/template_store.py](../app/template_store.py)、[app/patch_slot17.py](../app/patch_slot17.py) | 检查点管理、模板库只读访问和中转槽工具 |
| [app/tests/](../app/tests/) | Python 单元测试、浏览器回归和反推对拍 |
| [docs/](./) | 使用说明、技术说明、专项验证、界面规范与配置示例 |

原来直接执行根目录 `watch_saves.py`、`live_server.py` 或 `patch_slot17.py` 的命令，需在脚本名前加 `app/`。双击入口已更新。核对表移到 `output/`。现有存档快照、数据库、检查点和本机配置沿用原路径。

### 本机文件

| 路径 | 内容及处理方式 |
| --- | --- |
| `约战流程图.html` | 生成的离线手册，包含本机槽位时间。`路线推演.html` 跳转到它的 `#trial` 视图 |
| `saves.json`、`app/saves.js` | 原始快照和带定位信息的预览，含台词与游戏进度 |
| `output/存档匹配核对表.csv` | 可用 Excel 查看槽位、剧本、定位依据和置信度 |
| `存档副本/节点存档.sqlite3` | 助手保存的真实副本、待核对内容和恢复前备份 |
| `checkpoints/`、`checkpoints.json` | 旧检查点及索引，目录中也存放 #017 的回溯和补丁备份 |
| `checkpoint_config.json` | 可选的本机中转槽配置，默认使用 `SAVES` 下的 `Game_016.dat` |
| `output/`、`路线图/` | 本机报告、截图、静态图等产物 |

上述本机数据、游戏文件和掩码均不进 Git。迁移时先关闭助手和实时服务，单独复制副本库和检查点。网页的「导出记录」只包含备注、手动标记、书签和推演数据。用真实存档作基线时还会包含时间、节点、参数与槽内旗标，分享前请检查。

## 离线初始化

运行 `python app/desktop.py` 或 `DALGuide.exe` 配置路径。两个版本都读取各自根目录下的 `手册数据/paths.json`，放在同一目录时共用设置。源码版首次读取时也兼容旧的根目录 `paths.json`。配置只保存手动指定的绝对路径，换电脑后请重新核对。

1. `SCRIPT_PCK` 指向直接选择的剧本文件。未设置时，使用 `GAME` 下的 `Data/CHN/Script/Script.pck`。两者均未设置时，依次检查 Steam 注册表和 `libraryfolders.vdf` 中的游戏库，优先选取版本匹配的安装。
2. 选择文件或目录时立即核对 [prm_map.json](../app/prm_map.json) 中的 SHA-256，加载剧本时再次检查。校验失败不替换旧配置。已保存的路径失效时，点「自动检测」重新搜索，成功后清除手动剧本路径。
3. `SAVES` 指向存档目录，缺省时从 Windows 文档目录定位。实时服务、存档助手与同步脚本在启动时使用相同的配置。

缺失、不可读或版本不匹配时，启动器和 `watch_saves.py --open` 从内置索引生成独立离线页。源码版输出到 `output/约战流程图-离线版.html`，EXE 输出到 `手册数据/约战流程图-离线版.html`。离线模式不启动同步或本机服务，不修改普通版页面、快照和数据库。单独执行存档导出、实时服务和存档助手仍需有效剧本。

**生成单文件分享版**时，在项目根目录运行以下命令。

```powershell
python -B -X utf8 app/build_guide.py --portable
```

只发送 `output/约战流程图-离线版.html`。生成时优先使用本机中文版剧本，跳过存档扫描与快照发布。接收者双击即可查阅三部作品、手动标记、推演及导出或导入记录，无需 Python、游戏目录、掩码或本地服务。离线版不加载 `app/saves.js`，不打入实时服务、检查点、生成和改参脚本。它用独立的浏览器存储键保存记录。

需要自己的存档分数、存档定位或实时联动时，使用源码版并在自己的电脑上同步。请勿分享普通版 HTML、个人快照、导出记录、掩码和备份库。

**普通版**也可以在未开启监听时生成空预览。已有 `saves.json` 会保留。如果只有旧的 `app/saves.js`，请先备份，避免用空预览替换它。

```powershell
if (-not (Test-Path -LiteralPath .\saves.json)) {
    New-Item -ItemType File -Path .\saves.json -Value '[]'
}
python -B -X utf8 app/build_guide.py --open
```

[guide.template](../app/web/guide.template) 与脚本和样式会合并成一个 HTML。浏览器用相对路径加载 `app/saves.js`，可通过 `file://` 双击打开，无需 npm、CDN 或 Web 服务器。修改手册前端后重新生成 HTML。助手有独立页面，修改后重启助手即可。

## 生成 Windows 发布附件

在安装了 Steam 中文版游戏和带 Tk 的 Windows x64 Python 3.14 的电脑上，核对上面的游戏路径和 [desktop.py](../app/desktop.py) 中的版本号。以下命令均从项目根目录运行。

```powershell
python -m venv output\exe-build\py314
.\output\exe-build\py314\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\output\exe-build\py314\Scripts\python.exe -B -X utf8 app\package_windows.py
```

[package_windows.py](../app/package_windows.py) 在 `output/v版本号/` 生成 `DALGuide-Offline.html` 与 `DALGuide-Windows-x64.zip`，并打印 SHA-256。仅将这两个文件作为 Release 附件。ZIP 内含单文件启动器、使用说明和运行时许可文本。构建器按模板引用清单收录静态资源，不复制整个工作区。发布前可将 ZIP 解压到临时文件夹，在「手册数据/paths.json」中将 `SAVES` 指定为隔离的空目录，再运行 `DALGuide.exe --prepare-only` 测试生成网页。

如需在本地打包时将已有的 `hadp_key_full.bin` 一并放入 ZIP 根目录（解压后位于 `DALGuide.exe` 旁），可追加 `--include-key <路径>`（构建器会先复用 `watch_saves.load_key_file()` 校验长度 `0x2000` 与 SHA-256；该文件不会写入 `DALGuide-Offline.html` 或 EXE 内部）。

```powershell
.\output\exe-build\py314\Scripts\python.exe -B -X utf8 app\package_windows.py --include-key ..\date-a-live-kimi\hadp_key_full.bin
```

启动器从 Steam 注册表路径及 `steamapps/libraryfolders.vdf` 查找游戏，并读取 Windows 文档目录。手动选择的路径、预览与备份持久保存在 EXE 旁的「手册数据」目录，资源文件从打包运行时读取。启动器的实时服务要求本次生成的页面携带 `X-Live-Session`。重启后请从新窗口打开手册。独立命令行服务仍保留原有接口。

### GitHub Actions 自动构建

推送 `v*` 标签会自动构建并创建/更新 GitHub Release 附件（`release` 任务使用独立 `contents: write` 权限）；普通提交到 `main` 不会触发构建。也可以进入 [Actions → Build DALGuide](https://github.com/hahg2000/date-a-live-rio-flowchart/actions/workflows/build.yml)，选择 **Run workflow**。打开成功的运行记录，在 **Artifacts** 分别下载 `DALGuide-Offline.html` 和 `DALGuide-Windows-x64.zip`，保留 14 天。

Windows 托管机从 [公开索引](../app/portable_index.json) 读取节点、参数说明、转移表、周目门和结局规则，使用本次提交的模板、样式和脚本生成离线页。启动器沿用静态资源清单，运行时从玩家电脑读取剧本。构建不需要上传游戏、存档或数据库。如果仓库 Actions Secret 中配置了 `HADP_KEY_B64`（`hadp_key_full.bin` 的 Base64 编码），工作流会在临时目录解码并通过 `--include-key` 校验后写入 `DALGuide-Windows-x64.zip` 根目录，构建结束自动清理；未配置时退回不含掩码的构建。云端运行启动器、存档助手、检查点和补丁的隔离测试，并检查 ZIP 完整性。依赖游戏的测试仍在本机运行。

修改 `build_guide.py` 中 `INDEX_SOURCES` 列出的索引生成代码或参数映射后，在装有对应游戏的电脑执行以下命令，将更新后的 `app/portable_index.json` 和代码一同提交。生成器摘要不一致时构建会停止。EXE 打包时会包含已校验的离线索引。仅改动前端无需刷新。

```powershell
python -B -X utf8 app/package_windows.py --refresh-index
```

在上面的 Windows 打包环境中运行 `python app/package_windows.py --from-index` 可复现云端构建，输出到 `output/ci/`，保留 `output/v版本号/` 的正式附件。

## 存档同步与定位

同步、模板识别和 #017 生成需要已有的 `hadp_key_full.bin`。程序依次查找项目根目录、`app/` 和同级的 `date-a-live-kimi/`，校验后使用。只查看实时进度无需此文件。掩码的内容、生成方法与校验见 [HADP 掩码生成说明](hadp-key.md)。

```powershell
python -B -X utf8 app/watch_saves.py --once
python -B -X utf8 app/watch_saves.py --open
```

第一条只导出一次。第二条生成并打开网页，之后每 1.5 秒检查普通存档和系统档的修改时间与文件大小。组合 `--once --open` 可单次更新并打开。持续监听时按 Ctrl+C 停止。

第一次使用时，存档目录尚未创建、目录为空或只有 `System.dat` 都能打开手册。找不到目录时会提示核对路径，保留已有导出，且不会创建游戏目录。确认目录中没有普通存档时发布空列表。第一次出现普通存档时才加载并校验掩码。读取权限不足、存档不完整或掩码无效时保留上次快照。

1. 读取 `Game_*.dat` 与可选的 `System.dat`，核对长度、文件头、槽号和保存时间。读取前后再检查文件是否变化。遇到不完整快照时，持续监听会保留上次结果并重试。
2. `saves.json` 每项包含 `slot`、`file`、`saved_at`、`mtime_ms`、`script`、`preview`、`prm`、`flags_8100`、`flags_8200`。普通档的剧本和预览从 `0x1DF0` 与 `0x00C0` 读取。59 项参数按映射表读取。普通档旗标从 `0x11B0` 读取，系统旗标从系统档 `0x0508` 读取。按剧本实际最大引用 ID 校验边界。缺少系统档时，系统旗标为未知。
3. [story_index.py](../app/story_index.py) 在同一剧本内匹配地图标记、完整选项或唯一台词。按节点序号与菜单偏移区分同剧本的多个菜单。附近节点只供定位参考。匹配结果以 `window.SAVES_DATA` 发布，同时更新 CSV。
4. [conditions.py](../app/conditions.py) 读取真实条件树，区分严格大于与大于等于。右侧状态面板显示角色分、复用参数、关键旗标和路线矩阵。当前脚本的「其余引用」只列尚未显示的未置位旗标。

## 反推、可见范围与推演

- **本轮证据**只使用当前槽的剧本、位置、参数和本地旗标。[transition_dag.py](../app/transition_dag.py) 用真实脚本提取 6/26 至 6/28 的轻量转移表。[early_infer.js](../app/web/early_infer.js) 按目标状态剪枝、合并同层状态，只高亮所有可行路径的交集。6/29 至 7/2 沿用直接证据。详见[边界与对拍结果](early-inference.md)。
- **隐藏未看过**合并本机各档的已知历史、系统事件和手动标记。仅证明事件发生的系统位只放行该事件标题。共享的 `0x8200` 不证明某个旧档选过哪一项。
- **周目与高亮**由 [round_gates.py](../app/round_gates.py) 按节点入口生成周目门。共通剧情按实际可达性显示。确认过的路径采用角色色底线和约两秒周期的浅色流动虚线。减弱动态效果或打印时使用静态加粗线。
- **本轮试算**从空白或已有存档出发。改选已确认的答案会替换原分。旧选择不明时保留原档分数。改选历史节点后，生成预览尝试从序章重新推演，缺少的步骤由用户补选。

### 特殊路线的开放与本轮入口

[ScriptConditions.unlock_rules](../app/conditions.py) 从结局判定和新游戏开场提取 `trialRules.unlocks`。状态面板分开显示全局收集进度和当前存档的开放位。全局进度更新后，旧档仍沿用自己的周目条件。

| 路线 | 跨周目收集 | 重新开始时 | 本轮分流 |
| --- | --- | --- | --- |
| 凛祢 | 7/2 五人来电分别选「接」，取得五个 FLAG END。`day07_03b` 检查全局 1～5，无需五个好结局 | `start01` 将全局 6 读入本轮 28 | 6/26 · 地图 1 的教室与 6/27 · 地图 1 的楼梯平台分别置本轮 32、33。6/27 晚 `day02_02 @ 0x91` 先按 `Prm[8] = 6` 转到 `day02_RINNE3`，才在 `0x7AD` 检查这两位 |
| 或守鞠亚 | 八个好结局对应全局 257～260、262～265，耶俱矢与夕弦分别计数，无需普通结局 | `001_00_00` 将全局 277 读入本轮 303 | 跳过序章和正常序章分别在 `001_00_00 @ 0x128` 和 `008_00_00 @ 0x10F3` 检查 277 与 303。到达 `608_11_21` 后点头入线，沉默返回共通线 |

6/27 · 地图 2 可选天宫塔，也有其他可行地点。实测选五河家十香后仍可进入凛祢线，选走廊折纸则会改变晚间角色，即使 32、33 都已置位也会错过入口。鞠亚线延续到 `609_*`，仅抵达入口菜单不能确认已经点头。

或守安装的 32 个支线地点和凛绪轮回的 8 个支线地点由 [optionText](../app/web/atlas.js) 按事件编号补充人物名。地图、目录搜索和辅助朗读共用显示文本，选项原文、匹配键和计分角色保持原样。

### 结局规则与 Memory 159

[ending_rules.py](../app/ending_rules.py) 根据脚本生成 `endingRules`。Memory 159 对应 `memory` 中从零开始的条目 158。两段共通坏结局都设置 `0x8200[23]` 并调用 `MemoryOn(158)`。

| 剧本 | `>BAD-ENDルート` | Ending |
| --- | --- | --- |
| `1st/day04_02` | `0x3FA` | `0x847` |
| `1st/day05_02` | `0x622` | `0xA6F` |

6/30 的五个补看事件会清空 `Prm[17..21]` 后跳到 `1st/day05_02`。对应脚本为 `day04_TOUKA2`、`day04_YOSHINO2`、`day04_KOTORI2`、`day04_ORIGAMI1` 和 `day04_KURUMI2`。手册标为「断线 / BE」。6/29 · 地图 2 十香的「默默站着」及同行对象选择本身均不直接触发该结局。

`day01_RINNE2`、`day04_TOUKA1` 的恐怖电影和 `day05_ORIGAMI2` 的等待分析等短结局标为「独立 BE」。生成路线文件时，用 `resolve_independent_option`、`resolve_memory159_option`、`make_ending_choose_step` 或 CLI 的 `--choice`、`--step` 读取实际选项及索引，避免维护手写序号表。

## 本机服务

两项服务可以分别启动。离线手册默认读取静态快照，助手也不依赖实时服务。

| 入口 | 地址 | 数据范围 |
| --- | --- | --- |
| [启动实时服务.bat](../启动实时服务.bat) | `127.0.0.1:8765` | 只读探针、检查点管理、#017 回溯与生成 |
| [启动存档助手.cmd](../启动存档助手.cmd) | `127.0.0.1:17846` | 模板库、普通槽扫描、捕获和原槽恢复 |

### 实时跟随与接口

探针仅请求 `PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`（`0x0410`），核对 exe 摘要和指令版本，不写入游戏内存或发送游戏输入。活动状态约每 250 毫秒轮询一次。菜单与地图使用专用锚点，过渡指令经过防抖。标题及读档过渡保留上次有效画面，断开后回到存档视图并重试。

为支持 `file://`，8765 服务允许跨来源请求，响应包含 `Access-Control-Allow-Origin: *` 并支持 `OPTIONS`。能访问此端口的网页可能读取台词、进度或调用写入接口。只在使用时启动服务，结束后按 Ctrl+C 关闭。浏览器的确认框属于手册前端。

| 方法和路径 | 参数与作用 |
| --- | --- |
| `GET /live` | `state` 取 `active`、`idle` 或 `disconnected`，带 `updated_at`。活动时返回剧本、`code_off`、`anchor`、59 项参数、两组旗标、位置和条件。过渡时附 `last_valid` |
| `GET /checkpoints` | 就绪状态、检查点、最近回溯及冷却时间 |
| `GET /patch/meta` | 可用检查点、助手副本、字段白名单和备份状态 |
| `POST /checkpoint/synthesize` | 按决策重放，`dry_run` 默认 `true`。传 `false` 才实际写入 #017 |
| `POST /checkpoint/restore` | 用 `id` 指定检查点，先备份再覆盖 #017 |
| `POST /checkpoint/delete` | 通过 `id` 删除检查点文件并更新索引 |
| `POST /checkpoint/patch` | 用 `template_id`、`prm`、`flags_8100` 直接应用手动补丁。即使差异为空也会写入模板 |
| `POST /checkpoint/undo_patch` | 从最近一次补丁备份恢复 #017 |

`code_off` 相对于解释器入口，`anchor.offset` 和手册标注的脚本偏移相对于 STSC 文件头，两者相差 `0x3C`。

### 独立模板库

助手直接索引中文剧本和普通存档，使用独立的 [assistant.html](../app/web/assistant.html)，不编译反推表，不更新手册快照。页面通过同源 `POST /saves` 请求服务。服务器检查 Host、Origin 和 `X-Live-Session` 会话令牌。

- `status` 返回本机槽位、副本、旧检查点及捕获状态。菜单或地图按节点去重计算覆盖率。剧情副本不占决策节点名额。
- `archive` 归档指定版本。`batch` 在同一事务内重读并逐一核对，任一来源已变化就回滚。相同节点的相同内容自动去重。
- `capture` 以开启时的槽位为基线，后台每 0.7 秒检查一次。连续两次读到同一版本后才复制。批量和自动捕获排除中转槽 #017。单次模式遇到多个槽位同时变化时停止，等待手动核对。快速连续覆盖可能漏掉中间版本。
- 对话存档需要能唯一匹配台词。可从该偏移正向重放到菜单或直接相邻的地图入口，并核对槽内状态。识别过程不借用当前 `System.dat` 推断旧档。无法唯一定位的新存档按 `pending` 留存。手动核对后可另存到匹配节点，原副本保留。
- `restore` 要求游戏已退出、捕获已停止、来源校验通过且原槽版本未变化。先把当前原槽作为 `rollback` 副本入库，再写回同一文件并回读校验。这个操作可以覆盖普通槽。请先等待 Steam 云同步完成。

### 正向重放和中转槽 #017

配置文件为根目录下的 `checkpoint_config.json`。需要自定义时可复制[配置示例](checkpoint_config.example.json)并改名。槽号固定为 17，文件名必须是 `Game_016.dat`。回溯冷却默认 4 秒，最短 3 秒。启动服务时可用 `--transfer-slot-path` 临时指定路径。

[ReplayEngine](../app/state_replay.py) 在内存中按顺序执行真实脚本条件、菜单、地图和参数写入。正向重放和存档反推有不同的覆盖范围。6/29 之后仍可沿已支持的路径向前重放，遇到缺失选择、无法判定的分支或无后续菜单的结局时会中止。临时 `0x8000` 位只服务于本次重放，不写入存档。

`POST /checkpoint/synthesize` 接收 JSON。常用字段如下。

| 字段 | 含义 |
| --- | --- |
| `base_template_id` | 默认 `start01`，也可指定旧检查点 ID 或 `copy:<编号>` |
| `base_save` | 使用本机槽位时优先于模板基线。含 `slot`、`saved_at`、`script`、`node_id` 和可选 `line_offset`。后端重读原槽，核对保存时间及剧本 |
| `decisions` | 按实际路径排列的 `node_id`、`option_index` 对象数组，选项从零开始 |
| `template_id` | 可选的目标模板 ID。省略时从匹配模板中优先选差异较少者 |
| `dry_run` | 预览返回目标、路径摘要、可用模板、重放状态、差异和来源。直接传入参数或旗标会被拒绝 |

1. 正向重放只读参考当前系统档的 `0x8200`。目标必须与模板的节点 ID 和实际到达的脚本快照匹配。地图脚本和前序入口脚本（如 `1st/day02_01b`）分别核对。缺少模板时，先在助手中归档对应节点，再回到弹窗点「重新检查模板」。
2. 服务读取旧检查点，以及 SQLite 库中 `kind='node'` 的节点副本。数据库使用只读连接，取出副本后校验 SHA-256。来自其他槽的模板会在输出副本中把头部 `0x0C` 的槽号归一为 17，保留其余头部字节，并按目标槽重新编码。源模板不变。
3. 重放只允许有来源的参数与槽内旗标差异，保留天数 `Prm[10]`、剧本名和画面图层。手动面板提供五人分数、约会进度和关键旗标，不验证整条路径。独立命令行工具默认只预览，详见 `python -B -X utf8 app/patch_slot17.py --help`。
4. 写入前备份当前 #017，原子替换并回读校验。检查点回溯要求检查点在归档目录内，文件长度 `0x2038`、头部 `HADP`、槽号 17。回溯备份为 `checkpoints/_last_before_restore.dat`，推演生成与手动补丁共用 `checkpoints/_last_before_patch.dat`。「撤销上次补丁」使用后者。实时服务不会改写其他游戏槽或系统档。

## 测试与维护

以下命令均从项目根目录运行。多数测试需要已配置的中文版游戏路径。完整反推对拍还需要 Node.js、本机存档、系统档和掩码。部分回归依赖特定样本，适用范围见[验证报告](early-inference.md)。

```powershell
python -B -X utf8 -m unittest discover -s app/tests -t app
python -B -X utf8 app/tests/verify_transitions.py --all
```

测试单个模块可在第一条命令后添加 `-p test_template_catalog.py` 等文件名。浏览器回归需先生成离线手册，另备 Node.js、Playwright 和 Chrome。实时与检查点测试使用模拟服务，助手测试在随机本机端口使用临时数据库及模拟存档。

```powershell
node app/tests/test_guide_ui.cjs
node app/tests/test_live_ui.cjs
node app/tests/test_checkpoint_ui.cjs
node app/tests/test_assistant_ui.cjs
```

手工核对时，在 1440×900 与 1920×1080 下检查三栏、地图网格、连线端点和长图。可在路线推演中走到「6/27 · 加油对象」或「6/27 · 地图 1」，检查 #017 预览中的路径、目标模板和变更来源。验证预览无需确认写入。

剧本指令格式参考 [DALTools 的 DALRR 指令定义](https://github.com/thesupersonic16/DALTools/blob/4d4766acfe75347fc73be3db9919e060bd9a935e/DALTools/DALLib/Scripting/STSCInstructions.DALRR.cs)。本项目使用独立的 Python 解析器，无需克隆 DALTools。
