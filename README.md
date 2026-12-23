# 约战 · 分支流程图

适用于 Steam 中文版《DATE A LIVE Rio Reincarnation》的本地流程图，覆盖《凛祢乌托邦》《或守安装》和《凛绪轮回》。

- 在分支目录中搜索角色、地点、选项和存档备注。
- 在流程图中定位当前存档，核对台词、角色分数和路线条件。状态面板支持保存长图和打印为 PDF。
- 「隐藏未看过」合并本机各档、系统事件和手动标记。只确认进入事件时，里面的回答仍会隐藏。虚线绿框只表示当前存档能确认的选择。
- 流程图默认只读。点「标记已看」可补记地点和回答，再点同一项可取消。手动标记保存在浏览器中，不计入推演。
- 在「路线推演」中从头开始，或选取本作存档作为基点，沿用已有分数和进度。只有本轮新增的选择显示实线勾号。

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
| [启动实时服务.bat](启动实时服务.bat) | 可选，只读跟随游戏中的对话、选项和地图，无需先保存 |
| [更新并打开.cmd](更新并打开.cmd) | 只读导出一次，生成并打开网页 |
| `约战流程图.html` | 打开本机已生成的流程图，默认跟随最近保存的槽位 |
| [路线推演.html](路线推演.html) | 直接进入已生成页面的推演视图 |
| [启动存档助手.cmd](启动存档助手.cmd) | 独立管理节点副本，支持手动恢复 |

**普通流程图和监听脚本只读游戏文件。** 独立存档助手另有恢复功能。确认恢复后，助手会先备份当前内容，再写入原槽位。详见[使用说明](使用说明.txt)。

## 可选的实时跟随

在 Windows 上双击 **启动实时服务.bat**，保持窗口开启。双击本机生成的 **约战流程图.html**，在右侧「存档状态」下拉框选择 **实时跟随游戏**。选择普通槽位可停止跟随，关闭服务按 Ctrl+C。默认离线模式不向实时服务发请求。

服务使用 Python 标准库和本机中文剧本索引，不需要存档掩码。进程读取权限限定为 `PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`（0x0410），需通过游戏 exe 哈希及原始指令校验。当前仅支持已验证的 PC 中文版。标题或读档过渡会保留最后一次有效状态，断开时回退到原存档并自动重试。

服务仅监听本机 `127.0.0.1:8765`。为支持双击打开的网页（`file://`），所有接口允许跨来源读取并处理 `OPTIONS` 预检。运行期间，能访问该地址的网页也可能读取当前台词和进度，用完可关闭服务。接口不提供任意地址读取或进程控制。

- 每次响应包含 `state` 和 `updated_at`。活动状态提供剧本、锚点、59 项参数、两个按 ID 索引的 0/1 数组、流程图节点和条件判定。过渡状态附带 `last_valid`。
- `code_off` 相对于解释器入口，`anchor.offset` 和图上剧本偏移相对于 STSC 文件头，两者的基址相差 `0x3C`。

## 自动检查点与时光机回溯（方案 B：固定键盘宏 / 中转槽 #017）

首次克隆后，使用自动检查点、挂机脚本或相关测试前，先运行 `python -B -X utf8 app\build_checkpoint_targets.py`。生成的 `checkpoint_targets.json` 含本机剧本台词和选项，仅保存在本地。

自动检查点仍只读游戏内存（`PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`），绝不写内存、不碰 `System.dat`、不使用快速保存键。它固定使用 **槽位 #017（`Game_016.dat`）** 作为自动检查点中转槽，通过固定的 Windows `SendInput` 键盘宏在游戏里执行保存流程：

`I → L → L → 左方向键 → L → K（每个按键间隔 1 秒）`

1. **生成/更新配置**：

   ```powershell
   python -B -X utf8 calibrate_checkpoint.py
   ```

   不再需要鼠标坐标校准。脚本会写入 `checkpoint_config.json`（已被 `.gitignore` 忽略；`checkpoint_config.example.json` 是模板）：中转槽路径 `...\Game_016.dat`、期望槽位号 `17`、`key_interval_ms`（默认 1000ms）、`key_hold_ms`（默认 60ms），自动检查点默认关闭。旧版 `save_steps` / `confirm_key` 等鼠标配置会被自动忽略。
2. **单次测试写入**（验证宏只执行一次并能更新 `Game_016.dat`）：

   ```powershell
   python -B -X utf8 calibrate_checkpoint.py --dry-run
   ```

   在 10 秒内切回游戏并保持前台；检测到游戏前台后先停顿 1 秒再开始，按 `I → L → L → 左方向键 → L → K` 依次发送按键，每个按键间隔 1 秒，随后在 2.5 秒内确认 `Game_016.dat` 的 `mtime`/哈希更新且头部 `0x0C == 17`。每一步按键前都会检查前台窗口与 `Esc`，失焦或 `Esc` 会立即中止；全程不移动或点击鼠标。
