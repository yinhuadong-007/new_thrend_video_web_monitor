# Sitemap 新增路由监测器

这是一个本地网页工具，用来监测多个网站的公开站点地图。为每个网站填写名称和完整的 Sitemap URL 后，可以手动抓取单个网站或一键抓取全部启用网站，并分别查看首次发现的 URL。

## 启动

先安装 Python，然后直接双击 `启动程序.cmd`。启动窗口会自动安装缺少的依赖并打开浏览器；保持该窗口开启，关闭窗口即停止程序。

也可以在命令行执行：

```powershell
py -m pip install -r requirements.txt
py app.py
```

浏览器地址为 <http://127.0.0.1:5000>。程序仅在本机运行，当前版本没有每天 9:00 的自动抓取任务；需要每天查看时，请手动启动并抓取。

## 配置和抓取网站

在“监控网站”中填写网站名称和完整的 Sitemap URL，例如 `https://genematic.ai/sitemap.xml`，然后点击“添加网站”。输入可以是标准的 `<urlset>` 文件，也可以是 `<sitemapindex>` 索引；索引所列的子 Sitemap 会合并为该网站的一次抓取。

每张网站卡片都可以“抓取”该网站，也可以先“查看”它，再点击“抓取当前网站”。“抓取全部启用网站”会依次抓取所有启用的网站。停用的网站会被跳过；一个网站抓取失败会在其记录中显示原因，其余网站仍会继续抓取。需要调整网站名称或 Sitemap URL 时，点击卡片上的“编辑”。

每个网站的首次**成功**抓取分别建立自己的基线，新增数为 0。此后再次成功抓取时，只把该网站以前从未出现过的 URL 计为新增；已有 URL 的 `lastmod` 变化不会算作新增。

## 查看新增和历史

点击网站卡片上的“查看”，可切换到该网站的抓取历史。选择一条记录后，页面显示当次状态、URL 总数和新增明细。可以搜索 URL、按第一个路径段筛选、复制单条 URL，或点击“导出 CSV”下载该批次的全部新增 URL。历史、筛选结果和导出均属于当前选中的网站。

删除网站时，浏览器会要求确认。确认后只删除所选网站的配置和全部历史数据，不影响其他网站；删除不可撤销。

运行数据保存在 `data/monitor.db`。原有 Genematic 抓取记录会自动归入 “Genematic” 网站，已有批次和新增 URL 明细会保留。

## 本地 MCP 与 Agent 模板报告

先按上面的步骤安装依赖。在本项目目录中运行本地标准输入/输出（stdio）入口：

```powershell
Set-Location 'D:\A_AI\instagram-genematic-ai'
py -m sitemap_monitor.mcp_server --database 'D:\A_AI\instagram-genematic-ai\data\monitor.db'
```

数据库与网页共用 `D:\A_AI\instagram-genematic-ai\data\monitor.db`。不传 `--database` 时默认使用进程工作目录下的 `data/monitor.db`；配置绝对路径可避免误建另一份数据库。MCP 使用 stdio，不提供 HTTP 监听；网页仍通过 `py app.py` 单独启动。

### Codex 配置

在 Codex 的 `~/.codex/config.toml` 中添加以下条目，随后重新连接 MCP。如果项目移动，请同时修改 `cwd` 和数据库路径。`py` 必须能启动已安装本项目依赖的 Python，也可替换为该解释器的绝对路径。

```toml
[mcp_servers.sitemap_template_monitor]
command = "py"
args = ["-m", "sitemap_monitor.mcp_server", "--database", 'D:\A_AI\instagram-genematic-ai\data\monitor.db']
cwd = 'D:\A_AI\instagram-genematic-ai'
```

