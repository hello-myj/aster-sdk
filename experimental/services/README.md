# P4C5 服务自检包

在 SDK 根目录使用 Python 3.11 或更高版本运行。需要 WASI SDK 和支持可中断私有内存的 Aster RV32 `wamrc`。工具链不在本仓库的默认位置时，设置 `ASTER_WASI_SDK` 指向含 `bin/clang` 的目录，`ASTER_WAMRC` 指向对应平台的编译器文件。Windows 下两者都可以取自本机的 Aster Windows 开发包。

```powershell
python experimental/services/build_probes.py
python experimental/services/build_probes.py --verify
node experimental/services/test_probes.cjs
```

第一条命令为每个用例生成独立的 `app.toml`，通过 SDK 的标准构建和验包流程产生 `build/services/dist/riscv/aster.svc.<用例>.ast`。所有包固定使用 ABI 5.0 和板型 `osptek-p4-st7102`。仅 `deny` 省略 `pcm` 权限。可重复传入 `--case` 选择子集，例如 `--case core --case mono`。不设置 `ASTER_SIGN_KEY` 时产生未签名测试包。

第二条命令使用现有构建目录复核包、板型、权限、可中断 RV32 AOT v6 标记及包内 WASM 的导入签名。每个域的签名均为 `(i32,i32,i32,i32,i32,i32) -> i32`。核心包通过 `<aster/services.h>` 调用全部六个域，权限包导入系统、硬件、媒体和存储域，其余五包只导入系统和媒体域。所有探针初始内存为 128 KiB。核心包固定在 128 KiB，通过只读全局 `__aster_event_slot` 指向预留的事件槽。其余探针上限为 512 KiB，覆盖宿主分配事件槽的路径。

| WASM 导入 | 服务号 |
| --- | --- |
| `env.aster_sys_call` | 1、3、4、6、12 |
| `env.aster_storage_call` | 8 |
| `env.aster_hw_call` | 7、15 |
| `env.aster_gfx_call` | 9、10、14 |
| `env.aster_media_call` | 2、5 |
| `env.aster_net_call` | 11、13 |

第三条命令可选，需要已构建全部六个包。Node.js 直接运行包内的 WASM，模拟短写、锁竞争、重开时设备忙和权限拒绝，并注入一次排空计数错误以检查探针能否发现。此测试不连接硬件。主机计时和 VM 超时均由测试环境控制，设备的 AOT 执行、音频输出和看门狗需要实机验证。

## 运行与判定

在支持服务 ABI 5.0 和可中断 AOT 的测试板上逐个启动。四个无交互常规用例完成时应输出 `svc <用例> PASS` 并正常退出。出现 `FAIL line=... got=... want=...` 时，行号对应本次构建的 `probe.c`。

| 应用 ID | 预期行为 |
| --- | --- |
| `aster.svc.core` | 协商 core 与 PCM 1.0，检查不支持的服务、错误版本、越界、重叠、长度及假句柄。六个域都应拒绝其他域的路由并返回 `ENOTSUP`。输出 `query=ok version=ok bounds=ok handle=ok domains=6`，随后五个 FRAME 各测一轮 `bench round=N calls=4096 ms=N`。`aster_time_now_ms()` 直接返回 32 位毫秒数，路由后的五个参数都为零。每轮另读一次起始时钟。 |
| `aster.svc.mono` | 16 kHz 单声道。日志包含 `drained accepted=8000 consumed=8000` 和 `reopen=ok stale=EBADF`。 |
| `aster.svc.stereo` | 44.1 kHz 双声道。日志包含 `drained accepted=22050 consumed=22050` 和 `reopen=ok stale=EBADF`。 |
| `aster.svc.deny` | 未声明 PCM 权限，输出 `open=EPERM`。 |
| `aster.svc.policy` | 会话权限回归。保持打开 PCM 和缓存文件，拒绝授予未声明的麦克风权限，依次撤销并恢复 `pcm` 和 `fs`。旧句柄应失效，互不关联的资源保持可用。使用固件 `tools/validation/p4_services.py` 自动驱动。 |
| `aster.svc.spin` | 开流并写入静音后输出 `svc spin ARMED`，在事件回调中进入纯计算死循环，预期由设备看门狗终止应用。 |
| `aster.svc.trap` | 开流并写入静音后输出 `svc trap ARMED`，随后触发 WASM `unreachable`，预期由运行时捕获。 |

两个流式用例使用半秒 S16LE 静音。先在 2048 帧的队列中预填 1536 帧，下一笔大块写入必须只接收 512 帧。后续每帧最多提交四块，遇到 `EAGAIN` 等下一帧。排空时要求队列为空、累计接收与消费相等。关闭后重新打开，核对旧句柄的状态、写入、结束和关闭操作都返回 `EBADF`，且新流仍可使用。日志中的 `short`、`again` 和 `underruns` 分别统计短写、持续写入阶段的重试和输出欠载。静音用例只检查数据流与计数。

两个故障用例都刻意保留打开的流，`ARMED` 表示即将触发故障。每次故障后检查设备仍响应、应用已终止，再启动 `aster.svc.mono` 并确认其通过，以检查运行时能否释放音频资源。
