# 驱动：把开源计量软件接到白板上

驱动只提供**线索**：可能漏收的文献、薄弱或新近的主题、连接两块研究的文献。线索不是结论，也不改变任何命题的判定。

## 用法

```
python drivers/corpus.py <课题目录>            按 literature/ids.txt（OpenAlex 编号）取题录，写 literature/corpus.json
python drivers/run.py list                     全部驱动和接口
python drivers/run.py all <课题目录>           并行跑 14 个开源驱动
python drivers/merge_clues.py <课题目录>       合并去重，写 literature/drivers/合并线索.tsv 和 .json
python drivers/run.py export all <课题目录>    写出 11 个闭源软件能读的文件
python drivers/run.py import <名称> <文件> <课题目录>   读回它们导出的结果
python drivers/selftest.py                     离线自测，几秒，不需要驱动环境
```

`literature/topic.txt` 放检索词的正则，用来去掉“检索词本身成了主题”的线索，也用来筛漏收文献；不放时取题名里最常见的双词。

## 安装

环境目录默认是用户目录下的 `学术板_驱动环境`，可用环境变量 `BOARD_TOOLS` 改；Java、R 的位置可用 `BOARD_JAVA`、`BOARD_RSCRIPT` 改。只从官方来源装：

- `py/`：Python 虚拟环境。`pip install litstudy metaknowledge "bibtexparser<2" networkx python-igraph polars pyarrow numba llvmlite rdflib iso8601 html5lib isodate chardet unidecode wordcloud`，以及 pyBibX、ScientoPy 的其余依赖（见各自仓库）。
- `rlib/`：CRAN 的 bibliometrix、logging、vegan、tm、proxy、doParallel、stringdist、gplots 等。GMD 已从 CRAN 撤下，用存档源码装；没有编译器时删去 `src/` 和 `NAMESPACE` 里的 `useDynLib` 即可，用到的函数都是纯 R。
- `repo/`：git 克隆 VOSviewer-Online（`npm ci && npm run build`）、ScientoPy、Headstart、LocalCitationNetwork.github.io、tethne、pyBibX。不改仓库里的文件。
- `jar/`：Maven Central 的 gephi-toolkit（all 版）；sci2s.ugr.es/scimat 的 SciMAT jar 版，解压到 `jar/scimat/`。
- `node/`：`npm i cytoscape`。
- 两个网页工具用系统 Python 的 playwright 调本机 Edge。

## 14 个开源驱动

实测语料：3837 篇，2026-12-26。“实跑”指调用原软件自己的程序。

| 驱动 | 软件 | 许可 | 级别 | 补白板哪一步 | 实测 |
|---|---|---|---|---|---|
| vosviewer | VOSviewer Online | MIT | 实跑，网页版 | 看主题分布和新近主题 | 334 个词、998 条线，无报错 |
| bibliometrix | bibliometrix | GPL-3 | 实跑，R 包 | 题录缺失、库内核心文献、主题图、主题演化 | 8 个主题，98 条演化线 |
| scimat | SciMAT | GPL-3 | 实跑，Java 接口 | 战略图：中心而松散的主题 | 3 期、276 个主题、379 条演化线 |
| pybibx | pyBibX | GPL-3 | 实跑，源码 | 突现词、引文主路径 | 40 个突现词、25 站主路径 |
| scientopy | ScientoPy | MIT | 实跑，命令行 | 主题年增量 | 200 个主题 |
| litstudy | litstudy | Apache-2.0 | 实跑，Python 包 | 摘要主题模型，找文献少的主题 | 20 个主题 |
| metaknowledge | metaknowledge | GPL-2 | 实跑，Python 包 | 引文年份谱，找历史根源 | 读入 3829 篇 |
| tethne | Tethne | GPL-3 | 实跑，源码 | 合著网，桥接作者 | 2600 位作者、8477 条线 |
| gephi | Gephi | GPL-3 | 实跑，Java 工具包 | 布局、分组、桥接文献 | 291 篇、1833 条线，模块度 0.80 |
| cytoscape | Cytoscape | 桌面版 LGPL-2.1，js 版 MIT | 实跑，js 版；桌面版只给 GraphML | 去掉后网络就断的文献 | 22 个连通片、17 个割点 |
| localcitation | Local Citation Network | GPL-3 | 实跑，网页版 | 近年文献共同引用、共同被引而未收的文献 | 40 篇种子，各给 20 篇 |
| headstart | Open Knowledge Maps | MIT | 实跑，原仓库 R 脚本 | 摘要聚类分区、自动小标题 | 300 篇、15 区 |
| citationchaser | citationchaser | GPL-3 | **同法重写，不是原包** | 一轮向前、向后追引 | 库外参考文献 68428 条，取前 400 |
| sci2 | Sci2 | Apache-2.0 | **仅文件** | 与旧流程互通 | 写出 NWB，点线数核对一致 |

