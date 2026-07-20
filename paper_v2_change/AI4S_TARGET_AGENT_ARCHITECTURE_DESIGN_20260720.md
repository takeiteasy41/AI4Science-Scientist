# AI4S 通用框架 + 子领域能力：目标 Agent 架构设计

> 日期：2026-07-20  
> 文档性质：长期目标架构与实现对照基线，不是运行日志，也不证明当前代码已经实现本设计。  
> 配套改造单：[AI4S_GENERIC_FRAMEWORK_SUBDOMAIN_FILE_LEVEL_PLAN_20260720.md](./AI4S_GENERIC_FRAMEWORK_SUBDOMAIN_FILE_LEVEL_PLAN_20260720.md)  
> 当前状态：`TARGET / PARTIALLY IMPLEMENTED / A0-A1 COMPLETE / A2a-A2b COMPLETE / A2c DESIGN REVISION PAUSED`。A0隔离context shadow、A1 single legacy matcher/Librarian显式domain输入、A2a opaque outer wire与A2b strict schema/version/hash/projection均已通过真实diff独立复审；production V2 writer/caller仍为0。A2c只读设计审计发现atomic envelope transition、typed capability-source binding、catalog registry/fingerprint、unsupported completeness proof与unresolved assessment presence matrix必须先冻结；未完成的A2c试验代码/红测已撤回，当前production仍停在A2b完成态。其他批次仍未实现。所有能力是否完成，以配套改造单中的实际文件、测试、真实实验 artifact 和论文产物记录为准。配套改造单中的45个任务是后续外部黑盒验收集，不是生产任务目录。  
> 2026-07-20二次复审修订：A0改为物理隔离shadow sidecar，不再把reserved keys写入live legacy `domain_context`或paper request/hash；`core/domain_context.py`成为跨生命周期schema/transition/hash的唯一Module，`core/settings.py`中的单一contract mode成为唯一激活开关；ExperimentSpec与paper lineage均采用显式v2 shadow迁移；evidence contract统一为多来源记录，并继续服从host-owned experiment truth。

# 1. 目标结果

最终系统只有一套 AI4S 科研 Agent 框架：

1. 用户提交任意 AI4S 研究目标。
2. 系统只在入口解析一次任务，形成唯一、可持久化的 `domain_context`。
3. 文献检索、假设生成、实验验证和论文写作共享同一套 workflow、checkpoint、executor、host-side supervisor、artifact contract 和 paper pipeline。
4. 15 个领域通过 Domain Adapter 提供不同的科学语义；九类跨领域任务能力通过 Task Capability Adapter 提供可复用的执行与评价形态。
5. Domain Adapter 与 Task Capability Adapter 可以组合，但不能各自复制 workflow、stage manager、executor 或 writer。
6. 实验只能根据真实、可追溯的证据升级验证等级；论文结论不得超过实际达到的验证等级。
7. catalog 外、歧义、能力未实现或外部验证未完成的任务必须诚实停在 `generic`、`partial`、`unsupported` 或相应验证上限，不能借用蛋白质或其他领域默认值制造完成状态。

一句话概括：**同一套科研流程，用领域 Adapter 解释“研究什么”，用任务能力 Adapter 决定“怎样实验和评价”，用真实 artifact 证明“实际做到了什么”。**

# 2. 非目标与稳定不变量

本设计不做以下事情：

- 不建立 15 套领域 workflow，也不为 45 个测试任务建立 45 条执行线。
- 不把45个验收任务的名称、同义词、ID、预期TC映射、数据集、metric或判定规则硬编码进生产source、prompt、routing词表、`DOMAIN_CONFIG`、`CAPABILITY_CONFIG`、selector、writer或validator。
- 不以45个精确任务作为普通开发fixture反复调参；改造阶段只针对九类通用能力、跨领域composition和已存在能力做定向优化，最终再用隔离的evaluation input执行黑盒验收。
- 不新建第二套 `TaskContext`、`ScienceContext`、stage manager、paper runner、artifact registry 或 plugin framework。
- 不让 Adapter 改变 host-side supervisor 的阶段判断和转换所有权。
- 不允许 experiment executor 自行宣布科学阶段完成或进入下一阶段。
- 不改变 `implementation_review -> stage_transition` 的硬阶段顺序。
- 不改变当前五个 experiment-validation scientific stages：
  `stage1_basic_validation -> stage2_real_dataset_validation -> stage3_systematic_tuning -> stage4_research_exploration -> stage5_component_ablation -> completed`。
- 不改变 canonical artifact keys：`metrics_json`、`dataset_manifest_json`、`run_manifest_json`、`report_md`。
- 不改变 paper-stage 的证据冻结、规划、写作、content/PDF review、compile、page-budget 和 publish-gate 所有权。
- 不把 Adapter 配置或 prompt 文本当作实验事实，不把技术运行成功当作科学有效。
- 不预先声称 15 个领域或 45 个任务已经完成；每一项必须按最终验收矩阵逐项提供证据。

## 2.1 45项holdout隔离规则

45项的角色是“改造完成后从用户入口检验系统能否泛化”，不是“告诉系统未来会考什么”。实施者必须遵守：

1. 生产代码和prompt只能认识15个大领域、九类通用TC、通用证据/协议字段及仓库原本已有的合法专业能力；不能认识`BIO-01`等验收ID。
2. 不能增加精确任务名、双语别名、字符串分支、task-specific默认dataset/metric/baseline、专用writer段落或预期输出。
3. D/E阶段只可优化方向性能力，例如结构任务的几何协议Interface、时空任务的future-leakage Interface、形式任务的machine-checker Interface；不能为矩阵每一行写独立Adapter。
4. 最终验收时，45项通过与普通用户相同的入口逐项提交；evaluation matrix/runner必须与production import path隔离，不能为runtime提供提示。
5. code review必须搜索45项任务名、ID及其特有短语在production source/config/prompt中的出现；除文档和隔离evaluation材料外，任何命中都视为潜在测试泄漏并要求逐项解释。
6. 某项失败时，优先修复它揭示的通用TC、Domain Adapter、evidence resolver或shared Module缺陷；禁止增加精确匹配让该项单独通过。

# 3. 架构词汇

为了避免实现过程中概念漂移，本文统一使用以下词汇：

- **Module：** 拥有一组明确职责和内部复杂度的实现单元。例如 routing Module、ExperimentSpec Module、paper evidence packaging Module。
- **Interface：** Module 对外承诺的稳定输入、输出和不变量。`domain_context` 是跨阶段唯一的任务语义 Interface。
- **Seam：** 允许变化被集中注入的位置。Domain Adapter 与 Task Capability Adapter 都位于共享 workflow 后的 Adapter Seam。
- **Adapter：** 把特定领域或任务形态的科学差异翻译为共享 Module 能消费的结构，不拥有共享流程。
- **Depth：** 一个 Module 隐藏的真实复杂度。`domain_context` resolver 应隐藏 routing、兼容读取、组合和快照冻结，而不只是转发字典。
- **Leverage：** 修改一次共享 Module，所有领域和任务都受益。
- **Locality：** 修改一个领域或一种任务能力时，只需改对应 Adapter、资产和测试，不必改共享 workflow。

# 4. 总体架构

```text
用户研究目标
    |
    v
Routing Module / DomainAdapter
    |  只解析一次；生成 immutable routing identity
    v
+---------------------- Canonical Task Context Interface ---------------------+
| domain_context                                                              |
| 1. routing_identity          fresh-run写一次；resume只恢复                  |
| 2. capability_resolution     有版本、有来源；experiment前冻结              |
| 3. stage_snapshots           retrieval/hypothesis/experiment/paper各自拥有  |
| 4. host_validation_projection 只从host truth和canonical artifacts派生       |
+-----------------------------------------------------------------------------+
    |                         |                          |
    v                         v                          v
Domain Adapter          Task Capability Adapter      Legacy Reader
“研究什么”              “怎样执行与评价”             “只读旧值”
    |                         |
    +------------ compose ---+
                 |
                 v
+-------------------------- Shared Agent Plane -------------------------------+
| Librarian -> Generator/Critic/Judge -> Experiment Coordinator/Executor      |
|                                      -> Artifact/Validation Modules          |
|                                      -> Paper Stage Modules                 |
+-----------------------------------------------------------------------------+
                 |
                 v
       Host-side Supervisor + Phase FSM
       独占 implementation review、artifact gate 和 stage transition
                 |
                 v
      canonical artifacts + optional domain artifacts + paper package
```

