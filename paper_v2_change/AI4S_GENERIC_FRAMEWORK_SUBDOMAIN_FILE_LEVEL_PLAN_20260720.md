# AI4S 通用框架 + 子领域能力：只读架构审计与文件级改造计划

> 日期：2026-07-20  
> 审计方式：当前 checkout 的治理文档、源代码、配置、测试和 CodeGraph 结构关系；随后以 `rg` 和逐行文件阅读核实字面量及触发条件。  
> 初始审计轮次状态：只读架构审计与规划文档整理；当时只修改本计划并新建配套目标架构Markdown。当前实施状态以文末实施台账为准。  
> 工作区限制：审计开始时 `git status --short` 返回 `fatal: not a git repository`。本轮仅记录该事实，没有修复、重建或修改 `.git`。
> 目标架构对照：[AI4S_TARGET_AGENT_ARCHITECTURE_DESIGN_20260720.md](./AI4S_TARGET_AGENT_ARCHITECTURE_DESIGN_20260720.md)。目标架构文档回答“最终应长什么样”；本改造单回答“按哪些文件和门逐步落地”，并记录实施事实。两者必须同时阅读。
> 对抗式复审状态：计划层三轮复核允许进入A0；A0真实diff复审累计发现并关闭4个P1与2个P2。A1随后收敛single legacy matcher与Librarian显式domain输入。A2a完成opaque outer wire；A2b完成strict schema/version/hash/projection，并在三路复审发现的nested coercion、状态矩阵、ready空合同、snapshot批次边界及耐久P2全部关闭后获得三路`READY_FOR_A2C`。A2c开始前的只读设计审计又发现transition原子性、typed source join、catalog resume、unsupported completeness与unresolved assessment presence matrix仍需冻结；按用户要求已阶段性收尾暂停，未完成试验代码已撤回。当前`A0_COMPLETE / A1_COMPLETE / A2a_COMPLETE / A2b_COMPLETE / A2c_DESIGN_REVISION_PAUSED`。

# 目标、范围与非目标

## 目标

本计划把当前仓库已有的“多领域目录 + 通用编排 + 少量专用能力”逐步深化为“一套共享框架 + 15 个可插拔子领域 Adapter”：

- 通用 control plane 继续负责 workflow 编排、checkpoint/resume、阶段状态、host-side supervision、phase FSM、artifact contract、失败处理、paper-stage subflow、证据审查、编译与 publish gate。
- Domain Adapter 负责“研究什么”的领域科学语义；跨领域 Task Capability Adapter 负责“怎样实验和评价”的可复用执行形态。两者通过同一个 `domain_context` Interface 组合，不形成平行 workflow。
- 新任务只在一个明确入口产生immutable top-level routing identity和capability candidates；retrieval/hypothesis evidence随后由同一canonical builder把capability resolution推进到resolved/frozen，experiment preflight再冻结run-local task contract。各阶段只能写自己的snapshot，不允许caller从domain字符串重新推断。
- `unknown`、catalog 外、跨领域、歧义或分类失败的任务采用保守且可观察的通用路径；没有明确证据时不得回退到 `protein_structure`、PDB、CASP、RMSD、TM-score、ESMFold 或 local-geometric-memory 语义。
- 现有蛋白质结构能力继续作为第一个高质量专用 Adapter 和回归基线；随后先补齐材料、气候两个差异明显的代表领域，再分波次补齐其余 12 个 top-level AI4S 领域。
- 最终以45个外部holdout任务逐项黑盒检验15个top-level领域是否具备与其证据形态相符的完整能力闭环：检索、假设、dataset/evidence source、benchmark、metric、baseline、实验协议、validator、plot/table语义、writer/reviewer guidance和端到端evidence-to-paper回归。45项只属于验收层，不能成为生产任务目录或实现分支。
- “15 个领域”不是 15 套 workflow。所有领域共享相同阶段、状态机、executor、host supervisor、artifact contract 和 paper pipeline；领域 Adapter 只提供会变化的科学策略与资产。

## 用户已确认的长期方向（2026-07-20）

1. 先完成共享大框架：把immutable top-level routing identity、versioned capability resolution、stage snapshots、host validation projection、context传播、fallback和兼容reader做成一个有明确写权限的稳定Interface。
2. 再用少量代表任务验证该 Interface：保留蛋白质结构，并优先增加材料设计和气候建模，覆盖序列/结构、静态材料属性、时空预测三类差异明显的数据与实验形态。
3. 代表任务通过后，按领域波次补齐剩余 12 个领域；每个新领域只能增加 Adapter 配置、科学资产和相应测试，不能复制 workflow 或 stage manager。
4. 最终目标是让通用框架在15领域、45个holdout任务上逐项证明“完整能力闭环”，同时对catalog外和新任务保留诚实的generic/unsupported路径。
5. 实施只定向优化九类跨领域Task Capability Adapter、15个Domain Adapter和动态evidence/protocol resolver；不增加45项的精确task配置、alias、prompt示例、selector分支或答案表。

## 45项holdout与定向优化边界（用户确认，2026-07-20）

- **45项是什么：** 后续从正常用户入口提交的外部黑盒验收集，用于检验框架能否泛化到15领域和九类任务形态。
- **45项不是什么：** 不是production catalog、routing labels、task registry、prompt few-shot、dataset映射表或45个待实现Adapter。
- **实施期允许：** 围绕TC1-TC9的通用Interface、15个Domain Adapter、cross-domain composition、动态检索/evidence/protocol解析、fail-closed、验证等级和paper grounding做定向优化；使用与holdout精确任务不同的开发探针和现有合法回归能力。
- **实施期禁止：** 把`BIO-01`等ID、精确任务中英文名、预期TC答案、专用metric/dataset默认、字符串匹配或固定论文段落写入生产source/config/prompt；也不得通过反复运行45项来逐题调参。
- **最终验收：** 45项逐个以普通输入运行；其evaluation材料与production import path隔离。失败后只能修复暴露出的共享Module/Adapter问题，不能增加该题专用分支。
- **对抗审查要求：** 在每个D/E/F gate搜索45项任务ID和精确短语；除本计划与隔离evaluation材料外，production命中视为potential test leakage，必须阻断并说明。

## 本轮范围

- 从用户目标到最终论文，审计领域信息的首次确定、checkpoint 持久化、文学检索、假设、实验输入、stage artifacts、paper input、writer/reviewer/compile 的真实信息流。
- 审计当前源代码中蛋白质结构字面量及不含显式字面量的语义默认。
- 给出阶段 A（共享框架）、阶段 B（源代码泄漏）、阶段 C（prompt）、阶段 D（3 个代表领域纵向闭环）、阶段 E（其余 12 个领域分波次补齐）和阶段 F（15 领域、45 任务总验收）的文件级实施单和测试矩阵。

## 非目标与不变量

- 本轮没有实施任何代码或 prompt 修改。
- 不重构已经稳定的literature、hypothesis、experiment-validation或paper-stage阶段结构，不新建第二套workflow、manager、registry、plugin framework或同义context类型。B0只在单独批准后深化现有experiment evidence qualification contract，不改变stage数量、顺序和所有权。
- 不改变 host-side supervisor 的阶段判断/转换所有权，不允许 executor 自行宣布阶段完成。
- 不改变 `implementation_review -> stage_transition` 的硬阶段顺序、当前五个 experiment-validation scientific stages、phase FSM、artifact validation 或 writer-contract 职责。
- 不改变 canonical artifact keys：`metrics_json`、`dataset_manifest_json`、`run_manifest_json`、`report_md`。
- 不改变当前 paper-stage 的 subflow 顺序、证据冻结、content/PDF review、compile、page-budget 和 publish-gate 所有权。
- 不删除或弱化 protein domain pack、稳定蛋白质 dataset ID、蛋白质测试 fixture 或有证据触发的专业术语。
- 不把 `config.yaml:164` 的 `enforce_stage2_hypothesis_faithfulness: false`、`config.yaml:167` 的 `paper_gate_mode: loose` 混入本次领域隔离改造；它们是另一个治理/发布配置议题。
- 本计划把15领域的通用能力和45项holdout黑盒验收作为最终交付门，但不声称本轮规划或任何尚未验证的实现已经达到该目标；每项必须通过正常用户入口，根据运行时解析出的evidence class、验证上限、真实受控实验与论文产物逐项验收。
- 45项任务名、双语别名、ID、预期TC映射、预期dataset/metric/baseline和判定规则不得进入production Python/YAML/JSON/prompt、routing词表、`DOMAIN_CONFIG`、`CAPABILITY_CONFIG`、dataset selector、validator或writer。只有本改造单和未来与production import path隔离的evaluation材料可以列出它们。

# 事实、推断与未知项

## 已由当前代码证明的事实

1. **已有可复用的领域 owner 雏形。** `agents/domain_adapter.py:15-95` 定义 15 个 legacy mixed-granularity keys；`DomainAdapter.DOMAIN_CONFIG` 位于 `257-593`，包含这些 key 和 `unknown`；`identify_and_translate()` 位于 `824-918`，返回 `user_goal`、规范化 `goal`、`domain_key`、`domain_context`、领域/搜索关键词和语言。
2. **workflow 已经有较完整的 canonical projection。** `workflows/discovery_loop.py::_current_domain_payload()`（`2317-2342`）输出 `domain`、`domain_key`、`domain_context`、关键词和语言；fresh run 在 `10260-10287` 识别并 checkpoint，resume 路径在 `10245-10257` 恢复。`core/stage_io_schema.py:9-32,37-50,106-119` 也已经允许这些字段。
3. **literature 阶段会覆盖显式上游结果。** workflow 在 `discovery_loop.py:10297` 给 `Librarian.current_domain` 赋值，但 `agents/librarian.py::_configure_domain_state_for_search()`（`4568-4587`）又调用 `get_domain_from_goal()`，且 `4580-4582` 用二次推断覆盖已有非 `unknown` 值。
4. **直接检索有第二份 routing truth。** `agents/domain_keywords.py:FALLBACK_DOMAIN_KEYWORDS`（`170-186`）重复 catalog；`get_domain_from_goal()`（`254-267`）按最大分数取第一个，不像 `DomainAdapter._keyword_match()`（`708-740`）那样在并列时返回不确定。
5. **严格检索 whitelist 是刻意不完整的另一类策略。** `DOMAIN_KEYWORD_WHITELIST` 位于 `domain_keywords.py:4-167`；缺少规则时 `score_paper()` 在 `212-214` include-all，`filter_papers()` 在 `236-251` 直接返回。这不是完整 routing catalog，也不应被强制与 catalog 同步。
6. **假设层已有正确的 generic/protein seam，但专用覆盖不均。** `GenericHypothesisDomainPack` 位于 `core/hypothesis_domain_packs.py:100-295`；`ProteinStructureHypothesisDomainPack` 位于 `297` 起；resolver `933-937` 只为 `protein_structure` 返回专用 pack，其余返回 generic。
7. **benchmark profile 会从 DomainAdapter 物化。** `core/benchmark_profiles.py:683-737` 从当前 domain config 构建 profile；默认 registry 在 `740-765` 显式包含 unknown、protein、climate、neuroscience、drug，其他 key 可按需物化。unknown profile 当前仍预置 `accuracy` / `rmse`（`743-747`）。
8. **experiment boundary 丢失结构化 context。** workflow 当前live experiment调用约位于`discovery_loop.py:11454`，只传 `domain`、goal、hypothesis 和 benchmark bundle；`ExperimentExecutionInputBuilder.build_input_package()`（`49-70`）、`build_experiment_spec()`（`core/experiment_spec.py:81-128`）和 strict `ExperimentSpec`（`core/experiment_schema.py:126-143`）都没有 `domain_context` 字段。该事实要求A2使用outer sidecar，不授权扩V1。
9. **experiment 默认和 resume 存在 protein fallback。** `agents/experiment_backend_factory.py:17,33`、`experiment_coordinator.py:82,128,157,756,1669`、`codex_experiment_agent.py:224,512,4691` 默认 `protein_structure`；resume 恢复在 `codex_experiment_agent.py:2923-2928` 缺值时也落到该值。
10. **dataset selector 对非蛋白质仍使用蛋白质池。** `core/dataset_selector.py:_resolve_catalog_domain()`（`1502-1507`）无条件返回 `protein_structure`；`_build_candidate_pool()`（`1477-1500`）两个分支均为 `PROTEIN_STRUCTURE_CANDIDATE_POOL`；本地候选空时 `_build_ai4s_datasets_candidates()`（`1399-1437`）回退 `local_pdb_bundle`；helper command 和 CLI 在 `2595,2610` 固定蛋白质。
11. **当前本地 catalog 的 ready 路径不能支撑“所有领域通用数据 fallback”。** 审计读取的 `ai4s_datasets/dataset_catalog.json` 中可用项为蛋白质结构/CASP/NMR 相关；QM9 条目不是可用 ready 状态。因此非蛋白质没有匹配候选时，诚实行为应是 unsupported/fail-closed，而不是借用 PDB。
12. **objective 和 result interpretation 有蛋白质默认。** `agents/experiment_objective.py::_guess_primary_metric()`（`704-711`）在未识别 accuracy/loss 时无条件返回 `rmsd_mean`。`core/domain_relevance.py:131-140` 对无规则领域返回 `required=False, relevant=True`；`agents/result_analyzer.py:385-387` 又把一般真实技术成功结果标成 `scientific_useful=True`、`technical_only`。
13. **paper boundary 收到 domain metadata，但中段丢失。** workflow 在 `discovery_loop.py:11946-11955` 传入完整 `_current_domain_payload()`；`normalize_paper_stage_v2_request()` 在 `core/paper_stage_v2/input_builder.py:52-94` 保留 `domain_metadata`，但 snapshot/summary 在 `97-170` 只保留字符串 `domain`。
14. **paper package 和 writer compact context 没有结构化领域信息。** `core/paper_stage_v2/evidence_packaging.py:3027-3110` 的 manifest 只有 `domain`；`writeup_inputs.py:_build_paper_context_compact_payload()`（`2239-2277`）同样只有字符串 `domain`，没有 `domain_context` 或 `paper_adapter`。
15. **current paper adapter seam 存在但 production domain config 未真正填入 protein override。** `core/multimodal_paper.py:_paper_adapter_config()`（`1382-1396`）会读取 `domain_context.paper_adapter`；`DomainAdapter.get_domain_context()`（`804-817`）合并 `DEFAULT_PAPER_ADAPTER_CONFIG`。但当前 `DOMAIN_CONFIG` 没有任何 `paper_adapter` override，蛋白质能力主要仍靠 `multimodal_paper.py:1412-1441,1731-1873` 的 domain-string fallback。
16. **paper writer 存在两个当前主路径泄漏。** writer 缺失输出时 `codex_draft.py:14083-14123` 调用 `_build_host_fallback_writer_output()`；它经 `4130-4182 -> _host_writer_section_paragraphs() -> _host_writer_fallback_expansion_sentences()` 使用 `3715-3880` 的固定 local-memory/CASP/TM-score 段落。正常 writer 输出还会经 `_canonicalize_writer_markdown()`（`11679-11759`）或 density hydration（`11972-11988`）调用通用 canonicalizer；`_canonicalize_long_experiments_paragraphs()`（`10998-11099`）写入固定数据、蛋白质指标和数值，`_canonicalize_experiments_paragraphs()`（`11324-11369`）也用固定 protein 开场。
17. **并非所有 paper-stage 蛋白质词都是泄漏。** plotting 的 `_method_figure_publication_safe_titles()`（`3710-3776`）和 component phrase builder（`3837` 起）从 brief、hypothesis、claims、planning units 和 feedback 的正向证据词触发专业标签；`content_review.py:1190-1254` 中 CASP/ESMFold/RMSD/TM-score 是“未被 packet 支持的领域词”守卫；两者都不是无条件把蛋白质内容写进非蛋白质文稿。
18. **测试覆盖高度偏向蛋白质 paper fixture。** `tests/test_paper_stage_v2_runner.py` 大量 request 使用 `domain_key=protein_structure`；已有若干 materials 和 generic plotting negative tests，但没有覆盖 host fallback/canonicalizer 在材料、气候、天文学任务下不得生成蛋白质段落的端到端静态/单元负控。

## 基于证据的架构解释

- 当前系统不是“纯蛋白质专用系统”，而是已经部分形成“通用 control plane + mixed-granularity domain catalog + protein 专用 pack + generic fallback”。本次应补全和收紧已有 seam，而不是包装成全新架构。
- 主要根因不是蛋白质词数量，而是同一个 `domain` 字符串同时承担 routing label、专用 capability selector 和缺值默认；再加上结构化 `domain_context` 在 experiment/paper 边界丢失，消费者只能使用字符串检查或固定 fallback。
- 当前 `DomainAdapter` 应继续是 fresh-run 领域识别 owner；`DiscoveryWorkflow._current_domain_payload()` 应继续是 run/checkpoint projection owner。Librarian、experiment、paper 不应新增第二个 owner。
- METH-022 的 15 个 top-level `ai4*` 标签和 narrow capability 分离现在属于本计划的最终架构目标；但生产 catalog 必须在所有 R2-R9 exact-key consumer 完成兼容后最后激活，不能只换 label，也不能留下 legacy/new 双轨 writer、dataset 或 validator。
- generic 能力的正确含义应是“通用契约、证据驱动、能力不足时诚实退出”，而不是“给任何领域默认 accuracy/rmse、任意 ready dataset 或技术成功即科学有效”。

## 未知项与实施阶段必须验证的内容

- CodeGraph 和静态调用链证明代码可达，但没有执行 writer failure、resume 或非蛋白质完整 workflow；不能在实施前断言每个 fallback 在真实环境中的发生频率。
- 当前 checkpoint 中 legacy `domain` 值的实际分布未统计；计划只能设计兼容 reader，不能假定所有历史值都能无歧义迁移。
- 本地 `ai4s_datasets` 当前没有非蛋白质 ready 候选；阶段 D/E 必须逐领域完成数据 provenance、候选登记、loader、split、benchmark 和 validator 资产。本轮仍不下载或登记数据，但该工作不再是可选项，而是领域完成门的一部分。
- `ExperimentSpec`当前是`experiment_spec_v1`且Pydantic `extra="forbid"`；新增context会改变wire shape。修订后已明确选择`experiment_spec_v2` shadow迁移与v1->v2 reader，不再假设同一version可双向兼容。旧代码读取v2不是承诺能力，Gate C1 rollback必须先停止/处理v2在途run。
- 当前 LLM domain classifier 不提供可校准 confidence。第一轮不会伪造置信度；歧义 deterministic evidence 返回 `unknown`，专用 capability 还需显式 key/任务证据。若未来需要 calibrated routing，必须有标注集和独立实验设计。

## 2026-07-20对抗式复审：finding回证与第一性原理根因

独立审查报告的8个P1和1个P2经当前源码复核后均有实质依据。它们收敛为四个根因，而不是九个互不相关的补丁：

| 根因 | 当前代码证据 | 计划层后果 | 本版修订 |
|---|---|---|---|
| RC-01 不同生命周期事实共用一个无写权限协议的字典 | routing早于hypothesis/benchmark；artifact validator不写canonical validation truth；paper另有evidence truth | identity、experiment contract、host truth互相覆盖，hash/resume/writer来源不明 | 目标`domain_context_v2`拆成routing identity、capability resolution、stage snapshots、host projection；schema/transition/hash唯一owner为`core/domain_context.py` |
| RC-02 把“目标单一Interface”误解为“A0直接改live dict” | `_current_domain_payload()`把完整`domain_context`传入paper request并参与SHA-256与真实artifact写入 | reserved keys即使不被字段级解释，也会污染paper bytes/hash，删除A0代码后旧checkpoint仍持续影响生产 | A0只写checkpoint顶层`migration_shadow.domain_context_v2`，不进入stage data；live legacy context、experiment results和paper request/hash完全不变；Gate C1才激活 |
| RC-03 文件清单只跟业务语义，未跟到serializer/validator/writer真实owner | fresh-seed allowlist在`core/checkpoint.py`；optional defaults不会materialize；HypothesisValidator/Critic重新读live context；memory无capability字段 | 声称完整传播/所有consumer/现有tests均不真实 | A0加入checkpoint owner、移出memory；A4补Validator/Critic与versioned memory；B1补stage/manifest/writer/runtime contracts |
| RC-04 新evidence taxonomy尚未与当前治理契约对齐 | `experiment_stage_contracts.py`、`experiment_manifest_contracts.py`、`artifact_validator.py`强制real non-synthetic | TC8/TC9/部分TC4即使有Adapter也不能合法过host gate | 新增B0设计冻结+B1 EvidenceQualification实现；在B0批准前当前real-data规则保持权威 |
| RC-05 激活和状态转换只有概念名，没有物理owner | A0/A2均可能写capability；Gate C1原计划要求多个文件协同切换 | candidate/frozen与legacy/v2可形成mixed state，无法证明原子激活或回滚完成 | `core/domain_context.py`独占transition；`core/settings.py::AI4SFrameworkConfig.CONTRACT_MODE`独占activation，run冻结mode/version，startup mixed-version fail closed |
| RC-06 后续批次按语义列owner，未跟到真实wire/host/asset入口 | strict v1 spec、execution package mirror、state machine/summary/evidence、dataset registry、workspace copy和CLI均有独立owner | A2 shadow会被拒绝/丢弃，B1不能一致判定，D/E缺真实asset/validator，F0可能误拿stale run或暴露holdout | A2补execution-package Seam；B1补全host owner；D/E增加Asset/Validator sets；F0冻结通用machine-readable入口和attempt ledger |

复审还确认：当前production未发现45项ID、精确task→TC答案表或runtime读取本计划；F阶段缺的是物理隔离、result schema和import guard，因此列为P2/F0，不倒灌进A0。

### Finding closure ledger（文档修订状态，不等于代码已修复）

| Finding | 本版关闭动作 | 计划状态 | 重新验收信号 |
|---|---|---|---|
| P1-01 shadow/live矛盾 | A0禁止修改live catalog/matcher/prompt/output；只构建不可消费shadow；Gate C1独立激活 | `PLAN_REVISED / CODE_NOT_STARTED` | A0前后live differential零差异 |
| P1-02 遗漏fresh-seed owner | A0加入`core/checkpoint.py`和真实fresh-seed tests，去掉顶层新mirrors承诺 | `PLAN_REVISED / CODE_NOT_STARTED` | nested v2 checkpoint->seed->resume hash一致 |
| P1-03 optional default假设错误 | 选择窄范围read-time normalizer；不改全局optional materialization | `PLAN_REVISED / CODE_NOT_STARTED` | missing/empty/explicit/pruning/mismatch table tests |
| P1-04 context写入协议缺失 | 目标Interface分为routing identity/capability/stage snapshots/host projection；定义owner/freeze/hash/resume | `PLAN_REVISED / CODE_NOT_STARTED` | traceability中每区唯一writer，无跨区写入 |
| P1-05 evidence contracts冲突 | 新增B0 dedicated design+B1a/B1b真实contract owners；B0前旧gate权威 | `PLAN_REVISED / CODE_NOT_STARTED` | class-specific正控+冒充负控，host/key/stage不变 |
| P1-06 exact consumers遗漏 | A4加入HypothesisValidator、Critic、workflow live-context path及tests | `PLAN_REVISED / CODE_NOT_STARTED` | 结构搜索完整命中表+config-drift tests |
| P1-07 memory不可验证 | memory移出A0；A4定义`memory_entry_v2`、全部callers、Legacy Reader和新test owner | `PLAN_REVISED / CODE_NOT_STARTED` | broad/narrow/cross-domain/unknown/legacy/reverse tests |
| P1-08 ExperimentSpec v1冲突 | 显式`experiment_spec_v2` shadow、v1->v2 reader、old-reader rejection和rollback stop rule | `PLAN_REVISED / CODE_NOT_STARTED` | v1 regression+v2 strict/round-trip/hash tests |
| P2-01 F不可执行/未隔离 | 新增F0 evaluation-only文件、one-way import guard和versioned result schema | `PLAN_REVISED / CODE_NOT_STARTED` | physical isolation tests通过后才运行holdout |

只有独立复审确认上述P1均被计划层关闭，Verdict变为`READY_FOR_A0`，A0才可申请实施；本表不能被用作自审通过证明。

### 第二轮三路独立复核finding closure ledger（仍只表示计划已修订）

| Finding | 根因与关闭动作 | 阻断门 | 状态/重新验收信号 |
|---|---|---|---|
| R2-A0-01 shadow进入paper bytes/hash | A0不再向live `domain_context`或stage data加reserved keys；只用checkpoint顶层`migration_shadow.domain_context_v2`；production `_current_domain_payload()`、experiment results、paper request与request hash保持byte/shape等价 | A0 | `PLAN_REVISED / CODE_NOT_STARTED`；paper request/hash differential为零 |
| R2-A0-02 A0越界做TC分类 | `CAPABILITY_CONFIG`、candidate resolver和primary/aux排序全部移至A2；A0 capability固定`unresolved/null/[]` | A0 | `PLAN_REVISED / CODE_NOT_STARTED`；A0无goal/task->TC推断 |
| R2-A0-03 malformed恢复未定义 | 非dict、`_raw`及v2 schema/hash失配不成为authority；历史非空legacy dict即使字段不完整也必须原样deep-copy，消费方用安全只读view，不得以当前Adapter覆盖；真正malformed才按已存legacy key保守重建且不从goal分类 | A0 | `IMPLEMENTED / RE-REVIEW_PENDING`；partial/extra-field/`_raw`/non-dict/no-reclassification负控 |
| R2-A0-04 schema/transition无唯一owner | 新增`core/domain_context.py`统一schema、migration、owner check、transition与hash；Adapter只给routing/capability inputs | A0/A2 | `PLAN_REVISED / CODE_NOT_STARTED`；非owner transition拒绝，resume/config drift测试 |
| R2-A0-05 activation非原子 | 新增`AI4SFrameworkConfig.CONTRACT_MODE`唯一开关（仅legacy、shadow、active）、run-frozen mode、startup compatibility check、mixed-version拒绝与run inventory | A0/Gate C1 | `PLAN_REVISED / CODE_NOT_STARTED`；Gate C1只切一处配置 |
| R2-A2-01 strict v1与v2 shadow无wire shape | v2 shadow绝不进入strict v1 dict；深化`core/experiment_execution_package.py`外层sidecar，补entry snapshot/stage boundary/explicit rejection | A2 | `PLAN_REVISED / CODE_NOT_STARTED`；executor实际收到的v1 byte/shape不变 |
| R2-A3-01 paper读取错误truth | legacy `domain_metadata`只供旧paper语义；frozen routing/contract从experiment entry/result读取，host projection只从experiment/host truth读取；B1b前为`unavailable_shadow` | A3 | `PLAN_REVISED / CODE_NOT_STARTED`；source precedence/hash mismatch负控 |
| R2-A3-02 paper schema升版未冻结 | A3新增显式v2 shadow lineage schemas和sidecar，现有v1 request/snapshot/summary/manifest/compact不改；Gate C1后才切v2 live writer | A3 | `PLAN_REVISED / CODE_NOT_STARTED`；v1 bytes/hashes回归+v2 strict round-trip |
| R2-A4-01 memory少一reader | caller inventory改为2 readers+3 writers，补`build_hypothesis_generation_context()`及独立reader tests | A4 | `PLAN_REVISED / CODE_NOT_STARTED`；五个caller均显式签名 |
| R2-B1-01 evidence基数/claim生命周期冲突 | run contract使用多来源records、requested targets和claim policy；actual validation types/validated claims只由host projection生成且非全序 | A2/B0/B1 | `PLAN_REVISED / CODE_NOT_STARTED`；multi-source与冒充负控 |
| R2-B1-02 host owner清单不完整 | B1a/B1b补artifact contracts、normalizer、validation design、state machine/summary/evidence、artifact view、review/repair/material与skills rules | B1 | `PLAN_REVISED / CODE_NOT_STARTED`；table-driven host-consumer一致性 |
| R2-DE-01 asset/validator owner缺失 | D/E owner sets新增A（asset/runnable slice）和V（validator Adapter），每slice冻结license/version/hash/profile | D/E | `PLAN_REVISED / CODE_NOT_STARTED`；无asset/profile只到L1 |
| R2-F0-01 公共入口与隔离不可证明 | 先建通用非交互CLI返回launch record/run_id；evaluation只传goal/control；workspace copy/mount明确排除holdout | F0 | `PLAN_REVISED / CODE_NOT_STARTED`；普通用户/evaluator同入口与workspace不可见测试 |
| R2-F0-02 stale result/attempt ledger缺失 | versioned suite/attempt路径、联合身份、atomic write、supersession、run/artifact/context/source hash核对 | F0 | `PLAN_REVISED / CODE_NOT_STARTED`；不得以latest目录猜run |

三路复核中有一路只审后续门而给出“A0单独READY”，但另外两路沿真实paper/hash与activation调用链发现A0阻断项。安全决策取并集：只要任一路P1可由当前源码证实，就继续修订并再次复审，不以票数覆盖证据。

# 当前端到端领域信息流

| 顺序 | 当前入口/owner | 实际字段与持久化 | 当前消费者 | 已确认问题 |
|---|---|---|---|---|
| 1 | `main.py:400-415::run_new_experiment()` | 原始 goal；空输入在 `407-412` 被替换为 protein-ligand 示例 | `DiscoveryWorkflow.run()` | 空输入悄然锚定蛋白质任务 |
| 2 | `DomainAdapter.identify_and_translate()` (`824-918`) | `user_goal`, normalized `goal`, `domain_key`, `domain_context`, keywords, language | workflow | fresh run 的合理 owner；prompt 内 catalog 仍重复 |
| 3 | `DiscoveryWorkflow._current_domain_payload()` (`2317-2342`) | 同一完整projection同时流向checkpoint与paper metadata | resume、stage schema、paper request/hash | 不能在A0向其中混入shadow；必须拆分production legacy projection与checkpoint-only shadow projection |
| 4 | `Librarian._configure_domain_state_for_search()` (`4568-4587`) | mutable `current_domain`, `domain_filter` | search/filter/source path | 已有显式 domain 仍被 `get_domain_from_goal()` 覆盖；第二份 catalog 且 tie 行为不同 |
| 5 | `build_hypothesis_stage_brief()` caller (`discovery_loop.py:2299-2314`) | `domain_key` + `domain_context` 进入 `domain_frame` | generator/judges/hypothesis artifacts | 该段传播相对完整；protein pack 只在 resolver 精确命中时启用 |
| 6 | experiment call (`discovery_loop.py:11333-11350`) | 只传 `domain` 字符串；checkpoint 虽有 full projection | coordinator / Codex executor / input builder | `domain_context` 在执行入口丢失；缺值默认 protein |
| 7 | `build_experiment_spec()` (`experiment_spec.py:81-128`) | hypothesis/domain/goal/stage/contracts | executor、resume、validator | strict spec 无 context；数据、metric、validator 只能猜测 |
| 8 | dataset/objective/result consumers | dataset plan、objective、metrics、canonical artifacts | host gates、later stages | unknown/non-protein 会落入 PDB/RMSD 或 fail-open scientific utility |
| 9 | paper call (`discovery_loop.py:11946-11955`) | routing期`current_domain_info`形成的`domain_metadata`进入request；experiment truth另由`experiment_results`进入 | paper V2 runner | `domain_metadata`会参与真实request hash但在experiment后未更新，不能承载frozen contract或host projection |
| 10 | `build_stage_input_snapshot()` / evidence packaging / writeup inputs | snapshot、manifest、`paper_context_compact` 只保留 `domain` | planner/writer/plotting/reviewer | 结构化 context 和 paper adapter 在 paper 中段丢失 |
| 11 | writer fallback/canonicalizers | writer bundle、plan、evidence IDs、文本密度 | canonical markdown | 无 domain/context guard 的 protein 固定段落和固定数值进入通用输出 |
| 12 | plotting/content review/compile | evidence brief、section packets、artifact inventory | figures、review、LaTeX/PDF | plotting/review 多数证据条件化；compile 的少量默认 caption 仍无条件 protein |

紧凑表示：

```text
user goal
  -> DomainAdapter (fresh run 唯一识别 owner)
  -> _current_domain_payload (run/checkpoint projection)
  -> Librarian [当前会重新推断/覆盖]
  -> hypothesis brief [domain_context 到达]
  -> experiment call/spec [domain_context 丢失 -> protein defaults]
  -> canonical stage artifacts
  -> paper request [domain_metadata 到达]
  -> snapshot/manifest/writeup compact [domain_context 再次丢失]
  -> writer fallback/canonicalizers [固定 protein 内容]
  -> reviewer/compile/final paper
```

# 现有领域抽象盘点

