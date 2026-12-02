# 架构说明（Design & Architecture）

## 1. 定位

Crema 是一个**面向咖啡机流程的编程系统**，不是单一页面 Demo。它包含四件相互独立又契约清晰的东西：

1. 一门小语言（`.brew`）
2. 一个带单位系统的静态检查器
3. 一个确定性的机器虚拟机
4. 三个使用同一套 API 的界面：CLI、HTTP、PWA

非目标：本轮不驱动真实机器、不做多用户云服务、不做视觉/口感 AI。

## 2. 分层与依赖方向

```
                 ┌──────────────────────────────┐
   .brew 源码 ──► │ syntax.py  lexer/parser/AST   │
                 └──────────────┬───────────────┘
                                ▼
                 ┌──────────────────────────────┐
                 │ sema.py  types/units/warnings │──► Diagnostic[]
                 └──────────────┬───────────────┘
                                ▼
                 ┌──────────────────────────────┐
                 │ runtime.py  scheduler/ops     │
                 └───────┬──────────────┬───────┘
                         ▼              ▼
              ┌────────────────┐  ┌─────────────┐
              │ machine.py HAL │  │ trace(JSON) │
              └────────────────┘  └──────┬──────┘
                                         ▼
                       cli.py / server.py / src/crema/web/*
```

依赖只能向下：`runtime → machine`、`sema → syntax/values`、`server → runtime`。`src/crema/web/` 不 import Python，只通过 HTTP 契约交互。`machine.py` 不依赖语言对象，只接收标量参数、返回 dataclass/字典。

## 3. 模块职责

| 文件 | 行数量级 | 职责 | 不负责 |
|------|----------|------|--------|
| `values.py` | ~250 | 单位表、`Quantity`、量纲运算、格式化 | 语法、机器状态 |
| `builtins_spec.py` | ~90 | 操作签名表、返回记录字段、machine 键、安全常量 | 执行逻辑 |
| `syntax.py` | ~700 | 词法、AST、递归下降 parser | 类型检查、求值 |
| `sema.py` | ~650 | 名称/量纲/参数/记录字段检查、领域告警 | 执行 |
| `machine.py` | ~400 | 锅炉、粉饼、压力、奶温、安全跳闸、采样 | 语言语义 |
| `runtime.py` | ~750 | 环境、表达式求值、设备操作生成器、调度、轨迹 | HTTP/UI |
| `cli.py` | ~210 | `check` / `run` / `serve` 与人类可读输出 | 业务规则 |
| `server.py` | ~250 | 静态文件 + `/api/*`，限额与路径保护 | 语言逻辑 |
| `src/crema/web/core.js` | ~150 | 纯函数：格式化、path、分组、摘要 | DOM |
| `src/crema/web/app.js` | ~450 | DOM 渲染、API 调用、交互 | 语言逻辑 |

信息隐蔽：

- 语言层只看到 `SimMachine` 的**方法契约**（`load_basket/begin_extract/end_extract/...`），看不到内部状态字段。
- 前端只看到 trace schema，不感知 Python 数据类。
- 检查器只依赖 `OP_SPECS/RECORD_FIELDS` 表，新增操作不需要改检查器。

## 4. 语言前端

### 词法器

- 换行是语句分隔符；括号内换行被抑制（多行参数列表）。
- 数字后缀在**词法阶段**换算为规范量纲（`1kg → Quantity(1000, "mass")`），避免后续到处做换算。
- 未知单位立即报 `E001`，不会拖到运行时。
- 行/列信息贯穿所有 token 与 AST 节点，诊断可定位到行。

### 语法

递归下降，优先级分层：`or → and → not → comparison → additive → multiplicative → unary → postfix → primary`。

两个刻意的语法糖：

1. `let shot = extract …`：设备操作可以直接被 `let` 捕获成记录。操作不是普通表达式，避免出现 `log extract …` 这种「执行顺序不可见」的写法。
2. 长操作跨行：下一行以所需关键字开头时自动续行，例如

   ```brew
   let shot = extract at 9bar
     to 36g
     timeout 40s
   ```

### 检查器

- 先检查顶层 `let`，把可常量折叠的值记入 `global_values`；再检查 `machine`（只接受常量）、再逐个 recipe。
- 类型是字符串：`scalar | mass | volume | time | temp | pressure | force | string | bool | rec:<op>`。
- 表达式类型推断与运行时使用**同一套量纲函数**（`add_units/mul_units/div_units`），避免检查器与执行器规则漂移。
- 领域告警（W101–W105）从 AST 的操作序列推断，不依赖运行时。
- 检查器收集所有错误，不在第一个错误处停止。

## 5. 运行时与确定性

### 调度

任务是 Python 生成器，`yield` 一个「延迟秒数」：

```python
while ...:
    yield 0.02        # 让出 20 ms 仿真时间
```

调度器循环：

1. 取所有存活任务的最小 `wake` 时间；
2. 把机器推进到该时刻（固定 10 ms 步长）；
3. 按 task id 升序恢复所有到期任务；
4. 任务把下一次 `wake` 设为 `clock + delay`。

因此 `parallel` 在仿真时间上真并发，但恢复顺序固定；同一 seed 下轨迹完全一致。

### 机器模型

`SimMachine` 的核心状态：锅炉温度、组头压力、杯中重量、奶温、粉碗状态。

- 锅炉：带回差（±0.4 °C）的开关加热 + 热损失 + 萃取/蒸奶负载；
- 粉饼：`flow = 0.145 × pressure / resistance(step)`，阻力随研磨度指数变化，叠加细粉通道因子；
- 压力：泵目标一阶滞后（τ≈0.35 s）；
- 奶：线性升温，硬上限 75 °C；
- 安全：锅炉 > 98 °C、组头压力 > `max_pressure + 0.25`、奶 > 75 °C → `MachineFault`。

