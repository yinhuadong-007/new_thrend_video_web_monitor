# Social search scoring implementation plan

> 历史设计或实施记录：保留当时方案，不代表现行工作流。当前规则请参阅 [模板分析工作流程](../../template-analysis-workflow.md)。

1. Preserve existing keyword research records; store per-platform search evidence and score separately.
2. Use OpenCLI browser sessions for both searches and screenshots, with a shared SQLite lock and at least six seconds between searches.
3. Provide MCP tools for capture and validated agent scoring; expose evidence through the web app.
4. Show screenshots, platform scores, status and 200-point total; preserve legacy entries as pending.
5. Update agent workflow and test score boundaries, history and concurrent timing.