另写代码核对过：Gephi 的中介中心性与 networkx 一致（相关 1.00），模块度复算相同；Cytoscape 的割点和连通片数相同；bibliometrix 与 metaknowledge 的引文年份谱相关 0.997；bibliometrix 的库内被引与按编号直接数的相关 0.96，但总数少约 8%，因为它靠引文字符串匹配。**要用被引次数时，以按编号直接数的为准。**

## 11 个闭源接口

写这份说明时没有装这些软件。下列文件只做过“写出再读回”，条目和连线数一致，**没有在软件里打开过**。

| 接口 | 写出 | 读回 |
|---|---|---|
| citespace | WoS 全记录 `download_1.txt` | GraphML；聚类表另存 CSV |
| vosviewer_desktop | map、network 文本，JSON，RIS | map 文本、JSON |
| citnetexplorer、crexplorer、histcite | WoS 全记录 | CSV 或制表符文本 |
| bibexcel | WoS 全记录、Pajek | Pajek .net |
| vantagepoint | WoS 全记录、CSV、RIS | CSV |
| pajek | .net | .net |
| connectedpapers | DOI 清单 | BibTeX |
| litmaps | RIS、DOI 清单 | RIS、BibTeX |
| researchrabbit | RIS、BibTeX | RIS、BibTeX、CSV |

读回时按编号、DOI、题名、库内唯一的“作者＋年份”依次对应；对不上的算漏收线索，分组另存。实测对回率：GraphML、VOSviewer 文本和 JSON、Pajek 各 291/291；RIS、BibTeX、CSV 各 3836/3837（有两篇题录相同）。

## 数值核查：NoFake

`drivers/nofake.py` 调用 github.com/LagouSage/NoFake（MIT）的数值核查，固定在提交 8b16d823d00d1d2a0130602b74bf0444f703d7e1。它不属于文献计量，供引文审判和矛盾打假用。

安装：克隆到 `学术板_驱动环境/repo/NoFake`，在其中建 Python 3.12 的 `.venv`，按 `调查流程/数值核查/requirements.txt` 装依赖，再 `python drivers/nofake.py check`。装时 27 项自带测试通过，代码看过，没有外联。升级前重看代码再换提交号。

只用它的计算部分。查到的是“对不上”，不是造假定论，见 `引文审判与矛盾打假.md`。

## 线索怎么进白板

1. 先看 `合并线索.tsv`，工具数多的在前。各工具读的是同一份语料，**共同指出不等于几份独立证据**，只说明这条线索不依赖某一种算法。
2. 漏收文献：先对照课题的纳入范围。库是按范围收的，范围外的高被引文献本来就不该收；确在范围内的，读原文后收入，再重数 `counts.json`。
3. 薄弱主题、新近主题：只提示去哪里查。补检索、读原文，确认没有人回答过，才能写进 `gap`；数据或方法不存在，才能写 `unknown`。不得只凭图上稀疏就写“无人研究”。
4. 桥接文献、历史根源：用来找跨组命题（X）和最早的说法，读原文后再写。
5. 命题的判定只来自锁定方案后的检验，任何驱动的结果都不能改动支持度。
6. 采用的线索在 `research_log` 或命题的来源里写明工具名和核对过的原文。

## 已知缺陷与降级

- pyBibX 的睡美人指数从语料最早年份而不是文献发表年份起算，越晚发表的文献越偏高；颠覆指数在本语料上排前的几乎都等于 1，分不出高低。两项都不采用。
- metaknowledge、Tethne 停更多年。metaknowledge 按旧版 networkx 写，驱动里补了一个兼容属性，另少读入 8 篇；Tethne 只用合著网和文献耦合，它的突现检测仍是 Python 2 写法，由 pyBibX 的同一算法代替。
- litstudy 的引文网要逐条联网匹配，这里只用它的主题模型。
- ScientoPy 只收编号以 `2-` 开头的 Scopus 记录，写出时已加前缀。
- citationchaser 原包要向 The Lens 申请密钥，改用 OpenAlex 重写同一步骤。OpenAlex 不注册密钥只能取第一页，向前追引因此只从被引不超过 200 次的 120 篇出发，更热门的文献后来被谁引用没有查。
- OpenAlex 匿名额度每天 1000 点；应答都存在 `literature/` 里，重跑不再联网。
- Sci2 官网停用，桌面程序没有实际运行。
- “薄弱”的含义各工具不同：bibliometrix、SciMAT 指中心度高而内部联系松，litstudy 指篇数少。看“依据”一列，不要混为一谈。
- `literature/drivers/work/` 和 `closed/` 可随时重建，打包时不必带。