这里的两个 Adapter 维度不是两条流程：

- Domain Adapter 解释领域专用的科学对象、数据来源、相关性、风险和写作语言。
- Task Capability Adapter 解释跨领域复用的执行形态、协议形态、metric role、validator shape 和 artifact extension。
- shared Agent plane只消费两者组合后的冻结快照和实际artifact，不在caller中写领域`if`。router不能提前填写experiment结果，executor不能写host validation，writer不能把Adapter文本提升为证据。

# 5. 唯一 `domain_context` Interface

## 5.1 第一性原理：不同生命周期的事实不能共用写权限

目标态的`domain_context_v2`是唯一Interface，但“一个字典”不自动等于“一个事实来源”。A0迁移期不会把它混入当前live legacy `domain_context`或任何stage `data`：前者只存在于checkpoint顶层`migration_shadow.domain_context_v2`，后者继续保持原shape并独占production authority。Gate C1激活后才由v2替代legacy Interface。同一目标Interface内部必须按时间和所有权分为四个区域：

| 区域 | 事实类型 | 唯一writer | 可变性与恢复规则 |
|---|---|---|---|
| `routing_identity` | 用户输入派生的领域身份与初始任务描述 | `core/domain_context.py::build_routing_identity()`；fresh router只提供routing facts，旧payload只经Legacy Reader | fresh run写一次；resume原样恢复；不得重新分类；由`identity_hash`覆盖 |
| `capability_resolution` | Domain Adapter与TC Adapter组合结果 | `core/domain_context.py::transition_capability_resolution()`是唯一状态转换writer；Adapter只产生typed candidate facts，spec builder只读最终状态 | A0只能写`capability_resolution_v1/unresolved`占位；A2迁移到稳定schema `capability_resolution_v2`，每次合法变化只递增`revision`并重算hash；experiment开始前冻结 |
| `stage_snapshots` | retrieval、hypothesis、experiment、paper实际消费的配置/契约 | 各阶段现有owner只通过`core/domain_context.py::write_stage_snapshot()`写自己的key | append/replace只允许owner；每个snapshot独立version/hash/provenance；配置变化不改写既有run |
| `host_validation_projection` | 当前host认可的qualified evidence sources、validation types与validated claim types | 现有host-side supervision/artifact-gate路径的projection builder | 只从canonical artifacts、validator summary和host transition truth派生；不是router/executor输入事实；source失配时重建或fail closed |

这四个区域不是四个manager，也不是四套context。它们共享一个`domain_context_v2` envelope，但写权限、freeze point和hash互不混用。schema、normalization、migration、transition validation与canonical hash统一归`core/domain_context.py`；`agents/domain_adapter.py`只拥有catalog、routing cues和专业Adapter配置。删除该核心Module会使规则重新散落到router、workflow、ExperimentSpec、checkpoint和paper，因此它具有足够Depth与Leverage，不是额外manager层。

## 5.2 权威结构

| 字段 | 语义 | owner与不变量 |
|---|---|---|
| `schema_version` | envelope版本，目标为`domain_context_v2` | `core/domain_context.py`写；Legacy Reader按版本迁移；A0只在隔离sidecar中生成，不激活 |
| `activation_state` | 当前run冻结的`legacy/shadow/active`模式记录 | 只由`core/settings.py::AI4SFrameworkConfig.CONTRACT_MODE`在run创建时派生；payload字段不是第二个开关，普通caller不得切换 |
| `routing_identity.domain_key` | 15个top-level key之一或`unknown` | 只表达primary领域；A0 shadow期不替换live legacy `domain/domain_key` |
| `routing_identity.secondary_domain_keys` | 0-N次级领域 | canonical排序/去重；只用于组合、检索与风险合并 |
| `routing_identity.task_descriptor` | 仅从当前用户目标规范化出的初始描述 | 不把后续dataset/metric结果回写进identity；精化后的实验目标属于run-local contract |
| `routing_identity.resolution` | `status/source/legacy_input/reason` | 记录resolved/ambiguous/unknown，不伪造confidence |
| `routing_identity.identity_hash` | immutable identity的canonical hash | checkpoint/fresh-seed/resume一致；mirror不参与独立写入 |
| `capability_resolution.version/revision` | schema版本与状态修订号 | `version`固定为`capability_resolution_v2`；`revision`从0开始，每次非幂等合法transition递增；二者不得复用同一语义 |
| `capability_resolution.status` | `unresolved/candidate/resolved/frozen/unsupported` | A0固定`unresolved`且无TC推断；只有唯一transition writer可改变；缺证据不得伪装candidate/resolved |
| `capability_resolution.primary_capability_key` | 一个主要TC | 每run只有一个；不能按45项名称查答案表 |
| `capability_resolution.auxiliary_capability_keys` | 0-N辅助TC | canonical排序、去重；composition conflict显式记录 |
| `capability_resolution.reason_codes/source_refs/resolver_fingerprint/payload_hash` | 组合依据、resolver/catalog语义与hash | 由typed evidence bundle与registered generic capability驱动；`payload_hash`覆盖除自身外的canonical record；experiment开始后冻结 |
| `stage_snapshots.<stage_key>` | `retrieval/hypothesis/experiment/paper` snapshot record | 统一含`schema_version/status/owner/source_refs/config_fingerprint/payload_hash/payload` |
| `host_validation_projection` | host认可的当前stage、evidence classes、validation level、claim ceiling与source refs | 不属于routing hash；writer只读；projection本身不能替代source artifacts |
| `legacy_projection` | shadow/迁移期的旧key与映射provenance | 只供兼容reader和diff检查；不能参与fresh-run target分类 |

`execution_mode`、source-level evidence records、`evaluation_protocol`、`external_execution_required`和动态`risk_policy`不再由fresh router提前写在envelope顶层。它们属于experiment snapshot中的versioned `run_local_task_contract`；实际qualified sources、validation types与validated claims只存在于host-owned projection。

## 5.3 结构示意

以下只是目标Interface示意，不是当前production schema，也不代表示例任务已经验证：

```json
{
  "schema_version": "domain_context_v2",
  "activation_state": "shadow",
  "routing_identity": {
    "domain_key": "ai4climate",
    "secondary_domain_keys": [],
    "task_descriptor": "spatiotemporal field forecasting",
    "resolution": {
      "status": "resolved",
      "source": "fresh_run_router",
      "legacy_input": "climate_modeling",
      "reason": "broad domain evidence"
    },
    "identity_hash": "sha256:..."
  },
  "capability_resolution": {
    "version": "capability_resolution_v2",
    "revision": 1,
    "status": "candidate",
    "primary_capability_key": "tc5_spatiotemporal_forecasting",
    "auxiliary_capability_keys": [],
    "reason_codes": ["future_horizon_present"],
    "source_refs": ["hypothesis_snapshot:sha256:..."],
    "resolver_fingerprint": "sha256:...",
    "payload_hash": "sha256:..."
  },
  "stage_snapshots": {
    "retrieval": null,
    "hypothesis": null,
    "experiment": null,
    "paper": null
  },
  "host_validation_projection": null,
  "legacy_projection": {
    "domain_key": "climate_modeling"
  }
}
```

## 5.4 run-local task contract

run-local task contract不是45项模板，而是experiment preflight根据冻结routing identity、capability resolution、最终hypothesis、benchmark evidence和可用资产动态构建的科学执行契约。它必须绑定`routing_identity_hash`、`capability_resolution_hash`与`hypothesis_hash`，防止同一contract被复制到另一个任务、hypothesis或capability resolution后仍被误认为有效。`hypothesis_hash`唯一等于`canonical_experiment_payload_hash({"schema_version":"experiment_spec_hypothesis_binding_v1","hypothesis": <normalized ExperimentSpecV2.hypothesis>})`，只负责文本身份。完整snapshot由`core/domain_context.py`唯一拥有的`CapabilityEvidenceBundleV1.hypothesis_snapshot_ref`表达：其`hypothesis_text`必须与normalized文本完全相等，snapshot `payload_hash`必须进入bundle source bindings，snapshot hash与bundle hash再进入capability resolution及contract source refs，并随同行migration envelope持久化/恢复。文本binding hash和snapshot lineage hash职责不同，不能互相冒充；A2b先封闭前者，A2c/A2d封闭后者。

