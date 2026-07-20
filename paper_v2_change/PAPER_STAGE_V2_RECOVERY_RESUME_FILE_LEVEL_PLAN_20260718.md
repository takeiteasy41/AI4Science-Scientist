# paper_stage_v2 显式恢复与安全 normalization resume：最终文件级改造单

Date: 2026-07-18  
Plan status: `IMPLEMENTATION_READY`（第八轮新增的 1 个 P0 与 2 个 P1 已基于 completed/failed/started attempt组合、真实 checkpoint普通写异常和strict interface状态空间逐项复现并收敛；state-aware preflight、零action mirror convergence、fresh checkpoint异常传播，以及failure/trust/material三张闭集均已写成唯一可实施契约）。  
Implementation status: `NOT_STARTED`。  
Feature status: `NOT_LANDED`；只有正式代码与回归测试完成后才能改为 landed。  
Scope: 复用并深化现有 `resume_paper_stage_v2_from_subflow()`，P0 只支持 `writer_normalization_hydration` 的 deterministic resume；不新增 recovery manager/package/database/queue，不调用模型修复，不自动继续 citation verification、promote、compile 或 publish。

## 1. 结论与边界

当前问题不是“缺少一个会思考的恢复 agent”，而是已有恢复 interface 没有被普通 workflow 接通，且其 identity、并发和事务约束不足。

P0 的最小闭环是：

```text
fresh paper run 在 writer_normalization_hydration 失败
  -> runner 在 status 中留下 machine-readable recovery candidate
  -> 本次调用结束，不立即重复相同 deterministic action
  -> 用户以既有 resume_exp_id + 显式 start_stage=paper 重新进入
  -> host 在 experiment resume policy/backend 之前识别 outer checkpoint stage=paper
  -> early branch 直接进入 existing paper resume interface
  -> runner 在共享 per-experiment guard 内执行只读 preflight
  -> preflight 通过后原子预留一次 attempt
  -> 复用 frozen writer artifacts 重建 normalization 四文件
  -> 四文件经 candidate + backup + rollback 提交
  -> 以 status completed 为最后 commit marker 发布 manifest/IO/ledger/control state
  -> 停在 writer_normalization_hydration boundary
```

完成 P0 后，用户无需删除整个 `paper_multimodal_v2` 目录，也无需重跑 planner、writer、VLM 或 image。它仍不是完整的全自动论文恢复：成功结果保持 `success=false/published=false`，后续子流不会自动执行。

## 2. 八轮审查的独立核验与处置

审查意见不是直接照单全收；以下结论均重新对照当前代码和 preserved checkpoint/artifacts。

| Finding | 当前代码事实 | 裁决 | 本版处置 |
|---|---|---|---|
| fresh 与 resume 未共享同一锁 | `prepare_and_run_paper_stage_v2()` 在 `runner.py:7942` 开始 cleanup；`resume_paper_stage_v2_from_subflow()` 在 `2612-2632` load/invalidate/persist；二者无共享 guard | 成立，P0 | 两个公开 interface 使用同一 runner session guard |
| 四文件提交无 rollback | `codex_draft.py:14192-14209` 连续四次单文件 atomic write；`atomic_persistence.py` 只保证单文件 replace | 成立，P0 | 写死 candidate + backup + rollback 方案，不再保留二选一 |
| 普通 workflow 没有可达的 resume intent | `resolve_follow_up_resume_policy()` 会把显式 `paper` 覆盖为 follow-up experiment stage；preserved checkpoint 实算得到 `stage5_component_ablation`；experiment backend 又早于 paper caller | 成立，P0 | 使用 original requested stage + outer checkpoint stage，并在 resume policy/sandbox/experiment backend 之前 early branch |
| same-execution 立即重试无价值 | 同版本代码、同 frozen inputs 会重复同一 deterministic validation；bundle 缺失又无法通过 resume preflight | 成立，删除 | fresh 只记录 future candidate，不在同一 execution unit 再跑 |
| code/runtime fingerprint 可空或回退不可检测 | 字符串 version 只比较不相等时，代码回退可能被误当成新 policy | 成立，P0/P1 | 使用整数 policy revision；运行时拒绝 downgrade |
| preflight no-mutation 与 terminal 记录矛盾 | 现有 terminal persister会重写 status/subflows/audit/manifest；计划未定义 attempt reservation | 成立，P0 | 划分 structural preflight、durable reservation、attempt result 三个阶段 |
| recovery metadata 在四处复制 | status/subflow/manifest/checkpoint 多份 history 会形成多个 authority | 成立，收缩 | status 为唯一 authority；manifest/IO 不复制；checkpoint 只镜像 host 展示字段 |
| runner 可能复制 normalization validators | bundle/path/SHA/freeze 知识已集中在 `codex_draft.py` | 成立，收缩 | normalization module 提供一个只读 preflight helper；runner 只做 stage/control 校验 |
| recovery 成功仍显示 scaffold/failure | workflow 只看 `success`，会落入 `PAPER_SCAFFOLD_ONLY` | 成立，P0 | 增加 recovery-aware presentation，但不伪造 paper success |
| checkpoint 无法重建 frozen request | preserved request 的 experiment-results SHA 为 `e842ad...`，checkpoint/remerge 为 `72d4de...`；真实 shape 不同 | 成立，P0 | 磁盘 `stage_request.json` 是 resume authority；checkpoint只提供稳定身份，不重建完整 request |
| `stage_request.paper_stage_impl` 不存在 | `normalize_paper_stage_v2_request()` 和 preserved request 均无此字段；implementation 在 snapshot/status/ledger/IO | 成立，P0 | 删除错误校验，不修改 `input_builder.py`/request schema |
| rollback failure 后无条件清理 backup | backup 可能是唯一旧集合；finally 清理会丢失人工恢复材料 | 成立，P0 | rollback/restore verify 失败时保留全部 candidate/backup 并返回位置 |
| output commit 后 control state 仍会半提交 | 当前 manifest、IO、ledger、status 分散写入且无 restore；status 不是最后 marker | 成立，P0 | 增加固定 control-state publication protocol，status completed 最后写 |
| completed status replace成功但 readback失败 | atomic replace已可能让 canonical status变成 completed；后续 failed write再失败时不能假定仍是 started | 成立，P0 | reservation后保存/验证 started status backup；completion失败时显式恢复 failed或原 started，并验证 SHA |
| early branch 会用残缺结果整体覆盖 checkpoint | preserved checkpoint有 79 个 data keys；stable identity + `{}` results经 builder只剩 19 个；`save_checkpoint()`整体覆盖 | 成立，P0 | early branch以原 `cp_payload` deep copy为基底，只更新固定 allowlist；禁止调用 builder重建 |
| stale downstream物理 verdict会泄漏进新 status | citation/content summary只看文件存在，不核对 ledger/IO trusted state | 成立，P1 | status summary必须同时受 completed canonical row与 trusted IO约束 |
| fresh normalization failure无条件宣传 candidate | catch同时包住 bundle materialization和真正 normalization；bundle失败后 resume必然无法 preflight | 成立，P1 | 只有 bundle/lineage已验证且失败位于可重放 seam、rollback成功时才写 `candidate_available` |
| persistent recovery state无法表达无 attempt 的 host decision | §4.8 只在 `last_attempt` 内有 `result_code`，但 preflight rejection/downgrade/contention发生在 reservation前 | 成立，P0 | `contracts.py` 明确拆分 status-owned `RecoveryState` 与 transient `RecoveryOutcome`；workflow只读 outcome |
| checkpoint masked-SHA只在整体覆盖后比较 | `save_checkpoint()` 先 schema-normalize再以普通 `open("w")` 整体覆盖；post-save mismatch发生时原文件已改变 | 成立，P0 | 写前对 normalized patched data做 masked-SHA拒绝；写前创建完整 checkpoint verified backup；写后失败显式恢复 |
| early resume可能复制 presentation/memory/checkpoint block | 现有 `_run_multimodal_only_paper_stage()` 的 runner后处理集中在 `discovery_loop.py:11963-12071`，但没有可供 early resume复用的 finalization seam | 成立，P1 | 在原文件内提取一个 private result-finalization Module；fresh/resume共用，checkpoint策略在其内部区分 |
| control snapshot/backup准备太晚 | §4.7 到 outputs commit后才要求保存 manifest/IO/ledger旧内容；不可读/不可备份会在唯一 action被消费后才暴露 | 成立，P1 | preflight只读捕获旧 bytes/SHA；reservation后、action前创建并验证 sibling backups；失败时 action=0 |
| checkpoint restore直接消费唯一verified backup | `atomic_replace(source,destination)`直接调用`os.replace`；source成功后消失，随后canonical verify失败时已无backup可保留 | 成立，P0 | verified backup保持immutable；从它复制one-shot restore candidate并验证，再replace candidate；canonical验证前不删除backup |
| runner期间checkpoint可能被其他host更新 | paper runner guard不覆盖workflow checkpoint mirror；第五版只保存T0快照，finalizer写前未拒绝current SHA变化 | 成立，P1 | finalization开始及backup完成后各比较一次current完整SHA与T0；不等则`checkpoint_concurrent_update`且save=0 |
| finalizer可能先展示completed再发现checkpoint失败 | 当前真实顺序为stdout -> memory -> checkpoint；第五版只说提取Module，未固定副作用顺序 | 成立，P1 | 固定normalize-in-memory -> checkpoint -> effective outcome -> one stdout -> one memory；material paths写入最终failure展示 |
| State/Outcome类型说明混写 | 仓库schema version与`PaperStageV2StatusPayload.schema_version`均为string；trust/material字段只属于Outcome | 成立，P1 | 分别给出两个TypedDict精确类型；recovery schema固定为`paper_stage_v2_recovery_v1` |
| normalization action失败缺少failed-status恢复闭环 | action/build/commit/rollback失败只写“result persistence failure”，未覆盖failed replace已发生但readback失败 | 成立，P0 | 三类失败统一调用runner-local `_persist_failed_attempt_or_restore_started()`；failed发布失败时从immutable started backup复制one-shot candidate恢复并验证 |
| fresh在transaction前已删除旧四件套 | `run_codex_planner()`与`run_codex_writer_draft()`的cleanup都会调用`cleanup_writer_normalization_outputs()`；repo-wide仅有这两处及hydration入口共三个caller | 成立，P0 | 移除三个跨seam调用并删除无caller helper；四件套只归normalization transaction所有 |
| durable state不能无歧义表达candidate | `candidate_available`只在transient Outcome，`requested`无法区分host intent与可执行资格 | 成立，P0 | 删除`requested`，增加严格`eligibility`；candidate/unavailable/attempted组合由validator写死 |
| strict contract failure无合法封闭code | finite outcome codes缺少`recovery_contract_error`，但workflow又要求映射`PAPER_RECOVERY_CONTRACT_ERROR` | 成立，P0 | 增加只由strict validator替代构造的合法code；禁止project/checkpoint mutation、downstream读取和scaffold fallback |
| stale summary可从嵌套terminal report泄漏 | `_build_terminal_report()`独立读取citation/page-budget/figure/table/promote/compile物理文件 | 成立，P1 | helper只消费经ledger+trusted IO判定的summary/materialization facts；明确清空五个嵌套字段 |
| rejected re-entry会覆盖checkpoint stage truth | 旧计划将`paper_stage_reason/success/published`列为始终允许更新 | 成立，P1 | 无readback-verified canonical status时只patch三个recovery display字段；stage-truth保持原值 |
| completed attempt与“target必须failed”冲突 | recovery成功后status/ledger target均为completed，但旧structural preflight在attempt分类前无条件要求failed，导致`repeated_attempt`不可达且checkpoint无法二次收敛 | 成立，P0 | 先严格读取RecoveryState并分类candidate/started/failed/completed，再按状态验证不同ledger/IO contract；terminal failed/completed允许action=0 mirror-only checkpoint sync |
| fresh checkpoint保存异常无唯一语义 | single finalizer规定checkpoint-first，但finite checkpoint outcomes只覆盖re-entry COW；真实`save_checkpoint()`普通写可直接抛异常 | 成立，P1 | fresh build/save异常原样向上传播，不构造RecoveryOutcome，terminal stdout与memory均0；re-entry仍用现有checkpoint-specific outcomes |
| strict Recovery Interface仍非闭集 | unavailable failure code、result×trust合法组合及material-path稳定key未完整枚举 | 成立，P1 | failure codes固定为4 replayable+1 unavailable；增加完整trust矩阵、material key集合、按result允许集合与containment验证 |

第一轮已经确认且继续保持：

- 已有 explicit resume interface，不新建第二套 runner；
- 历史 `writer_appendix_stub_missing` 表示 appendix grounding object 缺失，不等价于 raw Markdown 无 `## Appendix`；
- 当前 canonicalizer 已支持在 canonical appendix scope 完整时从无 heading 的 raw draft 重建 Appendix；
- page-fit guard 是专用 interface，不能冒充整个 paper-stage guard；
- P0 不做 model repair，不自动续跑 downstream。

## 3. 第一性原理：真正需要闭合的十五个不变量

### 3.1 单一 writer

同一 experiment 的 paper-stage 科学产物在任意时刻只能有一个 writer。fresh/fresh、fresh/resume、resume/resume 都必须竞争同一把 per-experiment guard；只锁 resume 不满足该不变量。

### 3.2 先证明身份，再改变状态

resume 只有在 request、input snapshot、status、ledger、IO contract 和 frozen normalization lineage 共同指向同一 experiment generation 时才允许执行。文件“存在”不是 lineage 证据。

### 3.3 attempt 必须先持久预留，再执行

进程锁只能防止同时执行，不能防止进程退出后的再次执行。因此完整 preflight 通过后、任何 invalidation/candidate write 前，必须将当前 fingerprint 的 `attempt_started` 原子写入有效 status。预留写失败则 action 不得开始。

### 3.4 多文件提交必须能恢复旧集合

四次单文件 atomic replace 不等于四文件事务。这里的“旧集合”精确定义为 fresh/resume公开入口开始时已经存在的四个 canonical normalization targets，而不是进入transaction时碰巧剩余的集合。planner/writer/raw/bundle cleanup不得提前删除它们。所有新内容必须先在内存构建和验证，再写 candidate；提交前保存旧文件的存在性、类型、SHA 和可恢复副本。verified backup在restore verification成功前必须immutable，绝不能直接作为`os.replace()` source；restore只能消费由backup复制出的one-shot candidate。捕获到任一 commit/verify 异常时，必须恢复整个旧集合并验证。

### 3.5 控制面只有一个权威

status 是 runner-owned recovery authority。它必须通过严格的 durable `eligibility` 明确区分“尚可执行的candidate”“不可恢复”和“fingerprint已被attempt消费”，不能依赖transient Outcome或语义不清的`requested`字段。ledger 只表达 subflow 状态，IO contract 只表达可信 outputs，manifest 只表达 paper package 状态，checkpoint 只镜像 host 展示/dispatch 结果。它们不能各自保存一份 recovery history。

### 3.6 scientific output commit 不等于 control-state publication

四个 normalization outputs 提交成功后仍然是 untrusted candidate generation；只有 manifest、IO、ledger 已按固定协议发布且 status recovery `completed` 最后原子写入，workflow 才能报告 `completed_to_normalization`。任何更早的 metadata write 都不能单独声明完成。

### 3.7 authority 必须可验证恢复，不能靠假定

atomic replace成功后，后续 readback失败并不意味着旧 status仍在。control backup failure、normalization build/commit/rollback failure、control publication failure必须使用同一个failed-status publication/started-restore协议。所有可捕获的失败都必须将 canonical status收敛到一个读回可验证的 `failed` 或原始 `started` generation；否则 control state整体标记为 untrusted并保留恢复副本。所谓“保留”必须指磁盘上仍存在且SHA已验证的immutable backup路径，不能返回已经被replace消费的source路径。