3. **启动实时服务**：双击 **启动实时服务.bat**。在网页右栏选择 **实时跟随游戏** 后会出现 **自动检查点** 开关、已归档计数和 **抓拍** 按钮。自动触发守卫：仅 `auto_enabled == true`、`state == "active"`、游戏窗口为前台活动窗口、冷却期（≥3 秒）已过、且不在回溯/校准中；每一步按键前都会再次检查前台窗口和 `Esc`，任何失焦或 `Esc` 都会立即中止。命令行可用 `python -B -X utf8 live_server.py --auto` / `--no-auto`（或 `--map-mode`、`--transfer-slot-path` 临时覆盖配置）。
   - 去重键为 `(target_id, sha256(prm + flags_8100))`，同一节点同一状态只存一次，读回检查点不会重复刷盘，不同分数/旗标会各留一份。
   - 宏完成后最多等待 2.5 秒确认 `Game_016.dat` 更新且槽号严格为 17；失败只记录 `last_skip_reason`，不会死循环连发。
   - 地图界面若无法使用固定按键保存，会记录日志并自动回退为进入地图前最后一句 `Mes` 触发（`map_mode` 可设 `auto` / `mes` / `map`）。
4. **归档与回溯**：归档按 `work_script_target_timestamp_hash.dat` 复制到 `checkpoints/`，用 `hadp_key_full.bin` 与 `delta = 0xBA - (slot + data[0x0E])` 解码写入 `checkpoints.json`。已有检查点的节点卡片和路线总览节点显示 `◷ 数量` 徽章；点击可看保存时间、关键角色分对比与 **写入 #017** 按钮。写入前严格校验文件位于 `checkpoints/` 内、大小 `0x2038`、魔数 `HADP`、头部 `0x0C == 17`；先把当前 `Game_016.dat` 备份为 `checkpoints/_last_before_restore.dat`，再原子覆盖 `Game_016.dat`，返回“已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）”。`Game_000~015.dat` 与 `System.dat` 永不触碰。

接口：`GET /checkpoints`（开关状态、已归档列表、`last_status` / `last_skip_reason`）、`POST /checkpoint/toggle`（`{"enabled": true|false}`）、`POST /checkpoint/manual`、`POST /checkpoint/restore`（`{"id": "..."}`）、`POST /checkpoint/delete`（`{"id": "..."}`）。所有响应都带 `Access-Control-Allow-Origin: *` 并支持 `OPTIONS` 预检。`checkpoints/`、`checkpoints.json`、`checkpoint_config.json`、`.checkpoint_calibrating` 均不纳入版本控制。未启动服务时网页仍按原方式 `file://` 离线使用，不会发检查点请求，也不影响手动书签、存档备注与长图导出。

生成/更新触发清单：`python -B -X utf8 app\build_checkpoint_targets.py`（140 组选项取 `ShowChoices` 前最近一句 `Mes`；4 组无前置 `Mes` 的菜单用 `ShowChoices` 锚点并标注；15 张地图记录 `MapPlace` 锚点和唯一回退 `Mes`）。

## 挂机建库脚本 auto_runner.py（独立只读探测 + 键盘推进）

`auto_runner.py` 是独立的挂机建库脚本：只读探测游戏状态（`PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`），绝不写内存，绝不碰 `System.dat` 和 `Game_000~015.dat`；需要存档时只复用 `CheckpointManager` 的固定键盘宏写入中转槽 `#017`（`Game_016.dat`）并归档到 `checkpoints/`。它不修改、也不依赖 `live_server.py` 的 HTTP 服务（不会占用 8765 端口）。

> **测试前请先备份正式存档**。默认 MVP 路线可直接使用一周目现成的 `Game_005.dat`（6 号存档，位置 `1st/day02_01a`「加油对象」选项）；也可以把 `Game_005.dat` 复制为 `Game_016.dat` 后 Load `#017`。自动检查点动作只会覆盖 `#017`，不会修改 `Game_005.dat` 等普通存档槽。

### 配置按键 runner_config.json

复制 `runner_config.example.json` 为 `runner_config.json`（已加入 `.gitignore`，本机生成），填写实测按键：

