# Crema

给自动咖啡机的配方编程系统：带单位检查、安全边界和可回放的虚拟机，手机浏览器可开 IDE。

## 用途与 Target 判定

| 平台 | 需要? | 方式 |
|------|-------|------|
| 移动端 | 可选 | `crema serve` 的窄屏 IDE；没有 android/ios 目录 |
| 智能硬件 | 不适用 | 无穿戴输入 |

## 命令

```bash
python3 -m pytest
```

## Harness / Loop（助手）

- 遵循根 `/Users/skat/AGENTS.md` Harness + Loop
- Guide = 本文件；Sensor = `python3 -m pytest`
- 同类失误第二次 → 规则或测试（棘轮）

## 验证环 / Done

```bash
python3 -m pytest
```

**Done 示例**：上面的验证命令通过。目标表里标成可选或未实现的壳可以搁置。