`ExperimentSpecV2`在shadow兼容期仍必须无损投影V1字段。尤其`resume_context.stage_loop`可能保存旧stage history，`stage_runtime_configs`可能描述metric/result字段schema；这些V1 freeform区域不是V2 host truth输入，V2 capability/contract/qualification/transition代码一律不得读取它们。它们与live V1不一致时由outer comparison报告`projection_mismatch`，而不是由reader按保留词删除或改写；真正的host truth仍只能来自canonical artifacts、host supervision state与后续host validation projection。A2新增的domain context和run-local typed records则继续`extra="forbid"`，不得出现result/verdict字段。

目标落点：

- schema：`core/experiment_schema.py`中的`RunLocalTaskContractV2`，随`ExperimentSpecV2`显式版本化；
- builder/normalizer：`core/experiment_spec.py`；`ExperimentExecutionInputBuilder`继续只产生live v1，A2外围preflight在v1已规范化且上游证据齐备后单独构建v2 shadow；
- freeze point：hypothesis和benchmark evidence已存在、experiment execution开始之前；
- persistence：完整contract进入`ExperimentSpecV2`、checkpoint和experiment stage snapshot；`run_manifest_json`记录contract schema version、hash和source refs；
- mutation：executor在shadow期完全看不到v2，active后也只能消费、不能修改；contract状态只允许`ready/blocked/unsupported`：只有capability=`frozen`且全部pre-run条件有效才能`ready`；capability仍为`unresolved/candidate/resolved`或理论支持但缺证据、资产、权限、外部条件时是`blocked`；capability terminal unsupported或当前contract Interface无法表达/验证时才是`unsupported`；
- resume：恢复已冻结contract并校验hash；不能因Adapter配置更新而重新解析；
- paper：通过experiment snapshot/manifest lineage读取，不能从domain字符串重建。

`RunLocalTaskContractV2`至少包含：

- `schema_version/status/status_reason_codes/task_descriptor/routing_identity_hash/capability_resolution_hash/hypothesis_hash/primary_capability_key/auxiliary_capability_keys/execution_mode/evaluation_protocol/risk_policy/external_execution_required/source_refs/payload_hash`；
- `allowed_evidence_classes[]`；
- `selected_evidence_sources[]`，每项含`source_id/evidence_class/role/provenance/lineage_flags/source_refs/source_payload_hash/validator_profile_key/validator_profile_version/payload_hash`；`source_payload_hash`绑定外部source payload，末尾`payload_hash`绑定该selected-source record自身；
- `requested_validation_targets[]`，只表示执行目标，不表示已经验证；
- 唯一`claim_policy`，其内部`maximum_permitted_claim_types[]`只约束计划允许提出的声明类型，不建立第二份顶层truth；
- `external_validation_requirements[]`。

pre-run contract不得写实际`validation_level`、`validation_types`、`qualified_evidence_sources`、`validated_claim_types`、`gate_status`或host verdict，也不得把多种evidence压成单数类别。A2中的evidence class、source role与validator profile只表示pre-run请求；其科学允许集合和qualification语义仍由B0批准后建立。实际metric数值、运行结果、qualified evidence和host verdict只属于canonical artifacts与host state。

contract status与capability字段必须一致：`ready`要求bound capability为`frozen`且primary非空；`blocked`可绑定`unresolved/candidate/resolved/frozen`，primary随实际resolution允许为null但不得伪造；`unsupported`若来自capability terminal unsupported则primary为null，若来自contract Interface缺口则可保留已frozen primary。任何组合不符合该表都由normalizer拒绝。

A2只冻结与状态机直接相关的generic `status_reason_codes`：blocked可用`ambiguous_primary_capability/insufficient_structural_evidence/missing_required_asset/missing_access/external_execution_pending/missing_validator_profile/missing_environment/missing_checker/missing_hardware`；unsupported可用`capability_unsupported/unrepresentable_source_type/unrepresentable_validator_type`；ready必须为空。领域科学qualification reason vocabulary仍归B0，不能借此在A2提前宣告证据合格。

`ExperimentSpecV2`继承现有strict `ExperimentSpec` v1字段，只新增两个load-bearing字段：`domain_context: DomainContextBindingV2`与`run_local_task_contract: RunLocalTaskContractV2`。`DomainContextBindingV2`只保存`schema_version/context_schema_version/context_hash/snapshot`；snapshot继续委托`core/domain_context.py`验证，experiment schema不得复制第二套context状态机。pre-run snapshot必须没有host projection。

所有load-bearing nested对象均为exact strict record，不能用`dict[str, Any]`：

| model | exact fields / types |
|---|---|
| `EvidenceProvenanceRefV2` | `schema_version/origin_type/origin_id/origin_version/access_policy/source_refs/payload_hash`；除refs外均为非空string，refs为sorted unique string list |
| `EvidenceLineageFlagsV2` | `schema_version/is_synthetic/is_simulation/is_deidentified/is_external/contains_sensitive_data/source_refs/payload_hash`；五个flag为nullable boolean，不允许任意nested mapping |
| `SelectedEvidenceSourceV2` | `source_id/evidence_class/role/provenance:EvidenceProvenanceRefV2/lineage_flags:EvidenceLineageFlagsV2/source_refs/source_payload_hash/validator_profile_key/validator_profile_version/payload_hash` |
| `EvaluationProtocolRefV2` | `schema_version/protocol_key/protocol_version/source_refs/payload_hash` |
| `RiskPolicyV2` | `schema_version/policy_key/policy_version/risk_flags/required_controls/source_refs/payload_hash`；三个数组均为sorted unique strings |
| `ClaimPolicyV2` | `schema_version/policy_version/maximum_permitted_claim_types/source_refs/payload_hash` |

这些record的`payload_hash`均覆盖移除自身hash后的完整normalized record；`source_payload_hash`只绑定外部payload，二者不得复用。provenance/lineage/policy任何层出现`validated/qualified/metric_value/result/gate_status/host_verdict/passed/completed`等reserved key均因exact schema拒绝。requested target/外部要求同样不得包含这些字段。A2只验证shape/ref/hash，具体evidence class、role、profile、risk/claim词表的科学允许集合仍归B0。

outer comparison也有唯一strict `ExperimentSpecV2ComparisonV1`：`schema_version/comparison_status/v1_hash/v2_hash/projected_v1_hash/projection_equal/difference_paths/error_codes/payload_hash`；status只允许`equivalent_projection/projection_mismatch/invalid_v2`，difference只记录canonical field paths，不复制payload值或科学结果。V1的`schema_version`收紧为Literal但字段集合与输出shape不变；任何显式空值、未知版本、非字符串或`experiment_spec_v2`进入V1 reader都必须在merge/字段丢弃前拒绝，只有缺失版本的legacy payload继续按V1兼容。

canonical hash固定为UTF-8 JSON、`ensure_ascii=False`、`sort_keys=True`、`separators=(",", ":")`、`allow_nan=False`，再加`sha256:`前缀。set-like数组去重排序；evidence records按`(role, source_id)`、targets按`target_id`、external requirements按`requirement_id`排序。contract hash覆盖移除自身`payload_hash`后的完整normalized contract；spec-v2 hash只属于outer comparison record，不在spec内部复制第二份truth。任何hash mismatch均拒绝，reader不得“修复”为新hash后继续。

comparison派生关系唯一固定为：`v1_hash=hash(strict normalized live V1)`；`v2_hash=hash(strict normalized V2)`；`projected_v1_hash=hash(project_experiment_spec_v2_to_v1(normalized V2))`；`projection_equal=hmac.compare_digest(v1_hash, projected_v1_hash)`；comparison `payload_hash=hash(comparison without payload_hash)`。`equivalent_projection`要求三hash有效、`projection_equal=true`、difference/error为空；`projection_mismatch`要求三hash有效、`projection_equal=false`、`difference_paths`非空；`invalid_v2`要求`v2_hash/projected_v1_hash/projection_equal`显式为`null`、`difference_paths=[]`且`error_codes`非空，绝不对未通过strict normalization的raw V2计算“可信V2 hash”。reader发现任何派生字段矛盾或comparison hash mismatch必须拒绝，不能覆盖修复。

A2b必须为`experiment_spec_hypothesis_binding_v1`保留至少一个手工固定digest fixture，producer与reader共同调用同一helper只能算一致性测试，不能替代独立已知答案测试。

## 5.5 host validation projection