```json
{
  "advance_key": "K",
  "confirm_key": "J",
  "cancel_key": "",
  "up_key": "UP",
  "down_key": "DOWN",
  "left_key": "LEFT",
  "right_key": "RIGHT",
  "advance_interval_ms": 250,
  "key_hold_ms": 60,
  "choice_key_delay_ms": 180,
  "choose_verify_seconds": 8.0,
  "checkpoint_stability_ms": 500,
  "default_checkpoints": true,
  "max_steps": 500,
  "stuck_seconds": 15,
  "idle_seconds": 5,
  "beep": true
}
```

示例中的 `advance_key` / `confirm_key` 需要按你的实测结果填写；按键支持单字母/数字、`LEFT`/`RIGHT`/`UP`/`DOWN`、`ENTER`、`SPACE`、`ESC`、`F1`~`F12` 或 `0x4B`。`cancel_key` / `up_key` / `left_key` / `right_key` 也全部来自配置，脚本中没有写死确认键；`cancel_key` 默认留空，**不能设为 `Esc`**（`Esc` 已用于急停，配置为 `Esc` 会直接报错）。发送复用 `checkpoint_manager.WindowsInput.key_press`（已验证的 `KEYEVENTF_SCANCODE` 路径）。`advance_interval_ms` 可安全调到 150ms 提速，但请保留 `checkpoint_stability_ms`（默认 500ms）的存前稳定等待。

### 路线 routes/*.json

路线是确定性的 JSON 动作序列，不接 LLM。**偏移统一使用 `file_off`（STSC 文件头基准，等于正文偏移 `code_off + 0x3C`）**；日志与匹配都以 `file_off` 为准，旧路线里的 `code_off` 字段仍兼容并自动换算。`match` 支持 `target_id`，或 `script` + `anchor`（如 `{"kind":"Mes","offset":11516}`）/ `file_off`：

- `checkpoint`：停在原地等待 `checkpoint_stability_ms`（默认 0.5 秒）画面稳定，再执行键盘宏保存到 `#017` 并归档；按 `(target_id, state_hash)` 去重，已存在则跳过不重复存。
- `choose`：发送 `down_key × index + confirm_key`（选项菜单默认第 1 项且首尾循环，**不要**在 choose 前连按 `up_key` 归零）；若当前停在选项前一句对话而非菜单，会先用 `advance_key` 打开菜单并确认出现 `ShowChoices` 后再按 `down_key × index + confirm_key`。可加 `"checkpoint_before": true` 先存档再选择。可选 `"expected_script": "1st/day02_TOUKA0"` 与 `"expected_prm": {"16": 1}`：选择后最多等待 `choose_verify_seconds`（默认 8 秒），一旦进入新剧本、预期参数变化或同剧本画面切换就校验，不符则立刻停发按键、提示音并打印预期 vs 实际值。**地图节点（`*_mp*`）禁止使用 `choose`**，否则路线校验直接报错。
- `pause`：停止发键、提示音提醒并打印位置；默认等待 Enter 后继续（`"wait_enter": false` 则不阻塞）；可选 `"then": "stop"`，在 Enter 后立即安全退出（适合最后一张地图的暂停）。
- `stop`：到达路线终点后提示音并安全退出。

地图选择节点统一用「`checkpoint` + `pause`」：`checkpoint` 命中地图节点的 fallback 触发点时，在进入地图前的最后一句 `Mes` 处等待稳定并归档 `#017`（节点仍归属对应 `*_mp*`），随后推进到地图界面由 `pause` 停发按键提醒玩家**手动点选地点**；不要用 `down_key × index` 自动选地图（灰色不可选地点会导致实际步数与 MapPlace 编号不一致）。

`default_checkpoints`（默认开启）会把 `checkpoint_targets.json` 中所有选项前节点自动视为存档点；命令行加 `--no-default-checkpoints` 可关闭。未命中计划点的普通剧情按 `advance_interval_ms` 发送 `advance_key` 推进（默认 250ms）。

安全保护：`Esc` / `F12` 立即中止；游戏不在前台时立刻停发按键，切回前台自动恢复；同一 `(script, code_off)` 超过 `stuck_seconds`（默认 15 秒）无变化，或 `state == "idle"` 超过 `idle_seconds`（默认 5 秒），暂停发键、打印当前位置并提示音；`--max-steps` 默认 500；`--dry-run` 只读取当前状态并打印将要执行的动作，不发键、不写检查点。

### 命令与 MVP 测试路线

```powershell
# 只预检路线和当前游戏位置，不发键
python -B -X utf8 auto_runner.py --route routes/test_one_choice.json --dry-run

# 实际运行最小 MVP：Game_005 选项前 → 存档检查点 → index 0 选择 → 推进对话 → 到第 2 天地图 1 停止
python -B -X utf8 auto_runner.py --route routes/test_one_choice.json

# 可选：调整步数上限 / 关闭默认选项前自动存档
python -B -X utf8 auto_runner.py --route routes/test_one_choice.json --max-steps 800 --no-default-checkpoints
```