`command`、`args`、`cwd` 的字段说明参见 [OpenAI 官方 MCP 配置文档](https://learn.chatgpt.com/docs/extend/mcp)。当前源码注册了 26 个工具，以重新连接后的实际工具列表为准。代码更新后，网页服务与 MCP 进程需要分别重新启动或重新连接，才能加载新的后端代码。

### ChatGPT 连接要求

ChatGPT 访问这台电脑上的私有 MCP 服务需要 **Secure MCP Tunnel**。需要可用的 tunnel-client、目标 Platform 组织的隧道及运行凭据、正确的 ChatGPT 工作区关联，以及该工作区允许添加自定义 MCP 服务的权限。保持 tunnel-client 运行，将其本地 stdio 命令配置为上面的 Python 启动命令，并使用相同的工作目录和绝对数据库路径；ChatGPT 添加自定义 MCP 服务时选择 Tunnel 和对应隧道。

具体的安装、配置字段、权限、诊断及工作区关联请按 [OpenAI 官方 Secure MCP Tunnel 指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) 操作。隧道通过出站 HTTPS 工作，本项目无需新增公网或本地 MCP HTTP 端口；Flask 的 5000 端口是网页端口。仓库仅提供 MCP 服务，隧道安装及 ChatGPT 账户连接需另行配置。

### 模板分析与关键词归组工作流

每次成功抓取发现的新 URL 会立即写入 `new_url_analyses`，状态为 `pending`；首次基线不算新增。记录同时保存 Sitemap 的原始 `lastmod`、发现时间（本次抓取完成时间）和首次发现批次。升级现有数据库时，历史新增 URL 会补入队列；已经有分析标签的 URL 会复用原结论和分析时间。

Agent 调用 `get_pending_new_url_analyses(limit=100)` 分批读取待分析链接，检查页面后调用 `save_new_url_analyses(results)`。每条结果须包含准确的 `site_id`、`crawl_id`、`url`、分类（`template`、`generic_tool` 或 `ignored`）和说明；模板还须有 `keyword_name`。服务端在同一事务中保存分类、关键词及分析时间，并同步可复用标签。重复提交相同结果不会改变分析时间；无效批次不会写入部分结果。抓取只负责把新链接可靠地排入队列，分析完成后才将结论入库。

1. `refresh_sites_if_needed()`：检查所有启用网站，按 `Asia/Shanghai` 当天是否已有成功抓取决定刷新或跳过；某个网站失败会返回原因，其余继续。
2. `get_recent_template_candidates(days=3)`：读取启用网站最近有快照的成功抓取，返回原始候选、可复用标签、时间窗口及 `candidate_batch_id`。批次有效期为 15 分钟；超时后重新获取。
   每次调用也会刷新 `https://popliqo.com/sitemap.xml`，把参照站点中新出现的单模板或目录链接先入库为 `pending`；返回刷新状态和待分析数。抓取失败会保留失败记录与原有参照数据。
   Agent 使用 `get_pending_popliqo_analyses(limit=100)` 读取待分析链接，逐页判断是否为单模板并命名，再调用 `save_popliqo_analyses(results)` 保存分类、关键词及分析时间。待分析链接清零后才能保存本次模板报告。再次刷新只新增此前未见过的入口，不会重复分析已经保存结论的链接。
   第二次及以后分析会同时读取已入库清单的 `keyword_name` 与 `inventory_confidence`。已逐页确认的 `url_analysis_tags.label` 可直接复用；仅导入清单、尚未核验的链接仍返回空标签，关键词只作命名提示，不能直接当成已确认模板。
3. Agent 分析候选：将 URL 标记为 `template`、`generic_tool` 或 `ignored`，按规范化 URL 跨站分组；重复数按不同来源网站计数。按重复网站数降序，再按最新 `lastmod` 降序排列。MCP 不替 Agent 判断模板。
4. `save_template_report(candidate_batch_id, summary, refresh_summary, labels, items)`：保存标签与报告。每项只允许模板，位置从 1 连续递增，必须附上该 URL 的全部批次来源（`site_id`、`normalized_url`、`crawl_id`、`url`、`lastmod`），以便校验和追溯。校验失败不会部分写入。
5. `list_template_reports()` 列出已保存报告；`get_template_report(report_id)` 查询含排序结果和来源明细的报告，缺失时返回空值。
6. 每条模板报告项可携带 `keyword_name`（例如 `End of Watch`）。同一趋势或场景在不同网站、语言页面使用同一个名称；保存后会供未来报告复用。`set_report_keyword_names(report_id, labels)` 可为已有报告一次性提交全部模板的 `{normalized_url, keyword_name}`，原子更新名称。网页按名称归组，显示组内模板 URL 和来源；覆盖站点数按不同网站去重。

模板候选默认窗口是截至查询时刻的连续 **72 小时**。选中的抓取为首次基线时，原始 Sitemap `lastmod` 必须有效且落在窗口内；已有基线时按固定首次出现时间筛选。固定首次出现时间优先采用首次收录时有效的 `lastmod`，缺失时采用收录时间；未知或超出窗口的不进入候选。日期形式或没有时区的 `lastmod` 按上海时间解释，有时区的值按其对应时刻比较。`days` 可设为 1–30 的整数。路径关键词只用于候选预筛，最终分类由 Agent 完成。

通用工具排除按**规范化 URL**保存和复用：例如将某个页面标记为 `generic_tool`，Agent 后续可据此排除同一页面；不会把整个网站或路径组全部排除。工具会返回原始候选及标签，Agent 仍须读取并应用这些标签。规范化去除常见追踪参数、片段和尾斜杠，保留业务查询参数。

升级不会重建旧抓取的全量快照。快照从升级后的首次新成功抓取开始累积，包括该次的全部 URL；旧的新增历史继续保留。尚无快照时，候选可能为空；若今天已有旧版成功抓取，自动刷新可能跳过，可在网页手动抓取以建立快照。模板报告与“新增 URL”历史是不同视图，基线中的 URL 只要符合 `lastmod` 规则也可成为模板候选。

网页中的“历史模板报告（归档）”独立页面仅供查看已保存报告及来源：从首页导航进入 `/template-reports`，选择报告查看详情。网页不会启动 Agent 或生成报告；生成和保存通过上述 MCP 流程进行。

### 已入库模板与时间筛选

已有的一次性统计结果可用 `py -m scripts.import_template_inventory <report.json路径>` 导入 `template_inventory_links`。每条原始链接保存站点、站内模板标识、关键词、明确入口／待核验状态、来源抓取批次及 Sitemap `lastmod`；同一站点同一模板的多语言链接在展示计数时合并。重复导入会更新来源信息，不会新增重复链接。后续抓取会同步已入库链接的 `lastmod`；新增链接经 Agent 分析为模板后会进入该结果集。

对于导入后仍为“待核验”的页面，Agent 可调用 `review_template_inventory(results)` 保存逐页检查结论：模板更新关键词和明确入口状态，目录、通用工具或教程页保留分析标签并从模板结果列表移除。历史抓取快照不受影响。
同一站点中属于同一模板标识的多语言链接会一起复用该结论；单纯按路径导入的“明确入口”仍需分析标签确认，不能凭路径状态跳过页面核验。

网页“模板更新结果”位于 `/template-updates`，默认按组内链接的固定首次出现时间筛选最近连续 72 小时，也可切换为按最近时间筛选。首次出现时间取首次收录时有效的 `lastmod`，缺失时采用收录时间；后续 `lastmod` 不覆盖该值。首次时间未知的关键词组需要单独核实，不能当作近期首次出现。历史模板报告由 `/template-reports` 页面单独展示。

“模板更新结果”默认按已分析的 Popliqo 单模板关键词排除对应分组；新发现、尚待分析的 Popliqo `/template/` 入口也会先按链接名称临时排除。勾选“显示 Popliqo 已有模板”可查看完整结果。Popliqo 目录页不作为单模板参照；它的链接、Sitemap 时间、首次发现时间和 Agent 结论仍保存在独立参照表中。

关键词展示会合并安全的描述性长尾：例如 `58Th Floor`、`58Th Floor Ai Video` 和 `58Th Floor Extended Ai Video` 归为 `58Th Floor`。末尾的 `Meme` 会在保留核心名称时去除，名称中间的 `Meme` 保留；`AI Video`、`Video Generator`、`AI Generator`、`AI`、`Template` 等尾词只有在保留明确核心名称时才去除；`Extended`、`Trend`、`Viral` 等只有已存在同名基础场景时才合并。`Dance`、`Filter`、`Effect`、`Transition`、`Prompt`、产品型号和数字版本不自动删除。链接及报告项仍保留原关键词，页面可查看来源名称，避免误合并后丢失原始分析结果；新报告的 Agent 命名说明也使用同一规则。

关键词核心名称中间的介词（如 `of`、`in`、`to`、`with`、`from`）必须保留，不把 `End of Watch` 缩成 `End Watch`。若原始名称与 URL slug 的非介词词序完全一致、只缺少中间介词，展示和后续候选提示会从 slug 恢复介词；其他不确定的缩写不自动补词。原始入库名称仍可在链接明细中核对。

网页“手动合并已确认的关键词名称”可选择统一名称、逐行输入需要合并的名称，也可从结果表将名称加入列表。确认保存后，映射写入 `keyword_name_merges`，模板更新结果和历史报告会立即按统一名称归组；撤销某条映射后恢复原有自动归组。原始分析名称与各条模板链接不被改写。接口 `GET /api/keyword-names` 提供可选名称，`GET/POST/DELETE /api/keyword-merges` 用于查询、保存和撤销映射；只接受数据库中已有的名称。

## 关键词趋势分析和截图评分

关键词趋势分析页位于 `/keyword-research`。默认展示最近连续 72 小时内创建的已入库记录，隐藏与 Popliqo 已有模板匹配的关键词；勾选“显示 Popliqo 已有关键词”可以显示。此筛选只影响展示，不删除记录。取消入库会保留历史，记录可在以后重新分析。

Agent 通过 OpenCLI 的浏览器功能搜索并截图：TikTok 使用原关键词，Instagram 在去掉空格的关键词前加 `#`。例如 `AA BB CC` 对应 `AA BB CC` 和 `#AABBCC`。OpenCLI 浏览器连接和相应平台的登录状态必须可用；执行前可运行 `opencli doctor` 检查连接。搜索跨关键词、跨平台共享限速，前一次搜索结束后至少等待 6 秒。页面加载等待为打开后 24 秒、TikTok 内滚后 24 秒及展开后 40 秒、Instagram 每次滚动后 12 秒及最后 20 秒；截图保存在数据库旁的 `social-screenshots` 目录。

Agent 必须查看两张截图并确认查询词和页面有效。每个平台按页面顺序取最多前 10 个已加载、可辨认的帖子封面，排除广告、头像和占位图。已加载的结果少于 10 个时按实际匹配数除以 10 计分；明确显示“No results”的有效结果页计 0/10。登录、报错、仍在加载的空白页不能计零分，仍待核验。两项相加，总分 0–200。总分 0–70 为未及格，71–100 为及格，101–200 为能做。分数反映截图样本的场景集中程度，不代表搜索量或成功概率。已有按旧 20 个以上封面保存的历史评分保留原样。

MCP 的 `start_social_research_job` 会固定一份最近 72 小时内创建、仍为活跃且双平台尚未完成的**已有研究记录**清单，默认排除 Popliqo；它不会自动把新模板候选创建成研究记录。Agent 须先核验候选并按需调用 `create_keyword_social_research` 创建待验证记录，再启动或恢复批次。已有研究记录即使趋势近期出现，只要记录创建时间已超过 72 小时，也不会被该启动工具自动纳入；需单独列出，不能声称已覆盖。

任务清单、截图与每个平台的评分分开保存。Agent 使用 `list_social_research_jobs`、`claim_social_research_item`、`capture_keyword_social_search`、`save_claimed_social_platform_score` 和 `finish_social_research_item` 执行；必要时用 `renew_social_research_item` 续期。每轮结束后用 `retry_social_research_items` 重试失败项，最多三次尝试；只有页面无法核验时才保留待核验。过期领取在下一次领取时回到队列。网页显示任务进度，但网页本身不会启动 Agent；队列不会在 Agent 停止后自动重启 Agent。详细执行顺序、限制和恢复方法见 [模板分析工作流程](docs/template-analysis-workflow.md)。

原来的五维 100 分记录保留为历史，不能换算为新评分。`save_scored_keyword_research` 是旧记录接口，不应用于新截图评分。

## 测试

```powershell
py -m pytest -q
```
