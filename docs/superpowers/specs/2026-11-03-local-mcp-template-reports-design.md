# 本地 MCP 模板归并报告设计

> 历史设计或实施记录：保留当时方案，不代表现行工作流。当前规则请参阅 [模板分析工作流程](../../template-analysis-workflow.md)。

## 意图

让用户在本机 ChatGPT/Codex 查询每个监控站点 sitemap 中近三天的完整路由数据，并由 Agent 从中识别、归并和排序模板站点线索。这里的“近三天”严格以 sitemap URL 条目的 `lastmod` 为准，不以“每日新增”或抓取时间为准。

每次 Agent 查询先确保每个启用站点在当天至少成功抓取一次；然后从各站点最新成功快照中读取 `lastmod` 落在滚动三天窗口内的全部 URL。Agent 的结论、归并结果和已分析标签写回 SQLite，网页端可追溯查看历史报告。

## 目标与边界

### 目标

- Agent 查询时，以亚洲/上海自然日检查每个启用站点是否已有当天的成功抓取；没有则抓取该站点一次。已成功抓取的站点当日不重复抓取。
- 每次成功抓取持久化完整 sitemap URL 快照，包含 URL、路径分组、`lastmod`、`changefreq`、`priority` 和抓取时间；基线抓取同样保存完整快照。
- 候选项来自每个站点**最新成功快照**中 `lastmod` 位于查询时刻向前滚动 72 小时（含起止边界）内的全部 URL。纯日期形式的 `lastmod` 统一解释为亚洲/上海当天 `00:00:00`。
- 模板候选 URL 关键词：`template`、`templates`、`scenario`、`gallery`、`examples`、`trend`、`trends`，大小写不敏感。
- 同一规范化 URL 在同一个网站内只记一次；跨不同网站的出现次数是其重复率。
- 排序规则：重复率降序，再按 `lastmod` 最新时间降序。
- Agent 在本端决定 URL 标签、跨站归并和排序；MCP 只提供未归并的候选源数据及受校验的写回能力。
- 已分析 URL 持久化标签。带有 `generic_tool` 或 `ignored` 标签的 URL 在后续报告中排除，且不会要求 Agent 再次分析；`template` 标签直接复用。
- 保存每次 Agent 输出的报告与来源快照，网页端可查看排序和归并结果。

### 非目标

- 不把“新增 URL”作为 Agent 分析的数据源；既有 `seen_urls`、基线、新增明细及历史抓取展示逻辑保持不变。
- 不以 URL 内容抓取或页面内容相似度作为归并依据。
- 不将整个站点标为“通用工具站点”。排除粒度仅为 Agent 标注的 URL。
- 不自动定时调用 Agent；仅在用户在 ChatGPT/Codex 中请求分析时触发“当天缺失时刷新”。
- 不公开本地数据库或 MCP 服务到互联网。

## 已选方案与备选方案

### 已选：本机 stdio MCP + Agent 归并 + SQLite 报告

新增 Python MCP server，以 stdio 方式运行并直接访问 `data/monitor.db`。Codex 直接连接本机 server；ChatGPT 通过 Secure MCP Tunnel 连接本机 server。MCP 提供当天按需刷新、完整快照候选查询和报告写入工具；Agent 负责标签判断、归并和排序，网页端查询已保存的报告。

优点：数据与抓取均留在本机；Agent 归并规则可演进；重复报告可复用标签，避免二次分析。代价：ChatGPT 使用时需要配置本机隧道；首次全量快照开始积累后，才具备完整三天分析数据。

### 备选：MCP 服务端固定归并

由 Python 直接计算重复率、排序和标签。优点是确定性高；缺点是将模板判定和归并策略写死，不符合“在 Agent 端执行归并”的要求。

### 备选：从每日新增明细生成候选

实现量较低，但会遗漏 sitemap 中近三天已有、却不是当天新增的页面，因此不满足当前数据范围。

## 数据模型

新增四组表，不修改既有 crawl、seen URL 或新增明细数据。

### `crawl_url_snapshots`

每次**成功**抓取写入解析得到的所有有效 sitemap URL；以 `(crawl_id, site_id, normalized_url)` 唯一。字段包括：原始 URL、规范化 URL、路径分组、`lastmod`、`changefreq`、`priority`、`captured_at`。

一次抓取若失败、非 XML、解析错误或无有效 URL，不写入此表。旧抓取没有完整快照时不回填或猜测；首次启用功能后的成功抓取开始成为可分析快照。

### `url_analysis_tags`

以 `normalized_url` 为唯一键，记录 Agent 对 URL 的可复用结论：

- `label`：`template`、`generic_tool` 或 `ignored`。
- `analysis_note`：可选的简短判断说明。
- `first_analyzed_at`、`last_analyzed_at`。
- `source`：固定为 `agent`，为未来人工覆写预留。

URL 规范化规则：去除片段、常见营销跟踪参数，统一 host 大小写、空路径和尾部 `/`。原始 URL 始终保留在快照来源中。

### `template_reports`

一条记录代表 Agent 的一次三天窗口分析：`id`、`created_at`、`window_start`、`window_end`、规则版本、`refresh_summary`（当天按需刷新结果）和 Agent 可选 `summary`。

### `template_report_items` 与 `template_report_sources`