- source of truth继续是现有canonical artifacts、artifact validation summary、implementation review与host transition gate；不搬入router。
- projection builder位于现有host supervision路径，从`experiment_results`、execution stage artifacts、artifact validation与transition truth构建，输出`projection_schema_version/current_stage/gate_status/qualified_evidence_sources[]/validated_claim_types[]/validation_types[]/unmet_external_requirements[]/source_refs/source_hashes/projected_at`。
- `validation_types[]`是可并列的类别集合，不假设简单全序或单一“最高等级”；多来源合并、冲突和降级由B0治理契约定义。新projection必须对应当前stage和source hashes。artifact被判失效时可以降级或fail closed，因此不承诺无条件单调递增。
- checkpoint可缓存projection，但resume必须核对source refs；不一致时从host truth重建，而不是信任缓存。
- paper request冻结其实际读取的projection和source hashes；writer/reviewer不能写回。

## 5.6 migration期的单一事实来源

1. **唯一模式开关：** `core/settings.py::AI4SFrameworkConfig.CONTRACT_MODE`只允许`legacy/shadow/active`。run创建时冻结mode/version到checkpoint；payload中的`activation_state`只是该冻结值的记录，不能反向控制系统。A0只允许context Module检查自身mode/context version，并在任何run副作用前拒绝`active`；完整startup compatibility check必须等ExperimentSpec、evidence和paper真实owner各自导出canonical版本后再组合，组合器不得复制这些版本常量。
2. **A0 shadow期：** live legacy`DOMAIN_KEYWORDS`、`DOMAIN_CONFIG`、prompt labels、matcher输出、顶层`domain/domain_key`和legacy `domain_context`的shape/bytes仍是production authority。v2只写入checkpoint顶层`migration_shadow.domain_context_v2`，不进入stage `data`；`_current_domain_payload()`继续只产生legacy production projection，paper、hypothesis和experiment v1 consumer均看不到shadow。A0 envelope固定为`ai4s_framework_migration_shadow_v1`，其`capability_resolution`固定为`capability_resolution_v1/unresolved`，不做TC分类。
3. **A2兼容建设期：** A2新增`ai4s_framework_migration_shadow_v2` writer和唯一v1→v2 Legacy Reader；v2 reader可迁移A0的v1 unresolved record为`capability_resolution_v2/revision=0/unresolved`，但v1 reader必须明确拒绝v2 envelope，不能在同一个envelope版本下静默扩nested shape。v2 envelope exact keys为`schema_version/contract_record/domain_context_v2/capability_evidence_bundle_v1/capability_candidate_facts_v1/payload_hash`；unresolved legacy迁移时后两项显式为`null`，candidate时两者必须存在且hash/source refs交叉绑定，frozen后保留原bundle/facts供审计而不重算。`domain_context_v2`继续是目标Interface family，内部versioned capability record由其专属tag区分。ExperimentSpecV2 shadow与A3 paper-lineage v2 shadow使用各自独立sidecar，不能塞进strict v1 payload。
4. **激活门：** 所有reader、consumer、ExperimentSpecV2、evidence contracts、paper lineage、run inventory和rollback条件通过后，Gate C1只切换唯一contract mode；各Module不得再有独立activation flag。active时顶层`domain/domain_key`及暂留flat legacy context fields只能由一个projection builder派生。
5. **resume：** run永远按checkpoint冻结的mode/version恢复；active v2 run恢复v2；legacy/shadow run经Legacy Reader恢复或保守重建sidecar，但不重新分类goal，也不允许从instance旧状态补值。全局mode变化不能改变在途run的契约。
6. **malformed与冲突：** 历史legacy context没有由迁移层追认的完整schema；非空且不含`_raw`的dict即使字段不全或含自定义字段也必须原样deep-copy，消费方以安全只读view取缺省值，不得用当前Adapter覆盖旧run truth。非dict、empty、`{"_raw": ...}`及v2 schema/hash失配才不得成为对应authority。恢复时按显式domain、`payload.domain`、`payload.domain_key`的优先级只解析一次legacy domain，live projection与shadow必须共同使用该结果，不能各自保留冲突字段；不从goal重分类。A0接受sidecar前还必须核对其legacy projection与该唯一legacy domain；active状态下nested identity与顶层mirror不一致时fail closed或由builder覆盖mirror并记录错误，绝不能让caller选择其一。

# 6. 两轴 Adapter 模型

## 6.1 Domain Adapter：领域科学语义

最终 top-level catalog 固定为：

| key | 领域 |
|---|---|
| `ai4bio` | AI for Biology |
| `ai4chem` | AI for Chemistry |
| `ai4materials` | AI for Materials Science |
| `ai4physics` | AI for Physics |
| `ai4climate` | AI for Climate / Earth System Science |
| `ai4energy` | AI for Energy |
| `ai4math` | AI for Mathematics |
| `ai4robotics` | AI for Robotics |
| `ai4engineering` | AI for Engineering |
| `ai4medicine` | AI for Medicine |
| `ai4neuroscience` | AI for Neuroscience |
| `ai4astronomy` | AI for Astronomy |
| `ai4geoscience` | AI for Geoscience |
| `ai4ocean` | AI for Ocean Science |
| `ai4agriculture` | AI for Agriculture |
| `unknown` | catalog 外、歧义或解析失败 |

每个 Domain Adapter 只提供以下变化项：

- broad routing cues 与歧义/hard-negative 规则；
- 合法文献来源、检索语言和可选过滤策略；
- 科学对象、相关性、数据 provenance 与 leakage 风险；
- 领域特有的 scientific sufficiency、风险和外部验证约束；
- 图表单位、论文术语、reference story 和 unsupported-term guards。

Domain Adapter 不提供 stage 顺序、executor loop、host transition、canonical path/key 或 paper subflow。

## 6.2 Task Capability Adapter：跨领域执行与评价形态

九类可组合能力覆盖45个后续黑盒验收任务所需的主要执行形态。能力编号是通用架构标识，不是45项的答案表；生产代码不得保存“任务名 -> TC”的精确映射。

| ID / key | 能力族 | 共享执行与评价语义 | 典型任务 |
|---|---|---|---|
| `TC1 / tc1_structure_interaction` | 结构预测、对接与动态集合 | 几何/构象表示、pose/interface/ensemble 协议、结构泄漏与物理可行性检查 | 蛋白复合物、蛋白-配体结构、docking、构象动态 |
| `TC2 / tc2_generative_inverse_design` | 生成设计、逆向设计与候选发现 | 生成/搜索循环、validity、novelty、diversity、多目标、稳定性/可制造性/可合成性 | 分子生成、晶体生成、材料发现 |
| `TC3 / tc3_property_state_prognostics` | 属性预测、状态估计与退化预测 | regression/classification/survival/prognostics、校准、时间外推、单位与误差传播 | 亲和力、SOH、退化、育种性状、碳吸收 |
| `TC4 / tc4_surrogate_operator_digital_twin` | 仿真代理、神经算子与数字孪生 | field/operator mapping、多尺度误差、守恒/约束、速度-精度、fidelity 和闭环更新 | PDE、湍流、气候 emulator、数字孪生、有限元代理 |
| `TC5 / tc5_spatiotemporal_forecasting` | 时空与序列预测、稀有事件 | temporal/spatial split、forecast horizon、future leakage、skill、rare-event calibration、物理一致性 | 天气、海温、地震、产量、退化序列 |
| `TC6 / tc6_multimodal_detection_decoding` | 多模态表征、检测、分类与解码 | modality alignment、subject/entity split、detection/classification/decoding、calibration、缺失模态 | 医学多模态、病理、神经解码、天文检测、病害检测 |
| `TC7 / tc7_inverse_inference_reconstruction` | 科学逆问题、参数推断与重建 | likelihood/posterior/uncertainty、ill-posedness、non-uniqueness、resolution 与 reconstruction fidelity | 宇宙参数、地震反演、地下成像、连接组重建 |
| `TC8 / tc8_formal_reasoning_verification` | 形式推理、证明生成与证明搜索 | formal library、proof state、machine checker、success/timeout、proof validity；不以普通 RMSE 替代 | 定理证明、形式证明生成、神经引导证明搜索 |
| `TC9 / tc9_embodied_interaction_control` | 具身交互、控制、规划与世界模型 | interactive environment、trajectory、policy/world model、success/safety、sim-to-real 和 hardware ceiling | VLA、机器人基础模型、具身世界模型、BCI 控制 |

Task Capability Adapter 应提供：

