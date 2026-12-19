# 第三方清单

## A. 随大屏分发的示例

[EasyVtuberStudio](https://github.com/liketocood345/EasyVtuberStudio/tree/e8f26ef52077e430e823381bc7aaacf4bfbc80f6)
及其 [HF 桶](https://huggingface.co/buckets/liketocode789/EasyVtuberStudio)提供示例。
dashboard 下的 repo-data.js、manual-data.js、modules-data.js 及 tools/hf_bucket_tree.json 包含文件清单、文档及代码节选、提交信息和文件大小。
节选有截断和路径脱敏，成员与测试结果为模拟数据。未分发权重、可执行程序或完整项目。

Copyright (c) 2024-2026 EasyVtuberStudio authors。其原创内容采用 BSD 3-Clause，THA4 上游源码适用 MIT。
各上游部分分别适用[该版本所附完整声明及许可原文](LICENSES/EasyVtuberStudio-LICENSE.txt)。

## B. 需另行安装的工具和库

本仓库不打包 Python、Git 或 Python 依赖。客户端通过独立进程调用 Git（GPL-2.0），Python 及其标准库由本机提供。大屏使用浏览器原生 API。

| Python 包 | 版本 | 用途 | 许可 | 原文 |
|---|---|---|---|---|
| [cryptography](https://pypi.org/project/cryptography/44.0.0/) | 44.0.0 | 运行 | Apache-2.0 OR BSD-3-Clause | [LICENSE](LICENSES/cryptography/LICENSE) · [LICENSE.APACHE](LICENSES/cryptography/LICENSE.APACHE) · [LICENSE.BSD](LICENSES/cryptography/LICENSE.BSD) |
| [cffi](https://pypi.org/project/cffi/2.0.0/) | 2.0.0 | 运行 | MIT | [AUTHORS](LICENSES/cffi/AUTHORS) · [LICENSE](LICENSES/cffi/LICENSE) |
| [pycparser](https://pypi.org/project/pycparser/3.0/) | 3.0 | 运行 | BSD-3-Clause | [LICENSE](LICENSES/pycparser/LICENSE) |
| [websockets](https://pypi.org/project/websockets/12.0/) | 12.0 | 运行 | BSD-3-Clause | [LICENSE](LICENSES/websockets/LICENSE) |
| [starlette](https://pypi.org/project/starlette/1.2.1/) | 1.2.1 | 运行 | BSD-3-Clause | [LICENSE.md](LICENSES/starlette/LICENSE.md) |
| [anyio](https://pypi.org/project/anyio/4.13.0/) | 4.13.0 | 运行 | MIT | [LICENSE](LICENSES/anyio/LICENSE) |
| [idna](https://pypi.org/project/idna/3.20/) | 3.20 | 运行 | BSD-3-Clause | [LICENSE.md](LICENSES/idna/LICENSE.md) |
| [exceptiongroup](https://pypi.org/project/exceptiongroup/1.3.1/) | 1.3.1 | 运行 | MIT | [LICENSE](LICENSES/exceptiongroup/LICENSE) |
| [uvicorn](https://pypi.org/project/uvicorn/0.49.0/) | 0.49.0 | 运行 | BSD-3-Clause | [LICENSE.md](LICENSES/uvicorn/LICENSE.md) |
| [h11](https://pypi.org/project/h11/0.16.0/) | 0.16.0 | 运行 | MIT | [LICENSE.txt](LICENSES/h11/LICENSE.txt) |
| [click](https://pypi.org/project/click/8.5.0/) | 8.5.0 | 运行 | BSD-3-Clause | [LICENSE.txt](LICENSES/click/LICENSE.txt) |
| [colorama](https://pypi.org/project/colorama/0.4.6/) | 0.4.6 | 运行 | BSD-3-Clause | [LICENSE.txt](LICENSES/colorama/LICENSE.txt) |
| [typing_extensions](https://pypi.org/project/typing_extensions/4.15.0/) | 4.15.0 | 运行 | PSF-2.0 | [LICENSE](LICENSES/typing_extensions/LICENSE) |
| [pytest](https://pypi.org/project/pytest/8.3.4/) | 8.3.4 | 测试 | MIT | [AUTHORS](LICENSES/pytest/AUTHORS) · [LICENSE](LICENSES/pytest/LICENSE) |
| [pluggy](https://pypi.org/project/pluggy/1.6.0/) | 1.6.0 | 测试 | MIT | [LICENSE](LICENSES/pluggy/LICENSE) |
| [iniconfig](https://pypi.org/project/iniconfig/2.3.0/) | 2.3.0 | 测试 | MIT | [LICENSE](LICENSES/iniconfig/LICENSE) |
| [packaging](https://pypi.org/project/packaging/26.2/) | 26.2 | 测试 | Apache-2.0 OR BSD-2-Clause | [LICENSE](LICENSES/packaging/LICENSE) · [LICENSE.APACHE](LICENSES/packaging/LICENSE.APACHE) · [LICENSE.BSD](LICENSES/packaging/LICENSE.BSD) |
| [tomli](https://pypi.org/project/tomli/2.4.1/) | 2.4.1 | 测试 | MIT | [LICENSE](LICENSES/tomli/LICENSE) |

## C. 设计参考

研究协作流程时参考了 MCP Agent Mail 的租约、GitButler 的多分支工作区、Jujutsu 的冲突记录和 Beads 的任务编号。本仓库没有分发这些项目的代码。

## 官网服务器上使用、不随客户端分发

- 语音转文字模型 SenseVoice Small（FunAudioLLM / FunASR，阿里巴巴集团），按 FunASR Model Open Source License Agreement 1.1 使用：https://github.com/FunAudioLLM/SenseVoice
- 语音识别引擎 sherpa-onnx（k2-fsa），Apache-2.0：https://github.com/k2-fsa/sherpa-onnx
