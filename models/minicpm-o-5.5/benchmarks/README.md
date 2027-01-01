# MiniCPM-o 5.5 · anionex 的 Mac 实测与复现

[推理优化与部署](../README.md) · [逐题答案和阶段 token](results/m5-pro-48gb/summary.csv) · [分组汇总](results/m5-pro-48gb/aggregates.csv) · [逐帧与发声数据](results/m5-pro-48gb/measurements.json) · [315 行提交延迟](results/m5-pro-48gb/units.csv) · [8 组配对](results/m5-pro-48gb/paired.csv)

## 工具开关如何影响实时性

每组复用同一份媒体输入。开关分别使用各自的提示词、解码协议和语音输出，因此这里比较实际使用体验。每边 8 场、142 个一秒输入单元。

| 计时口径 | 关闭工具 | 开启工具 |
| --- | ---: | ---: |
| 语音决策 P95 | 492 ms | 491 ms |
| 整帧提交 P95 | 492 ms | 729 ms |
| 发声帧输入至首包 PCM，P95 | 1,617 ms | 878 ms |
| 用户首句结束至首包 PCM，中位数 | 2.12 s | 1.30 s |
| TTS RTF | 1.028 | 0.790 |

这组回放里，开启工具后语音决策的 P95 基本持平，整帧提交多花了约 237 ms。收到第一段 PCM 的时间也受回复内容影响，模型有时会先说一句过渡语。PCM 包可能含前导静音，实际听到回答还会受播放器缓冲影响。

![8 组相同媒体输入的工具开关对照](../assets/paired.png)

## 加入官方 OmniLiveAct 用例

动态视频仅跑了开启工具的一组，计入下表。9 场共 173 个单元，其中 105 个有画面，68 个仅有音频。

| 统计 | FC 全组 |
| --- | ---: |
| 会话 Prefill / Decode 中位数 | 872.35 / 66.22 tok/s |
| 语音决策 P50 / P95 / P99 | 422 / 500 / 568 ms |
| 整帧提交 P50 / P95 / P99 / 最大值 | 468 / 759 / 824 / 956 ms |
| 单元缺失 / 提交超过 1 s | 0 / 0 |
| 发声帧输入至第一段 PCM，18 段，P50 / P95 | 670 / 909 ms |
| 用户首句结束至第一段 PCM，P50 / P95 | 1.34 / 1.99 s |
| TTS RTF / 端到端 RTF | 0.804 / 0.917 |
| 估算卡顿时长占比，初始缓冲 0 / 80 ms | 0.042% / 0% |
| 设备 GPU 利用率，按采样加权平均 / 峰值 | 43.5% / 100% |
| 引擎 RSS 峰值 | 24.57 GiB |

![双工输入延迟分布](../assets/latency.png)

### 数据口径与局限

- 计时从客户端发送对应单元开始，分别记录听说决策与整帧提交。按原始观测值合并后线性插值取分位数。语音 RTF 为对应处理耗时除以生成音频时长。卡顿根据 PCM 到达时间模拟，未测真实扬声器。
- 双工 Prefill 使用每帧最后一批输入到同步点的耗时。纯文本 `long` 使用输入 KV 位置数和原生请求到首个采样 token 的时间。该题输入 44 个 token，采样 191 个，答案重编码 190 个。客户端 TTFT 342.83 ms。每题的 `prefill_scope` 见逐题 CSV。
- 开启工具的自动检查通过 8/9。5 次预期调用全部命中，找零题又正确调用了一次计算器，严格规则把这次额外调用判为失败。关闭工具的时钟题给出错误日期，宽松关键词规则未发现。两张数字卡读数正确，均未遵循只输出数字的要求。
- 讲故事时插话，用户开始说话到模型转为倾听，关闭和开启工具分别为 3.25 s、2.23 s，各一次。手动按钮停止播放另走本地路径。本组为短会话回放，未覆盖长时间持续通话。
- [独立构建复测](results/m5-pro-48gb/smoke-pressure.csv)单独保留。首次启动时系统进入内存警告且 swap 增长约 3.36 GiB，保护逻辑终止了加载。重试后 4 项功能检查通过，内存压力最高仍为 2，`math-fc` 提交 P95 为 1,477 ms，完整基准同题为 681 ms。两次运行环境不同，复测未计入上表。

## 自己运行

以下命令从模型目录执行。只核对发布数据需要 Python 3.10 或更新版本，无需安装模型。

```sh
python3 benchmarks/verify.py
```

重新推理需先按[模型说明](../README.md)安装，另需 FFmpeg 和 macOS 中文语音 Tingting，可用 `say -v '?' | grep Tingting` 检查。首次准备会从 Hugging Face 拉取固定版本的 tokenizer 与 [OmniLiveAct 样例](inputs/omniliveact.json)，逐个核对 SHA-256。使用 macOS 语音生成[固定台词](inputs/utterances.json)，图像和文本题在 [inputs](inputs/)。

```sh
./stop.sh
./benchmark.sh --suite smoke
./benchmark.sh --suite all
```

`smoke` 覆盖文本、读图、思考和音视频计算器。`all` 运行全部 22 个用例。每次自动启停独立引擎和网关，日志、逐帧记录、输出音频及 CSV 位于 `benchmarks/runs/<UTC时间>/`。先查看输入哈希提示和 `suite/summary.csv` 的 `ok`、`timing_valid`、`semantic_check`。若系统语音或媒体编码版本改变了[请求哈希](inputs/request-hashes.json)，请分组报告。时钟结果也会随运行时间变化。

[用例与开关](casebook.py) · [回放](replay.py) · [评分](scoring.py) · [分组统计](aggregate.py) · [原始数据复算](verify.py)
