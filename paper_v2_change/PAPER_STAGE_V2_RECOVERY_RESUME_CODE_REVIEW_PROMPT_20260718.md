# paper_stage_v2 deterministic normalization recovery：第八轮修订后的最终实施前对抗式审查 Prompt

你是一名对现有 Python 仓库做 adversarial code/design review 的资深工程师。请基于真实代码、测试和运行产物，审查下面这份最终文件级改造单是否已经达到 `IMPLEMENTATION_READY`，而不是根据文档自述直接批准。

审查对象：

`paper_v2_change/PAPER_STAGE_V2_RECOVERY_RESUME_FILE_LEVEL_PLAN_20260718.md`

状态声明必须严格区分：

```text
plan: IMPLEMENTATION_READY（待你验证）
implementation: NOT_STARTED
feature: NOT_LANDED
full automatic paper recovery: NOT_IMPLEMENTED
```

不要因为生产代码尚未实施就把“计划是否可实施”和“功能是否 landed”混为一谈；也不要把一份设计文档误判为功能已经完成。

## 一、审查边界

请先读真实代码，至少包括：

- `core/paper_stage_v2/runner.py`
- `core/paper_stage_v2/codex_draft.py`
- `core/paper_stage_v2/status.py`
- `core/paper_stage_v2/contracts.py`
- `core/paper_stage_v2/paths.py`
- `core/paper_stage_v2/review_blocked_patch.py`
- `core/atomic_persistence.py`
- `core/stage_io_schema.py`
- `core/checkpoint.py`
- `core/paper_stage_v2/__init__.py`
- `core/paper_stage_v2/input_builder.py`
- `agents/experiment_coordinator.py`
- `workflows/discovery_loop.py`
- `tests/test_paper_stage_v2_runner.py`
- `tests/test_discovery_multimodal_only_paper_pipeline.py`

如存在，请只读检查 preserved run：

`results/paper_multimodal_v2/protein_structure_20260508_015337`

禁止：

- 修改仓库或 preserved run；
- 运行 `python main.py`、完整 paper stage；
- 调用 writer/VLM/image/LLM/付费 API；
- 仅凭搜索命中或计划文字下结论；
- 建议新建 manager/package/database/queue，除非能证明现有 seam 无法承载且给出最小反例。

可以运行：`pytest --collect-only`、精确 mocked/offline tests、`py_compile`、只读 hash/replay。

## 二、必须验证的当前事实

请独立确认或推翻：

1. `resume_paper_stage_v2_from_subflow()` 已存在并导出，normalization 分支可停在其 boundary。
2. 当前 `resolve_follow_up_resume_policy()` 会把显式 `start_stage=paper` 覆盖为 checkpoint follow-up experiment stage；preserved checkpoint实算是否为 `stage5_component_ablation`。
3. 当前 `run()` 是否在 sandbox/pre-execution snapshot/`run_discovery_experiment()` 之后才进入 paper caller。
4. fresh 当前在共享 guard 之前开始 cleanup；resume 当前在完整 preflight 前 invalidate/persist。
5. `run_writer_normalization_hydration()` 当前先 cleanup 再验证。
6. `_materialize_writer_normalization_outputs()` 当前连续写四个文件，只有单文件原子性。
7. grounding/record/bundle payload 内嵌 canonical paths，把整个 paths dict改成 candidate paths会污染语义。
8. preserved frozen request/snapshot SHA是否自洽，但 checkpoint/remerge与 frozen `experiment_results` SHA/shape不同。
9. preserved `stage_request.json` 是否没有 `paper_stage_impl`，而 snapshot/status/ledger/IO是否有。
10. current status/result没有 authoritative machine-readable recovery object。
11. workflow 对 `success=false` 默认打印普通 failure/scaffold。
12. paper checkpoint schema允许 additive properties，真实 `ExperimentCheckpoint` 是否确实 round-trip保留它们。
13. preserved run当前四个 canonical normalization outputs是否不存在；若不存在，它不能证明 rollback preservation。
14. `atomic_write_json()` 是否会先完成 `os.replace()`，再由调用方做 readback；因此 completed status 的“写失败”是否可能已经改变 canonical status。
15. early paper re-entry 当前是否通过 `build_experiment_checkpoint_payload()` 重建 payload，再由 `save_checkpoint()` 整体覆盖；用 preserved 79-key data 和 stable identity + 空 results 实测是否只剩 19 keys。
16. citation/content 等 status summary 当前是否只根据物理文件存在读取 verdict；fresh normalization 的 catch 是否同时包住 bundle materialization 与真正 normalization action。
17. 改造单第四版是否只在持久 `last_attempt` 内定义 `result_code`，因而无法合法表达 reservation前的 preflight/downgrade/contention decision。
18. `save_checkpoint()` 是否先调用 `validate_stage_payload()`，再用普通 `open("w") + json.dump()`整体覆盖；schema normalization是否会coerce已知字段。
19. `_run_multimodal_only_paper_stage()` 当前是否把result normalization、stdout、memory finding和checkpoint persistence集中在 `11963-12071`，但没有供early resume复用的private finalization seam。
20. 第四版计划是否直到outputs commit后的publication阶段才保存manifest/IO/ledger旧内容，因而可能在唯一normalization attempt完成后才发现旧control不可读/不可备份。
21. `atomic_replace(source,destination)`是否直接执行`os.replace`，成功后source path消失；因此唯一backup不能同时充当replace source和restore-failure保留材料。
22. runner paper-project guard是否在runner返回时结束，而host checkpoint mirror在workflow finalizer中随后保存；另一个host能否在T0捕获与save之间更新checkpoint。
23. 当前workflow是否严格按terminal stdout -> `memory.add_finding()` -> `save_checkpoint()`执行，因而机械提取Module会先留下completed副作用。
24. 当前paper-stage schema version常量与`PaperStageV2StatusPayload.schema_version`是否为`str`，且第五版类型句是否错误混入只属于Outcome的trust/material字段。