| 机制 | 当前 owner / symbol | 真实 caller 与范围 | 可直接复用部分 | 重叠或缺口 |
|---|---|---|---|---|
| Domain catalog | `agents/domain_adapter.py::DOMAIN_KEYWORDS`, `DomainAdapter.DOMAIN_CONFIG` | `identify_domain()`, `identify_and_translate()`, context/profile materialization | 15 个当前 legacy keys + `unknown`；name/focus/metrics/gaps/SOTA/sections | routing 标签和 capability ID 混在同一字符串；prompt 另有硬编码列表 |
| Domain context | `DomainAdapter.get_domain_context()` (`804-817`) | hypothesis brief、checkpoint、旧 multimodal paper adapter | 已含专业元数据和 `paper_adapter` 合并 seam | experiment/paper V2 中段不消费；production config 没有专用 paper override |
| Run projection | `DiscoveryWorkflow._current_domain_payload()` (`2317-2342`) | checkpoint/save/restore、paper request | 已覆盖 goal/domain/context/keywords/language | experiment call 没有透传；Librarian 不接受显式参数 |
| Direct retrieval inference | `domain_keywords.py::get_domain_from_goal()` | `Librarian._configure_domain_state_for_search()` | direct-entry 在没有上游 workflow 时需要一次 deterministic inference | 第二份 routing catalog；tie 处理与 adapter 不一致 |
| Strict retrieval filter | `DOMAIN_KEYWORD_WHITELIST`, `DomainKeywordFilter` | Librarian post-search filtering | evidence-backed domain filter；无规则时 include-all 降级 | 覆盖面不等于 catalog；不能被误当 routing owner |
| Hypothesis pack | `GenericHypothesisDomainPack`, `ProteinStructureHypothesisDomainPack`, resolver | benchmark context/structured hypothesis generation | resolver seam 正确；protein specialization 有价值 | 只有 protein 是专用 pack；其余多数依赖 generic/profile，不等于完整能力 |
| Benchmark profile | `core/benchmark_profiles.py` | benchmark context builder、hypothesis grounding | 可从 `DomainAdapter` 物化，已有 alias/metric/benchmark seam | unknown 默认 accuracy/rmse 偏乐观；少数领域有 override，覆盖不均 |
| Benchmark stage artifacts | `core/benchmark_stage_artifacts.py` | stage benchmark bundle normalization/materialization | metric alias registry 同时容纳 TM-score/RMSD/RMSE/accuracy/loss | 蛋白质 metric 的存在本身不是泄漏；选择默认 metric 才是问题 |
| Dataset selection | `core/dataset_selector.py` | Stage 2 helper、execution instructions | 有固定候选、provenance、manifest identity、scope guardrails | catalog resolver、candidate pool、local fallback、helper command 均固定 protein |
| Domain relevance | `core/domain_relevance.py::assess_dataset_domain_relevance()` | `ResultAnalyzer`、experiment state logic | 对 5 个领域有 keyword positive/negative 规则 | 未覆盖领域直接 relevant=True，无法表达 unverified/unsupported |
| Experiment input | coordinator/backend/Codex agent/input builder/spec | workflow experiment path和 resume | stage、artifact、sandbox、host contract 已稳定 | 只传字符串；公开默认、resume、metric/dataset fallback 为 protein |
| Paper adapter | `DomainAdapter.DEFAULT_PAPER_ADAPTER_CONFIG`; `multimodal_paper::_paper_adapter_config()` | legacy/current paper preparation helpers | 已有 `paper_adapter` seam，无需新建 PaperDomainManager | 专业 fallback 仍由 `"protein" in domain_key` 驱动，未收敛进 config |
| Paper V2 context | request/input snapshot/evidence packaging/writeup inputs | planner/writer/plotting/content-review bundles | request 已接收完整 metadata；paper subflow/lineage 设计稳定 | snapshot、manifest、compact context 丢失 metadata |
| Plotting specialization | `plotting.py` evidence-conditioned method blocks/labels | method brief、claim/evidence/feedback | 非蛋白质有 generic labels，已有负控测试 | 专业映射物理上仍在通用文件；当前不构成无条件 leak，可后续 adapter 化 |
| Writer/reviewer | `codex_draft.py`, `content_review.py` | paper planner/writer/fallback/canonicalization/review | writer bundle、grounding、section packet、fail-closed review seam 很强 | host fallback、density/canonicalizer 固定为当前 protein paper；review guard 反而应保留 |

# 单领域硬编码审计表

## 结论总表

| ID | 严重性 | 分类 | 结论/建议 |
|---|---|---|---|
| HD-01 | P0 | `NEEDS_CONTEXT_PARAMETERIZATION` | 统一 fresh-run owner 与 direct-entry fallback；显式 domain 必须优先，禁止 Librarian 二次覆盖 |
| HD-02 | P0 | `GENERIC_PATH_LEAK` | experiment public defaults/resume 的 `protein_structure` 改为 `unknown` |
| HD-03 | P0 | `NEEDS_CONTEXT_PARAMETERIZATION` | 将现有 `domain_context` 加入 experiment spec 和 stage-loop/resume 传播 |
| HD-04 | P0 | `GENERIC_PATH_LEAK` | dataset selector 不得为 unknown/non-protein 选择 protein pool/PDB fallback |
| HD-05 | P0 | `GENERIC_PATH_LEAK` | 无证据时 objective metric 不得默认为 `rmsd_mean` |
| HD-06 | P1 | `NEEDS_CONTEXT_PARAMETERIZATION` | 无 relevance rule 应是 unverified，不是 automatically relevant |
| HD-07 | P1 | `NEEDS_CONTEXT_PARAMETERIZATION` | 非蛋白质技术成功不得自动升级为 scientific usefulness |
| HD-08 | P1 | `MOVE_TO_EXISTING_DOMAIN_PACK` | 通用 Stage 2 instruction/validator 中的 PDB subset 文案改由 dataset/domain policy 注入 |
| HD-09 | P0 | `NEEDS_CONTEXT_PARAMETERIZATION` | paper request 后的 snapshot/manifest/writeup context 必须保留 domain metadata |
| HD-10 | P0 | `GENERIC_PATH_LEAK` | host fallback writer 的固定 local-memory/CASP/TM-score 段落改为 evidence-driven generic fallback |
| HD-11 | P0 | `GENERIC_PATH_LEAK` | writer canonicalizers 的固定 protein 数据、段落和数值必须删除或证据化 |
| HD-12 | P1 | `GENERIC_PATH_LEAK` | compile 的 generic artifact ID fallback caption 不得写固定 TM-score/local-memory |
| HD-13 | P2 | `MOVE_TO_EXISTING_DOMAIN_PACK` | `multimodal_paper.py` 的 protein string fallback 迁到已有 `paper_adapter` config，迁后删除旧分支 |
| HD-14 | P2 | `GENERIC_PATH_LEAK` | CLI 空 goal 应报错/重新询问，不得启动 protein-ligand 默认实验 |
| HD-15 | P2 | `PROMPT_COUPLING_DEFERRED` | 领域列表、protein-only few-shot、writer/reviewer prompt 在阶段 C 单独整改 |
| HD-16 | P1 | `NEEDS_CONTEXT_PARAMETERIZATION` | catalog breadth 不等于 capability depth；generic/unsupported 必须诚实，不一次性手写 15 个 packs |
| HD-17 | P3 | `KEEP_DOMAIN_CAPABILITY` | `DomainAdapter.DOMAIN_CONFIG[protein_structure]` 的专业 metrics/sections 保留 |
| HD-18 | P3 | `KEEP_DOMAIN_CAPABILITY` | `ProteinStructureHypothesisDomainPack` 和 exact resolver 保留 |
| HD-19 | P3 | `FALSE_POSITIVE` | benchmark artifact 中 TM-score/RMSD aliases 是合法 metric normalization，不改 |
| HD-20 | P3 | `KEEP_DOMAIN_CAPABILITY` | Stage 1 protein fixed slice/selection ID 是显式条件化的稳定 artifact ID，不改 |
| HD-21 | P3 | `KEEP_DOMAIN_CAPABILITY` | plotting 的多数 protein labels 由正向 evidence 触发，保留并维持非蛋白负控 |
| HD-22 | P3 | `FALSE_POSITIVE` | content-review protein terms 是 unsupported-term guard，不是写作内容，保留 |
| HD-23 | P2 | `KEEP_DOMAIN_CAPABILITY` | partial retrieval whitelist 和 include-all fallback 保留为独立检索策略；不再承担 routing truth |
| HD-24 | P2 | `TEST_OR_FIXTURE_ONLY` | protein fixtures 保留，但补齐非蛋白/unknown/歧义负控，修复覆盖失衡 |
| HD-25 | P3 | `GENERATED_OR_HISTORICAL` | results/checkpoints/历史计划不列为改造文件，只可作为发生证据 |

## 逐项证据卡

### HD-01 — 重复 routing truth 与 Librarian 二次覆盖

- **文件/symbol/行号：** `agents/domain_adapter.py::DOMAIN_KEYWORDS,_keyword_match()`（`15-95,708-740`）；`agents/domain_keywords.py::FALLBACK_DOMAIN_KEYWORDS,get_domain_from_goal()`（`170-186,254-267`）；`agents/librarian.py::_configure_domain_state_for_search(),search_and_verify_extended()`（`4568-4612`）。
- **主路径/触发：** 是；full workflow 已写入 `librarian.current_domain` 后调用 extended search，或任何 direct search。只要 direct fallback 从 topic 得到非 unknown，就覆盖当前值。
- **影响/动作/owner：** 同一目标可能在 workflow 与 retrieval 得到不同 key；并列时 adapter 返回 unknown，而 direct fallback 取首个。由 `DomainAdapter` 的纯 deterministic matcher 提供唯一 broad cue truth；Librarian public API 接受显式 `domain_key`，仅在参数缺失时每调用推断一次。partial whitelist 仍由 retrieval 自己拥有。
- **caller/test/置信度：** caller `discovery_loop.py:10302-10308`；已有 `test_search_and_verify_extended_consecutive_calls_do_not_reuse_previous_domain`，需加显式上游优先和 tie 负控。置信度高。

### HD-02 — experiment 缺值默认 protein

- **文件/symbol/行号：** `experiment_backend_factory.py:14-37`；`experiment_coordinator.py::run_full_pipeline,run_discovery_experiment,prepare_discovery_experiment,inspect_session_strategy,resolve_sandbox_launch_plan`（默认位于 `82,128,157,756,1669`）；`codex_experiment_agent.py::run_stage_loop,run_full_pipeline,inspect_session_strategy`（`224,512,4691`）及 resume `2923-2928`。
- **主路径/触发：** 是；direct API 未提供 domain、兼容 caller 漏传或 resume payload 缺失字段时。
- **影响/动作/owner：** 非蛋白质任务被静默解释为 protein。所有公开缺省与 resume 最终 fallback 改为 `unknown`；显式 legacy `protein_structure` 仍原样透传。owner 为现有 coordinator/backend/Codex agent，不新增 wrapper。
- **caller/test/置信度：** workflow、direct experiment、stage loop/resume；对应 backend selection/passthrough、resume 和 Codex agent tests。置信度高。

### HD-03 — experiment spec 丢失 domain context

- **文件/symbol/行号：** `DiscoveryWorkflow.run()`当前live调用约`discovery_loop.py:11454`；`experiment_execution_input_builder.py:49-70,88-197`；`experiment_spec.py:81-128,131-163`；`experiment_schema.py:20-21,126-143`；`codex_experiment_agent.py`的input builder/result mirror路径。实施前按symbol/CodeGraph重查，不把旧行号当契约。
- **主路径/触发：** 是；每次 experiment 启动和 resume。
- **影响/动作/owner：** dataset、metric、validator、executor prompt当前只得到一个overloaded string，但不能因此把context塞进strict V1。A2先由`core/experiment_execution_package.py`建立outer sibling wire，再让冻结context/contract沿Workflow→Coordinator→Codex外围metadata传播；`ExperimentExecutionInputBuilder`与executor仍只接收V1。旧payload缺sidecar保持V1-only，不重推断、不补protein。
- **caller/test/置信度：** `DiscoveryWorkflow -> ExperimentCoordinator -> CodexExperimentAgent`负责外围透传；`ExperimentExecutionInputBuilder -> ExperimentSpec v1`是必须保持不变的负控。增加outer round-trip、backend passthrough、entry/stage-boundary/resume与executor exact-V1测试。置信度高。

### HD-04 — dataset selector 无条件 protein pool/PDB fallback

- **文件/symbol/行号：** `core/dataset_selector.py::AI4S_LOCAL_CANDIDATE_PRIORITY`（`184-190`）、`PROTEIN_STRUCTURE_CANDIDATE_POOL`（`213-340`）、state/default（`345-369,478-489`）、`_build_ai4s_datasets_candidates()`（`1319-1437`）、`_build_candidate_pool()`（`1477-1500`）、`_resolve_catalog_domain()`（`1502-1507`）、helper/CLI（`2581-2611`）。
- **主路径/触发：** 是；Stage 2 dataset helper 对任何 domain，尤其 unknown/non-protein。
- **影响/动作/owner：** 非蛋白质拿到 PDB 或远程 protein candidate；科学任务失配且可能污染后续 paper。只有显式 `protein_structure` 才可访问 protein pool/PDB local fallback；其他 key 仅接受 catalog 中 domain-tag 匹配且 ready 的候选，没有则输出可验证的 `unsupported_domain_no_fixed_candidate` 并 fail closed。保持现有 dataset IDs 和 manifest identity。
- **caller/test/置信度：** execution input Stage 2 helper、dataset selector CLI；现有 7 个 selector tests 全无 non-protein candidate control，需新增。置信度高；当前可用 catalog 状态来自只读文件快照，未来可能变化。

### HD-05 — objective 默认 RMSD

- **文件/symbol/行号：** `agents/experiment_objective.py::_guess_primary_metric()`（`704-711`）；SOTA extraction prompt preference `492-524` 属于阶段 C。
- **主路径/触发：** 是；目标/文本没有 accuracy、loss、rmsd 明示时。
- **影响/动作/owner：** 材料、气候、天文等任务被要求暴露 `rmsd_mean`。代码 fallback 改为：优先 benchmark evidence/显式 metric/domain profile，其次 `unknown`/空值；不凭 domain 字符串猜 protein metric。protein 显式 profile 仍返回 RMSD/TM-score。
- **caller/test/置信度：** `CodexExperimentAgent.run_full_pipeline():588-593`；新增 protein 正控与材料/天文负控。置信度高。

### HD-06 — relevance 未覆盖领域自动通过

- **文件/symbol/行号：** `core/domain_relevance.py::DOMAIN_RELEVANCE_CONFIG,assess_dataset_domain_relevance()`（`6-120,123-171`）。
- **主路径/触发：** 是；domain 不在五个规则中。
- **影响/动作/owner：** astronomy/computational chemistry/unknown 等数据无需证据就 `relevant=True`。保持已有 evidence-backed 规则；无规则返回 `required=True` 或三态 `unverified`（具体结构复用现有 dict），stage transition 不得把 unverified 当 positive。不要为了覆盖 catalog 机械添加未测试关键词表。
- **caller/test/置信度：** `ResultAnalyzer` 和 experiment state consumer；需更新 positive/hard-negative/unsupported tests。置信度高。

### HD-07 — 一般技术成功自动标记 scientific useful

- **文件/symbol/行号：** `agents/result_analyzer.py::assess_scientific_utility()`（`317-414`），尤其 `333-338,364-387`。
- **主路径/触发：** 是；真实、schema-valid、metric-valid 且不进入 protein/RMSD 分支。
- **影响/动作/owner：** 非蛋白结果可同时得到 `scientific_useful=True` 和 `verdict=technical_only`，语义矛盾并可能抬高 stage evidence。保留 technical success，但只有 domain-specific/profile-defined metric 与 relevance/benchmark evidence满足时才 scientific useful；未知 capability 返回 `technical_only_unverified` 且 false。
- **caller/test/置信度：** experiment result analysis/host summaries；增加材料指标正控、unknown 技术成功负控、protein RMSD 正控。置信度高。

### HD-08 — 通用 Stage 2 路径写死 PDB 子集文案

- **文件/symbol/行号：** `experiment_execution_input_builder.py:357-376`（`374`）；`core/experiment_validator_texts.py:1100-1105`（`1103`）；`core/artifact_validator.py:125-129`（`127`）；`dataset_selector.py:2096-2103`（`2101`）。
- **主路径/触发：** 是；所有 Stage 2 input/validator guidance，或 ai4s_datasets source。
- **影响/动作/owner：** 即便候选是材料/气候数据，executor/validator 仍看到 PDB-specific contract。通用句只要求“subsets/splits 放在 metadata，不替换固定 candidate identity”；蛋白质 PDB 文案由 selected candidate/domain capability 附加。canonical artifact keys 和 stage contract 不变。
- **caller/test/置信度：** Stage 2 input builder、validator text snapshots、artifact validator tests；置信度高。

### HD-09 — paper v1中段丢失专业metadata，且routing metadata不能冒充experiment/host truth

- **文件/symbol/行号：** `paper_stage_v2/input_builder.py:52-94,97-170`；`evidence_packaging.py:3027-3110`；`writeup_inputs.py:2239-2277`。
- **主路径/触发：** 是；每个 paper V2 run。
- **影响/动作/owner：** planner/writer/plotting无法读取frozen专业context，但`domain_metadata`来自routing期且会进入v1 request hash，不能在A0加shadow，也不能承载experiment后host truth。A3新增并行v2 shadow schemas：routing/contract从experiment entry/result sidecar取，host projection只从host-owned experiment results取；现有v1 request/snapshot/manifest/compact与visible inputs不改。
- **caller/test/置信度：** workflow/coordinator result view -> runner v2 shadow input -> evidence packaging shadow -> compact shadow；新增v1 byte/hash零漂移、source precedence、stale domain metadata、projection unavailable/tamper和metadata-not-evidence tests。置信度高。

### HD-10 — host fallback writer 无条件写 protein paper

- **文件/symbol/行号：** `codex_draft.py::_host_writer_fallback_expansion_sentences()` 与 section map（`3650` 附近、`3715-3880`）；`_host_writer_section_paragraphs()`（`4071-4127`）；`_build_host_fallback_writer_output()`（`4130-4182`）；触发 caller `14083-14123`。
- **主路径/触发：** 是；writer missing/empty output 被允许 host fallback 且 schema validation成功时。
- **影响/动作/owner：** 非蛋白论文会出现 low-homology、single-sequence folding、pair-bias、CASP14、TM-score。host fallback 只可重述 writer bundle 中的 claim/evidence/visual/citation labels 和 `paper_context_compact`；没有专业证据就用领域中立的 bounded prose，不能生成新科学内容。protein 专业段落由真实 packet/adapter 提供。
- **caller/test/置信度：** `run_codex_writer_draft()`；已有 fallback 密度/卫生 tests，但需新增 materials/astronomy no-protein-token 与 protein evidence正控。置信度高。

### HD-11 — 正常 writer canonicalization 也可注入固定 protein 内容

- **文件/symbol/行号：** `_EARLY_SECTION_REPLACEMENTS`（`10151` 起）；`_canonicalize_intro_related_methodology_paragraphs()`（`10530-10733`）；`_canonicalize_long_experiments_paragraphs()`（`10998-11099`）；`_canonicalize_experiments_paragraphs()`（`11324-11369`）；callers `11679-11759,11972-11988`。
- **主路径/触发：** 是；正常 writer markdown canonicalization 或 density hydration。触发是通用 prose-hygiene phrases、known result references/word count，而不是明确 protein context。
- **影响/动作/owner：** 可覆写为固定八个 targets、CASP14、TM-score 数值和 local-memory mechanism。删除固定 paper-specific段落/数值；canonicalizer 仅做结构、去模板、引用/公式/段落预算清理，scientific content 必须从原文与 frozen evidence抽取。必要的 protein rewrite 迁到 evidence-conditioned adapter helper，不保留双轨。
- **caller/test/置信度：** writer normalization/hydration；大量现有 canonicalization tests 需改为 synthetic evidence-driven fixtures，并增加非蛋白负控。置信度高。

### HD-12 — compile 默认 caption 泄漏

- **文件/symbol/行号：** `core/paper_stage_v2/compile.py::_artifact_caption_text()`（`2395-2432`），`main_result_table` / `main_ablation_effects` 默认 caption 位于 `2411-2422`。
- **主路径/触发：** 是；caption 为空或以 `summarize` / `provide` 开头且使用通用稳定 artifact ID。
- **影响/动作/owner：** 非蛋白 artifact 得到 TM-score/local-memory caption。默认 caption 改为通用 baseline/model/ablation 描述；专业 caption 必须来自 artifact plan/adapter/visible evidence。稳定 artifact ID 保留。
- **caller/test/置信度：** compile figure/table hydration；新增材料 artifact caption negative control 和 protein supplied-caption正控。置信度高。

### HD-13 — paper adapter 被 domain-string compatibility fallback 绕过

- **文件/symbol/行号：** `multimodal_paper.py::_hypothesis_seed_adapter_config()`（`1412-1441`）、`_use_default_protein_reference_story()` 与 reference helpers（`1731-1873`）；目标 seam `domain_adapter.py:108-253,804-817`。
- **主路径/触发：** 是，但只有 domain key 包含 `protein` 且 adapter section 为空时；不会直接污染明确非蛋白 key。
- **影响/动作/owner：** 不是当前非蛋白 leak，而是专业能力落在错误层、阻碍未来 top-level routing。把现有 ESMFold/local-memory/reference-story配置填入 `DOMAIN_CONFIG['protein_structure']['paper_adapter']`；调用者只读 adapter，迁移测试通过后删除 substring fallback。
- **caller/test/置信度：** seed markdown/reference selection；已有 non-protein adapter tests `228,713` 可扩展。置信度高。

### HD-14 — 空 CLI goal 变成 protein-ligand 任务

- **文件/symbol/行号：** `main.py::run_new_experiment()`（`400-415`），具体 fallback `407-412`。
- **主路径/触发：** 是；CLI/交互输入为空。
- **影响/动作/owner：** 用户没有选择课题却启动具体生物任务。交互模式重新询问或明确退出；命令行空参数报错。若保留示例，只放文档并标成示例，不作为 runtime fallback。
- **caller/test/置信度：** main entry tests；置信度高。

### HD-15 — prompt coupling（阶段 C）

- **文件/symbol/行号：** `domain_adapter.py::identify_domain(),identify_and_translate()`（`745-802,824-918`）重复 label descriptions/examples；`librarian.py::_generate_multi_strategy_queries()`（`3072-3109`）只有 protein/MD few-shot；`core/prompts.py::generator_analyze_sota()`（`20-28`，有实际 caller）、`paper_related_work()`（`267-279，无仓库 caller`）、`domain_identify()`（`382-388，无仓库 caller`）；`experiment_objective.py:492-524`；paper planner/writer/revision/plotting/reviewer prompt builders。
- **主路径/触发：** 部分是（generator analyze、Librarian、objective、paper prompts），部分无 caller。
- **影响/动作/owner：** 示例锚定和 label drift；但在 context contract 未稳定前改 prompt 会把输入缺失伪装成措辞问题。阶段 C 才从 canonical catalog/context/evidence注入；无 caller prompt 优先删除或委托，而不是维护另一份 truth。
- **caller/test/置信度：** `agents/generator.py:98` 是 `generator_analyze_sota` caller；CodeGraph/rg 未发现 core paper/domain prompt caller。置信度高，未来 refactor 后需重新查 caller。

### HD-16 — catalog breadth 与 capability depth 不一致

- **文件/symbol/行号：** `DomainAdapter.DOMAIN_CONFIG:257-593`；`hypothesis_domain_packs.py:926-937`；`benchmark_profiles.py:683-765`；`dataset_selector.py`；`domain_relevance.py:6-120`。
- **主路径/触发：** 是；除 protein 之外的大多数 catalog key。
- **影响/动作/owner：** 系统能命名 15 个领域，不代表拥有 15 套 dataset/validator/writer。保持 generic pack；为每个 consumer输出受schema约束的capability status（unresolved/candidate/resolved/frozen/unsupported）与run-local contract status。没有真实资产时contract=`blocked`并fail honestly。不要一次性复制 15 个 packs；新增专用能力应由数据、benchmark和测试证据单独批准。
- **caller/test/置信度：** end-to-end all stages；置信度高。各领域真实科学深度仍需后续数据/专家验证。

### HD-17 — 合法 protein domain config

- **文件/symbol/行号：** `domain_adapter.py:258-278`。
- **主路径/触发：** 仅 `domain_key == protein_structure` 的 context/profile消费。
- **影响/动作/owner：** metrics、PDB/CASP sections、AlphaFold/RoseTTAFold baselines 为专业能力。保留，并在阶段 B 把散落专业配置迁回其 `paper_adapter` 子树。
- **caller/test/置信度：** context、benchmark profile、hypothesis brief；置信度高。

### HD-18 — 合法 protein hypothesis pack

- **文件/symbol/行号：** `hypothesis_domain_packs.py:297-923,926-937`。
- **主路径/触发：** resolver 精确匹配 `protein_structure`。
- **影响/动作/owner：** 对 protein 的 task/metric/benchmark/grounding专业化有价值，非匹配返回 generic。保留，不全局替换 protein 字符串；未来 top-level routing 时必须由窄 capability evidence 选择，不能把所有 AI4Bio 映射到它。
- **caller/test/置信度：** benchmark/hypothesis grounding tests；置信度高。

### HD-19 — benchmark metric aliases 是 false positive

- **文件/symbol/行号：** `core/benchmark_stage_artifacts.py:15-78`。
- **主路径/触发：** 仅当 payload 实际声明对应 metric。
- **影响/动作/owner：** alias 表同时包含 protein 和 generic metrics，不会自行选 RMSD。保留；默认选择问题由 objective/profile处理。
- **caller/test/置信度：** benchmark bundle normalization；置信度高。

### HD-20 — Stage 1 protein fixed slice 是合法稳定能力

- **文件/symbol/行号：** `core/stage1_dataset_slice.py:138-164`。
- **主路径/触发：** entry name 是 `protein_structures` 且 domain tokens 同时含 protein/structure。
- **影响/动作/owner：** stable `protein_structure_stage1_fixed_four_file_panel` 是 artifact identity，不影响非蛋白 path。保留原 ID、paths和 tests。
- **caller/test/置信度：** `tests/test_stage1_dataset_slice.py`；置信度高。

### HD-21 — plotting 专业词多数由 evidence 触发

- **文件/symbol/行号：** `plotting.py:_method_figure_publication_safe_titles()`（`3710-3776`）、`_method_figure_evidence_component_phrases()`（`3837` 起）及 local method blocks。
- **主路径/触发：** 是；只有 brief/feedback/hypothesis/claim/planning unit 的正向词命中才添加 ESMFold、pair-bias、TM-score 等 label；否则使用 Input data/Method module/Model analysis/Validation。
- **影响/动作/owner：** 当前是 evidence-conditioned capability，不应删除。阶段 A 将 context送达后，可再让 adapter提供规范 label，但仍需保留 evidence gate。
- **caller/test/置信度：** 已有 `test_method_figure_prompt_framework_is_domain_neutral_for_non_biological_ai4s`、`test_local_method_figure_redraw_is_ai4s_generic_without_protein_defaults` 等。置信度高。

### HD-22 — content review 的 protein terms 是防泄漏守卫

- **文件/symbol/行号：** `content_review.py:1190-1254`；`evidence_packaging.py:112-118` 有相同 formula inventory terms。
- **主路径/触发：** review/formalization 检查；当文稿出现该 term 且 packet 没有支持时产生 issue。
- **影响/动作/owner：** 删除会削弱负控。保留；未来可扩展为 adapter term guards，但不能先删现有 protein guard。
- **caller/test/置信度：** `test_content_review_full_fails_closed_on_unsupported_domain_term_exact_hit` 等；置信度高。

### HD-23 — partial whitelist 是检索策略，不是 catalog 缺陷修复点

- **文件/symbol/行号：** `domain_keywords.py:4-167,189-251`。
- **主路径/触发：** 只在 Librarian 启用 strict domain filter；无 config 时 include-all。
- **影响/动作/owner：** include-all降低 precision 但避免无证据 whitelist 的 false negative；现有 gap register 已说明覆盖不均。保留 partial policy，新增观测/测试；只删除它的 direct routing truth职责。
- **caller/test/置信度：** Librarian post-search filter、domain keyword tests；置信度高。

### HD-24 — protein tests/fixtures 保留但覆盖失衡

- **文件/symbol/行号：** `tests/test_paper_stage_v2_runner.py` 多处 protein fixture；`tests/test_multimodal_paper_adapter.py` 已有 non-protein cases；`tests/test_dataset_selector.py:4-155` 无 non-protein candidate test。
- **主路径/触发：** 测试代码，不进入 production。
- **影响/动作/owner：** 不能删除蛋白质回归；应新增同构的 materials/climate/astronomy/unknown/cross-domain negative controls，尤其 host fallback、canonicalizer、dataset和resume。
- **caller/test/置信度：** pytest collection 未在本轮运行；selector 名由静态文件确认。置信度高。

### HD-25 — 生成物和历史材料不作为源代码改造对象

- **文件/symbol/行号：** `results/`、`experiment_results/`、`tmp/`、`run_logs/`、checkpoint、缓存、`paper_v2_change` 历史计划等。
- **主路径/触发：** 不是 source owner；可能记录过去输出。
- **影响/动作/owner：** 不全局清理、不作为改造文件、不以旧输出替代当前代码事实。只有能与当前可达路径对齐时才作为泄漏证据。
- **caller/test/置信度：** 不适用；置信度高。

# 目标架构边界

## 一句话目标

一个 workflow 接收用户目标；一个 routing Module 只识别一次；一个稳定的 `domain_context` Interface 把“属于哪个大领域、当前具体任务是什么、主要和辅助任务能力是什么、证据与验证上限是什么”传给所有阶段；15 个 Domain Adapter 与九类可组合 Task Capability Adapter 只在同一个 Seam 后提供差异，不拥有自己的 workflow。

## 最终 Agent 架构

```text
用户研究目标
    |
    v
DomainAdapter / Routing Module
    输出唯一、可持久化的 domain_context
    |-- top-level domain_key      例如 ai4materials
    |-- task_descriptor           例如 crystal formation-energy prediction
    |-- primary_capability_key    例如 tc3_property_state_prognostics
    |-- auxiliary_capability_keys 例如 [tc5_spatiotemporal_forecasting]
    |-- resolution/provenance     resolved / ambiguous / unknown
    |-- execution/evidence/evaluation/validation policy
    |-- retrieval / experiment / paper capability snapshots
    |
    +-------------------- 共享同一份 context ---------------------+
    |              |                 |                 |           |
    v              v                 v                 v           v
Librarian       Generator       Experiment Executor   Paper       Checkpoint
检索Adapter      假设Adapter       共享五阶段执行器       Writer      Resume
                                      |
                                      v
                              Host-side Supervisor
                         独占阶段判断与 stage transition
```

这里没有 15 条领域执行线，也没有 45 条任务执行线。`Librarian`、`Generator`、experiment executor、host supervisor 和 paper-stage 永远只有一套；变化集中在 `domain_context` 后面的 Domain Adapter 与 Task Capability Adapter 中，获得两个结果：

- **Leverage：** 一次改进共享 experiment/paper Module，15 个领域都受益。
- **Locality：** 某个领域的 dataset、metric、validator 或写作术语变化，只改该领域 Adapter 和对应测试，不改 workflow。

## 共享 control plane 与子领域 Adapter 的职责

| 共享 control plane Module 继续拥有 | Domain Adapter 通过统一 Interface 提供 | Task Capability Adapter 通过统一 Interface 提供 |
|---|---|---|
| workflow/stage 编排、checkpoint/resume、host judgment、phase FSM、artifact path/key/schema、failure/repair routing、paper subflows、lineage/hash、review/compile/publish gate | scientific object/vocabulary、source/filter hints、provenance/leakage/risk、domain relevance、scientific sufficiency、plot/writing terminology | execution mode、allowed evidence classes与source roles、benchmark/protocol shape、metric roles、baseline type、validator profile shape、optional artifacts |

关键约束：control plane 只读取显式结构和 capability status；不得自己猜 PDB、RMSD、TM-score、ESMFold 等。任何 Adapter 都不得改变 host ownership、phase order、canonical artifact keys 或 paper subflow。

## 目标态只有一个`domain_context_v2`；迁移期sidecar物理隔离

目标态不增加`TaskContext`、`ScienceContext`或第二个manager。但A0不能把目标字段直接塞进当前live legacy dict或stage data：迁移期保留未变的legacy `domain_context`作为production authority，只在checkpoint顶层`migration_shadow.domain_context_v2`保存影子；Gate C1后才由v2成为唯一live Interface。v2内部按写权限和生命周期分区：

| 内部区域 | 必需内容 | 唯一writer/freeze规则 |
|---|---|---|
| `routing_identity` | `domain_key/secondary_domain_keys/task_descriptor/resolution/identity_hash` | `core/domain_context.py::build_routing_identity()`写一次；resume只恢复；task descriptor不回写后续结果 |
| `capability_resolution` | `status/primary/auxiliary/source_refs/version/payload_hash` | `transition_capability_resolution()`是唯一writer；A0固定unresolved；A2按合法状态机resolve/freeze |
| `stage_snapshots` | retrieval/hypothesis/experiment/paper的统一snapshot record | 各stage owner只通过`write_stage_snapshot()`写自己的key；每个record含version/status/owner/source refs/config fingerprint/hash/payload |
| `host_validation_projection` | current stage、gate status、qualified sources、validated claims、validation types、source refs/hashes | 只由现有host supervision+artifact gate派生；router/executor/writer不得写 |
| `legacy_projection` | 旧domain key与映射provenance | 只供迁移/兼容/diff；不参与target fresh-run分类 |

`execution_mode/allowed_evidence_classes/selected_evidence_sources/evaluation_protocol/external_execution_required/risk_policy/requested_validation_targets/claim_policy`属于experiment snapshot内的versioned`RunLocalTaskContractV2`，不是fresh router可提前填写的顶层事实。实际qualified sources、validation types与validated claims只属于host projection，不进入immutable identity hash。

迁移时刻意存在一段shadow双表示，但production authority必须唯一：

1. A0中live legacy fields仍是唯一production truth；`_current_domain_payload()`不含shadow，paper request/hash不变。
2. workflow生成独立migration-shadow record，`core/checkpoint.py`只在checkpoint顶层`migration_shadow.domain_context_v2`做save/load/fresh-seed/resume；stage `data`完全不含shadow；A0 capability固定unresolved。
3. `AI4SFrameworkConfig.CONTRACT_MODE`是唯一开关，run创建时冻结；payload的activation state只是记录，mixed version fail closed。
4. Gate C1后v2 identity才成为authority，顶层legacy fields只能由一个builder派生；mismatch必须fail closed或统一重建并记录，caller不能自行选择。
5. 若兼容期保留单数`capability_key`，它只能是active context的documented derived alias，不能成为第二writer。

这个Interface通过删除测试：若删除，routing、dataset、metric、paper specialization与host claim ceiling会重新散落到多个caller。因此应提高其Depth；分区是写权限协议，不是新增平行Module。

## top-level domain 与 narrow capability 必须分开