### 3.8 checkpoint re-entry 是 copy-on-write，不是重建

paper checkpoint同时承载完整 experiment context与 paper presentation。early re-entry绕过 experiment backend后没有权威 live results，因此只能以初次加载的完整 `cp_payload` 为基底做 allowlisted patch；不得用 minimal identity重新调用 experiment checkpoint builder覆盖非 paper上下文。

### 3.9 durable state 与 transient outcome 不是同一个 interface

status中的 recovery state回答“哪一个 fingerprint是否已被持久预留/完成/失败”；一次 runner/workflow调用的 outcome回答“本次 host应该如何展示和收束”。preflight rejection没有新 attempt，不能伪造 `last_attempt`；workflow也不能从持久 state或自然语言 reason反推本次 decision。

### 3.10 checkpoint preservation 必须 fail-before-write，并能从普通写失败恢复

post-save SHA比较只能发现损坏，不能防止损坏。allowlisted patch必须先经过与 `save_checkpoint()`相同的 schema normalization，再在内存比较 masked SHA；只有比较通过才允许保存。保存前必须持有同目录、已验证的完整 outer-checkpoint backup；可捕获的 write/readback/post-save mismatch必须恢复并验证原 checkpoint。

### 3.11 finalization 只有一个 Module

fresh与explicit re-entry的 runner调用不同，但 stdout、memory finding、structured outcome mapping与checkpoint持久化属于同一 workflow finalization seam。结果码新增时只能修改一张 mapping和一个 checkpoint策略分支，不能复制第二份 presentation/memory/checkpoint implementation。checkpoint完成前不产生terminal paper presentation；fresh保存异常原样传播且presentation为0，re-entry异常才使用明确的checkpoint-specific outcomes。

### 3.12 可恢复性必须在 action 前证明

P0每个 fingerprint只有一次 attempt。manifest、IO、ledger若在 action完成后才发现不可读或无法备份，会安全失败但无谓消耗唯一预算。因此完整 preflight必须先捕获旧控制文件的存在性、类型、serialized bytes与SHA；reservation后、normalization action前必须完成并验证 sibling backups。

### 3.13 先观察 durable attempt，再决定是否验证 action eligibility

candidate、started、failed、completed不是同一个preflight状态。runner必须先strict读取RecoveryState，再按状态选择expected target/ledger/IO contract：只有candidate要求target failed并继续action lineage；started/failed要求target failed但action=0；completed要求target completed和完整output/control hashes，action=0。不能在识别terminal attempt前用“target必须failed”挡住observation路径。

### 3.14 project commit 与 checkpoint mirror 必须最终可收敛

paper project status是authority，checkpoint只是host mirror。canonical recovery completed后，checkpoint保存失败并恢复T0不能回滚paper project；下一次explicit re-entry必须通过verified completed terminal observation，在normalization action=0时重新执行allowlisted checkpoint COW，使stage truth与completed mirror fields收敛。started状态不确定，禁止用同一机制伪造terminal truth。

### 3.15 strict interface 必须封闭整个状态空间

只枚举字段名不等于严格contract。`failure_code`全集、每个`result_code`允许的三个trust flag组合、`recovery_material_paths` exact keys及按result允许集合都必须有限且表驱动；表外值统一contract error。producer负责SHA和本次路径真实性，consumer负责key、regular file与project/checkpoint root containment，不能接受“某个路径存在”这一弱证明。

## 4. P0 运行契约

### 4.1 host intent 与 fresh/resume dispatch

不新增 CLI flag 或 config，也不修改 experiment resume policy。必须保留“用户原始 requested stage”和“policy 计算后的 effective stage”两个不同事实。

```text
explicit_paper_reentry_requested =
    调用 run() 时已经提供 resume_exp_id
    AND requested_start_stage == "paper"
    AND 初次加载 checkpoint 的 outer stage == "paper"
```

新任务运行中稍后生成的 experiment ID 不算 re-entry；`effective_start_stage` 不参与该判定，因为真实 `resolve_follow_up_resume_policy()` 会用 checkpoint 内的 follow-up experiment stage覆盖显式 `paper`。

该布尔值必须在初次加载 checkpoint 后立即形成，并在调用以下任何路径之前处理：

- `resolve_follow_up_resume_policy()` 对 effective stage 的覆盖；
- literature/hypothesis regeneration；
- sandbox launch planning；
- pre-execution snapshot；
- `run_discovery_experiment()`。

early branch 从 outer paper checkpoint提取 stable identity（experiment ID、goal、hypothesis、domain），恢复最小 domain context，然后直接调用已有 multimodal paper resume caller并 `return`。runner再以 frozen stage request验证这些稳定身份。该分支的 experiment backend、planner、writer、VLM、image 调用次数必须全部为 0。

dispatch 规则：

1. `explicit_paper_reentry_requested=false`：继续现有 workflow/resume policy；正常到达 paper 时走 fresh。不得仅因目录/status 存在而隐式 resume。
2. `explicit_paper_reentry_requested=true`：early branch只调用既有 `resume_paper_stage_v2_from_subflow(..., resume_from_subflow="writer_normalization_hydration")`，不先执行 experiment backend，也不调用 fresh。
3. outer checkpoint stage 不是 `paper`：即使用户写了 `start_stage=paper` 也不得绕过 experiment host policy。
4. explicit paper re-entry 下缺少 canonical paper-stage request/status/ledger，返回 `paper_reentry_not_applicable` terminal；不得用 checkpoint重建 request后转 fresh。
5. status/request/ledger 已存在但损坏、identity mismatch、已发布、失败目标不是 normalization 或 lineage 不一致时，返回 structured terminal rejection；不得 fallback 到 fresh cleanup。
6. 旧 paper checkpoint 没有 recovery fields不构成拒绝理由。只要本次是 explicit paper re-entry，runner 可以从当前有效 frozen request/status/ledger/artifacts形成新的 recovery decision。
7. workflow 不从目录存在、`success=false`、effective stage 或自然语言 reason推断 intent。
8. fresh normalization failure不等于可恢复候选；只有满足 §4.11 eligibility时才记录 `candidate_available`，否则记录 `recovery_unavailable`。本次均不立即重试，不需要 recursion guard。

P0 自动 dispatch 的唯一 target：

```text
writer_normalization_hydration
```

现有 explicit resume API 对其他 target 的手工调用语义不在本轮扩展；workflow 不自动选择其他 target。

### 4.2 shared per-experiment session guard

在 `runner.py` 内新增一个 runner-owned guard；不复用 `review_blocked_patch.py` 的 private page-fit guard，也不新增 locking module。

两个公开 interface 都必须：

1. 用 caller experiment ID 确定 canonical experiment path；fresh 再规范化新 request，resume 则在持锁后加载 frozen request；
2. 获取同一个 `audit_dir/.paper_stage_v2_session.lock`；
3. 在持锁状态下调用各自现有主体；
4. 持锁直到 terminal persistence/return 完成。

guard 使用仓库现有 page-fit guard 已证明可行的模式：进程内 non-blocking `threading.Lock` + Windows `msvcrt.locking` / POSIX `fcntl.flock`。错误码必须区分：

- `paper_stage_v2_concurrent_session`；
- `paper_stage_v2_session_lock_unavailable`。

为避免给长函数整体缩进，正式实现时将两个现有主体机械重命名为 private locked implementation；公开函数保留当前签名和 import interface，只负责 request/path、guard 和调用。不得引入 manager/class/adapter 层。

guard 目录和 lock 文件是 structural preflight 前唯一允许的 filesystem mutation。竞争者除 lock 操作外不得 cleanup、重写或调用模型。不同 experiment 使用不同 lock path，可以并行。

### 4.3 structural preflight：严格只读

guard 获取后，在以下任何动作之前完成 structural preflight：

- status/ledger/manifest/IO rewrite；
- bundle materialization；
- downstream invalidation；
- normalization cleanup；
- attempt reservation；
- candidate/backup write；
- writer/VLM/image 或其他外部调用。

runner 负责 stage/control 校验，但structural preflight不是一条无条件“target必须failed”的直线。固定顺序为：

```text
common identity/schema read
-> strict RecoveryState load/legacy classification
-> policy revision/downgrade classification
-> derive attempt observation state
-> validate state-specific ledger/IO/manifest contract
-> terminal observation直接return，只有candidate继续action-lineage preflight/reservation
```

具体校验：

1. `stage_request.json`
   - 它是 resume 的 frozen request authority，不由 checkpoint/current workflow重建；
   - schema、experiment ID、canonical path；
   - caller/outer checkpoint 的 experiment ID、goal、hypothesis、domain 与 frozen request 的稳定身份一致；
   - 不要求 `paper_stage_impl`：真实 request schema没有该字段；
   - resume 后续一律使用磁盘 frozen request，不使用 caller 重建的 `experiment_results`。
2. `stage_input_snapshot.json`
   - schema、implementation、experiment ID；
   - 从 frozen request重算 request SHA，并与 snapshot `request_sha256` 一致；
   - 从 frozen request内部重算 experiment results、final closure、materials handoff、final objective summary SHA并逐项与 snapshot 一致；
   - 不要求 checkpoint/remerged payload 与 frozen request全文相同。
3. `paper_stage_v2_status.json`
   - schema、implementation；
   - `success=false`；
   - `published=false`；
   - 若存在`status.recovery`，先用strict State validator完整读取并分类`candidate_available/started/failed/completed`；不得在分类前先假定target row状态；
   - 旧 status 无 recovery 时不解析自然语言 reason，只有explicit paper re-entry、stable identity有效且canonical target row精确为failed时才分类为`legacy_candidate`；
   - 同时捕获原始 serialized bytes与SHA，供reservation canonical write失败时恢复；捕获本身只读。
4. `paper_stage_v2_subflows.json`
   - schema、implementation；
   - canonical business IDs 唯一、完整、顺序正确，无 duplicate/unknown/out-of-order row；
   - normalization upstream 精确为 completed；
   - target row的expected state由下述attempt矩阵决定，不再无条件写死为failed；
   - output paths 位于当前 project root，且存在性与 row 声明一致。
5. `stage_io_contract.json`
   - schema/implementation；
   - implemented subflows、order 和 trusted outputs 与下述state-specific ledger contract一致；
   - 不接受物理文件单方证明。
6. attempt-before control snapshot
   - manifest、IO、ledger逐个记录存在性；存在时必须是 regular file、可读、可获得原始 serialized bytes和SHA；
   - manifest不存在是合法的“旧不存在”状态；IO/ledger仍按当前 stage contract要求存在且有效；
   - snapshot只保存在本次 runner内存，不写 project；任何目录、不可读、读取中变化或SHA计算失败都在 reservation前返回 `preflight_rejected`，normalization调用次数为0；
   - guard持有期间，后续 backup只能消费这份 snapshot，不能在 action后重新读取所谓“当前旧状态”。
7. recovery policy
   - target/action allowlist；
   - current fingerprint 是否已被 reserved/completed/failed。

attempt observation矩阵固定为：

| RecoveryState | expected target/control contract | runner result | action | checkpoint mirror |
|---|---|---|---:|---|
| legacy/no attempt，或`eligibility=candidate_available, attempt_count=0, last_attempt absent` | target=`failed`；normalization upstream completed；IO不得信任新normalization generation；随后继续完整action lineage/bundle preflight | 通过后reservation；否则`preflight_rejected` | 最多1 | 由本次action结果决定 |
| `last_attempt.state=started` | target=`failed`；ledger/IO仍是attempt前可信组合，不得声明新normalization generation；任何partial completed row/IO均为结构冲突 | `incomplete_attempt` | 0 | trust triple=`true,false,false`；只允许recovery display，不同步stage truth |
| `last_attempt.state=failed` | canonical failed status strict readback通过；target=`failed`；ledger/IO/manifest与attempt前或已恢复组合一致；不得信任新normalization outputs | `repeated_attempt` | 0 | trust triple=`true,true,false`；允许mirror-only COW同步canonical stage truth |
| `last_attempt.state=completed` | canonical completed status strict readback通过；target=`completed`；manifest/ledger/IO共同声明normalization完成；四个canonical output SHA与`output_sha256_by_key`逐项一致；downstream仍invalidated | `repeated_attempt` | 0 | trust triple=`true,true,true`；允许mirror-only COW同步canonical stage truth及可信completed mirror字段 |

额外规则：

- terminal failed/completed observation只验证identity、RecoveryState和其state-specific canonical control contract；不得因action-only plan/raw/bundle后来缺失而执行cleanup、reservation或重新运行normalization。
- terminal state与target/ledger/IO/manifest/output hash任一冲突时返回`preflight_rejected`、三个trust均为false、checkpoint不改stage truth；不得用物理文件单独把冲突状态升级为repeated。
- 只有candidate/legacy candidate继续`codex_draft.py`完整lineage/bundle preflight并可能reservation。started/failed/completed在该分支之前已经terminal return。
- `repeated_attempt`只允许来自strict verified failed/completed terminal state，分别使用`true,true,false`与`true,true,true`；`incomplete_attempt`只允许来自strict verified started state，固定为`true,false,false`。

implementation一致性只在 snapshot、status、ledger、IO contract之间校验；不得为了补齐一个不存在的 request 字段而修改 `input_builder.py` 或 request schema。

`codex_draft.py` 负责 normalization lineage 校验，并提供一个只读 helper，组合已有 validators：

- `_load_planner_writer_context()`；
- `_resolve_frozen_writer_output_payload()`；
- `_resolve_frozen_writer_normalization_paper_plan()`；
- `_validate_writer_normalization_bundle()`；
- citation candidate set paper-plan SHA；
- governance/freeze anchor；
- plan、writer output、raw draft、writer draft bundle、normalization bundle 的 canonical paths 与 SHA。

runner 不复制 bundle 字段校验，不增加 `validate_only=True` 之类会膨胀的布尔 interface。

structural preflight mismatch 的结果：

```text
不重写 project status/ledger/manifest/IO/bundle
不 invalidate downstream
不删除/生成 normalization outputs
不调用模型
向 workflow 返回 structured recovery_outcome.result_code=preflight_rejected
只允许 workflow checkpoint 记录本次 host rejection
```

不能调用现有 `_persist_resume_terminal()` 去“记录”损坏结构，因为它会重写多个 project artifacts。

### 4.4 input lineage 与 attempt fingerprint

在完整 preflight 内构造 `input_lineage_sha256`：对一个 canonical JSON map 做 SHA-256，该 map 至少包含：

- experiment ID；
- request/input snapshot SHA；
- status/ledger/IO schema versions；
- paper plan SHA；
- writer output SHA；
- raw draft SHA；
- writer draft bundle SHA；
- normalization bundle SHA；
- citation candidate set SHA；
- artifact freeze anchor。

新增可运行时比较的整数常量：

```python
PAPER_STAGE_V2_NORMALIZATION_RECOVERY_POLICY_REVISION = 1
```

attempt fingerprint 是以下 canonical payload 的 SHA-256：

```text
target_subflow
+ action
+ input_lineage_sha256
+ relevant schema versions
+ normalization_recovery_policy_revision
```

明确排除：mtime、PID、时间戳、随机值、候选输出 SHA、自然语言 reason。`failure_code`不进入fingerprint且不替代policy revision；它只通过contracts中的有限replayable allowlist参与candidate eligibility，不能由自然语言异常临时生成。

规则：