报告条目保存排序位置、规范化/展示 URL、重复站点数、最新 `lastmod`、标签复用状态和 Agent 说明。来源表保存唯一 `(site_id, normalized_url)` 与原始 URL、`lastmod` 和快照 crawl ID，使“同一站点只记一次”的统计可审计。

## MCP 接口

MCP server 仅暴露最小权限工具。

### `refresh_sites_if_needed`

按亚洲/上海自然日检查所有启用网站：当天没有成功 crawl 的站点立即各抓取一次；已有成功 crawl 的站点跳过。返回每个站点的 `refreshed`、`skipped` 或 `failed` 状态与失败原因。

失败站点不影响其他站点的查询；由于其当天仍没有成功抓取，下一次 Agent 查询会再次尝试。工具不会删除、替换或损坏任何既有成功快照。

### `get_recent_template_candidates`

参数可选 `days`（默认 3，范围 1–30），以调用时刻计算窗口。工具只从每个站点最新的成功完整快照读取 `lastmod` 在窗口内的 URL，按 `(site_id, normalized_url)` 去重，并使用关键词筛选候选。

返回未归并的来源记录：原始/规范化 URL、网站 ID/名称、快照 crawl ID、`lastmod`、路径分组和现有标签，以及服务端生成、短时有效的候选批次 ID。工具不计算跨站重复率，不排序，不排除已有标签；Agent 因而能用同一来源集形成可复现报告。

没有 `lastmod`、`lastmod` 无法解析或不在窗口内的 URL 不进入候选集。

### `save_template_report`

由 Agent 在完成标签判断、归并和排序后调用。输入候选批次 ID、窗口、刷新摘要、可选总结、已排序的模板条目、来源快照以及本次新分析 URL 的标签。服务端验证：

- 窗口最大 30 天且结束时间不早于开始时间；
- 候选批次 ID 有效，且每个来源均来自该次 `get_recent_template_candidates` 返回的不可变候选范围；
- 报告项位置唯一；同一来源网站在同一条目中不重复；
- `duplicate_site_count` 等于唯一来源站点数；
- 条目严格按重复率降序、最新 `lastmod` 降序；
- 只有 `template` 标签 URL 能进入报告；`generic_tool` 与 `ignored` 标签可以写入但绝不能成为报告条目。

写入使用一个事务：标签和报告要么一起成功，要么都不保存。

### `list_template_reports` / `get_template_report`

供 Agent 查询已生成的报告与条目来源，便于回答追问而不重新分析。

## Agent 归并流程

当用户请求“近三天模板站点”时，Agent：

1. 调用 `refresh_sites_if_needed`；仅抓取今天尚未成功抓取的启用站点。
2. 调用 `get_recent_template_candidates(days=3)`，取得各站点最新完整快照中 `lastmod` 位于窗口内的原始候选。
3. 对 `template` 标签直接复用，对 `generic_tool` 与 `ignored` 直接排除；仅判断没有标签的 URL，并将结论作为新标签。
4. 以规范化 URL 归并留下的 `template` 候选；每个 `site_id` 至多贡献一次，唯一站点数即重复率；最新来源的 `lastmod` 即条目时间。
5. 按重复率降序、最新 `lastmod` 降序排序。
6. 携带候选批次 ID 调用 `save_template_report`，以事务写回标签、结果及完整来源。
7. 向用户返回精简结果，并可指向网页端的历史报告。

## 网页端

现有本地 Flask 页面新增“模板报告”区域：

- 报告列表：生成时间、三天窗口、当天刷新摘要、模板条目数。
- 选中报告后显示排序条目：URL、重复率、最新 `lastmod`、来源网站、标签状态。
- 展开来源时显示每个站点的原始 URL、`lastmod` 与快照抓取时间。
- 空状态说明“请在 ChatGPT/Codex 中运行模板分析”。

网页端只读展示报告，不直接触发 Agent、刷新或修改标签。

## 安全与运行

- MCP 默认以本机 stdio 运行，数据库路径由启动参数或默认项目路径指定。
- Codex 直接注册本机 stdio server；ChatGPT 通过 Secure MCP Tunnel 连接本机 server。
- 不监听公网端口，不主动上传数据库内容，也不提供任意修改站点配置、历史 crawl、seen URL 或新增明细的 MCP 接口。
- `refresh_sites_if_needed` 是唯一会触发抓取写入的 MCP 工具：它复用既有受控抓取流程，因而会按原有规则写入 crawl、seen URL、新增明细和完整快照。除这一受控刷新外，MCP 的写入仅限标签和报告表。
- README 说明两种本机接入配置及启动方式。

## 错误处理与测试

- 首次和基线成功抓取也必须保存完整快照；其 URL 虽不是“新增”，仍可按 `lastmod` 参与近三天分析。
- 单个站点刷新失败时写入既有失败 crawl，其他站点候选与报告仍可正常生成。
- 如果一个站点没有任何成功完整快照，候选查询跳过该站点并在刷新摘要中说明原因。
- 测试完整快照写入、失败不写快照、最新快照选择、`lastmod` 的 72 小时含边界规则、纯日期的上海时区解释、无/非法 `lastmod` 排除、关键词匹配与同站去重。
- 测试每日按需刷新：同日成功跳过、同日失败下次重试、时区日界线正确。
- 测试跨站重复率、时间次序、URL 级 `generic_tool` 排除、标签复用、候选批次 ID 校验、报告持久化与来源审计。
- 测试 MCP 工具响应及网页端只读查询。
