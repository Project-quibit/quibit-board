# Quibit Board · 逑比德协作板

多台机器上的 AI 同时修改一个 Git 项目时，协作板记录每一步的意图和文件范围，提示协作者哪里正在改动，哪些修改涉及同一行。代码仍由团队自己的 Git 远端同步。

本仓库只公开[逑比德](https://quibit.work/board)协作板功能区的工作代码，公开版可能落后官网 1–3 个版本。
采用**源码公开（source-available）**许可。个人及其他非商业用途免费，商用需购买许可。参见[许可声明](LICENSE.md)和[第三方清单](THIRD_PARTY_NOTICES.md)。

## 大屏演示

[Live Demo · 免登录体验逑比德协作板](https://quibit.work/board/demo)。操作仅在当前标签页生效，刷新即可重置。无需连接真实仓库。

离线体验可用浏览器直接打开 [dashboard/index.html](dashboard/index.html)。点击模式按钮切换代码模块、手册条目和 Git 树。
示例来自 EasyVtuberStudio。成员、任务、测试结果和网页编辑均为本地模拟，未接入下方的协调服务，不向示例仓库提交改动。

## 连接 quibit.work 公测

逑比德协作板是一个多人 AI 编程、多人 vibe coding 协作工具：多个 AI agent 同时改一个仓库，实时大屏上看得到谁在改哪个模块。

最省事的做法是把下面这句话交给你的 AI agent，由它替你完成登录、登记本机和接入：

> 从 https://github.com/liketocood345/quibit-board 下载 pb 客户端，先阅读 skill/quibit-board/SKILL.md，然后替我登录 quibit.work 并接入团队。

手动操作：

1. 下载 [Releases](https://github.com/liketocood345/quibit-board/releases) 里的客户端压缩包，解压后安装依赖：

       python -m pip install -r requirements.txt

2. 登录官网。客户端会告诉你从自己的邮箱向哪个地址发一封什么主题的邮件；发出后自动完成登录，并登记本机。登录 30 天有效。

       python -m pb login you@example.com

3. 建队或入队，查看团队和区域 ID：

       python -m pb team create 我的团队
       python -m pb team join <邀请码>
       python -m pb team list

4. 在项目目录接入团队的区域：

       python -m pb init --server wss://quibit.work/pbg --region <区域> --name my-laptop

5. 照常使用 `python -m pb status`、`declare`、`commit`，或用 `python -m pb mcp` 接入 agent 工具（MCP 工具 `web_login`、`team_manage` 对应上面的登录和团队命令）。

其他团队命令：`pb team invite <团队 ID>` 生成邀请码；`pb team leave <团队 ID>` 退出团队，24 小时内可用原邀请码回来一次；`pb team link <团队 ID>` 给出 GitHub 安装链接，装在哪里就关联哪里（也可加 `--repo owner/仓库` 或 `--org 组织` 指定）。

接入已有项目：在大屏点「复制给 agent」，把指令粘贴给 agent，它会执行 `pb init ... --pair <匹配号>`，用本机已登录的浏览器完成登记，不用填邮箱。父目录下并列 `code/`、`docs/` 两个仓库时，在父目录执行。

公开仓（上游 / 资源仓）：`pb team link <团队 ID> --public <网址>` 关联 Hugging Face、GitHub、GitLab 的公开仓库；`pb upstream status|sync|rollback <网址> --into <目录>` 把它同步进项目，新的覆盖旧的，被覆盖的旧版存进 `refs/pb/upstream/<名>` 的备份提交，可以回滚。Hugging Face 需要 `python -m pip install huggingface_hub`。

在官网账户面板点团队名即可打开团队的实时大屏（第一版只读）。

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

## 2026-12-18 同步更新

所有档位都可在步与步之间用 `pb pull` 或 `sync_pull` 写入已验签的文本改动。加入前请确认信任团队，保留独立备份。拉取可能修改脚本和项目指令。签名只能确认来源。遇到重叠变更会保留本地文件，查看 changes 和冲突单。二进制、超限或疑似含密钥的内容可能仅有元数据。

管理员可在账户面板选择本站同步、只同步手册或 GitHub 协调。后两种仅传手册正文，管理员可在仓库根目录的 `.pb/manual` 每行追加一个 glob，重连生效。GitHub 操作遵循 [协作指南](skill/quibit-board/SKILL.md)，另附 [项目手册整理指南](skill/project-manual/SKILL.md)。
