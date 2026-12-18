# 设计 · 本地 git 层（PBL）

代码：`pb/gitlayer.py`（git 操作）、`pb/stepcap.py`（步的捕获）、`pb/chain.py`（影子链与发件箱）。对应 PBG-7。全部通过本机 git 命令行完成（PBL-3 的两个常驻进程也是 git 自己）。

## PBL-1 refs 命名空间
时间戳：2026-12-18 10:57（悉尼）

| 引用 | 第一版 |
|---|---|
| `refs/pb/<区域>/<机器>/wip` | 影子提交链，每批一个提交 |
| `refs/pb/<区域>/<机器>/acked` | 服务器已确认的最后一批对应的影子提交 |
| `refs/notes/pb` | 真实提交挂批区间 |
| `refs/pb/<区域>/mainline`、`conflict/*`、`review/*` | 未做（付费合并、待审区不在第一版） |

区域 ID 限定为 `[a-z0-9][a-z0-9_-]{0,63}`，保证能直接放进 ref 名。

## PBL-2 影子 index
时间戳：2026-12-18 10:57（悉尼）

1. 路径：`<git 目录>/pb/index-<区域>-<机器>`，所有影子操作都带 `GIT_INDEX_FILE` 环境变量指向它。git 给它加的锁是 `<该文件>.lock`，不会和用户的 `index.lock` 抢。
2. 首次建立：有 `HEAD` 时 `git read-tree HEAD`，否则 `git read-tree --empty`。之后用户的提交、切分支都不影响影子 index。
3. 声明过的文件用 `git update-index -z --index-info` 写入（模式、blob ID、路径），不经过 `git add`，所以不会顺手带上没声明的文件。
4. 未声明改动的全量扫描用 `git add -A`（遵守 `.gitignore`），见 PBL-7。

## PBL-3 blob 的计算与写入
时间戳：2026-12-18 10:57（悉尼）

`step.commit` 要立即返回（PBG-8-7），所以捕获时不为每个文件起 git 子进程：声明的文件交给一个常驻的 `git hash-object -w --stdin-paths` 进程写成 blob（按路径应用 autocrlf、clean 等过滤，保证 blob ID 与 `git add` 得到的一致，BH-2），读旧内容用一个常驻的 `git cat-file --batch` 进程，按 tree 对象逐层查路径。行数在 Python 里用 difflib 计算。`Git.write_blob` 另提供「Python 直接写松散对象」的路径，只用于不需要过滤的内容。

仓库的对象格式必须是 SHA-1（`git rev-parse --show-object-format`），SHA-256 仓库第一版拒绝初始化（简化点 PBL-9-1）。Rust 版对应 `gix` 的对象写入。

## PBL-4 影子提交
时间戳：2026-12-18 10:57（悉尼）

每次 flush：`update-index`（本窗口所有步的条目）→ `write-tree` 得到 tree T →（如到期）全量扫描 → `commit-tree T -p <上一个 wip>` → `update-ref <wip> <新提交> <旧提交>`（带旧值，防止并发写坏）。提交人固定为 `pb <pb@invalid>`，不读用户的 git 身份。

提交信息格式（只含 ASCII）：

```
pb <区域> <机器> mseq=<n> steps=<k>

pb-bundle: <批的规范编码，base64>
pb-sig: <签名，base64>
pb-step: <步的规范编码，base64>      （每步一行）
pb-patch: <补丁段，base64>           （付费版，可缺）
```

批里的 `wip` 字段是 T 的十六进制（PBA-8-1）。

## PBL-5 发件箱
时间戳：2026-12-18 10:57（悉尼）

发件箱就是 `git rev-list --reverse acked..wip`（没有 `acked` 时是整条 `wip`）。守护进程启动时逐个读提交信息，恢复出批、签名、步本体和补丁，按 `mseq` 顺序补发（PBG-7-2）。`mseq` 和 `prev` 也从 `wip` 顶端的批里恢复，不另存。

收到 `ack` 时把 `acked` 推进到「连续已确认的最大 `mseq`」对应的提交。

限流退回（PBD-6-2）需要改写未确认的尾部：把 `wip` 退回到被退批的父提交，再把这些步放回窗口重新攒批。只有服务器从没收下过的批才会被改写，所以不会产生分叉（PBG-18-2）。

## PBL-6 真实提交挂接
时间戳：2026-12-18 10:57（悉尼）

1. 守护进程通过 `logs/HEAD` 的大小和修改时间感知新的真实提交（没有 reflog 时每 5 秒查一次 `HEAD`）。
2. 对每个新提交 C（`git rev-list --reverse <上次的 HEAD>..HEAD`，最多 50 个），写 note：`git notes --ref=pb add -f -m "pb <区域> <机器> mseq <从>..<到>" C`。区间是「上次挂接之后到现在」本机产生的批；没有新批时区间为空，仍写 note（`mseq -`），便于对照。
3. 同时发 `git.link`：提交 ID、作者显示名（过隐私过滤）、时间、文件数、增删行数，不含代码（PBG-7-3、PB-20-8）。离线时先记在本地状态，重连后补发。

## PBL-7 未声明改动的全量扫描
时间戳：2026-12-18 10:57（悉尼）

默认每 60 秒随 flush 做一次（PBG-7-1）：在影子 index 上 `git add -A -- . ":(exclude)<正在声明的路径>"…`，再 `write-tree`；tree 有变化就用 `git diff-tree --raw --numstat` 生成一个意图为「未声明改动」的步，归到通道 `undeclared`。排除正在被本机 agent 声明的路径，避免把别人写到一半的改动记成未声明。超过 64 个文件时按顶层目录合并成 `B` 项。

## PBL-8 不碰用户状态的保证
时间戳：2026-12-18 10:57（悉尼）

只调用这些命令：`rev-parse`、`read-tree`（只对影子 index）、`update-index`（只对影子 index）、`add`（只对影子 index）、`write-tree`、`commit-tree`、`update-ref`（只写 `refs/pb/*`）、`notes --ref=pb`、`cat-file`、`diff-tree`、`rev-list`、`show -s`。不调用 `checkout`、`reset`、`commit`、`merge`、`stash`，不改 git 配置，不装 hook。这些命令都不会触发用户的 hook。集成测试逐项核对 HEAD、分支、用户 index 的字节和工作区（PBA-7）。

## PBL-9 简化点
时间戳：2026-12-18 10:57（悉尼）

1. 只支持 SHA-1 对象格式的仓库。
2. 符号链接按普通文件跳过（不进影子链），可执行位沿用影子 index 里原有的模式，新文件一律 `100644`。
3. 影子链不裁剪（PBG-7-5 的保存期裁剪未做）。
4. 改名不识别（`R`），按删除加新增上报。

## PBL-20 2026-12-19 00:00（悉尼）
双仓项目从父目录接入。只有 code/ 与 docs/ 两棵工作树纳入影子索引，保留前缀，真实提交分别跟踪，首次只建基线。