- A0期间live`DOMAIN_KEYWORDS/DOMAIN_CONFIG/prompt labels/matcher`保持原样；只新增`TARGET_DOMAIN_CONFIG/LEGACY_DOMAIN_KEY_MAP`供routing sidecar和tests。`CAPABILITY_CONFIG`与candidate resolver到A2才加入，并只能经唯一transition writer改变状态。Gate C1后target domain config才产生new-run broad key；legacy map只读旧payload。
- `domain_key=ai4bio` 只说明大领域，不自动等于 `primary_capability_key=tc1_structure_interaction`，更不自动等于旧`protein_structure`能力。
- `domain_key=ai4engineering` 也不能因为旧值是 `fluid_dynamics` 就默认所有工程任务都使用CFD dataset/metric。
- primary/auxiliary capability由当前goal、task descriptor、文献/benchmark evidence和已注册能力共同决定。
- legacy checkpoint只在映射无歧义时转换top-level key：例如 `protein_structure -> ai4bio`、`materials_design -> ai4materials`。`mrna_lnp`、`molecular_dynamics`、`drug_design`、`catalysis`、`fluid_dynamics`、`electronics`等跨多个top-level领域的旧值按现有METH-022 oracle降级为`unknown`，不得猜父领域。
- 旧窄值可以在证据充分时由Legacy Reader转换为对应Task Capability Adapter或专业记录，但不能继续兼任top-level routing label，也不能绕过primary/auxiliary组合规则。

## 跨领域任务能力层：九类可组合 Task Capability Adapter

这九类能力是面向广泛AI4S任务的共享执行与评价抽象，45项holdout只是对其覆盖面的后续检验，不是其生产映射表。每类能力只能通过同一个`domain_context` Interface向shared experiment/paper Modules提供结构化策略；领域科学语义仍由Domain Adapter提供。

| ID / key | 能力族 | 共用的实验/评价形态 | 不能替代的领域差异 |
|---|---|---|---|
| `TC1 / tc1_structure_interaction` | 结构预测、对接、构象集合 | geometry/pose/interface/ensemble protocol，结构泄漏和物理可行性 | 生物结构、化学对接各自的对象、数据、判据与术语 |
| `TC2 / tc2_generative_inverse_design` | 生成设计、逆向设计、候选发现 | validity/novelty/diversity、多目标、稳定/可制造/可合成约束 | 分子、晶体、电池材料的真实可行性和外部验证上限 |
| `TC3 / tc3_property_state_prognostics` | 属性预测、状态估计、退化预测 | regression/classification/survival/prognostics、校准、单位与误差 | 亲和力、SOH、EHR、育种性状等不同分析单位与风险 |
| `TC4 / tc4_surrogate_operator_digital_twin` | 仿真代理、神经算子、数字孪生 | field/operator mapping、守恒/约束、fidelity、速度-精度 | 物理、气候、工程、机器人各自的方程、边界条件和可信度 |
| `TC5 / tc5_spatiotemporal_forecasting` | 时空/序列预测与稀有事件 | temporal/spatial split、horizon、future leakage、skill/calibration | 气候、海洋、地震、农业、设备退化的观测和有效性 |
| `TC6 / tc6_multimodal_detection_decoding` | 多模态表征、检测、分类、解码 | modality alignment、entity/subject split、校准、缺失模态 | 医疗隐私、神经个体差异、天文观测、农业域移等 |
| `TC7 / tc7_inverse_inference_reconstruction` | 科学逆问题、参数推断、重建 | posterior/uncertainty、ill-posedness、non-uniqueness、resolution | 宇宙学、地球物理、神经连接组的先验和物理解释 |
| `TC8 / tc8_formal_reasoning_verification` | 形式推理、证明生成、证明搜索 | formal library、proof state、machine checker、success/timeout | 具体证明系统、library版本、允许公理和proof validity |
| `TC9 / tc9_embodied_interaction_control` | 具身交互、控制、规划、世界模型 | environment/trajectory/policy、success/safety、sim-to-real | 机器人、BCI的交互对象、伦理安全和hardware ceiling |

组合规则：

1. routing期允许capability为candidate/generic；experiment preflight冻结时每个受支持run必须恰有一个primary capability，确有证据时添加0-N个canonical排序/去重的auxiliary capabilities。F2中的组合只是审查预期，不是production映射。
2. Domain Adapter提供科学对象、provenance、risk、domain relevance与paper terminology；Task Capability Adapter提供execution/evaluation shape。组合冲突时使用更严格风险、更保守验证上限和更完整validator。
3. `execution_mode/allowed_evidence_classes/selected_evidence_sources/evaluation_protocol/external_execution_required/risk_policy/requested_validation_targets/claim_policy`必须在`RunLocalTaskContractV2`中动态解析并冻结；实际`validation_types[]`与validated claims只由host projection派生。B0/B1完成前，当前real non-synthetic contract继续权威，Adapter不能自行放行simulation/formal/interactive。
4. writer只能读取source-hash匹配的host projection并使用`validated_claim_types[]`：`computationally_validated`、`simulation_validated`、`retrospectively_validated`、`formally_verified`、`hardware_validated`、`experimentally_validated`或`clinically_validated`等是可并列类型，不是简单全序，也不能由executor提升。
5. 具体dataset、benchmark、baseline、metric、split、许可、算力和外部验证资产不在本轮编造；它们由当前目标、文献、可用数据和benchmark evidence动态形成run-local task contract，并经真实代码与实验验收。不得为45项预填。

## owner、传播和 fallback

1. **Fresh-run owner：** A0不改变`DomainAdapter.identify_and_translate()`的live结果；Adapter提交routing facts给`core/domain_context.py`构建隔离sidecar。Gate C1后才切换target routing；不创建`DomainManager`。
2. **Resume owner：** checkpoint中的valid sidecar优先；由`_restore_current_domain_info_from_checkpoint_payload()`兼容读取，不借用instance旧状态。malformed按legacy key保守重建而不按goal分类；active frozen contract不得重解析。
3. **Projection/persistence：** `_current_domain_payload()`只负责legacy production projection；A0新增`_current_domain_migration_shadow()`单独返回shadow record；`core/checkpoint.py`把它写在checkpoint顶层而不是`data`，fresh-seed只复制通过校验的top-level shadow。A0不依赖stage optional default materialization。
4. **Direct-entry exception：** Librarian只有在没有显式context时才调用同一个deterministic matcher一次；其他下游阶段不重新推断。
5. **Stage snapshot：** 每个阶段owner用统一snapshot record冻结实际消费的payload和hash；后续配置变化不能改写本run语义。
6. **Experiment：** A2新增`ExperimentSpecV2`和`RunLocalTaskContractV2` outer sidecar；strict v1 spec与executor input保持production到Gate C1。最终选择写入canonical artifacts，`run_manifest_json`记录contract version/hash/source refs。
7. **Paper：** A3先建立并行v2 shadow lineage，现有v1 request/hash不变；frozen routing/contract与host projection从experiment results/host truth读取，legacy `domain_metadata`不能冒充。writer同时读取真实evidence，Adapter只提供专业语言和显示规则。
8. **Unknown/ambiguous：** literature/hypothesis可使用generic能力继续探索；结构证据不足/歧义时capability保持unresolved/candidate且contract=`blocked`，已识别能力但缺已注册dataset/metric/validator时也为`blocked`；只有Interface无法表达/验证时contract才`unsupported`。不得生成伪证据；paper只能写当前真实evidence边界。

## 一个领域 Adapter 的完整 Interface

每个top-level领域最终必须满足同一张表，而不是自行定义流程：

| 能力面 | Adapter必须提供 | 共享Module负责 |
|---|---|---|
| Routing | broad cues、合法top-level key、歧义规则 | DomainAdapter解析/持久化 |
| Retrieval | source eligibility、query hints、可选strict filter及hard negatives | Librarian检索、去重、排序、记录provenance |
| Hypothesis | scientific lens、task-specific quality/grounding hints | Generator/Judge生成、批判、选择 |
| Dataset | 可追溯候选、loader、split policy、leakage rules | DatasetSelector物化plan/manifest |
| Benchmark | benchmark ID、protocol、comparison legality | Benchmark Module解析并冻结bundle |
| Metric | name、direction、unit、aggregation、uncertainty要求 | Objective/ResultAnalyzer读取和验证 |
| Baseline | 至少一个公平可执行或可核验baseline | shared experiment stages执行/比较 |
| Validator | domain relevance、scientific sufficiency、negative controls | host validator/transition gate执行，不交给executor自判 |
| Plot/Table | label、unit、cohort/ablation语义 | shared plotting/table Module渲染 |
| Paper | terminology、section guidance、reference story、unsupported-term guards | shared writer/reviewer/compile/publish pipeline |
| Reproducibility | seed、version、data/source、hardware/compute假设 | shared manifests/checkpoint/artifact contracts |

## 保持不变的结构

- experiment five-stage order、hard phases、host gate和canonical artifacts保持不变。
- paper request -> governance -> evidence packaging -> artifact planning/plotting -> writeup materialization -> planner/writer -> reviews -> compile/page/publish gate 的subflow和所有权保持不变。
- `GenericHypothesisDomainPack` / `ProteinStructureHypothesisDomainPack`的专业实现保留；routing Module在组合Domain Adapter与Task Capability Adapter时冻结`hypothesis.pack_key`，resolver消费该显式快照，不再从top-level `domain_key`或domain字符串二次猜测。
- stable dataset/artifact IDs保持不变；只修复错误的选择条件。
- 在框架和3领域pilot完成前不新增生产目录或15个新文件。若后续单文件配置破坏Locality，再基于真实重复和删除测试提出拆分，并单独请求用户批准；不能预先建立plugin framework。

# 15 个领域的完成定义与分波次路线

## “完整能力”不是只有一个label

实施能力与holdout结果共用五级证据口径，但45项在F阶段首次黑盒运行前统一保持`HOLDOUT / NOT RUN`，不能因开发期定向优化提前升级。某项黑盒运行真实达到L4后才能在矩阵标记通过；一个领域的三项全部通过后，该领域才能在F3标记完成：

| 等级 | 定义 | 是否可宣称该任务完成 |
|---|---|---|
| L0 Routed | top-level routing/context可用 | 否 |
| L1 Research-ready | retrieval + hypothesis Adapter有正负测试 | 否 |
| L2 Experiment-ready | 至少一个真实可追溯task family具备dataset/benchmark/metric/baseline/protocol/validator | 否 |
| L3 Paper-ready | evidence能驱动专业plot/table/writer/reviewer且无跨领域泄漏 | 否 |
| L4 End-to-end verified | 中英文goal、failure/resume、真实受控experiment和完整paper package全部通过 | 是 |

“最终各领域任务都具备完整能力”在本项目已冻结为：F2列出的45个holdout任务通过正常入口逐项达到L4，且F1九类共享TC、F4横向不变量和no-hardcode检查全部通过。D/E开发探针只验证框架并引导定向优化，不得使用或冒充holdout成绩；45项之外的新任务也不自动继承完成状态。

## 统一波次

| 波次 | top-level领域 | 首个reference task family（实施前冻结真实数据/benchmark） | 选择原因 |
|---|---|---|---|
| D / pilot | `ai4bio`、`ai4materials`、`ai4climate` | 现有protein structure回归；与holdout精确任务不同的material-property开发探针；generic spatiotemporal-forecast开发探针 | 覆盖结构、静态材料属性、时空场三种差异明显形态，用于反证Interface；三者均不计入45项成绩 |
| E1 | `ai4chem`、`ai4physics`、`ai4energy`、`ai4engineering` | quantum/reaction property；physics simulation；energy material/system；engineering design/simulation | 共享连续数值/物理约束，但dataset、unit和validator不同 |
| E2 | `ai4medicine`、`ai4neuroscience`、`ai4agriculture` | medical prediction/imaging；neural decoding；crop/yield/disease prediction | 涉及人类/生物数据、伦理和统计单位，需更严格provenance/privacy规则 |
| E3 | `ai4astronomy`、`ai4geoscience`、`ai4ocean` | celestial detection/classification；seismic/geoscience inference；ocean forecast | 观测、时空和不确定性语义不同，可复用部分climate基础但不能复制指标 |
| E4 | `ai4math`、`ai4robotics` | theorem/formal reasoning；scientific/lab robotics planning-control | 一个以形式验证为主，一个以交互/控制为主，用于证明框架不只支持普通监督学习 |

每个波次都只修改共享Module中的Adapter记录/解析和对应测试；不得创建`workflow_ai4chem.py`、`paper_ai4chem.py`等领域平行路径。

# 文件级改造单：阶段 A——框架先行

阶段 A 建立共享框架的 Interface：top-level domain与narrow capability分离、唯一owner、显式context传播、stage snapshot和兼容reader。不得同时修改protein prose、prompt示例、dataset pool或科学判定逻辑。所有exact-key consumer完成兼容之前，新top-level catalog只处于shadow/readiness状态，不能提前成为production output。

## A0 — `domain_context` v2 Interface 与 legacy 兼容（先定义大框架）

### `core/domain_context.py`（A0新增；目标context的唯一契约Module）

- **唯一职责：** `domain_context_v2` schema、canonical serialization/hash、Legacy migration、owner/transition validation、stage snapshot write与本Module拥有的mode/context-version兼容检查。它不拥有领域catalog、prompt、dataset、metric、validator、其他Module版本或科学结论。
- **A0新增symbol：** `DOMAIN_CONTEXT_V2_SCHEMA_VERSION`、`build_routing_identity()`、`build_unresolved_domain_context_v2()`、`normalize_domain_context_v2()`、`validate_domain_context_v2()`、`is_usable_legacy_domain_context()`、`canonical_domain_context_hash()`、`assert_domain_context_contract_compatibility()`、`transition_capability_resolution()`、`write_stage_snapshot()`。后两者在A0必须已存在并fail closed：shadow mode只允许保持unresolved且禁止任何stage snapshot write；A2/后续批次才按已批准状态机开放合法transition/owner。
- **A0 capability语义：** 只能是`status="unresolved"`、`primary_capability_key=null`、`auxiliary_capability_keys=[]`、空source refs与确定hash；不得从goal、legacy key、task名或45项推断TC。
- **写权限：** A0只有该Module能生成/normalize/hash v2 shadow；`DomainAdapter`只提交已解析的routing facts，workflow/checkpoint只透传。非owner写capability或snapshot在A0即拒绝，不能等到active fixture才发现多writer。
- **malformed规则：** 历史legacy context没有由A0重新定义的完整schema；任何非空且不含`_raw`的dict即使缺`name/focus/key_gaps/metrics`或含自定义字段也必须原样deep-copy恢复。只有非dict、空dict、`{"_raw": ...}`以及v2 schema/version/hash不符才不能成为对应authority；消费方缺字段时用`.get()`安全读取但不得回写或用当前Adapter替换。真正malformed时以已存legacy`domain/domain_key`为准保守重建，不从goal重分类。
- **single-truth边界：** A0 migration record只声明`contract_mode/domain_context_version/compatibility_fingerprint`。不得复制ExperimentSpec、evidence或paper版本常量来“自证兼容”；这些版本由A2、B1、A3真实owner各自导出，完整跨contract startup matrix只在Gate C1组合。
- **为何新增Module：** 这些规则跨router、workflow、ExperimentSpec、checkpoint和paper；若留在Adapter会造成多个生命周期writer。删除本Module会使schema、transition和hash重新散落，故它有Depth，不是新manager。

### `core/settings.py` + `config.yaml`（唯一activation owner）

- **A0新增：** `AI4SFrameworkConfig.CONTRACT_MODE`，只允许`legacy|shadow|active`；A0配置为`shadow`。所有Module只读这一值，不得再定义局部activation flag。
- **run冻结：** run创建时把mode、domain-context version及compatibility fingerprint写入checkpoint shadow metadata；resume服从run冻结值而非当前全局值。
- **A0入口检查：** `DiscoveryWorkflow.run()`在checkpoint IO、DomainAdapter/LLM、Librarian、writer等任何run-visible副作用前调用context owner的兼容检查；未知mode或Gate C1前的`active`立即fail closed。A0只校验自己拥有的mode/context version；ExperimentSpec/evidence/paper整套startup检查等各真实owner落地后由Gate C1组合，不能由context Module提前复制常量。
- **Gate C1：** 所有active Implementation已提前存在并通过fixture后，只切换这一处mode；不得把“同时改多个文件”称为原子激活。
- **测试owner：** 新增`tests/test_domain_context_v2.py`覆盖mode enum、payload不能反控配置、context-version mismatch、legacy projection跨字段矛盾与canonical hash；`tests/test_discovery_workflow_preflight.py`证明`active`在任何checkpoint/Agent调用前拒绝。

### `agents/domain_adapter.py`

- **A0新增：** `TARGET_DOMAIN_CONFIG`（只含15+unknown broad routing元数据）、`LEGACY_DOMAIN_KEY_MAP`、pure legacy-to-target routing facts helper，以及调用`core.domain_context`构建sidecar的窄方法。
- **A0明确不新增：** `CAPABILITY_CONFIG`、TC candidate resolver、primary/auxiliary排序或task-to-TC逻辑；这些属于A2。
- **A0禁止修改：** live`DOMAIN_KEYWORDS`、`DomainAdapter.DOMAIN_CONFIG`、`_keyword_match()`、`identify_domain()`、top-level legacy返回labels、`get_domain_context()`现有flat keys/values和LLM prompt正文。production routing、benchmark、metric、paper adapter选择必须保持现状。
- **Legacy Reader：** 只对无歧义legacy值产生broad routing identity；歧义值为`unknown`并保留`legacy_input/reason`。reader不重分类goal、不补45项映射、不把旧窄值当target top-level truth。
- **测试：** `tests/test_domain_adapter_fallback.py`、`tests/test_domain_catalog_consistency.py`覆盖shadow 15+unknown catalog、identity hash determinism、legacy table、ambiguous downgrade、live result/flat context等价、A0 capability unresolved、无holdout ID/name扫描。

### `workflows/discovery_loop.py`

- **A0修改 symbol：** `_restore_current_domain_info_from_checkpoint_payload()`（增加独立migration-shadow输入）、保持production语义的`_current_domain_payload()`、新增`_current_domain_migration_shadow()`、run reset/identify/checkpoint路径。
- **物理隔离：** `_current_domain_payload()`继续返回当前legacy production shape，paper/hypothesis/experiment-v1只调用它；`_current_domain_migration_shadow()`不并入该payload，只作为`ExperimentCheckpoint.save_checkpoint()`的独立可选参数。禁止把reserved v2 keys混入legacy `domain_context`、stage data或experiment results。
- **resume：** 先按“显式domain参数 -> `payload.domain` -> `payload.domain_key` -> `unknown`”得到唯一`resolved_domain`；live返回的`domain_key`、下一checkpoint的`domain/domain_key`和shadow binding全部只能使用该值，冲突的旧字段不能形成第二authority。优先恢复内部合法且`legacy_projection.domain_key`与`resolved_domain`一致的sidecar；合法但属于另一legacy domain的shadow必须丢弃并按当前legacy key重建。legacy-only checkpoint调用Legacy Reader一次。历史partial legacy dict原样deep-copy；只有non-dict/empty/`_raw`才按A0 fail-safe保守重建，且不从goal分类；fresh/continuous run必须清空上一run sidecar。
- **checkpoint callers：** 当前workflow有5处`save_checkpoint()`（约10280、10336、11050、11560、12067）；domain identification之后每次都显式传同一run shadow，domain之前不传。测试连续覆盖全部5次，任何漏传导致后续checkpoint丢shadow、或连续新run沿用旧shadow，均阻断A0。
- **paper零漂移：** `prepare_and_run_paper_stage_v2(... domain_metadata=...)`仍接收legacy production projection；A0前后`stage_request.json`与`request_sha256`在相同输入下必须一致。
- **冲突策略：** A0 sidecar不覆盖live值，只记录legacy-vs-target comparison。active conflict/fail-closed留到Gate C1 fixture，不在A0改变正常production结果。
- **保留：** stage顺序、checkpoint位置、literature/hypothesis/experiment/paper payload ownership。
- **测试：** `tests/test_discovery_workflow_preflight.py`覆盖fresh、old resume、reverse ordering、连续5次checkpoint save、ambiguous/malformed legacy、shadow隔离和production legacy projection不变；该文件及`tests/test_discovery_multimodal_only_paper_pipeline.py`中的Checkpoint fakes必须显式接受新optional kwarg，不能用无约束`**kwargs`掩盖签名。`tests/test_paper_stage_v2_governance.py`只作零漂移回归。

### `core/checkpoint.py`

- **拟修改symbol：** `save_checkpoint()`/load path的可选top-level migration metadata，以及fresh-seed构建/保存路径；`_build_fresh_experiment_seed_data()`的legacy data allowlist仍不增加shadow key。
- **owner理由：** 该allowlist是真正的discovery checkpoint -> fresh experiment seed serializer；workflow/schema测试不能替代它。
- **最小修改：** legacy `data.domain_context`在值为非空dict且不含`_raw`时原样deep-copy，不能要求当前字段完整；string/list/empty/`_raw`不继续传播为truth。v2仅在checkpoint顶层`migration_shadow.domain_context_v2`通过normalizer/hash校验后保存/复制；不进入fresh seed `data`，不生成task/capability/validation live mirror。现有user goal、hypothesis、literature与benchmark字段不变。
- **可选参数语义：** 普通caller不传migration metadata时，checkpoint保持当前top-level shape；workflow在domain已建立后显式传入。不得从旧文件隐式继承未校验shadow；fresh/continuous run只能使用当前run内存中的shadow，resume只能使用已加载且校验通过的shadow。
- **测试：** `tests/test_checkpoint_fresh_experiment_seed.py`覆盖legacy-only、valid shadow、empty/malformed/hash mismatch、deep-copy、reverse ordering、source mutation isolation、旧代码忽略sidecar仍可读legacy。

### `core/stage_io_schema.py`（read/verify only，预计无source diff）

- **当前事实：** `_validate_and_normalize()`只为missing required fields materialize defaults；optional property即使声明default也不会自动进入旧payload，且`additionalProperties=False`会prune未知字段。
- **A0策略：** 因shadow位于checkpoint顶层而不在stage `data`，不注册新stage字段，不修改全局normalizer或optional-default语义。legacy`domain_context`继续是开放object。
- **测试：** 新增`tests/test_stage_io_domain_context_v2.py`只证明stage payload的shape/normalization完全不变、checkpoint migration shadow不会被注入stage data；`tests/test_domain_context_v2.py`单独测nested unknown/missing/reserved-key normalization。若发现必须修改stage schema，立即停止A0重新复审。

### A0明确移出的文件

- `core/memory.py`移至A4：当前entry writer没有capability schema，A0无法只改matcher获得正确语义。
- `CAPABILITY_CONFIG`、capability candidate/resolution/freeze、ExperimentSpec、dataset、benchmark、metric、stage/manifest/artifact contracts、paper writer与prompt均不属于A0。
- `core/paper_stage_v2/*`不预计source diff；只运行现有paper request/hash回归证明sidecar未越界。

### A0文件角色冻结

| 角色 | 文件 |
|---|---|
| 预计source diff | `core/domain_context.py`（新）、`core/settings.py`、`config.yaml`、`agents/domain_adapter.py`、`workflows/discovery_loop.py`、`core/checkpoint.py` |
| 预计test diff | `tests/test_domain_context_v2.py`（新）、`tests/test_stage_io_domain_context_v2.py`（新）、`tests/test_domain_adapter_fallback.py`、`tests/test_domain_catalog_consistency.py`、`tests/test_discovery_workflow_preflight.py`、`tests/test_checkpoint_fresh_experiment_seed.py`、`tests/test_discovery_multimodal_only_paper_pipeline.py`（仅Checkpoint fake签名+零漂移断言） |
| read/verify only | `core/stage_io_schema.py`、`core/paper_stage_v2/input_builder.py`、`core/paper_stage_v2/runner.py`、`tests/test_paper_stage_v2_governance.py` |

若实施发现read/verify-only文件需要source diff，立即停止A0并修订计划；不能以“顺手兼容”扩大paper blast radius。

## A0 完成门

- A0前后production routing、prompt labels、legacy`domain/domain_key`、legacy `domain_context`与stage data shape/values、experiment results、benchmark/dataset/metric/paper选择、paper request bytes与request hash完全相同；shadow差异只允许出现在checkpoint顶层migration metadata。
- target 15+unknown只存在于routing shadow；A0不含`CAPABILITY_CONFIG`或TC推断，capability固定unresolved。
- `core/domain_context.py`是唯一schema/normalization/hash owner；`AI4SFrameworkConfig.CONTRACT_MODE`是唯一activation owner；payload不能切换模式。
- old payload可读；冲突的legacy `domain/domain_key`只解析一次并让live与shadow共用同一authority；valid sidecar可checkpoint -> fresh-seed -> resume -> write完整round-trip；identity hash稳定，deep-copy不受source mutation影响。
- 历史partial/extra-field legacy dict原样deep-copy且不触发当前Adapter；non-dict/empty/`_raw`与invalid v2不会成为authority、不会按goal重分类；shadow必须与checkpoint legacy domain绑定。global stage normalizer语义不变。
- 不新增production task/capability/validation mirrors；checkpoint-only sidecar与legacy comparison可审计。
- rollback删除A0 writer并恢复mode后，旧代码可忽略/prune sidecar并继续读取未变legacy context；无需历史数据重写。
- `core/memory.py`无diff；无ExperimentSpec、stage contract、artifact gate或paper行为变化。
- 没有45项ID/name/answer map，没有第二manager/context/workflow。
- 精确A0 selectors先`--collect-only`、再运行test bodies、checkpoint/schema及paper request/hash零漂移回归；真实输出写入实施台账。
- 完成后必须独立code review真实diff；无P0/P1后按用户已给出的逐批实施授权进入A1，不重复索取同一授权。

## A1 — 唯一 routing owner 与 literature 显式输入

### `agents/domain_adapter.py`

- **拟修改 symbol：** module-level live deterministic match helper、`DomainAdapter._keyword_match()`、`_deterministic_identify_domain()`；target broad matcher继续是A0 shadow helper，本批不改`identify_domain()`/`identify_and_translate()`prompt或返回labels。
- **当前职责/问题：** canonical catalog和主识别 owner已经在此，但纯 matcher 仅作为 instance private method存在，导致 `domain_keywords.py`复制第二份表。
- **最小修改：** 将现有legacy计数、排序、tie->unknown规则等价提取为pure function；`_keyword_match()`和direct retrieval fallback共同委托，A1前后live labels不变。target 15+unknown matcher只在shadow tests运行；Gate C1才原子切换。
- **保留行为/contract：** original `user_goal`、LLM失败deterministic fallback、`get_domain_context()`和A0 legacy reader不变。
- **影响/兼容/回滚：** 只改变内部复用点；回滚点是恢复 private实现。若 direct fallback tests发现语义差异，优先修纯函数而不是恢复第二份表。
- **测试：** `tests/test_domain_adapter_fallback.py`、`tests/test_domain_catalog_consistency.py`；新增 tie、大小写/格式、中文无证据 unknown、纯函数与 instance一致性。
- **为何不新建模块：** catalog和matcher本来就属于 `DomainAdapter` physical owner；新建 registry会产生第三个 truth。

### `agents/domain_keywords.py`

- **拟修改 symbol：** `FALLBACK_DOMAIN_KEYWORDS`、`get_domain_from_goal()`；保留 `DOMAIN_KEYWORD_WHITELIST` / `DomainKeywordFilter`。
- **当前职责/问题：** 同一文件同时拥有 strict retrieval policy和第二份 routing catalog，且 tie时取首个。
- **最小修改：** 删除复制表；`get_domain_from_goal()`委托`domain_adapter`的live legacy pure matcher。若兼容import需要暂留常量名，只允许只读alias且标记deprecated，不能复制内容；Gate C1后由同一调用点切target matcher，不再改caller。
- **保留行为/contract：** whitelist覆盖、include-all、score和paper annotation不变。
- **影响/兼容/回滚：** direct Librarian结果的歧义行为从“首个”改为 `unknown`，是预期安全变化；回滚只能回退 caller，不应恢复重复表。
- **测试：** `tests/test_domain_keyword_filter.py`保持；`tests/test_domain_catalog_consistency.py`不再要求两份 routing key-equality，改为证明 direct fallback委托同一 matcher、whitelist可合法部分覆盖。
- **为何不新建模块：** retrieval policy留在原文件，routing truth回归现有 owner。

### `agents/librarian.py`

- **拟修改 symbol：** `_configure_domain_state_for_search()`、`search_and_verify_extended()`；如 serial/parallel内部入口需要，仅透传同一参数。
- **当前职责/问题：** public search没有显式 domain参数；mutable `current_domain` 会被本次 topic推断覆盖。
- **最小修改：** `search_and_verify_extended(..., domain_key: str | None = None)`；`_configure...`优先使用显式合法 key。参数为 `None` 时才对本次 topic调用统一 matcher；不读取上一调用的 mutable domain作为新调用事实。`use_domain_filter=False`仍清空 filter。
- **保留行为/contract：** search mode、queries、source policy、parallel/serial、metadata repair、filter行为、返回 tuple不变。
- **caller/callee：** workflow新增显式参数；direct callers不传时保持每次自动推断。blast radius集中在 public search caller和 smoke tests。
- **兼容/回滚：** 参数可选，旧 caller不破坏；若显式非法 key，normalize为 `unknown`并不启用 strict filter，不能静默推断另一个领域。
- **测试：** `tests/test_librarian_end_to_end_smoke.py::test_search_and_verify_extended_consecutive_calls_do_not_reuse_previous_domain`保留；新增 `::test_search_and_verify_extended_preserves_explicit_upstream_domain`、`::test_search_and_verify_extended_explicit_unknown_does_not_fall_back_to_previous_state`、tie case。
- **为何不新建模块：** 只是把已有输入事实显式化。

### `workflows/discovery_loop.py`

- **拟修改 symbol：** literature call at `10302-10308`；`_current_domain_payload()`只在必要时增加 normalization assertion，不改变字段。
- **当前职责/问题：** workflow已经是完整 projection owner，却通过 mutable attribute间接给 Librarian传 domain。
- **最小修改：** 调用 `search_and_verify_extended(..., domain_key=self.current_domain)`；仍可设置 `librarian.current_domain`作为日志/兼容镜像，但不能成为事实输入，待所有 caller迁移后删除无用赋值。
- **保留行为/contract：** fresh/resume checkpoint、search queries、literature stage payload和 benchmark bundle不变。
- **测试：** `tests/test_discovery_workflow_preflight.py`加 full-workflow explicit domain不被检索覆盖；现有 restore/projection tests不变。
- **风险/回滚：** 风险是测试 monkeypatch 的旧签名；更新测试 fake接受 keyword，不使用 `**kwargs`掩盖真实 signature。

## A2 — `ExperimentSpecV2`、generic capability与run-local task contract shadow（A2a-A2b完成，A2c下一步）

### 版本与激活策略（本版已冻结）

- 当前`ExperimentSpec`是strict `experiment_spec_v1`且`extra="forbid"`；新增context不是同版additive兼容。
- A2新增`experiment_spec_v2` model/builder/v1->v2 reader，但production executor继续使用v1。`experiment_spec_v2_shadow`绝不能放入strict v1 spec dict；它只作为`core/experiment_execution_package.py`拥有的相邻outer sidecar参与round-trip/diff。
- 当前`experiment_execution_package`与`legacy_execution_input_package`两个key下的值继续是byte/shape等价的v1 spec；`extract_execution_input_package()`只返回v1。独立`extract_experiment_spec_v2_shadow()`读取sidecar，executor prompt/input永远看不到它。
- `normalize_experiment_spec()`遇到显式`schema_version=experiment_spec_v2`必须明确拒绝，不能强制降回v1或静默丢字段后成功。
- 不承诺old reader读取new writer。Gate C1前不产生必须由v2才能恢复的production在途run；Gate C1激活后的rollback先停止新run、处理/归档v2在途run，再恢复v1 writer。

### A2第一性原理与四个独立停止点

三路只读审计确认，旧reader版本拒绝、generic capability科学识别、outer sidecar跨层传播是三种不同失败域；合成一个diff会同时扩大schema、scientific policy与orchestration blast radius。A2固定按下列顺序实施，每个子批必须完成red→green→回归→独立review，任何P0/P1未关闭不得进入下一批：

| 子批 | 唯一目标 | production source diff | 明确不做 | 完成门 |
|---|---|---|---|---|
| A2a | opaque outer wire Interface | 仅`core/experiment_execution_package.py` | 不生成V2、不改caller/schema/checkpoint/workflow/executor | no-sidecar返回shape exact不变；new extractor只读outer sibling；production writer=0 |
| A2b | strict schema、版本拒绝、canonical hash与V1/V2 projection | `core/experiment_schema.py`、`core/experiment_spec.py` | 不建capability catalog、不接live caller、不传播sidecar | 显式V2进入所有V1 reader均拒绝；V1 shape不变；V1→V2→V1 exact；cross-binding/hash/extra-field负控通过 |
| A2c | generic capability resolver/transition与动态run-local contract builder | `core/domain_context.py`、`agents/domain_adapter.py`、`core/experiment_spec.py`；`agents/experiment_execution_input_builder.py`默认只读/测试，除非preflight facts需要窄Interface | 不写45项映射、不改live V1返回、不做host qualification | capability v1→v2迁移、typed evidence、唯一writer/state graph、caller inventory、contract ready/blocked/unsupported通过 |
| A2d | Workflow→Coordinator→backend→Codex outer propagation与resume | `workflows/discovery_loop.py`、`agents/experiment_backend_factory.py`、`agents/experiment_coordinator.py`、`agents/codex_experiment_agent.py`及A2a helper；checkpoint/stage schema仅在失败测试证明丢字段时才改 | 不改变executor input、host FSM、dataset/metric/evidence gate/paper hash | 五个mirror重建点、entry/checkpoint/stage-boundary/resume不丢sidecar；executor仍收到exact V1 |

A2a先建wire而不写payload是安全的，因为没有production caller传sidecar；A2b完成前严禁出现V2 writer。A2b完成后仍无live caller；A2c只构建/冻结shadow事实；A2d才允许接通真实传播。任何子批均可删除自身新增shadow能力而不需要数据重写。

### A2当前baseline与阻断记录

- 八个既有测试文件`--collect-only`共`144 collected`。
- 八文件一次性body run在`123.9s`无结果后终止，原因是完整`tests/test_codex_experiment_agent.py`为慢集合；这不是pass证据。
- 排除该慢文件的七个集合：`89 passed in 3.06s`。
- Codex三个精确selector：`3 passed in 7.62s`。
- schema/input/alias三文件独立基线：`22 passed in 1.52s`；wire/resume/input-builder窄基线：`10 passed in 2.61s`。
- 当前真实反例：`normalize_experiment_spec({"schema_version": "experiment_spec_v2", ...})`会被静默改成v1并丢弃v2字段；直接`ExperimentSpec` Pydantic reader也不校验版本Literal。A2b必须先用红测证明并关闭，不能把baseline pass误写成V2 contract已存在。

