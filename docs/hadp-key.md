# HADP 掩码 `hadp_key_full.bin` 生成说明

## 1. 结论与用途

`hadp_key_full.bin` 是游戏 HADP 存档（`Game_*.dat` 与 `System.dat`）使用的 **8192 字节循环 XOR 掩码表**。它不是文本、证书或压缩包，文件内容就是 8192 个掩码字节，没有文件头或元数据。

- 大小：`8192` 字节（`0x2000`）
- SHA-256：`353b318ca68984f3b0dc901cb659c39c968081528e586e2f528e9e0547a7c11b`
- 校验位置：[app/watch_saves.py](../app/watch_saves.py) 的 `KEY_HASH`，由 `load_key()` 校验长度与 SHA-256
- 查找顺序（[app/runtime_paths.py](../app/runtime_paths.py) 的 `KEY_DIRS`）：
  1. 项目根目录
  2. `app/`
  3. 同级目录 `../date-a-live-kimi/`
- 仓库默认不提交该二进制文件（`.gitignore` 屏蔽 `*.bin`）；使用 `--include-key` 或配置 Actions Secret `HADP_KEY_B64` 构建的压缩包会在 `DALGuide.exe` 旁包含此文件，未内置时需手动部署。

本仓库当前实际使用的是 `E:\gitCode\date-a-live-kimi\hadp_key_full.bin`。

## 2. 文件内容

| 项目 | 值 |
|---|---|
| 字节长度 | 8192（`0x2000`） |
| 不同字节值 | 256 种（0–255 全部出现） |
| 信息熵 | 约 7.95 bit/byte |
| `0x00` 字节数 | 24（均为投票得到的真实掩码值，不是占位） |
| 开头 32 字节 | `F4 CC CF D3 90 2D 48 D3 8F 75 E6 D9 1D 2A E5 C0 F7 2B 78 81 87 44 0E 5F 50 00 D4 61 8D BE 7B 05` |
| 末尾 32 字节 | `1D F0 84 4F 4A 77 02 D7 E8 39 2C 53 CB C9 12 1E 33 74 9E 0C F4 D5 D4 9F D4 A4 59 7E 35 CF 32 22` |

### 解密公式

存档与系统档共用同一张掩码表，只是相位偏移不同：

```text
delta   = 0xBA - (slot + 文件头[0x0E])
明文[i] = 密文[i] ^ key[(i - delta) % 0x2000]
```

- 文件头 `0x00–0x17` 为明文，不参与 XOR；`i` 从载荷起点 `0x18` 开始计。
- `slot` 为文件头 `0x0C` 处的 `uint16` 槽号。
- 项目实现见 [app/watch_saves.py](../app/watch_saves.py) 的 `decode()`。

## 3. HADP 存档格式要点

| 文件 | 总长度 | 载荷长度（除去 `0x18` 头） | 说明 |
|---|---|---|---|
| 普通存档 `Game_*.dat` | `0x2038`（8248） | `0x2020`（8224） | `1 × 0x2000` 周期 + 32 字节尾部（明文应为全 0） |
| `System.dat` | `0x1AC60`（109664） | `0x1AC48`（109640） | `13 × 0x2000` 周期 + 3144 字节 |

HADP 的循环掩码周期为 `0x2000`；不同存档通过 `delta` 将同一掩码相位对齐到不同文件偏移。

## 4. 生成输入

生成脚本为同级目录下的 `date-a-live-kimi/analyze_full_key.py`，核心函数是 `rebuild_key()`。源数据来自两份只读的 `System.dat` 快照：

| 文件 | slot | 头 `[0x0E]` | `delta = 0xBA - (slot + [0x0E])` | SHA-256 |
|---|---:|---:|---:|---|
| `E:\gitCode\flag_pairs\id65_before_sys.dat` | 0 | `0x6B` | `79` | `1ddd7aaf2c70d7f7ba63e1f56df74dc373f25d61792260d61dfb730fd3d7745b` |
| `E:\gitCode\flag_pairs\id65_after_sys.dat` | 0 | `0x10` | `170` | `e7789717fbc9f6c9f80a3a5e3ebdbbf6a7cdc8c633158e6d53742b35ade114d3` |

两份文件均为 109664 字节（`0x1AC60`），载荷 109640 字节（`13 × 0x2000 + 3144`）。`delta_after - delta_before = 91`，因此 before 的原始字节 `i` 与 after 的原始字节 `i + 91` 会落入同一个 key 相位。

其他只读输入：

- `gemini/hadp_key.bin`（旧掩码，仅用于差异对比，**不参与**新掩码计算）
- `Game_000.dat`～`Game_008.dat`（仅用于解码校验）
- `Script.pck` 与 `prm_analysis/prm_map.json`（仅用于校验剧本名与 Prm 字段）

脚本只写入 `hadp_key_full.bin` 与 `fullkey_analysis/`，不会修改任何原始存档、`System.dat` 或旧掩码。

## 5. 生成算法

```python
PERIOD = 0x2000

votes = [[] for _ in range(PERIOD)]
for raw in (before_sys, after_sys):
    slot = u16(raw, 0x0C)
    delta = 0xBA - (slot + raw[0x0E])
    for i, value in enumerate(raw[0x18:]):
        votes[(i - delta) % PERIOD].append(value)

key = bytearray(PERIOD)
for phase in range(PERIOD):
    ordered = Counter(votes[phase]).most_common()
    winner, winner_votes = ordered[0]
    runner_up_votes = ordered[1][1] if len(ordered) > 1 else 0
    assert winner_votes >= 2 and winner_votes > runner_up_votes
    key[phase] = winner
```

