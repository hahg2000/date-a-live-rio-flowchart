# 约战 · 分支流程图

适用于 Steam 中文版《DATE A LIVE Rio Reincarnation》的本地流程图，覆盖《凛祢乌托邦》《或守安装》和《凛绪轮回》。

- 在分支目录中搜索角色、地点、选项和存档备注；支持「全部折叠」「全部展开」按章节收起或展开整个目录。
- 「路线推演」的分支目录不显示各存档槽位位置或存档筛选，只标记已经选择的节点（「已选」为本轮选择，「推导」为基线存档推导，悬停显示具体选项）。
- 在流程图中定位当前存档，核对台词、角色分数和路线条件。状态面板支持保存长图和打印为 PDF。
- 「隐藏未看过」合并本机各档、系统事件和手动标记。只确认进入事件时，里面的回答仍会隐藏。虚线绿框只表示当前存档能确认的选择。
- 流程图默认只读。点「标记已看」可补记地点和回答，再点同一项可取消。手动标记保存在浏览器中，不计入推演。
- 「路线推演」可选择「基线：初始状态」或本作现有存档作为基线：选择存档会沿用该档分数、周目，并把存档推导出的已选选项标到路线图上，不用每次从头点选；基线上下的可用节点仍都可自由点选，不会被锁死；改选已推导的地图/菜单选择时，会按新选项分值替换该历史选项的旧分值并更新路线分；若旧选择未被该存档唯一推导，则保留原档分数并在提示栏说明，可切回「基线：初始状态」精确试算；改选基线之前/当时的历史选择仅用于分数试算，不能从该存档基线重放生成 #017，会明确提示改用更早存档基线或「基线：初始状态」；一周目基线下，二周目才能走的狂三 / 琴里 / 凛祢地图路线与选项会在流程图和路线推演中都按真实周目条件保持灰色并提示原因，变灰部分无悬停高亮，行为与禁用按钮一致。6/26 至 6/27 的反推由 [transition_dag.py](app/transition_dag.py) 从真实脚本提取转移表，[early_infer.js](app/web/early_infer.js) 按存档台词位置、参数和本地旗标反向剪枝。只标出所有可行路径都包含的选择。详见[验证报告及支线返回规则](docs/early-inference.md)。当前存档推导出路线时，流程图会在 SVG 最上层用加粗角色色底线叠加约 2 秒周期的浅色流动虚线高亮已确认路段，其余连线统一淡化，同层未选分支卡片轻微降对比且悬停可临时恢复；开启系统“减弱动态效果”或打印时改为清晰的静态加粗高亮线。中文版 `Script.pck` 中，Memory 159 对应 `memory` 的 158 号条目（0 基）→ `1st/day05_02` 的 `>BAD-ENDルート`（`0x622`，Ending `0xa6f`）；同一夜景 BAD-END 也复制在 `1st/day04_02` 的 `>BAD-ENDルート`（`0x3fa`，Ending `0x847`）。6/30 地图中属于前一天补看的 5 个选项（`day04_TOUKA2` / `day04_YOSHINO2` / `day04_KOTORI2` / `day04_ORIGAMI1` / `day04_KURUMI2`）会清空 `Prm[17..21]` 后跳 `1st/day05_02`，统一标为红色虚线边框的「断线 / BE」，悬停说明会触发共通坏结局（Memory 159），并由 6/30 路线判定右侧红色虚线连到「共通坏结局 · Memory 159」终点卡。其他独立短 BE（如 `day01_RINNE2`、`day04_TOUKA1` 恐怖电影、`day05_ORIGAMI2` 等令音分析、`day05_*3` 的失败选项等）只保留红标「独立 BE」，悬停注明对应脚本与标签且写明不进入 Memory 159；6/29 地图 2 十香「默默站着」本身不直接触发 BE，6/29 同行对象也不会直接跳 Memory 159。`1st/day04_02` 与 `1st/day05_02` 的 `>BAD-ENDルート` 在正常游玩时都会置 `0x8200[23]=1` 并调用 `MemoryOn(158)`，所以 6/29 的副本同样真解锁 Memory 159（不是仅同场景）。以后生成 `routes/*.json` 的坏结局选项时必须调用 `app/ending_rules.py` 的 `resolve_independent_option` / `resolve_memory159_option` / `make_ending_choose_step`（或对应 CLI `--choice/--step`），不要人工手抄选项序号或文字。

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
| [启动实时服务.bat](启动实时服务.bat) | 可选，只读跟随游戏中的对话、选项和地图，并提供检查点回溯与测试档补丁（只写 #017） |
| [更新并打开.cmd](更新并打开.cmd) | 只读导出一次，生成并打开网页 |
| `约战流程图.html` | 打开本机已生成的流程图，默认跟随最近保存的槽位 |
| [路线推演.html](路线推演.html) | 直接进入已生成页面的推演视图 |
| [启动存档助手.cmd](启动存档助手.cmd) | 独立管理节点副本，支持手动恢复 |