- 支持的`execution_mode`、`allowed_evidence_classes[]`、source roles与validator profile shapes；
- run-local task contract所需字段和capability readiness；该contract由当前目标、检索证据和可用资产动态解析并冻结，不是预置45项模板；
- benchmark/protocol/split/leakage 结构；
- metric role、direction、unit、aggregation、uncertainty；
- baseline/comparator 类型；
- validator shape、negative controls 和 optional artifacts；
- plot/table role 与 paper reporting checklist。

它不能硬编码某一领域的数据集、论文术语或完成结论。相同能力在不同领域中必须接受 Domain Adapter 的 provenance、risk、scientific sufficiency 和 terminology 约束。

上表中的“典型任务”只帮助人理解九类通用结构，不能复制进production resolver或配置作为名称matcher。`CAPABILITY_CONFIG`只能有九个generic records，每个record只描述`definition_version/task_shape_predicates/execution_contract_profile/evaluation_role_profile/allowed_auxiliary_keys/incompatible_primary_keys/risk_tags`等结构事实。明确禁止`task_ids/task_names/holdout aliases/domain_to_capability/expected_mapping/datasets/metrics/baselines/expected_results/task-specific thresholds/paper_claims`。

### 6.2.1 typed capability evidence与pure resolver

Adapter只导出pure Interface：

```text
resolve_task_capability_candidates(
    evidence_bundle: CapabilityEvidenceBundleV1
) -> CapabilityCandidateFactsV1
```

允许证据及其上限：

- `routing_identity`：`task_descriptor/domain/identity_hash`在A2c初版只作上下文与绑定，不参与TC打分；broad/secondary domain不能单独选TC。未来若要从descriptor提出低强度candidate，必须先新增versioned、hash-bound `routing_feature_assertion_ref`，不得在Adapter中用未持久化文本matcher；
- `hypothesis_snapshot`：必须有schema/version/hash，描述输入、输出、科学对象与推断/干预方向；
- `benchmark_protocol`：只读取`input_regime/output_type/evaluation_protocol`以及split/horizon/modality/operator/inverse/formal/interactive等结构字段；metric名称本身不能反推TC；
- `available_asset_refs`：只决定contract能否`ready`，不能改变primary TC；
- `explicit_user_constraints`：只作hint，必须由结构化证据佐证。

禁止读取45项ID、双语名称/同义词、F2预期映射、paper内容、executor成功文本、host projection、domain→TC固定映射、固定dataset/metric/baseline或配置中的“典型任务”文本。

`CapabilityEvidenceBundleV1`与`CapabilityCandidateFactsV1`是会进入migration envelope/checkpoint的持久化契约，因此唯一schema/normalizer/hash owner是`core/domain_context.py`；`agents/domain_adapter.py`单向import这些contracts，只拥有九类catalog和pure resolver，不能定义第二份schema。bundle是strict exact-key record：`schema_version/routing_identity_ref/hypothesis_snapshot_ref/benchmark_protocol_ref/available_asset_refs/explicit_constraints/source_bindings/payload_hash`；后三类数组允许为空，hypothesis/benchmark缺失用显式`null`表达，不能省略key后猜默认。

各nested record也固定exact shape：

- `routing_identity_ref`：`schema_version/identity_hash/task_descriptor/domain_key/secondary_domain_keys/resolution`；保留完整routing resolution使core可以重算identity hash而不是信任裸hash；domain字段只作兼容与risk，不进入TC选择predicate；
- `hypothesis_snapshot_ref`：`schema_version/snapshot_version/hypothesis_text/structural_features/source_refs/payload_hash`；
- `benchmark_protocol_ref`：`schema_version/protocol_key/protocol_version/input_regime/output_type/structural_features/evaluation_split/forecast_horizon/source_refs/payload_hash`；
- asset ref：`schema_version/asset_key/asset_type/asset_version/status/source_refs/payload_hash`；
- constraint ref：`schema_version/constraint_id/constraint_type/description/required_structural_features/coverage_status/source_refs/payload_hash`；普通constraint使用`coverage_status=not_asserted`且required为空，只有带source/hash的`complete` assertion才能证明结构覆盖完整；resolver不解析description；
- source binding：`source_kind/source_id/source_hash`，必须与对应inline record的hash一一交叉匹配。

`structural_features`只能取九类TC共享的版本化结构词表，不含任务名、领域名、dataset、metric或baseline。所有record/array canonical排序去重，bundle hash覆盖移除自身hash后的完整normalized record；resolver开始前重算routing identity与所有inline source hash，unknown/missing/empty required、duplicate identity、binding缺失/多余或hash mismatch全部fail closed。normalizer只把exact dict交给resolver，resolver不得读取caller原dict中的额外字段。只有goal/hypothesis文本且无benchmark结构佐证的bundle最多得到candidate。

`CapabilityCandidateFactsV1`固定含`schema_version/proposal_status/primary_capability_key/auxiliary_capability_keys/reason_codes/source_refs/capability_source_bindings/catalog_version/catalog_fingerprint/payload_hash`。typed capability binding exact=`capability_key/source_kind/source_id/source_hash/structural_features`；feature集合必须是对应bundle inline source record的子集，每个primary/auxiliary恰有一项binding，composition中各binding至少有一个不被其他能力占用的独立结构feature，因此0-N composition不要求0-N个整record hash。`proposal_status`只允许`candidate/ambiguous/insufficient/unsupported`。`candidate`要求primary非空；`ambiguous/insufficient/unsupported`要求primary为null、auxiliary与bindings为空并有对应reason codes。Adapter resolver只消费core已经normalized的exact bundle，输出facts后必须再经core normalizer验证，不能让core反向import Adapter。互斥候选平票必须是`ambiguous`，不能用静态priority或catalog顺序破平票；auxiliary只表示有独立结构feature证据的真实composition。`ambiguous/insufficient`是可补证据的非terminal facts，不能触发`mark_unsupported`；它们通过同一个atomic transition记录bundle/facts但保持capability unresolved，preflight用contract `blocked`+`status_reason_codes`表达本轮不能继续。九类无匹配默认也是`insufficient`；只有typed `coverage_status=complete`正面证明required结构已完整覆盖且仍无registered definition时才可`unsupported/no_registered_generic_capability`。

Adapter拥有canonical catalog snapshot/fingerprint，top-level exact=`schema_version/catalog_version/resolver_version/structural_feature_vocabulary_version/definitions/catalog_fingerprint`，fingerprint覆盖前五项；`task_shape_predicates`只使用`required_clauses`（OR-of-AND）、`supporting_features`与`forbidden_features`，不得含静态priority。`core/domain_context.py`不反向import Adapter。transition调用显式传只读catalog snapshot，core重算fingerprint并校验registered keys，只持久化fingerprint与refs；candidate resume按已存catalog version从不可变version registry读取原snapshot，版本缺失或fingerprint不符即fail closed；frozen resume不读取current default。依赖方向固定为`agents/domain_adapter.py -> core/domain_context.py contracts`，绝不反向，避免循环依赖和第二份key表。

### 6.2.2 唯一transition writer与状态图

唯一写Interface采用operation而不是caller可任意提交完整next dict。为避免context与outer bundle/facts变成两个非原子writer，public transition消费并返回完整v2 migration envelope：

```text
transition_capability_resolution(
    migration_shadow_v2,
    *,
    operation=record_assessment|propose_candidate|refine_candidate|resolve|freeze|mark_unsupported,
    evidence_bundle,
    candidate_facts,
    caller_role,
    expected_identity_hash,
    expected_resolution_hash,
    expected_envelope_hash,
    catalog_snapshot,
)
```

合法状态图：

```text
unresolved  -> unresolved assessment | candidate | unsupported
candidate   -> candidate | resolved | unsupported
resolved    -> frozen | unsupported
frozen      -> frozen only when exact idempotent
unsupported -> unsupported only when exact idempotent
```

`unresolved -> unresolved assessment`只允许原子记录ambiguous/insufficient bundle+facts并递增revision，不得写primary；`candidate -> candidate`只能增加/精化证据并递增revision；`resolved -> unsupported`只用于freeze前发现能力冲突或定义失效。资产、数据、validator、environment、checker或hardware在已注册Interface下暂时缺失时不得把capability改成unsupported，`RunLocalTaskContractV2`必须记录`blocked`；只有当前contract Interface无法表达/验证所需source或validator类型时才记录`unsupported`。