> 这些参数是**可解释的近似**，用于展示流程与调磨方向，不代表任何具体机型的实测曲线。

### 轨迹

```json
{
  "schema": "crema.trace/1",
  "program": {"recipe": "...", "machine": "...", "seed": 7},
  "status": "ok | fault | assert_failed | budget_exceeded | error",
  "failure": {"code": "E201", "message": "...", "line": 19},
  "steps": [{"id":1,"task":1,"op":"extract","label":"...","start":50.9,"end":78.0,"status":"ok"}],
  "samples": [{"t":0.1,"boiler":21.0,"pressure":0,"weight":0,"milk":4,"flow":0}],
  "log": [{"t":78.0,"level":"info","message":"served: espresso"}],
  "metrics": {"shot": {"yield_g":36.0,"quality":97.4}, "milk": {...}}
}
```

任何一个界面（CLI/IDE/未来 App）都消费同一份 trace，不在各自层重算物理。

## 6. 错误模型

| 阶段 | 机制 | 表现 |
|------|------|------|
| 词法/语法 | 抛 `LexError/ParseError`，`compile_source` 捕获成诊断 | HTTP 200 + `ok:false`；CLI exit 2 |
| 静态检查 | 收集 `Diagnostic[]` | 全部展示，可点击跳行 |
| 运行时 | 抛 `CremaError` 子类，`Interp.run` 捕获并生成 trace | `status` 区分故障/断言/预算；exit 1 |
| 机器安全 | `MachineFault` 中止所有任务 | 轨迹保留已完成步骤与故障行 |
| 服务端 | 输入校验、体积上限、异常 JSON 响应 | 400/404/413/500 可诊断 |

禁止把失败伪装成成功：`status` 与 HTTP 的 `ok` 都来自实际执行结果；编译错误不会产生 trace。

## 7. 扩展点（通用性检查）

### 新增一个设备操作

1. `builtins_spec.py`：`OP_SPECS["knock"] = OpSpec((...), "knock", "…")` + `RECORD_FIELDS["knock"]`；
2. `runtime.py`：实现 `op_knock(self, a)` 生成器，`yield` 时间并返回记录；
3. `machine.py`：增加状态/物理或调用 HAL；
4. `tests/`：加能力测试；检查器、parser、诊断、IDE 时间线自动支持。

核心循环、调度器、HTTP 层均不改。

### 新增一种机器

- 写新的 `machine` 段并扩展 `MachineConfig` 字段；
- 若物理差异大，新增 `SimMachine` 子类或替换 HAL；`Interp` 只依赖方法契约。

### 新增一种界面

- 消费 `crema.trace/1`，不需要 import Python；
- `core.js` 的纯函数（`stepRows/summary/shotWindow/linePath`）可复用到 React/Vue/小程序。

### 新增一个单位

- `values.py` 的 `UNITS[suffix] = (factor, dimension)`；词法、检查、运行时自动生效。

## 8. 测试策略

| 层 | 文件 | 覆盖 |
|----|------|------|
| 值/单位 | `test_values.py` | 换算、量纲运算、非法组合、格式化 |
| 词法/语法 | `test_parser.py` | token、换行规则、优先级、错误定位、多行操作 |
| 检查 | `test_sema.py` | 未知标识符、量纲、参数、machine、安全上限、告警、并行限制 |
| 运行时 | `test_runtime.py` | 成功萃取、确定性、断言、故障、并行、循环、预算、调用 |
| 配方回归 | `test_recipes.py` | 5 个配方全部编译零告警并成功运行 |
| HTTP | `test_server.py` | 静态资源、路径穿越、check/run、参数、坏 JSON |
| 前端纯逻辑 | `src/crema/web/core.test.mjs` | 格式化、path、分组、窗口、摘要 |

CI：`.github/workflows/ci.yml` 安装包 → `pytest` → `node --test`。

## 9. 目标平台与部署

```
┌────────────────────┐        HTTP (localhost/LAN)        ┌─────────────────┐
│ 咖啡机控制器        │ ◄────────────────────────────────► │ 手机 / 手表 PWA  │
│ Python + HAL        │                                    │ 浏览器           │
└────────────────────┘                                    └─────────────────┘
```

- 控制器：Python 3.11+，可嵌入 Linux SBC；真实硬件只需实现 `SimMachine` 的同名方法。
- 手机/手表：响应式单页；≤520px 单列、软换行、2 列指标；≤360px 压缩字号与标签。
- APK：非必需（PWA 可安装）；若后续需要推送/蓝牙配网，再加 Capacitor 壳。

## 10. 设计取舍

- **为什么不直接写 Python 配方？** 领域检查（单位、粉碗状态、预热水温、奶温）需要语言层可见；Python 无法在运行前拦住 `18g + 93C`，也无法给出行号级告警。
- **为什么禁止并行内赋值？** 共享可变状态会让调度顺序影响结果，破坏确定性；需要结果时用机器状态/轨迹。
- **为什么机器故障直接中止？** 咖啡机是安全相关设备；继续执行可能烫伤或损坏设备。故障可回放比「尽力继续」更有价值。
- **为什么模拟器而非真机？** 可在 CI 与浏览器内毫秒级验证；真实机器接入是 M2 的独立适配器，不改变语言与轨迹格式。
- **为什么单文件前端、零构建？** 作为控制器自带的本地 IDE，减少供应链与构建复杂度；`core.js` 可单测，UI 不引入框架。