- 同一 fingerprint 的 action 最多执行一次；
- `last_attempt.state` 为 `started/completed/failed` 均视为已消费；
- 相同 lineage + 相同 policy revision 再次进入时不执行 normalization；
- 修复会改变 recovery eligibility、normalization validation/canonicalization 或 transaction 行为时，必须递增 policy revision；
- 仅重启进程不 bump；
- stored revision 大于 current revision时返回 `recovery_policy_downgrade` terminal，不能把回退误当成新 attempt；
- current revision 大于 stored revision时形成新 fingerprint，可在相同 frozen inputs上获得一次新 attempt；
- revision 必须单调递增且不得复用旧值；非法/非整数 revision fail-closed；
- `attempt_count` 表示当前 fingerprint 已预留次数，P0 只允许 `0/1`，不是跨 policy 的无限 history。

### 4.5 durable attempt reservation

控制过程严格分四段：

1. `structural_preflight`
   - 除 guard 文件外无 project mutation；
   - 失败只返回 structured result。
2. `attempt_reservation`
   - 只在完整 preflight 通过后执行；
   - 在改变canonical status前，先从preflight捕获内容创建并验证pre-reservation status sibling backup；
   - 在内存构造started status，写入并验证sibling candidate，同时从同一serialized started内容创建并验证started-status sibling backup；
   - 两份backup与candidate均通过后，才以atomic replace提交canonical `last_attempt.state="started"`并readback验证；
   - candidate/backup/write/replace/readback任一点失败时action调用次数必须为0；若canonical可能已改变，从immutable pre-reservation backup复制并验证one-shot restore candidate，再replace candidate并验证原status SHA；backup本身不得作为replace source；成功后返回 `attempt_reservation_persist_failed`且不形成durable attempt；
   - pre-reservation status restore失败时返回 `control_state_restore_failed/control_state_trusted=false`，保留pre-reservation与started backup路径；
   - reservation成功后清理pre-reservation backup，保留已提前验证的started-status backup直到attempt terminal publication/restore完成。
3. `control_backup_preparation`
   - reservation readback通过后，确认提前创建的started-status backup仍匹配canonical started SHA；
   - 从 preflight捕获的 bytes为 attempt-before manifest、IO、ledger创建同目录 sibling backups；旧不存在只记录 absence，不创建空文件；
   - 每个 backup写后验证 regular-file类型和SHA；创建前再次确认 canonical仍匹配 preflight snapshot；
   - 任一点失败都不得调用 normalization build/commit，不得写 candidate/canonical output；通过下述共用helper将已预留 attempt持久化为 `failed/result_code=control_backup_failed`。
4. `attempt_result`
   - action/commit 成功后更新为 `completed`；
   - normalization build失败、commit失败且rollback成功、commit/rollback复合失败都通过下述共用helper发布`failed/result_code=recovery_attempt_failed`；
   - 已经成功提交的 canonical outputs不得为了 metadata 失败而删除。

三个失败入口只能调用一个runner-local helper，不得各自复制恢复代码：

```text
_persist_failed_attempt_or_restore_started(
  desired_result_code,
  failure_detail,
  control_state_trusted_if_failed_published,
  recovery_material_paths,
  verified_started_status_backup,
  expected_started_status_sha256,
)
```

该helper由以下分支共同使用：

- `control_backup_failed`；
- normalization build/commit/rollback failure；
- manifest/IO/ledger/completed-status control publication failure。

固定协议：

1. 在内存构造`eligibility=recovery_unavailable`、`attempt_count=1`、`last_attempt.state=failed`及期望result code的完整failed status；先调用strict State validator。
2. 写同目录failed-status sibling candidate，验证regular-file、可解析、精确SHA；然后atomic replace canonical status。
3. replace后重新readback并验证完整SHA与typed contract。成功才把failed generation视为canonical；此时可清理started backup，并返回原分支result code，trust triple=`true,true,false`。
4. candidate写、replace或replace后的readback/SHA/contract任一点失败，都不能猜测canonical当前值；从immutable started-status backup复制one-shot restore candidate，验证其SHA，再replace canonical并readback验证精确started SHA。
5. started restore成功时，保留本次原始failure outcome和composite persistence detail，trust triple=`true,false,false`；status仍是已消费的`started` generation，下一次相同fingerprint只能返回`incomplete_attempt`。只有完整restore验证后才可清理started backup。
6. failed发布与started restore均失败时，final outcome改为`control_state_restore_failed`且三个trust均为false，并只返回磁盘上仍存在且SHA已验证的immutable backup/candidate路径。
7. action在任何上述组合中都只调用一次；相同fingerprint后续调用action为0。immutable started backup在failed canonical readback或started restore readback成功前始终存在且不变。

若进程在 reservation 后退出，status 保留 `started`；下一次相同 fingerprint 直接返回 `incomplete_attempt`，不得重复执行。P0 的保证是防重复执行和防 downstream 信任，不宣称跨掉电的四文件原子性。

### 4.6 normalization 四文件 transaction：方案已选定

不再保留“candidate isolation 或 checkpoint/restore”二选一。唯一方案是：内存构建 + sibling candidates + verified backups + rollback。

`codex_draft.py` 将现有 `_materialize_writer_normalization_outputs()` 拆成两个内部步骤：

1. `build`
   - 复用现有 writer/word-budget/grounding/preview/record validation；
   - 在内存中构建四份已验证内容，不写 canonical output；
   - 所有 payload 使用原 canonical `paths`，因此 grounding 的 `paper_output_path`、record 的 normalized/grounding/preview paths 永远是 canonical paths，不是 candidate paths。
2. `commit`
   - 为每个 canonical target 在其同目录创建 sibling candidate，保证同 filesystem replace；
   - 写后验证 candidate 类型与 SHA；
   - 记录旧 target 的存在性、regular-file 类型和 SHA，并创建可恢复 backup；
   - 按固定顺序 replace：Markdown、grounding、preview、record；
   - replace 后验证四个 canonical SHA 与 candidate SHA 全部一致；
   - 只有四个都成功后才返回 committed result；
   - 任一 replace/post-commit verify 抛出可捕获异常时，恢复全部旧 target；每个旧target都从immutable backup复制并验证one-shot restore candidate，再replace candidate；原本不存在的 target 删除新文件；
   - rollback 后验证每个 target 的存在性、类型和旧 SHA；
   - rollback 失败返回 `original_error | rollback_failed:<detail>`，并列出磁盘上仍存在且SHA已验证的 preserved candidate/backup paths；不得列出已被replace消费的路径；
   - commit 成功且 canonical SHA 全通过：清理全部 candidate/backup；
   - commit 失败但 rollback 成功且旧存在性/类型/SHA 全恢复：清理全部 candidate/backup；
   - rollback 或 restore verification 失败：不得在 finally 无条件清理；immutable backups在整个canonical restore verification完成前不删除；保留全部可用 candidate/backup 作为人工恢复材料，existing status reason/notes 和 runner result返回其真实存在位置。

四个 canonical targets：

- `paper_codex_v2.md`；
- `paper_codex_v2_grounding.json`；
- `writer_normalization_preview.tex`；
- `writer_normalization_record.json`。

canonical normalization四件套的cleanup ownership必须从完整fresh调用链收回，而不只修改transaction helper：

- `run_writer_normalization_hydration()` 删除入口处的canonical normalization cleanup；
- `_cleanup_draft_outputs()` 不再调用`cleanup_writer_normalization_outputs()`，只清理planner/raw/writer/bundle等由它实际拥有的输出；
- `_cleanup_writer_outputs()` 不再调用`cleanup_writer_normalization_outputs()`，只清理raw writer output、writer bundle/status等writer-owned输出；
- repo-wide核验确认它只有上述三处caller；移除后直接删除`cleanup_writer_normalization_outputs()`，不保留dead utility，也不让transaction复用这个无条件删除helper；
- 四个canonical normalization targets的替换、rollback及“旧时不存在时删除新target”只能由本节transaction拥有。planner/writer fresh cleanup不得再跨越该ownership seam。

fresh 路径仍先生成新的 normalization bundle；resume 路径只能读取并验证既有 bundle，不得 materialize 覆盖它。为此，把 bundle materialization 从共享 `_complete_writer_normalization_hydration_subflow()` 中移到 fresh caller 的明确位置。旧canonical四件套可以在fresh planner/writer执行期间继续物理存在，但ledger/IO门禁不得把它们误报为本generation可信；只有normalization transaction成功才替换，build/commit失败则保持或恢复fresh入口前的旧存在性、类型与SHA。

事务边界的诚实限制：普通 Python/OSError/validation failure 必须精确 rollback；进程被强杀或机器掉电发生在第 N 次 replace 中间时，P0 不实现 transaction journal 自动恢复。durable reservation 会阻止再次执行，ledger/IO 不得声明新输出，后续调用返回 `incomplete_attempt`。若未来必须自动处理 hard-kill mid-commit，应另立经审查的 journal 方案，不在本轮暗中扩张。

### 4.7 output commit 后的 control-state publication

四个 canonical outputs commit成功后，不得继续调用现有分散的 `_complete_writer_normalization_hydration_subflow()` / `_persist_resume_progress()` / `_persist_resume_terminal()` 写入链。runner 使用一个局部、固定的 publication helper；不新增通用 persistence manager。

publication 前全部在内存构造：

- completed target row 和完整 subflows payload；
- trusted IO contract；
- normalization-completed manifest；
- recovery `completed` status payload。

publication只消费 §4.3 preflight捕获的 manifest/IO/ledger snapshot，以及 §4.5 在 action前创建并验证的 sibling backups；此时禁止重新读取 canonical文件并把 action后的内容误当作“旧状态”。精确 serialized `started` status及其 verified sibling backup也在 action前准备完成。audit 本轮不更新，保持旧文件，不调用会隐式重写 audit/manifest 的 terminal persister。

固定写入顺序：

```text
manifest
-> IO contract
-> subflows ledger
-> status recovery.completed（最后 commit marker）
```

规则：

1. status reservation `started` 是 control authority，不能回退成“未尝试”。
2. status completed 写入前，canonical outputs虽已存在，但仍为 untrusted；workflow不得报告完成。
3. manifest/IO/ledger 任一点失败，或 final status completed write/readback verification失败：
   - 恢复 manifest、IO、ledger到 attempt 前的存在性、类型和 SHA；每个existing旧文件均从immutable backup复制/验证one-shot restore candidate再replace，backup本身不移动；
   - canonical normalization outputs保留，但不进入 trusted IO/ledger；
   - 调用§4.5唯一`_persist_failed_attempt_or_restore_started()`发布并readback验证 recovery `failed/result_code=control_state_publish_failed`；
   - helper内部的failed publication或readback失败时，从immutable verified backup复制one-shot restore candidate，显式恢复reservation后的原始`started` status并验证其SHA；只有restore验证成功时，下一次才按 `incomplete_attempt` 处理；
   - 若 failed与 started两种 status都无法恢复，helper返回 original + `control_state_restore_failed` composite cause，保留 started-status backup及路径，并明确 canonical status/control state不可信；
   - completed `os.replace`成功后再注入 readback失败的路径必须由测试覆盖，不能只测试 replace前抛异常。
4. 只有 final status completed写入并 readback验证成功，workflow才返回 `completed_to_normalization`。
5. publication成功后，status、ledger、IO、manifest 和 canonical output hashes必须共同满足 completion contract。
6. audit 保持 attempt 前内容；它不是 recovery authority，也不能被本次 generic terminal persistence间接改写。
7. publication完成或 control-state成功恢复后清理 transient started-status backup；任何 status restore失败时必须保留。
8. manifest/IO/ledger control backups仅在 publication成功或完整恢复验证成功后清理；backup preparation失败时清理已验证为非唯一恢复副本的临时文件，任何 restore不确定性都保留路径。

这个协议处理可捕获的 persistence failure；hard kill/power loss仍遵循 reservation/incomplete-attempt限制，不宣称跨掉电多文件原子性。

### 4.8 status、result、checkpoint 的最小 metadata

`paper_stage_v2_status.json` 是唯一 durable recovery authority，但它不能兼任“本次调用结果”。`contracts.py` 在同一现有 Module中定义两个不同生命周期的 typed interface，不新增文件或 framework。

#### 4.8.1 `PaperStageV2RecoveryState`：只持久化到 `status.recovery`

可选 state只保留：

```text
schema_version
policy_revision
eligibility
decision_source
resume_target
failure_code
input_lineage_sha256
attempt_fingerprint?
attempt_count
last_attempt? {
  state
  started_at
  finished_at?
  result_code?
  output_sha256_by_key?
}
```

`last_attempt` 只有在 reservation 已成功持久化并 readback后才允许创建；`started` 时不得伪造 `finished_at/result_code`。`failure_code` 只表达稳定的 subflow/eligibility failure classification，不表达 host本次 decision。显式host intent继续由workflow dispatch事实与`decision_source=explicit_paper_reentry`表达；`eligibility`只表达磁盘status是否授权当前fingerprint执行一次action。

`PaperStageV2RecoveryState`字段类型单独固定为：

- `schema_version: str`，且精确等于 `PAPER_STAGE_V2_RECOVERY_SCHEMA_VERSION = "paper_stage_v2_recovery_v1"`，与仓库现有schema version字符串约定一致；
- `policy_revision: int`，初始值`1`、必须大于0，Python `bool`不得按`int`接受；
- `eligibility`严格只允许`candidate_available` / `recovery_unavailable`；删除语义不清的`requested`；
- `decision_source`仅允许 `fresh_failure_assessment` / `explicit_paper_reentry`；
- `resume_target`在P0仅允许 `writer_normalization_hydration`；
- `failure_code: str`，只允许contracts中声明的五个稳定failure-classification常量：四个§4.11 replayable codes，加一个`writer_normalization_recovery_unavailable`；具体不可恢复原因继续留在既有reason/notes；
- `attempt_count: int`且仅允许`0/1`，`bool`非法；
- hashes为小写64字符SHA-256字符串；timestamps为带`Z`或显式`+00:00`的UTC ISO-8601字符串；
- `last_attempt.state`仅允许`started/completed/failed`，可选finished/result/hash字段仍服从state对应约束；
- `output_sha256_by_key: dict[str, str]`；
- 不包含`control_state_trusted`或`recovery_material_paths`。

candidate predicate和state transition写死为：

1. `eligibility=candidate_available`当且仅当`attempt_count=0`、不存在`last_attempt`、`attempt_fingerprint`与`input_lineage_sha256`均为合法非空SHA，且`failure_code`属于§4.11 allowlisted replayable normalization failures。任何`candidate_available + last_attempt`组合非法。
2. `eligibility=recovery_unavailable, attempt_count=0, last_attempt absent`表示fresh已判定不可恢复；此时`attempt_fingerprint`必须缺失，不能保留任何可被caller误作action授权的executable fingerprint。diagnostic lineage可以保留，但不能单独授权action。
3. reservation提交时同一原子status generation把`eligibility`改为`recovery_unavailable`、`attempt_count`改为`1`并创建`last_attempt.state=started`；已消费状态保留fingerprint用于重复/中断判定，但eligibility不再宣称candidate。
4. `last_attempt.state=started`必须有`started_at`，且禁止`finished_at/result_code/output_sha256_by_key`。
5. `last_attempt.state=failed`必须有`started_at/finished_at`，`result_code`只允许`control_backup_failed/recovery_attempt_failed/control_state_publish_failed`，禁止`output_sha256_by_key`。
6. `last_attempt.state=completed`必须有`started_at/finished_at`、`result_code=completed_to_normalization`，并要求`output_sha256_by_key`精确包含`paper_codex_v2/paper_codex_v2_grounding/writer_normalization_preview/writer_normalization_record`四个key及合法SHA，不允许缺失/额外key。
7. completed/failed只更新同一已消费`last_attempt`，eligibility继续为`recovery_unavailable`。新policy revision需要新fingerprint时，先构造并严格验证新的candidate generation，再在同一调用内reservation；不能复用旧completed/failed candidate。
8. preflight rejection、downgrade、contention、lock unavailable不修改已有eligibility/attempt。transient Outcome丢失并重载status后，candidate predicate必须得到同一答案。

