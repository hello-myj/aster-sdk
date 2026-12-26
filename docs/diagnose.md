# 离线整理设备调试证据

`aster diagnose` 从已有的 P4C5 串口日志和 [触摸回放报告](touch-replay.md) 中提取可以按行复核的记录。它只处理本地文件，不打开设备、不联网、不调用模型。可以先检查生成的 JSON，再把它交给同事或 AI 助手协助排查。

```sh
aster diagnose serial.log
aster diagnose restart.log app.log touch-report.json --output evidence.json
```

源码环境可用 `python tools/aster.py` 代替 `aster`。标准输出为紧凑 JSON。可选的 `--output` 或 `-o` 另存一份缩进后的 JSON，只新建文件。一次最多处理 16 个文件，每份串口日志最多 16 MiB，触摸 JSON 最多 512 KiB。输入应使用 UTF-8。

## 核对报告

`reports` 按输入顺序排列，`input` 从 1 起编号。每份文件独立分析。串口 `line` 从 1 起按 LF 计数，可用 `rg -n` 核对。某些串口捕获工具写入两个回车再换行，这仍算一行。超过 16384 个字符的串口行跳过解析。重复记录只保留次数及首末样本。

| 字段 | 复核方法 |
| --- | --- |
| `pong` | 查看设备应答中明确报告的 `board` 和 `abi`。启动日志中的 `firmware_project` 仅是固件工程标识，不能代替设备应答。 |
| `boot` | 按行号检查重启命令、ROM、复位原因、CPU 异常、引导程序、内存自检、显示和 `app_main`。带时间戳的记录保留 `uptime_ms`，复位前后的时间值不宜直接相减。保留前 64 个标记，超出时另计 `omitted_boot_markers`。 |
| `app.callback_timeout` | 只统计固件明确打印的 `callback timed out`，附对应生命周期回调。 |
| `app.wasm_trap` | 统计已知的来宾异常，如 `unreachable`。未知异常归入 `guest_exception`，不保留自由文本。设备级异常另见 `boot` 中的 `cpu_panic`。 |
| `app.stop_accepted` | `command_line` 指向显式停止命令，`line` 指向其后的成功回执。仅有正常退出记录时不会判为手动停止。 |
| `app.finish_zero`、`app.finish_nonzero` | 按应用完成记录的结果码分别统计。超时、异常或停止记录附近出现完成记录时，附上 `finish_line` 和 `result` 供交叉核对。 |
| `memory_bytes` | `free`、`largest_block`、`minimum_ever` 分别对应内存转储中的当前空闲量、最大空闲块、历史最小空闲量。内部内存和 SPIRAM 分开记录。较首个样本更低的观测值另附行号。`psram_instantiate` 记录应用实例化前后的可用 PSRAM。 |
| `format=touch` | 查看 `ok`、`stage`、已完成步数、耗时、失败环节和触点状态。`line` 指向 JSON 对象的起始行。 |

比如同一段日志中的 `callback_timeout` 和 `finish_nonzero` 可能来自同一次运行，不能把两项计数相加当作故障总数。回执只与其前 5 行内的命令配对。完成记录与前 8 行内的异常或停止回执按邻近关系关联，遇到新命令、启动或复位标记会断开。缺行、日志交错和测试主动触发异常都会影响解释。报告不判断根因或测试是否通过。

输出仅含约定字段、数值和已知枚举。文件路径、应用 ID、自由文本、设备地址、凭据、原始串口内容和触摸坐标均不复制。未知数据可能被忽略或归为 `other`。分享前请检查板型、版本、时间和内存数据是否适合对方查看。

返回码 0 表示报告已生成，即使日志里有异常或触摸用例失败。返回码 1 表示有文件不可用、格式无法识别、超限或报告文件无法创建。其余可解析文件的结果仍会出现在标准输出中。
