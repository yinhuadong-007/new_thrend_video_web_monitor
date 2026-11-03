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

`command`、`args`、`cwd` 的字段说明参见 [OpenAI 官方 MCP 配置文档](https://learn.chatgpt.com/docs/extend/mcp)。连接后应恰好出现下列五个工具。

### ChatGPT 连接要求

ChatGPT 访问这台电脑上的私有 MCP 服务需要 **Secure MCP Tunnel**。需要可用的 tunnel-client、目标 Platform 组织的隧道及运行凭据、正确的 ChatGPT 工作区关联，以及该工作区允许添加自定义 MCP 服务的权限。保持 tunnel-client 运行，将其本地 stdio 命令配置为上面的 Python 启动命令，并使用相同的工作目录和绝对数据库路径；ChatGPT 添加自定义 MCP 服务时选择 Tunnel 和对应隧道。

具体的安装、配置字段、权限、诊断及工作区关联请按 [OpenAI 官方 Secure MCP Tunnel 指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) 操作。隧道通过出站 HTTPS 工作，本项目无需新增公网或本地 MCP HTTP 端口；Flask 的 5000 端口是网页端口。仓库仅提供 MCP 服务，隧道安装及 ChatGPT 账户连接需另行配置。

### 五工具工作流

1. `refresh_sites_if_needed()`：检查所有启用网站，按 `Asia/Shanghai` 当天是否已有成功抓取决定刷新或跳过；某个网站失败会返回原因，其余继续。
2. `get_recent_template_candidates(days=3)`：读取启用网站最近有快照的成功抓取，返回原始候选、可复用标签、时间窗口及 `candidate_batch_id`。批次有效期为 15 分钟；超时后重新获取。
3. Agent 分析候选：将 URL 标记为 `template`、`generic_tool` 或 `ignored`，按规范化 URL 跨站分组；重复数按不同来源网站计数。按重复网站数降序，再按最新 `lastmod` 降序排列。MCP 不替 Agent 判断模板。
4. `save_template_report(candidate_batch_id, summary, refresh_summary, labels, items)`：保存标签与报告。每项只允许模板，位置从 1 连续递增，必须附上该 URL 的全部批次来源（`site_id`、`normalized_url`、`crawl_id`、`url`、`lastmod`），以便校验和追溯。校验失败不会部分写入。
5. `list_template_reports()` 列出已保存报告；`get_template_report(report_id)` 查询含排序结果和来源明细的报告，缺失时返回空值。

默认最近三天是截至查询时刻的连续 **72 小时**，包含窗口起止边界，依据 Sitemap 的 `lastmod`，不依据首次发现时间。日期形式或没有时区的 `lastmod` 按上海时间解释；有时区的值保留其对应时刻，统一转为 UTC 比较。缺失、无效、超出窗口或未来的 `lastmod` 不进入候选。`days` 可设为 1–30 的整数。路径或 URL 中的 template/templates、scenario、gallery、examples、trend/trends 关键词只用于候选预筛，最终分类由 Agent 完成。

通用工具排除按**规范化 URL**保存和复用：例如将某个页面标记为 `generic_tool`，Agent 后续可据此排除同一页面；不会把整个网站或路径组全部排除。工具会返回原始候选及标签，Agent 仍须读取并应用这些标签。规范化去除常见追踪参数、片段和尾斜杠，保留业务查询参数。

升级不会重建旧抓取的全量快照。快照从升级后的首次新成功抓取开始累积，包括该次的全部 URL；旧的新增历史继续保留。尚无快照时，候选可能为空；若今天已有旧版成功抓取，自动刷新可能跳过，可在网页手动抓取以建立快照。模板报告与“新增 URL”历史是不同视图，基线中的 URL 只要符合 `lastmod` 规则也可成为模板候选。

网页中的“模板报告”区域仅供查看已保存报告及来源：打开本地首页，刷新报告列表并选择报告。网页不会启动 Agent 或生成报告；生成和保存通过上述 MCP 流程进行。

## 测试

```powershell
py -m pytest -q
```