## 三、P0 findings：发现任一未闭合项就必须 `APPROVE_WITH_CHANGES` 或 `REQUEST_CHANGES`

### A. shared guard 是否真实闭合

计划要求 fresh 与 resume 两个公开 interface 使用同一 per-experiment guard。请检查：

- guard 是否在任何 fresh cleanup、resume ledger read/invalidation/bundle write 之前；
- 是否持有到 terminal persistence 完成；
- wrapper/private-body 方案是否能在不大面积缩进长函数的前提下实现；
- same experiment 的 fresh/fresh、fresh/resume、resume/resume 是否竞争同一 lock path；
- different experiment 是否可并行；
- 进程内锁 + Windows/POSIX 文件锁是否需要但没有扩大到新 module；
- contention 与 infrastructure unavailable 是否分开；
- loser 除 lock 文件外是否保持所有 project SHA 不变。

不要接受“只锁 resume”或复用 page-fit private guard。

### B. host intent 是否有真实 producer

计划把以下事实定义为显式 re-entry：调用 `run()` 时已有 `resume_exp_id`，original `requested_start_stage == "paper"`，且初次加载 checkpoint 的 outer stage为 `paper`。effective stage不得参与 intent判定。

请验证：

- 该布尔值是否在 `resolve_follow_up_resume_policy()`、literature/hypothesis、sandbox、pre-execution snapshot和 experiment backend之前形成并 early-return；
- preserved outer-paper checkpoint即使带 stale Stage 5 follow-up，是否仍能直接进入 existing normalization resume；
- `run_discovery_experiment`、fresh paper、planner/writer/VLM/image调用次数是否均为 0；
- outer checkpoint stage为 `experiment` 时是否继续尊重 experiment host policy；
- 新任务运行中稍后生成的 experiment ID 是否不会误算 re-entry；
- old checkpoint 无 recovery fields但显式 re-entry时，是否能由 runner 的严格 preflight形成新 decision；
- 无 explicit re-entry 时是否仍 fresh；
- explicit paper re-entry缺少 canonical paper artifacts时是否 terminal，而不是用 checkpoint重建 request后转 fresh；
- 已有但损坏/已发布/其他 subflow failure 是否 terminal，不能 fallback fresh cleanup；
- workflow 是否完全不解析 reason/目录存在来决定 resume；
- same-execution immediate retry 是否已经彻底删除。

### C. structural preflight 与 mutation boundary

请逐项核查 frozen request、input snapshot、status、ledger、IO、path containment、schema/impl、published、target/upstream status。

重点攻击：

- preflight 是否仍可能调用现有 terminal persister从而重写损坏 artifacts；
- resume是否只用 experiment ID定位 project，然后以磁盘 `stage_request.json` 为 frozen authority；
- caller/checkpoint是否只比较 experiment ID、goal、hypothesis、domain，而不是重建完整 request；
- frozen request及其内部 experiment-results/final-closure/materials/final-objective hashes是否与 snapshot逐项自洽；
- 是否错误要求不存在的 `stage_request.paper_stage_impl`；implementation是否只从 snapshot/status/ledger/IO核验；
- lock 文件是否被错误算作 scientific mutation；
- status/ledger/IO 任何一方能否单独授权 resume；
- 是否先strict读取`status.recovery`并分类legacy candidate/candidate/started/failed/completed，再选择expected target-row contract，而不是先无条件要求target=`failed`；
- candidate是否要求target failed并继续action lineage；started是否target failed但`incomplete_attempt/true,false,false/action=0`；failed是否target failed且`repeated_attempt/true,true,false/action=0`；completed是否target completed、四输出/control hashes可信且`repeated_attempt/true,true,true/action=0`；
- terminal failed/completed observation是否在action-only bundle/lineage preflight之前返回；completed target是否仍会被旧“target必须failed”断言挡住；
- terminal state与ledger/IO/manifest/output hash冲突时是否preflight rejected，而非由物理文件单方升级；
- duplicate/missing/out-of-order/unknown row 是否会被 dict merge 吞掉；
- mismatch 后 bundle、ledger、manifest、IO、canonical outputs SHA 是否真的不变；
- structural rejection 的唯一持久记录落在 workflow checkpoint 是否足够、是否形成第二个 authority。

