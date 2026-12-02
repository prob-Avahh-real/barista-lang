# Crema 语言参考（v0.1）

Crema 是面向咖啡机流程的领域语言。设计目标：**读起来像配方，检查起来像程序**。

- `.brew` 源文件用 UTF-8，语句以换行或 `;` 分隔，`#` 到行尾是注释。
- 数字可带单位后缀，单位在词法阶段换算成规范量纲，之后所有运算都做量纲检查。
- 每个文件至少定义一个 `recipe`；`machine` 与顶层 `let` 可选。

## 1. 词法

| 形式 | 例子 | 说明 |
|------|------|------|
| 数字 | `18`、`1.5`、`0.5` | 无量纲标量 |
| 带单位数字 | `18g`、`150ml`、`40s`、`62C`、`9bar`、`12N` | 单位紧跟数字，不能有空格 |
| 字符串 | `"latte"`、`"a\"b"`、`"line\n"` | 双引号，支持 `\" \\ \n \t` |
| 标识符 | `dose_g`、`step`、`_tmp` | 字母/下划线开头 |
| 注释 | `# …` | 到行尾 |

### 单位表

| 量纲 | 可用后缀 | 规范单位 |
|------|----------|----------|
| 质量 mass | `mg` `g` `kg` | g |
| 体积 volume | `ml` `cl` `l` | ml |
| 时间 time | `ms` `s` `min` | s |
| 温度 temp | `C` | °C |
| 压力 pressure | `bar` `kPa` | bar |
| 力 force | `N` | N |

规则：

- `+ - %` 两侧量纲必须相同；`*` 只允许「有量纲 × 标量」；`/` 允许同量纲相除得到标量。
- 比较只允许同量纲。
- 无量纲值可以参与任意数值运算，结果保留另一侧的量纲。
- 温度没有偏移换算，`C` 直接作为数值使用。

## 2. 顶层声明

```brew
machine LineaMini {
  boiler: 93C
  ambient: 21C
  max_pressure: 12bar
  grinder: "Niche Zero"
}

let dose = 18g
let ratio = 2.0

recipe espresso(dose_g = dose) { … }
```

### machine

可选；一个文件可用多个 `machine` 块，最后一个生效。设置值必须是常量（允许引用已有顶层 `let`）。

| 键 | 类型 | 默认 | 约束 |
|----|------|------|------|
| `boiler` | 温度 | `93C` | `0 < 目标 ≤ 96C` |
| `ambient` | 温度 | `21C` | `> 0` |
| `max_pressure` | 压力 | `12bar` | `0 < 值 ≤ 13bar` |
| `grinder` | 字符串 | `"generic"` | 仅展示 |

### 顶层 let

只允许 `let name = 常量表达式`，按顺序求值，后面可引用前面。顶层变量在所有 recipe 中可见；recipe 内可重新赋值（会改变该次运行的值）。

### recipe

```brew
recipe name(p1 = 常量, p2 = 2.0) {
  …
}
```

- 参数默认值必须是常量（可引用全局常量）。
- 有默认值的参数必须排在无默认值参数之后。
- 参数类型由默认值推断；无默认值的参数按标量处理。
- `recipe` 只能通过 `call name(...)` 调用；返回记录 `{ok: true, time: <time>}`。

## 3. 语句

| 语句 | 语法 | 说明 |
|------|------|------|
| 声明 | `let x = expr` | 当前 recipe 作用域（函数级，无块级作用域） |
| 捕获操作 | `let shot = extract …` | 直接把设备操作记录绑定到变量 |
| 赋值 | `x = expr` | 必须已定义，类型必须一致 |
| 条件 | `if cond { … } else if … else { … }` | 条件必须是布尔 |
| 计数循环 | `repeat 3 { … }` | 1–50 次 |
| 条件循环 | `while cond { … }` | 最多 200 次，防止挂死 |
| 并行 | `parallel { … }` | 每个顶层语句一个任务，全部完成后继续 |
| 等待 | `wait 2s` | 期间机器继续演化 |
| 日志 | `log expr` | 写入轨迹 `log`，任意类型 |
| 断言 | `assert cond, "msg"` | 失败中止并记录行号 |
| 中止 | `abort "msg"` | 主动中止 |
| 返回 | `return` | 提前结束当前 recipe（无返回值） |
| 调用 | `call other(18g)` | 顺序调用另一个 recipe |
| 设备操作 | 见第 5 节 | 只能作为语句，或 `let` 直接捕获 |