`routes/test_one_choice.json` 的闭环为：从一周目现成存档 `Game_005.dat`（`1st/day02_01a`「加油对象」选项，菜单已打开或选项前对话均可）开始 → 命中 `1st/day02_01a#0` 时等待稳定并归档检查点到 `#017` → 选择 `index=0`「去给十香加油」→ 推进后续普通对话 → 抵达 `1st/day02_mp1#0`（6 月 27 日 · 地图 1）时提示音并安全停止。运行中只打印脚本/位置变化和动作日志，不逐句刷屏。若中途按 `Esc` / `F12` 或触发报警，脚本停止发键；恢复时重新 Load `Game_005.dat` 或 `#017`（修正当前位置）后再启动即可。

一周目短路线（均从 `Game_005.dat` / `1st/day02_01a` 或 `1st/day03_01b` 菜单存档开始）：

- `routes/d02_origami.json`：`day02_01a` 选折纸 `index=1`（校验 `1st/day02_ORIGAMI0`）→ `day02_mp1` 保存检查点并暂停手动选地图。
- `routes/d02_rinne_prep.json`：`day02_01a` 选凛祢 `index=2`（校验 `1st/day02_RINNE0`）→ `day02_mp1` 保存检查点并暂停手动选地图；仅完成 RINNE0 短场景，不建立凛祢线解锁旗标。
- `routes/d03_common.json`：覆盖 `day03_01b#0` → `day03_YOSHINO0#0`（0/1/2 三次调查）→ `day03_01c2#0`（安全选 0）→ `day03_mp1` 手动选「走廊 · 十香」→ `day03_TOUKA1#0` → `day03_mp2`；要求存档 `Prm[1] == 1`（否则不出现 `day03_01c2`）。

## 本地数据

仓库只提供源代码、模板、参数映射、测试和说明。游戏文件、掩码、个人存档及其副本均需留在本地。`约战流程图.html` 会嵌入本机存档时间，`saves.json`、`app/saves.js` 和匹配核对表还可能包含剧情进度。存档备注、推演基点和选择保存在当前浏览器中，可用网页底部的“导出记录”迁移。导出的记录含基点的存档时间、位置、参数和槽内旗标，分享前请检查。

## 开发与测试

修改 [app/web](app/web) 下的模板或脚本后，重新运行 `python -B -X utf8 app\build_guide.py`。在已配置游戏路径的环境中，可运行以下只读测试。部分测试使用可选的本地存档样本。

```powershell
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_story_index.py
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_watch_saves.py
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_live_server.py
python -B -X utf8 -m unittest discover -s app\tests -t app -p test_checkpoint.py
```

浏览器回归测试另需 Node.js、Playwright 和 Chrome。生成页面后运行 `node app/tests/test_guide_ui.cjs`、`node app/tests/test_live_ui.cjs` 和 `node app/tests/test_checkpoint_ui.cjs`。实时与检查点测试使用模拟读数/模拟服务，无需启动游戏。

### 实测验证步骤

1. 运行 `python -B -X utf8 calibrate_checkpoint.py` 生成新版 `checkpoint_config.json`（固定键盘序列 `I → L → L → 左方向键 → L → K`，间隔 1 秒）。
2. 运行 `python -B -X utf8 calibrate_checkpoint.py --dry-run`，切回游戏等待自动执行一次，确认 `Game_016.dat` 更新且头部槽号为 17。
3. 启动 `live_server.py` 打开流程图，选择 **实时跟随游戏**，打开 **自动检查点**；推进到一个选项前一句台词，确认 2.5 秒内自动归档 +1、节点出现 `◷ 1` 徽章（状态栏显示 `last_status = saved`）。
4. 继续走到另一个选项，点节点徽章 → **写入 #017**，确认 Toast“已写入中转槽 #017，切回游戏 Load 读取 #017 即可”；切回游戏选 Load 读取 #017，确认无损回到检查点，且 `Game_000~015.dat`、`System.dat` 未被修改。

剧本指令格式核对参考 [DALTools 的 DALRR 指令定义](https://github.com/thesupersonic16/DALTools/blob/4d4766acfe75347fc73be3db9919e060bd9a935e/DALTools/DALLib/Scripting/STSCInstructions.DALRR.cs)。本项目使用自己的 Python 解析器，构建和运行均无需克隆 DALTools。