capability terminal `unsupported`只允许在typed `coverage_status=complete`正面结构证据证明required shape已完整覆盖但没有registered generic capability可表达任务，或catalog definition发生可复现冲突时写入；`reason_codes`至少含受控`no_registered_generic_capability`或`capability_definition_conflict`之一。没有complete coverage assertion的九类无匹配只能是`insufficient_structural_evidence`；`ambiguous_primary_capability`、dataset/benchmark/validator/权限/environment/checker/hardware暂缺均不得进入terminal unsupported。

实际writer role只允许：

| caller role | 权限 |
|---|---|
| `capability_candidate_builder` | `workflows/discovery_loop.py::DiscoveryWorkflow._build_capability_candidate_shadow()`；final hypothesis/benchmark snapshot齐备后构建bundle、调用pure resolver并执行`unresolved -> candidate`/`candidate -> candidate`；不能resolve/freeze |
| `experiment_preflight` | `agents/experiment_coordinator.py::ExperimentCoordinator._prepare_experiment_preflight_shadow()`，由`run_discovery_experiment()`在进入backend/executor前调用；验证candidate envelope并执行`unresolved/candidate -> unsupported`、`candidate -> resolved`、`resolved -> frozen/unsupported` |

Coordinator的命名preflight helper只编排core transition/contract builder，不自行解释TC；其余Coordinator路径只透传冻结facts。Codex在规范V1已产出后只调用core builder构建V2 spec sidecar；spec builder、checkpoint/resume、executor、paper、validator、host projection均不做capability transition。`caller_role`只是治理断言，不是安全凭据；A2c inventory必须为零production caller，A2d完成后必须恰有上述两个production call sites。

resolve至少要求hypothesis snapshot与benchmark protocol给出一致结构、source hash可验证且text-only candidate不能直接resolve。freeze不得更换primary/auxiliary，必须沿用candidate阶段catalog/resolver fingerprint与identity/source hashes。candidate resume沿用原catalog snapshot；frozen resume永不按当前config重算；任一identity/resolution/source/catalog hash漂移均fail closed。

## 6.3 组合规则

1. 每个run必须有且只有一个primary domain；capability在routing期可以是`unresolved/candidate`，只有来源充分并在experiment preflight冻结后才要求恰有一个primary capability。证据暂时不足或歧义时保持`unresolved/candidate`并让本轮contract=`blocked`；只有正面证明九类registered capability无法表达或catalog definition冲突时才进入terminal`unsupported`，不能用未定义的`generic`状态绕过schema。
2. `secondary_domain_keys`只表示真实跨领域语义，不意味着复制执行或同时启动多个 workflow。
3. `auxiliary_capability_keys`只在任务确实需要多种执行形态时加入。例如气候 emulator 可由 TC4 主导、TC5 辅助；机器人 VLA 可由 TC9 主导、TC6 辅助。
4. 解析顺序为：用户目标 -> immutable routing identity -> retrieval/hypothesis evidence -> capability resolution -> run-local task contract -> stage snapshots。fresh router不能提前伪造dataset、metric、validation或host truth。
5. 冲突规则取更保守者：更严格的数据许可/隐私/安全规则、更低的验证结论上限、更完整的 leakage/uncertainty 要求。
6. 一个 capability已识别但当前run缺少已注册资产、访问权或外部完成条件时，capability本身保持`frozen`且run-local contract为`blocked`；只有contract Interface不能表达/验证所需执行形态时contract才是`unsupported`。不得回退到其他领域已完成的能力，也不得使用未定义的`partial` capability状态。
7. 组合不得在 `discovery_loop.py`、stage FSM、paper runner 等共享 caller 中新增领域或任务 `if`；差异必须停留在 Adapter Seam 和可审计配置内。

# 7. 共享 Agent 与 Module 职责

| Agent / Module | 继续拥有 | 不得拥有 |
|---|---|---|
| Routing Module / `DomainAdapter` | catalog、routing cues、Legacy key到broad routing facts、初始capability candidate inputs | 拥有跨生命周期schema transition、提前填写实验契约、执行实验、判定阶段通过、生成实验数值或host projection |
| `core/domain_context.py` | v2 schema、Legacy migration、owner/transition validation、stage snapshot write、canonical serialization/hash、自身mode/context-version兼容检查 | 领域catalog、prompt、dataset/metric策略、其他Module版本常量、整套framework startup结论、执行结果、host判断 |
| Librarian | 使用显式 retrieval snapshot 检索、去重、排序、记录来源 | 覆盖已解析 domain、凭关键词宣布任务完成 |
| Generator / Critic / Judge | 使用 hypothesis snapshot 和真实文献提出、批判、选择假设 | 重分类领域、借用不相容 benchmark、伪造引用 |
| Experiment contract Module | 根据冻结上游evidence构建/version/hash `RunLocalTaskContractV2`与`ExperimentSpecV2` | 执行实验、改变host truth、按holdout名称查表 |
| Experiment Coordinator / Executor | 按冻结ExperimentSpec规划、执行、修复、报告当前execution unit | 改写task contract、自批implementation review、自行stage transition、生成validated claims/types |
| Host-side Supervisor | 当前subflow、implementation review、artifact gate、stage transition、阶段退出、validation projection owner | 伪造缺失artifact、把executor声明当作通过证据、改写routing identity |
| Phase FSM | 记录和校验 `implementation_review -> stage_transition` 顺序 | 独立做科学判断、记录 repair intent 为 hard phase |
| Artifact / Validation Modules | schema、lineage、deterministic validation、domain/capability validator dispatch | 从文件名猜 canonical key、用技术成功替代科学有效 |
| Paper Stage Modules | evidence freeze、planning、writer/reviewer、compile/page/publish gate | 用 Adapter 文本替代 measured evidence、写出高于验证等级的结论 |

# 8. 五阶段实验模型在不同证据形态中的统一解释

五个scientific stages保持不变。当前dedicated design与实现仍要求Stage 1/2使用real non-synthetic dataset；在治理文档、stage contracts、manifest contracts和artifact validator完成同批对齐之前，该规则仍是当前truth，任何Adapter都不能绕过。

目标不是取消真实性检查，而是把“real dataset二分”深化为host-owned `EvidenceQualification` Interface：证据必须真实存在、可追溯、任务相符，并由当前TC的validator profile判定。经批准完成contract reconciliation后，目标stage语义如下：

| Stage | 共享目的 | 各任务允许的具体化 |
|---|---|---|
| Stage 1 | 最小可运行、可检查的验证切片 | 小型、真实存在、可追溯且task-qualified的evidence substrate；proxy/toy/mock只能辅助调试，不能单独作为exit evidence |
| Stage 2 | 真实、可追溯、任务相符且hypothesis-faithful的证据路径 | observational/experimental dataset、validated simulation、versioned formal library+checker、deidentified records、versioned interactive environment等；具体允许项由contract与host validator决定 |
| Stage 3 | 在 Stage 2 已冻结的真实路径上系统调优 | 不得悄悄改变架构、科学 claim、split 或 evidence class |
| Stage 4 | 超越纯调参的研究探索 | 新机制、新设定、泛化/鲁棒性/不确定性探索，但仍服从run-local task contract和风险限制 |
| Stage 5 | 在既定数据与协议上的受控消融 | 组件、机制、约束或信息源消融；保持可比数据、split、metric 和评价条件 |

`implementation_review`判断方法、假设和当前 stage 是否一致；deterministic artifact validation判断必需 artifacts 和信号是否满足 gate；`stage_transition`由 host 明确授权。三者不能合并为 executor 的“完成”文本。

# 9. 多来源证据、验证类型与论文声明

## 9.1 source-level EvidenceQualification

完成专门contract reconciliation后，run-local contract的`allowed_evidence_classes[]`与`selected_evidence_sources[]`至少允许表达：

- `observational_dataset`
- `experimental_dataset`
- `public_benchmark`
- `validated_simulation`
- `formal_library`
- `machine_checked_proof`
- `deidentified_clinical_records`
- `interactive_environment`
- `robot_hardware_trajectory`
- `external_lab_or_field_measurement`

每个selected source是独立strict record，字段为`source_id/evidence_class/role/provenance/lineage_flags/source_refs/source_payload_hash/validator_profile_key/validator_profile_version/payload_hash`，nested exact shapes服从5.4。具体任务可以组合多个来源。`is_synthetic=true/false`继续作为lineage事实保留，但不能单独决定task qualification：经版本化且经过规定验证的仿真、形式库和交互环境可能是某类任务的合法主要证据；反过来，真实来源的数据也可能因泄漏、错误split或不相关cohort而无效。任何新class必须先更新dedicated design和host-owned contracts，不能只改Adapter或writer。