### `workflows/discovery_loop.py`

- **所属子批：** 仅A2d；A2a-A2c不改workflow。
- **真实调用点：** 当前live experiment call位于`DiscoveryWorkflow.run()`约`11454`，实际是local lightweight preflight后直接调用`run_discovery_experiment()`；workflow当前没有调用`prepare_discovery_experiment()`，不得以该dry-run Interface冒充live传播证明。行号只作定位提示，实施前按symbol/CodeGraph重查。
- **最小修改：** 在现有A0 migration-shadow owner附近新增唯一candidate caller `DiscoveryWorkflow._build_capability_candidate_shadow()`；resume/frozen路径只验证恢复，不调用resolver/transition。该helper的输入/持久化/失败语义见A2c writer小节。从A0/A2 checkpoint顶层migration shadow或选中的resume source取已验证context，与legacy production payload、candidate envelope分参传入Coordinator；最早可信ExperimentSpecV2只能在Codex input builder产出规范V1且frozen context/contract齐备之后由core builder构建。live v1 spec与executor输入保持现状，shadow不回流paper `domain_metadata`。
- **保留：** benchmark bundle、stage policy、approval、sandbox/resume、host gate不变。
- **测试：** `tests/test_discovery_workflow_preflight.py`或 `tests/test_experiment_resume_policy.py`断言 context精确透传且 resume不重推断。

### `agents/experiment_backend_factory.py`

- **所属子批：** 仅A2d。
- **拟修改 symbol：** backend Protocol 的 `run_stage_loop()` / `run_full_pipeline()`（`14-37`）及 build-resolution typing。
- **最小修改：** 增加optional shadow context/spec-v2参数并透传，不解释内容、不改变live domain default；protein default清理属于后续B2，不混入schema shadow批次。
- **保留：** backend选择、resolution record、error类型不变。
- **测试：** `tests/test_experiment_backend_selection.py`、`tests/test_experiment_coordinator_backend_passthrough.py`。

### `agents/experiment_coordinator.py`

- **所属子批：** 仅A2d。
- **拟修改 symbol：** `run_full_pipeline()`、`run_discovery_experiment()`、新增唯一preflight caller `_prepare_experiment_preflight_shadow()`、公开dry-run `prepare_discovery_experiment()`、`build_experiment_entry_snapshot()`、`build_experiment_checkpoint_payload()`、`resolve_follow_up_resume_policy()`。
- **明确不改：** `inspect_session_strategy()`、`resolve_sandbox_launch_plan()`只负责session/sandbox，没有重建execution package；不得为了签名对称制造浅透传。
- **最小修改：** `run_discovery_experiment()`在backend/executor调用前只通过命名preflight helper验证candidate envelope、调用core transition/contract builder并得到frozen facts，其余Coordinator路径只透传；entry/checkpoint从选中payload分别抽取V1、V2 shadow、comparison，再由同一outer helper重建。resume优先级固定为selected stage-transition checkpoint data→selected main checkpoint data→experiment entry snapshot→无sidecar/legacy；不得从latest目录、旧main checkpoint、domain字符串或live Adapter重算，也不得用top-level旧candidate覆盖选中的frozen spec sidecar。
- **保留：** backend policy、dry-run、discovery result view、sandbox strategy不变。
- **测试：** `tests/test_experiment_coordinator_backend_passthrough.py`增加 exact dict identity/深拷贝语义与未提供时 `{}`。

### `agents/codex_experiment_agent.py`

- **所属子批：** 仅A2d。
- **拟修改 symbol：** `run_stage_loop()`、`run_full_pipeline()`、初始result mirror、stage-transition boundary result/checkpoint与entry snapshot重建点；不改`inspect_session_strategy()`。
- **真实丢失点：** 当前初始result、Coordinator entry、Coordinator checkpoint、Codex boundary result、Codex boundary checkpoint共五处都会“extract V1→重建两个V1 mirror”；A2d必须逐处显式携带sidecar/comparison。
- **最小修改：** 只保存/回传已验证shadow，不让stage loop、requirements renderer、runtime或executor读取其dataset/metric/validator策略；same-stage repair与next-stage优先恢复上一轮sidecar，缺失legacy继续legacy，不伪造。hash mismatch在shadow mode只记录invalid comparison且不得污染live V1/host decision。若V2含current stage，边界更新必须通过V2 builder生成新payload/hash，不得原地改hash-covered dict。live default/resume protein fallback在B2按失败测试单独处理。
- **保留：** executor/host ownership、phase record、stage-transition commit、artifact validation、session retry和 canonical paths完全不变。
- **contract：** context是execution metadata，不是新增 canonical artifact key，也不能被executor用来宣告stage完成。
- **测试：** `tests/test_codex_experiment_agent.py`新增 context across stage1->stage2、resume missing context unknown、explicit protein context保留；原 host-transition regressions必须全部保持。
- **风险/回滚：** 该文件 blast radius最大，实施时只改 signatures/serialization，不同时改 dataset/metric/prompt；每个失败都可回滚到 optional字段前状态。

### `agents/experiment_execution_input_builder.py`

- **默认处置：** A2a/A2b/A2d无source diff，只作为V1负控test owner；A2c仅在失败测试证明外围preflight缺少必要facts时，才允许增加一个窄的只读facts Interface。
- **不变量：** `build_input_package()`、`_build_fallback_package()`与`build_experiment_spec()` caller继续返回当前live v1 exact shape，返回值递归搜索不到任何V2 key；V2由外围builder单独生成。本阶段不改Stage2文案、不根据shadow生成live requirements。
- **保留：** stage runtime requirements/constraints、artifact paths、resume/follow-up normalization不变。
- **测试：** `tests/test_experiment_execution_input_builder.py`先冻结builder返回的v1 exact shape，再验证v2 sidecar由外层构建且未进入builder返回值。

### `core/domain_context.py` + `agents/domain_adapter.py`（A2 capability transition）

- **所属子批：** A2c；A2a/A2b不得创建`CAPABILITY_CONFIG`或transition caller。
- **2026-07-20阶段停点：** A2c实现尚未开始。只读设计审计确认原`context + candidate_facts` transition无法原子核对outer bundle/facts/hash，原flat source refs、缺resolution的routing ref、无catalog registry与无complete coverage proof也无法证明既定不变量。曾创建的resolver红测和partial core试验已全部撤回；最终source/test停在A2b绿色基线。恢复前先把A2c拆为`A2c-M`（V1/V2双reader+单向migration）、`A2c-C1`（typed bundle/facts/catalog exact contracts）、`A2c-C2`（九类pure resolver）、`A2c-C3`（atomic envelope transition）、`A2c-C4`（ExperimentSpec/contract snapshot lineage），每个内部停点独立红测/复审。
- **恢复前仍需冻结的选择：** unresolved assessment采用同一transition的`record_assessment` operation还是窄`attach_capability_assessment_v1()`；complete coverage采用扩展constraint ref还是独立nullable coverage ref；catalog中execution/evaluation profile的strict nested shape；V2 contract record与envelope presence matrix；candidate catalog version registry的只读恢复API。上述任一项未完成文档复审前不得重新写green实现。
- **显式版本迁移：** A0 `capability_resolution_v1/unresolved`只允许经唯一Legacy Reader迁移为`capability_resolution_v2/revision=0/unresolved`。A2 canonical writer使用`ai4s_framework_migration_shadow_v2` envelope；A0 v1 reader明确拒绝v2 envelope，不能在`ai4s_framework_migration_shadow_v1`或同一nested version下扩shape。
- **schema与revision分离：** capability record固定`version="capability_resolution_v2"`，另含`revision: int`、`reason_codes[]`、`resolver_fingerprint`与`payload_hash`；每次非幂等合法transition递增revision。禁止把`version`同时当schema tag与递增修订号。
- **`CAPABILITY_CONFIG`边界：** 恰好九个generic structural definitions，只允许`definition_version/task_shape_predicates/execution_contract_profile/evaluation_role_profile/allowed_auxiliary_keys/incompatible_primary_keys/risk_tags`。明确禁止`task_ids/task_names/aliases_from_holdout/domain_to_capability/expected_mapping/datasets/metrics/baselines/expected_results/task-specific thresholds/paper_claims`；目标文档/验收矩阵中的“典型任务”不得进入production config。
- **pure resolver Interface：** `resolve_task_capability_candidates(evidence_bundle: CapabilityEvidenceBundleV1) -> CapabilityCandidateFactsV1`。允许routing identity、versioned hypothesis snapshot、structural benchmark protocol、asset refs和explicit constraints；asset refs只决定freeze/contract feasibility。禁止45项名称/映射、paper、executor success、host projection、domain→TC、固定dataset/metric/baseline。text-only最多candidate，broad domain单独不能candidate。
- **持久化capability contracts唯一owner/exact shape：** bundle与candidate facts会进入migration envelope/checkpoint，故`core/domain_context.py`独占`CapabilityEvidenceBundleV1`、nested refs、`CapabilityCandidateFactsV1`的schema/normalizer/hash；Adapter单向import并只消费/产出经core验证的records，experiment schema不得复制。bundle top-level exact keys为`schema_version/routing_identity_ref/hypothesis_snapshot_ref/benchmark_protocol_ref/available_asset_refs/explicit_constraints/source_bindings/payload_hash`，数组可空，缺hypothesis/benchmark用显式`None`，不得省略后猜值。routing ref exact=`schema_version/identity_hash/task_descriptor/domain_key/secondary_domain_keys/resolution`并据完整ref重算hash；hypothesis ref exact=`schema_version/snapshot_version/hypothesis_text/structural_features/source_refs/payload_hash`；benchmark ref exact=`schema_version/protocol_key/protocol_version/input_regime/output_type/structural_features/evaluation_split/forecast_horizon/source_refs/payload_hash`；asset ref exact=`schema_version/asset_key/asset_type/asset_version/status/source_refs/payload_hash`；constraint ref exact=`schema_version/constraint_id/constraint_type/description/required_structural_features/coverage_status/source_refs/payload_hash`且resolver不解析description；bundle source binding exact=`source_kind/source_id/source_hash`。
- **bundle validation/hash：** `structural_features`只允许版本化generic结构词表，不含task/domain/dataset/metric/baseline名称。unknown/missing/empty required、duplicate identity/ref、binding缺失/多余或hash mismatch均fail closed；arrays canonical排序去重，bundle hash覆盖移除自身hash后的完整normalized record。resolver前重算routing identity与所有inline source hash并逐一核对source bindings；normalizer生成exact dict后resolver不得读取caller原dict额外字段。仅text/hypothesis且无benchmark结构佐证时最多candidate。
- **candidate facts：** 固定`schema_version/proposal_status(candidate|ambiguous|insufficient|unsupported)/primary_capability_key/auxiliary_capability_keys/reason_codes/source_refs/capability_source_bindings/catalog_version/catalog_fingerprint/payload_hash`。typed binding exact=`capability_key/source_kind/source_id/source_hash/structural_features`，feature必须来自对应bundle inline source；candidate要求primary非空且primary/每个auxiliary恰有binding，composition中每项binding至少有一个不被其他能力占用的独立结构feature，从而支持0-N而不是最多一个不同record hash；ambiguous/insufficient/unsupported要求primary=`None`、auxiliary/bindings空且reason codes非空。互斥平票是`ambiguous`而不是auxiliary；禁止用静态priority或catalog顺序破平票。无匹配默认`insufficient`；只有typed complete coverage assertion仍无法匹配时才可terminal unsupported。
- **无循环依赖：** Adapter导出canonical deep-copy catalog snapshot/fingerprint并单向import core contracts；catalog snapshot exact=`catalog_version/resolver_version/structural_feature_vocabulary_version/definitions/catalog_fingerprint`且fingerprint覆盖前四项，predicate只允许`required_clauses`（OR-of-AND）/`supporting_features`/`forbidden_features`，不含priority。core不反向import Adapter。transition显式接收snapshot/registered keys，core重算fingerprint与key membership，只持久化fingerprint/refs，不复制config。resolver输入先经core normalize，resolver输出再经core candidate-facts normalize。
- **唯一状态writer与原子边界：** `transition_capability_resolution()`消费并返回完整`ai4s_framework_migration_shadow_v2`，采用`operation=record_assessment|propose_candidate|refine_candidate|resolve|freeze|mark_unsupported`，并要求`evidence_bundle/candidate_facts/caller_role/expected_identity_hash/expected_resolution_hash/expected_envelope_hash/catalog_snapshot`。`record_assessment`只记录ambiguous/insufficient bundle+facts并保持unresolved；core同时验证旧envelope/context/bundle/facts、caller role、identity/current resolution/catalog/candidate hashes、primary/aux与feature-level source独立性，原子deep-copy返回，不接受任意`next_resolution`浅写入，也不允许context与outer envelope分成两个writer。
- **合法状态图：** `unresolved -> unresolved assessment|candidate|unsupported`；`candidate -> candidate|resolved|unsupported`；`resolved -> frozen|unsupported`；`frozen`和`unsupported`只允许exact idempotent自环。unresolved assessment只记录ambiguous/insufficient bundle+facts并递增revision、不写primary；`candidate -> candidate`只能证据增加/合法精化；`resolved -> unsupported`只用于freeze前能力冲突/定义失效。
- **nonterminal evidence与terminal unsupported：** `proposal_status=ambiguous/insufficient`不得触发`mark_unsupported`，context保持`unresolved`或已有`candidate`，本轮preflight构建contract=`blocked`并记录`ambiguous_primary_capability/insufficient_structural_evidence`。无typed complete coverage assertion的九类无匹配同样只能`insufficient`；capability terminal unsupported只允许`coverage_status=complete`正面证明required结构已完整覆盖但无registered generic TC可表达，或可复现catalog definition conflict，reason code必须含`no_registered_generic_capability`或`capability_definition_conflict`。能力已识别且对应Interface已注册，但当前run缺dataset/benchmark/validator/environment/checker/hardware/权限/外部完成时，capability保持resolved/frozen且contract=`blocked`；只有当前contract Interface无法表达/验证所需source或validator类型时contract=`unsupported`。不得篡改capability。
- **实际writer roles与精确call sites：** A2c只实现/单测Module，要求`production transition caller count = 0`，不得声称真实shadow已构建/冻结。A2d新增且只新增两个caller：`workflows/discovery_loop.py::DiscoveryWorkflow._build_capability_candidate_shadow()`从已冻结routing identity、final hypothesis snapshot、benchmark protocol、asset refs/constraints构建bundle，调用Adapter resolver后以`capability_candidate_builder`对完整envelope做atomic record assessment/propose/refine，并把candidate `ai4s_framework_migration_shadow_v2`保存到pre-execution checkpoint顶层`migration_shadow`；`agents/experiment_coordinator.py::ExperimentCoordinator._prepare_experiment_preflight_shadow()`由`run_discovery_experiment()`在backend/executor前调用，以`experiment_preflight`验证candidate envelope、带`expected_envelope_hash`执行atomic mark unsupported或candidate→resolved→frozen并构建run-local contract。该helper只编排core transition/builder，不自行解释TC。Codex只在规范V1已产出后消费frozen context/contract调用core builder构建V2 spec sidecar。spec builder/checkpoint/resume/executor/paper/validator/host projection不做transition。A2d CodeGraph/AST inventory必须恰有上述两个call sites。
- **candidate/frozen persistence与失败：** A2 migration envelope exact keys=`schema_version/contract_record/domain_context_v2/capability_evidence_bundle_v1/capability_candidate_facts_v1/payload_hash`；legacy v1→v2 unresolved时后两项显式`None`，candidate/frozen时必须存在并与resolution source refs/hash交叉绑定。candidate crash/resume只从pre-execution checkpoint顶层v2 envelope和其hash-bound inline bundle恢复，不从live Adapter重建；preflight invalid/drift时fail closed且不调用backend。frozen context+contract进入`ExperimentSpecV2` outer sidecar的domain binding/contract，stage resume以选中的sidecar为authority，不从top-level旧candidate覆盖。
- **resolve/freeze：** resolve至少需要hypothesis snapshot与benchmark protocol结构一致、source hashes可解析，text-only不能直达resolved。freeze不得更换primary/aux，沿用identity/catalog/resolver/source hashes；candidate resume使用原catalog snapshot，frozen resume永不重算，任一drift fail closed。
- **测试：** v1→v2 migration；全部合法/非法边；terminal exact idempotence；stale writer/identity/catalog/source/hash/caller拒绝；九类匿名structural probes；TC3/5、TC4/5、TC2/7、TC6/9歧义负控；TC4+TC5、TC9+TC6正反序composition；production holdout ID/name/expected map零命中。

### `core/experiment_execution_package.py`（真实wire Seam）

- **A2a唯一source/test：** 仅修改本source与`tests/test_experiment_execution_alias_wrappers.py`；production caller零diff，A2a结束后仍没有sidecar writer。
- **拟新增/修改：** 保持`extract_execution_input_package()`和现有两个v1 mirror key/presence summary语义；新增`EXPERIMENT_SPEC_V2_SHADOW_KEY`、`EXPERIMENT_SPEC_V2_COMPARISON_KEY`、两个独立extractor，并给现有mirror helper增加keyword-only optional sidecar/comparison参数。
- **opaque规则：** extractor只从当前mapping的outer sibling读取，不读两个V1 nested dict、不从V1伪造V2；invalid/non-dict返回`{}`；build/extract均deep-copy。helper不理解/验证V2科学语义，schema只归`core/experiment_schema.py`/`core/experiment_spec.py`。
- **no-sidecar exact invariant：** 两个optional参数都未提供时，返回key集合和值必须与当前实现完全相同；sidecar只在提供非空dict时增加；两个V1 nested mirror永远没有V2字段。仅有V2且无V1时old extractor返回`{}`；neutral与legacy冲突仍neutral优先；invalid neutral+valid legacy fallback不变；presence summary仍精确只有当前两个boolean。
- **A2a测试：** no-sidecar exact keys/value；sidecar outer-only；old/new extractors；legacy fallback/priority；reverse insertion order；source与return mutation双向deep-copy；invalid string/list/null；presence summary不漂移；V1 current stage/resume/requirements/constraints/dataset/GPU字段不受影响。
- **A2d传播：** schema/capability完成后才修改五个真实“extract V1→rebuild mirror”位置、entry/checkpoint/stage boundary/resume。任一路径遗漏或把sidecar喂给executor均阻断A2d。

### `core/experiment_schema.py`

- **所属子批：** A2b；不接任何live caller。
- **V1修正：** `ExperimentSpec.schema_version`从普通`str`收紧为`Literal["experiment_spec_v1"]`，字段集合/default/output shape不变，确保直接Pydantic reader也拒绝显式V2/未知版本。
- **拟新增strict models：** `DomainContextBindingV2`、`EvidenceProvenanceRefV2`、`EvidenceLineageFlagsV2`、`SelectedEvidenceSourceV2`、`RequestedValidationTargetV2`、`ExternalValidationRequirementV2`、`EvaluationProtocolRefV2`、`RiskPolicyV2`、`ClaimPolicyV2`、`RunLocalTaskContractV2`、`ExperimentSpecV2`、`ExperimentSpecV2ComparisonV1`；另为V1兼容字段增加V2-only `ResumeContextV2/SandboxPolicyV2/StageContractV2` strict mirror，绝不修改V1 reader的兼容转换。全部`extra="forbid"`；V2输入中的bool/string/list/object必须是精确类型，非法stage runtime item不得静默丢弃。
- **context binding：** 固定`schema_version/context_schema_version/context_hash/snapshot`；snapshot继续委托`core/domain_context.py` canonical normalizer，schema Module不复制context状态机；重算context hash，pre-run spec拒绝非空host projection，不能从V1 `domain`字符串重建。
- **A2b contract binding：** 必含`status_reason_codes/routing_identity_hash/capability_resolution_hash/hypothesis_hash`并跨字段核对。`hypothesis_hash`唯一等于`canonical_experiment_payload_hash({"schema_version":"experiment_spec_hypothesis_binding_v1","hypothesis": normalized_spec_v2_hypothesis})`；A2b只完成该normalized文本binding，不用任意`"hypothesis:snapshot"`字符串冒充完整snapshot闭环。typed `hypothesis_snapshot_ref`的唯一owner是A2c的`CapabilityEvidenceBundleV1`：A2c须核对其`hypothesis_text`与normalized spec文本exact相等，并把snapshot与bundle完整payload hash交叉绑定到capability resolution和contract source refs；A2d持久化/恢复时再与同行migration envelope复核。状态统一为`ready/blocked/unsupported`，不再混用`planned/frozen`。只有capability=`frozen`、reason codes为空且全部pre-run条件有效才能`ready`；capability仍为`unresolved/candidate/resolved`或可补充的证据/资产/权限/外部条件不足时是`blocked`；capability terminal unsupported或contract Interface无法表达/验证时是`unsupported`，后两者必须有受控reason codes。
- **status/capability matrix：** `ready`要求bound capability=`frozen`且primary非空；`blocked`可绑定`unresolved/candidate/resolved/frozen`，primary按实际resolution可为`None`但不得伪造；`unsupported`若由capability terminal unsupported产生则primary=`None`，若由contract Interface缺口产生可保留frozen primary。normalizer拒绝其他组合。
- **generic status reasons：** blocked只允许`ambiguous_primary_capability/insufficient_structural_evidence/missing_required_asset/missing_access/external_execution_pending/missing_validator_profile/missing_environment/missing_checker/missing_hardware`；unsupported只允许`capability_unsupported/unrepresentable_source_type/unrepresentable_validator_type`；ready为空。A2不定义领域qualification reason vocabulary，后者仍归B0。
- **pre-run only：** 该禁令作用于A2新增的`domain_context`、run-local contract及其typed nested records：selected source/profile只表示计划请求，不表示已运行/qualified；任何`actual metric/result/validation_level/validation_types/qualified/validated/gate_status/host_verdict/passed/completed`字段均因strict extra拒绝。requested target用`target_id/type/description/source_refs`，external requirement用`requirement_id/type/description/required_for_claim_types/source_refs`，不使用含糊裸字符串。继承V1的`resume_context.stage_loop`可能合法保存旧stage history，`stage_runtime_configs`也会合法描述metric/result字段schema；A2b必须精确保留这些V1兼容数据而不能按保留词递归删除或拒绝，但任何V2状态、资格或host判断不得读取它们。仅在V2 sidecar单边注入这类V1兼容字段时，outer comparison应为`projection_mismatch`而不是`invalid_v2`；若同行live V1原本含有它们，则exact projection仍可`equivalent_projection`。
- **nested exact shapes：** provenance=`schema_version/origin_type/origin_id/origin_version/access_policy/source_refs/payload_hash`（string+string list）；lineage=`schema_version/is_synthetic/is_simulation/is_deidentified/is_external/contains_sensitive_data/source_refs/payload_hash`（flags为`bool|None`）；selected source=`source_id/evidence_class/role/provenance/lineage_flags/source_refs/source_payload_hash/validator_profile_key/validator_profile_version/payload_hash`；evaluation ref=`schema_version/protocol_key/protocol_version/source_refs/payload_hash`；risk policy=`schema_version/policy_key/policy_version/risk_flags/required_controls/source_refs/payload_hash`；claim policy=`schema_version/policy_version/maximum_permitted_claim_types/source_refs/payload_hash`。V2新增contract中的set-like数组sorted unique；V1兼容字段的list顺序/重复语义保持不变，只禁止类型转换。所有record hash覆盖移除自身hash后的完整record；`source_payload_hash`单独绑定外部payload。禁止V2新增load-bearing record使用`Any`、任意nested mapping和reserved host/result keys；A2只验证shape/hash，科学允许词表仍归B0。
- **ExperimentSpecV2：** 继承V1全部字段，只把schema tag改为Literal V2并新增`domain_context`与`run_local_task_contract`；继承的resume/sandbox/stage-contract字段由V2-only strict mirror递归验证，stage runtime至少严格验证stage key和每项object shape，不能把非法项丢掉后继续；不嵌host projection、paper result或第二份spec hash。
- **outer comparison schema/derivation：** exact fields=`schema_version/comparison_status/v1_hash/v2_hash/projected_v1_hash/projection_equal/difference_paths/error_codes/payload_hash`；status=`equivalent_projection|projection_mismatch|invalid_v2`。`v1_hash=hash(strict normalized live V1)`；`v2_hash=hash(strict normalized V2)`；`projected_v1_hash=hash(project_experiment_spec_v2_to_v1(normalized V2))`；`projection_equal=hmac.compare_digest(v1_hash, projected_v1_hash)`；comparison hash覆盖移除自身hash后的完整record。equivalent要求true且diff/error空；mismatch要求false且difference paths非空；invalid_v2要求`v2_hash/projected_v1_hash/projection_equal=None`、diff空、error codes非空，不对raw invalid V2生成可信hash。reader遇派生矛盾/hash mismatch拒绝而不覆盖。difference只保存canonical field paths，不保存payload values、metric/result或host truth；invalid shadow在shadow mode记录error codes但不得改变live V1。
- **A2/B0边界：** A2只冻结类型、canonical order、refs、hash与pre-run请求；evidence class/source role/qualification/validator profile的科学允许集合由B0批准后的dedicated design拥有。
- **测试：** V1 exact字段/shape、两条V1 reader显式版本拒绝、missing-version legacy兼容、V2 round-trip/unknown nested field、host truth负控、context/contract/hypothesis/capability rebinding/hash mismatch。

### `core/experiment_spec.py`

- **A2b symbols：** 保留`EXPERIMENT_SPEC_SCHEMA_VERSION/build_experiment_spec()/normalize_experiment_spec()`V1输出；新增`EXPERIMENT_SPEC_V2_SCHEMA_VERSION`、`RUN_LOCAL_TASK_CONTRACT_V2_SCHEMA_VERSION`、`ExperimentSpecVersionError`、`canonical_experiment_payload_hash()`、V2/outer-comparison normalizers/builders、V1→V2 migration与V2→V1 projection。
- **old reader：** `normalize_experiment_spec()`必须在fallback/merge/字段丢弃前检查显式version：missing继续legacy V1；显式V1正常；显式V2、空值、未知或非字符串明确抛`ExperimentSpecVersionError`。其余V1 normalization行为不变。
- **migration/projection：** `migrate_experiment_spec_v1_to_v2(raw_v1, *, domain_context, run_local_task_contract)`要求caller显式提供两者，先走strict V1 reader，核对legacy projection/domain与identity/capability/hypothesis hashes，deep-copy后只改version并加两个字段；旧checkpoint无A0 shadow保持V1-only。`project_experiment_spec_v2_to_v1()`集中字段过滤，结果必须exact等于原normalized V1，禁止caller各自删字段。
- **canonical hash：** UTF-8 JSON，`ensure_ascii=False/sort_keys=True/separators=(",", ":")/allow_nan=False`，`sha256:`前缀。set-like数组排序去重；source records按`(role, source_id)`、targets按`target_id`、requirements按`requirement_id`。contract hash覆盖移除自身hash后的完整normalized payload；spec hash由outer comparison拥有；hash mismatch拒绝而非重写。A2b必须给hypothesis binding和至少一个contract提供手工固定digest fixture，不能只让producer/reader共享helper自证；另测comparison派生字段tamper、comparison hash mismatch与invalid_v2 exact round-trip。
- **A2c run-local builder：** 输入冻结routing identity/capability、`CapabilityEvidenceBundleV1`中的typed hypothesis snapshot、structural benchmark/source records与asset refs；先核对snapshot文本等于normalized spec hypothesis，再要求snapshot hash存在于bundle source bindings、bundle hash与snapshot hash存在于capability resolution及contract source refs，使A2b的`hypothesis_hash`文本binding与A2c的完整snapshot lineage分别可验证且不混用。不读domain catalog/holdout manifest，不从domain字符串或45项表合成dataset/metric/baseline。每个selected source保留role/provenance/lineage/hash/validator profile；已注册Interface下资产/权限/外部完成不足输出`blocked`，Interface无法表达/验证所需source/profile才输出`unsupported`，均不得伪造asset。
- **A2d persistence：** shadow spec/comparison进入execution-package outer sidecar、entry snapshot与checkpoint；Gate C1后`run_manifest_json`记录contract version/hash/source refs，完整结果仍在canonical artifacts。

### A2测试owner与完成门

- **A2a tests：** 仅`tests/test_experiment_execution_alias_wrappers.py`，覆盖opaque wire的13类正反控与no-sidecar exact invariant。
- **A2b tests：** 新增`tests/test_experiment_spec_v2.py`作为集中owner；`tests/test_experiment_writer_contracts.py`只加V1 exact/old-reader regression；`tests/test_experiment_execution_input_builder.py`冻结live V1 exact shape。至少覆盖V1 model/normalizer显式V2拒绝、missing-version legacy、V2 top-level及继承nested字段exact-type拒绝、V2新增strict records的unknown/host-truth/reserved nested key拒绝、非法类型shadow在comparison中为`invalid_v2`、合法V1 freeform history/config exact round-trip且V2单边注入只产生`projection_mismatch`、V1→V2→V1 exact、context/contract/hypothesis文本binding三hash、手工固定digest、完整status/capability关系表、ready非空pre-run shape、selected evidence⊆allowed evidence、comparison三状态/派生tamper/hash、dict/record reverse order、load-bearing hash变化、多来源保留、无domain推断dataset/metric/baseline。完整hypothesis snapshot lineage不属于A2b完成声明。
- **A2c tests：** `tests/test_domain_context_v2.py`负责bundle/facts/envelope schema/hash/transition；新增独立`tests/test_task_capability_resolver.py`负责pure resolver，避免继续膨胀legacy fallback tests；`tests/test_experiment_spec_v2.py`负责contract binding；input builder只作负控。至少覆盖bundle top/nested exact keys、unknown/missing/null/duplicate/binding/hash、`hypothesis_snapshot_ref.hypothesis_text == normalized ExperimentSpecV2.hypothesis`、snapshot hash→bundle source binding→capability resolution/source refs→contract source refs的完整闭环、source reverse order、caller-extra-field不可见、Adapter→core单向import、resolver输入输出均经core normalize、capability v1→v2、全部状态边、terminal idempotence、ambiguous/insufficient不能mark unsupported且产生blocked contract、unsupported受控reason predicate、owner/stale/hash/config drift、九类匿名structural probes、歧义/composition、contract三状态、`production transition caller count=0`与holdout零命中。
- **A2d tests：** `tests/test_discovery_workflow_preflight.py`、`tests/test_experiment_coordinator_backend_passthrough.py`、`tests/test_experiment_backend_selection.py`、`tests/test_experiment_execution_input_builder.py`、`tests/test_experiment_execution_alias_wrappers.py`、`tests/test_codex_experiment_agent.py`、`tests/test_experiment_resume_policy.py`。覆盖两个精确transition callers、candidate pre-execution checkpoint顶层round-trip、invalid preflight不调用backend、五个mirror重建点、entry/main/stage-transition优先级、reverse ordering/deep-copy/tamper、same/next stage、legacy缺sidecar、executor exact V1、host/FSM/paper零漂移；AST/CodeGraph inventory必须恰为2。
- **默认不改source：** `core/checkpoint.py`、`core/stage_io_schema.py`只做round-trip验证；当前experiment sidecar位于checkpoint `data`内，而A0 migration shadow位于checkpoint顶层。只有失败测试证明现有schema真实丢字段时才暂停、修订清单后最小改owner。paper source在A2全部不改。
- **全批V1负控：** V1 model字段集合、builder/normalizer/input-builder输出、两个mirror key/value与neutral/legacy优先级、requirements/constraints/dataset/GPU/stage contracts/runtime、canonical artifact keys、host phase sequence、presence/listing、legacy resume与paper request bytes/hash全部不变；invalid shadow在shadow mode不能阻断或污染live V1。
- **完成门：** production仍只写/执行v1且behavior不变；v2 shadow可完整round-trip；capability与contract均来自generic typed evidence而非答案表；CodeGraph/AST writer inventory无越权；production source/config/prompt对45 ID/精确名称/预期映射零命中；整批真实diff独立审查无P0/P1后才进入A3。

## A3 — Paper V2保留stage snapshots与host projection lineage（仍为shadow）

### A3真值来源与schema策略（本版冻结）

| paper所需事实 | 唯一来源 | 禁止来源 |
|---|---|---|
| legacy paper metadata / adapter candidate | 当前`domain_metadata` legacy production projection | 不得把它当experiment后host truth |
| frozen routing identity / capability / run-local contract | `experiment_results.experiment_entry_snapshot`及A2 execution-package v2 sidecar | 不从live Adapter或当前global config重建 |
| experiment snapshot与canonical artifact refs | `experiment_results`中的execution stage/final closure/materials handoff | 不从routing metadata推断 |
| host validation projection | B1b由host path写入`experiment_results.host_validation_projection` | paper、router、executor均不得生成 |

- B1b尚未实现时，A3只能记录`projection_status="unavailable_shadow"`；不得据此降低当前production paper gate、改变claim或阻止既有paper run。
- identity/context hash mismatch写入v2 shadow lineage并标记invalid；production v1路径保持原行为。Gate C1 active后同一mismatch才fail closed。
- A3不向现有`paper_stage_v2_request_v1`、`input_snapshot_v1`、`input_summary_v1`、`paper_package_manifest_v1`或`paper_context_compact_v1`添加字段，避免同version扩shape与request hash漂移。

### `core/paper_stage_v2/contracts.py`

- **拟新增显式schema：** `paper_stage_v2_request_v2_shadow`、`paper_stage_v2_input_snapshot_v2_shadow`、`paper_stage_v2_input_summary_v2_shadow`、`paper_package_manifest_v2_shadow`、`paper_context_compact_v2_shadow`及相应TypedDict/normalizer contract；现有全部v1常量/shape不改。
- **迁移：** v1 -> v2 shadow builder可读旧request并从experiment truth附加hash-bound lineage；v1 reader不读取v2。Gate C1后若切live v2，需单独冻结canonical path/version/old-reader策略。

### `core/paper_stage_v2/paths.py`（A3 shadow物理路径owner）

