# Crema · 智能咖啡师编程系统

给自动咖啡机 / 智能咖啡师的一套**专用编程系统**：配方即程序，带单位检查、机器安全边界、确定性虚拟机和手机端 IDE。

![Crema IDE](docs/screenshot-desktop.png)

## 它解决什么问题

普通咖啡机只能存「杯型 / 水温 / 粉量」几个旋钮；真正决定一杯咖啡的是一段**有顺序、有并发、带安全约束的流程**：

- 先预热到目标水温，再磨豆、压粉、预浸润
- 在 9 bar 下按重量截断萃取，同时蒸奶
- 研磨度、粉量、比例、奶温互相耦合
- 压力过高、锅炉过热、牛奶烫伤必须立刻停机

Crema 把这套流程变成可读、可检查、可回放的程序：

```brew
machine LineaMini {
  boiler: 93C
  max_pressure: 12bar
  grinder: "Niche Zero"
}

let dose = 18g
let ratio = 2.0

recipe espresso(dose_g = dose) {
  ready within 1C
  grind dose_g at 12
  tamp 12N
  preinfuse 3s at 3bar
  let shot = extract at 9bar
    to dose_g * ratio
    timeout 40s
  assert shot.ok, "shot timed out — grind coarser"
  serve "espresso"
}
```

`crema run` 会输出每一步的耗时、出液曲线、粉液比与评分；`crema serve` 打开浏览器 IDE，在手机/手表窄屏上同样可用。

## 快速开始

```bash
cd ~/Projects/active/living/barista-lang

python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"

.venv/bin/crema check recipes/espresso.brew
.venv/bin/crema run recipes/espresso.brew
.venv/bin/crema serve --open          # http://127.0.0.1:8765/
```

运行测试：

```bash
.venv/bin/python -m pytest            # 语言 + 运行时 + API + 配方回归
npm test                              # 前端纯逻辑（node --test）
```

## 系统组成

| 层 | 模块 | 职责 |
|----|------|------|
| 语言 | `src/crema/syntax.py` | 词法、语法、AST；单位字面量（`18g` / `9bar` / `62C`） |
| 检查 | `src/crema/sema.py` | 名称/单位/参数/返回值检查，咖啡领域告警（未压粉、未预热、烫奶、研磨度越界） |
| 虚拟机 | `src/crema/machine.py` | 锅炉热模型、粉饼阻力、流量/重量、奶温、安全跳闸 |
| 运行时 | `src/crema/runtime.py` | 虚拟时钟协作调度、`parallel`、预算、确定性轨迹 |
| 接口 | `src/crema/cli.py`、`server.py` | `check` / `run` / `serve`，HTTP API 与静态 IDE |
| 前端 | `src/crema/web/` | 桌面 + 手机 + 手表窄屏的编辑器、曲线、时间线、诊断 |

```
.brew ──lex/parse──► AST ──check──► diagnostics
                         │
                         └──run──► Interp ⇄ SimMachine
                                      │
                                      └──► trace(JSON) ──► CLI / HTTP / IDE
```

详细设计见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，语言参考见 [docs/LANGUAGE.md](docs/LANGUAGE.md)。

## 独有之处

- **单位是类型**：`18g + 93C` 编译期报错；`dose * ratio` 保留质量单位；操作参数逐项校验量纲。
- **领域告警**：没压粉就萃取、没预热就出杯、蒸奶超过 70 °C、研磨度超出 1–40，都会给出可定位到行的提示。
- **并发但确定**：`parallel { extract … steam … }` 在虚拟时钟上交错执行，同一 seed 的轨迹逐字节可复现。
- **安全边界**：锅炉 98 °C、组头压力、奶温 75 °C 触发机器故障并中止程序，轨迹里保留故障行号。
- **可回放**：每次运行输出 `steps + samples + metrics + failure`，IDE 直接画曲线与时间线。
- **一套语言，三种界面**：CLI 给工程师，HTTP API 给上层 App，PWA 给手机/手表。

## 配方库

配方源文件位于 `src/crema/recipes/`（随安装包分发）；仓库根目录的 `recipes` 是指向它的符号链接，所以下面的命令可以直接使用 `recipes/…`。

| 文件 | 内容 | 展示点 |
|------|------|--------|
| `espresso.brew` | 18 g → 36 g，约 27 s | 预热、预浸润、按重量截断、断言 |
| `latte.brew` | 萃取与蒸奶并行 | `parallel`、奶温/奶泡、双锅炉热负载 |
| `americano.brew` | 浓缩 + 热水 | 参数化水量、`pour … of water` |
| `dial_in.brew` | 调磨助手 | 质量评分、`if/else`、`--set step=20` |
| `double.brew` | 双份 | `repeat`、自动清饼、连续两杯 |

示例：粗研磨会得到「流速过快、评分低」的可诊断结果：

```bash
crema run recipes/dial_in.brew --set step=20
# shot 36.1 g in 8.8 s · ratio 2.00 · quality 41.6/100
# log "below 60 — adjust grind by one step and try again"
```

## 扩展方式

新增一项机器能力只需四处、不用改核心循环：

1. `builtins_spec.py`：加 `OpSpec`（参数关键字/量纲/是否必填）与返回记录字段；
2. `runtime.py`：写一个 `op_<name>` 生成器（`yield` 仿真秒数，返回记录）；
3. `machine.py`：加设备状态与物理更新（或替换为真实 HAL 驱动）；
4. `tests/`：加一条能力测试；IDE 的时间线与标签自动适配。

新增单位：在 `values.py` 的 `UNITS` 表加 `(换算系数, 量纲)`；新增机型：写一个 `machine` 段并扩展 `MachineConfig`。

## 目标平台

这个产品的「专用硬件」是咖啡机控制器，「随身控制端」是手机/手表，因此交付形态是：

- **控制器**：Python 3.11+ 运行时（可嵌入 Linux SBC；HAL 接口已隔离）
- **手机 / 手表**：PWA（`manifest.webmanifest` + 响应式），≤520px 单列、软换行、2 列指标；≤360px 进一步压缩
- **桌面**：同一页面三栏 IDE

本工程不需要 Android 原生壳：Web 端通过本机 HTTP 控制运行时，安装为 PWA 即可；APK 打包标记为 `optional`，不作为本轮验收项（用途决定 Target）。

## 已知边界

- `SimMachine` 是**模型**，不是真实机器驱动；物理参数是可解释的近似值，不代表具体机型实测。
- 「评分」是相对该模型的启发式分数，用于展示调磨方向，不是感官评测。
- HTTP 服务默认只监听 `127.0.0.1`、无鉴权，定位为单机开发工具；接公网前必须加认证与 TLS。
- 语言刻意保持小而可检查：无用户函数库、无浮点格式化输出、无网络/文件 IO。

验收记录见 [docs/DELIVERY.md](docs/DELIVERY.md)，里程碑见 [MILESTONES.md](MILESTONES.md)。

可打印交付说明：[PDF](docs/Crema-交付说明.pdf) · [DOCX](docs/Crema-交付说明.docx)（由 `docs/DELIVERY.md` 生成）：

```bash
.venv/bin/python -m pip install -e ".[docs]"
.venv/bin/python tools/build_delivery_docs.py
```
