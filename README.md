# Quibit Board · 逑比德协作板

多台机器上的 AI 同时修改一个 Git 项目时，协作板记录每一步的意图和文件范围，提示协作者哪里正在改动，哪些修改涉及同一行。代码仍由团队自己的 Git 远端同步。

本仓库只公开[逑比德](https://quibit.work/board)协作板功能区的工作代码，公开版可能落后官网 1–3 个版本。
采用**源码公开（source-available）**许可。个人及其他非商业用途免费，商用需购买许可。参见[许可声明](LICENSE.md)和[第三方清单](THIRD_PARTY_NOTICES.md)。

## 大屏演示

[Live Demo · 免登录体验逑比德协作板](https://quibit.work/board/demo)。操作仅在当前标签页生效，刷新即可重置。无需连接真实仓库。

离线体验可用浏览器直接打开 [dashboard/index.html](dashboard/index.html)。点击模式按钮切换代码模块、手册条目和 Git 树。
示例来自 EasyVtuberStudio。成员、任务、测试结果和网页编辑均为本地模拟，未接入下方的协调服务，不向示例仓库提交改动。

## 连接 quibit.work 公测

1. 在 [quibit.work](https://quibit.work) 用邮箱登录，打开右上角账户面板，在「逑比德协作板」里点「＋」新建团队，或输入邀请码加入。
2. 下载 [Releases](https://github.com/liketocood345/quibit-board/releases) 里的客户端压缩包，解压后安装依赖：

       python -m pip install -r requirements.txt

3. 在你的项目目录运行面板上给出的命令（区域 ID 以面板为准）：

       python -m pb init --server wss://quibit.work/pbg --region <区域> --name my-laptop

4. 把输出的公钥粘到面板「接入本机」里登记，然后照常使用 `python -m pb status`、`declare`、`commit` 等命令，或用 `python -m pb mcp` 接入 agent 工具。

团队的实时大屏尚未接入，公测期间先用 Live Demo 体验大屏交互。

## 本地试用同步层

需要 Python 3.10 和 Git。下列命令在本仓库根目录运行，建议使用独立的 Python 虚拟环境。
先创建一个本地协作区并启动服务。

    python -m pip install -r requirements.txt
    python -m pbserver admin --db board.db region-create demo --org team1 --tier free
    python -m pbserver admin --db board.db member-add team1 alice
    python -m pbserver serve --db board.db --port 8765

在另一个终端用同一环境注册客户端。以下示例在当前克隆中试用，使用 SHA-1 格式的 Git 仓库。

    python -m pb init --server ws://127.0.0.1:8765/pbg --region demo --name my-laptop

将下一行中的 PUBKEY 替换为上一步打印的公钥十六进制字符串。保管好私钥，勿提交到 Git。

    python -m pbserver admin --db board.db enroll PUBKEY --account alice --name my-laptop
    python -m pb status
    python -m pb stop

## 代码与测试

| 目录 | 内容 |
|---|---|
| [pb](pb/) | 轻量客户端、守护进程、CLI 和 MCP |
| [pbcore](pbcore/) | 编码、签名、限流与协议 |
| [pbserver](pbserver/) | WebSocket 协调服务和 SQLite 存储 |
| [skill](skill/quibit-board/SKILL.md) | AI 协作步骤 |
| [design](design/总览.md) | 同步层的模块接口和实现范围 |
| [tests](tests/) | 单元测试和多机模拟 |

运行测试时安装测试依赖。

    python -m pip install -r requirements-dev.txt
    python -m pytest