- 冻结独立、可删除路径：`inputs/migration_shadow/stage_request_v2_shadow.json`、`inputs/migration_shadow/stage_input_snapshot_v2_shadow.json`、`inputs/migration_shadow/stage_input_summary_v2_shadow.json`、`bundles/migration_shadow/paper_package_manifest_v2_shadow.json`、`writeup_inputs/migration_shadow/paper_context_compact_v2_shadow.json`。
- 这些路径不进入当前writer visible allowlist，不替代canonical v1路径，不被publish gate视为必需artifact；整个`migration_shadow`目录删除后不影响v1 paper run。

### `workflows/discovery_loop.py` + `agents/experiment_coordinator.py`

- **workflow caller：** paper调用继续把legacy `_current_domain_payload()`作为`domain_metadata`；同时确保`multimodal_input_results`是当前run的coordinator result view，不从`current_domain_info`补experiment truth。
- **result view：** `ExperimentCoordinator.build_discovery_result_view()`显式保留A2 entry snapshot/spec-v2 shadow以及B1b未来host projection；只透传host truth，不自己生成projection。
- **测试：** 当前run ID/artifact scope绑定、stale `current_domain_info`负控、host projection只从experiment results读取。

### `core/paper_stage_v2/input_builder.py` + `runner.py`

- **保留v1：** `normalize_paper_stage_v2_request()`、`build_stage_input_snapshot()`、`build_stage_input_summary()`及其当前hash/路径输出byte/shape不变。
- **新增shadow builder：** 从v1 request和正确source precedence构建request/snapshot/summary v2 shadow；分别hash frozen identity、run-local contract、experiment snapshot和可选host projection source hashes，不复制measured results为metadata。
- **物理输出：** runner把v2 shadow records写到明确的migration-shadow输入路径，不覆盖现有v1 `stage_request.json`/snapshot/summary/manifest，不加入writer visible inputs。删除sidecar不影响v1 paper run。
- **测试：** `tests/test_paper_stage_v2_governance.py`与`tests/test_discovery_multimodal_only_paper_pipeline.py`验证v1 bytes/hash不变、v2 source precedence、projection unavailable、identity mismatch和sidecar隔离。

### `core/paper_stage_v2/evidence_packaging.py` + `writeup_inputs.py`

- **v2 shadow manifest/compact：** 只从hash-bound v2 shadow input生成routing identity、frozen paper adapter ref、run-local contract ref和host projection ref；context/Adapter不是measured evidence，不生成claim/evidence row。
- **production隔离：** 当前v1 package manifest、claim graph、registry、artifact inventory、writeup bundles与visible allowlist完全不读取v2 shadow。B1b前missing projection只记`unavailable_shadow`，不施加live claim ceiling。
- **Gate C1后：** active writer只消费source-hash匹配的validated claim types/validation types；paper Module仍不得重建projection。
- **测试：** `tests/test_paper_stage_v2_runner.py`增加v2 shadow lineage round-trip、metadata-not-evidence、hash drift、old-v1、missing projection和writer no-read tests。

### A3完成门

- v1 request/snapshot/summary/manifest/compact bytes、hash和paper行为不变；v2 shadow request -> snapshot -> manifest -> compact的identity/contract/source hashes一致。
- routing、experiment和host truth来源分开；tamper/mismatch在shadow中invalid，B1b前projection缺失只为`unavailable_shadow`。
- metadata不进入claim/evidence row；Adapter不成为实验事实；paper Module不生成host projection或实际validation type。
- 当前paper subflow、visible-input ownership、compile/review/publish gate和canonical输出文件名不变。

## A4 — 所有现有 exact-key consumer 改为读取正确字段

这一批是top-level catalog最终激活前的必要兼容层。原则是：大领域策略读取`domain_key`；执行/评价shape读取primary/auxiliary capability；hypothesis、dataset、benchmark、validator和paper消费者读取routing Module已经组合并冻结的对应快照，不得各自从domain字符串或TC编号重新推断，更不得回退到protein。

| 文件 | 拟修改 symbol | 当前问题 | 最小修改与保留 | 对应测试 |
|---|---|---|---|---|
| `core/hypothesis_domain_packs.py` | `resolve_hypothesis_domain_pack()` | 当前按legacy domain选择protein pack | Interface读取已冻结`hypothesis.pack_key`；`domain_key=ai4bio, primary=generic`返回generic；只有AI4Bio+TC1+明确protein task组合出的`protein_structure`快照才返回现有protein pack；专业实现不删 | generic AI4Bio、explicit protein、legacy direct兼容、TC1跨化学不误选protein pack |
| `agents/benchmark_context_builder.py` | domain defaults/maps及所有pack resolver callers（当前`42-58,134,191,222,259,279,292,413`附近） | offline mode/input/output defaults与resolver按legacy domain混用 | broad source policy读top-level；task/output/pack读capability或resolved experiment profile；删除`ai4bio -> protein`隐式可能 | protein/nonprotein AI4Bio、materials/climate、unknown |
| `core/benchmark_profiles.py` | profile registry、`get_benchmark_profile()`、adapter materialization | profile key既像domain又像task | broad profile提供领域规范；narrow benchmark由capability/task evidence选择；旧profile可作为capability兼容项，不复制成所有top-level默认 | broad/narrow resolution、illegal comparison、unknown |
| `agents/librarian.py` | 所有`resolve_hypothesis_domain_pack()` / `get_benchmark_profile()` caller | retrieval中仍把`current_domain`直接作为pack key | 从显式context分别取broad domain与capability；direct-entry无capability时generic | serial/parallel/direct/full workflow同构测试 |
| `agents/literature_connectors.py` | `EUROPE_PMC_DOMAIN_ALLOWLIST`（当前`38-40`）及source eligibility | exact legacy key混合source eligibility与窄任务 | source eligibility按top-level + 明确task evidence决定；不能把全部`ai4bio`机械允许或禁止 | allowed/disallowed/cross-domain source tests |
| `agents/judge.py` | `domain_weights`（`27-28`）、`select_best()`（`627-629`） | protein-specific weight由legacy domain直接选 | broad domain使用经验证的domain weights，否则generic；窄task差异从context显式传入，不从top-level猜 | host recomputation、generic/protein、order/tie tests |
| `agents/hypothesis_validator.py` | `_build_validation_prompt()`及`validate()`输入 | 自建DomainAdapter并按broad/legacy key重新读live metrics/gaps | 接受frozen hypothesis snapshot；无snapshot时generic/legacy兼容，不在active run重查live config | `tests/test_hypothesis_validator.py`增加frozen/legacy/mismatch/TC1跨领域 |
| `agents/critic.py` | `_build_debate_prompt()`、`debate_hypothesis()` | 按domain key调用`get_critic_perspective()`，可能与frozen snapshot漂移 | 接受frozen critic perspective/hypothesis snapshot；domain只作broad label | 新增`tests/test_critic_domain_context.py`，覆盖resume/config drift/order |
| `core/memory.py` | `add_finding()`、`add_hypothesis_outcome()`、`_entry_matches()`、readers | entry只稳定保存legacy domain；仅改matcher无法capability-aware | 引入`memory_entry_v2`、canonical capability signature、context identity hash和Legacy Reader；unknown/ambiguous/跨领域fail closed；goal similarity保留 | 新增`tests/test_findings_memory.py` |
| `workflows/discovery_loop.py` | 当前所有`resolve_hypothesis_domain_pack(self.current_domain...)` caller（`1638,1727,1832,2124`附近） | workflow直接用overloaded current_domain选窄pack | 统一从`_current_domain_payload()`取冻结`hypothesis`快照；workflow只路由，不含领域/TC/task `if` | hypothesis生成各入口、resume、follow-up |
| `workflows/discovery_loop.py` | `_build_generation_literature_context()`当前`get_domain_context(self.current_domain)`及5个memory calls | stage brief和memory readers/writers会绕过frozen context/缺少capability参数 | 从v2 hypothesis snapshot读取；2 readers+3 writers均透传identity/capability signature/hash/legacy policy | `tests/test_hypothesis_stage_brief.py`、workflow preflight、new memory tests |

### A4 memory migration contract

- 新entry固定`schema_version=memory_entry_v2`，至少含`domain_key/primary_capability_key/auxiliary_capability_keys/context_identity_hash/goal_normalized/entry_type`；auxiliary canonical排序。
- 旧entry按`memory_entry_v1`读取；只有无歧义legacy domain且goal相容时可作为broad历史，不能伪造capability。ambiguous/unknown legacy默认不注入。
- workflow全部实际callers必须逐一改签名，共2 readers+3 writers：`get_related_failures()`（约10291）、`build_hypothesis_generation_context()`（约13245）、两处`add_finding()`（约11516、12030）与`add_hypothesis_outcome()`（约13358）。五处均接收domain identity、capability signature、context identity hash与legacy-read policy；测试fakes不能用无约束`**kwargs`掩盖漏传。
- broad domain相同不等于capability相容；同属TC5也不能跨climate/ocean/agriculture无条件复用。composition兼容规则必须显式、对称并有reverse-order测试。

## A4 完成门

- CodeGraph impact和结构搜索确认所有`get_domain_context(`、`get_critic_perspective(`、`DOMAIN_CONFIG`、hypothesis pack/profile resolver、legacy exact-key comparison都有明确“读identity、读frozen snapshot还是只作legacy兼容”的决定；实施记录附完整命中清单。
- top-level `ai4bio`在没有protein capability时，Librarian/Hypothesis/Benchmark/Judge/Memory/Experiment/Paper均不出现protein specialization。
- legacy checkpoint/context兼容只存在于A0 Legacy Reader与A4 memory Legacy Reader；active业务caller不维护legacy/new双轨。A4新增consumer在Gate C1前保持dormant，production继续legacy行为。
- 仍不激活production LLM routing prompt；prompt/legal-label一致性在阶段C完成后统一激活。

## 阶段 A 明确不修改的文件

- `core/dataset_selector.py`、`agents/experiment_objective.py`、`core/domain_relevance.py`、`agents/result_analyzer.py`：等 context seam稳定后在阶段 B改。
- `core/paper_stage_v2/codex_draft.py`、`compile.py`、`plotting.py`、所有 prompt：阶段 A不触碰科学内容。
- `core/paper_stage_v2/contracts.py`仅在A3新增并行v2 shadow schema；现有v1 schema/shape不改。任何live schema切换都留到Gate C1，不能在A3用同version扩shape。

# 文件级改造单：阶段 B——evidence contract对齐与通用路径领域泄漏

阶段B依赖A0-A4 shadow能力已完成且未激活。复审证明当前dedicated design、stage contract、manifest contract与artifact validator强制real non-synthetic dataset；因此不能只在Adapter层声称formal/simulation/interactive合法。B先对齐host-owned evidence contract，再清理领域泄漏。每个子批次单独批准，不与A或prompt批次混交。

## B0 — EvidenceQualification治理设计冻结（文档批次，单独批准）

### `docs/design/experiment_validation.md`

- **当前truth：** Stage1/2及后续exit要求real、traceable、non-synthetic dataset；在B0批准并落地前，所有代码和验收继续服从该规则。
- **拟修改内容：** 保持五stage、`implementation_review -> stage_transition`、host ownership和canonical keys不变；把“所有任务一律real dataset”深化为host-owned、多来源`EvidenceQualification` Interface。
- **pre-run source contract：** `allowed_evidence_classes[]`与`selected_evidence_sources[]`；每个source使用A2b strict nested schema，独立记录`source_id/evidence_class/role/provenance/lineage_flags/source_refs/source_payload_hash/validator_profile_key/validator_profile_version/payload_hash`。`is_real_data/is_synthetic`保留为legacy/lineage事实，不再单独决定task qualification。
- **生命周期分离：** run-local contract只写`requested_validation_targets[]`、`claim_policy`和`external_validation_requirements[]`；不得预写实际validation level/validated claims。host projection在运行后写`qualified_evidence_sources[]/validated_claim_types[]/validation_types[]/unmet_external_requirements[]/source_refs/source_hashes/gate_status`。
- **合并规则：** B0必须定义多来源role、冲突、缺失validator、source hash drift、降级与失效重建；formal/computational/retrospective/prospective等validation types是集合而非简单全序，不计算虚假的“最高等级”。
- **stage语义：** Stage1仍要求小型、真实存在、可追溯、task-qualified evidence substrate，proxy/mock不能单独exit；Stage2要求domain-relevant且hypothesis-faithful。formal library必须有version+checker，simulation必须有fidelity/validator，interactive必须有environment version+trajectory/safety；任何class都不能冒充更高claim。
- **兼容/rollback：** 明确legacy data manifest如何映射新qualification；未识别class和missing validator profile默认fail closed。设计未获用户批准时不修改任何host code。
- **审核门：** dedicated design diff由独立review确认没有弱化真实性、泄漏、provenance、host gate或paper claim约束。

## B1a — EvidenceQualification schema、stage/manifest与writer/runtime contract

| 文件 | 拟修改symbol | 最小修改 | 保留/兼容 | 测试 |
|---|---|---|---|---|
| `core/experiment_schema.py` | `RunLocalTaskContractV2`及source-level qualification nested models | 在`ExperimentSpecV2`中定义strict、versioned selected sources/requested targets/claim policy；v1不变且不预写host validation truth | unknown field reject；legacy mapping只经reader | `tests/test_experiment_writer_contracts.py` |
| `core/experiment_stage_contracts.py` | `EXPERIMENT_STAGE_CONTRACTS`、normalizers/renderers | 增加allowed/required evidence qualification语义，不改stage名/顺序 | legacy real-data路径仍合法；proxy-only仍拒绝 | `tests/test_experiment_contract_aliases.py` |
| `core/experiment_manifest_contracts.py` | `REAL_DATA_REQUIRED_STAGES`及data-source contract | 引入versioned qualification contract；legacy set保留给v1，不能全局删除 | canonical data source/provenance字段保留 | artifact/writer contract tests |
| `core/stage_runtime_config.py` | `requires_real_data` projection/runtime instructions | v1继续real-data flag；v2输出allowed classes/source roles/validator profiles/requested targets/claim policy | 不让executor决定qualification | 新增/扩展contract tests |
| `core/experiment_writer_contracts.py` | dataset/evidence writer contract render | 要求writer写真实provenance、class-specific refs和contract hash | 不把optional artifact存在当通过 | `tests/test_experiment_writer_contracts.py` |
| `core/experiment_validator_texts.py` | dataset/manifest validator script/text | 由v2 contract渲染class-specific checks；legacy v1原规则保留 | 无domain字符串捷径、无claim升级 | validator text tests或writer contract owner tests |
| `agents/experiment_execution_input_builder.py` | requirements/contract serialization | 只从frozen v2 contract注入；缺qualification为unsupported | A2 shadow/live分离保持 | `tests/test_experiment_execution_input_builder.py` |
| `core/experiment_artifact_contracts.py` | optional artifact/path contract与source refs | 为formal proof、simulation fidelity、trajectory/safety等qualification refs提供统一可选扩展Seam；canonical keys不变 | 未使用的optional refs不冒充存在 | artifact contract tests |
| `core/stage2_artifact_normalizer.py` | selected candidate/data-source normalization | 保留source-level qualification、provenance和hash；不得用candidate identity覆盖qualification truth | 现有Stage2 canonical identity规则保留 | Stage2 normalizer tests |
| executor/artifact skill rules | `codex_skills/ai4s-experiment-executor/references/common/dataset_policy.rules.md`、stage rules、`codex_skills/ai4s-artifact-contract/references/*.rules.md` | 由批准后的v2 contract渲染class-specific执行/writer规则 | v1 real-data规则继续适用；不能先改技能文案绕过host | skill/reference contract tests或静态一致性检查 |
| `resources/codex_schemas/*`（条件性） | 真实writer schema owners | 只有v2 source refs需要进入现有schema时才最小升版 | 不为对称性批量改schema | schema validation tests |

## B1b — Deterministic qualification、host projection与stage exit

| 文件 | 拟修改symbol | 最小修改 | 保留/兼容 | 测试 |
|---|---|---|---|---|
| `core/artifact_validator.py` | dataset manifest validation、summary builder、repair hints | 按active contract逐source dispatch validator profile；返回qualified sources/validation types/validated claims/source hashes；unknown/missing fail closed | canonical keys、atomicity、legacy v1 real-data checks | `tests/test_artifact_validator_atomicity.py` |
| `core/artifact_validation_view.py` | artifact validation -> readiness/state view | 保留source-level qualification与hash，不再压成单一real-data bool | legacy view字段继续派生 | qualification seam tests |
| `core/experiment_validation_design.py` | validation design与dataset eligibility | 读取frozen source contract/validator profiles；未识别class fail closed | host design ownership不变 | validation-design tests |
| `agents/implementation_fit_reviewer.py` | implementation review dataset/evidence context | 评审方法与source-level qualification是否匹配，不只读real-data二值 | reviewer仍不拥有stage transition | reviewer tests |
| `core/experiment_state_machine.py` | Stage2-5 technical/exit gates | 从host qualification view判断task-qualified evidence；不硬编码所有class必须`is_real_data=True` | 五stage、hard phase顺序和host decision不变 | `tests/test_experiment_stage_exit_gates.py` |
| `core/experiment_state_summary.py` | stage completion summary | 与state machine读取同一qualification projection/version/hash | 不独立重算第二套evidence truth | summary/state tests |
| `core/state_evidence.py` | state evidence projection | 输出source-level缺口/validator状态，不把非real一律变成synthetic | legacy warning可保留为派生 | state-evidence tests |
| `agents/supervision_engine.py` | host transition evidence view/projection builder | 从artifact validation、implementation review、state gate构建host validation projection；不再把所有非real压成synthetic | projection是derived view，不替代source truth | supervision phase/state tests |
| `agents/supervision_instruction_specializer.py` | repair/switch/request instructions | 根据缺失source/validator给class-specific方向，不对formal/simulation/interactive错误要求real dataset | directional reply与phase ownership不变 | instruction-specializer tests |
| `agents/codex_experiment_agent.py` | artifact summary/transition snapshot/checkpoint integration | 持久化projection与source refs，resume mismatch时重建/fail closed | executor声明不能覆盖host truth | `tests/test_codex_experiment_agent.py`、`tests/test_experiment_stage_exit_gates.py` |
| `core/experiment_materials.py` | paper-facing stage material record | 保留qualified sources、validation types、validated claims与source hashes | measured results仍来自canonical artifacts | experiment-materials tests |
| `core/paper_stage_v2/content_review.py` | claim ceiling guard（只在现有review Seam内） | 阻止simulation->experiment、retrospective->prospective、text proof->formal等越级措辞 | 不让词表本身成为evidence | content-review tests |
| reviewer skill rules | `codex_skills/ai4s-implementation-reviewer/references/common/*.rules.md`、`references/stages/*.review.md` | 与B0批准的qualification/validator规则一致 | skill不能替代deterministic host gate | 静态contract一致性+reviewer tests |

### B1总完成门

- B0 dedicated design已批准；schema、writer/runtime、deterministic validator、artifact view、validation design、reviewer、state machine/summary/evidence、supervision、materials和paper guard对同一contract version/hash达成一致。
- legacy v1 data run保持现有gate；v2 formal/simulation/interactive正控只在拥有required provenance+validator profile时通过；同名伪造、missing checker/fidelity/environment、claim越级全部失败。
- stage names、hard phases、host ownership、canonical keys和paper subflow不变。
- B1在Gate C1前可用active fixture测试，但production默认仍legacy；真实diff再次独立审查。
- 新增`tests/test_evidence_qualification_contract.py`作为table-driven Seam test，至少覆盖legacy real-data正控、multi-source、simulation/formal/interactive有无validator、source/hash mismatch、executor伪造、host consumers一致、projection失效重建与validation types非全序；实施前再用CodeGraph impact区分真正source diff与read/verify-only owner。

## B2 — Experiment/data/metric/domain leakage fail-closed

| 文件 | 拟修改 symbol | 最小修改 | 明确保留 | 测试/风险/回滚 |
|---|---|---|---|---|
| `main.py` | `run_new_experiment()` | 空goal重新询问或非零退出；删除runtime protein-ligand default | 正常CLI/交互goal和resume menu | `tests/test_main_experiment_stage_entry.py`; 风险低 |
| `core/dataset_selector.py` | defaults、`_resolve_catalog_domain()`、`_build_ai4s_datasets_candidates()`、`_build_candidate_pool()`、guardrails、helper/CLI | 只有已冻结experiment dataset policy明确选择protein profile时才用protein pool/PDB；其他按组合后的Domain+Task Capability快照与catalog tags选ready候选，无候选输出unsupported并fail closed；helper写入canonical context引用 | source order、fixed IDs、manifest identity、scope、probes、no arbitrary files | 扩展`tests/test_dataset_selector.py`; 不添加/下载新dataset；回滚不能恢复silent protein |
| `agents/experiment_objective.py` | `_guess_primary_metric()`和metric resolution code | benchmark evidence > explicit metric > resolved experiment capability/profile > unknown；删除无条件RMSD code fallback | explicit protein capability可返回RMSD/TM-score；SOTA evidence rules | 新增objective tests；prompt preference留到C |
| `core/benchmark_profiles.py` | unknown default profile `740-755` | unknown不预设accuracy/rmse，或标记为candidate-only而非selected；不得用于scientific success | protein/climate/neuro/drug profiles、adapter materialization | profile tests；风险是旧tests期待默认值，需以explicit evidence替换 |
| `core/domain_relevance.py` | `assess_dataset_domain_relevance()` | 未覆盖rule返回unverified/false-positive-proof状态，不再`relevant=True` | 已有五个evidence-backed rules | domain relevance positive/hard-negative/unsupported tests |
| `agents/result_analyzer.py` | `assess_scientific_utility()` | 分离technical success与scientific useful；metric/relevance/capability未验证时false | protein RMSD thresholds暂保留，后续可迁capability | protein/materials/unknown三向测试；防止host gate误提升 |
| `agents/experiment_execution_input_builder.py` | Stage 2 requirements `357-376` | 通用subset身份文案；由selected dataset capability追加PDB特例 | artifact paths、stage evidence、canonical keys | builder exact-text/semantic assertions；避免快照全量脆弱匹配 |
| `core/experiment_validator_texts.py` | Stage 2 writer contract around `1100-1105` | PDB示例改为domain-neutral subset/split；可从selected plan注入专业例子 | canonical keys、stage evidence位置、overwrite semantics | validator text tests；不得改变gate |
| `core/artifact_validator.py` | `STAGE_ARTIFACT_REPAIR_HINTS` around `125-129` | 默认hint领域中立；protein candidate时添加PDB hint | validation logic和canonical artifacts | artifact validator tests |

## B3 — Paper 专业配置归位与确定性内容泄漏清除

| 文件 | 拟修改 symbol | 最小修改 | 明确保留 | 测试/风险/回滚 |
|---|---|---|---|---|
| `agents/domain_adapter.py` | AI4Bio+TC1明确protein任务组合出的`paper_adapter` | 把当前`multimodal_paper.py`中的hypothesis seed、reference story、可安全迁移的plot/writing semantics收敛到现有Adapter override；由冻结的组合快照选择，不由`domain_key=ai4bio`或`TC1`单独选择 | protein术语、reference priority和专业能力；generic default adapter | adapter merge、protein/non-protein AI4Bio、AI4Chem docking selection tests；不新增registry |
| `core/multimodal_paper.py` | `_hypothesis_seed_adapter_config()`、`_use_default_protein_reference_story()`及reference helpers | 只读adapter；完成兼容测试后删除`"protein" in domain_key` fallback，避免双轨 | normalized metadata、adapter formatting、reference pipeline | `tests/test_multimodal_paper_adapter.py` protein正控/nonprotein负控/old empty metadata |
| `core/paper_stage_v2/codex_draft.py` | host fallback expansion、claim label、early-section replacements、experiments/conclusion canonicalizers | host fallback从section packets/context/evidence生成；canonicalizer只清洁结构/模板，不写固定机制、dataset、metric或数值；protein内容只能来自visible packet/adapter | writer schema、six sections、grounding、citation、density/page、failure policy | 先加nonprotein failing tests，再最小替换；该文件高风险，分host fallback与canonicalizer两个独立commit/回滚点 |
| `core/paper_stage_v2/compile.py` | `_artifact_caption_text()` | generic artifact ID默认caption领域中立；优先使用plan/adapter/evidence caption | stable artifact IDs、LaTeX sanitizer、placeholder policy | materials negative/protein explicit caption tests |

`core/paper_stage_v2/plotting.py` 本阶段默认不改：已有证据条件化和非蛋白负控。只有实施B3时证明某个label无证据触发，才把该单一映射加入同批并先写失败测试，不能以全局字符串替换扩大范围。

## B4 — 能力不足的诚实表达（不批量造 packs）

- `core/hypothesis_domain_packs.py::GenericHypothesisDomainPack` 默认保留。仅当 caller错误地把空task/metric当resolved时，修caller/status，不把generic pack填成新的固定domain列表。
- `core/benchmark_profiles.py`、`core/dataset_selector.py`、`core/domain_relevance.py`统一使用现有dict/result中的 resolved/generic/unsupported语义；如果需要新增状态字段，应在原返回结构内最小添加，不新建 capability manager。
- 新增某一领域的真实 dataset/profile/validator/paper adapter必须是独立、证据驱动的后续任务，包含数据provenance、benchmark/metric定义和正负测试。本计划不承诺一次完成15个领域能力。

# 文件级改造单：阶段 C——prompt 整改（暂缓实施）

本轮只做 inventory；阶段 C 必须在 A/B contract 和代码 fallback稳定后单独实施。prompt 修改不能与第一批混合。

| prompt类型 | 当前文件/symbol | 当前状态/问题 | 后续修改方向 | 为什么不能先改 |
|---|---|---|---|---|
| Routing system/user prompt | `agents/domain_adapter.py::identify_domain(),identify_and_translate()` | active；label descriptions/examples硬编码，与catalog重复 | 从同一catalog生成legal labels/descriptions；允许unknown；保持original goal；不加入hidden task registry | A前仍有第二owner和context丢失，先改措辞不能保证一致传播 |
| Retrieval query few-shot | `agents/librarian.py::_generate_multi_strategy_queries()` | active；示例全是protein/MD | 使用domain_context变量或2-3个差异明显且不作为默认答案的AI4S示例；query仍受当前goal/evidence约束 | 先确保显式domain不被覆盖 |
| Generator SOTA analysis | `core/prompts.py::generator_analyze_sota()`；caller `agents/generator.py:98` | active；`DFT/MD/Protein Folding`三项示例可能锚定范围 | 用current domain focus/metrics注入，或用domain-neutral architecture/scientific-method contract | 先固定context注入边界 |
| Generator structured ideation | `agents/generator.py` prompt builders | active；已接收`domain_focused_prompt`和benchmark context，总体较通用 | 只补context ownership说明和unknown限制；不堆`if domain` | 当前不是主要leak，优先级低于代码fallback |
| Legacy paper prompts | `core/prompts.py::paper_related_work(),paper_methodology()` | repository caller未发现；related-work固定FrameDiff/AlphaFold3/RFdiffusion | 若仍无caller则删除/委托current paper stage；若出现caller则改为evidence/domain adapter输入 | 不应维护无caller旧路径 |
| Legacy domain prompt | `core/prompts.py::domain_identify()` | repository caller未发现；只有8个旧labels | 若仍无caller则删除/委托DomainAdapter | 避免第三份catalog |
| Objective SOTA extraction | `agents/experiment_objective.py` prompt around `492-524` | active；声明protein_structure优先RMSD | prompt只要求从explicit benchmark/profile/evidence抽取，不凭routing string偏好metric | B先删除代码无条件RMSD，防prompt改完仍被fallback覆盖 |
| Paper planner/writer | `core/paper_stage_v2/codex_draft.py::_build_planner_prompt(),_build_writer_prompt()` | active；通用contract强，但当前compact context缺domain metadata | 注入A产生的paper context；通用prompt描述证据/section/output contract，专业内容由packet/adapter提供 | A前没有可靠context，先改只会鼓励模型猜测 |
| Host fallback prose | `codex_draft.py` deterministic sentences | active code，不是LLM prompt；固定protein内容 | 在B处理为evidence-driven code，不等到C | 这是确定性输出漏洞，不能误归为“只改prompt” |
| Writer revision/reviewer | `codex_draft.py::_build_page_fit_revision_prompt(),_build_content_review_revision_prompt()`；`content_review.py` review builders | active；大部分是通用gate，领域term guard合理 | 只注入允许的domain terms/units/claim scope；保留unsupported-term fail-closed | 先稳定writer packet和专业术语owner |
| Method-figure Codex/VLM prompts | `plotting.py::_build_codex_method_figure_prompt(),_build_method_figure_image_prompt(),_build_method_figure_image_edit_prompt(),_build_method_figure_vlm_review_prompt()` | active；已有brief/evidence驱动和generic tests | 显式加入paper_adapter plotting semantics；保持无证据不得生成专业组件 | A后才有adapter context，且当前不是首要leak |
| Test snapshots/fixtures | paper/domain/librarian tests | protein fixture多 | protein正控保留，新增materials/climate/astronomy/unknown负控；避免只替换字符串 | 测试必须跟随已批准contract，不先冻结猜测结构 |

阶段 C 的完成条件不是“源文件没有 protein 字符串”，而是：通用prompt不规定具体子领域答案；专业prompt context可追溯到当前 `domain_context`、文献、假设和真实artifacts；non-protein负控不出现无证据protein术语；protein正控仍保留专业细节。

# 文件级改造单：阶段 D——3 个代表领域纵向闭环

阶段D不是再改一轮框架，而是使用A-C完成的同一个Interface，以现有protein回归、material-property开发探针和generic spatiotemporal-forecast开发探针验证三种差异明显的科学形态。D的硬前置是B0/B1 evidence contract已批准、实现并通过host-gate复审，Gate C1也已完成；否则真实run不得开始。开发探针不得使用45项ID或精确任务别名，也不计入F2成绩。如果需要改workflow才能支持某领域，立即停止并回到shared Interface批次，不能在D中顺手增加领域`if`。

## D0 — 每个开发探针动态冻结run-local task contract

每个开发探针在执行/下载数据前，必须由`core/experiment_spec.py`的v2 builder根据冻结identity、capability、hypothesis、benchmark evidence和可用资产生成`RunLocalTaskContractV2`；live input builder仍只产v1，外层execution-package Seam负责v2 persistence。contract写入ExperimentSpecV2 sidecar/checkpoint/experiment snapshot，并由`run_manifest_json`引用version/hash/source refs；不得把45项或开发探针本身写入production domain/profile/dataset配置：

- top-level `domain_key`、`secondary_domain_keys`、natural-language `task_descriptor`、一个`primary_capability_key`和0-N个`auxiliary_capability_keys`；
- `execution_mode`、`allowed_evidence_classes[]`、source-level `selected_evidence_sources[]`、`evaluation_protocol`、`requested_validation_targets[]`、`external_execution_required`、`claim_policy`与external validation requirements；实际`validation_types[]`和validated claims只能由运行后的host projection产生；
- 至少一个真实、可追溯、许可证可接受且可小规模运行的dataset候选；
- benchmark ID/protocol/split/leakage rules；
- primary/secondary metrics、direction、unit、aggregation和uncertainty要求；
- 至少一个公平baseline及其执行或文献核验方式；
- Stage 1-5在该task上的具体允许数据、exit evidence和validator规则；
- plot/table语义、writer terminology、reviewer unsupported-term guards；
- compute、依赖、数据路径、seed和失败模式。

缺任一关键项时，该run保持L1或`partial`，不得靠generic默认值假装L2。开发测试可以断言字段shape、composition和fail-closed，但不能把精确任务名加入生产matcher。

## D1 — `ai4bio` / 现有`protein_structure`回归迁移

现有protein正控只证明legacy迁移、TC1方向性能力和专业Adapter没有退化，不计入BIO-01..03任何holdout成绩。测试不得增加三个holdout任务名的精确匹配。

| 文件 | 计划动作 | 完成条件 |
|---|---|---|
| `agents/domain_adapter.py` | broad key改为`ai4bio`；明确protein结构任务选择TC1，并组合出完整protein hypothesis/experiment/paper快照 | 非protein AI4Bio目标不选protein profile；AI4Chem docking虽同为TC1也不误选protein pack |
| `core/hypothesis_domain_packs.py`、`core/benchmark_profiles.py`、`agents/benchmark_context_builder.py` | resolver按capability选择现有protein专业逻辑 | 现有task/metric/benchmark能力不下降 |
| `core/dataset_selector.py`、`core/stage1_dataset_slice.py` | protein capability继续选择当前stable candidates/Stage1 fixed slice | dataset IDs、split/provenance和artifact IDs不变 |
| `core/domain_relevance.py`、`agents/result_analyzer.py` | protein relevance和scientific metric规则显式挂在capability | 缺RMSD/错误dataset仍fail；合法metric正控通过 |
| `agents/domain_adapter.py`、`core/multimodal_paper.py`、paper V2 shared modules | protein paper专业配置从Adapter注入 | paper保持专业，非protein AI4Bio无protein词 |
| 现有domain/experiment/paper tests | 将fixture同时写top-level和capability；保留legacy reader案例 | protein端到端静态/模拟回归通过 |

## D2 — `ai4materials` / material-property开发探针

D2实施前从后文R/H/A/X/V/P owner sets冻结真实子集；必须先记录catalog entry、loader/probe、licence/version/hash与validator profile/version。缺任一项只能到L1；若需要改变profile schema或host gate，停止D2并返回B1 shared repair。

| 文件 | 计划动作 | 完成条件 |
|---|---|---|
| `agents/domain_adapter.py` | 补全materials Domain Adapter与TC3等通用composition；task descriptor由run动态产生 | 中英材料属性目标稳定；无MAT-01..03精确任务alias |
| `agents/domain_keywords.py`、`agents/literature_connectors.py`、`agents/librarian.py` | 增加经正例/hard-negative验证的retrieval/source policy；无证据不启strict filter | literature结果不被protein/chemistry噪声主导 |
| `core/hypothesis_domain_packs.py` | 先尝试generic pack + materials profile；只有真实task-specific逻辑无法表达时才增加materials Adapter实现 | 不为“形式对称”创建浅Module |
| `core/benchmark_profiles.py`、`agents/benchmark_context_builder.py` | 从当前开发目标/evidence动态冻结property benchmark、metric方向/单位与合法comparison | benchmark bundle resolved且可审计；不预填holdout assets |
| `ai4s_datasets/dataset_catalog.json`、registry/slice owner、`core/dataset_selector.py` | 登记真实ready候选、loader、small split和leakage/provenance规则 | 无PDB fallback；dataset manifest真实完整；asset license/version/hash可追溯 |
| B1 validator-profile registry、`core/artifact_validator.py` | 增加已冻结Interface下的materials property validator Adapter | 缺unit/split/provenance/profile不能通过；不在D2改host gate |
| `core/domain_relevance.py`、`agents/result_analyzer.py` | materials dataset relevance与scientific sufficiency规则 | technical success不自动等于scientific success |
| `agents/domain_adapter.py::paper_adapter`、shared plotting/writer/reviewer | 配置材料术语、metric labels/units、method/result图表和unsupported protein guards | 论文专业且不出现protein幻觉 |
| 对应现有tests | materials routing/retrieval/experiment/paper正控和protein-token负控 | 达到L3静态验收；真实受控run后达到L4 |