### D. normalization validator 的 Locality

计划要求 `codex_draft.py` 暴露一个只读 normalization preflight helper，runner 只做 control-plane 校验。

请检查：

- 是否可以组合当前 `_load_planner_writer_context()`、frozen output/plan resolver 和 bundle validator；
- fresh 与 resume 是否能共用，而无需 `validate_only=True` 膨胀 interface；
- runner 是否仍复制 bundle/path/SHA/freeze-anchor 字段知识；
- bundle materialization 是否从 shared completion helper移到 fresh-only caller；
- resume 是否绝不会先重写既有 normalization bundle。

### E. durable attempt reservation

计划要求：完整 preflight之后、invalidation/candidate write之前，先准备可恢复的status generations，再原子提交 `last_attempt.state=started`。

请验证：

- canonical reservation写前是否已经验证pre-reservation backup、started candidate与started backup；
- started replace成功但readback失败时，是否从immutable pre-reservation backup复制one-shot restore candidate，并在action=0前提下恢复/验证原status SHA；
- pre-status restore失败时是否返回`control_state_restore_failed/control_state_trusted=false`，且pre/started backup source路径仍真实存在、SHA正确；
- reservation成功后是否只清理pre-reservation backup、保留started backup到terminal publication；
- reservation任一准备/写入失败时 action 调用次数是否为 0；
- `started/completed/failed` 是否都消费相同 fingerprint；
- 进程在 reservation 后退出，下一调用是否拒绝重复 action；
- action 失败、commit 成功、result persistence 失败各自如何更新/返回；
- control backup failure、normalization build/commit/rollback failure、control publication failure是否全部调用同一个runner-local `_persist_failed_attempt_or_restore_started()`，而不是三套近似代码；
- failed-status candidate write/replace/readback失败后，是否一律从immutable started backup复制one-shot candidate并恢复/验证精确started SHA；failed发布与started restore双失败是否唯一收敛为`control_state_restore_failed`；
- action首轮是否精确一次、相同fingerprint后续为0，immutable started backup是否在failed或started canonical verification前始终存在；
- project status无效时是否错误尝试 reservation；
- status 是否确实是唯一 attempt authority。

### F. fingerprint 是否稳定又可升级

计划使用整数 `PAPER_STAGE_V2_NORMALIZATION_RECOVERY_POLICY_REVISION`，fingerprint只含 target/action/input lineage/relevant schemas/policy revision。

请攻击：

- 是否仍含 mtime/PID/time/random/candidate SHA/natural-language reason；
- 相同 lineage + 同 revision是否只执行一次；
- current revision更高后是否真的允许一次；
- stored revision大于 current时是否返回 `recovery_policy_downgrade`，而不是新 attempt；
- revision何时必须递增是否足够明确，非法/非整数值是否 fail-closed；
- `attempt_count` 是否被误实现为跨 policy 永久预算；
- output SHA 是否只出现在成功后的 `output_sha256_by_key`。

### G. 四文件 transaction 是否真的可实现

计划已经固定为 in-memory build + sibling candidates + verified backups + rollback，不允许实现者再选方案。

请基于当前 payload builders 和 atomic persistence 检查：

- 四份内容能否在不写 canonical 文件时完整构建/验证；
- grounding/record 中是否始终是 canonical paths；
- sibling candidate 是否保证与 destination 同 filesystem；
- backup 是否记录旧存在性、regular-file 类型、SHA；
- 第 1/2/3/4 次 replace失败是否都能恢复整个旧集合；
- 原本不存在的 target 是否在 rollback 时删除新文件；
- rollback 后是否验证存在性/类型/SHA；
- rollback failure 是否保留 original + rollback cause + backup/candidate locations；
- 每个verified backup是否在canonical restore verification完成前immutable；是否从backup复制并验证one-shot restore candidate，而非直接把backup作为`atomic_replace` source；
- restore candidate replace成功但canonical readback/SHA失败时，immutable backup是否仍存在且result path真实有效；
- commit成功或 rollback成功时是否清理；rollback/restore verify失败时是否保留全部可用 backup，避免 finally删除唯一恢复副本；
- ledger/status/IO 是否只在四文件 commit成功后宣称新 outputs；
- 完整fresh调用链中，`run_codex_planner()->_cleanup_draft_outputs()`与`run_codex_writer_draft()->_cleanup_writer_outputs()`是否已经停止删除canonical normalization四件套；raw/planner/writer/bundle cleanup是否仍保留在各自owner；
- 测试是否通过完整`prepare_and_run_paper_stage_v2()`预置旧四件套并注入build/replace failure，而不是只直接调用transaction helper；resume是否有同构证明；
- repo-wide是否确实只有三个caller；移除后是否直接删除`cleanup_writer_normalization_outputs()` dead helper，而非保留未来可误用的无条件删除入口；
- 是否错误声称 hard kill/power loss mid-replace 也能自动 rollback。

