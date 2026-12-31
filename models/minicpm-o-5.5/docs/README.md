# 引擎、权重和本地服务

[返回模型首页](../README.md) · [实测口径](../benchmarks/)

## 版本与构建

| 组件 | 锁定版本与修改 |
| --- | --- |
| [OpenBMB/llama.cpp-omni](https://github.com/OpenBMB/llama.cpp-omni/tree/7908efa44f05ed5c2619e0386f8d86e3f8bfccb4) | [基线补丁](../patches/baseline-full.patch) · [修改后文件 SHA-256](../patches/baseline.json) · [上游许可](../patches/LLAMA-LICENSE) |
| [OpenBMB/MiniCPM-o-Demo](https://github.com/OpenBMB/MiniCPM-o-Demo/tree/1cd6e512756251bbb548564bae31547052ab6af6) | [前端补丁](../patches/demo.patch) · [新增组件和字体](../web/additions/) |
| [官方 GGUF](https://huggingface.co/openbmb/MiniCPM-o-5_5-gguf/tree/2810853ee0c17509c3d4f8d58de1b2d7e77bbea9) | [各文件来源与校验值](../models/weights.json) · [逐张量类型](../quantization/layers.csv) |

实测环境为 arm64、macOS 26.6、Apple clang 21.0、CMake 4.3.4、Ninja 1.13.2、Python 3.12.13、Node.js 26.8.1。源码和权重遵循上游许可。Noto Sans SC 随附 [OFL](../web/additions/app/playground/public/NotoSansSC-OFL.txt)。

[安装入口](../install.sh) 用 uv 建立本目录的 Python 环境。[源码准备脚本](../prepare_sources.py) 在 `src/` 检出固定提交，验证补丁并记录版本。遇到旧版或手工改过的源码，先检查并移走相应目录，保留需要的修改后再装。引擎按 [Release 构建参数](../build.sh) 启用 arm64、Accelerate 和内嵌 Metal。前端用上游锁文件执行 npm ci 并[构建静态资源](../web/build.sh)。

## 实测配置

```text
-ngl 99 -c 16384 -b 2048 -ub 512 -t 4 --seed 123
LLAMA_MOE_NO_OWN_ALLOC=1
OMNI_O5_WINDOW_MODE=capacity
OMNI_SLICE_CAP=9
```

- 映射已有权重，避免为 MoE 专家再分配一份大缓冲区。保留专家路由与模型精度，未启用 LES。使用基线内核，实验开关保持关闭。[服务配置](../runtime/profile.json)和[完整引擎参数](../runtime/engine.py)可对照查看。
- 回放音频为 16 kHz 单声道，输出 24 kHz PCM。双工每秒发送一个单元，音视频用例每单元配一帧。引擎允许的切片上限为 9，双工回放请求设置 `max_slice_nums=2`。切片将大图拆为局部输入，增加切片会提高视觉 token 数和处理耗时。
- 补丁处理工具调用的帧索引、单轮思考参数、打断边界和计时记录。后端由[引擎](../runtime/engine.py)、[网关](../runtime/gateway.py)、[静态页面服务](../web/serve.mjs)组成，默认仅监听 127.0.0.1 的 19095、8066、9529 端口。

## 排查

- 端口已被占用时，先检查是否有同一套服务在运行。要使用其他端口，可在停止服务后修改 `runtime/profile.json`。复测脚本另有 `--engine-port` 和 `--gateway-port`。
- 遇到内存压力时先退出其他大模型并等待系统恢复。可用 `sysctl kern.memorystatus_vm_pressure_level vm.swapusage` 查看压力和交换空间。启动过程与回放分别在 `.runtime/` 和 `benchmarks/runs/` 留下本地记录。
- 安装后可用 `.venv/bin/python fetch_models.py --check` 核对全部模型文件。模型、运行日志、浏览器会话、录音、编译产物和本机环境不进入 Git。
