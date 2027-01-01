# Mac Inference Recipes

Apple Silicon 本地推理配方与实测。每个模型都有独立的安装说明、启动脚本和测试数据。

| 模型与部署 | 推理方案 | M5 Pro · 48 GB 实测 | 数据与复现 |
| --- | --- | --- | --- |
| [Qwen4-35B-A3B](models/qwen4-35b-a3b/) | Hybrid Q4 MLX · Splash 1.8.2 · IncoAI DFlash2 | 单路 Decode 112.5 tok/s | [推测解码与量化对照](models/qwen4-35b-a3b/benchmarks/) |
| [MiniCPM-o 5.5](models/minicpm-o-5.5/) | 官方 Q4_K_M · llama.cpp-omni · Metal | 纯文本 Decode 74.44 tok/s，开启工具调用后双工提交延迟 P95 为 759 ms | [多模态与工具调用实测](models/minicpm-o-5.5/benchmarks/) |

点击模型名查看安装步骤，在对应的模型目录内运行命令。两组测试的输入长度和生成方式不同，具体条件见各自的实测说明。

自有代码采用 [Apache-2.0](LICENSE)。模型权重、引擎及其他第三方组件的许可见各模型目录。
