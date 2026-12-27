# Quibit Board · 逑比德协作板

多台机器上的 AI 同时修改一个 Git 项目时，协作板记录每一步的意图和文件范围，提示协作者哪里正在改动，哪些修改涉及同一行。代码仍由团队自己的 Git 远端同步。

本仓库只公开[逑比德](https://quibit.work/board)协作板功能区的工作代码，公开版可能落后官网 1–3 个版本。
采用**源码公开（source-available）**许可。个人及其他非商业用途免费，商用需购买许可。参见[许可声明](LICENSE.md)和[第三方清单](THIRD_PARTY_NOTICES.md)。

## 大屏演示

[Live Demo · 免登录体验逑比德协作板](https://quibit.work/board/demo)。操作仅在当前标签页生效，刷新即可重置。无需连接真实仓库。

离线体验可用浏览器直接打开 [dashboard/index.html](dashboard/index.html)。点击模式按钮切换代码模块、手册条目和 Git 树。
示例来自 EasyVtuberStudio。成员、任务、测试结果和网页编辑均为本地模拟，未接入下方的协调服务，不向示例仓库提交改动。

## 基础功能和高级功能

- **基础功能**只有两份 skill，始终可用，不收集数据、不干预 agent：[project-manual](skill/project-manual/SKILL.md)（怎么规范地写设计手册）、[git-collab](skill/git-collab/SKILL.md)（怎么规范地用 git 协作）。
- **高级功能**是 pb 客户端里会上传数据或干预操作的部分：步同步、冲突单协商、任务板、工作区越界拦截、运行时探测等。每项默认关闭、逐项开启：agent 先把这项功能收集什么、数据去哪、谁看得到讲清楚，你答应后它才开启（`pb feature enable <名>`）；`pb feature list` 查看，`pb feature disable <名>` 随时关闭。说明见 [advanced.md](skill/quibit-board/references/advanced.md)。
- **逑比德学术板**（高级功能 `thesis`）：由你自己的 agent 把研究课题画成命题白板。运行 `pb thesis enable` 开启，会先问是否应用 skill、板存在服务器还是只在本机。提交（`push`）和刷新（`pull`）都只在你要求时做一次。每个团队免费 99 MB，超出部分 32 积分/GB·月，从团队资金池扣，没用满的顺延。白板可在平铺和立体之间切换，文献树按期刊影响力着色。随带的 skill 还管检验和写稿：命题循环、系统综述、引文核查、多语种文献检索、矛盾与差错处理、研究指挥中心，都在你本机运行，过程数据不上传。
- **ComfyUI 工作流**（高级功能 `comfy`）：用 diff 脚本构建和调整工作流，检查后签名打包，需要时存到团队服务器并在网页上看节点图。`pb feature enable comfy` 开启。
- **算力调度 Agent**（`python -m pbcompute`，在算力机上运行）：把工作流分给多台装了 ComfyUI 的机器，按自己积累的耗时和出错记录选机器。协调服务只转交签名请求，不参与计算。用 `pb comfy run` 发起；结果文件经服务器短期转交（72 小时，只有发起人能取），用 `pb comfy fetch` 或网页下载。目前只用模拟的 ComfyUI 测过。
- 自己能把控全局的组合通常只用基础功能就够；需要工具帮忙兜底的组合可以临时开几项高级功能，用不上了再关。
- 点对点协作（`p2p`）只在你主动要求时开启，启用后你会向你的协作者暴露真实 IP。开启后改动直接在协作者之间同步，服务器只帮忙牵线；还可以用 `pb p2p server off` 关闭与服务器的数据交换，全员都关时服务器不再提供手册备份、git 服务和实时大屏。
- 开和关：`pb off` 禁用整个客户端：停掉这台电脑上所有守护进程，命令和 agent 工具都不再连服务器，高级 skill（quibit-board）从 agent 的 skill 目录里收起来；两份基础 skill 不动。`pb on` 启用并把 skill 放回原处，`pb power` 查看。
- 更新：自动更新默认关闭：每天最多查一次 GitHub Releases，有新版只提醒，你说「更新」后才运行 `pb update apply client`。想自动更新就 `pb update auto on`，之后有新版会在空闲时安装并重启；0.75 及以前装的客户端保持原来的设置，用 `pb update auto off` 关闭。两种方式都会核对哈希和发布签名，旧版先备份，`pb update rollback` 可回退。skill 不自动更新，你说「更新」后 agent 才运行 `pb update apply skill|advanced --into <目录>`。从 git 克隆运行的客户端不自动更新，用 `git pull`。

## 连接 quibit.work 公测

逑比德协作板是一个多人 AI 编程、多人 vibe coding 协作工具：多个 AI agent 同时改一个仓库，实时大屏上看得到谁在改哪个模块。

最省事的做法是把下面这句话交给你的 AI agent，由它替你完成登录、登记本机和接入：

> 从 https://github.com/Project-quibit/quibit-board 下载 pb 客户端，先阅读 skill 目录下 project-manual、git-collab、quibit-board 三份 SKILL.md，然后替我登录 quibit.work 并接入团队；要开启步同步等高级功能时先向我说明，由我确认。

手动操作：

1. 下载 [Releases](https://github.com/Project-quibit/quibit-board/releases) 里的客户端压缩包，解压后安装依赖：

       python -m pip install -r requirements.txt

2. 登录官网。客户端会告诉你从自己的邮箱向哪个地址发一封什么主题的邮件；发出后自动完成登录，并登记本机。登录 30 天有效。

       python -m pb login you@example.com

3. 建队或入队，查看团队和区域 ID：

       python -m pb team create 我的团队
       python -m pb team join <邀请码>
       python -m pb team list

4. 在项目目录接入团队的区域：

       python -m pb init --server wss://quibit.work/pbg --region <区域> --name my-laptop

5. 开启步同步（高级功能，默认关闭）。用 agent 时，它会先讲清楚会上传什么，你在对话里答应即可；自己敲命令时：

       python -m pb feature enable sync

6. 照常使用 `python -m pb status`、`declare`、`commit`，或用 `python -m pb mcp` 接入 agent 工具（MCP 工具 `web_login`、`team_manage` 对应上面的登录和团队命令）。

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
| [pbcompute](pbcompute/) | 算力调度 Agent：调度端和节点端 |
| [skill](skill/) | 基础 skill：project-manual、git-collab；高级：quibit-board（pb 工具用法）、thesis-board（学术板，随学术板功能应用） |
| [design](design/总览.md) | 同步层的模块接口和实现范围 |
| [tests](tests/) | 单元测试和多机模拟 |

运行测试时安装测试依赖。

    python -m pip install -r requirements-dev.txt
    python -m pytest

## 2026-12-18 同步更新

协作者的文本改动按同步方式写进本地（`pb sync mode`，2026-12-20 起）：审查强同步（默认，agent 看过内容再应用）、无条件强同步（直接写入）、手动同步（`pb sync now` 时才同步）。加入前请确认信任团队，保留独立备份。改动可能涉及脚本和项目指令，签名只能确认来源。改到同一行时以较新的版本为准，被覆盖的本地内容有本机备份。二进制、超限或疑似含密钥的内容可能仅有元数据。

管理员可在账户面板选择本站同步、只同步手册或 GitHub 协调。后两种仅传手册正文，管理员可在仓库根目录的 `.pb/manual` 每行追加一个 glob，重连生效。GitHub 操作遵循 [git 协作建议](skill/git-collab/SKILL.md)，另附 [项目手册规范](skill/project-manual/SKILL.md)。