### 为什么多数票就是掩码字节

因为 `密文 = 明文 XOR key[phase]`。当某个相位上出现次数最多的明文字节是 `0x00` 时，出现次数最多的密文字节就等于该相位的掩码字节。

用生成的完整掩码解码两份 `System.dat` 后核实：

- 明文约 **99.41%** 为 `0x00`（108994 / 109640）；
- 对全部 `16384` 个“文件 × 相位”组合（`2 份 × 8192 相位`）统计，出现次数最多的明文字节**全部为 `0x00`**。

因此两份大型系统档按相位对齐后，逐相位众数即可还原整张掩码表。

### 投票强度与统计

- 每相位票数：`26` 票 4957 个相位、`27` 票 182 个、`28` 票 3053 个
- 确认相位：**8192 / 8192**
- 胜出票数分布：`{24: 58, 25: 544, 26: 4430, 27: 664, 28: 2496}`
- 最小胜出票数：**24**；最小领先票差：**22**；全票一致：**7019 / 8192**

### 与旧 `gemini/hadp_key.bin` 的差异

旧掩码来自 `gemini/test02.py`、`gemini/test03.py`，只基于少量普通 Game 存档做多数投票，每相位仅约 2~6 票：

| 项目 | 旧 `gemini/hadp_key.bin` | 完整 `hadp_key_full.bin` |
|---|---|---|
| 长度 | 8192 | 8192 |
| `0x00` 字节数 | 288（含未确认占位） | 24（均为真实掩码值） |
| SHA-256 | `66aff56c4fcf04674311be351de64ed721e5403da74ce3c8a457d2effc5e3bc0` | `353b318ca68984f3b0dc901cb659c39c968081528e586e2f528e9e0547a7c11b` |
| 项目校验 | 不通过 | 通过 |

新旧掩码共有 **562 个相位不同**：其中 264 个旧值为未确认的 `0`，298 个旧值非零但投错（XOR 为 `0x01` 的 6 个，仅差 1 bit 的 34 个）。

## 6. 生成后的校验

`analyze_full_key.py` 在写入新掩码后执行以下校验：

1. **普通存档解码**（`Game_000.dat`～`Game_008.dat`）
   - 预览文本（`0x00C0`）为合法 UTF-8，包含“游玩时间”
   - 剧本名（`0x1DF0`）存在于 `Script.pck`
   - 末尾 32 字节全为 0
   - 59 个已知 Prm 字段 × 9 档 × 4 字节与旧掩码解码结果差异为 0
2. **System 差分**
   - 用旧掩码解码 before/after 的明文差异原本为 13193 字节（由掩码错误造成）
   - 用完整掩码解码后差异降为 **12 字节**（位于 `0x03E4–0x03EB` 与 `0x1AA60–0x1AA67` 两个计时/数值块，符合游玩时间差约 113 秒）
3. **哈希校验**
   - `hadp_key_full.bin` 的 SHA-256 等于 `app/watch_saves.py` 的 `KEY_HASH`

生成的完整报告与投票明细：

- `date-a-live-kimi/fullkey_analysis/full_key_report.md`
- `date-a-live-kimi/fullkey_analysis/key_rebuild_votes.csv`
- `date-a-live-kimi/fullkey_analysis/key_rebuild_report.json`

## 7. 复现步骤

环境要求：Windows、Python 3、上述两份 `System.dat` 快照、`Game_000.dat`～`Game_008.dat`、旧 `gemini/hadp_key.bin`、游戏 `Script.pck` 与 `prm_analysis/prm_map.json`。

```powershell
cd E:\gitCode\date-a-live-kimi
python -B -X utf8 analyze_full_key.py
```

脚本会：

1. 读取 `flag_pairs/id65_before_sys.dat`、`id65_after_sys.dat`（只读）重建掩码；
2. 写入 `date-a-live-kimi/hadp_key_full.bin`；
3. 执行校验并刷新 `fullkey_analysis/` 下的报告。

校验输出哈希：

```powershell
(Get-FileHash .\hadp_key_full.bin -Algorithm SHA256).Hash
# 应为 353B318CA68984F3B0DC901CB659C39C968081528E586E2F528E9E0547A7C11B
```

在其他机器上复现时，注意脚本内写有本机绝对路径：`PAIRS = E:\gitCode\flag_pairs`、旧掩码候选路径及默认文档存档目录，需要按实际位置调整；同时确保 `analyze_prm.py` 可读取对应版本的 `Script.pck`。

### 部署到本项目

将校验通过的 `hadp_key_full.bin` 放到项目根目录、`app/` 或同级 `date-a-live-kimi/` 任意一处即可；不要把 `gemini/hadp_key.bin` 改名为 `hadp_key_full.bin`（哈希不符，会被 `load_key()` 拒绝）。

本地打包 `DALGuide-Windows-x64.zip` 时，如希望将它一并放入压缩包根目录（位于 `DALGuide.exe` 旁），可在运行 `app/package_windows.py` 时传入 `--include-key <路径>`（构建器会先校验长度与 SHA-256）；在 GitHub Actions 中则将文件的 Base64 编码存入 Secret `HADP_KEY_B64`。
