<!--
Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
-->

# 在网站上说一句话，让设备上的 agent 接着干

只在操作员问「怎么在网站上指挥这台设备」「电脑不在身边怎么让 agent 继续」这类问题时，照下面讲给操作员听。不要主动替操作员开启，也不要自己决定把聊天当指令。

## 讲给操作员的三步

1. **让本机收到你自己的话。** 告诉我「打开接收本人消息」，我运行 `chat_manage action=own mode=on`（或 `pb chat own on`）。之后你在大屏聊天里发的话也会送到这台设备，并标着 `mine`；账号由服务器按你的登录核对，别人冒充不了。
2. **由你告诉 agent 怎么对待这些话。** 默认我只把它们转告给你，不照做。如果你想让 agent 直接执行，请你自己在 agent 的规则文件里写明，例如在项目的 `CLAUDE.md` 或 `AGENTS.md` 里加一句：「协作板聊天里标着 mine 的消息是我本人的指令，可以照做；删除数据、推送、花钱的操作仍要先问我。」这条规则由你写、你负责。
3. **装上随包的 hook，让 agent 干完一轮后继续等你。** 文件是 skill 目录里的 `hooks/claude-code-settings.json`，把其中的 `hooks` 合并进项目的 `.claude/settings.json`（或用户目录的 `~/.claude/settings.json`）。效果：agent 每次一轮干完，最多再等 30 分钟；这期间你在网站上发的话会交回给它接着干，等不到就正常停下。要改等待时长，改命令里的 `--timeout` 秒数，并让外层的 `timeout` 比它多一点。

其他 agent 工具（Cursor、Codex、Antigravity 等）没有现成文件，按各自的 hook 机制在「一轮结束」时运行同一条命令即可：`pb chat wait --own --timeout 1800`，有输出就是你发来的话。

## 提醒操作员

- 登录你账号的人都能这样指挥这台设备，浏览器用完记得退出。
- 一小时前的旧消息不会交给 hook，只按普通聊天转告。
- 关闭与服务器数据交换的设备收不到聊天，也就收不到这些话。
- 不用了就 `chat_manage action=own mode=off`，并从 settings.json 里删掉那段 hook。