**普通流程图和监听脚本只读游戏文件。** 独立存档助手另有恢复功能。确认恢复后，助手会先备份当前内容，再写入原槽位。详见[使用说明](使用说明.txt)。

## 可选的实时跟随

在 Windows 上双击 **启动实时服务.bat**，保持窗口开启。双击本机生成的 **约战流程图.html**，在右侧「当前存档状态」下拉框选择 **实时跟随游戏**。选择普通槽位可停止跟随，关闭服务按 Ctrl+C。默认离线模式不向实时服务发请求。

实时跟随使用 Python 标准库和本机中文剧本索引，不需要存档掩码。进程读取权限限定为 `PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`（0x0410），需通过游戏 exe 哈希及原始指令校验。当前仅支持已验证的 PC 中文版。标题或读档过渡会保留最后一次有效状态，断开时回退到原存档并自动重试。服务不发送任何游戏输入；检查点回溯与测试档补丁只读写中转槽文件与归档目录。

服务仅监听本机 `127.0.0.1:8765`。为支持双击打开的网页（`file://`），所有接口允许跨来源读取并处理 `OPTIONS` 预检。运行期间，能访问该地址的网页也可能读取当前台词和进度，用完可关闭服务。接口不提供任意地址读取或进程控制。

- 每次响应包含 `state` 和 `updated_at`。活动状态提供剧本、锚点、59 项参数、两个按 ID 索引的 0/1 数组、流程图节点和条件判定。过渡状态附带 `last_valid`。
- `code_off` 相对于解释器入口，`anchor.offset` 和图上剧本偏移相对于 STSC 文件头，两者的基址相差 `0x3C`。

## 检查点归档、中转槽 #017 与测试档补丁

本模块只管理已归档的检查点文件和固定中转槽 `Game_016.dat`（#017）。服务不会发送键盘或鼠标输入、不会自动操作游戏，也不会写入游戏内存；`Game_000~015.dat` 与 `System.dat` 永不触碰。

