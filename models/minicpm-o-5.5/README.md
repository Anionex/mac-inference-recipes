# MiniCPM-o 5.5 在 Apple Silicon 上的全双工推理

[全部配方](../../README.md) · [实测与复测](benchmarks/) · [引擎和 WebUI](docs/) · [混合精度实验](quantization/)

用 OpenBMB 的 Q4_K_M 权重和 llama.cpp-omni Metal 后端，在 Mac 上运行语音通话、摄像头、屏幕共享、主动提醒和原生工具调用。单轮模式可测文本、图片和思考。安装后推理走本机回环地址，一次只开一个会话。

## 实测速览

MacBook Pro，M5 Pro，16 核 GPU，48 GiB 统一内存。完整回放包含 5 次单轮请求和 17 次全双工会话。表中延迟在本机网关测量。

| 工作负载 | 结果 |
| --- | --- |
| 纯文本 `long`，44 个输入 token，191 个采样 token | Prefill **194.40 tok/s**，Decode **74.44 tok/s**，TTFT **343 ms** |
| 开启工具调用，9 次会话，173 个一秒输入单元 | 提交延迟 P50 / P95 / P99 为 **468 / 759 / 824 ms**，最长 956 ms |
| 同组 18 段发声 | 从发声帧提交输入到收到首包 PCM，P50 **670 ms**，P95 **909 ms** |
| 同组按用户首句说完计时 | 到首包 PCM，P50 **1.34 s**，P95 **1.99 s** |
| 工具调用 | 5 次预期调用全部命中，另有 1 次额外计算，6 次调用均执行成功 |
| 全部双工会话 | 315 个输入单元，0 缺失，引擎进程 RSS 峰值 **24.72 GiB** |

RSS 是本轮进程采样值，系统和其他应用还需要内存。[查看逐题答案、慢帧、失败项及内存压力下的复测](benchmarks/)。

## 安装

使用原生 arm64 终端。需要 Xcode Command Line Tools、Git、uv、CMake、Ninja、Node.js 24 或更高版本、npm 和 curl。首次安装需联网。10 个模型文件约 24.66 GB，另需为源码、构建目录和系统交换空间留余量。

```sh
git clone https://github.com/Anionex/mac-inference-recipes.git
cd mac-inference-recipes/models/minicpm-o-5.5
./install.sh
./start.sh
```

默认从 [Hugging Face](https://huggingface.co/openbmb/MiniCPM-o-5_5-gguf/tree/2810853ee0c17509c3d4f8d58de1b2d7e77bbea9) 下载权重。选用 ModelScope 时将安装命令换为 `MODEL_SOURCE=modelscope ./install.sh`。已有权重可按[文件清单](models/weights.json)放入本目录的 `models/`，保留子目录。安装脚本会校验大小与 SHA-256，复用匹配的文件。

打开 [本地 WebUI](http://127.0.0.1:9529/)，推荐 Chrome。按需允许麦克风、摄像头和屏幕录制。安装后也可双击 `启动.command`、`状态.command` 和 `停止.command`。

```sh
./manage.sh status
./stop.sh
```

## 试一试

- **工具调用**　开启工具后说“请用计算器算十七乘以二十三”。检查调用记录和返回值 391。内置计算器与本机时钟，可在会话前关闭工具。
- **主动提醒和打断**　共享窗口后说“红色圆形出现时提醒我”。说话可自然打断，也可以点击打断。自然打断有时需要几秒，见[回放记录](benchmarks/)。
- **屏幕小字**　点击“框选精读”，圈住文字和少量上下文，再点“开始精读”。下一帧起只发选区 PNG，声音保留。选区固定在画面上，滚动后需要重新框选。点“恢复全屏”退出。
- **后台通话**　切换标签或最小化时页面会尝试恢复暂停的音频。若无声，查看“实时性能”里的最近通话事件和发帧数。刷新、关闭页面或浏览器丢弃标签会结束当前会话。关闭页面后模型仍占用内存，执行 `./stop.sh` 可释放。

## 复测

只看现有数据可在本目录执行 `python3 benchmarks/verify.py`。重新跑模型前先停止服务，再按[测试说明](benchmarks/)准备语音和样例。
