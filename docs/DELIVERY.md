# 交付与验收记录

- **版本**：Crema 0.1.0（M1 单机闭环）
- **日期**：2026-12-02
- **工程**：`~/Projects/active/living/barista-lang`
- **环境**：macOS 27.2.1（Apple Silicon）· Python 3.13.5 · Node v22.22.3 · Chrome 158
- **可打印版**：[PDF](Crema-交付说明.pdf) · [DOCX](Crema-交付说明.docx)

## 1. 自动化验收

| 项 | 命令 | 结果 |
|----|------|------|
| Python 测试 | `.venv/bin/python -m pytest` | **93 passed** |
| 前端纯逻辑 | `npm test`（`node --test`） | **10 passed** |
| 语法编译 | `.venv/bin/python -m py_compile src/crema/*.py` | 通过 |
| 前端语法 | `node --check src/crema/web/app.js && node --check src/crema/web/core.js` | 通过 |
| 打包验证 | `pip wheel .` + 独立 venv 安装 | wheel 54 KB；`crema serve` 首页/静态资源 200，配方随包分发 |

测试覆盖语言前端、检查器、运行时、机器模型、5 个配方回归、HTTP API、前端视图模型。CI 配置：`.github/workflows/ci.yml`。

## 2. 配方运行实测（虚拟时钟）

| 配方 | 状态 | 仿真时长 | 杯中 | 浓缩 | 评分 | 奶 |
|------|------|----------|------|------|------|----|
| `espresso.brew` | ok | 77.5 s | 36 ml | 36.0 g / 26.3 s / 2.00 | 97.4 | — |
| `latte.brew` | ok | 80.2 s | 156 ml | 36.0 g / 26.3 s / 2.00 | 97.7 | 150 ml → 62.0 °C |
| `americano.brew` | ok | 76.6 s | 156 ml | 36.0 g / 23.7 s / 2.00 | 93.8 | — |
| `double.brew` | ok | 112.6 s | 72 ml | 36.0 g / 27.4 s（第二杯） | 97.6 | — |
| `dial_in.brew` | ok | 77.5 s | 36 ml | 36.0 g / 26.3 s | 97.4 | — |
| `dial_in.brew --set step=20` | ok | 59.7 s | 40 ml | 36.1 g / 8.8 s | 41.6 | — |

`step=20` 的正确诊断：日志输出 `below 60 — adjust grind by one step and try again`，说明粗研磨导致的快流被模型与规则同时识别。

全部 5 个配方静态检查 **0 error / 0 warning**。

## 3. 浏览器端实测（CDP）

| 视口 | 断言 | 结果 |
|------|------|------|
| 1200 × 889 桌面 | 首次自动运行完成；指标 6 项；两张曲线有路径；时间线 6 段；诊断 0 | 通过 |
| 390 × 844 手机 | `documentElement.scrollWidth = 390`（无横向溢出）；指标 2 列；曲线 1 列；菜单下沉 | 通过 |
| 320 × 600 窄屏/手表 | `scrollWidth = 320`；字号 13px；编辑器软换行；状态胶囊可见 | 通过 |

交互实测：

- 点击 `latte` → 并行两条任务行（主流程 / 并行 1 / 并行 2），奶温 62 °C、杯中 156 ml；
- 点击「检查」→ `静态检查通过`；
- 输入 `grind 18C at 12` → 诊断 `E112 … expects mass (g), got temp (°C) L2`，状态「未运行」，不产生旧 trace 冒充成功；
- 恢复 `espresso` → 重新运行成功。

截图：[桌面](screenshot-desktop.png) · [手机](screenshot-mobile.png)。

<p><img src="screenshot-desktop.png" alt="Crema 桌面 IDE" width="640"></p>
<p><img src="screenshot-mobile.png" alt="Crema 手机布局" width="230"></p>

## 4. HTTP 接口实测

`tests/test_server.py`（12 条）覆盖：

- `GET /`、静态资源 404、`/../README.md` 路径穿越拦截；
- `GET /api/recipes` 返回 5 个配方；
- `POST /api/check` 正常/错误；
- `POST /api/run` 正常/编译错误/参数覆盖 (`dose_g=20g` → 40 g)；
- 缺 `code`、坏 JSON 的 400；
- 健康检查。

服务默认绑定 `127.0.0.1`，请求体上限 512 KB，静态路径做 root 前缀校验。

## 5. 确定性验证

`test_runs_are_deterministic_for_a_seed` 对同一源码、同一 seed 连续运行两次，断言 `samples`、`metrics`、`steps` 完全相等；不同 seed 的 `samples` 不相等。调度器与机器步进均为固定步长，不依赖墙钟。

## 6. 未覆盖 / 遗留（如实列出）

1. **未接真实机器**：`SimMachine` 是模型；真实接入需要实现同名 HAL 方法（M2），当前物理参数未按具体机型标定。
2. **评分是启发式**：基于比例、时间、水温、压力稳定性，不代表杯测结果。
3. **无鉴权/多用户**：本地开发服务定位；公网部署前必须加认证、TLS、限流。
4. **PWA 未做离线缓存**：`manifest.webmanifest` 已提供，但未注册 service worker；断网不可用。
5. **APK 未打包**：按「用途决定 Target」判定为 optional；PWA 已覆盖手机/手表控制端。
6. **UI 无配方参数表单**：参数覆盖目前通过 CLI `--set` 或 API `params`，IDE 内暂未做控件。

## 7. 复现步骤

```bash
cd ~/Projects/active/living/barista-lang
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m pytest
npm test
.venv/bin/crema serve --port 8799
# 浏览器打开 http://127.0.0.1:8799/
```

CLI 单条验证：

```bash
.venv/bin/crema check recipes/espresso.brew
.venv/bin/crema run recipes/espresso.brew --trace /tmp/espresso.trace.json
.venv/bin/crema run recipes/dial_in.brew --set step=20
```