非法类型、未知enum或上述非法字段组合一律fail-closed，不做字符串truthiness或整数coercion。

#### 4.8.2 `PaperStageV2RecoveryOutcome`：transient host result

runner通过 `runner_result["recovery_outcome"]` 返回，workflow finalization消费；它不写入 status/ledger/manifest/IO，也不是第二份 attempt authority：

```text
result_code
decision_source
resume_target
control_state_trusted
checkpoint_stage_truth_trusted
checkpoint_completed_fields_trusted
recovery_material_paths
```

- `control_state_trusted`只描述 paper project中的 status/manifest/IO/ledger组合；checkpoint mirror是否失败由 checkpoint-specific result code表达。
- `checkpoint_stage_truth_trusted: bool`只表示runner result中的`reason/success/published`是否来自本次readback-verified canonical status，允许workflow更新checkpoint stage-truth；它不是attempt authority。preflight/not-applicable/downgrade/contention/lock/contract error，以及failed-status发布失败后仅恢复到started的分支必须为`false`。
- `checkpoint_completed_fields_trusted: bool`只表示completed-only paper path/source/status/manifest/subflow/IO mirror fields来自strict verified completed generation。它解决同一`repeated_attempt`下failed与completed的checkpoint范围判别，不允许workflow读取durable last_attempt或按非空字段猜测；`true`必然蕴含另两个trust均为`true`。
- `recovery_material_paths: dict[str, str]` 是稳定 key到 preserved candidate/backup path的 map；无材料时为空 map，不保存内容副本。
- `result_code`与`decision_source/resume_target`均为有限enum string；Outcome的`decision_source`允许State中的两个值以及仅与`recovery_contract_error`配对的`contract_validation`；三个trust字段均为精确`bool`；Outcome不包含`schema_version/policy_revision/attempt_count/last_attempt`。
- workflow禁止读取 `last_attempt.result_code`来判断本次调用，也禁止解析 `reason`。
- `_result_payload()` 在已有 trusted status时可接收 optional outcome；lock/preflight等无法信任 status的终止路径使用一个 runner内的最小 recovery-terminal result builder，只返回既有稳定 envelope字段与 `recovery_outcome`，不读取物理 downstream artifacts。

有限 result-code集合固定为四类：

1. 本次没有新 durable attempt，`attempt_count/last_attempt`保持原样：
   - `candidate_available`；
   - `recovery_unavailable`；
   - `paper_reentry_not_applicable`；
   - `preflight_rejected`；
   - `recovery_policy_downgrade`；
   - `repeated_attempt`；
   - `incomplete_attempt`；
   - `attempt_reservation_persist_failed`；
   - `paper_stage_v2_concurrent_session`；
   - `paper_stage_v2_session_lock_unavailable`。
2. reservation 已成功；在 control state仍可持久时同步写入 `last_attempt.result_code`并返回 outcome：
   - `control_backup_failed`；
   - `recovery_attempt_failed`；
   - `control_state_publish_failed`；
   - `control_state_restore_failed`（status本身不可信时只保证 transient outcome）；
   - `completed_to_normalization`。
3. workflow checkpoint finalization派生的 transient outcome；不回写 status attempt：
   - `checkpoint_patch_rejected`；
   - `checkpoint_backup_failed`；
   - `checkpoint_concurrent_update`；
   - `checkpoint_persist_failed_restored`；
   - `checkpoint_restore_failed`。
4. strict contract validation唯一合法的replacement outcome：
   - `recovery_contract_error`。

`recovery_contract_error`只能由contracts中的纯builder在State/Outcome strict validator拒绝输入时构造，不能作为普通业务分支手写。replacement固定使用`decision_source=contract_validation`、`resume_target=writer_normalization_hydration`、三个trust均为`false`和空`recovery_material_paths`，并由测试证明其自身永远满足strict Outcome contract。出现该code后：

- 不写project status/ledger/manifest/IO，不读取downstream物理文件，不调用scaffold builder；
- re-entry checkpoint completed/patch/save/restore调用次数均为0，避免把非法raw object写入checkpoint；
- single finalizer只输出一次`PAPER_RECOVERY_CONTRACT_ERROR` stdout和一次memory finding；
- workflow收到未知/非法raw outcome时先丢弃raw object，再使用上述合法replacement，不能递归校验同一个非法值或临时发明code。

为保证runner侧contract error不在写盘后才暴露，所有将要持久化的State必须在candidate write前验证；与该分支配对的Outcome template也必须在reservation/action/control publication开始前完成strict validation，动态路径只允许从已验证的稳定key集合填入并再次验证后返回。workflow对外部/mock/旧runner传来的非法raw Outcome只能保证“不再新增project/checkpoint mutation”，不能假装回滚一个不服从本契约的未知caller此前可能已做的修改。

#### 4.8.3 `result_code × trust` 完整合法矩阵

三个bool按顺序缩写为`(control_state_trusted, checkpoint_stage_truth_trusted, checkpoint_completed_fields_trusted)`。全局不变量为`completed-fields trust => stage-truth trust => control trust`；因此`false,true,*`、`*,false,true`等组合全部非法。其余合法组合固定如下，表外组合一律由strict Outcome validator拒绝：

| result code | 合法 trust triple | 精确语义 |
|---|---|---|
| `candidate_available` | `(true, true, false)` | candidate State与fresh failed status均已readback验证 |
| `recovery_unavailable` | `(true, true, false)`或`(false, false, false)` | 前者为unavailable State已可靠持久化；后者仅用于fresh rollback/output control已不可信 |
| `paper_reentry_not_applicable` / `preflight_rejected` / `recovery_policy_downgrade` | `(false, false, false)` | 不以未完成的preflight数据更新stage truth |
| `repeated_attempt` | `(true, true, false)`或`(true, true, true)` | 分别对应strict verified failed与completed terminal observation |
| `incomplete_attempt` | `(true, false, false)` | strict verified started reservation，但本次无法证明terminal stage truth |
| `attempt_reservation_persist_failed` | `(true, false, false)` | pre-reservation canonical status已精确恢复；无durable新attempt |
| `paper_stage_v2_concurrent_session` / `paper_stage_v2_session_lock_unavailable` | `(false, false, false)` | loser/lock infrastructure路径不读取或声明canonical stage truth |
| `control_backup_failed` | `(true, true, false)`或`(true, false, false)` | failed status成功发布时为前者；failed发布失败但started精确恢复时为后者 |
| `recovery_attempt_failed` | `(true, true, false)`、`(true, false, false)`或`(false, false, false)` | failed status发布、started恢复、rollback/output不可信三类结果 |
| `control_state_publish_failed` | `(true, true, false)`或`(true, false, false)` | control恢复且failed status发布，或仅started status恢复 |
| `control_state_restore_failed` | `(false, false, false)` | canonical control组合不可证明 |
| `completed_to_normalization` | `(true, true, true)` | status/manifest/ledger/IO/output hashes共同完成 |
| `checkpoint_patch_rejected` / `checkpoint_backup_failed` / `checkpoint_concurrent_update` / `checkpoint_persist_failed_restored` | 继承runner triple，只允许`(false,false,false)`、`(true,false,false)`、`(true,true,false)`、`(true,true,true)` | checkpoint失败不改变paper project truth |
| `checkpoint_restore_failed` | 同上 | 同时必须遵守checkpoint material-key集合 |
| `recovery_contract_error` | `(false, false, false)` | 非法raw contract已丢弃 |

runner result builder必须按实际已验证generation选择唯一triple；workflow不得根据自然语言reason或字段非空修正trust。failed/completed `repeated_attempt`虽然action=0，均可同步stage truth，但只有completed triple的第三位为true并允许completed-only mirror fields；started只能走`incomplete_attempt/true,false,false`。

#### 4.8.4 `recovery_material_paths` 稳定key与按result约束

合法key全集固定为：

```text
checkpoint_backup
checkpoint_restore_candidate
pre_reservation_status_backup
started_status_backup
status_restore_candidate
manifest_backup
manifest_restore_candidate
io_contract_backup
io_contract_restore_candidate
subflows_backup
subflows_restore_candidate
normalization_markdown_backup
normalization_markdown_restore_candidate
normalization_markdown_canonical
normalization_grounding_backup
normalization_grounding_restore_candidate
normalization_grounding_canonical
normalization_preview_backup
normalization_preview_restore_candidate
normalization_preview_canonical
normalization_record_backup
normalization_record_restore_candidate
normalization_record_canonical
```

不使用模糊的`unexpected`或单数`unrestored_canonical_target`；四个target分别有稳定key，避免多个未恢复文件互相覆盖。按result允许集合固定为：

| result code | 允许的material key组 |
|---|---|
| `checkpoint_patch_rejected` / `checkpoint_backup_failed` / `checkpoint_concurrent_update` / `checkpoint_persist_failed_restored` | 只能原样继承已经通过strict validation的provisional runner material map；checkpoint阶段不得新增非checkpoint key |
| `checkpoint_restore_failed` | 上述继承map，加本次真实存在的`checkpoint_*`；finalizer必须证明非checkpoint entries与provisional map逐项相同 |
| `control_state_restore_failed` | status/control组；若同一次normalization rollback也不确定，可同时包含`normalization_*` |
| `recovery_attempt_failed` | 仅在`control_state_trusted=false`时允许`normalization_*`，否则必须为空 |
| `recovery_unavailable` | 仅在fresh rollback verification失败且trust=`false,false,false`时允许`normalization_*`，否则必须为空；fresh control restore失败必须升级为`control_state_restore_failed` |
| 所有其他result codes | 必须为空map |

producer与consumer责任分开：

- runner/checkpoint producer只能填入本次实际创建或确认未恢复的路径；return前验证key合法、路径仍存在、regular file和producer已知SHA；已被`os.replace`消费的candidate不得返回。
- contracts pure validator验证exact key集合、按result允许集合、string/non-empty/absolute path形状，不访问filesystem。
- 对checkpoint-derived result，pure validator只能验证“noncheckpoint key属于某个合法runner material group”；finalizer必须持有provisional Outcome并做逐项相等cross-outcome校验，不能要求pure validator证明它看不到的继承来源。
- workflow消费时对每个非空path执行`Path.resolve(strict=True)`，拒绝目录、非regular file、symlink/`..`越界、未知key；`checkpoint_*`必须位于canonical checkpoint父目录，其余key必须位于当前paper project root。
- workflow检查通过后才按key排序展示；任一key/path/containment错误转为合法`recovery_contract_error`，不得把任意现存路径当恢复材料。
- checkpoint-specific effective outcome合成时先保存strict validated provisional runner map；非checkpoint entries只能逐项继承，不得因result code变化而丢失人工恢复材料或注入新路径。
- SHA正确性仍由producer负责；不把backup descriptor或内容副本扩张进Outcome/status。

删除原计划中的：

- `failure_type`；
- `budget_remaining`；
- `next_allowed_action`；
- 无限 `history`；
- 泛化 `result`；
- 单数 `candidate_output_sha256`。

`budget_remaining` 可由 `1 - attempt_count` 派生。`output_sha256_by_key` 只在成功提交后写入。所有 result code constants与两个 TypedDict都定义在现有 `contracts.py`；caller不得临时扩展未声明字段。

其他持久化位置：

- subflow row 不复制 recovery object；继续只使用现有 `completed/failed/not_implemented/blocked` 和 outputs/notes；
- manifest 不保存 recovery summary；
- IO contract 不保存 recovery metadata，只反映可信 outputs；
- audit 不新增 recovery artifact；需要展示时从 status/terminal result 构造；
- runner result只返回当前最小 `recovery_outcome`，供 workflow使用；持久 `recovery` state不复制到 result；
- checkpoint新增的recovery镜像只包含 `paper_stage_recovery_result`、`paper_stage_recovery_target`、`paper_stage_recovery_decision_source`，不保存第二份 attempt history/fingerprint authority；既有`paper_stage_reason/success/published`仍是stage-truth镜像，只按§4.9可信status门禁更新。

status中所有 downstream summary/path/count/status还必须服从当前 trusted control state：

1. `build_status_payload()` 接受当前准备发布的 in-memory trusted IO contract，不能为了 status构建而读取尚未发布的旧 IO作为 authority。
2. citation verification、content review、promote、compile/page budget、render/PDF review、route audit、publish gate等 summary只有在：
   - 对应 canonical subflow row精确为 `completed`；
   - 该 summary依赖的 output paths被同一 trusted IO contract接纳；
   两个条件同时成立时才填充。
3. 物理 stale verdict/issue/route/publish文件存在但 ledger/IO已 invalidated时，status中的相关 verdict、path、count、summary、cached `current_*`值全部清空。
4. `_build_terminal_report()`不得再次独立读取citation verdict、page-budget record、figure/table inventory、promote record或compile record作为authority；它改为接收由`build_status_payload()`按同一canonical row + in-memory trusted IO门禁后得到的summaries/materialization facts。fresh与resume必须调用同一个入口。
5. ledger/IO invalidated时，下列嵌套字段也必须与顶层同时清空/归零，不得形成payload内部矛盾：
   - `terminal_report.body_citation_summary`；
   - `terminal_report.final_body_citation_count`；
   - `terminal_report.final_page_budget_result`；
   - `terminal_report.active_canonical_version.promote_record_path`及对应SHA；
   - `terminal_report.active_canonical_version.compile_record_path`及对应SHA。
6. normalization recovery publication不得把 invalidation前缓存的 downstream状态参数传入新 status。
7. 不删除 stale物理文件；只是不把它们声明为 trusted事实。upstream figure/table facts若仍被当前row+IO信任可继续使用；不得因本轮只修downstream而把所有物理文件一刀切清空。

workflow 禁止解析 `reason`。P0 的 `failure_code` 使用稳定的 subflow-level code，原异常详情继续保留在既有 status reason/notes，不把自然语言错误当控制信号。fresh candidate的生成受 §4.11严格约束。

### 4.9 early re-entry checkpoint copy-on-write

early paper re-entry必须同时保存：

- 初次 `load_checkpoint()`得到的完整 outer checkpoint envelope（当前代码中的 `cp_data`）；
- 其中完整 data payload（当前代码中的 `cp_payload = cp_data["data"]`）；
- canonical checkpoint文件的原始 bytes与SHA。

paper resume结束后不得调用 `build_experiment_checkpoint_payload()` 以空/残缺 `experiment_results` 重建数据；使用 `deepcopy(original_checkpoint_data)` 并只更新以下 allowlist：

始终允许更新：

- `paper_stage_recovery_result`；
- `paper_stage_recovery_target`；
- `paper_stage_recovery_decision_source`。

仅当runner返回的Outcome通过strict validator、`checkpoint_stage_truth_trusted=true`，且outer result中的`reason/success/published`来自本次canonical status readback时允许更新：

- `paper_stage_reason`；
- `paper_stage_success`；
- `paper_stage_published`。

`preflight_rejected`、`paper_reentry_not_applicable`、`recovery_policy_downgrade`、`incomplete_attempt`、contention/lock failure、`recovery_contract_error`，以及failed-status发布失败后只恢复到started的分支均不得覆盖这三个stage-truth字段。它们即使更新recovery display，也必须原样保留checkpoint中先前可信的paper-stage truth。

`repeated_attempt`不能按result code一刀切：

- 它只允许由§4.3 strict verified `last_attempt.state=failed/completed`产生，前两个trust均为true；因此允许从本次readback-verified canonical status mirror `paper_stage_reason/success/published`。第三个trust仅completed为true。
- `last_attempt.state=started`不得返回repeated，只能返回`incomplete_attempt/true,false,false`并保留旧stage truth。
- terminal repeated调用只做observation + checkpoint COW；normalization action、invalidation、bundle materialization和project status rewrite均为0。

仅本次`completed_to_normalization`，或`repeated_attempt`观察到strict verified completed generation，且runner返回非空可信值时允许更新：

