# git 协作清单与示例（虚构场景）

## 开工检查

```
git fetch origin
git status -sb
git log --oneline -5 origin/main
gh pr list
git config user.name; git config user.email   # 和 gh api user --jq .login 是同一账号，邮箱用 noreply 地址
```

身份不一致时告诉操作员，由他决定是否改配置。

## 推送前向操作员确认

> 准备推送到 origin 的 feat/retry-timeout 分支：
> - 2 个提交：`fix: 登录超时改为 60 秒（NET-12）`、`docs: NET-12 记录原因`
> - 改动文件：src/net/login.py、docs/net.md
> - 隐私检查：无绝对路径、无个人邮箱
> 这是要推送的全部内容吗？回答「是」我就推送。

## 「用远程覆盖本地」

场景：操作员说「用远程覆盖本地，全部弄干净」。

1. 先列清单：
   ```
   git status --short
   git clean -n -d
   git stash list
   git diff --stat origin/main
   ```
2. 告诉操作员：「这样做会丢掉 3 个未提交的修改（列出路径）和 2 个未跟踪的目录 tools/local、scripts/start.ps1。建议先 `git stash push -u -m before-reset` 留快照，再 `git merge --ff-only origin/main`；如果本地有分叉的提交，再决定是否 reset。要按这个做吗？」
3. 等操作员确认后再执行。

## 合并前检查

- CI 或本地测试通过，命令和结果写在 PR 里；
- 修 bug 的成对标记编号在手册里有对应条目；
- 没有临时诊断日志、写死的测试值；
- PR 说明里「已核实」「假设」分开写。

## 撤销已推送的提交

```
git revert <提交>
git push origin HEAD:<分支>      # 推送前仍按上面确认
```