若你认为 hard-kill transaction journal必须纳入 P0，请给出能复现当前计划会造成 downstream 错误信任的具体反例，并说明最小 journal 字段/文件；不要只以“理论上不原子”扩大范围。当前计划的承诺是：hard kill 后 reservation 阻止重复执行，ledger/IO 不信任 partial outputs，并返回 incomplete attempt。

### H. metadata 是否已经最小

status 计划只保存：schema/policy/eligibility/source/target/failure/lineage/optional fingerprint/count/last_attempt。

请验证是否还可删除，或是否缺少不可派生的安全字段。重点确认：

- 没有 `failure_type/budget_remaining/next_allowed_action/history/general result`；
- 没有语义含混的durable `requested`；host intent仍由workflow dispatch和`decision_source`表达；
- `eligibility=candidate_available|recovery_unavailable`是否为唯一durable candidate authority，而不是依赖transient Outcome或recovery object存在性；
- subflow 不复制 recovery；
- manifest/IO/audit 不复制 recovery；
- checkpoint 只有 result/target/decision_source 三个展示字段；
- runner result 是传输，不成为持久化 authority；
- 没有新增 recovery artifact。

### I. recovery-completed presentation

normalization recovery 成功仍应 `success=false/published=false`，但不能显示普通 failure/scaffold。

请检查计划是否覆盖：

- stdout；
- memory finding code/text；
- checkpoint `paper_stage_recovery_result=completed_to_normalization`；
- 不标 `PAPER_READY`；
- 不调用任何 downstream。

### J. control-state publication 是否闭合

四个 canonical outputs commit后，计划要求固定发布 manifest -> IO -> ledger -> status completed，最后一个 status是 completion marker。

请逐点攻击：

- completed ledger/IO/manifest/status是否都在写盘前于内存构造；
- attempt前 manifest/IO/ledger的存在性、类型、serialized bytes和SHA是否在只读preflight捕获；
- reservation后、normalization action前是否已经创建并验证control sibling backups，publication是否只消费它们而不late-read所谓旧状态；
- manifest、IO、ledger、final status completed任一点失败时，前三个 control artifacts是否恢复到旧可信组合；
- control/status restore是否同样使用immutable backup复制candidate，而不是移动唯一backup；
- canonical outputs是否保留但维持 untrusted；
- reservation成功后，是否保存并 readback 验证“那一份精确的 started status”、其 SHA 与 sibling recovery backup；
- status是否通过同一个§E helper从 started更新为 failed；如果 completed 的 `os.replace()` 已成功但 readback 失败，随后 failed status 写入也失败，是否会显式从 backup 恢复原 started status并验证 SHA，而不是假设 canonical status仍是 started；
- failed status写入与 started restore都失败时，是否返回 `control_state_restore_failed`、保留 backup/path，并明确 canonical status/control state不可信；
- status completed是否最后写且 readback验证后 workflow才报告完成；
- audit是否明确保持旧文件，且不会被 generic terminal persister隐式改写；
- control-state restore自身失败时是否返回 composite cause并保留恢复副本；
- 是否因此错误新增 generic persistence manager/package。

### K. early re-entry checkpoint 是否为真正的 copy-on-write

当前 `build_experiment_checkpoint_payload()` 会从有限输入重建 checkpoint data，`ExperimentCheckpoint.save_checkpoint()` 会schema-normalize后整体覆盖文件。计划要求 early branch 保留初次加载的outer envelope、完整data和原文件bytes/SHA，只更新固定 allowlist。

请验证：