## D3 — `ai4climate` / generic spatiotemporal-forecast开发探针

D3同样先冻结R/H/A/X/V/P真实子集；时空asset与forecast validator profile是前置条件，不能只增加routing/metric文本。

| 文件 | 计划动作 | 完成条件 |
|---|---|---|
| `agents/domain_adapter.py` | 增加climate task/capability、spatiotemporal context和paper adapter | weather/climate目标与generic time-series不混淆 |
| `agents/domain_keywords.py`、`agents/literature_connectors.py`、`agents/librarian.py` | source/query/filter policy覆盖forecast、reanalysis、extreme-event等真实语义 | retrieval正负测试通过 |
| `core/benchmark_profiles.py`、`agents/benchmark_context_builder.py` | 明确forecast horizon、split、RMSE/ACC/skill等metric角色，不机械复用现有字符串默认 | protocol和metric unit/direction可追溯 |
| `ai4s_datasets/dataset_catalog.json`、registry/slice owner、`core/dataset_selector.py` | 真实小型时空数据候选、时间split、无未来泄漏规则 | Stage2可小规模真实运行且manifest/asset hash完整 |
| B1 validator-profile registry、`core/artifact_validator.py` | 增加已冻结Interface下的forecast/physical-consistency validator Adapter | horizon/time split/future leakage/profile任一缺失均block；不在D3改host gate |
| `core/domain_relevance.py`、`agents/result_analyzer.py` | 时空dataset relevance、forecast scientific utility和uncertainty规则 | 未来信息泄漏/错误时间split被block |
| `agents/domain_adapter.py::paper_adapter`、shared plotting/writer/reviewer | 时空图、forecast skill、horizon/cohort术语与review guards | paper专业且无protein/material幻觉 |
| 对应现有tests | climate context/resume、dataset、metric、paper正负控制 | 达到L3静态验收；真实受控run后达到L4 |

## D4 — Pilot 后的框架反证门

三领域都达到至少L3后，回答以下问题；任何“否”都先修共享框架，不能继续堆其余12领域：

1. 三个领域是否使用同一个workflow、ExperimentSpec、host supervisor和paper subflow？
2. 新增materials/climate时，是否没有在`discovery_loop.py`、stage FSM或paper runner添加领域`if`？
3. dataset/metric/validator/writer差异是否都能从同一`domain_context` Interface和真实artifacts解释？
4. 删除某个领域Adapter后，复杂度是否只在该领域消失，而不会迫使修改共享caller？
5. generic/unknown是否仍fail honestly，protein是否没有因通用化退化？

# 文件级改造单：阶段 E——其余 12 个领域分波次补齐

阶段E不再以“共享文件同E1”作为模糊文件单。每个领域是一个可单独批准、停止和复审的vertical slice；使用不复刻holdout精确任务名/映射的开发探针，E阶段只形成readiness，不产生F2成绩。

## E阶段固定owner sets（精确文件）

| Set | source files | test files |
|---|---|---|
| `R` routing/retrieval | `agents/domain_adapter.py`、`agents/domain_keywords.py`、`agents/literature_connectors.py`、`agents/librarian.py` | `tests/test_domain_adapter_fallback.py`、`tests/test_domain_catalog_consistency.py`、`tests/test_domain_keyword_filter.py`、`tests/test_literature_source_policy.py`、`tests/test_librarian_end_to_end_smoke.py` |
| `H` hypothesis/benchmark | `core/benchmark_profiles.py`、`agents/benchmark_context_builder.py`；`core/hypothesis_domain_packs.py`仅在generic snapshot无法表达经测试证明的真实差异时加入 | `tests/test_benchmark_protocol_hypothesis_alignment.py`、`tests/test_benchmark_reference_policy.py`、`tests/test_hypothesis_validator.py`、`tests/test_critic_domain_context.py` |
| `A` asset/runnable slice | `ai4s_datasets/dataset_catalog.json`、`ai4s_datasets/README.md`；`core/ai4s_dataset_registry.py`和`core/stage1_dataset_slice.py`仅在现有registry/slice Interface无法表达时改；经批准的domain-neutral loader/download/probe helper | `tests/test_ai4s_dataset_registry.py`、`tests/test_stage1_dataset_slice.py`、`tests/test_dataset_selector.py`及每个新增loader/probe真实测试 |
| `X` experiment/scientific validity | `core/dataset_selector.py`、`agents/experiment_objective.py`、`core/domain_relevance.py`、`agents/result_analyzer.py`；消费B1 contract，不在领域批次改stage governance | `tests/test_dataset_selector.py`、`tests/test_discovery_objective_summary.py`、`tests/test_experiment_stage_exit_gates.py` |
| `V` validator Adapter implementation | `core/artifact_validator.py`、`core/experiment_validator_texts.py`及B1冻结的validator-profile registry/dispatch Seam；只增加已批准Interface下的真实profile/Adapter | `tests/test_evidence_qualification_contract.py`、`tests/test_artifact_validator_atomicity.py`、`tests/test_experiment_stage_exit_gates.py` |
| `P` paper Adapter | `agents/domain_adapter.py`的paper snapshot、`core/multimodal_paper.py`的现有Adapter reader；shared writer/plot/reviewer若失败，先作为独立shared-bug批次重新列文件，不在领域slice顺手修改 | `tests/test_multimodal_paper_adapter.py`、`tests/test_paper_stage_v2_runner.py`、`tests/test_paper_stage_v2_content_review.py` |

每个sub-batch开始前从R/H/A/X/V/P中冻结实际需要的子集并写入实施台账；必须列出catalog entry、loader/probe、license/version/hash、validator profile/version和对应测试。大二进制只记录provenance/cache位置，不默认提交。若缺asset或profile，只能停在L1。

修改profile schema、host gate或dispatch Interface不属于领域slice：一旦需要，立即停止并返回独立shared B1 repair。只有在B1已冻结Interface下增加真实领域Adapter才允许列入V。若需要修改`discovery_loop.py`、stage FSM、supervision、paper runner或新增领域workflow，亦立即停止并复审共享Interface。

## E1 — 连续数值、仿真与工程约束

| Sub-batch | domain / directional development probe | owner sets | 真实asset前置条件 | stop condition / 完成门 |
|---|---|---|---|---|
| E1a | `ai4chem`；与F2不同的reaction/quantum property小探针 | R+H+A+X+V+P | 可合法访问的小型化学property数据、unit/assay/provenance、entity/scaffold split、fair baseline | 无asset/profile停L1；达到context->contract->canonical artifacts->paper readiness；无protein/PDB或F2答案 |
| E1b | `ai4physics`；小型versioned PDE/simulator探针 | R+H+A+X+V+P | simulator/version、equation/boundary/mesh、fidelity/constraint与solver baseline | B1未支持该evidence class/profile则阻断；不得用generic RMSE单独通过 |
| E1c | `ai4energy`；非holdout的system/property探针 | R+H+A+X+V+P | unit-level split、operating conditions、provenance、uncertainty与安全ceiling | 无真实单位/时间隔离或validator profile停L1；不得借materials结果宣称energy完成 |
| E1d | `ai4engineering`；小型versioned simulation/sensor probe | R+H+A+X+V+P | geometry/load/sensor/simulator provenance、fidelity与safety limits | 需要workflow领域`if`即停止；paper明确simulation/field ceiling |

## E2 — 人体、生物与敏感数据约束

| Sub-batch | domain / directional development probe | owner sets | 真实asset前置条件 | stop condition / 完成门 |
|---|---|---|---|---|
| E2a | `ai4medicine`；非holdout的deidentified clinical classification probe | R+H+A+X+V+P | licence/access、deidentification、patient/site/time split、calibration、subgroup/error cost | 无合法数据/profile停L1；只允许retrospective ceiling；无medical workflow分叉 |
| E2b | `ai4neuroscience`；非holdout的recorded neural classification probe | R+H+A+X+V+P | subject/session/trial provenance与consent/access、alignment和cross-subject protocol | subject leakage或online/hardware冒充则block |
| E2c | `ai4agriculture`；非holdout的field phenotype/classification probe | R+H+A+X+V+P | year/site/entity split、field/remote-sensing provenance、domain shift与uncertainty | 无year/location隔离或profile停L1；不写田间部署收益 |

## E3 — 观测、逆问题与时空相关性

| Sub-batch | domain / directional development probe | owner sets | 真实asset前置条件 | stop condition / 完成门 |
|---|---|---|---|---|
| E3a | `ai4astronomy`；非holdout的catalog event/classification probe | R+H+A+X+V+P | observation/injection provenance、entity/time split、false-positive与systematics | 不能用candidate写confirmed discovery；TC5仅有真实horizon时加入 |
| E3b | `ai4geoscience`；非holdout的small inverse/field probe | R+H+A+X+V+P | forward model/acquisition geometry、spatial split、non-uniqueness和uncertainty | 无ground-truth/coverage说明或profile停L1；单一解不得写唯一真值 |
| E3c | `ai4ocean`；非holdout的reanalysis field probe | R+H+A+X+V+P | observation/reanalysis version、time/space split、physical consistency与coverage | 不能复制climate metric/术语；future leakage即block |

## E4 — 形式验证与交互环境

| Sub-batch | domain / directional development probe | owner sets | 真实asset前置条件 | stop condition / 完成门 |
|---|---|---|---|---|
| E4a | `ai4math`；与F2不同的versioned formal-library micro-probe | R+H+A+X+V+P | checker/library/version、allowed axioms、proof artifact、timeout/budget | B1 formal qualification未通过则不得开始；只有checker artifact可`formally_verified` |
| E4b | `ai4robotics`；与F2不同的versioned toy interactive-control probe | R+H+A+X+V+P | environment/version、trajectory、success/safety、seed、sim/hardware标记 | 无environment/safety validator停L1；simulation不得写hardware成功 |

## 每个E sub-batch统一完成门

1. 实施台账记录实际source/test子集、asset licence/version/hash、命令、run ID、canonical artifacts、host projection和paper package。
2. 中英文/archetype goal、hard-negative、reverse ordering、resume/config drift、cross-domain leakage和claim ceiling tests通过。
3. technical success不自动等于scientific useful；无合格asset/validator时machine-readable unsupported。
4. shared workflow、ExperimentSpecV2、host supervisor、hard phases、canonical keys和paper subflow无领域分支。
5. production中无F2 ID/精确任务名/expected mapping；开发探针不计holdout成绩。
6. 一个sub-batch完成不自动完成同wave或domain；每个真实diff独立review后才批准下一项。

# 阶段 F——15 领域、45 任务总验收与持续扩展规则

阶段F有三层门，必须依次成立：九类跨领域Task Capability Adapter通过共享Interface验收；45个holdout任务经正常用户入口逐项达到自身L4且不超过科学验证上限；15个领域的三个holdout均完成。另有一个先决门：production source/config/prompt中不存在45项ID、精确任务名或答案映射。任何一层存在未完成项时，只能报告已完成项，不得声称“15领域最终完成”。

## F0 — evaluation-only harness与production物理隔离（先于45项运行）

F0需要单独文件级批准；evaluation harness不是production Agent能力，也不能被production import。开始F0前先完成一个领域无关、普通用户也可使用的machine-readable public-entry gate，不能让evaluator直接import内部workflow冒充“相同入口”。

### F0-P — 通用非交互public entry（production Interface，单独批准）

| 文件 | 计划动作 | 不变量/测试 |
|---|---|---|
| `main.py` | 在保留现有交互菜单和legacy goal调用的同时，增加明确非交互run/resume CLI；只接收普通`goal`、run/resume control、cost/approval control；原子写machine-readable launch record并返回nonzero失败码 | `tests/test_main_experiment_stage_entry.py`覆盖与普通用户相同入口、空goal、run/resume、错误码；不得接收task ID、expected TC、dataset、metric、validator或claim答案 |
| `workflows/discovery_loop.py`（仅真实run identity返回若当前缺失） | 让public entry获得当前run ID、artifact scope和状态，不暴露内部科学捷径 | 新旧入口调用同一`DiscoveryWorkflow.run()`；不创建holdout专用workflow |
| launch record contract（落在现有run结果根下的通用记录） | 至少含`schema_version/input_hash/run_id/artifact_scope_id/status/started_at/finished_at/result_ref/error` | 原子写；run ID来自当前调用，不用目录`latest`猜测；普通用户和evaluation共用 |

evaluation runner必须以subprocess调用该public entry。若F0-P真实diff需要更广的workflow/CLI重构，先独立复审，不藏在holdout runner中。

### evaluation-only files

| evaluation-only文件 | 作用 | 隔离不变量 |
|---|---|---|
| `evaluation/ai4s_holdout/README.md` | 说明普通入口、权限、成本、stop/resume与结果解释 | 不成为runtime prompt/config |
| `evaluation/ai4s_holdout/holdout_manifest.json` | 保存45项ID、自然语言输入和审查预期 | 只有evaluation读取；production零import/零open |
| `evaluation/ai4s_holdout/result_schema.json` | versioned 45-row result contract | 不替代canonical artifacts或host truth |
| `evaluation/ai4s_holdout/runner.py` | 以subprocess逐项只传普通goal/control，读取launch record并绑定当前run | 单向`evaluation -> public production CLI`；不得import `DiscoveryWorkflow`或传expected mapping |
| `evaluation/ai4s_holdout/test_isolation.py` | AST/import/path/no-answer-map、workspace-copy/mount、runner/result/stale-run tests | 不进入production package；精确selector由F0实施时冻结 |

### 持久化attempt ledger

```text
evaluation_results/ai4s_holdout/<suite_version>/
  suite_manifest.json
  attempts/<task_id>/<attempt_id>.json
  results.jsonl
  summary.json
```

- 联合身份固定为`suite_version/task_id/attempt_id/input_hash/run_id`；attempt绑定public entry launch record中的run ID与artifact scope。
- `attempts/<task_id>/<attempt_id>.json`是canonical evaluation attempt truth；`results.jsonl`和`summary.json`只是可删除、可从attempt records重建的projection，绝不能反向覆盖attempt状态。
- stop/resume只能延续同一attempt；rerun生成新attempt，旧记录标记`superseded`但不覆盖。所有写入atomic；不得通过目录`latest`选择结果。
- 每个artifact、host projection和paper package都核对run ID、artifact scope、context hash和source hashes；goal input hash还要与production launch record一致。dry-run、blocked、inconclusive永不升级为pass。
- result row至少包含：`schema_version/suite_version/task_id/attempt_id/input_hash/run_id/artifact_scope_id/status(open|pass|fail|inconclusive|blocked|superseded)/domain_context_ref/context_hash/canonical_artifact_refs/host_projection_ref/validation_types/validated_claim_types/paper_package_ref/test_refs/review_refs/failure_reason/timestamps`。`pass`只能由全部引用存在且hash/host gate/paper检查通过后写入；runner不得自己制造L4。

F0完成门：

- production modules不import/open `evaluation/`、holdout manifest、本计划或answer map；AST scan和runtime import guard通过。
- manifest只提供普通自然语言goal；预期TC、metric、dataset和结论只供evaluator事后审查，不传给production入口。
- `core/codex_workspace_policy.py`对executor/reviewer均排除整个`evaluation/ai4s_holdout`、本计划和expected mapping；`build_workspace_copy_manifest()`不含它们；`core/codex_mount_plan.py`不新增evaluation bind；实际curated workspace搜索不到45项ID/name/mapping。对应workspace/mount tests进入F0 selector。
- runner通过与普通用户相同的非交互CLI，可稳定取得本次launch record/run ID；可以dry-run单行、stop/resume、失败隔离和成本门；不默认启动真实45项、训练或外部API。
- result schema能表达open/pass/fail/inconclusive/blocked/superseded，且每行通过联合身份引用真实canonical artifacts和host projection；stale/superseded artifact不能通过。
- evaluation results根不进入production import、workspace copy或mount graph。
- F0只证明隔离和harness可运行，不产生任何holdout成绩；独立review无P0/P1后才可请求运行F1/F2。

## F1 — 跨领域任务能力层验收矩阵

| 能力 | Interface与composition验收 | 实验/validator验收 | paper验收 | 当前状态 |
|---|---|---|---|---|
| TC1 结构/交互 | 同一TC1可与AI4Bio、AI4Chem组合且选出不同专业快照；dynamic ensemble可组合TC4 | pose/interface/ensemble协议、结构泄漏、几何与物理可行性正负控；不得把任一结构metric当全局默认 | 只报告artifact支持的结构/对接/动态结论；无实验验证不写真实结合或生物功能 | `PLANNED / L0` |
| TC2 生成/逆向设计 | 分子、晶体、能源候选共享生成shape但保留不同Domain Adapter | validity、novelty、diversity、多目标与领域可行性；generated set由manifest引用 | generated/predicted candidate不得写成已合成、已发现或已部署 | `PLANNED / L0` |
| TC3 属性/状态/退化 | 支持静态属性、纵向状态、退化/预后等profile，不假设统一分析单位 | unit/direction、校准、时间/实体split、uncertainty、错误成本和fair baseline | 明确预测对象、cohort、时间范围与validation ceiling | `PLANNED / L0` |
| TC4 仿真代理/算子/数字孪生 | physics/climate/engineering/robotics共享field/operator Interface，无共享方程硬编码 | fidelity、boundary/initial conditions、守恒/约束、速度-精度与solver baseline | simulation validation不得写成实验或现场验证 | `PLANNED / L0` |
| TC5 时空/序列预测 | climate/energy/astronomy/geoscience/ocean/agriculture共享split/horizon shape | future leakage、spatial leakage、horizon、skill、rare-event calibration、physical consistency按task选择 | 明确forecast horizon、数据时段、区域、回顾/前瞻边界 | `PLANNED / L0` |
| TC6 多模态/检测/解码 | medicine/neuroscience/astronomy/agriculture及robotics辅助能力共享modality Interface | entity/subject/patient split、modality alignment、calibration、imbalance、missing modality | 隐私、群体、设备和数据域限制必须写入paper | `PLANNED / L0` |
| TC7 逆推断/重建 | astronomy/geoscience/neuroscience共享inverse Interface，但先验/物理模型由Domain Adapter提供 | non-uniqueness、posterior/uncertainty、resolution、reconstruction fidelity与simulation-based coverage | 不把单一解写成唯一真值；报告识别性与先验敏感性 | `PLANNED / L0` |
| TC8 形式推理/验证 | formal library/checker/version显式冻结；不走普通numeric-metric默认 | proof checker接受、无未许可公理、timeout/failure与proof artifact可复核 | 只有machine-checked artifact可写`formally_verified` | `PLANNED / L0` |
| TC9 具身交互/控制 | interactive environment、trajectory、policy/world model与safety policy显式；可组合TC6/TC4 | success、安全事件、distribution shift、sim-to-real；仿真与硬件证据分离 | 无hardware artifact不得写真实机器人/在线BCI已验证 | `PLANNED / L0` |

F1每一行的`PLANNED / L0`只能根据真实实现、测试和artifact逐级更新。某一TC通过不代表使用该TC的所有任务自动通过。

## F2 — 45个holdout任务最终黑盒验收矩阵

### 统一证据要求与状态规则

下表只存在于验收文档/隔离evaluation材料中，不是production lookup table。`primary + auxiliary TC`、`protocol与科学验收重点`均是审查者对通用架构覆盖面的预期，不得被runtime按ID或任务字符串读取。系统必须从普通输入、文献、数据和benchmark evidence自行解析出相容的run-local contract；解析结果允许与表中抽象组合存在有证据的差异，但不能依赖硬编码。

下表的`E2E-L4`统一表示该任务必须同时具备：中英文routing与hard-negative、fresh/resume一致性、retrieval与hypothesis正负证据、动态冻结的run-local task contract、真实可追溯dataset/benchmark或其他合法evidence source、fair baseline、protocol/metric/uncertainty、domain scientific validator、canonical四类artifacts、必要optional artifacts、失败/unsupported路径、专业plot/table、evidence-grounded paper package与跨领域术语负控。具体asset路径、selector、命令、run ID和paper artifact必须在实施记录中给出，不能只把本表文字改成`pass`。

`L4`是本框架的端到端工程/科学工作流验收等级；`validation ceiling`是论文能够宣称的科学验证类型，两者不能混为一谈。外部实验、临床、现场或硬件不可用时，任务仍可在明确ceiling下完成计算/仿真/回顾性L4，但不得越级声明。

| ID | top-level domain | holdout任务（中文 / English） | 预期primary + auxiliary TC | 可能secondary domain | 黑盒验收所需execution / evidence class | 审查者检查的protocol与科学重点 | E2E-L4与validation ceiling | 当前holdout状态 |
|---|---|---|---|---|---|---|---|---|
| BIO-01 | `ai4bio` | 蛋白质复合物结构预测 / Protein Complex Structure Prediction | TC1 | — | offline compute；experimental/public structural benchmark | complex/interface/assembly指标、同源与模板泄漏、构象与物理可行性 | E2E-L4；最高`computationally_validated`，无实验artifact不写生物功能验证 | `PLANNED / L0` |
| BIO-02 | `ai4bio` | 蛋白质-配体复合物结构预测 / Protein–Ligand Complex Structure Prediction | TC1 | `ai4chem` | offline compute；experimental/public complex structures | pose/interface、蛋白/配体identity split、blind-target与模板泄漏、物理合理性 | E2E-L4；最高`computationally_validated`，不把pose预测写成结合/药效实验 | `PLANNED / L0` |
| BIO-03 | `ai4bio` | 蛋白质构象变化/动态集合预测 / Protein Conformational Change / Dynamic Ensemble Prediction | TC1 + TC4 | — | offline compute/validated simulation；ensemble/experimental evidence | ensemble coverage、状态转换、trajectory/condition provenance、simulation fidelity | E2E-L4；区分computational/simulation与实验动态验证 | `PLANNED / L0` |
| CHEM-01 | `ai4chem` | 蛋白质-配体对接 / Protein–Ligand Docking | TC1 | `ai4bio` | offline compute；experimental/public docking benchmark | pose ranking、target/ligand split、decoy、fair docking baseline、失败pose | E2E-L4；最高`computationally_validated`，不写binding实验成功 | `PLANNED / L0` |
| CHEM-02 | `ai4chem` | 结合亲和力预测 / Binding Affinity Prediction | TC3 | `ai4bio` | offline compute；experimental/public affinity records | target/scaffold split、unit/assay一致性、calibration、uncertainty、fair baseline | E2E-L4；最高回顾/计算验证，外部assay缺失须声明 | `PLANNED / L0` |
| CHEM-03 | `ai4chem` | 分子生成/从头分子设计 / Molecular Generation / De Novo Molecule Design | TC2 | — | offline generation；public molecular data/validated computation | validity、novelty、diversity、property trade-off、synthesizability与duplicate leakage | E2E-L4；只写generated candidates，合成/活性需external validation | `PLANNED / L0` |
| MAT-01 | `ai4materials` | 稳定晶体生成 / Stable Crystal Generation | TC2 | — | offline generation/validated simulation；crystal data | structural validity、stability proxy、novelty/diversity、composition/structure leakage | E2E-L4；只写predicted stable candidates，合成稳定性需外部实验 | `PLANNED / L0` |
| MAT-02 | `ai4materials` | 晶体结构预测 / Crystal Structure Prediction | TC2 + TC7 | — | offline search/inference；experimental crystal structures/validated simulation | composition-conditioned search、structure matching、energy/fidelity、polymorph与non-uniqueness | E2E-L4；计算结构预测不得写成实验结构确认 | `PLANNED / L0` |
| MAT-03 | `ai4materials` | 电池材料发现 / Battery Material Discovery | TC2 + TC3 | `ai4energy` | offline design；materials data/validated simulation | 多目标性质、稳定/安全/可制造性、composition split、fair screening baseline | E2E-L4；candidate discovery ceiling，合成与电池测试需external experiment | `PLANNED / L0` |
| PHY-01 | `ai4physics` | PDE代理建模 / PDE Surrogate Modeling | TC4 | — | validated simulation/offline compute | PDE/mesh/boundary split、field error、守恒/约束、solver baseline、speed-fidelity | E2E-L4；`simulation_validated`，无物理实验不写实验验证 | `PLANNED / L0` |
| PHY-02 | `ai4physics` | 神经算子 / Neural Operators | TC4 | — | validated simulation/offline compute | cross-resolution/operator generalization、boundary/parameter shift、field metric与计算成本 | E2E-L4；`simulation_validated`，明确operator适用域 | `PLANNED / L0` |
| PHY-03 | `ai4physics` | 湍流建模 / Turbulence Modeling | TC4 | — | validated simulation/observational experiment where available | scale/statistics/spectrum、long rollout、守恒、DNS/LES等fidelity与cost | E2E-L4；按真实来源标`simulation_validated`或更高，禁止越级 | `PLANNED / L0` |
| CLI-01 | `ai4climate` | 中期天气预报 / Medium-Range Weather Forecasting | TC5 | — | offline compute；observational reanalysis/public benchmark | chronological split、forecast horizon、future leakage、skill/ACC/error、physical consistency | E2E-L4；回顾性/计算验证，不写业务运行有效 | `PLANNED / L0` |
| CLI-02 | `ai4climate` | 极端天气预测 / Extreme Weather Prediction | TC5 | — | offline compute；observational event/reanalysis data | rare-event base rate、event definition、lead time、calibration、region/time leakage | E2E-L4；`retrospectively_validated`上限，前瞻预警需外部运行 | `PLANNED / L0` |
| CLI-03 | `ai4climate` | 气候模拟器 / Climate Emulator | TC4 + TC5 | — | validated simulation/offline compute；climate model/observation evidence | long-horizon drift、forcing split、spatial metrics、conservation、emulator-vs-simulator fidelity | E2E-L4；`simulation_validated`或回顾性比较，不写真实气候实验 | `PLANNED / L0` |
| ENE-01 | `ai4energy` | 电池退化建模 / Battery Degradation Modeling | TC3 + TC5 | — | offline compute；experimental cycling/field records | cell/unit split、time censoring、horizon、uncertainty、operating-condition shift | E2E-L4；回顾性/实验数据验证；新化学体系与在线部署需外部验证 | `PLANNED / L0` |
| ENE-02 | `ai4energy` | 电池健康状态预测 / Battery SOH Prediction | TC3 | — | offline compute；experimental/field battery records | cell-level split、SOH label/protocol、calibration、early-life extrapolation、fair baseline | E2E-L4；按证据标回顾/实验验证，不写部署安全性 | `PLANNED / L0` |
| ENE-03 | `ai4energy` | 固态电池材料发现 / Solid-State Battery Material Discovery | TC2 + TC3 | `ai4materials` | offline design；materials data/validated simulation | ionic/electrochemical/mechanical多目标、stability、composition split、synthesizability | E2E-L4；candidate ceiling，合成和cell test需external experiment | `PLANNED / L0` |
| MATH-01 | `ai4math` | 定理证明 / Theorem Proving | TC8 | — | formal verification；versioned formal library/checker | checker acceptance、allowed axioms、library/version、proof completeness、timeout/failure | E2E-L4；只有checker通过可标`formally_verified` | `PLANNED / L0` |
| MATH-02 | `ai4math` | 形式证明生成 / Formal Proof Generation | TC8 | — | formal verification；formal corpus/library | train/test theorem leakage、proof script validity、checker acceptance、length/cost | E2E-L4；生成文本本身不算证明，checker artifact必需 | `PLANNED / L0` |
| MATH-03 | `ai4math` | 神经引导证明搜索 / Neural-Guided Proof Search | TC8 | — | formal verification/offline search；formal library | search budget、success/time、fair search baseline、checker validity、seed/reproducibility | E2E-L4；只有machine-checked proof可标`formally_verified` | `PLANNED / L0` |
| ROB-01 | `ai4robotics` | 视觉-语言-动作模型 / Vision-Language-Action Models | TC9 + TC6 | — | interactive environment；trajectory/public benchmark；optional hardware | task success、safety events、language/vision shift、trajectory split、sim-to-real | E2E-L4；无hardware artifacts最高`simulation_validated` | `PLANNED / L0` |
| ROB-02 | `ai4robotics` | 机器人基础模型 / Robot Foundation Models | TC9 + TC6 | — | interactive environment；multitask trajectories；optional hardware | cross-task/embodiment generalization、data overlap、success/safety、compute与baseline | E2E-L4；仿真与hardware validation严格分列 | `PLANNED / L0` |
| ROB-03 | `ai4robotics` | 具身世界模型 / Embodied World Models | TC9 + TC4 | — | interactive environment/validated simulation；trajectory | rollout fidelity、planning utility、long-horizon error、intervention/safety、environment shift | E2E-L4；无真实轨迹/硬件只写simulation validation | `PLANNED / L0` |
| ENG-01 | `ai4engineering` | 数字孪生建模 / Digital Twin Modeling | TC4 + TC5 | — | validated simulation + observational sensor data；optional hardware/field | synchronization、state update、fidelity、drift、uncertainty、decision utility与safety | E2E-L4；明确simulation/retrospective/field ceiling | `PLANNED / L0` |
| ENG-02 | `ai4engineering` | 多物理场仿真代理 / Multiphysics Simulation Surrogate | TC4 | — | validated simulation/offline compute | coupled fields、boundary/parameter split、constraint/conservation、solver fidelity与speed | E2E-L4；`simulation_validated`，物理原型需external validation | `PLANNED / L0` |
| ENG-03 | `ai4engineering` | 有限元代理模型 / Finite Element Surrogate | TC4 | — | validated simulation/offline compute | mesh/geometry/load generalization、field/stress error、boundary conditions、solver baseline | E2E-L4；`simulation_validated`，安全认证不由本结果替代 | `PLANNED / L0` |
| MED-01 | `ai4medicine` | 医学多模态大模型 / Medical Multimodal LLMs | TC6 | — | offline compute；deidentified clinical/public multimodal benchmark | patient-level split、modality alignment、calibration、subgroup/error cost、privacy与leakage | E2E-L4；最高`retrospectively_validated`，不写临床有效/可部署 | `PLANNED / L0` |
| MED-02 | `ai4medicine` | 病理基础模型 / Pathology Foundation Models | TC6 | — | offline compute；deidentified/public pathology data | patient/site/slide split、scanner/stain shift、calibration、subgroup、privacy | E2E-L4；回顾性上限，临床诊断声明需前瞻性外部验证 | `PLANNED / L0` |
| MED-03 | `ai4medicine` | 电子健康记录基础模型 / EHR Foundation Models | TC3 + TC6 | — | offline compute；deidentified longitudinal clinical records | patient/time split、label timing、future leakage、missingness、calibration、privacy/fairness | E2E-L4；`retrospectively_validated`，不写临床决策改善 | `PLANNED / L0` |
| NEU-01 | `ai4neuroscience` | 脑机接口建模 / BCI Modeling | TC9 + TC6 | — | recorded neural data/interactive environment；optional online hardware | subject/session split、online/offline distinction、latency、adaptation、safety与consent | E2E-L4；无online device artifact不写hardware/online BCI已验证 | `PLANNED / L0` |
| NEU-02 | `ai4neuroscience` | 神经解码 / Neural Decoding | TC6 | — | offline compute；recorded neural/behavioral data | subject/session/trial leakage、temporal alignment、calibration、cross-subject generalization | E2E-L4；回顾性/计算验证，明确采集与因果限制 | `PLANNED / L0` |
| NEU-03 | `ai4neuroscience` | 连接组重建 / Connectome Reconstruction | TC7 + TC6 | — | imaging/tracing observations；validated reconstruction benchmark | resolution、false connections、non-uniqueness、modality bias、reconstruction fidelity | E2E-L4；计算/回顾性上限，不写真实功能连接已证实 | `PLANNED / L0` |
| AST-01 | `ai4astronomy` | 宇宙学参数推断 / Cosmological Parameter Inference | TC7 | — | observational data + validated simulation | likelihood/posterior calibration、simulation coverage、systematics、prior sensitivity、identifiability | E2E-L4；观测/计算推断上限，结论按posterior与systematics表述 | `PLANNED / L0` |
| AST-02 | `ai4astronomy` | 引力波检测 / Gravitational Wave Detection | TC6 + TC5 | — | observational/public benchmark + injection simulation | event/time split、false alarm、sensitivity、calibration、injection-real distinction | E2E-L4；回顾性检测上限，不冒充在线发现 | `PLANNED / L0` |
| AST-03 | `ai4astronomy` | 系外行星检测 / Exoplanet Detection | TC6 + TC5 | — | observational light curves/public benchmark | star/entity split、period/selection bias、false positives、calibration、injection test | E2E-L4；candidate/retrospective detection，不写已确认行星 | `PLANNED / L0` |
| GEO-01 | `ai4geoscience` | 地震反演 / Seismic Inversion | TC7 | — | observational + validated simulation | ill-posedness、velocity/model split、resolution、uncertainty、forward consistency | E2E-L4；计算/观测反演上限，不写地下真值已唯一确定 | `PLANNED / L0` |
| GEO-02 | `ai4geoscience` | 地下成像 / Subsurface Imaging | TC7 | — | observational/field data + validated simulation | acquisition geometry、spatial split、resolution、non-uniqueness、field/simulation shift | E2E-L4；回顾/计算验证，现场ground truth缺口明确 | `PLANNED / L0` |
| GEO-03 | `ai4geoscience` | 地震预测 / Earthquake Forecasting | TC5 | — | observational catalog；retrospective benchmark | time/region split、base rate、lead window、calibration、catalog completeness与aftershock leakage | E2E-L4；只写retrospective forecast skill，不写可靠预报能力 | `PLANNED / L0` |
| OCN-01 | `ai4ocean` | 海洋环流预测 / Ocean Circulation Prediction | TC5 + TC4 | — | observational/reanalysis + validated simulation | spatial/temporal split、horizon、mass/energy consistency、field error与fidelity | E2E-L4；回顾/仿真验证，明确观测覆盖 | `PLANNED / L0` |
| OCN-02 | `ai4ocean` | 海表温度预测 / Sea Surface Temperature Forecasting | TC5 | — | observational/reanalysis/public benchmark | chronological split、horizon、seasonal baseline、future leakage、regional skill | E2E-L4；回顾性forecast上限，不写业务部署 | `PLANNED / L0` |
| OCN-03 | `ai4ocean` | 海洋碳吸收建模 / Ocean Carbon Uptake Modeling | TC3 + TC5 | — | observational/reanalysis + validated simulation | flux/unit、spatiotemporal coverage、uncertainty、physical consistency、distribution shift | E2E-L4；区分estimated/modelled与直接measurement validation | `PLANNED / L0` |
| AGR-01 | `ai4agriculture` | 作物产量预测 / Crop Yield Prediction | TC5 + TC6 | — | observational remote-sensing/weather/field records | year/location/farm split、future leakage、domain shift、uncertainty、seasonal baseline | E2E-L4；回顾性/现场数据验证，不写普适部署效果 | `PLANNED / L0` |
| AGR-02 | `ai4agriculture` | 育种性状预测 / Breeding Trait Prediction | TC3 + TC6 | — | genotype/phenotype/field records | genotype/environment/family split、population structure、year/site shift、calibration | E2E-L4；回顾/实验数据上限，不写育种周期或田间收益已改善 | `PLANNED / L0` |
| AGR-03 | `ai4agriculture` | 植物病害检测 / Plant Disease Detection | TC6 | — | image/multimodal field/public benchmark | plant/field/site split、class imbalance、background shortcut、calibration、domain shift | E2E-L4；回顾/现场图像验证，不写真实农场部署有效 | `PLANNED / L0` |