1. **归档与回溯**：已有检查点文件保存在 `checkpoints/`，索引在 `checkpoints.json`（均已加入 `.gitignore`）。节点卡片和路线总览节点显示 `◷ 数量` 徽章；点击可看保存时间、关键角色分对比与 **写入 #017** 按钮。写入前严格校验文件位于 `checkpoints/` 内、大小 `0x2038`、魔数 `HADP`、头部 `0x0C == 17`；先把当前 `Game_016.dat` 备份为 `checkpoints/_last_before_restore.dat`，再原子覆盖 `Game_016.dat`，返回“已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）”。也可在弹窗中删除检查点；不会改写检查点文件内容。
2. **按当前推演生成 #017（默认合法路径）**：路线推演顶部的 **按当前推演生成 #017** 按钮会把当前已点选的有序决策（地图选择、选项选择）交给 `POST /checkpoint/synthesize`。正向重放继续使用 `ReplayEngine`（`app/state_replay.py`），离线反推复用它的 STSC 解码与菜单匹配。后端基于真实 `Script.pck` 的 `if` AST 与 `PrmSet / PrmAdd / PrmCopy / FlagSet` 指令重放路径：输入 `base_template_id`（`start01` 初始态、真实归档检查点 ID 或存档助手节点副本 ID `copy:<编号>`）、`base_save`（`slot/saved_at/script/node_id/line_offset`，由后端只读打开对应普通存档 `Game_000~016.dat` 并校验时间与剧本，按台词偏移/菜单/地图锚点继续推演）与 `decisions`，周目解锁前提只读参考当前 `System.dat` 的 `0x8200`（绝不写入），输出最终 `prm`、`0x8100`、`target_node_id`、逐步变更明细及未覆盖/无法判定的分支条件。若从存档基线继续时缺少必经节点选择，或仍无法到达目标模板节点，会返回明确的路径不完整/缺少模板错误。前端先以 `dry_run=true` 预览：列出推演路径摘要、目标节点、选中的真实模板（检查点或存档助手节点副本）以及相对模板修改的字段（每项带 `旧值 → 新值` 与导致它的步骤来源）；确认后以 `dry_run=false` 写入 #017。安全门禁要求推演到达节点与模板的 `target_id/node_id` 严格一致，且模板的 `script` 必须与重放到达该节点时的脚本快照一致（地图节点的前序脚本如 `1st/day02_01b` 与地图脚本快照均单独核对），否则拒绝写入；若停止节点没有真实模板，会明确提示“缺少该节点的真实模板档，请先用存档助手归档该节点的节点副本，或在游戏内保存 1 份模板并归档到 `checkpoints/`”。每个想写入的节点只需 1 份真实模板即可复用于该节点的多条推演路径，不必为每条路径各存一份；但需要从基线把通往该节点的决策沿路径完整点选。重放白名单允许成对更新该路径实际写入的 `Prm[]`（包括 `Prm[8]/Prm[9]/Prm[16]/Prm[17..21]` 等）和 `0x8100` 位，仍严格禁止修改 `Prm[10]` 天数、`0x1DF0` 剧本名、画面/图层数据及 header 除 0x0C 槽号归一为 17 以外的字节；每次写入前备份当前 `Game_016.dat` 到 `checkpoints/_last_before_patch.dat`，原子写入、回读校验，并保留一键撤销。当前重放覆盖《凛祢乌托邦》1st 序章 → 6/29 地图 1 / 事件选项；6/29 地图 2 起会先遇到 `1st/day04_mp2 @0x285` 的 `0x80000003` 运行时旗标写入而暂不支持（从 6/30 等更后的本机存档基线可继续可重放段）。
3. **高级 / 调试：手动改参**：原先的自由滑块补丁收进路线推演「高级 / 调试：手动改参」折叠入口（检查点弹窗中为 **高级手动补丁**）。它可基于检查点模板或存档助手节点副本只改 `Prm[2..6]`、`Prm[17..21]` 与关键 `0x8100` 开关后写入 #017，但不保证与路径/旗标一致，日常应优先使用「按当前推演生成 #017」；模板下拉框会显示「存档助手副本（来源 #xxx）」标识。`patch_slot17.py` 仍可独立作为命令行实验脚本使用。
4. **模板来源与槽号归一**：`GET /patch/meta`、`POST /checkpoint/synthesize` 和 `POST /checkpoint/patch` 同时读取 `checkpoints/` 旧检查点与 `app/save_assistant.py` 归档到 `存档副本/节点存档.sqlite3` 的 `kind='node'` 节点副本（ID 为 `copy:<编号>`，可来自普通槽 `Game_000~016.dat`，例如 slot 6）。数据库以 SQLite 只读 URI 打开并校验 SHA-256，原副本、普通槽 `Game_000~015.dat` 与 `System.dat` 均不修改。若模板 header `0x0C` 槽号不是 17，写入 `Game_016.dat` 时会把 `0x0C` 改为 17、保留其余 header 字节（含 `0x0E`、`0x17`），并按目标槽号重新 XOR 编码 payload（与 `watch_saves.decode` 相同的 `delta = 0xBA - (slot + word[0x0E])`、周期 `0x2000` 密钥流），写入前把原 #017 备份到 `checkpoints/_last_before_patch.dat`，回读校验并可一键撤销。