- `paper_path`；
- `paper_source_mode`；
- `multimodal_status_path`；
- `multimodal_manifest_path`；
- `paper_stage_v2_status_path`；
- `paper_stage_v2_subflow_status_path`；
- `paper_stage_v2_io_contract_path`。

failed terminal repeated只同步stage truth和三个recovery display，不更新上述completed-only materialization fields。completed terminal repeated允许同步这些字段，确保第一次checkpoint保存失败并恢复T0后，下一次零action调用能够让整个允许镜像集合收敛，而不只是reason/success/published。

除此之外的 data字段全部保持 canonical-JSON语义不变，尤其是：

- `stages`；
- `benchmark_evidence_bundle`；
- `experiment_objective` / execution package；
- `resume_context`；
- `key_findings`；
- `final_closure` / materials handoff；
- `follow_up_experiment_plan`；
- `stage_loop`；
- literature/hypothesis/experiment state。

checkpoint patch使用固定的 fail-before-write/restore协议：

1. 构造 `patched_data` 后先调用现有 `validate_stage_payload("paper", patched_data)`，取得 `is_valid, normalized_patched_data, errors`；不修改 `stage_io_schema.py`。
2. 在任何 checkpoint文件写入前比较：
   - original checkpoint data排除 allowlist后的 canonical SHA；
   - `normalized_patched_data`排除 allowlist后的 canonical SHA。
3. `is_valid=false`、masked SHA不等或allowlist值未保持预期时，返回 transient `checkpoint_patch_rejected`；不得调用 `save_checkpoint()`，并验证原 checkpoint文件SHA不变。
4. checkpoint finalization开始时第一次重新读取canonical checkpoint：必须仍是regular file、可解析，完整文件SHA必须等于初次T0捕获SHA。若不同，返回`checkpoint_concurrent_update`，`save_checkpoint()`调用次数0，保持当前较新文件不变，不使用T0旧快照覆盖。
5. 第一次freshness check通过后，从刚读取的current canonical bytes在同目录创建verified immutable backup `B`；验证regular-file类型与完整SHA等于T0。创建或验证失败返回 `checkpoint_backup_failed`，`save_checkpoint()`调用次数必须为0，原checkpoint SHA不变。
6. backup完成后、调用save前第二次重新读取canonical并比较完整SHA与T0。若不同，删除已确认只是T0副本且未参与restore的`B`，返回`checkpoint_concurrent_update`，save=0，保留当前较新canonical；不得把`B`当作当前文件的backup。
7. 两次freshness check和backup均通过后，只把已经验证的 `normalized_patched_data`交给现有 `ExperimentCheckpoint.save_checkpoint(..., "paper", normalized_patched_data)`；不修改 `checkpoint.py`。
8. 保存后用现有 `load_checkpoint()` readback并验证 outer experiment ID、stage、allowlist预期值和非allowlist masked SHA。
9. `save_checkpoint()`异常、readback失败、outer identity/stage错误、allowlist错误或post-save masked SHA mismatch时，先检查canonical是否已经精确等于T0；若是，视为原状态已保持。否则从immutable `B`复制出one-shot restore candidate `R`，验证`R`类型/SHA后调用现有`atomic_replace(R, canonical)`；绝不能直接`atomic_replace(B, canonical)`。
10. restore后验证canonical完整SHA与parsed outer envelope。整个verification成功前`B`保持存在且不变；不得调用 `save_checkpoint()`做恢复，因为它会再次schema-normalize并更改timestamp。
11. 原状态保持/restore验证成功时返回 `checkpoint_persist_failed_restored`，不显示 recovery completed；随后才删除`B`并清理`R`残留。
12. restore replace或canonical readback/SHA/parse verification失败时返回 `checkpoint_restore_failed`，保留仍存在且SHA等于T0的immutable `B`；`recovery_material_paths`必须指向这个真实存在的path，必要时同时保留未消费的`R`，并禁止 recovery-completed presentation。
13. 正常save/readback成功时才删除`B`。`completed_to_normalization`、trusted terminal `repeated_attempt`、`preflight_rejected`、`paper_reentry_not_applicable`、`recovery_policy_downgrade`均走相同write-before masked-SHA/freshness规则；但只有确实需要镜像字段变化时才保存，并严格遵守stage-truth trust门禁。contention/lock-unavailable与`recovery_contract_error`完全跳过checkpoint mutation。
14. 若第一次`completed_to_normalization`的checkpoint save/readback失败并恢复T0，paper project已completed这一事实不回滚。下一次explicit re-entry必须命中§4.3 completed terminal observation，返回trusted `repeated_attempt`、action=0，并以原79-key payload做一次mirror-only COW；save/readback成功后checkpoint stage truth、completed-only mirror fields和recovery display与canonical status收敛。

`checkpoint.py` 继续使用非原子普通写，因此 hard kill/power loss发生在 checkpoint save中间仍是 residual；第二次SHA检查结束到普通save开始仍存在不可消除的TOCTOU窗口，本轮不伪装成CAS，也不增加全局 checkpoint journal/lock。上述双检查只拒绝已经发生且可观察的中途更新。paper project status仍是 recovery authority，checkpoint只是host mirror。

### 4.10 单一 workflow finalization 与 recovery 展示

将 `discovery_loop.py` 当前 runner调用之后的 result normalization、stdout、memory finding、checkpoint persistence（当前约 `11963-12071`）原地提取为一个 private result-finalization Module。它由 fresh `_run_multimodal_only_paper_stage()` 和 explicit paper early re-entry共同调用；不新增文件、class、adapter package或第二套 runner。

该 Module统一拥有：

1. `paper_stage_impl/reason/success/published/gate_decision` normalization；
2. fresh success/publish-blocked/upstream-rework/scaffold mapping；
3. `recovery_outcome.result_code` 到 stdout/status code/memory code/result text的唯一显式 mapping；
4. fresh `build_experiment_checkpoint_payload()`策略，或re-entry §4.9 checkpoint copy-on-write策略；
5. re-entry checkpoint finalization失败时派生 `checkpoint_patch_rejected`、`checkpoint_backup_failed`、`checkpoint_concurrent_update`、`checkpoint_persist_failed_restored`、`checkpoint_restore_failed` effective outcome；fresh checkpoint异常不伪装成这些recovery-specific codes。

副作用顺序固定，不能机械保留当前`stdout -> memory -> checkpoint`顺序：

```text
1. normalize runner result，仅保存在内存
2. 构造 provisional runner recovery outcome / fresh mapping，仅保存在内存
3. 执行 fresh checkpoint build-save，或re-entry patch/freshness/backup/save/readback/restore
4. checkpoint结果与runner结果合成为唯一 final effective outcome
5. 根据final effective outcome生成一次terminal stdout payload和一次memory finding payload
6. terminal stdout只输出一次
7. memory.add_finding只调用一次
```

约束：

- 不允许 early branch复制第二份 print、`memory.add_finding()`或checkpoint block；
- fresh无 `recovery_outcome`时保留现有 mapping；只要存在 recovery outcome，就不得落入 `PAPER_SCAFFOLD_ONLY`；
- 所有有限 recovery codes必须有显式 mapping；未知 code fail-closed为 `PAPER_RECOVERY_CONTRACT_ERROR`，不解析 reason、不标 scaffold；
- State validator失败、Outcome validator失败或workflow收到非法/未知raw outcome时，先构造contracts定义的合法`recovery_contract_error` replacement；该code跳过project status、downstream物理读取和checkpoint mutation，再按本节顺序只展示一次contract failure；
- `paper_stage_v2_concurrent_session`与`paper_stage_v2_session_lock_unavailable`只展示/记录host结果，不写recovery checkpoint mirror；loser不得覆盖winner的checkpoint；
- finalizer不读取 `status.recovery.last_attempt.result_code`决定本次展示，只消费 transient outcome；
- checkpoint patch/concurrent-update/restore失败时使用checkpoint-specific presentation，不能继续显示 runner原 `completed_to_normalization`；checkpoint完成前不得打印任何success/completed terminal消息或写completed memory finding；
- fresh与resume都遵循“checkpoint先于terminal stdout/memory”；fresh checkpoint抛错时不得先留下`PAPER_READY`或scaffold finding；
- final effective outcome的`recovery_material_paths`非空时，只保留磁盘上真实存在的paths，按稳定key排序渲染`key=path`；failure stdout必须打印，且同一次memory finding的`result`和`analysis`都必须记录；
- material paths不写checkpoint、不复制到status；stdout与唯一memory finding是`_run_multimodal_only_paper_stage() -> None`返回模型下的host可观测入口，不形成新的recovery authority。
- finalizer只有在strict Outcome明确`checkpoint_stage_truth_trusted=true`时，才从runner result patch `paper_stage_reason/success/published`；只有`checkpoint_completed_fields_trusted=true`时才patch completed-only fields；否则分别保留原值。contracts validator校验三个flag的精确bool及code组合；workflow消费seam再交叉校验outer result确有对应canonical-derived fields，缺失时改为合法`recovery_contract_error`，不能让只看Outcome的pure validator假装验证它看不到的数据。

fresh checkpoint build/save异常采用唯一的非recovery语义，不增加result code：

```text
fresh build_experiment_checkpoint_payload / save_checkpoint raises
-> 原异常类型与消息向上抛出
-> 不构造PaperStageV2RecoveryOutcome
-> 不生成PAPER_READY / publish-blocked / scaffold terminal stdout
-> memory.add_finding调用0次
-> 不把checkpoint IO/serialization failure改写成paper-stage scientific failure
-> runner已经产生的paper project artifacts保持其真实状态
```

该规则同时适用于fresh runner provisional mapping为ready、publish-blocked/upstream-rework和scaffold/failure。异常发生前只允许内存中的provisional mapping，不允许任何terminal paper presentation副作用。由于当前fresh checkpoint没有T0/B/R，本轮不为它发明recovery checkpoint code或局部restore协议；普通写可能留下部分checkpoint仍是明确residual，异常传播给上层处理。re-entry COW错误继续使用§4.9现有checkpoint-specific outcomes，二者不得混用。

normalization recovery成功后：

- `writer_normalization_hydration=completed`；
- citation verification 及之后保持 invalidated/not implemented；
- `success=false`；
- `published=false`；
- result code 为 `completed_to_normalization`；
- 不调用 citation verification、promote、compile、page budget、render、PDF review、route audit 或 publish gate。

workflow 不能再把它显示成普通 failure/scaffold。应打印：

```text
[PAPER] Deterministic recovery completed through writer_normalization_hydration; downstream paper stages remain pending.
```

memory/checkpoint 使用 recovery-aware code/result，例如 `PAPER_RECOVERY_COMPLETED_TO_NORMALIZATION` / `Paper Normalization Recovered`，但不得写成 `PAPER_READY` 或“paper generated”。其他 terminal outcome使用同一 mapping生成 recovery-specific code；`preflight_rejected`、`paper_reentry_not_applicable`、`incomplete_attempt`、`recovery_policy_downgrade`、`control_state_restore_failed`和checkpoint failure均不得写成“Paper Stage Scaffolded”。

### 4.11 fresh recovery candidate eligibility

`candidate_available` 只能在以下事实全部成立时写入：

- frozen request/input snapshot自洽；
- upstream ledger/IO自洽；
- paper plan、writer output、raw draft、writer draft bundle存在且 lineage有效；
- normalization bundle已成功写入、readback，并通过现有只读 bundle/lineage validation；
- failure精确发生在 bundle-ready之后的 normalization build/validation，或四文件 commit且 rollback已成功验证的可重放 seam；
- canonical scientific/control state仍可信，没有 rollback/control-publication failure。

“写入”在这里同时指：

- transient Outcome的`result_code=candidate_available`；
- canonical status中的`recovery.eligibility=candidate_available`，并满足§4.8唯一candidate predicate。

二者必须来自同一内存State/Outcome判定并分别通过strict validator；进程退出导致transient Outcome丢失后，下一次caller只凭canonical status仍能得到完全相同的eligibility。contracts中的replayable normalization `failure_code` allowlist固定为：

```text
writer_normalization_build_failed
writer_normalization_validation_failed
writer_normalization_commit_failed_rollback_succeeded
writer_normalization_legacy_failure_artifacts_valid
```

最后一项只用于旧status没有recovery object、但explicit re-entry的完整structural/lineage preflight证明target row确为normalization失败且frozen bundle可重放的迁移路径；它不能仅从自然语言reason推断。具体异常如`writer_appendix_stub_missing`保留在既有reason/notes，不直接成为控制code。bundle failure、lineage invalid、rollback unverified、publication failure和未知code均不在allowlist，并分别收敛到稳定的unavailable classification或attempt result，不允许caller临时把原异常字符串加入allowlist。

`eligibility=recovery_unavailable`的唯一State-level classification为：

```text
writer_normalization_recovery_unavailable
```

因此完整`failure_code`闭集正好是上述4个replayable codes加这1个unavailable code。bundle write/schema/path/SHA、upstream lineage、rollback verification、control publication或outside-seam的具体原因只写既有reason/notes；不得为每个异常继续增加控制码。reservation后的失败由`last_attempt.result_code`/transient Outcome表达，不改写State-level failure classification。

为此 fresh caller必须把 bundle materialization/readback-validation与 normalization action分成两个明确 try/catch阶段；不能在包住二者的外层 catch中无条件附加 candidate。

以下情况一律使用 `recovery_unavailable`，不得宣传可 resume：

- normalization bundle write失败；
- bundle缺失、schema/path/SHA/visible boundary损坏；
- upstream/frozen lineage不自洽；
- rollback或restore verification失败；
- output commit后的 control-state publication失败；
- failure不在 P0 allowlisted normalization seam。

fresh将`recovery_unavailable`持久化时必须使用`eligibility=recovery_unavailable`、`attempt_count=0`、无`last_attempt`且无`attempt_fingerprint`；不得留下能授权action的fingerprint。workflow只消费 runner返回的结构化 `recovery_outcome.result_code`，不解析错误文本。`recovery_unavailable`不触发 same-unit retry，也不允许下一次 explicit re-entry绕过严格 preflight。

## 5. 最终文件级改造单

### P0-1 — `core/paper_stage_v2/runner.py`

**必改；现有 control seam。**

