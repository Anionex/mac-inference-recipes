# Qwen4-35B-A3B · anionex 的 Mac 实测与复现

[推理优化与部署](../README.md) · [实验设计和分析](../docs/index.md)

在 48 GiB M5 Pro 上，两次实验分别改变引擎版本和草稿模型。每次实验都用自己的对照组。吞吐按累计 token 数除以累计耗时计算。

| 变更 | 单路 Decode，tok/s | 请求明细 |
| --- | ---: | --- |
| Splash 1.7.7 → 1.8.2，固定 RadixArk 草稿 | 97.2 → 104.7 | [版本 A/B](../evaluations/splash-1.8.2-ab.csv) |
| RadixArk → IncoAI 草稿，固定 Splash 1.8.2 | 102.4 → 112.5 | [草稿 A/B](../evaluations/splash-1.8.2-draft-ab.csv) |

原始数据沿用现有脚本读取的路径。[量化评估](../evaluations/quantization/README.md) · [1M 上下文](../evaluations/1m-context.md) · [KV 布局](../evaluations/kv-layout-128k.csv) · [Engram 常驻](../evaluations/engram-residency.csv)

在模型目录执行 `python3 docs/verify.py` 可用标准库复算 docs 中的四项实验。