接口：`GET /checkpoints`（就绪状态、已归档列表、`last_status` / `last_restore`）、`POST /checkpoint/restore`（`{"id": "..."}`）、`POST /checkpoint/delete`（`{"id": "..."}`）、`GET /patch/meta`（可用模板：检查点与存档助手节点副本、白名单字段中文标签、备份是否可撤销）、`POST /checkpoint/synthesize`（`{"base_template_id": "start01" | "<检查点 ID / copy:编号>", "base_save": {"slot": 17, "saved_at": "...", "script": "...", "node_id": "...", "line_offset": null} | 省略, "decisions": [{"node_id": "...", "option_index": 0}], "template_id": "可选", "dry_run": true | false}`）、`POST /checkpoint/patch`（高级手动：`{"template_id": "...", "prm": {"3": 2}, "flags_8100": {"28": 1}}`；即使 `prm`/`flags_8100` 都为空且与模板相同，也可写回该模板）、`POST /checkpoint/undo_patch`（还原 `checkpoints/_last_before_patch.dat` 到 #017）。所有响应都带 `Access-Control-Allow-Origin: *` 并支持 `OPTIONS` 预检。`checkpoints/`、`checkpoints.json`、`checkpoint_config.json` 均不纳入版本控制；配置模板 `checkpoint_config.example.json` 仅包含中转槽路径、固定槽号 `17` 与回溯冷却秒数。未启动服务时网页仍按原方式 `file://` 离线使用，不会发检查点请求，也不影响手动书签、存档备注与长图导出；推演生成与高级补丁面板只在用户主动点击后才请求实时服务，离线打开会给出提示而不影响路线推演。

## 本地数据

仓库只提供源代码、模板、参数映射、测试和说明。游戏文件、掩码、个人存档及其副本均需留在本地。`约战流程图.html` 会嵌入本机存档时间，`saves.json`、`app/saves.js` 和匹配核对表还可能包含剧情进度。存档备注和路线推演选择保存在当前浏览器中，可用网页底部的“导出记录”迁移。若路线推演选用了存档基线，记录还会包含基线时间、节点、推演所需参数和槽内旗标，分享前请检查。

## 开发与测试

修改 [app/web](app/web) 下的模板或脚本后，重新运行 `python -B -X utf8 app\build_guide.py`。在已配置游戏路径的环境中，可运行以下只读测试。部分测试使用可选的本地存档样本。

```powershell
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_story_index.py
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_watch_saves.py
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_live_server.py
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_checkpoint.py
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_patch_slot17.py
```

浏览器回归测试另需 Node.js、Playwright 和 Chrome。生成页面后运行 `node app/tests/test_guide_ui.cjs`、`node app/tests/test_live_ui.cjs` 和 `node app/tests/test_checkpoint_ui.cjs`。实时与检查点测试使用模拟读数/模拟服务，无需启动游戏。

### 实测验证步骤

1. 启动 `live_server.py` 打开流程图，选择 **实时跟随游戏**，确认已有检查点在节点卡片上显示 `◷ 数量` 徽章，且状态栏只显示归档数量与恢复提示。
2. 点节点徽章 → **写入 #017**，确认 Toast“已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）”；切回游戏选 Load 读取 #017，确认无损回到检查点，且 `Game_000~015.dat`、`System.dat` 未被修改。
3. 打开「路线推演」，从「从头推演」点选到 `6/27 · 加油对象` 或 `6/27 · 地图 1`，点 **按当前推演生成 #017**：先确认预览里的路径摘要与 `旧值 → 新值` 来源，再确认写入并 Load #017 核对；需要还原时点 **撤销上次补丁**。手动滑块位于折叠的「高级 / 调试：手动改参」中。

剧本指令格式核对参考 [DALTools 的 DALRR 指令定义](https://github.com/thesupersonic16/DALTools/blob/4d4766acfe75347fc73be3db9919e060bd9a935e/DALTools/DALLib/Scripting/STSCInstructions.DALRR.cs)。本项目使用自己的 Python 解析器，构建和运行均无需克隆 DALTools。