1. 将 fresh/resume 现有主体机械下沉为 private locked implementations；两个公开函数保留原 interface。
2. 新增一个 runner-owned per-experiment session guard，两个公开入口共同使用。
3. resume 只用 caller experiment ID定位 project；持锁后加载磁盘 `stage_request.json` 作为 frozen authority。
4. caller/checkpoint只比较 experiment ID、goal、hypothesis、domain；不重建或比较完整 current request/experiment results。
5. 用 frozen request重算 request及内部 payload hashes并与 input snapshot核对；implementation只在 snapshot/status/ledger/IO之间核对。
6. resume 在任何 invalidation/persistence 前完成 runner structural preflight。
7. structural preflight先strict读取RecoveryState并分类legacy candidate/candidate/started/failed/completed，再按§4.3矩阵验证不同target/ledger/IO/manifest/output contract；禁止在分类前无条件要求target=`failed`。
8. 加固现有 ledger load/assert：schema、唯一性、完整性、顺序、path containment、status/IO consistency；candidate/started/failed要求target failed，completed要求target completed及四输出hash一致。
9. normalization lineage 委托 `codex_draft.py` 的只读 helper，不复制 validator；只有candidate/legacy candidate进入action-lineage preflight。
10. normalization resume 验证既有 bundle；不再先调用 `materialize_writer_normalization_bundle()`。
11. 计算 input lineage/fingerprint/policy revision，并在 action 前原子写 status reservation；运行时拒绝 revision downgrade。
12. 相同 fingerprint 的started返回`incomplete_attempt/true,false,false`；failed/completed在state-specific control contract验证后分别返回`repeated_attempt/true,true,false`与`repeated_attempt/true,true,true`；三者action均为0，terminal failed/completed允许workflow做mirror-only checkpoint convergence。
13. reservation canonical replace前准备并验证pre-reservation immutable backup、started candidate与started immutable backup；restore一律从backup复制one-shot candidate，replace/readback失败时在action=0前提下恢复原status，restore失败返回untrusted outcome且backup仍存在。
14. structural preflight只读捕获 manifest/IO/ledger旧存在性、类型、serialized bytes和SHA；目录/不可读/读取漂移在reservation前拒绝。
15. reservation后、normalization action前，用捕获内容创建并验证control sibling backups；失败时action调用次数为0，结果为 `control_backup_failed`。
16. 四文件 commit后按 4.7固定 protocol消费既有immutable backups的复制candidate发布/恢复 manifest、IO、ledger，并以 status completed为最后 marker；completion失败时先写/验证 failed，失败则显式恢复/验证 started，不能移动唯一backup或假定旧值仍在。
17. 实现唯一runner-local `_persist_failed_attempt_or_restore_started()`；`control_backup_failed`、normalization build/commit/rollback failure、control publication failure全部调用它，严格执行failed candidate/replace/readback → immutable started backup复制one-shot candidate → started replace/readback → `control_state_restore_failed`链。
18. fresh bundle phase与 action phase分开；只有满足 4.11 eligibility才同时在status持久化`eligibility=candidate_available`并返回同名Outcome，其他 failure持久化/返回 `recovery_unavailable`且无executable fingerprint、failure code固定为`writer_normalization_recovery_unavailable`。
19. structural rejection 不调用 `_persist_resume_terminal()`；用最小 recovery-terminal result builder返回 `recovery_outcome`，不读取untrusted status/downstream文件。
20. trusted status路径中的 `_result_payload()`只增加 optional `recovery_outcome`；持久 `RecoveryState`不复制到runner result，不解析外层 reason。terminal failed/completed outer result的stage truth与completed mirror字段必须来自本次readback-verified canonical status/control facts。
21. result builder只使用§4.8完整trust矩阵与material key集合；return前验证material路径是本次producer确认的regular file且key/result匹配，不返回已被replace消费的candidate。
22. 每个可能持久化的State在candidate write前、对应Outcome template在reservation/action/publication前、最终Outcome在return前调用`contracts.py`严格pure validator；任何类型/字段/enum错误均丢弃非法raw object并转为contracts唯一合法`recovery_contract_error` replacement，不写project status或读取downstream。
23. 保持其他 explicit resume targets的既有停止位置和科学语义；workflow自动入口只允许 normalization。

### P0-2 — `core/paper_stage_v2/codex_draft.py`

**必改；现有 normalization implementation seam。**

1. 提取一个只读 normalization input/lineage preflight helper，组合现有 loaders/validators。
2. fresh 和 resume 共用该 helper；不增加 `validate_only` 布尔分支。
3. 删除 `run_writer_normalization_hydration()` 入口处 validation-before-cleanup 逆序。
4. 从`_cleanup_draft_outputs()`和`_cleanup_writer_outputs()`移除`cleanup_writer_normalization_outputs()`调用；保留各自planner/raw/writer/bundle ownership内的清理。
5. repo-wide只有这三处caller；移除后删除`cleanup_writer_normalization_outputs()` dead helper。canonical四件套的替换/删除只由transaction按旧存在性所有。
6. 将 `_materialize_writer_normalization_outputs()` 拆为内存 build 与四文件 commit。
7. 按 4.6 的固定 candidate/backup/rollback 契约实现；payload 内始终记录 canonical paths。
8. rollback/restore verify失败时保留全部可用 candidate/backup并返回其位置；禁止 finally 无条件删除。
9. 不修改 `atomic_persistence.py`，不新增通用 transaction framework。
10. 不加入 writer prompt、model repair、外部 API 或新 action schema。

### P0-3 — `core/paper_stage_v2/status.py`

**必改但保持很小；现有 status builder seam。**

1. `build_status_payload()` 接受可选 `PaperStageV2RecoveryState`，但不接受 transient outcome；写payload前调用contracts strict validator，不依赖TypedDict产生运行时安全。
2. fresh candidate assessment、reservation、attempt result复用同一持久 state；严格持久化`eligibility`，删除`requested`；reservation前的host decision不得伪造 `last_attempt`。
3. 旧 status 无 recovery 时允许在显式 re-entry + 完整 preflight 下形成新 candidate；不得仅靠旧字段猜测 intent。
4. 接受当前 in-memory trusted IO contract；citation/content/route/publish等 summary同时受 completed canonical row和 trusted output paths约束。
5. `_build_terminal_report()`改为只消费已经门禁的summaries/materialization facts，不独立读取downstream物理文件作为authority；fresh/resume共用同一status入口。
6. normalization recovery时同时清空顶层与嵌套terminal report中的 stale verdict/path/count/summary，包括body citation、page budget、promote/compile path及SHA。
7. 不新增 subflow status vocabulary，不复制 history到 audit/manifest/IO。

### P0-4 — `core/paper_stage_v2/contracts.py`

**合理保留；最小 typed interface。**

1. 增加 `PAPER_STAGE_V2_RECOVERY_SCHEMA_VERSION`。
2. 增加整数 `PAPER_STAGE_V2_NORMALIZATION_RECOVERY_POLICY_REVISION`，初始值为 `1`。
3. 分别定义 `PaperStageV2RecoveryState`/last-attempt与 `PaperStageV2RecoveryOutcome`，字段严格按 §4.8；State用`eligibility`而非`requested`，Outcome包含精确`checkpoint_stage_truth_trusted`与`checkpoint_completed_fields_trusted`；二者同属现有 contracts Module但生命周期不同。
4. 定义§4.8完整有限 result-code constants（含`checkpoint_concurrent_update`与`recovery_contract_error`）和完整failure-code闭集：4个replayable + `writer_normalization_recovery_unavailable`；不得由实现者临时扩展。
5. `PaperStageV2StatusPayload`只增加可选 `PaperStageV2RecoveryState`；runner result使用 `PaperStageV2RecoveryOutcome`；不改 `PaperStageV2SubflowState`。
6. `PAPER_STAGE_V2_RECOVERY_SCHEMA_VERSION`是精确字符串`paper_stage_v2_recovery_v1`；policy/count严格拒绝bool和coercion；State不得包含trust/material字段，Outcome不得包含schema/attempt字段。
7. 在同一Module提供两个pure strict validators，返回结构化errors且不做normalization/coercion；除类型/enum外还验证candidate/unavailable/attempt组合、§4.8完整result×trust矩阵、material exact key集合和按result允许集合；runner/status/workflow复用，禁止三处复制字段校验。
8. contracts validator只校验absolute path形状，不访问filesystem；workflow负责cross-envelope与root containment：stage-truth trust对应完整canonical-status-derived fields，material path必须resolve为当前project/checkpoint root内regular file。
9. 提供一个pure `recovery_contract_error` replacement builder，输出固定合法Outcome；validator错误不得抛回generic scaffold或把非法raw object交给checkpoint。
10. 不新增泛化 action framework、模型 action或自然语言决策 contract。

### P0-5 — `workflows/discovery_loop.py`

**必改；真实 host caller seam。**

1. 初次加载 checkpoint 后，保留 original `requested_start_stage` 和 outer checkpoint stage，不用 effective stage代表用户 intent。
2. `resume_exp_id + requested paper + outer stage paper` 在 experiment resume policy/sandbox/pre-execution snapshot/backend之前进入 early branch并直接 `return`。
3. early branch恢复 checkpoint中的 stable goal/hypothesis/domain identity，调用已导出的 existing normalization resume interface；不得调用 fresh。
4. early branch保留初次加载的 outer envelope、完整 data、canonical checkpoint原始bytes/SHA；结果保存走§4.9 fail-before-write copy-on-write，禁止调用 builder用空/残缺 results重建 checkpoint。
5. 保存前显式调用 `validate_stage_payload("paper", patched_data)`；normalized data masked-SHA不等时返回 `checkpoint_patch_rejected`且不调用save。
6. finalization开始和immutable backup完成后各比较一次current canonical完整SHA与T0；任一变化返回`checkpoint_concurrent_update`、save=0并保留较新canonical。
7. 从freshness-verified current bytes创建完整outer immutable backup `B`；backup准备失败返回`checkpoint_backup_failed`且save=0。
8. post-save失败时从`B`复制/验证one-shot candidate `R`再`atomic_replace(R, canonical)`；canonical验证前`B`不动，restore失败保留真实`B`路径；不修改checkpoint/atomic/schema Modules。
9. outer stage不是 paper时不 early-return，继续尊重现有 experiment host policy。
10. 无 explicit paper re-entry的正常 workflow保持 fresh；不解析 reason、不根据目录/status/effective stage猜测 resume。
11. 删除 same-execution立即 retry和 recursion-guard设计。
12. 将当前 runner后处理原地提取为一个private finalization Module；fresh/resume共用唯一presentation/memory/checkpoint mapping，不复制第二份block。
13. finalizer固定checkpoint先行、effective outcome后定、terminal stdout一次、memory一次；checkpoint失败前不得展示completed。fresh checkpoint build/save异常原样向上抛出，terminal stdout和memory均0，不构造RecoveryOutcome。
14. 非空material paths先按contracts exact key/result集合验证，再resolve并拒绝目录、非regular、symlink/`..`越界；checkpoint keys限checkpoint父目录，其他keys限paper project root。通过后按key排序写入最终failure stdout与唯一memory result/analysis。
15. finalizer先用contracts strict validator校验Outcome；所有 recovery terminal codes显式映射为recovery-specific status，未知/非法raw outcome替换为合法`recovery_contract_error`，绝不落入 `PAPER_SCAFFOLD_ONLY`。
16. re-entry只始终更新三个recovery display字段；stage truth仅在第二个trust为true时更新，completed-only fields仅在第三个trust为true时更新。trusted failed/completed `repeated_attempt`允许不同范围的mirror-only COW；started incomplete两者均禁止。
17. completed terminal repeated以`true,true,true`同步§4.9 completed-only path/status mirror字段；failed terminal repeated以`true,true,false`只同步stage truth与recovery display。第一次checkpoint失败恢复T0后，第二次explicit re-entry必须action=0并可完成mirror convergence。
18. `recovery_contract_error`跳过checkpoint completed/patch/save/restore；只做一次stdout与一次memory contract-error finalization。
19. concurrent-session/lock-unavailable loser不得写recovery checkpoint mirror；runner status/project artifacts仍是authority。
20. lock/preflight/reservation/control publication等决定仍由 runner所有，workflow不复制校验逻辑。

### P0-6 — `tests/test_paper_stage_v2_runner.py`

**必改；不新建测试文件。先 RED 再实现。**

至少覆盖：

1. 现有 normalization resume 不调用 Codex/writer/VLM/image，且停在 normalization boundary。
2. frozen request/input/status/ledger/IO identity 与 schema drift：除 lock 外所有受监测 SHA 不变。
3. checkpoint/remerged experiment results与 frozen request shape不同、但 stable identity一致：使用 frozen request并允许继续 preflight。
4. frozen request SHA/内部 payload SHA 与 snapshot不一致：terminal；`stage_request` 无 `paper_stage_impl` 仍合法。
5. duplicate/missing/out-of-order/unknown subflow row：不 invalidate，不 materialize。
6. plan/writer/raw/writer bundle/normalization bundle/citation/freeze drift：既有 bundle 和 canonical outputs 不变。
7. structural rejection 不调用 `_persist_resume_terminal()`。
8. reservation 写失败：normalization 调用次数 0。
9. state-aware preflight表：candidate/legacy要求target failed并可reservation；started+target failed→`incomplete_attempt/true,false,false`；failed+target failed→`repeated_attempt/true,true,false`；completed+target completed+四输出hash可信→`repeated_attempt/true,true,true`；四种组合之外均`preflight_rejected`，所有terminal action=0。
10. stored revision == current：repeated；stored revision > current：`recovery_policy_downgrade`；current更高才允许一次。
11. 四个 replace 位置逐一注入失败：旧存在性/类型/SHA 全恢复，临时文件清理。
12. rollback 自身失败：同时保留 original/rollback cause，candidate/backup仍存在且 backup SHA等于旧 canonical。
13. normalization record/grounding 始终记录 canonical path。
14. manifest、IO、ledger、final status completed四个 persistence点逐一注入失败：canonical outputs保留；旧 control组合恢复；status不谎称 completed。
15. completed status replace成功后 readback失败，再令 failed-status write失败：最终 canonical status恢复为原 started SHA，不能残留 completed。
16. failed与 started restore都失败：保留 status backup/path，返回 `control_state_restore_failed`并声明 canonical control state不可信。
17. control-state restore失败：保留其他恢复副本并返回 original + restore cause；audit保持旧文件。
18. stale citation/content/route/publish/page-budget/promote/compile artifacts存在但 ledger/IO已 invalidated：新 status顶层字段以及`terminal_report.body_citation_summary/final_body_citation_count/final_page_budget_result/active_canonical_version.promote_record_path/compile_record_path`与对应SHA全部为空或归零。
19. bundle write失败、缺失、写后损坏：均持久化`eligibility=recovery_unavailable`且无attempt fingerprint，不得生成 `candidate_available`；bundle-ready后的 allowlisted build failure才可生成durable candidate。
20. commit/publication成功后四个 output SHA、status、ledger、IO、manifest一致；manifest无 recovery copy。
21. Windows真子进程：fresh/fresh、resume/resume、fresh/resume同 experiment竞争；loser在 cleanup前失败。
22. 不同 experiment可并行；contention与 infrastructure unavailable错误码不同。
23. raw 无 Appendix heading但 canonical scope完整时 deterministic rebuild；grounding真缺失时 fail-closed。
24. `preflight_rejected/recovery_unavailable/paper_reentry_not_applicable/recovery_policy_downgrade/repeated_attempt/incomplete_attempt/contention`均通过顶层 `recovery_outcome.result_code`合法表达，且不新建/改写 `last_attempt`；preflight/downgrade/contention不改变已有eligibility。
25. `control_state_restore_failed` outcome精确为 `control_state_trusted=false`并包含保留的backup paths；workflow无需读取status才能判断。
26. manifest为目录、读取失败或读取中SHA漂移：在reservation前 `preflight_rejected`，normalization build/commit调用次数0。
27. reservation后的manifest/IO/ledger任一 sibling backup创建/写后验证失败：normalization调用次数0，已预留attempt按协议持久化为 `control_backup_failed`；failed/started restore组合分别覆盖。
28. publication只能消费action前verified snapshot/backups；测试令publication阶段重新读取canonical旧状态即失败，证明不存在late snapshot。
29. reservation started replace成功后readback失败：从pre-reservation backup恢复原status SHA，action=0且无新last-attempt；pre-status restore失败则outcome untrusted并保留pre/started backups。
30. output/control/status restore统一验证immutable-backup不变量：one-shot restore candidate replace成功后注入canonical readback/SHA失败，原backup路径仍存在且SHA等于旧canonical，result只返回真实存在path。
31. State/Outcome runtime type负控：schema version非精确字符串、bool policy/count、非UTC timestamp、非64位小写hash、State混入trust/material、Outcome混入schema/attempt或未知enum均fail-closed。
32. `_persist_failed_attempt_or_restore_started()`参数化覆盖control-backup、normalization build、commit #1-#4+rollback成功、commit/rollback复合失败和publication分支；failed candidate write/replace/readback注入失败后started restore成功，相同fingerprint action首轮精确1次、后续0次。
33. failed-status与started restore均失败时统一返回`control_state_restore_failed`；immutable started backup在任一canonical verification成功前一直存在且SHA不变，result只报告真实存在路径。
34. 完整fresh caller测试：预置旧四件套及SHA，经`prepare_and_run_paper_stage_v2()`并offline mock planner/writer，在normalization build失败及replace #1-#4分别注入失败，断言fresh入口前旧存在性、类型、SHA完整保持/恢复；不得只直接测transaction helper。
35. 完整resume caller做同构旧四件套测试；另直接调用`_cleanup_draft_outputs()`/`_cleanup_writer_outputs()`证明它们不删除四个canonical targets但仍清理各自owned outputs。
36. bundle-ready allowlisted build failure写status后丢弃transient Outcome并重新load，仍严格得到`candidate_available`；bundle failure得到unavailable；`candidate_available + last_attempt`、unavailable带未消费fingerprint等非法组合fail-closed。
37. State schema整数、bool伪int、Outcome字段串位/unknown code、runner非法Outcome都映射为同一个合法`recovery_contract_error`；project status/ledger/manifest/IO写0次、downstream物理read 0次、checkpoint/scaffold presentation 0次。
38. terminal completed/failed observation不进入action-only bundle/lineage helper；completed target/manifest/ledger/IO/output hash任一不一致、failed target意外completed等反向组合均拒绝，不能凭物理文件升级为repeated。
39. 完整5项failure-code闭集与last-attempt状态表驱动：4个replayable只允许candidate predicate，`writer_normalization_recovery_unavailable`只允许unavailable；started/failed/completed的finished/result/output-hash exact fields逐项正负控；unknown/raw reason、缺失/额外hash key全部fail-closed。
40. 对所有finite result codes参数化§4.8 result×trust合法triple及负控；证明trust蕴含链，failed/completed repeated分别只允许`true,true,false`/`true,true,true`、incomplete只允许`true,false,false`、checkpoint outcomes只能继承四个合法triple。
41. material exact-key/result集合参数化：unknown key、错误result group、relative/empty path形状在pure validator失败；producer只返回仍存在且未被replace消费的本次regular-file paths。