## 9.2 requested targets与actual validation types分离

pre-run task contract只能声明`requested_validation_targets[]`、`claim_policy`和`external_validation_requirements[]`。它们表达计划与允许范围，不是“实际完成到哪里”。

运行后的host projection可输出的`validation_types[]`包括`computationally_validated`、`simulation_validated`、`retrospectively_validated`、`formally_verified`、`hardware_validated`、`experimentally_validated`、`clinically_validated`等。它们不是简单全序；例如formal和clinical属于不同维度，不能求一个虚假的最高等级。projection还必须给出`qualified_evidence_sources[]`、`validated_claim_types[]`、`unmet_external_requirements[]`与source hashes。

## 9.3 声明规则

- 只有实际artifact、deterministic validator和host gate能生成新的`host_validation_projection`；router/executor/writer不能更新qualified sources、validation types或validated claims。
- writer 必须读取validated claim types、validation types、外部验证缺口和task-specific limits，不能把pre-run requested target当成已验证事实。
- 计算模拟结果不能写成实验室验证；回顾性临床数据不能写成前瞻性临床有效；机器人仿真不能写成真实硬件成功；生成候选不能写成已合成或已发现新材料；未被 proof checker 接受的文本不能写成形式证明成功。
- 外部执行尚未完成时，允许输出可复现的计算结果、候选、协议和明确限制，但最终验收状态必须保留相应 ceiling。

# 10. Artifact Interface

## 10.1 canonical artifacts 不变

所有领域和任务继续使用：

- `metrics_json`
- `dataset_manifest_json`
- `run_manifest_json`
- `report_md`

validator-facing 逻辑必须使用 canonical keys，不能用 `metrics.json`、`report.md` 等文件名替代。

## 10.2 可选领域 artifact

不同能力可以产生额外artifact，但必须通过统一`optional_artifact_refs` extension contract由`run_manifest_json`引用，并服从同一lineage与host gate。每个引用至少包含`artifact_key/artifact_type/schema_version/path/hash/source_stage/producer/validator_profile/status`；不得让TC自行发明validator-facing顶层key：

- 结构/生成任务：prediction structures、pose/ensemble、generated candidate set；
- 仿真/数字孪生：simulation configuration、field output、solver/fidelity record；
- 形式推理：proof script、proof state trace、checker output；
- 具身交互：trajectory、policy/world-model checkpoint reference、safety event report；
- 医疗/敏感数据：privacy/deidentification/access report；
- 外部实验：protocol、sample/measurement manifest、external validation report。

可选artifact不能改名或替代canonical artifacts，也不能仅凭存在就触发scientific completion。其schema、version、hash和validator profile必须由run-local task contract声明，host-owned validator确认；未知artifact type默认不可用于stage exit或论文claim。

# 11. 失败、歧义、跨领域与恢复

| 情形 | 必须行为 | 禁止行为 |
|---|---|---|
| catalog 外任务 | `domain_key=unknown`，generic retrieval/hypothesis 可继续，experiment 无能力时 fail honestly | 选择 catalog 第一项或 protein 默认 |
| 领域证据并列 | `resolution.status=ambiguous`，保留原因和候选 | 用列表顺序打破并列 |
| 跨领域任务 | 一个 primary domain、0-N secondary domains；一个 primary capability、0-N auxiliary capabilities | 启动多条 workflow 或复制 artifacts |
| capability证据暂时不足或多个primary歧义 | 保持`unresolved`或已有`candidate`；本轮contract=`blocked`并记录`insufficient_structural_evidence/ambiguous_primary_capability` | 写入terminal unsupported、用列表顺序消歧或伪造resolved |
| 正面结构证据证明九类通用结构均无法表达，或catalog definition冲突 | `capability_resolution.status=unsupported`并记录`no_registered_generic_capability/capability_definition_conflict`与source refs | 把普通证据不足当永久不支持，或借用相邻能力 |
| capability已识别且Interface已注册，但当前run执行资产/权限/外部完成未就绪 | capability保持resolved/frozen；`RunLocalTaskContractV2.status=blocked`并给出缺失数据、协议、validator或外部执行条件 | 把暂时短缺改写成能力识别失败，或借用相邻领域dataset/metric伪装支持 |
| capability已识别，但当前contract Interface无法表达或验证所需source/validator类型 | capability保持resolved/frozen；`RunLocalTaskContractV2.status=unsupported`并记录缺失Interface与source refs | 伪造ready或用`blocked`掩盖架构能力缺口 |
| resume | 恢复routing identity、frozen capability、stage snapshots和task-contract hash；host projection核对source后恢复/重建 | 重新分类、重解析frozen contract或读取可变instance旧状态 |
| Adapter 配置变化 | 新 run 使用新配置；进行中的 run 继续使用 hash-covered snapshot | 静默改写既有 run 的科学语义 |
| executor 技术成功 | 记录运行结果，交给 implementation review 和 artifact gate | 自动设置 scientific useful 或 stage complete |

# 12. 论文写作与审查约束

paper-stage 保持一套共享 Module。它需要同时读取：

1. canonical experiment artifacts 与 lineage；
2. 冻结的 `domain_context`及 Adapter snapshots；
3. host验证的`validation_types[]`、`validated_claim_types[]`、unmet external requirements 与 unresolved limitations；
4. task-specific metric roles、units、cohort/split 和 negative controls。

Adapter 只负责专业表达，不负责制造事实：

- `paper_adapter`可以提供术语、图表标签、section guidance、reference story 和 unsupported-term guards。
- writer 不得根据领域标签填入固定数值、固定数据集、固定 baseline 或固定结论。
- content review 必须阻止 packet 未支持的专业术语和过度验证措辞。
- PDF review、compile、page-budget 和 publish gate 不因领域而分叉。
- 45 个holdout任务的最终paper验收必须至少证明：方法与假设一致、数据和protocol可追溯、结果与artifact一致、限制和验证等级准确、无跨领域术语泄漏；验收输入只能通过正常用户入口进入系统。

# 13. 目录与实现策略

## 13.1 第一阶段保持现有 owner

- A0新增`core/domain_context.py`作为目标context schema、Legacy migration、transition validation、owner check和canonical hash的唯一Module；它不拥有catalog、prompt或科学策略。
- A0期间`agents/domain_adapter.py`中的live `DOMAIN_KEYWORDS`、`DOMAIN_CONFIG`、prompt labels、matcher和production返回值完全不变；新增target catalog只用于构建隔离routing shadow。九类`CAPABILITY_CONFIG`和TC candidate resolver移至A2，A0只写unresolved占位。
- A0的shadow只进入checkpoint顶层`migration_shadow.domain_context_v2`；legacy production `domain_context`、stage `data`、experiment results与paper request/hash完全不变。
- activation完成后，`DOMAIN_CONFIG`才最终只保存15个top-level domain元数据和`unknown`；该变化不属于A0。
- `CAPABILITY_CONFIG`恰好保存九类通用Task Capability Adapter结构定义；不得保存当前仓库任务实例、45项精确task entries、名称/alias答案表、domain→TC、dataset、metric、baseline、阈值或paper claim。
- `LEGACY_DOMAIN_KEY_MAP`只供旧 checkpoint/input reader 使用；不得参与 fresh-run 分类。
- 已有 hypothesis pack、benchmark profile、dataset selector、validator 和 paper Adapter Seam 优先深化，不先造 15 个空文件。

## 13.2 何时拆分文件

只有在至少两个非 protein Adapter 已有真实实现，并且满足以下任一证据时，才提出文件拆分：

- 单个配置文件修改经常跨越不相关领域，明显破坏 Locality；
- 两个以上 Adapter 出现可证明的重复，抽取后能形成有 Depth 的 Module；
- 删除某领域 Adapter 时无法只删除该领域复杂度；
- 测试和 ownership 已能清楚界定拆分后的 Interface。

拆分需要独立文件级计划和用户批准；不能在 A0 预生成 15 个 domain-pack 文件或 45 个 task 文件。

# 14. 分阶段激活门

