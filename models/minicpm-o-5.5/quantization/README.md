# 为什么保留官方 Q4_K_M

[推理优化与部署](../README.md) · [10 个 GGUF 文件](../models/weights.json) · [2,620 个张量](layers.csv) · [逐张量精度](precision.csv)

默认采用 [OpenBMB Apple Silicon 示例](https://github.com/OpenBMB/llama.cpp-omni/blob/7908efa44f05ed5c2619e0386f8d86e3f8bfccb4/docs/SKILL.md) 的 Q4_K_M。主干 733 个张量中，371 个为 Q4_K、61 个为 Q6_K、301 个为 F32。路由和归一化保留 F32，输出头为 Q6_K。视觉、音频、语音和投影器混用 F16 与 F32，token2wav 组件保留 F32。

## 校准与消融

1. 用[固定语料](fixtures.json)的两段文本记录归一化激活，分别从 189 和 215 个 token 中取 96 行。独立 166 token 对话另取 64 行复核误差。
2. 在 [BF16 来源](https://huggingface.co/openbmb/MiniCPM-o-5_5/tree/34ee18cb3b8aa669e401bb21311d606e22bf51d1)抽取对应矩阵和专家切片。每层按实际路由选一个[高频专家](expert-ids.json)，合计只覆盖校准路由位置的 4.61%。
3. 分别测量 120 个共享专家投影、120 个路由专家投影、20 个 K/V 和 60 个递归门投影。[敏感度表](sensitivity.csv)记录量化引入的归一化均方误差。按 Q4_K 与 Q6_K 的误差差额排序，在同族同尺寸的矩阵间交换位宽，并对照反向交换与按激活加权的编码。[候选配置](recipes.json)
4. [九个文本候选和官方权重](comparison.csv)在 [16 道保留题](holdout.csv)上均命中 12 道。局部误差变化未带来整题命中数的提升。另做一次[音视频配对](native-pair.csv)，官方和 `av_attention` 都正确调用计算器并回答 391。单次配对不足以确认稳定提速。

本目录发布校准输入、配置和实验结果。安装器只取官方版本，未打包实验权重和 BF16 缓存。