### P0-7 — `tests/test_discovery_multimodal_only_paper_pipeline.py`

**必改；真实 caller/checkpoint seam。**

至少覆盖：

1. 从 preserved checkpoint真实 JSON shape复制到临时目录，而不是手工构造同形 dict：outer stage=`paper`、follow-up start=`stage5_component_ablation`、requested start=`paper`；必须走 early resume。
2. 上述真实 `DiscoveryWorkflow.run()` early branch中 `resolve_follow_up_resume_policy`、sandbox plan、pre-execution snapshot、`run_discovery_experiment`、fresh paper调用次数均为 0；existing normalization resume一次。
3. 用 preserved checkpoint真实79-key data验证：early branch不得调用 `build_experiment_checkpoint_payload()`；copy-on-write保存后非 allowlist canonical SHA不变。
4. completed、preflight rejected、paper artifacts missing/not-applicable三种 outcome分别验证 checkpoint preservation。
5. outer checkpoint stage=`experiment`时不得绕过 experiment host policy，即使 requested start=`paper`。
6. 旧 paper checkpoint无 recovery fields、但 explicit re-entry且严格 preflight通过：仍可 resume。
7. explicit paper re-entry缺少 paper-stage artifacts：terminal，不 fallback fresh。
8. checkpoint/目录存在但不是 explicit paper re-entry：按现有 normal flow，最终 paper fresh规则不变。
9. status/ledger已存在但损坏、已发布或失败在其他 subflow：terminal，不 fallback fresh。
10. raw reason文本包含 normalization字样也不影响 dispatch。
11. fresh normalization只有满足 4.11时记录 `candidate_available`；`recovery_unavailable`不触发 resume。
12. recovery completed：stdout、memory finding、checkpoint都表达“到 normalization、paper未完成”。
13. recovery completed仍为 `success=false/published=false`，不标 `PAPER_READY/PAPER_SCAFFOLD_ONLY`。
14. 使用真实 `ExperimentCheckpoint` + 临时目录做 patched-full-payload save/load round-trip，allowlist更新且其余字段不丢失。
15. early branch所有 experiment/planner/writer/VLM/image mock调用次数为 0。
16. `preflight_rejected/recovery_unavailable/not_applicable/downgrade/repeated/incomplete/control-restore`全部只消费 `recovery_outcome`映射，不读取`last_attempt.result_code`或解析reason，且不写 `PAPER_SCAFFOLD_ONLY`。
17. schema normalization故意改变一个非allowlist字段：pre-write masked-SHA失败，`save_checkpoint()`调用次数0，原完整checkpoint SHA不变，outcome=`checkpoint_patch_rejected`。
18. post-save readback失败与post-save masked-SHA mismatch：均从完整outer-checkpoint backup恢复，恢复后完整文件SHA/parsed envelope等于原值，outcome=`checkpoint_persist_failed_restored`。
19. checkpoint restore/verification失败：outcome=`checkpoint_restore_failed`，保留backup path，不显示normalization recovery completed。
20. fresh与resume都调用同一个private result-finalization Module；stdout/memory/checkpoint mapping不允许存在第二份实现。
21. concurrent-session或lock-unavailable outcome：checkpoint save/patch调用次数0，不能由loser覆盖winner mirror。
22. checkpoint sibling backup创建/验证失败：`save_checkpoint()`调用次数0、原SHA不变、outcome=`checkpoint_backup_failed`。
23. checkpoint restore使用`R`而非immutable `B`做replace；`R -> canonical`成功后注入canonical readback/SHA/parse失败，outcome=`checkpoint_restore_failed`且`B`路径仍存在、SHA等于T0、material path指向`B`。
24. runner返回后、finalizer第一次freshness check前改写canonical；以及backup完成后、save前改写canonical：两种均为`checkpoint_concurrent_update`、save=0、较新SHA不变、不显示completed。
25. runner outcome=`completed_to_normalization`但checkpoint最终`checkpoint_restore_failed`：completed stdout/memory调用0，checkpoint-specific terminal stdout一次、memory一次，真实material paths按key排序同时出现在stdout与memory result/analysis。
26. normal recovery成功也遵循checkpoint先于terminal side effects；通过call-order spy证明checkpoint finalization完成后才print/memory，`memory.add_finding()`精确一次。
27. preserved-shaped 79-key fixture预置`paper_stage_success=true/paper_stage_published=true`及旧reason；分别注入`preflight_rejected`、`paper_reentry_not_applicable`、`recovery_policy_downgrade`，断言三个recovery display字段更新，但旧stage-truth三字段逐字保持。
28. 非法runner Outcome/unknown code只产生合法`recovery_contract_error` finalization：checkpoint save/restore/completed presentation均0次，不落入`PAPER_SCAFFOLD_ONLY`，stdout与memory各精确一次。
29. 两调用组合回归：第一次normalization action成功且canonical status/ledger/IO/manifest completed，checkpoint save/readback失败并恢复T0；第二次explicit re-entry接受target completed，返回trusted `repeated_attempt`、action=0、以原79-key payload COW一次，同步stage truth及completed-only mirror fields，非allowlist masked SHA不变。
30. failed terminal mirror：verified failed status+target failed返回trusted `repeated_attempt`、action=0，只同步stage truth/recovery display，不写completed-only fields；canonical control冲突则preflight rejected且checkpoint stage truth保持。
31. started terminal：verified started+target failed返回`incomplete_attempt/true,false,false`、action=0，可更新recovery display但stage truth与completed-only fields逐字保持。
32. fresh runner provisional结果参数化ready、publish-blocked/upstream-rework、scaffold/failure；注入`build_experiment_checkpoint_payload()`或`save_checkpoint()`原异常，断言不构造RecoveryOutcome、terminal paper stdout=0、`memory.add_finding()`=0、原异常类型/消息向上传播、runner project artifacts不被finalizer改写。
33. material consumer负控：unknown/wrong-result key、relative path、目录、越界、symlink escape、已消失candidate均转合法`recovery_contract_error`；合法checkpoint key只在checkpoint父目录，合法paper key只在project root；checkpoint-specific outcome逐项继承provisional runner materials且只能新增checkpoint keys，展示按key排序且memory一次。

## 6. 明确保留不变的范围

P0 不修改：

- `main.py`；
- `config.yaml`；
- `core/paper_stage_v2/__init__.py`（existing resume 已导出）；
- `core/paper_stage_v2/paths.py`（lock/candidate path 由单一 helper 从现有 paths 派生）；
- `core/stage_io_schema.py`（paper schema `additionalProperties=True`；以真实 checkpoint round-trip 证明）；
- `core/checkpoint.py`；
- `core/atomic_persistence.py`；
- `agents/experiment_coordinator.py`（不为 paper recovery改写通用 experiment resume policy）；
- `core/paper_stage_v2/input_builder.py`（frozen request authority不要求新增 implementation字段）；
- `core/paper_stage_v2/review_blocked_patch.py`；
- citation verification、content review、promote、compile、page budget、render、PDF review、route audit、publish gate；
- experiment-validation FSM/ownership；
- canonical artifact keys 和 scientific/evidence ownership；
- preserved run 原目录。

不新增：

- production/test 文件；
- recovery manager/package/service/adapter；
- database/queue/cache；
- business subflow/status value；
- model repair prompt/action/tool loop；
- downstream automatic continuation。

若正式实现发现必须修改以上文件，先停止并用具体 failing test 与 interface 原因重新审查范围，不能顺手扩大。

## 7. 对抗式验收矩阵

| 场景 | 必须结果 |
|---|---|
| A. raw 无 Appendix heading，grounding/plan/packet/hash 完整 | 0 外部调用；重建 Appendix；transaction commit；停在 normalization |
| B. appendix grounding 真缺失 | action failed；旧四文件完整 rollback；不伪装 heading repair |
| C. caller/checkpoint stable identity 与 frozen request mismatch | structural rejection；除 lock 外 project SHA 全不变 |
| D. final closure/materials/input snapshot SHA mismatch | 同 C |
| E. normalization bundle SHA/path/visible boundary mismatch | 不重写 bundle、不删旧 outputs |
| F. duplicate/out-of-order ledger | 不 invalidate，不调用 normalization |
| G. IO 与 ledger 冲突 | 不信任物理文件或 IO 单方结论，terminal |
| H. 相同 fingerprint 第二次 | 不执行；`repeated_attempt/incomplete_attempt` |
| I. 代码修复并递增 policy revision | 相同 frozen lineage 允许一次新 attempt；stored revision更高则 downgrade terminal |
| J. fresh/fresh、resume/resume 同 experiment | winner 执行，loser 无 project mutation |
| K. fresh/resume 同 experiment | 同 J；fresh 也必须在 cleanup 前竞争 shared guard |
| L. 四文件第 1/2/3/4 次 replace 失败 | 所有旧 target 的存在性、类型、SHA 恢复 |
| M. rollback/restore verify失败 | 保留 candidate/backup及位置；canonical不可信；不执行 downstream |
| N. manifest/IO/ledger/final-status publication任一点失败 | canonical outputs保留但 untrusted；旧 control组合恢复；status failed或started |
| O. recovery 成功但 paper 未完成 | 独立 presentation；`success=false/published=false`；downstream 0 调用 |
| P. reservation 后进程中断 | 相同 fingerprint 不再执行；ledger/IO 不信任 candidate；返回 incomplete attempt |
| Q. explicit requested paper + outer stage paper + stale Stage 5 follow-up | experiment backend 0调用；early normalization resume一次；fresh 0调用 |
| R. requested paper但 outer stage experiment | 不绕过 experiment host policy |
| S. checkpoint/remerge与 frozen request shape不同 | 不重建全文；stable identity一致且 frozen request/snapshot自洽时继续 |
| T. request无 `paper_stage_impl` | 合法；implementation从 snapshot/status/ledger/IO核验 |
| U. completed status replace成功、readback失败、failed write又失败 | 显式恢复并验证原 started SHA；不得残留 completed |
| V. early branch checkpoint save | 以原79-key payload copy-on-write；排除 allowlist后 SHA不变，不能重建为19-key payload |
| W. stale downstream verdict物理文件存在 | 对应 row/IO未 trusted时，新 status所有相关 summary/path/count为空 |
| X. bundle write失败/缺失/损坏 | `recovery_unavailable`；不得生成 executable candidate |
| Y. preflight/downgrade/contention等无新 attempt terminal | `recovery_outcome`有稳定code；`attempt_count/last_attempt`不变；workflow不读reason/state反推 |
| Z. checkpoint schema normalization改变非allowlist字段 | write-before `checkpoint_patch_rejected`；`save_checkpoint()` 0调用；原文件SHA不变 |
| AA. checkpoint save/readback/post-save SHA失败 | 从immutable outer backup复制`R`恢复；成功为 `checkpoint_persist_failed_restored`，失败为 `checkpoint_restore_failed`且`B`仍存在 |
| AB. fresh/resume结果收束 | 共用一个private finalization Module；所有recovery code不落入 scaffold |
| AC. manifest/IO/ledger目录、不可读或backup失败 | action 0；preflight失败无attempt，reservation后backup失败为 `control_backup_failed` |
| AD. concurrent-session loser进入workflow | 不写recovery checkpoint mirror；guard只承诺paper project artifacts互斥，不夸大为end-to-end checkpoint并发安全 |
| AE. reservation started replace成功但readback失败 | action 0；恢复并验证pre-reservation status SHA；restore失败则control untrusted并保留pre/started backups |
| AF. checkpoint sibling backup创建/验证失败 | `checkpoint_backup_failed`；`save_checkpoint()` 0调用；原完整checkpoint SHA不变 |
| AG. checkpoint `R -> canonical`成功后canonical verify失败 | `checkpoint_restore_failed`；immutable `B`仍存在且SHA=T0；material path不得指向已消费的`R` |
| AH. runner期间或backup后canonical checkpoint被更新 | `checkpoint_concurrent_update`；两处检查任一命中均save=0、较新SHA不变、不展示completed |
| AI. runner completed但checkpoint restore失败 | 先确定checkpoint-specific effective outcome；completed stdout/memory均0次；failure stdout一次、memory一次并含排序material paths |
| AJ. State/Outcome非法类型或字段串位 | schema非精确string、bool伪int、非法hash/time/enum及State/Outcome字段混入全部fail-closed |
| AK. normalization action失败后failed-status replace/readback失败 | 共用helper从immutable started backup复制one-shot candidate恢复精确started SHA；首轮action一次、后续同fingerprint为0；双失败则control untrusted |
| AL. full fresh已有旧四件套，planner/writer后build或replace失败 | planner/writer cleanup不删除canonical targets；完整fresh caller结束后旧存在性、类型、SHA保持/恢复，不能只在transaction helper层成立 |
| AM. fresh返回candidate后transient Outcome丢失 | status round-trip仍由`eligibility=candidate_available`唯一判定；unavailable无executable fingerprint；candidate+last_attempt非法 |
| AN. State/Outcome strict validation失败或workflow收到unknown code | 只构造合法`recovery_contract_error`；project/checkpoint/downstream read/scaffold均0；stdout/memory各一次 |
| AO. stale downstream文件存在且ledger/IO invalidated | 顶层及terminal report的citation count/summary、page-budget、promote/compile path与SHA同时清空 |
| AP. preserved checkpoint stage truth为success/published | preflight/not-applicable/downgrade只更新recovery display；原reason/success/published逐字保持 |
| AQ. canonical completed但第一次checkpoint save失败并恢复T0 | 第二次re-entry先识别completed state，再接受target completed；`repeated_attempt/true,true,true`、action 0、mirror-only COW一次并收敛stage truth/completed fields |
| AR. canonical failed terminal再次进入 | target failed合法；`repeated_attempt/true,true,false`、action 0，只同步stage truth/recovery display |
| AS. canonical started terminal再次进入 | target failed合法；`incomplete_attempt/true,false,false`、action 0，stage truth不变 |
| AT. fresh ready/publish-blocked/scaffold保存checkpoint抛异常 | 不生成RecoveryOutcome；terminal paper stdout与memory均0；原异常向上传播，不伪装re-entry checkpoint code |
| AU. failure/trust/material非法组合 | 第5个unavailable failure code闭合集合生效；非法trust triple、unknown/wrong-result key、relative/越界/目录/symlink path统一contract error |
| AV. 同一`repeated_attempt`的failed/completed镜像范围 | runner state-specific builder必须分别产生`true,true,false`/`true,true,true`并有单测；workflow只按第三flag选择范围，false时忽略completed fields，true但字段不完整时contract error，不按非空字段反推 |
| AW. provisional runner已有恢复材料，随后checkpoint失败 | checkpoint-specific effective outcome逐项保留原validated map；restore failure只新增真实checkpoint keys，不丢失或注入非checkpoint材料 |

