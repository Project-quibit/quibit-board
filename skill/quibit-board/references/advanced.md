# 高级功能说明与提议话术

基础功能只有两份 skill（project-manual、git-collab），始终可用。下面这些是高级功能：会收集数据、上传到协调服务，或者干预 agent 的操作。每项默认关闭，逐项开启，没有一键全开。

**两种用法。** 自己能把控全局的组合（较强的模型、熟悉项目的操作员）通常只用基础功能就够；需要工具帮忙兜底的组合（较弱的模型、接手陌生项目、深夜疲劳）适合临时开几项高级功能，能力上来了再关。这是匹配，不是评价。

## 怎么提议

1. 一次只提一项，先说明为什么现在有用。
2. 调 `feature_manage`（`action=enable, name=<名>`，不带 `confirmed`），把返回的 `proposal` 讲给操作员听：会做什么、数据存哪、谁能看到、怎么关闭、依赖。
3. 操作员答应后，再调 `feature_manage`（`action=enable, name=<名>, confirmed=true`）或执行 `pb feature enable <名> --yes`。没答应就不开，也不换个说法再劝。
4. `feature_manage` 的 `list` 核对状态。依赖没开时先按同样步骤开依赖。
5. 关闭随时可以：`pb feature disable <名>`，依赖它的功能随之关闭，结果里会列出。

话术示例：「这个项目有三个人同时在改 src/net，开启『步同步』后，每一步的意图、文件路径和增删行数会上传到协调服务，同一区域的协作者和大屏能看到；开启前本机已记录的步也会一起上传；随时可以 pb feature disable sync 关闭。同意的话告诉我一声，我来开。」

## 功能清单

| 名字 | 功能 | 依赖 | 状态 |
|---|---|---|---|
| `sync` | 步同步：意图、文件路径、增删行数上传；租约提醒 `also_editing` | — | 可用 |
| `secretscan` | 上传前扫描疑似密钥，命中只同步元数据；随 `sync` 默认开启，可单独关 | sync | 可用 |
| `negotiate` | 冲突单协商 `conflict_negotiate` | sync | 可用 |
| `tasks` | 任务板 `task_update` | sync | 可用 |
| `area_guard` | 工作区越界拦截；关闭时只提醒 | sync | 可用 |
| `probe` | 运行时探测，大屏按实际调用画线 | sync | 可用 |
| `rules` | 规则强度档 | — | 设计阶段 |
| `raw_log` | 本机原始指令记录 | — | 设计阶段 |
| `cards` | 经验卡 | raw_log | 设计阶段 |
| `failure_tags` | 失败自动标注 | raw_log | 设计阶段 |
| `learning` | 学习模式 | — | 设计阶段 |
| `profile` | 操作员画像 | — | 设计阶段 |

设计阶段的功能 `request` 会返回 `design_stage`，告诉操作员还没提供即可。

## 步同步关着时

`intent_declare`、`step_commit` 照常可用，只在本机记录和协调同机的多个 agent；`status` 的连接状态显示 `sync_off`。

## 运行时探测（probe）

大屏可以按项目实际运行时模块之间的调用画线（线宽是调用次数，越亮越活跃）。加探测代码前先告诉操作员要改哪些文件；探测输出只放在调试构建或开关后面，发行版里关掉。

- Python 项目：`pb probe python -- 入口脚本 参数…`，自动记录仓库内不同文件之间的调用，跑完上报。
- 其他语言：在模块调用边界输出一行 `PBPROBE 调用方文件 被调用文件 [次数]`（路径相对仓库根），写进日志文件；运行时开着 `pb probe watch 日志文件`，每 10 秒上报新内容；跑完一次性上报用 `pb probe push 日志文件`。
  - Squirrel：`print($"PBPROBE scripts/a.nut scripts/b.nut\n")`
  - Lua：`print("PBPROBE scripts/a.lua scripts/b.lua")`
  - C/C++：`fprintf(probe_log, "PBPROBE src/a.cpp src/b.cpp %d\n", n);`
  - JavaScript：`console.log("PBPROBE src/a.js src/b.js")`

## 同步方式和 GitHub 协调

团队管理员可在账户面板选择本站同步、只同步手册或 GitHub 协调。GitHub 协调模式下，用 `git fetch` 对照双方提交，本地验证合并，冲突按冲突单流程处理，撤销用 `git revert`；推送和开 PR 按 git-collab 先征得操作员同意。CLI/MCP 的 link 只登记团队关联。

## 粘贴接入的细节

大屏复制的指令里有 `pb init --pair <匹配号>`：复用同机默认浏览器的登录会话，不需要邮箱。匹配号、私钥、登录 Cookie 只留在本机，不写进意图或日志。旧指令可用不带匹配号的 `--pair`，让操作员在网页核对设备。配对只授予当前区域的设备访问权；旧项目此前的改动要不要补传，先问操作员。