| 阶段 | 目标 | 激活限制 |
|---|---|---|
| A0 | 物理隔离的v2 routing-identity sidecar、Legacy Reader、malformed fail-safe、checkpoint/fresh-seed/resume | 真正shadow：live `domain_context`与paper request/hash零差异；partial legacy原样恢复；active在副作用前拒绝；context只声明自身版本；capability固定unresolved；单一contract mode与唯一context Module就位；可删除、可暂停、可回滚 |
| A1 | single routing owner与literature显式输入 | 保持legacy label语义；只消除二次覆盖/state leak |
| A2 | `ExperimentSpecV2`、capability transition和run-local task contract shadow | 四个停止点：A2a opaque outer wire；A2b strict schema/version/hash；A2c generic capability/contract；A2d live propagation。v1继续production，executor不见shadow；每个子批独立review后再进入下一批 |
| A3 | paper context/snapshot/manifest v2 shadow lineage与host projection reader | routing/experiment/host truth分源；B1b前projection为`unavailable_shadow`且不改变production paper gate；writer仍不读取未激活shadow |
| A4 | exact-key consumer与versioned memory migration | 覆盖Generator/Critic/Judge/HypothesisValidator/benchmark/memory/workflow；所有新consumer默认dormant |
| B0 | evidence-contract治理冻结 | 先修订dedicated experiment design；未经单独批准不改host gate |
| B1 | stage/manifest/writer/runtime/artifact contracts一致实现EvidenceQualification | 保持五stage、hard phases、host ownership和canonical keys；新evidence不能冒充更高验证类型 |
| B2 | 删除通用路径中的protein/data/metric/writer泄漏 | 保留显式protein正控；无全局字符串替换 |
| C | prompt 与稳定 Interface 对齐 | 单独批准；不用外部 API 证明 |
| Gate C1 | 原子激活v2 identity、15+unknown catalog、ExperimentSpecV2及已对齐contracts | 只切换`AI4SFrameworkConfig.CONTRACT_MODE`一处；startup兼容检查、run-frozen mode、在途run inventory、mixed-version拒绝与rollback完成条件全部通过 |
| D | AI4Bio、AI4Materials、AI4Climate 代表任务验证共享框架 | 三种数据/实验形态不得迫使 workflow 增加领域 `if` |
| E | 其余 12 领域按能力复用分波次补齐 | 用领域无关/任务名无关的开发探针定向优化九类TC、Domain Adapter与动态task-contract能力，不写45项答案 |
| F0 | evaluation-only harness与production import isolation | harness位于production import graph之外；result schema、no-import/no-answer-map测试通过 |
| F | 15领域、45 holdout任务最终验收 | 45项从正常入口做黑盒运行；每一行有真实测试、artifact、实验和论文证据，任何未完成行保持open |

# 15. 实施期间的防偏移流程

每个实施批次必须执行以下顺序：

1. 先读本文和配套文件级改造单，确认本批目标、源文件、测试文件、禁止项和完成门。
2. 读取当前真实代码、测试、配置和调用关系；旧文档中的行号只作定位线索，不作当前事实。
3. 在改造单中记录“计划文件”，不得在未说明的情况下扩大范围。
4. 实施最小 diff；若发现共享 Interface 缺陷，先停下更新文件级计划，不在领域 Adapter 中绕过。
5. 先运行最小可证明的测试，再根据共享面扩大回归；真实数据、训练、外部 API 或硬件执行必须获得相应授权。
6. 对照本文逐项检查不变量：单一 context、无平行 workflow、host ownership、hard-phase order、canonical keys、paper subflow、evidence ceiling。
7. 把“实际改动文件、命令、结果、残余风险、下一门”写入改造单实施记录；本文不写运行日志。
8. 由独立 code review 对照真实代码和两份文档进行对抗式审查；存在 P0/P1 或范围性缺口时不得进入下一批。

# 16. 架构符合性检查表

每个批次结束时必须回答：

- [ ] 是否仍只有一个 fresh-run routing owner？
- [ ] 是否只有`core/domain_context.py`能迁移/规范化context、转换capability状态、写stage snapshot和计算canonical hash？
- [ ] 是否只有`AI4SFrameworkConfig.CONTRACT_MODE`能激活契约，且每个run冻结mode/version、mixed version fail closed？
- [ ] 是否仍只有一个`domain_context` Interface，且routing identity、stage snapshots、host projection的writer互不越权？
- [ ] shadow期是否仍由legacy live fields独占production authority；active期顶层镜像是否完全派生？
- [ ] `domain_key`是否只表达 15 个大领域，primary/auxiliary capability 是否独立？
- [ ] Domain Adapter 与 Task Capability Adapter 是否只通过同一 Seam 组合？
- [ ] 是否没有为某领域或某任务复制 workflow、executor、supervisor、phase FSM 或 paper runner？
- [ ] resume 是否恢复冻结 context，而不是重新推断？
- [ ] unknown/ambiguous/unsupported 是否 fail honestly，且不回退 protein 或相邻领域？
- [ ] 五阶段、`implementation_review -> stage_transition`和 host ownership 是否保持不变？
- [ ] canonical artifact keys、lineage/hash 和 stage-owned evidence 是否保持不变？
- [ ] 合法simulation/formal/interactive/multi-source evidence是否按source-level provenance与validator profile判断，而非被单一synthetic标志误杀？
- [ ] pre-run contract是否只含requested validation targets与claim policy，没有伪造实际validation level？
- [ ] writer的结论是否来自source-hash匹配的host validation projection，且只使用validated claim types？
- [ ] 新能力是否改善 Locality，并保留共享 Module 的 Leverage？
- [ ] 配套改造单中的计划文件、实际文件、测试结果和残余风险是否已更新？
- [ ] 45项是否只存在于文档/隔离evaluation输入，而没有进入production source、prompt、config、selector或validator？
- [ ] 45项最终验收矩阵中对应行是否只按真实黑盒运行证据升级？

# 17. 尚待实施时冻结的决策

以下决策不能由实现者静默决定：

1. **schema version（已冻结）：** `domain_context_v2`是目标Interface family，A0 nested capability为`capability_resolution_v1/unresolved`并由`ai4s_framework_migration_shadow_v1`承载；A2 canonical nested capability为固定schema `capability_resolution_v2`+递增`revision`，由`ai4s_framework_migration_shadow_v2`承载。A2提供唯一v1→v2 Legacy Reader，所有v1 reader明确拒绝v2 envelope/spec，不能在同一版本下静默扩shape或把v2降回v1。`experiment_spec_v2`只在strict v1 execution package之外构建sidecar；Gate C1前production仍写/执行legacy/v1。
2. **运行时reference asset：** 具体dataset、benchmark、baseline、metric、split、许可、算力与external validation ceiling由当前目标、检索结果和可用资产动态形成run-local task contract并冻结；D/E只优化这一通用解析能力，不为45项预填答案。
3. **Adapter 文件拆分：** pilot 出现真实 Locality 问题后再决定，A0 不创建 15/45 个空壳文件。
4. **L4 完成口径：** 配套改造单已将45个任务全部列为外部holdout验收项；领域不能用单个reference task代替其余两项。允许分批测试，但只有45行通过正常入口、无task-specific hardcode并满足各自验收条件后，才能宣称“15领域最终验收完成”。
5. **activation/rollback（已冻结）：** 唯一开关是`AI4SFrameworkConfig.CONTRACT_MODE=legacy|shadow|active`，run创建时冻结。A0必须完全可删除且不要求数据重写：旧代码忽略或prune sidecar后仍可读取未变的legacy context。A2 shadow不产生production v2在途状态。Gate C1激活后若需回滚，先停止新run，按inventory处理/归档v2在途run，startup检查确认无mixed version，再把唯一mode恢复为legacy；不承诺旧代码直接读取v2。
6. **evidence governance（待单独批准）：** 在B0完成dedicated design修订前，当前real non-synthetic gate保持权威；不得提前让formal/simulation/interactive绕过host validator。

# 18. 文档治理

- 本文只保存长期目标架构、不变量和防偏移检查表。
- 文件级动作、批次状态、实际变更、命令输出和残余风险写入配套改造单。
- 当前实现行为以真实代码和测试为准；本文与实现不一致时，先把差异记录为待改造项，不能把目标设计误报为已实现事实。
- 稳定治理仍以仓库 `AGENTS.md`及专门 design docs 为更高优先级；本文不得覆盖它们。
- 每次修改本文或改造单，都必须保留“目标设计”和“当前事实”的明确区分。
