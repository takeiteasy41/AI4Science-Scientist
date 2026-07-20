# AI4Science-Scientist

AI4Science-Scientist 是一个面向多领域 AI4S 研究任务的 Agent 科研工作流，目标是在同一套通用框架下完成：

1. 文献检索与证据整理；
2. 假设生成与评审；
3. 分阶段实验验证；
4. 论文写作与质量门禁。

项目不是 15 个彼此独立的领域系统。通用编排、证据契约、实验执行和写作能力由主框架提供，领域差异通过领域上下文、能力解析和可替换的领域包注入。

## 主要目录

- `agents/`：Agent 角色、监督与执行逻辑；
- `core/`：实验契约、状态控制、数据与论文流水线；
- `workflows/`：端到端科研工作流；
- `codex_skills/`：实验、评审和论文阶段使用的项目内技能；
- `resources/codex_schemas/`：机器可读输出契约；
- `tests/`：单元、契约与回归测试；
- `docs/`：当前实现与设计文档；
- `paper_v2_change/`：目标 Agent 架构和分阶段文件级改造单。

## 本地配置

复制 `.env.example` 为 `.env`，只填写实际使用的供应商配置。`.env`、运行结果、数据集、检查点、缓存和临时目录均被 Git 排除。

项目的长期治理规则见 `AGENTS.md`。当前目标架构与实施计划分别见：

- `paper_v2_change/AI4S_TARGET_AGENT_ARCHITECTURE_DESIGN_20260720.md`
- `paper_v2_change/AI4S_GENERIC_FRAMEWORK_SUBDOMAIN_FILE_LEVEL_PLAN_20260720.md`

## 仓库边界

仓库保留源码、测试、配置模板、结构化契约和必要的论文模板资产；不包含 API key、私有 `.env`、运行产物、实验数据、检查点、工具缓存或下载的参考论文 PDF。