- 是否对原完整data做 deep copy，而不是用 stable identity、空或残缺 `experiment_results` 调 builder；
- always-update allowlist 是否仅含 recovery result/target/decision source；
- `paper_stage_reason/success/published`是否只在Outcome严格声明`checkpoint_stage_truth_trusted=true`且outer result字段来自readback-verified canonical status时更新；workflow是否显式做这项cross-envelope校验，而不要求只接收Outcome的pure validator验证不可见数据；preflight-rejected/not-applicable/downgrade是否保持原stage truth；
- completed-only fields是否只在`checkpoint_completed_fields_trusted=true`时更新；该flag是否只允许completed generation，且蕴含stage/control trust；workflow是否禁止通过result code或非空字段猜测failed/completed repeated；
- completed-only path/source/status/manifest/subflow/IO 字段是否只接受本次可信的非空结果；
- completed terminal `repeated_attempt`是否也能同步completed-only mirror fields；failed repeated是否只同步stage truth/display；started incomplete是否两类字段都不更新；
- `stages`、benchmark、objective/execution package、resume context、findings、final closure/materials、follow-up plan、stage loop 以及 literature/hypothesis/experiment state 是否保持原值；
- 是否在任何文件写入前调用现有 `validate_stage_payload("paper", patched_data)`，并比较normalized patched data与original data排除allowlist后的canonical SHA；
- pre-write mismatch是否返回 `checkpoint_patch_rejected`、`save_checkpoint()`调用次数0且原文件SHA不变；
- finalization开始时是否重读current canonical，验证regular/parse/full SHA仍等于T0；backup完成后、save前是否再检查一次；任一变化是否`checkpoint_concurrent_update`、save=0且较新canonical保持不变；
- backup是否从freshness-verified current bytes创建，而非无条件复用T0 cached bytes；
- write前是否创建完整outer-checkpoint同目录immutable verified backup `B`；post-save failure时是否从`B`复制/验证one-shot `R`并`atomic_replace(R,canonical)`，而不是移动`B`或调用`save_checkpoint()`再次归一化；
- `R -> canonical`成功但canonical readback/SHA/parse失败时，`B`是否仍存在且material path指向`B`而不是已消失的`R`；
- checkpoint backup创建/验证失败是否返回`checkpoint_backup_failed`、保持原SHA且`save_checkpoint()`调用次数0；
- restore成功/失败是否分别为 `checkpoint_persist_failed_restored` / `checkpoint_restore_failed`，后者保留backup且两者均不展示recovery completed；
- 是否复用现有 `save_checkpoint(..., "paper", normalized_patched_data)`，且无需修改 `checkpoint.py`、`stage_io_schema.py`、`atomic_persistence.py` 或 `agents/experiment_coordinator.py`；
- preserved-shaped 79-key fixture 是否能抓住当前重建后只剩 19 keys 的真实回归。
- 第一次canonical recovery completed但checkpoint save/readback失败并恢复T0后，第二次explicit re-entry是否接受target completed、返回trusted repeated、normalization action=0、mirror-only COW一次并让stage truth/completed fields收敛；

### L. persistent state 与 transient outcome 是否真正分离

计划要求 `status.recovery`继续是durable attempt authority，同时workflow只消费结构化本次结果。请验证：

- `PaperStageV2RecoveryState.schema_version`是否为精确字符串`paper_stage_v2_recovery_v1`，而不是整数；
- policy/count是否为严格int且拒绝Python bool、字符串coercion；attempt count是否只允许0/1；
- `PaperStageV2RecoveryState`是否只持久化schema/policy/eligibility/source/target/failure/lineage/optional fingerprint/count/optional last-attempt，不包含trust/material；
- candidate是否严格要求count=0、无last-attempt、合法非空lineage/fingerprint和allowlisted replayable failure；unavailable未attempt时是否禁止executable fingerprint；reservation后是否切换为unavailable+count1+started；
- started是否禁止finished/result/output hashes；failed是否要求finished且result只在三个failure codes内、禁止output hashes；completed是否固定result、finished及四个exact output-hash keys；
- `PaperStageV2RecoveryOutcome`是否作为`runner_result["recovery_outcome"]`传递，精确包含result code、decision source、target、control trust、checkpoint stage-truth trust、checkpoint completed-fields trust和preserved paths；
- Outcome是否不包含schema/policy/count/last-attempt；hash/time/enum是否有严格格式与unknown fail-close；
- 是否在现有`contracts.py`集中两个pure strict validators并由runner/status/workflow复用；TypedDict不得被误当成runtime validation，三处也不得复制字段检查；
- preflight rejection、not applicable、recovery unavailable、downgrade、repeated/incomplete、reservation failure、contention是否在不创建新`last_attempt`的情况下有合法code；
- `failure_code`是否只做failure classification，不被滥用为host decision；
- failure-code全集是否精确为四个replayable加`writer_normalization_recovery_unavailable`；bundle/lineage/rollback/publication具体原因是否只留reason/notes，unknown code是否拒绝；
- workflow是否禁止读取`last_attempt.result_code`或解析reason；
- control-state restore失败是否能在status不可信时仍以transient outcome返回`control_state_trusted=false`和backup paths；
- result-code集合是否完整封闭，包括checkpoint backup/concurrent-update failure与`recovery_contract_error`，而不是只写“至少包括”后允许实现者临时发明字段；
- 是否有完整result×三个trust flag表；是否执行`completed-fields => stage-truth => control`蕴含链，并固定failed/completed repeated分别为`true,true,false`/`true,true,true`、incomplete=`true,false,false`、checkpoint outcomes只能继承四个合法triple；
- `recovery_material_paths`是否枚举exact keys并按result限制：checkpoint restore、control restore、normalization rollback三组不得串用；unknown key、错误result group、relative/empty path是否由pure validator拒绝；
- checkpoint-specific effective outcome是否逐项保留已验证provisional runner materials；非checkpoint key不得新增或丢失，`checkpoint_restore_failed`只额外加入本次checkpoint keys；
- workflow是否进一步`resolve(strict=True)`并拒绝目录、非regular、symlink/`..`越界；checkpoint keys限checkpoint父目录，其余限paper project root；仅“路径存在”不得通过；
- State/Outcome validator拒绝输入时，是否丢弃非法raw object并由contracts唯一pure builder构造合法`recovery_contract_error`；该路径是否project/checkpoint mutation=0、downstream physical read=0、scaffold=0、stdout/memory各一次；
- lock/preflight无法信任status时，runner是否有一个最小terminal result builder，不会调用读取stale downstream物理文件的普通result构造路径。