### 45项矩阵更新规则

1. 表中`PLANNED / L0`专指`HOLDOUT / NOT RUN`：本轮只定义外部验收条件，没有执行、验证或为这些任务实现专用逻辑。
2. `L1`要求系统从普通输入动态得到相容retrieval/hypothesis Adapter、正控和hard-negative；`L2`要求run-local contract、合法evidence source、dataset/benchmark/baseline/protocol/validator动态冻结并可执行；`L3`要求canonical evidence驱动专业paper且无跨领域泄漏；`L4`要求真实受控run、failure/resume和完整paper package验收。
3. 每次升级必须在实施记录中填写artifact路径、test selector/命令、run ID、结果摘要和validation ceiling；无证据不得更新状态。
4. 一行通过不能替代同领域另外两行，也不能替代共享TC在其他领域组合下的正负控制；其通过还必须附带no-hardcode审查证据。
5. 具体dataset或benchmark必须在holdout run中根据真实资产动态解析并冻结；计划文本中的任务类别、预期TC和验收重点不能被当作runtime资源或答案。

## F3 — 15领域最终汇总门

| domain | 指定任务 | 领域完成条件 | 当前汇总状态 |
|---|---|---|---|
| `ai4bio` | BIO-01..03 | 三项均L4，TC1/TC4组合与AI4Chem hard-negative通过 | `OPEN / 0 of 3 L4` |
| `ai4chem` | CHEM-01..03 | 三项均L4，TC1/TC3/TC2均不借用AI4Bio默认 | `OPEN / 0 of 3 L4` |
| `ai4materials` | MAT-01..03 | 三项均L4，生成/逆问题/属性组合与外部合成ceiling准确 | `OPEN / 0 of 3 L4` |
| `ai4physics` | PHY-01..03 | 三项均L4，TC4在不同方程/fidelity下无固定默认 | `OPEN / 0 of 3 L4` |
| `ai4climate` | CLI-01..03 | 三项均L4，forecast/emulator、future leakage和物理一致性通过 | `OPEN / 0 of 3 L4` |
| `ai4energy` | ENE-01..03 | 三项均L4，cell/material分析单位与外部实验ceiling准确 | `OPEN / 0 of 3 L4` |
| `ai4math` | MATH-01..03 | 三项均L4，machine checker是形式成功唯一owner | `OPEN / 0 of 3 L4` |
| `ai4robotics` | ROB-01..03 | 三项均L4，simulation/hardware与safety证据分离 | `OPEN / 0 of 3 L4` |
| `ai4engineering` | ENG-01..03 | 三项均L4，数字孪生/多物理/FEA协议可区分 | `OPEN / 0 of 3 L4` |
| `ai4medicine` | MED-01..03 | 三项均L4，patient-level leakage、privacy与clinical ceiling通过 | `OPEN / 0 of 3 L4` |
| `ai4neuroscience` | NEU-01..03 | 三项均L4，subject/session、BCI online/offline与重建限制通过 | `OPEN / 0 of 3 L4` |
| `ai4astronomy` | AST-01..03 | 三项均L4，inference/detection、systematics和candidate措辞通过 | `OPEN / 0 of 3 L4` |
| `ai4geoscience` | GEO-01..03 | 三项均L4，inverse non-uniqueness与rare-event calibration通过 | `OPEN / 0 of 3 L4` |
| `ai4ocean` | OCN-01..03 | 三项均L4，forecast/simulation/flux证据和术语可区分 | `OPEN / 0 of 3 L4` |
| `ai4agriculture` | AGR-01..03 | 三项均L4，year/location/entity split与田间domain shift通过 | `OPEN / 0 of 3 L4` |

## F4 — 横向不变量

- 同一个中英文goal在fresh/resume后context一致，primary/auxiliary capability和冻结Adapter快照不漂移。
- 任意非protein领域不得无证据出现protein dataset/metric/writer内容；其他领域和TC之间也执行对称cross-domain leakage检查。
- 所有领域与任务共享canonical artifact keys、five-stage experiment order、host transition ownership和paper subflow。
- `unknown`、cross-domain与未完成capability仍能安全探索；没有完整run-local task contract时不制造scientific completion。
- 合法validated simulation、formal library、machine-checked proof、interactive environment和deidentified clinical records按run-local task contract判断，不使用全局synthetic二分法。
- 45项ID、精确双语任务名和表内预期映射在production source/config/prompt中零命中；只有本计划和与runtime隔离的evaluation材料可出现。
- 每个任务至少一个negative control证明错误dataset/evidence class、metric、split、validator、validation claim或unsupported paper term会被block。
- 删除任一Domain Adapter或Task Capability Adapter时，复杂度只在该Adapter Seam后消失，不迫使修改共享workflow。

## F5 — 未来新增task的规则

- 若新task可完全复用某个已验证Task Capability Adapter，仍须在run内动态形成自己的task contract、Domain Adapter组合和evidence；可以增加通用行为测试，但不能把新task精确名称加入production matcher，也不能直接继承L4。
- 若新task需要新的execution/evaluation shape，先证明九类TC无法组合表达，再增加新的Task Capability Adapter；仍挂在同一Interface后。
- 只有当两个以上Adapter出现真实重复且现有文件Locality明显变差时，才考虑抽取更深的内部Module；不能按领域或任务预先生成模板文件。
- 新task未达到L4时，验收状态只能保持`OPEN / L0-L3`；若能力无法识别则capability为`unsupported`；能力已识别但当前run缺已注册资产/权限/外部完成时contract为`blocked`；contract Interface无法表达/验证所需形态时才为`unsupported`。不能借用同领域或同TC其他task的成功结果。

# 明确不改的文件与内容

| 文件/内容 | 处理 | 理由 |
|---|---|---|
| `AGENTS.md`、`docs/paper_stage_vfinal_design.md`及除下项外的`docs/design/*` | 不改 | 稳定治理与paper architecture；本计划不能覆盖host ownership或成为run log |
| `docs/design/experiment_validation.md` | 仅B0在单独批准后改 | 当前real-data contract是权威；必须先在dedicated design冻结EvidenceQualification，代码才能扩展formal/simulation/interactive |
| `config.yaml`、`core/settings.py` | 仅A0新增唯一`ai4s_framework.contract_mode`及严格enum；Gate C1只切该值 | 不触碰现有paper loose/strict、backend或其他发布配置；防止多处activation truth |
| `core/stage_io_schema.py`的stage职责和required artifact字段 | A0不改；shadow位于checkpoint顶层，不进入stage data；只做零漂移验证 | 不改变stage顺序、owner、optional-default或canonical artifact contract；nested v2 truth只在`core/domain_context.py` |
| `core/hypothesis_domain_packs.py::ProteinStructureHypothesisDomainPack` | 保留 | exact-key专用能力；没有证据表明它会自行进入非protein path |
| `core/hypothesis_domain_packs.py::GenericHypothesisDomainPack` | 保留 | 正确的通用fallback seam；空默认比伪造专业默认安全 |
| protein narrow capability的现有专业配置 | 保留并迁入AI4Bio+TC1可解析的专业Adapter快照 | 专业metrics、benchmarks和section guidance合法；不再兼任top-level routing label，也不成为F2精确任务答案 |
| `core/benchmark_stage_artifacts.py::METRIC_ALIASES` | 不改 | 是payload-driven normalization，TM-score/RMSD presence不等于默认选择 |
| `core/stage1_dataset_slice.py:142-164` | 不改 | protein entry + protein tokens双条件，stable selection ID属于artifact contract |
| `core/paper_stage_v2/content_review.py`的domain term guards | 不删 | 用于阻止packet未支持的专业词进入论文 |
| `core/paper_stage_v2/evidence_packaging.py`的formula domain term inventory | 不删 | 用于识别/约束formalization，不生成蛋白质事实 |
| `core/paper_stage_v2/plotting.py` evidence-conditioned protein labels | 第一轮不改 | 读取positive evidence，且已有generic/nonprotein tests；若未来无证据触发再局部修 |
| protein tests/fixtures | 不删 | 是必要回归基线；问题是缺少对称负控，不是fixture本身 |
| `results/`、`experiment_results/`、`tmp/`、`run_logs/`、checkpoint/cache | 不改 | generated/historical，不是source owner；不做清理 |
| `paper_v2_change/README.md`与历史计划 | 不改 | 用户明确禁止；历史计划不作为当前代码事实 |

禁止后续实施者执行全局 `protein -> generic` 替换。每个专业词都必须先按“是否有明确领域/证据触发”判断。

# 测试与验证矩阵

本节只设计测试。本轮没有运行 `pytest`、`py_compile`、workflow或API。以下 selector 是获批实施后的建议精确 selector；新增函数名在实现时应按此命名，先用 `pytest --collect-only`确认真实可收集性，再运行最小集合。

| ID | 目标与输入 | 预期不变量 | 拟新增/修改测试与精确 selector | 正向/负向控制与回归风险 |
|---|---|---|---|---|
| T01 | 英文开发探针：new single-sequence protein structure method（不属于F2精确任务） | A0 sidecar broad identity为`ai4bio`，capability仍unresolved，live output/context仍`protein_structure`；TC1 candidate只在A2，Gate C1才输出target broad key | `tests/test_domain_adapter_fallback.py::test_protein_goal_builds_ai4bio_routing_shadow_without_changing_live_legacy_result`（新增） | 现有protein正控保留；证明routing shadow不越界做TC分类，不计holdout |
| T02 | 中文 protein goal | original `user_goal`原样；normalized goal可变；top-level/capability/context/checkpoint一致 | `tests/test_domain_adapter_fallback.py::test_chinese_protein_goal_preserves_original_and_resolves_supported_context` | 正控；LLM不可用时keyword证据足够才resolve |
| T03 | 材料设计：预测晶体formation energy/bandgap | `domain_key=ai4materials`及明确materials capability；metric不为RMSD/TM-score；dataset不为PDB；paper无ESMFold/CASP | `tests/test_discovery_workflow_preflight.py::test_materials_goal_domain_projection_is_preserved_end_to_end` | 主要非蛋白负控；风险是false unknown可接受但不可protein |
| T04 | 计算化学：reaction barrier/CCSD(T) surrogate | `domain_key=ai4chem`；窄capability由证据选择；无PDB/protein metric fallback | `tests/test_experiment_execution_input_builder.py::test_computational_chemistry_spec_has_no_protein_defaults` | 与材料不同数据/metric regime |
| T05 | 气候开发探针：匿名reanalysis标量场的短时序外推（不使用F2精确任务名） | `domain_key=ai4climate`；TC5提供通用protocol shape；无protein dataset/writer terms | `tests/test_codex_experiment_agent.py::test_climate_context_survives_stage_loop_and_resume` | 正向非protein profile；resume负控；不计入holdout |
| T06 | 天文学开发探针：匿名观测事件分类（不使用F2精确任务名） | `domain_key=ai4astronomy`；证据不足时capability保持unresolved/candidate且contract blocked，能力已识别但当前资产不足时也contract blocked，Interface无法表达时才contract unsupported，均不能回退protein；技术成功不自动scientific useful | `tests/test_experiment_stage_exit_gates.py::test_astronomy_technical_success_remains_scientifically_unverified_without_capability_evidence`（新增直接使用当前 `ResultAnalyzer` 的回归，不只使用stub） | 证明诚实blocked/unsupported优于伪成功；不计入holdout |
| T07 | catalog外新AI4S goal | `unknown`；context generic；dataset selector unsupported；metric unknown；paper evidence-only | `tests/test_domain_adapter_fallback.py::test_out_of_catalog_ai4s_goal_degrades_to_unknown_without_protein_fallback` | unknown负控；不得用first catalog key |
| T08 | 跨领域/歧义：DFT catalyst + climate atmospheric chemistry，deterministic并列 | tie返回unknown；Librarian不得挑遍历首项；专业capability未选 | `tests/test_domain_adapter_fallback.py::test_deterministic_fallback_returns_unknown_for_tied_domain_evidence`（已有，保留）和`tests/test_librarian_end_to_end_smoke.py::test_direct_search_tied_evidence_uses_unknown_filter_policy` | 反序/并列控制；防顺序敏感 |
| T09 | classifier返回None/非法JSON/非法key | 同一deterministic fallback只运行一次；无证据unknown；原goal不改 | 现有 `tests/test_domain_adapter_fallback.py::test_identify_and_translate_llm_failure_uses_deterministic_fallback_once`及invalid payload tests | LLM不可用负控；不得伪造语言/translation成功 |
| T10 | full workflow已显式`ai4materials`，topic中含歧义DFT词 | Librarian保持显式top-level/context；不得二次变`ai4chem`或protein capability | `tests/test_librarian_end_to_end_smoke.py::test_search_and_verify_extended_preserves_explicit_upstream_domain` | 显式输入正控；direct无参数另测 |
| T11 | 同一Librarian连续`ai4climate`后`ai4bio/protein_structure` direct calls | 每次从本次topic推断；不复用旧filter/context/capability | 现有 `::test_search_and_verify_extended_consecutive_calls_do_not_reuse_previous_domain` | 顺序反转也应通过 |
| T12 | ExperimentSpec v1、v2 shadow与strict compatibility | v1 shape/behavior不变；v1->v2 reader成功；v2 round-trip/hash成功；v1 reader拒绝v2是明确边界 | `tests/test_experiment_writer_contracts.py::test_experiment_spec_v1_remains_stable_while_v2_shadow_is_explicitly_versioned`、`::test_experiment_spec_v1_to_v2_migration_and_old_reader_rejection_are_explicit`（新增） | 不再用同一v1 version容纳两种shape |
| T13 | checkpoint顶层含migration shadow；old payload无shadow | `migration_shadow.domain_context_v2`经fresh-seed/resume/write hash一致且从不进入`data`；old经Legacy Reader一次；live legacy context、experiment results与paper metadata不变 | `tests/test_checkpoint_fresh_experiment_seed.py::test_fresh_seed_round_trips_top_level_domain_context_migration_shadow_without_changing_data`、`tests/test_discovery_workflow_preflight.py::test_resume_legacy_payload_builds_shadow_once_without_reclassification`（新增） | deep-copy、reverse ordering、连续run、malformed、old-code-ignore rollback |
| T14 | dataset selector收到`ai4bio + protein_structure capability` | 仍选现有protein candidate/local PDB规则；IDs、manifest、helper scope不变 | `tests/test_dataset_selector.py::test_protein_capability_keeps_existing_fixed_candidate_pool_and_ids` | protein正控，证明选择依据不是broad key |
| T15 | dataset selector收到`ai4materials/generic`或unknown且本地无匹配ready candidate | 输出unsupported/fail closed；不返回任一PDB/protein candidate | `tests/test_dataset_selector.py::test_non_protein_and_unknown_domains_never_fall_back_to_protein_candidate_pool` | 非protein负控；D2添加ready材料正控 |
| T16 | Stage 2 materials input/validator文本 | subset/split文案中立；canonical keys和stage evidence位置完全不变 | `tests/test_experiment_execution_input_builder.py::test_stage2_generic_requirements_do_not_name_pdb`；artifact-validator owner test | 字符串负控 + contract正控；避免只测“没有PDB”而漏掉key |
| T17 | result analyzer protein，RMSD missing/good/bad | 保持现有protein scientific thresholds和verdict边界 | `tests/test_codex_experiment_agent.py`对应utility单元或当前result analyzer测试文件增加table-driven test | protein正控；防清理默认时误删专业判定 |
| T18 | result analyzer materials with explicit formation-energy metric + relevant dataset | 只有profile/relevance/metric证据齐全才scientific useful | `tests/test_experiment_stage_exit_gates.py::test_materials_scientific_utility_requires_profile_metric_and_domain_relevance`（新增直接分析器用例） | 正控配unknown technical-only负控 |
| T19 | paper v1 production request + v2 shadow lineage | v1 request/hash不变；v2 shadow从experiment entry/result读取routing/contract/host refs并保持hash一致；B1b前projection unavailable且metadata不成evidence | `tests/test_paper_stage_v2_runner.py::test_v2_shadow_lineage_uses_experiment_truth_without_changing_v1_request_or_evidence`（新增） | stale domain_metadata、tamper、missing projection负控；paper subflow顺序不变 |
| T20 | host fallback writer，materials claims/evidence，无protein tokens | 输出可读bounded paper且不含ESMFold/PDB/CASP/RMSD/TM-score/local geometric memory/pair bias | `tests/test_paper_stage_v2_runner.py::test_host_fallback_writer_for_materials_never_invents_protein_structure_content` | 核心负控；要同时断言仍有grounded claim/evidence |
| T21 | host fallback writer，protein packet明确包含ESMFold/TM-score | 可保留packet支持的protein专业词，但不注入packet外固定数值/claims | `tests/test_paper_stage_v2_runner.py::test_host_fallback_writer_preserves_supported_protein_terms_without_fixed_paper_numbers` | protein正控；禁止把修复变成空泛模板 |
| T22 | canonicalizer输入长材料experiments且有Table/Figure refs | 只做结构/重复/引用清理，scientific entities和数值来自原文；不换成CASP固定段落 | `tests/test_paper_stage_v2_runner.py::test_experiments_canonicalizer_is_domain_neutral_and_preserves_source_evidence` | 长文触发负控；风险是word-budget regressions |
| T23 | compile generic `main_result_table` caption为imperative/空 | fallback caption领域中立；explicit protein caption原样安全化 | `tests/test_paper_stage_v2_runner.py::test_compile_generic_artifact_captions_do_not_default_to_tm_score_or_local_memory` | generic负控 + explicit正控 |
| T24 | plotting materials brief与否定protein短语 | 使用generic/material evidence labels，不因否定词触发protein component | 现有 `::test_method_figure_prompt_framework_is_domain_neutral_for_non_biological_ai4s`、`::test_local_method_figure_ignores_negated_protein_terms_for_generic_ai4s_task` | 维持现有负控，不重写plotting |
| T25 | content review：非protein packet文稿凭空含TM-score；protein packet明确支持 | 前者block，后者allow | 现有 `::test_content_review_full_fails_closed_on_unsupported_domain_term_exact_hit`、`::test_content_review_domain_term_guard_allows_contract_visible_terms` | 守卫正/负控 |
| T26 | governance不变量 | executor不能宣布phase完成；hard phase order、host transition、canonical keys不变 | 现有 `tests/test_codex_experiment_agent.py::test_codex_executor_completed_or_stage_transition_claim_does_not_override_host_truth`、stage exit gate tests、artifact contract tests | 必须在A/B每批后运行；任何失败阻断合并 |
| T27 | paper-stage不变量 | subflow、evidence freeze、review、compile、page/publish gate顺序和contract不变 | 对应 `tests/test_paper_stage_v2_runner.py`现有 boundary/lineage/publish selectors；先`--collect-only`选择受影响集 | 巨型测试文件风险高，按symbol相关selector最小运行后再扩展 |
| T28 | prompt阶段C | generic prompts不硬编码单一领域；protein context仍专业 | 分别在domain/librarian/generator/paper prompt tests添加snapshot语义测试 | 只在C执行；不得混入A验收 |
| T29 | exact 15 top-level catalog + `unknown` | A0只验证shadow集合；Gate C1后returned broad key、prompt/legal labels/context一致且无legacy narrow output | `tests/test_domain_catalog_consistency.py::test_shadow_target_catalog_is_exact_without_live_activation`；Gate C1新增active selector | 明确shadow与activation两门，防半迁移 |
| T30 | `domain_key=ai4bio, primary_capability_key=generic` | hypothesis/benchmark/dataset/result/paper均不启protein specialization | `tests/test_benchmark_protocol_hypothesis_alignment.py::test_generic_ai4bio_does_not_select_protein_capability`及paper negative control | broad-to-capability核心负控 |
| T31 | 15领域table-driven Interface contract | 每个domain context都有合法shape、support status和对应Adapter resolution；未完成领域明确partial | `tests/test_domain_catalog_consistency.py::test_all_top_level_domains_expose_one_shared_capability_interface` | A阶段允许partial，F阶段要求ready/L4 evidence |
| T32 | 三领域pilot同一workflow | bio/materials/climate只替换context/Adapter；stage sequence、canonical keys、paper subflow完全相同 | `tests/test_codex_experiment_agent.py::test_three_domain_pilot_uses_one_stage_loop_and_shared_artifact_contract` | 防止领域分支渗入control plane |
| T33 | 15领域、45任务最终能力矩阵 | F0隔离先通过；45行逐项有routing/retrieval/experiment/paper/real-run evidence，九类TC和15领域汇总门全部通过 | `evaluation/ai4s_holdout/runner.py`按`result_schema.json`汇总；具体selector在F0批次冻结 | 不能用mock、开发探针或同TC其他任务宣布L4 |
| T34 | A0 live behavior differential | A0前后legacy labels/context shape+values、benchmark/paper选择、paper request bytes/hash等价；差异只在checkpoint-only sidecar | `tests/test_domain_adapter_fallback.py::test_a0_routing_shadow_does_not_change_live_legacy_context`与paper request/hash regressions（新增） | A0核心pass/fail loop；任一production artifact差异阻断 |
| T35 | stage schema零漂移与checkpoint shadow隔离 | stage missing optional/outer malformed行为不变；migration shadow从不进入stage data；nested v2 normalization只由core Module负责 | `tests/test_stage_io_domain_context_v2.py` + `tests/test_domain_context_v2.py`（新增） | 直接锁定schema owner、隔离与malformed根因；stage source无diff |
| T36 | identity/legacy mirror mismatch与malformed | shadow只记录diff不覆盖live；invalid raw/hash按legacy key保守重建且no crash；active fixture fail closed或统一重建 | `tests/test_domain_context_v2.py::test_malformed_or_mismatched_context_never_becomes_authority`（新增） | 不从goal重分类；global stage normalizer不变 |
| T37 | capability transition与primary/aux composition（A2） | 唯一writer执行合法状态机；TC4+TC5、TC9+TC6 canonical排序/去重；claim policy取更保守但不伪造host validation | `tests/test_experiment_writer_contracts.py::test_run_local_contract_composition_is_order_stable_and_conservative`（新增） | nonowner/illegal reverse/double-freeze/config drift负控 |
| T38 | HypothesisValidator/Critic配置漂移 | active run只读frozen hypothesis snapshot；resume后live config改变不改prompt/perspective | `tests/test_hypothesis_validator.py::test_validator_uses_frozen_hypothesis_snapshot`、`tests/test_critic_domain_context.py::test_critic_uses_frozen_snapshot_across_config_drift`（新增） | 锁定P1-06 |
| T39 | memory entry v1/v2与composition | v2 writer保存capability signature/hash；legacy ambiguous不注入；same TC跨domain不自动复用 | `tests/test_findings_memory.py`（新增文件，broad/narrow/unknown/legacy/reverse-order cases） | 锁定P1-07；workflow fake签名精确 |
| T40 | multi-source EvidenceQualification | legacy real data正控；simulation/formal/interactive/mixed sources逐项需profile/provenance/hash；伪造/missing refs失败，所有host consumers一致 | `tests/test_evidence_qualification_contract.py` table-driven + artifact/contract tests | B0未批准前不得实现/运行active断言；validation types非全序 |
| T41 | host projection与validated claims | projection只由artifact+implementation review+host gate生成；source hash漂移重建/fail；executor文本或pre-run requested target不能提升validated claims | supervision tests、`tests/test_codex_experiment_agent.py`、`tests/test_experiment_stage_exit_gates.py`新增selectors | simulation/retrospective/formal/hardware越级负控 |
| T42 | optional artifact extension | proof/simulation/trajectory refs均有schema/version/hash/validator profile；未知type不能stage exit | `tests/test_artifact_validator_atomicity.py::test_optional_artifact_refs_require_registered_validator_profile`（新增） | 文件存在不等于科学完成 |
| T43 | F0 production/evaluation物理隔离 | production零import/open；executor/reviewer workspace copy与mount看不到evaluation/计划/expected mapping；runner subprocess只传普通goal/control | `evaluation/ai4s_holdout/test_isolation.py` + workspace/mount policy tests | F0只验harness，不运行45项 |
| T44 | 单一contract mode与原子激活 | mode仅legacy/shadow/active；payload不能反控；run冻结mode；startup mixed-version拒绝；Gate C1 single-owner scan | `tests/test_domain_context_v2.py`及Gate C1 config/startup tests | A0先测shadow，Gate C1再测active/rollback inventory |
| T45 | public entry与attempt ledger | 普通用户/evaluator同CLI；launch record精确绑定本run；attempt联合身份、atomic write、resume/supersession/stale排除 | `tests/test_main_experiment_stage_entry.py`、`evaluation/ai4s_holdout/test_isolation.py` | 不import内部workflow捷径；不得用latest目录猜run |

获批后的建议验证层级（本轮未执行）：

1. `pytest --collect-only -q <上述精确 selectors>`，确认 selector真实可收集。
2. 每个小批只运行对应单元/contract tests。
3. A0单独运行live differential、checkpoint/fresh-seed/stage-schema集合并独立review；A1-A4各自通过后再运行domain+librarian+memory+hypothesis/benchmark/judge+spec-v2+paper lineage集合，production仍shadow。
4. B0只审dedicated design；B1a/B1b分别运行contract/writer与artifact/host/claim集合，再做组合回归。
5. B2完成后运行dataset/objective/relevance/result/domain-leakage集合；B3完成后运行paper fallback/canonicalizer/compile负控；不调用真实writer/VLM/image API。
6. C完成后先做prompt/legal-label一致性和legacy/new payload迁移门，再激活production top-level catalog。
7. D阶段按bio/materials/climate分别通过静态/mocked L3；只有用户另行批准且冻结成本、数据、环境后，才做真实受控experiment和paper package达到L4。
8. E阶段12个sub-batch逐项批准；F0先证明物理隔离，再逐行运行45项并以versioned result schema收口。

# 分批实施顺序与用户审核门

## Gate 0 — 当前停点

- A0、A1、A2a与A2b已按冻结文件清单实施并通过真实diff独立review；production V2 writer/caller仍为0。A2c在红测实施前因设计审计发现新的P1级契约缺口而暂停；当前先保留A2b稳定停点，不接A2c/A2d production caller。
- 每个后续批次开始前必须同时阅读两份文档，并检查45项holdout没有进入production source/config/prompt。
- 用户已授权在计划修订成功后按批实施；每批仍须先冻结范围、跑红测、最小实现、回归与独立review，不重复索取同一授权。
- A2计划硬化、A2a与A2b真实diff均已由三路review确认无P0/P1；A2b全部P1/P2已补实现与持久测试关闭，扩大集合182 passed。恢复A2c前必须先完成A2c-M/A2c-C内部停止点、atomic envelope API、catalog registry与presence matrix的最终文档复审，再重新开始red→green；production transition caller必须保持0，不得提前接A2d。

## 批次 A0 — 大框架 Interface / checkpoint 兼容

- **源文件：** 新增`core/domain_context.py`；修改`core/settings.py`、`config.yaml`、`agents/domain_adapter.py`、`workflows/discovery_loop.py`、`core/checkpoint.py`；`core/stage_io_schema.py`、`core/memory.py`和paper source明确不改。
- **测试文件：** 新增`tests/test_domain_context_v2.py`、`tests/test_stage_io_domain_context_v2.py`；修改`tests/test_domain_adapter_fallback.py`、`tests/test_domain_catalog_consistency.py`、`tests/test_discovery_workflow_preflight.py`、`tests/test_checkpoint_fresh_experiment_seed.py`；`tests/test_discovery_multimodal_only_paper_pipeline.py`只修改Checkpoint fake的显式optional签名并作相邻回归，`tests/test_paper_stage_v2_governance.py`只运行不改。
- **完成条件：** 真正物理隔离shadow；checkpoint顶层之外的legacy data、experiment results和paper request/hash零漂移；A0 capability unresolved；single context Module/single activation config；malformed no-crash且不重分类；shadow可fresh-seed/resume；可删除/可暂停/旧代码可忽略；无F2答案。

## 批次 A1 — routing owner / literature seam

- **源文件：** `agents/domain_adapter.py`、`agents/domain_keywords.py`、`agents/librarian.py`、`workflows/discovery_loop.py`；`agents/literature_connectors.py`只读回归、无source diff。
- **测试文件：** `tests/test_domain_adapter_fallback.py`、`tests/test_domain_catalog_consistency.py`、`tests/test_literature_source_policy.py`、`tests/test_librarian_end_to_end_smoke.py`、`tests/test_discovery_workflow_preflight.py`；`tests/test_domain_keyword_filter.py`只运行回归。
- **完成条件：** single live legacy matcher；显式context不被覆盖；direct calls无state leak；target matcher仍shadow；live labels/prompt/output不变。

## 批次 A2 — `ExperimentSpecV2`/run-local contract shadow

- **A2a outer wire（已完成）：** 仅`core/experiment_execution_package.py`+`tests/test_experiment_execution_alias_wrappers.py`；production无writer；25个专用case与111个A2快集合回归通过；三路`READY_FOR_A2B`。
- **A2b schema/hash（已完成）：** `core/experiment_schema.py`、`core/experiment_spec.py`；新增`tests/test_experiment_spec_v2.py`，writer-contract/input-builder只加负控；无live caller；182项扩大回归与三路`READY_FOR_A2C`。
- **A2c capability/contract：** `core/domain_context.py`、`agents/domain_adapter.py`、`core/experiment_spec.py`；input builder默认只读；新增`tests/test_task_capability_resolver.py`并扩domain-context/spec tests；production transition caller=0。
- **A2d propagation：** `workflows/discovery_loop.py`、backend Protocol、Coordinator、Codex agent、A2a helper；checkpoint/stage schema只在红测证明需要时改；input builder仍返回V1。
- **完成条件：** v1 live shape/behavior不变；v2只在outer sidecar；v1 reader明确拒绝显式v2；migration shadow v1/v2明确；capability schema/revision、typed evidence、唯一writer/freeze与contract三状态完整；五个mirror重建点、entry/stage-boundary/hash/resume/rollback完整；executor不消费shadow；dataset/metric/gate/paper不变；45 holdout无production hardcode。

## 批次 A3 — paper domain-context seam

- **源文件：** `workflows/discovery_loop.py`、`agents/experiment_coordinator.py`、`core/paper_stage_v2/contracts.py`、`core/paper_stage_v2/paths.py`、`core/paper_stage_v2/input_builder.py`、`core/paper_stage_v2/runner.py`、`core/paper_stage_v2/evidence_packaging.py`、`core/paper_stage_v2/writeup_inputs.py`。
- **测试文件：** `tests/test_paper_stage_v2_governance.py`、`tests/test_discovery_multimodal_only_paper_pipeline.py`、`tests/test_paper_stage_v2_runner.py`。
- **完成条件：** 现有v1 request/snapshot/manifest/compact与hash不变；并行v2 shadow lineage从experiment truth取frozen identity/contract、从host truth取projection；B1b前unavailable不改live gate；metadata不冒充evidence；production writer忽略shadow；paper subflow不变。

## 批次 A4 — hypothesis/benchmark/judge/memory exact-key consumers

- **源文件：** 原清单加`agents/hypothesis_validator.py`、`agents/critic.py`、`agents/literature_connectors.py`；memory writer/reader/callers按A4小节完整迁移。
- **测试文件：** 原清单加`tests/test_hypothesis_validator.py`、新增`tests/test_critic_domain_context.py`、新增`tests/test_findings_memory.py`及workflow memory fake/caller tests。
- **完成条件：** 所有exact-key/live-context consumer有明确owner；active fixture只读frozen snapshot；`memory_entry_v2`与legacy isolation可验；新consumer在Gate C1前dormant；结构搜索命中清单归档。

## 批次 B0 — EvidenceQualification dedicated design（单独批准）

- **文档：** `docs/design/experiment_validation.md`。
- **完成条件：** 在不改五stage、hard phases、host ownership、canonical keys的前提下冻结multi-source qualification、source roles/provenance/hash/validator profile、requested targets/claim policy与host validated claims/types；legacy real-data兼容、合并冲突和unknown fail-closed明确；独立设计审查通过。

## 批次 B1a — evidence schema/stage/manifest/writer/runtime contracts

- **源文件：** 原清单加`core/experiment_artifact_contracts.py`、`core/stage2_artifact_normalizer.py`、executor/artifact skill rules及条件性的`resources/codex_schemas/*`。
- **测试文件：** `tests/test_experiment_writer_contracts.py`、`tests/test_experiment_contract_aliases.py`、`tests/test_experiment_execution_input_builder.py`、Stage2/artifact schema tests及新增runtime contract selectors。
- **完成条件：** v1 real-data contract不退化；v2 qualification shape/version/hash一致；proxy/mock不能exit；formal/simulation/interactive缺validator refs时fail。