### parallel 的限制

`parallel` 内只允许**副作用语句**：设备操作、`if`、`repeat`、`while`、`wait`、`log`、`assert`、`abort`、嵌套 `parallel`。

禁止 `let` / 赋值 / `return`——避免并行任务竞争同一变量。需要并发结果时，把结果留在机器/轨迹里（例如萃取记录由 `metrics.shot` 读取），或拆成两次顺序调用。

## 4. 表达式

- 字面量：`18g`、`2.0`、`"latte"`、`true`、`false`
- 变量、记录字段：`shot.quality`、`shot.ok`
- 运算：`+ - * / %`，比较 `== != < <= > >=`，逻辑 `and or not`
- 括号
- 内置函数：
  - `min(a, b)` / `max(a, b)` / `clamp(x, lo, hi)`：同量纲
  - `abs(x)` / `round(x)`：保留量纲
  - `now()`：当前虚拟时刻（time）

优先级：`or` < `and` < `not` < 比较 < `+ -` < `* / %` < 一元 `-` < 字段访问。

操作只能作为语句或 `let` 的直接右值；不能写 `log extract …` 或 `extract(…).yield`。

### 记录字段

| 操作 | 字段 |
|------|------|
| `ready` | `ok: bool`, `time: time`, `temp: temp` |
| `grind` | `dose: mass`, `step: scalar`, `time: time`, `fines: scalar` |
| `tamp` | `force: force`, `time: time` |
| `preinfuse` | `time: time`, `pressure: pressure`, `yield: mass` |
| `extract` | `yield: mass`, `time: time`, `temp: temp`, `pressure: pressure`, `ok: bool`, `quality: scalar`, `ratio: scalar` |
| `steam` | `volume: volume`, `temp: temp`, `time: time`, `foam: scalar` |
| `pour` | `volume: volume`, `time: time` |
| `purge` | `time: time` |
| `serve` | `time: time` |

`extract.ok` 为 `false` 表示超时截断（未达到目标重量），`yield` 是实际出液。

## 5. 设备操作

操作的参数用「关键字 值」书写；第一个位置参数直接跟值。长操作可以换行，只要下一行以所需关键字开头。

### ready

```brew
ready
ready within 1C
ready within 0.5C timeout 90s
```

等待锅炉进入目标温度 ±`within`（默认 1 °C）。超时返回 `ok=false`，不抛故障。预热从环境温度开始，约需 40 s 仿真时间。

### grind

```brew
grind 18g at 12
let dose = grind 20g at 14
```

- 粉量：质量；研磨度：1（最细）– 40（最粗）。
- 要求粉碗为空、组头空闲，否则机器故障。
- 研磨度决定粉饼阻力与细粉比例；越细流速越慢、通道效应风险越高。

### tamp

```brew
tamp 12N
```

要求已落粉。力小于 10 N 会写一条警告日志（仍可继续）。

### preinfuse

```brew
preinfuse 3s at 3bar
```

低压润湿粉饼；期间出液计入本杯。要求已压粉。

### extract

```brew
let shot = extract at 9bar
  to 36g
  timeout 40s
assert shot.ok, "timed out"
```

- `at`：泵压目标（bar）
- `to`：本次 shot 的目标出液（g），包含预浸润滴出的部分
- `timeout`：超时时间；到点仍未达标则 `ok=false` 并结束

机器要求粉碗已装粉且已压粉。结束后自动清饼（可安全用于 `repeat`）。压力超过 `max_pressure` 会触发安全故障。

### steam