## 四、P1 真实性边界

### M. status summary 是否受 canonical trust state 约束

计划不删除 stale downstream 文件，但新 normalization-completed status 不能继续展示旧 verdict。

请验证：

- citation verification、content review、promote、compile/page budget、render/PDF review、route audit、publish gate 等 summary，是否同时要求相应 canonical ledger row 为 `completed`，且当前 in-memory IO contract 中对应 output path 为 trusted；
- 仅有物理文件、而 ledger/IO 已 invalidated 时，verdict/path/count/summary 及 cached `current_*` 是否全部清空；
- `status.py` 是否只接受既有 ledger/IO 事实，不产生第二套 authority，也不通过删除 stale 文件来制造一致性；
- `_build_terminal_report()`是否不再独立读取citation/page-budget/figure/table/promote/compile物理文件作为authority，而只消费相同门禁后的summaries/materialization facts；
- ledger/IO invalidated时，`terminal_report.body_citation_summary`、`final_body_citation_count`、`final_page_budget_result`、`active_canonical_version.promote_record_path/compile_record_path`及SHA是否与顶层同步清空；
- fresh 与 resume 是否走同一 summary gating，而不是只修一个 caller。

### N. `candidate_available` 是否只代表真实可重放候选

计划要求把 fresh normalization 分成 bundle-ready phase 与 action phase，不能把所有异常都宣传成可 resume。

请验证：

- frozen request/snapshot、upstream ledger/IO、plan/writer/raw/writer bundle、normalization bundle 是否都已持久化、readback、校验后，才进入 candidate-eligible 区域；
- replayable failure allowlist是否精确只有plan列出的build、validation、commit-failed-rollback-succeeded和严格legacy-artifacts-valid四类；是否禁止把`writer_appendix_stub_missing`等自然语言/原始异常直接当控制code；
- unavailable是否只使用第五个`writer_normalization_recovery_unavailable`，而不是为bundle/schema/path/SHA/lineage等逐个发明控制code；
- 只有 bundle-ready 后的 allowlisted normalization build/validation failure，或四文件 commit失败且 rollback成功，才允许 `candidate_available`；
- 该结果是否同时持久化为严格`status.recovery.eligibility=candidate_available`；transient Outcome丢失后status round-trip是否仍得到相同判定；
- bundle write失败、缺失、写后损坏、upstream drift、rollback失败、control publication失败及其他非 allowlist错误，是否都为 `recovery_unavailable`；
- `recovery_unavailable`在未attempt时是否无fingerprint；`candidate_available + last_attempt`等非法组合是否fail-closed；
- workflow 是否只消费 runner结构化 result code，不解析自然语言 reason；
- `recovery_unavailable` 是否既不触发 same-unit retry，也不能让下次 explicit re-entry绕过严格 preflight。

### O. workflow finalization 是否只有一个 Module

请验证计划是否要求把当前 `discovery_loop.py:11963-12071` 原地提取成一个private finalization Module，并检查：