## 批次 B1b — deterministic validator/host projection/claim ceiling

- **源文件：** `core/artifact_validator.py`、`core/artifact_validation_view.py`、`core/experiment_validation_design.py`、`agents/implementation_fit_reviewer.py`、`core/experiment_state_machine.py`、`core/experiment_state_summary.py`、`core/state_evidence.py`、`agents/supervision_engine.py`、`agents/supervision_instruction_specializer.py`、`agents/codex_experiment_agent.py`、`core/experiment_materials.py`、`core/paper_stage_v2/content_review.py`及reviewer skill rules。
- **测试文件：** 新增`tests/test_evidence_qualification_contract.py`，加artifact/validation-design/reviewer/state/supervision/materials/Codex/stage-exit/content-review tests。
- **完成条件：** projection只由host truth派生；source mismatch重建/fail；multi-source/class-specific正控与冒充负控在全部host consumers一致；executor/writer不能升级；stage/phase/key/subflow不变。

## 批次 B2 — experiment/data/metric/domain leakage

- **源文件：** `main.py`、`core/dataset_selector.py`、`agents/experiment_objective.py`、`core/benchmark_profiles.py`、`core/domain_relevance.py`、`agents/result_analyzer.py`、`agents/experiment_execution_input_builder.py`、`core/experiment_validator_texts.py`、`core/artifact_validator.py`；只清理错误defaults/hints，不重开B1治理。
- **测试文件：** `tests/test_main_experiment_stage_entry.py`、`tests/test_dataset_selector.py`、`tests/test_discovery_objective_summary.py`、`tests/test_benchmark_protocol_hypothesis_alignment.py`、`tests/test_experiment_stage_exit_gates.py`、`tests/test_experiment_execution_input_builder.py`、`tests/test_artifact_validator_atomicity.py`及现有experiment host invariant tests。
- **完成条件：** unknown/nonprotein不再PDB/RMSD/protein；unsupported显式；protein dataset/metrics回归不降；canonical artifacts与host gate不变。

## 批次 B3a — paper adapter归位

- **源文件：** `agents/domain_adapter.py`、`core/multimodal_paper.py`。
- **测试文件：** `tests/test_multimodal_paper_adapter.py`、必要的domain adapter tests。
- **完成条件：** protein paper能力只由现有adapter配置启用；nonprotein不启用；旧substring fallback删除；无双轨。

## 批次 B3b — deterministic writer/compile leakage

- **源文件：** `core/paper_stage_v2/codex_draft.py`、`core/paper_stage_v2/compile.py`。
- **测试文件：** `tests/test_paper_stage_v2_runner.py`、`tests/test_paper_stage_v2_content_review.py`（仅若review contract被间接影响）。
- **完成条件：** materials/climate/astronomy/unknown fallback和canonicalization无protein幻觉；protein evidence正控保留专业词；固定当前论文数值不再由通用函数生成；density/page/grounding/review/compile regressions通过。

## 批次 B4 — unsupported/generic状态统一

- **源文件：** `core/hypothesis_domain_packs.py`、`core/benchmark_profiles.py`、`core/dataset_selector.py`、`core/domain_relevance.py`及现有结果结构owner；不新建capability manager。
- **完成条件：** resolved/generic/unsupported含义一致；无asset/metric/validator不伪装成功；不批量造15个shallow packs。

## 批次 C — prompt（单独批准）

- **源文件：** `agents/domain_adapter.py`、`agents/librarian.py`、`core/prompts.py`、`agents/generator.py`（仅必要注入点）、`agents/experiment_objective.py`、`core/paper_stage_v2/codex_draft.py`、`core/paper_stage_v2/plotting.py`、`core/paper_stage_v2/content_review.py`（仅必要review context）。
- **测试文件：** 对应domain/librarian/generator/objective/paper prompt tests；不先创建新生产模块。
- **完成条件：** prompt从A/B稳定context/evidence注入；无单一领域锚定；无caller旧prompt删除/委托；protein正控仍专业；不使用真实外部API验证。

## Gate C1 — production top-level catalog 激活

- **前置条件：** A0-A4、B0-B4、C全部完成并逐批复审；prompt/legal labels、checkpoint reader、all consumers、ExperimentSpecV2、evidence contracts和paper lineage一致。
- **Implementation前置：** target catalog/matcher/prompt、v2 writer/readers、evidence contracts、paper v2 lineage和所有active consumers必须已经在前序批次实现，并可由active fixture测试；Gate C1本身不再同时改这些业务文件。
- **唯一激活文件/动作：** 只把`config.yaml`中的`ai4s_framework.contract_mode`由`shadow`切为`active`；唯一reader是`core/settings.py::AI4SFrameworkConfig.CONTRACT_MODE`。该值当前按import-time class attribute加载，切换后必须启动新进程并先通过startup compatibility check，不承诺热切换。payload的`activation_state`、Adapter flag或B1局部switch都不能成为第二开关。
- **startup consistency：** Gate C1组合检查必须从各真实owner读取canonical版本：domain-context来自`core/domain_context.py`，ExperimentSpec来自`core/experiment_schema.py`，paper request/reader来自`core/paper_stage_v2/contracts.py`，evidence版本来自B1批准后的canonical contract owner。组合器只比较/冻结这些owner提供的事实，不重新声明版本常量；任一mixed version在接收新run前fail closed。A0的`assert_domain_context_contract_compatibility()`只是本地前置门，不能冒充整套检查。
- **run inventory：** 激活前生成所有在途run的`run_id/artifact_scope/frozen_mode/context_version/spec_version/evidence_version/paper_version/status`清单。legacy/shadow run继续按其冻结mode恢复；active run不得因全局配置回切而变成v1。
- **active行为：** v2 identity成为authority、production writer使用ExperimentSpecV2、新run只写15+unknown target identity；legacy mirrors由单一builder派生；不写F2答案。
- **rollback：** 停止新run，按inventory处理/归档active v2在途run；startup检查确认无active run会被legacy代码恢复后，才把唯一mode改回`legacy`。完成判定不是“代码已回退”，而是“无mixed writer/reader与未处理v2 run”；不声称旧代码读取v2。
- **测试/阻断：** mode enum、single-owner scan、startup matrix、run-frozen resume、mixed-version rejection、inventory/rollback completion、legacy mirror mismatch；任一consumer仍从top-level选窄能力或任一contract/hash不一致均不得激活。

## 批次 D1 — `ai4bio/protein_structure` 迁移回归

- **源文件：** 只修改阶段D1表中列出的现有domain/hypothesis/benchmark/dataset/relevance/result/paper Adapter owners。
- **测试文件：** 现有protein domain、dataset、experiment、multimodal/paper tests。
- **完成条件：** protein能力达到L3静态/mocked门；真实受控run和paper package经另行批准后达到L4；generic AI4Bio负控通过。

## 批次 D2 — `ai4materials` material-property开发探针

- **源文件：** `agents/domain_adapter.py`、现有retrieval owners、`core/benchmark_profiles.py`、`agents/benchmark_context_builder.py`、`core/dataset_selector.py`、`core/domain_relevance.py`、`agents/experiment_objective.py`、`agents/result_analyzer.py`和现有paper Adapter seam；`core/hypothesis_domain_packs.py`仅在generic Interface无法表达真实差异时修改。
- **测试文件：** 在现有domain/librarian/benchmark/dataset/experiment/paper owner tests增加materials cases。
- **完成条件：** 动态task contract与TC3/Domain Adapter composition达到L3，真实受控开发run后达到readiness；无protein/chemistry内容泄漏，production中无MAT-01..03名称/ID/答案映射；不计入holdout成绩。

## 批次 D3 — `ai4climate` generic spatiotemporal-forecast开发探针

- **源文件/测试文件：** 与D2使用同一组shared owners，新增climate Adapter记录和cases，不复制pipeline。
- **完成条件：** 动态task contract与TC5/Domain Adapter composition达到L3，真实受控开发run后达到readiness；时间split和future leakage负控通过，production中无CLI-01..03名称/ID/答案映射；不计入holdout成绩。

## Gate D4 — 三领域框架反证

- 三领域使用完全相同的workflow/stage/host/artifact/paper Module。
- materials/climate没有迫使control plane增加领域`if`。
- 若失败，先回到shared Interface修复；不进入其余12领域。

## 批次 E1a-E4b — 其余12领域

- **E1：** `ai4chem`、`ai4physics`、`ai4energy`、`ai4engineering`。
- **E2：** `ai4medicine`、`ai4neuroscience`、`ai4agriculture`。
- **E3：** `ai4astronomy`、`ai4geoscience`、`ai4ocean`。
- **E4：** `ai4math`、`ai4robotics`。
- **文件/测试/asset/stop condition：** 严格按阶段E的R/H/A/X/V/P sets和12行sub-batch表逐项批准；每项冻结catalog/loader/licence/version/hash与validator profile/version；不建立domain-specific workflow/runner/writer。每项真实diff独立review，不成批宣称完成。

## Gate F0 — holdout harness物理隔离

- **F0-P前置：** `main.py`先提供普通用户/evaluation共用的非交互CLI与atomic launch record/run ID；若需workflow返回run identity，作为通用production Interface单独批准，不在runner私有import。
- **evaluation新增文件：** 仅`evaluation/ai4s_holdout/README.md`、`holdout_manifest.json`、`result_schema.json`、`runner.py`、`test_isolation.py`；无`__init__.py`，production不得import/open。
- **结果根：** `evaluation_results/ai4s_holdout/<suite_version>/`，按task/attempt保存atomic ledger和supersession，不以latest目录猜run。
- **完成条件：** one-way subprocess evaluation->public CLI；AST/import/path/workspace-copy/mount guard通过；run/artifact/context/source hash绑定、stale-result防护、stop/resume/dry-run通过；不实际运行45项，不产生成绩。

## Gate F — 15领域、45任务总验收

- Gate F0先通过；再证明production无ID/name/expected mapping。随后F1九类TC、F2全部45行和F3全部15个领域汇总行都有黑盒测试、真实且任务相符的evidence/benchmark/baseline、canonical artifacts、host projection和专业paper package证据。
- cross-domain leakage、unknown、classifier failure、resume、host ownership、canonical keys和paper subflow总回归通过。
- 只有到此时，项目才可声称“通用框架在15个top-level AI4S领域的45个holdout任务上证明了完整实验与写作闭环”；该声明仍不外推到45项之外的未来任务。

# 实施记录与改造防偏移台账

本节是后续所有改造批次的唯一实施日志。目标架构文档保持稳定，不写run history。任何记录只描述已实际发生的修改与验证；计划动作、预期测试和推测结果不能写成完成事实。

## 记录规则

1. 每个批次开始前先记录approved batch、目标架构不变量、planned files和明确不改范围。
2. 完成后记录actual changed files；若与planned files不同，必须写明原因和是否重新取得用户批准。
3. 验证栏写精确命令/selector、运行环境和真实结果；未运行写`NOT RUN`及原因，不能写`pass`。
4. 真实experiment另记dataset/benchmark/run ID、canonical artifact路径、host validation types、validated claim types和external requirements；不得仅引用console摘要。
5. 45项holdout只在Gate F记录；D/E开发探针不得写入F2成绩。每次F记录同时附no-hardcode搜索范围和结果。
6. 一个批次出现P0/P1 code-review finding、共享Interface偏移、host ownership变化、canonical key变化或holdout泄漏时，状态必须为`BLOCKED`，不得继续下一批。
7. unrelated dirty files单独列出并保持不动；当前工作区不是Git仓库这一事实继续保留，不能因此重建`.git`。

## 批次总表

| Record ID | 日期 | 批次/授权 | planned files | actual changed files | 验证命令/结果 | 架构与holdout检查 | 残余风险 | 下一门 |
|---|---|---|---|---|---|---|---|---|
| `PLAN-20260720-01` | 2026-07-20 | 只读规划文档；用户授权两份Markdown | 本计划；目标架构文档 | 本计划；新建目标架构文档 | PowerShell UTF-8静态检查通过：45任务行=15×3、TC验收行=9、领域汇总行=15、连续Markdown表列数一致、replacement char=0；未运行pytest/workflow/API | 明确一套workflow、Domain+TC双轴、45项holdout禁止硬编码；两文档均有隔离门 | 真实代码尚未按新计划做对抗审查；A0未批准/未实施 | adversarial plan review -> 用户决定是否批准A0 |
| `PLAN-20260720-02` | 2026-07-20 | 用户提供独立审查`PLAN_REVISION_REQUIRED`并授权按第一性原理修订 | 本计划；目标架构文档 | 两份Markdown；无production/test/design code变更 | 回证current source与dedicated design；PowerShell静态检查通过：45 unique task rows、Markdown tables一致、UTF-8 replacement=0、P1-01..08/P2-01 closure assertions全true；未运行pytest/workflow/API | A0 true-shadow、四生命周期写权限、SpecV2、B0/B1 contracts、A4 consumers/memory、F0 isolation均落为文件门 | 仍需第二次独立review；所有状态仅`PLAN_REVISED/CODE_NOT_STARTED`；B0还需未来单独治理批准 | independent re-review -> 仅在`READY_FOR_A0`且用户明确批准后实施A0 |
| `PLAN-20260720-03` | 2026-07-20 | 用户授权计划成功后逐批实施；三路独立复核对上一版给出`PLAN_REVISION_REQUIRED`证据并允许subagent辅助 | 两份Markdown；A0 baseline tests | 两份Markdown；无production/test code变更 | baseline `python -m pytest -q tests/test_domain_adapter_fallback.py tests/test_domain_catalog_consistency.py tests/test_checkpoint_fresh_experiment_seed.py` = 18 passed；一名reviewer `--collect-only`四文件=38 collected；未运行workflow/API | A0改为checkpoint顶层migration shadow；唯一context/activation owner；malformed fail-safe；A2 outer wire；A3 truth/version；A4 2R+3W；B1/D-E/F0补真实owners | 本次第二修订仍需第三次独立review；所有代码状态`CODE_NOT_STARTED` | independent closure review -> 仅在无P0/P1后进入A0红测 |
| `A0-20260720-01` | 2026-07-20 | 用户已授权按通过后的计划逐批实施；A0真实diff与三路独立对抗复审 | A0冻结的6个production文件、7个核心test文件及paper相邻回归 | `core/domain_context.py`（新）、`core/settings.py`、`config.yaml`、`agents/domain_adapter.py`、`workflows/discovery_loop.py`、`core/checkpoint.py`；新增/修改7个A0核心test文件；`tests/test_discovery_multimodal_only_paper_pipeline.py`仅Checkpoint fake显式签名 | baseline=18 passed；red阶段5个collection errors；初版green=59 passed；初次扩大回归=106 passed/1 deselected；最终`py_compile`通过，7个核心文件`--collect-only`=72 collected且72 passed，含paper相邻集合113 passed/1 deselected；被排除的既有paper selector单独运行超过40秒无结果后终止；未运行workflow/API/训练/下载 | sidecar仅checkpoint顶层；partial legacy原样恢复；active pre-side-effect拒绝；context record不复制外部contract truth；shadow绑定legacy domain；冲突legacy fields统一authority；无`CAPABILITY_CONFIG`/45 ID答案表 | 三路复审累计发现4个P1+2个P2并全部关闭；finding owner与另一独立reviewer最终均`CLOSED / READY_FOR_A1`；既有单个paper长时测试仍为独立验证缺口；工作区非Git | `A0_COMPLETE` -> A1 baseline/red tests |
| `A1-20260720-01` | 2026-07-20 | 继承用户逐批实施授权；A0独立review后进入A1 | `agents/domain_adapter.py`、`agents/domain_keywords.py`、`agents/librarian.py`、`workflows/discovery_loop.py`；connectors read-only；6个routing/literature/workflow tests | 4个计划production文件；修改`test_domain_adapter_fallback.py`、`test_domain_catalog_consistency.py`、`test_literature_source_policy.py`、`test_librarian_end_to_end_smoke.py`、`test_discovery_workflow_preflight.py`；keyword-filter只运行 | baseline 6文件=88 collected/88 passed；red=`78 collected + 1 ImportError`（single matcher symbol缺失）；初次green=94 passed/1 failed并据shared matcher修正fluid正控；最终A1=99 collected/99 passed；A0+A1+paper并集=161 passed/1 deselected；精确命令见下；`py_compile`通过；未运行workflow/API | `DOMAIN_KEYWORDS`唯一live matcher truth；删除`FALLBACK_DOMAIN_KEYWORDS`；tie->unknown；大小写/空格/连字符normalize；Librarian explicit valid/unknown/invalid与direct stateless；workflow显式传legacy domain；target catalog仍shadow；production holdout ID/`CAPABILITY_CONFIG`=0 | direct fallback对旧重复小词表的非tie结果可能收紧为shared matcher的ambiguous->unknown，这是安全预期变化；三路最终均`READY_FOR_A2`，P2已补测试和精确命令；工作区非Git | `A1_COMPLETE` -> A2 CodeGraph/baseline/red tests |
| `A2-PLAN-20260720-01` | 2026-07-20 | 用户授权逐批实施；A2 CodeGraph/只读baseline后，三路对抗审计要求先硬化计划 | 两份设计Markdown；A2 source/tests只读 | 两份Markdown；A2 production/test code零diff | 8文件`--collect-only`=144；8文件body在123.9s无结果终止；排除完整Codex慢文件的7文件=89 passed/3.06s；Codex 3 selectors=3 passed/7.62s；schema/input/alias=22 passed/1.52s；wire/resume窄集=10 passed/2.61s；未运行workflow/API/训练/下载 | 根因收敛为version/revision混用、不安全状态图、untyped resolver/caller、V2被V1 reader静默降级、contract未绑定identity/capability/hypothesis、A2越过B0语义；已拆A2a-d并冻结无holdout规则 | 当前修订待独立closure review；A2红测/生产代码尚未开始；完整Codex测试仍慢，后续按selectors+扩集合验证 | closure review无P0/P1 -> A2a wire-only red tests |
| `A2A-20260720-01` | 2026-07-20 | A2计划三路最终`READY_FOR_A2A`后实施wire-only子批 | `core/experiment_execution_package.py`；`tests/test_experiment_execution_alias_wrappers.py` | 与planned完全一致，仅这两个文件 | red：ImportError缺两个V2 key，0 collected；green：25 collected/25 passed；`py_compile`通过；七个A2 fast files=111 passed/3.08s；未运行workflow/API/训练/下载 | 新增两个opaque outer keys/extractors与keyword-only optional mirror参数；no-sidecar/V1 priority/presence exact不变；sidecar双向deep-copy；invalid/empty/mixed sibling/reverse order/V2-only/nested伪造负控；production V2 writer/caller=0；无45 ID/TC/schema科学语义 | 三路真实diff review均`READY_FOR_A2B`；一项P2“有效+无效sibling组合”已补4个参数化case后CLOSED；A2b schema尚未实现 | `A2A_COMPLETE` -> A2b strict schema/version/hash red tests |
| `A2B-20260720-01` | 2026-07-20 | A2a三路`READY_FOR_A2B`后实施strict schema/version/hash停止点 | `core/experiment_schema.py`、`core/experiment_spec.py`；新增`tests/test_experiment_spec_v2.py`；writer-contract/input-builder负控 | 两个planned production文件、三个planned test文件；因对抗审查修订两份设计Markdown的snapshot批次与V1 freeform边界 | red：缺`EXPERIMENT_SPEC_V2_SCHEMA_VERSION/ExperimentSpecVersionError`导致2个collection errors，仅3个无关case collected；迭代green 49→51→52 passed；最终`py_compile`通过，A2扩大9文件=182 passed/4.54s；未运行workflow/API/训练/下载 | V1双reader显式V2拒绝且missing-version兼容；V2-only nested strict；V1→V2→V1 exact；canonical/context/contract/hypothesis hash与固定digest；comparison三态；完整status matrix；ready非空且selected⊆allowed；A2b只绑定hypothesis文本，typed snapshot闭环归A2c；production V2 caller=0；45 ID/答案表=0 | 三路真实diff review最终均`READY_FOR_A2C`；期间nested coercion、blocked+terminal unsupported、empty ready、snapshot owner冲突等P1及常量命名/round-trip/list-order P2全部用代码、测试或批次边界修订关闭；工作区非Git | `A2B_COMPLETE` -> A2c typed capability evidence/resolver/transition red tests |
| `A2C-DESIGN-20260720-01` | 2026-07-20 | A2b三路`READY_FOR_A2C`后开始A2c只读设计审计；用户随后要求阶段性收尾暂停 | 两份设计Markdown；A2c core/Adapter/tests只读与一次可删除red probe | 两份Markdown记录A2c新发现与paused状态；未完成`core/domain_context.py`试验改动及新resolver红测已撤回，最终无A2c production/test diff | red probe曾因缺`CAPABILITY_CONFIG`在collection阶段失败，随后按暂停要求删除；恢复A2b后`py_compile`通过，9文件扩大集合=182 passed/4.35s；未运行workflow/API/训练/下载 | 接受atomic full-envelope transition、typed capability-source join、routing ref可重算、无static priority、catalog/resolver/vocab fingerprint、no-match默认insufficient、complete coverage才terminal unsupported、raw descriptor/text选择权重0等方向；production caller仍0，45 holdout未进代码 | A2c contract尚未最终冻结：assessment API、coverage ref、profile nested schema、V2 contract/presence matrix、catalog registry仍待复审；因此不记A2c implementation started/completed | `A2C_DESIGN_REVISION_PAUSED` -> 用户恢复后先完成A2c-M/C1文档closure review |

### `A1-20260720-01` 精确验证命令

```powershell
python -m py_compile agents/domain_adapter.py agents/domain_keywords.py agents/librarian.py workflows/discovery_loop.py core/domain_context.py core/checkpoint.py

python -m pytest --collect-only -q -p no:cacheprovider tests/test_domain_adapter_fallback.py tests/test_domain_catalog_consistency.py tests/test_domain_keyword_filter.py tests/test_literature_source_policy.py tests/test_librarian_end_to_end_smoke.py tests/test_discovery_workflow_preflight.py

python -m pytest -q -p no:cacheprovider tests/test_domain_adapter_fallback.py tests/test_domain_catalog_consistency.py tests/test_domain_keyword_filter.py tests/test_literature_source_policy.py tests/test_librarian_end_to_end_smoke.py tests/test_discovery_workflow_preflight.py

python -m pytest -q -p no:cacheprovider tests/test_domain_adapter_fallback.py tests/test_domain_catalog_consistency.py tests/test_domain_keyword_filter.py tests/test_literature_source_policy.py tests/test_librarian_end_to_end_smoke.py tests/test_discovery_workflow_preflight.py tests/test_domain_context_v2.py tests/test_stage_io_domain_context_v2.py tests/test_checkpoint_fresh_experiment_seed.py tests/test_checkpoint_goal_fields.py tests/test_experiment_settings_aliases.py tests/test_main_checkpoint_listing.py tests/test_main_experiment_stage_entry.py tests/test_experiment_resume_policy.py tests/test_discovery_multimodal_only_paper_pipeline.py tests/test_paper_stage_v2_governance.py -k "not test_run_uses_real_paper_branch_in_multimodal_only_mode_without_legacy_init"
```

结果依次为：compile通过；`99 collected`；`99 passed`；`161 passed, 1 deselected`。唯一deselected selector是`tests/test_discovery_multimodal_only_paper_pipeline.py::test_run_uses_real_paper_branch_in_multimodal_only_mode_without_legacy_init`，其既有长时验证缺口已在A0记录。

### `A2-PLAN-20260720-01` 只读baseline命令

```powershell
python -m pytest --collect-only -q -p no:cacheprovider tests/test_discovery_workflow_preflight.py tests/test_experiment_coordinator_backend_passthrough.py tests/test_experiment_backend_selection.py tests/test_experiment_execution_input_builder.py tests/test_experiment_execution_alias_wrappers.py tests/test_codex_experiment_agent.py tests/test_experiment_resume_policy.py tests/test_experiment_writer_contracts.py

python -m pytest -q -p no:cacheprovider tests/test_discovery_workflow_preflight.py tests/test_experiment_coordinator_backend_passthrough.py tests/test_experiment_backend_selection.py tests/test_experiment_execution_input_builder.py tests/test_experiment_execution_alias_wrappers.py tests/test_experiment_resume_policy.py tests/test_experiment_writer_contracts.py

python -m pytest -q -p no:cacheprovider tests/test_codex_experiment_agent.py::test_codex_experiment_agent_skip_execution_returns_dry_run_execution_stage tests/test_codex_experiment_agent.py::test_codex_experiment_agent_current_stage_context_uses_canonical_resume_context tests/test_codex_experiment_agent.py::test_codex_experiment_agent_resume_policy_uses_fresh_container_and_new_invocation

python -m pytest -q -p no:cacheprovider tests/test_experiment_writer_contracts.py tests/test_experiment_execution_input_builder.py tests/test_experiment_execution_alias_wrappers.py
```

结果依次为：`144 collected`；七个fast files `89 passed in 3.06s`；三个Codex selectors `3 passed in 7.62s`；schema/input/alias `22 passed in 1.52s`。包含完整Codex文件的八文件body命令在`123.9s`无最终结果后终止，只记作timeout，不记作pass。另一路wire/resume/input-builder窄baseline为`10 passed in 2.61s`。本记录没有A2 production/test代码变更。

### `A2A-20260720-01` 精确验证命令

```powershell
python -m py_compile core/experiment_execution_package.py tests/test_experiment_execution_alias_wrappers.py

python -m pytest --collect-only -q -p no:cacheprovider tests/test_experiment_execution_alias_wrappers.py

python -m pytest -q -p no:cacheprovider tests/test_experiment_execution_alias_wrappers.py

python -m pytest -q -p no:cacheprovider tests/test_discovery_workflow_preflight.py tests/test_experiment_coordinator_backend_passthrough.py tests/test_experiment_backend_selection.py tests/test_experiment_execution_input_builder.py tests/test_experiment_execution_alias_wrappers.py tests/test_experiment_resume_policy.py tests/test_experiment_writer_contracts.py

rg -n "experiment_spec_v2_shadow|experiment_spec_v2_comparison|EXPERIMENT_SPEC_V2" --glob "*.py" --glob "!tests/**" --glob "!results/**" --glob "!experiment_results/**" --glob "!tmp/**" --glob "!run_logs/**" .
```

最终结果依次为：compile通过；`25 collected`；`25 passed`；七个A2 fast files `111 passed in 3.08s`；production结构扫描只命中`core/experiment_execution_package.py`自身定义/opaque读写/export，其他production writer/caller为0。红测阶段在新增source前因缺`EXPERIMENT_SPEC_V2_SHADOW_KEY/COMPARISON_KEY`产生collection ImportError，证明测试先于实现失败。

## 单批实施记录模板

后续批次复制以下字段追加，不能覆盖历史记录：

```text
Record ID:
Date / operator / approved batch:
Read-first docs and commit/checkpoint state:
Architecture invariants in scope:
Planned source files:
Planned test files:
Explicitly out of scope:
Actual changed files:
Unplanned files and approval reason:
Implementation summary by symbol:
Compatibility/migration behavior:
Exact verification commands/selectors:
Observed outputs and failures:
No-hardcode search for F2 IDs/names/mappings:
Canonical artifact paths / run IDs (if any):
Host validation types / validated claim types / external requirements (if any):
Independent code-review findings and disposition:
Unrelated dirty files preserved:
Residual risks:
Status: NOT STARTED / IN PROGRESS / BLOCKED / COMPLETE
Next gate requiring user approval:
```

## 每批完成前的双文档对照

- 对照目标架构文档：单一`domain_context`、Domain/TC composition、shared Agent plane、host ownership、hard phases、canonical keys、validation ceiling和holdout隔离是否仍成立。
- 对照本改造单：实际文件是否在批准清单内，完成门与正负测试是否真实，未完成项是否仍明确open。
- 对照真实代码：文档的symbol/行号可能漂移，必须以当前实现和测试为准；发现不一致先更新计划并审核，不能按旧行号盲改。
- 对照F2：开发代码不得包含45项ID、精确双语名称或expected mapping；黑盒结果只能由正常入口和真实artifact产生。

# 待用户决定的问题

## 已由用户确认、不再待决

- METH-022 的15个top-level领域和narrow capability分离纳入同一长期项目。
- 顺序确定为：shadow共享大框架 -> evidence contract治理/实现 -> 清理通用泄漏 -> prompt对齐/原子激活 -> 3领域pilot -> 其余12领域逐项分波 -> F0隔离harness -> 45项总验收。
- 最终所有领域共享同一workflow，不建立15条独立pipeline。
- 用户提供的45个任务全部作为外部holdout纳入最终验收；每领域三项均须从正常入口逐项L4，不能用一个开发探针代表领域最终完成，也不能把holdout写进生产系统。
- 九类跨领域Task Capability Adapter作为复用层；它们不是九条workflow，单个TC通过也不自动使使用它的任务通过。

## 决策 1（已确认）— 一个领域何时可称“完整”

- **最终决定：** 每个领域的三个holdout任务全部通过正常入口达到L4且no-hardcode审查通过后，才可在F3将该领域标记完成；15个领域的45项全部通过后，才可通过Gate F。
- **分批规则：** D/E只使用不同于holdout精确任务的开发探针反证共享Interface和做定向优化，不产生holdout成绩。45项在F阶段逐项黑盒运行。
- **范围边界：** 该完成声明只覆盖F2明确列出的45个黑盒结果，不宣称覆盖该领域所有未来科学问题。45项之外的新任务必须在run内动态冻结task contract并独立验收。
- **成本/风险：** 这一口径显著增加真实数据、算力、外部验证和paper package工作量，但验收含义清晰，避免用一个容易任务代表整个领域。

## 决策 2 — unknown或尚未完成领域没有固定数据候选时的行为

- **当前证据：** 当前ready本地候选主要为protein；selector现在静默借用protein pool。
- **推荐选项：** **fail closed并返回machine-readable `unsupported_domain_no_fixed_candidate`**；保留stage和artifact contract，但不伪造dataset manifest或scientific success。
- **其他选项：** 允许generic远程搜索/任意本地文件，或在框架批次中同时批量加入数据。
- **影响/风险：** fail-closed会让尚未到D/E实施波次的领域暂时无法过Stage 2，但结论真实且安全；开放搜索扩大provenance、成本、网络和数据质量风险。D/E到达该领域时再正式补齐数据资产。

## 决策 3（已由复审证据冻结）— schema version与rollback

- **当前证据：** ExperimentSpec v1是strict `extra="forbid"`；stage schema optional defaults不会自动materialize。给v1加字段并继续称v1会造成old reader拒绝和rollback不可判别。
- **新增真实反例：** 当前`normalize_experiment_spec()`会无条件覆盖version并静默丢弃V2字段，Pydantic V1 model也接受写着V2 tag的V1 shape；因此版本拒绝必须同时存在于normalizer与model两条Interface，且发生在fallback/merge前。
- **最终决定：** `domain_context_v2`作为目标Interface family保留；A0的`capability_resolution_v1/unresolved`与`ai4s_framework_migration_shadow_v1`保持可读，A2新增固定schema `capability_resolution_v2`+递增`revision`和`ai4s_framework_migration_shadow_v2`，只允许唯一v1→v2 reader，old reader明确拒绝new envelope。A2把`experiment_spec_v2`放在strict v1 package之外，V1 model用Literal固定版本，missing-version legacy仍兼容；A3新增并行paper v2 shadow schemas，现有v1 payload不扩shape。
- **activation/rollback：** 唯一mode为`AI4SFrameworkConfig.CONTRACT_MODE`。A0 writer可删除且旧代码可忽略sidecar，无数据重写；A2 shadow不产生v2 live状态。Gate C1后回滚须先停止新run、按inventory处理/归档v2在途run、通过mixed-version startup检查，再把唯一mode恢复legacy。
- **测试要求：** v1 bytes/shape/hash regression、两条V1 reader拒绝、capability/migration-envelope v1→v2、spec v1→v2→v1 exact、v2 strict/round-trip/cross-binding/hash、outer sidecar/checkpoint/resume、paper v1零漂移、mode/run inventory/mismatch和rollback窗口。

## 决策 4 — 15个Adapter是否立即拆成15个文件

- **当前证据：** 当前domain truth已经散落在多个stage owner；过早创建15个文件会形成模板化浅Module，但所有配置继续堆在`domain_adapter.py`也可能在后期损害Locality。
- **推荐选项：** **A-D pilot阶段不新增15个生产文件。** 先在现有Seam验证Interface；当至少两个非protein Adapter出现真实重复且单文件修改需要跨越不相关领域时，使用删除测试决定是否按领域拆分，并单独提交文件级计划。
- **其他选项：** A0立即创建15个domain-pack文件/registry，或永远保留一个巨型配置文件。
- **影响/风险：** 推荐方案避免空壳plugin framework，也保留后期改善Locality的空间。立即拆分会制造大量未验证Adapter；永不拆分可能让领域知识重新散落。

## 决策 5（后续单独批准）— 是否激活新EvidenceQualification治理

- **当前truth：** dedicated design和代码要求real non-synthetic dataset；本计划文字不能覆盖它。
- **建议：** 完成A阶段shadow后，先只提交B0的`docs/design/experiment_validation.md`修订供用户/独立review批准；批准后再做B1a/B1b。
- **若不批准：** 保留当前real-data gate；TC8/TC9能力可以按结构证据识别，但已注册formal/interactive/simulation Interface因治理未批准而不能过gate时contract=`blocked`；若相应Interface尚不存在才是`unsupported`。两者均不得绕过host gate。

## 审核建议

A0、A1、A2a与A2b已完成并通过独立review；production V2 writer/caller仍为0。A2按根因拆成A2a opaque wire、A2b strict schema/hash、A2c generic capability/contract、A2d live propagation四个停止点，当前只进入A2c的typed bundle/facts、pure resolver、唯一transition writer与dynamic contract红测。strict v1 spec与executor实际输入必须保持不变；A2c不得接workflow/Coordinator/live sidecar writer，dataset/metric/evidence qualification/paper/host不得越界；任一子批出现V1 shape/hash漂移、old reader静默降版、状态机越权、B0语义前置或45项答案表，立即停止并回到改造单。