```brew
steam 150ml to 62C
steam 200ml to 65C froth 0.7
```

- 奶量、目标温度；`froth` 0–1 控制进气量，影响 `foam`。
- 目标超过 75 °C 是硬错误；超过 70 °C 有告警。
- 蒸奶期间锅炉会掉温，和萃取并发时更明显。

### pour

```brew
pour 120ml            # 默认倒奶
pour 120ml of water   # 加热水
```

倒奶要求奶缸里有足够的已蒸奶。倒入后更新杯中体积。

### purge / serve

```brew
purge
serve "latte"
```

`purge` 冲刷组头（2 s）；`serve` 结束出品（0.4 s），可带一个标签写入日志。

## 6. 运行语义

- **虚拟时钟**：所有操作按仿真秒推进；一个 80 s 的程序在毫秒级跑完。
- **确定性**：给定源码、参数与 `seed`，`steps`、`samples`、`metrics` 完全一致。
- **采样**：每 0.1 仿真秒记录锅炉温度、压力、杯中重量、奶温、流速。
- **shot 起点**：每次 `grind` 记下杯重；预浸润与萃取共用这个起点，所以 `to 36g` 是这一杯的总出液。
- **并行**：每个子语句一个任务，按 task id 在相同时刻确定性恢复；共享机器状态（双锅炉可同时萃取与蒸奶）。
- **预算**：默认 600 仿真秒；`repeat` ≤ 50、`while` ≤ 200、`wait` ≤ 300 s。
- **故障**：机器故障、断言失败、主动中止都会终止所有任务，轨迹保留出错行与已完成步骤。

## 7. 诊断码

| 码 | 含义 |
|----|------|
| `E001` | 词法错误（未知单位、非法字符、未闭合字符串） |
| `E002` | 语法错误（缺括号、参数缺失、语句无法开始） |
| `E003` | 单位运算错误 |
| `E102` | 表达式类型错误 |
| `E103` | 重复全局变量 |
| `E104` | 重复参数 |
| `E105` | 有默认值参数排在必填参数前 |
| `E106` | 参数默认值不是常量 |
| `E110` | 语句/表达式类型错误（含 parallel 限制、未知标识符） |
| `E111` | 变量重复定义 |
| `E112` | 操作参数量纲不符 |
| `E113` | 调用参数类型不符 |
| `E114` | 蒸奶目标超过 75 °C 硬上限 |
| `E120` | 未知 machine 设置 |
| `E121` | machine 设置不是常量 |
| `E122` | machine 设置类型不符 |
| `E123` | 锅炉目标超过 96 °C |
| `E124` | 压力上限超过 13 bar |
| `E125` | 机器参数不是正数 |
| `E201` | 机器故障（空粉碗、未压粉、超压、过热、烫奶） |
| `E301` | 运行时错误（中止、未知标识符等） |
| `E302` | 断言失败 |
| `E303` | 超出仿真时间预算 |
| `E900` | 内部错误（防御性兜底） |
| `W101` | 未压粉就萃取 |
| `W102` | 蒸奶目标 > 70 °C |
| `W103` | 萃取窗口 > 60 s |
| `W104` | 研磨度超出 1–40 |
| `W105` | 未 `ready` 就萃取 |

## 8. 完整示例

```brew
# Latte — 萃取与蒸奶并行
machine LineaMini {
  boiler: 93C
  ambient: 21C
  max_pressure: 12bar
  grinder: "Niche Zero"
}

recipe latte(dose_g = 18g, milk_ml = 150ml, texture = 0.5) {
  ready within 1C
  grind dose_g at 12
  tamp 12N
  preinfuse 3s at 3bar
  parallel {
    extract at 9bar to dose_g * 2 timeout 40s
    steam milk_ml to 62C froth texture
  }
  pour 120ml
  serve "latte"
}
```

```bash
crema run recipes/latte.brew
# shot  36.0 g in 26.3 s · ratio 2.00 · 92.7 °C · quality 97.7/100
# milk  150 ml → 62.0 °C · foam 0.55
```