- fresh与early resume是否共同复用result normalization、stdout、memory finding和checkpoint persistence；
- checkpoint策略是否只在该Module内分为fresh build与re-entry copy-on-write；
- 是否固定为normalize-in-memory -> checkpoint finalization -> final effective outcome -> terminal stdout一次 -> memory一次；
- 所有recovery terminal codes是否有显式mapping，任何有`recovery_outcome`的结果都不得落入`PAPER_SCAFFOLD_ONLY`；
- unknown code是否fail-closed为contract error而非解析reason；
- contract error是否使用contracts内合法replacement，跳过project status/downstream读取/checkpoint completed/patch/save/restore，而不是直接抛异常、写非法raw outcome或落入scaffold；
- checkpoint patch/concurrent-update/restore failure是否在任何completed stdout/memory之前覆盖effective presentation；completed terminal消息/finding调用次数是否为0；
- fresh `build_experiment_checkpoint_payload()`/`save_checkpoint()`异常是否原类型与消息向上传播、不构造RecoveryOutcome、terminal paper stdout=0、memory=0，且不误用任何re-entry checkpoint-specific code；
- 上述fresh异常是否参数化覆盖ready、publish-blocked/upstream-rework和scaffold/failure provisional mappings；
- 非空`recovery_material_paths`是否过滤为真实存在path、按key排序，同时写入final failure stdout与唯一memory result/analysis；
- `memory.add_finding()`是否精确一次，而不是先completed再补一条failure；
- concurrent-session/lock-unavailable loser是否不写checkpoint mirror；
- preflight/not-applicable/downgrade是否仅patch三个recovery display字段并保留原checkpoint stage-truth；
- trusted failed/completed repeated是否允许mirror-only stage-truth sync，started incomplete是否继续禁止；
- 是否避免新增adapter class、新package或第二份print/memory/checkpoint block。

### P. control snapshot/backup 是否在action前准备

请攻击以下顺序：

- structural preflight是否只读捕获manifest/IO/ledger存在性、regular-file类型、原始serialized bytes与SHA；目录/不可读/读取漂移是否在reservation前终止；
- reservation canonical replace前是否已创建immutable started-status backup；reservation readback后是否确认它仍匹配canonical，再由已捕获bytes创建manifest/IO/ledger immutable sibling backups并验证SHA；
- 任一backup失败时normalization build/commit调用次数是否为0，已预留attempt是否稳定标为`control_backup_failed`；
- failed-status也写失败时是否复用started restore协议，并通过one-shot candidate保护immutable backup；
- publication是否禁止重新读取action后的canonical control文件当成旧snapshot；
- 是否仍只修改runner和现有测试，不引入通用persistence manager。

## 五、文件范围审查

计划唯一允许改动的生产文件：

1. `core/paper_stage_v2/runner.py`
2. `core/paper_stage_v2/codex_draft.py`
3. `core/paper_stage_v2/status.py`
4. `core/paper_stage_v2/contracts.py`
5. `workflows/discovery_loop.py`

唯一允许改动的测试文件：

1. `tests/test_paper_stage_v2_runner.py`
2. `tests/test_discovery_multimodal_only_paper_pipeline.py`

默认不改：`__init__.py`、`paths.py`、`stage_io_schema.py`、`checkpoint.py`、`atomic_persistence.py`、`review_blocked_patch.py`、`input_builder.py`、`agents/experiment_coordinator.py`、`main.py`、config和 downstream modules。

请明确指出：

- 哪个计划内文件其实不必改；
- 哪个计划外文件基于真实代码必须改；
- 是否存在通过删除/移动现有几行就能进一步缩小 diff 的方案；
- 是否有新 helper 只是 shallow pass-through Module，删除后复杂度反而更低。

不要建议新建测试文件；先证明两个现有测试 seam 不足。

## 六、必须推演的反例

至少逐项推演：

