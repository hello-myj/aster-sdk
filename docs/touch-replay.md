# 在 P4C5 上回放应用触摸

使用已开启 `CONFIG_ASTER_TOUCH_INJECTION=y` 的 ESP-IDF 开发镜像。先在板上启动待测应用，再用 `aster ports` 查看 USB 串口桥的序列号。关闭正在占用该串口的监视器。下例将 `USB_SERIAL` 换成实际序列号，将 `aster.gfxshow` 换成应用 ID。源码环境可用 `python tools/aster.py` 代替 `aster`。

```sh
aster touch --hardware osptek-p4 --usb-serial USB_SERIAL --app aster.gfxshow state
aster touch --hardware osptek-p4 --usb-serial USB_SERIAL --app aster.gfxshow tap 240 240
aster touch --hardware osptek-p4 --usb-serial USB_SERIAL --app aster.gfxshow swipe 240 479 240 150 300
```

SDK 只打开唯一匹配的 USB 设备。它在同一连接上检查固件板型、CPU、ABI、触摸能力、存储状态和当前运行的应用。请核对 `state.ready=1`、`state.active=0`、`state.pending=0` 后再回放。工具不会启动、停止或安装应用。

## JSON 回放

将下面的内容保存为 `dual.json`。这个用例检查第二根手指移动时两指均保持按下，第一指抬起后第二指仍然按下。

```json
{
  "steps": [
    ["down", 0, 100, 200],
    ["down", 1, 300, 200],
    ["move", 1, 330, 210],
    ["wait", 100],
    ["check", {"active": 3, "slot": 1, "action": 2}],
    ["up", 0],
    ["check", {"active": 2}],
    ["up", 1],
    ["check", {"active": 0}]
  ]
}
```

```sh
aster touch --hardware osptek-p4 --usb-serial USB_SERIAL --app aster.gfxshow --timeout 10 --log dual-report.json replay dual.json
```

| 步骤 | 行为 |
| --- | --- |
| `down SLOT X Y`、`move SLOT X Y`、`up SLOT` | 独立控制触点，P4C5 槽位为 0 到 4。抬起沿用最后坐标。 |
| `tap X Y [MS]` | 点按，默认持续 60 毫秒。 |
| `swipe X0 Y0 X1 Y1 MS` | 匀速直线滑动。滑动和点按使用槽位 0，时长为 1 到 5000 毫秒。 |
| `state` | 读取当前注入状态。 |
| `wait MS` | 等待 1 到 10000 毫秒。 |
| `check` 与字段对象 | 在回放中按整数精确比较字段，例如 `{"active":2,"slot":1}`。 |

每步按数组填写，数值用十进制整数。脚本最多 64 KiB、128 步。回放开始时须无其他注入，每次按下都要配对抬起。脚本在连接前检查顺序和坐标。面板坐标从左上角开始，P4C5 的 X、Y 各为 0 到 479。报告中的 `x`、`y` 是最后一次事件的应用坐标，会随应用画布缩放。`active` 是槽位掩码，第 N 位对应第 N 个槽。`action` 的 1、2、3 分别表示按下、移动、抬起。`delivered` 是固件自应用开始或恢复后累计取出的注入事件数。

## 诊断与中断

每步都会等固件队列清空，核对触点掩码和事件数。`--timeout` 是单步预算，范围 1 到 60 秒，默认 10 秒，含等待时间和串口通信。命令超时后不会重发该动作。失败或按 Ctrl+C 时，SDK 会检查当前应用和触点归属，尝试释放本次操作留下的手指。若运行前已有其他触点、应用发生变化或无法确认归属，SDK 会跳过全局取消。手动按下且队列已空时，固件在 15 秒没有新动作后自动抬起。

成功返回 0，回放失败返回 1。标准输出是一份 JSON 报告，`--log` 将同一内容写入新文件，不覆盖已有文件。排错时先看 `stage`、`step`、`error` 和 `state`。检查点失败会附带 `expected`，清理结果见 `cleanup` 和 `cleanup_state`。报告还包含应用 ID、板型、ABI、事件坐标和耗时，不含 USB 序列号或原始串口日志。工具仅在本地处理数据。

回放期间请保持同一应用在前台。应用身份查询与注入使用两条串口命令，无法原子锁定同一次应用运行。真实触摸会中断注入。事件计数只能说明运行时已取出触摸事件，应用画面需另行确认。触摸芯片和校准仍需用真手指验证。