preserved run 当前四个 normalization canonical outputs 均不存在，因此它不能证明 rollback preservation。rollback 必须使用合成旧 outputs 或临时复制目录测试；原 preserved run 全程只读并比较前后 hashes。

## 8. 正式实施顺序

1. 在 discovery现有测试中加入 preserved-checkpoint-shaped RED，证明显式 paper被 policy覆盖且 experiment backend会先运行；同一fixture证明当前builder会把79 keys压到19 keys。
2. 在两个现有测试文件加入第六轮RED：immutable-backup存活、checkpoint两处stale-SHA拒绝、checkpoint-before-presentation顺序、material-path可见性和State/Outcome严格类型；使用参数化/表驱动fixture避免重复测试骨架。
3. 加入第七轮RED：共用failed-status/started-restore矩阵、完整fresh/resume旧四件套保护、durable eligibility round-trip、合法contract-error replacement、嵌套terminal-report门禁和checkpoint stage-truth保留。
4. 加入第八轮RED：candidate/started/failed/completed state-aware preflight、completed checkpoint失败后二次mirror convergence、fresh checkpoint异常零presentation，以及failure/result×trust/material三张闭集；全部复用表驱动fixture，不按场景复制测试骨架。
5. `contracts.py` 定义完整有限result codes（含`recovery_contract_error`）、5项failure-code闭集、完整result×trust矩阵、material exact keys/result groups、精确string schema version、带eligibility的`RecoveryState`与带stage-truth trust的`RecoveryOutcome`、严格组合validator和唯一contract-error builder。
6. 先把 `discovery_loop.py:11963-12071` 原地提取为一个private finalization Module，保持fresh既有测试GREEN；明确fresh checkpoint异常原样传播且stdout/memory 0，禁止同时改变dispatch语义。
7. 实现checkpoint write-before schema normalization/masked-SHA、两次current-SHA freshness check、immutable `B`、one-shot `R`与post-save restore；不修改checkpoint/schema/atomic Modules。
8. 固定finalizer为checkpoint -> final effective outcome -> terminal stdout -> memory；实现material containment/排序、stage-truth trust门禁、terminal repeated mirror COW及contract-error无checkpoint分支，再保持fresh既有测试GREEN。
9. `discovery_loop.py` 在初次 checkpoint load后、resume policy/sandbox/backend前实现 explicit paper early branch，并让fresh/resume共用finalizer。
10. runner resume改为 frozen `stage_request.json` authority；加入真实 preserved request/checkpoint shape RED/GREEN。
11. runner structural preflight先实现RecoveryState分类和state-specific target/control矩阵，terminal started/failed/completed在action-lineage前返回；再实现candidate lineage/fingerprint downgrade check与attempt-before snapshot。
12. `codex_draft.py`先从planner/writer cleanup收回canonical四件套ownership，再提取只读 lineage preflight，并将 normalization materialization拆成 in-memory build与固定四文件 transaction。
13. 对完整fresh/resume caller的build failure、replace #1-#4、成功 rollback、rollback failure backup preservation逐个转 GREEN；所有restore改用immutable backup复制candidate。
14. `runner.py` 接入 fresh/fresh、fresh/resume、resume/resume shared guard。
15. 实现 durable eligibility、reservation、immutable started-status backup，以及action前control sibling backups；backup失败必须保持action=0。
16. 实现 fresh bundle-ready/action双阶段和 candidate eligibility round-trip。
17. 实现唯一failed-attempt publication/started-restore helper，让control backup、action和publication三类failure共用。
18. 实现 output commit后的 control-state publication；只消费action前immutable backups的复制candidate，并对manifest/IO/ledger/final-status、completed-readback/failed-write/started-restore组合逐一验证。
19. `status.py`接入 ledger + in-memory trusted IO gating，让`_build_terminal_report()`只消费门禁后的事实并清空 stale nested summaries。
20. 接入所有 recovery outcome presentation；逐码证明不落入scaffold，checkpoint失败不得显示runner completed；跑“第一次completed checkpoint失败、第二次repeated mirror成功”组合GREEN。
21. 扩大到相邻 resume/normalization selectors、真实 checkpoint round-trip和 Windows子进程 tests。
22. 对 preserved run的临时复制做离线 replay；原目录只比较 hashes。

## 9. 离线验证门槛

正式实现后必须运行并报告：

1. `pytest --collect-only`：所有新增 selectors 和精确 node IDs 可收集。
2. 当前三个基线回归：两个 Appendix canonicalization + existing resume boundary。
3. frozen request/snapshot self-consistency、stable identity mismatch、checkpoint-shape-difference negative controls。
4. runner structural/lineage no-mutation negative controls。
5. 无attempt terminal outcome与persistent state不变、durable eligibility round-trip/非法组合、完整5项failure-code闭集、State/Outcome严格类型/字段隔离及`recovery_contract_error` replacement tests；workflow不得读取last-attempt/reason。
6. reservation pre-status/started candidate/immutable backups、post-replace readback失败candidate-restore，以及manifest/IO/ledger preflight snapshot目录/不可读/漂移、reservation后backup创建失败的action=0 tests。
7. 完整fresh/resume caller预置旧四件套后build/四个replace注入点、成功 rollback、rollback-failure immutable-backup preservation、restore-candidate replace成功后canonical verify失败、canonical-path payload tests；planner/writer cleanup ownership直接负控。
8. control-backup/action/publication共用failed-attempt helper的failed candidate write/replace/readback、started restore与双失败矩阵；manifest/IO/ledger/final-status publication注入点、completed-readback-after-replace及immutable backup存活 tests。
9. stale downstream artifacts + invalidated ledger/IO顶层与`terminal_report`嵌套summary gating tests。
10. bundle write failure/missing/corrupt与 candidate-eligible allowlisted failure tests。
11. candidate/started/failed/completed state-aware target/ledger/IO矩阵、terminal action=0、反向冲突拒绝、reservation write failure、policy revision upgrade/downgrade tests。
12. Windows fresh/fresh、resume/resume、fresh/resume子进程竞争和 different-experiment negative control；loser checkpoint save=0。
13. `DiscoveryWorkflow.run()` early intent、stale Stage 5 follow-up、outer experiment-stage negative control、zero experiment-call、terminal-no-fresh、single-finalization tests。
14. 全量recovery outcome×trust表、material exact key/result group与root containment到stdout/memory/checkpoint mapping；非法raw outcome统一替换为合法contract error且checkpoint 0次；所有terminal codes均不落入scaffold；checkpoint-before-terminal call-order、memory精确一次、material paths排序可见。
15. preserved-shaped79-key checkpoint completed/rejected/not-applicable/downgrade/terminal-repeated COW与stage-truth保留/收敛、pre-write normalization drift拒绝、两处current-SHA stale-write拒绝、checkpoint backup失败、immutable `B` + restore `R`、post-save readback/SHA失败和restore-after-replace verification failure。
16. 真实 `ExperimentCheckpoint` 临时文件 round-trip；确认`checkpoint_concurrent_update`时save=0且较新SHA不变。
17. 两次调用组合：第一次canonical completed但checkpoint恢复T0，第二次trusted repeated action=0且mirror-only保存成功；failed repeated与started incomplete负控。
18. fresh ready/publish-blocked/upstream-rework/scaffold checkpoint build/save异常原样传播、terminal stdout/memory均0。
19. preserved-run临时复制 replay；原目录 hashes前后相同。
20. 五个生产文件 `python -m py_compile`。
21. 更宽的相邻 resume/normalization focused selector。

禁止运行 `python main.py`、完整 paper stage 或任何 writer/VLM/image/付费 API 作为本地 P0 验证。

本改造单修订前已验证：

- runner selector：`112/928 collected, 816 deselected`；
- discovery selector：`9 collected`；
- 三个精确基线：`3 passed`；
- `stage_io_schema.py` paper payload 允许 additive properties；
- existing checkpoint save path使用 schema-normalized payload；正式实现仍需真实文件 round-trip。
- `save_checkpoint()`使用普通 `open("w") + json.dump()`整体覆盖；本轮计划只对early re-entry在caller侧提供verified backup/restore，不夸大为全局原子checkpoint写。
- `atomic_replace()`真实实现是`os.replace(source,destination)`，成功后source消失；因此所有restore都必须用immutable backup复制candidate，不能移动唯一backup。
- 临时目录真实probe：直接`atomic_replace(B,canonical)`后`B.exists=false`；改为`copy(B,R)`后`atomic_replace(R,canonical)`，则`B.exists=true`、`R.exists=false`且canonical SHA与B一致，验证了本版restore协议。
- 当前workflow真实副作用顺序是terminal stdout -> memory -> checkpoint；正式实现必须按§4.10反转为checkpoint先行，基线通过不代表该新顺序已落地。
- 仓库paper schema/version常量与`PaperStageV2StatusPayload.schema_version`均为`str`；recovery schema因此固定使用string，而非整数。
- preserved policy实算：requested `paper` 被覆盖为 `stage5_component_ablation`；
- preserved frozen request/snapshot SHA自洽，但 checkpoint/remerge与 frozen experiment results SHA不等；
- preserved `stage_request.json` 无 `paper_stage_impl`，snapshot/status/ledger/IO均为 `multimodal_v2`。
- preserved checkpoint data含79 keys；用 stable identity + `{}` results经现有 builder只得到19 keys，多个 experiment context字段变空。
- preserved 79-key data经当前 `validate_stage_payload("paper", data)`实测：`is_valid=true`、errors=0、normalized仍为79 keys、changed keys为空、非allowlist masked SHA相等；因此write-before检查不会阻断当前真实happy path。
- preserved canonical checkpoint只读文件SHA-256为 `390caf1b56e0fb7542420fa1fb19a2e54d563cf51a24865fd5b5579398b424b0`；正式测试仍复制到临时目录，不写原文件。

## 10. 完成定义

### 10.1 改造单完成

本文件已经满足：

- 不存在 candidate/restore 二选一；
- executable candidate不存在空fingerprint；`recovery_unavailable`明确不携带未消费的fingerprint，二者不会混淆；
- host intent 有真实 producer；
- explicit paper re-entry在 experiment backend之前有真实 early branch contract；
- frozen request authority不依赖 checkpoint全文重建；
- fresh/resume 共用同一 guard；
- structural preflight 与 durable reservation 的 mutation boundary明确；
- structural preflight先分类candidate/started/failed/completed，再验证各自target/ledger/IO contract；completed target不再被无条件failed断言挡住，terminal observation在action-lineage前返回；
- planner/writer cleanup不再跨seam删除canonical normalization四件套；transaction保护的是fresh/resume公开入口前真实旧集合，完整caller而非仅helper有回归覆盖；
- reservation在canonical replace前已有pre-status与started verified backups；post-replace readback失败可在action=0时恢复原status；
- verified backup在restore verification前immutable；所有restore都移动one-shot candidate，rollback/restore失败不会删除唯一 backup且返回路径真实存在；
- output commit后的 control-state publication顺序、restore和最后 status marker明确；
- completed status已replace但readback失败时有显式 failed/started restore协议；
- control backup、normalization action/rollback与control publication三类失败共用唯一failed-status/started-restore helper；不存在未定义的failed replace/readback分支；
- early branch checkpoint是固定 allowlist copy-on-write，非 allowlist context保持不变；
- checkpoint patch在任何写入前对schema-normalized data做masked-SHA验证，并在finalization开始/backup后两次拒绝current SHA变化；backup准备失败不调用save，普通可捕获save/readback/mismatch失败以immutable `B` + one-shot `R`恢复；
- persistent `RecoveryState`与transient `RecoveryOutcome`字段、生命周期、精确类型、5项failure-code闭集、所有有限result codes、完整result×trust矩阵和material exact key/result集合明确；schema version为精确string，durable eligibility有唯一predicate，无attempt decision不伪造last-attempt或executable fingerprint；
- strict contract failure有唯一合法`recovery_contract_error` replacement；不写project/checkpoint、不读downstream、不落入scaffold；
- manifest/IO/ledger可恢复snapshot在preflight捕获、backups在action前验证，backup失败不会调用normalization；
- fresh/resume共用一个workflow finalization Module；checkpoint在terminal stdout/memory前完成，最终effective outcome只展示一次，非空material paths在stdout与唯一memory finding可见；
- fresh checkpoint build/save异常采用原异常传播、无RecoveryOutcome、terminal stdout/memory均0的唯一语义；不误用re-entry checkpoint codes；
- failed/completed terminal repeated允许action=0的mirror-only checkpoint COW，started incomplete禁止stage-truth同步；第一次completed checkpoint失败恢复T0后，第二次调用可以收敛整个允许镜像集合；
- stale downstream status summaries受 canonical row和 trusted IO双重约束，包含`terminal_report`嵌套citation/page-budget/promote/compile字段；
- `candidate_available`只在 bundle-ready且可重放/已成功rollback的 seam生成；
- policy revision downgrade可在运行时拒绝；
- status 是唯一 recovery authority；
- normalization validation ownership留在现有 module；
- same-unit retry和重复 metadata 已删除；
- recovery-completed presentation 不再误报 scaffold；
- rejected/not-applicable/downgrade/incomplete仅更新checkpoint recovery display，不覆盖缺乏可信canonical status来源的stage-truth字段；trusted failed/completed repeated按canonical status同步；
- 文件范围固定为 5 个生产文件 + 2 个现有测试文件。

因此当前计划状态可标记为 `IMPLEMENTATION_READY`。

### 10.2 功能 landed

只有在以下条件全部满足后，feature 才能标记 `LANDED`：

- 上述 7 个文件按计划修改；
- RED tests 已观察失败并在实现后转 GREEN；
- early paper branch、checkpoint write-before/current-SHA/immutable-backup restore与terminal mirror convergence、fresh checkpoint异常传播、state-aware target矩阵、state/outcome严格类型和failure/result×trust/material闭集、contract-error replacement、checkpoint-first single finalization、material containment/可见性、frozen request、shared guard、preflight、pre-action control backup、durable eligibility/reservation、full-fresh旧四件套保护、rollback、共用failed-attempt restore、completed-status restore、control publication、terminal-report stale-summary gating、policy upgrade/downgrade、workflow dispatch全部有真实 negative control；
- preserved run 原目录未修改、外部模型调用为 0；
- py_compile 与 focused tests 通过；
- diff 未新增 manager/package/parallel framework 或无关重构；
- residual hard-kill transaction 限制在交付说明中明确保留。
- runner guard只证明同一experiment的paper project artifacts互斥；host checkpoint mirror save不在同一锁内。concurrent loser不写checkpoint，但本轮不宣称workflow/checkpoint端到端并发事务安全。

在正式改造完成前，必须始终报告：

```text
plan: IMPLEMENTATION_READY
implementation: NOT_STARTED
feature: NOT_LANDED
full automatic paper recovery: NOT_IMPLEMENTED
```