A. raw 无 Appendix heading但 grounding/plan/packet/hash 完整。  
B. appendix grounding object 真缺失，旧四文件存在。  
C. caller/checkpoint stable identity与 frozen request mismatch。  
D. final closure/materials SHA mismatch。  
E. normalization bundle path/SHA mismatch。  
F. duplicate/out-of-order subflow row。  
G. IO 与 ledger 冲突。  
H. 相同 fingerprint 的 started/completed/failed。  
I. policy revision相同、升级、downgrade三种情况。  
J. fresh/fresh、resume/resume同 experiment竞争。  
K. fresh/resume同 experiment竞争。  
L. 四文件第 1/2/3/4 次 replace分别失败。  
M. rollback自身失败且 backup是唯一旧副本。  
N. manifest/IO/ledger/final-status publication分别失败。  
O. control-state restore自身失败。  
P. 旧 checkpoint无 recovery fields。  
Q. recovery成功但 paper未完成。  
R. reservation后进程退出。  
S. explicit requested paper + outer paper checkpoint + stale Stage 5 follow-up。  
T. requested paper但 outer checkpoint stage=experiment。  
U. checkpoint/remerge与 frozen request shape不同但 stable identity一致。  
V. frozen request没有 `paper_stage_impl`。  
W. preserved run没有旧 canonical outputs，错误地被当成 rollback证明。
X. completed status `os.replace()` 已成功、readback失败、failed status写入失败。
Y. preserved-shaped 79-key checkpoint经过 early branch completed/preflight-rejected/not-applicable 三种保存结果。
Z. stale citation/content/route/publish文件仍存在，但对应 ledger/IO已 invalidated。
AA. normalization bundle write失败、缺失或写后损坏，catch不得生成 executable candidate。
AB. `preflight_rejected`发生在reservation前：outcome有code，但attempt count/last-attempt不变。
AC. checkpoint schema normalization改变非allowlist字段，或checkpoint sibling backup创建失败：都必须fail-before-write，原文件SHA不变。
AD. checkpoint save后readback失败或masked-SHA不等：restore成功与restore失败分别推演。
AE. fresh与resume分别返回所有recovery terminal codes：必须命中同一finalization mapping且不落入scaffold。
AF. manifest是目录/不可读，以及manifest/IO/ledger sibling backup写入或验证失败：normalization调用次数必须为0。
AG. concurrent-session loser返回workflow：不得写recovery checkpoint；同时不得把runner project guard夸大成host checkpoint端到端锁。
AH. reservation started replace已成功但readback失败：action必须为0，并分别推演pre-reservation status restore成功与失败。
AI. checkpoint restore candidate replace成功、随后canonical readback/SHA/parse失败：immutable backup必须仍存在且material path有效。
AJ. runner运行期间或checkpoint backup完成后，canonical checkpoint被另一个host更新：两处均须save=0且较新SHA不变。
AK. runner outcome先是completed、checkpoint最终restore failed：completed stdout/memory必须从未发生，只允许一次failure stdout与一次memory，且都包含material paths。
AL. recovery schema version传整数、policy/count传bool、State混入trust/material或Outcome混入attempt字段：全部fail-closed。
AM. normalization build或commit/rollback失败；failed-status replace前失败、replace后readback失败、started restore成功及双失败：三类failure入口必须共用一个helper，首轮action一次、后续0次。
AN. fresh入口预存旧四件套；planner/writer离线mock成功，normalization build或replace #1-#4失败：完整`prepare_and_run_paper_stage_v2()`后旧存在性/类型/SHA保持或恢复。
AO. fresh bundle-ready failure返回candidate后丢弃transient Outcome并重载status；以及unavailable带fingerprint、candidate带completed last-attempt等非法组合。
AP. State/Outcome strict validator失败、runner返回非法Outcome、workflow收到unknown code：都必须转换为同一个合法`recovery_contract_error` finalization，project/checkpoint/downstream/scaffold均0。
AQ. stale citation/page-budget/promote/compile文件存在但ledger/IO invalidated：顶层与嵌套terminal report五组字段必须同步清空。
AR. preserved-shaped 79-key checkpoint预置paper success/published=true；preflight-rejected/not-applicable/downgrade后recovery display更新、stage-truth保持。
AS. 第一次normalization recovery已canonical completed，checkpoint保存失败并恢复T0；第二次explicit re-entry必须接受target completed、repeated=`true,true,true`、action=0、mirror-only COW成功并收敛stage truth/completed fields。
AT. canonical failed terminal再次进入：target failed、repeated=`true,true,false`、action=0、只同步stage truth/display；control冲突则拒绝。
AU. canonical started terminal再次进入：target failed、incomplete=`true,false,false`、action=0、stage truth/completed fields不变。
AV. fresh ready/publish-blocked/upstream-rework/scaffold checkpoint build/save分别抛异常：不构造RecoveryOutcome，terminal stdout/memory均0，原异常传播。
AW. unavailable使用未知failure code、result×trust非法triple、material unknown/wrong-result key、relative/目录/越界/symlink path，以及checkpoint effective outcome丢失/注入provisional非checkpoint材料：全部稳定contract error，不展示任意路径。

每个场景报告：是否 mutation、是否外部调用、最终 result/status/ledger/IO/checkpoint 应为何值。

## 七、输出格式

先给 verdict，只能选：

- `APPROVE`
- `APPROVE_WITH_CHANGES`
- `REQUEST_CHANGES`

随后按严重级别输出 findings：`P0`、`P1`、`P2`、`P3`。每条必须包含：

1. 真实触发条件；
2. 代码与改造单文件/行号证据；
3. 影响；
4. 最小修正；
5. 是否扩大范围；
6. 对应回归测试。

若无 finding，明确写 `No findings`。不要用泛泛的“增加测试/考虑并发/加强日志”。

最后给出：

1. 文件级范围裁决；
2. 应删除/收缩的内容；
3. 必须补入的行为；
4. A-AW 对抗推演表；
5. 最终 P0 实施顺序；
6. 实际执行的离线命令与结果；
7. 四项状态分别判断：plan readiness、implementation、feature landing、full automatic recovery。

如果批准，正确的状态表达应类似：

```text
plan: IMPLEMENTATION_READY
implementation: NOT_STARTED
feature: NOT_LANDED
full automatic paper recovery: NOT_IMPLEMENTED
```

不要把 `APPROVE` 写成“功能已彻底落地”。
