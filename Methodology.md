# Methodology

## Agent Scientist: Architecture and Problem Formulation

We introduce **Agent Scientist**, a domain-routable and host-supervised co-scientist architecture for AI for Science (AI4S). Given a natural-language research objective, the system constructs a typed scientific context, retrieves and distills literature, develops and selects testable hypotheses, executes staged validation, and synthesizes a multimodal manuscript from admitted evidence. The architecture separates generative work from scientific authority: language-model agents propose, critique, implement, repair, and summarize, whereas deterministic contracts and a host-side supervisor decide whether evidence is admissible, whether an experimental stage may exit, and whether a manuscript may be published.

For an objective $g_0$, the workflow is

$$
\Phi(g_0)
=
\mathsf{Manuscript}
\circ \mathsf{Experiment}
\circ \mathsf{Hypothesis}
\circ \mathsf{Literature}
\circ \mathsf{Route}(g_0).
$$

The composition is conditional. A downstream component receives an input only after the preceding boundary has produced a contract-valid artifact and the responsible host gate has admitted it. The workflow therefore returns

$$
\Phi(g_0)=(s,\mathcal{A},\mathcal{M}),
$$

where $s$ is a terminal or resumable decision, $\mathcal{A}$ is a traceable bundle of goals, literature records, hypotheses, code, data manifests, metrics, reviews, and gate decisions, and $\mathcal{M}$ is a canonical manuscript package only when every publication-critical contract passes. A blocked run retains its evidence and a structured repair directive without presenting an incomplete manuscript as a scientific result.

Agent Scientist applies fail-closed control at scientific and publication boundaries while allowing explicitly designated enrichment operations to fail soft. Let $F_i$ be an operation, $G_i$ its boundary-specific validator, and $\Gamma_i$ the frozen control context. For every contract-critical boundary $i$,

$$
x_{i+1}=
\begin{cases}
F_i(x_i), & G_i(F_i(x_i);\Gamma_i)=1,\\
\operatorname{Block}(i,\Delta_i), & \text{otherwise},
\end{cases}
$$

where $\Delta_i$ records the failed requirements, supporting evidence, and permitted next action. By contrast, a failed metadata-repair or optional relevance-enrichment call retains the preceding record, labels the degradation, and exposes it to later evidence gates.

## Goal Normalization and Hierarchical Domain Routing

Research objectives often mix scientific intent, task definitions, target systems, and evaluation preferences. The routing agent normalizes this input into

$$
\mathcal{C}_g
=f_{\mathrm{route}}(g_0)
=(g_0,g,d,t,\mathcal{C}_d,K_d,K_s,\ell,p_d),
$$

where $g$ is a professional scientific restatement of the objective, $d$ is a top-level AI4S domain, $t$ is an optional run-local task descriptor, $\mathcal{C}_d$ contains domain context, $K_d$ and $K_s$ are domain and search keywords, $\ell$ is the detected input language, and $p_d$ identifies the capability pack used downstream. The task descriptor is inferred from the submitted objective and evidence; it is not a hidden evaluation-task label or a second routing taxonomy.

The routing taxonomy is registry-driven and hierarchical. Top-level labels determine broad source policies, scientific vocabulary, and evaluation families; task-level labels select narrower datasets, metrics, benchmark rules, and hypothesis-grounding logic. A capability pack implements these domain-specific behaviors behind a shared interface. The generic pack preserves the common workflow when no dedicated pack applies, but it is recorded as generic rather than presented as specialized domain expertise.

The routing agent emits a typed record whose labels, field types, and required values are checked deterministically. Invalid model output is rejected. A deterministic fallback preserves the original objective, selects a label only from unambiguous registry evidence, and otherwise returns `unknown`. This fallback does not claim that translation, language detection, or specialized routing succeeded. Routing coverage and empirical validation are separate quantities: registering a domain does not imply equal experimental support across all domains.

## Evidence-Aware Multi-Source Literature Retrieval

The literature agent expands $\mathcal{C}_g$ into complementary queries for scientific background, target mechanisms, competing methods, datasets, metrics, and benchmark protocols. Source eligibility is conditioned on domain and query type. Scholarly indexes, preprint services, DOI registries, domain repositories, and auxiliary Web retrieval are accessed through source adapters; benchmark evidence is accepted only from sources that yield traceable records.

Candidate records pass through stable-identifier deduplication, normalized-title deduplication, history deduplication, metadata validation, domain-aware relevance filtering, and structured extraction. Approximate title matching is used only when stable identifiers are absent. Each retained paper is represented by bibliographic metadata and a structured summary of its research problem, method, innovation, limitations, results, data requirements, and open gaps.

For sufficiently large candidate pools, Agent Scientist combines lexical relevance and citation context with weighted reciprocal-rank fusion. Let $\mathcal{R}_m(q)$ be the ranking returned by channel $m$, $r_m(p)$ the zero-based rank of paper $p$, $w_m$ a positive channel weight, and $c_p$ its citation count. The fused score is

$$
R(p\mid q)
=
\left(
\sum_{m\in\mathcal{A}_q}
\frac{\widetilde{w}_m}{k+r_m(p)}
\right)
\left(
1+\lambda_c\frac{c_p}{\max_j c_j}
\right),
\qquad
\widetilde{w}_m=
\frac{w_m}{|\mathcal{A}_q|^{-1}\sum_{j\in\mathcal{A}_q}w_j},
$$

where $\mathcal{A}_q$ contains the active ranking channels and $k$ stabilizes the contribution of high ranks. The reference retrieval profile uses BM25 and TF--IDF as its lexical channels; alternative retrieval channels must be named and evaluated according to the algorithm that actually executes. Small pools use a deterministic combination of recency, citations, and content signals rather than an unstable learned ranker.

The literature stage produces

$$
\mathcal{L}=(\mathcal{R},\mathcal{X},d,\mathcal{B},\mathcal{E}_{\mathcal{B}},z_{\mathcal{B}}),
$$

where $\mathcal{R}$ is the synthesized review, $\mathcal{X}$ is the extraction database, $\mathcal{B}$ is a candidate benchmark protocol, $\mathcal{E}_{\mathcal{B}}$ is its resolution evidence, and $z_{\mathcal{B}}\in\{\texttt{resolved},\texttt{fallback},\texttt{unresolved}\}$. Fallback and unresolved benchmark bundles remain planning context and cannot be cited as measured support without a later experiment artifact.

## Diversity-Conditioned Hypothesis Development

Agent Scientist develops hypotheses through three complementary tracks instead of a single unconstrained generation call. The **anchor** track remains close to a named comparator, the **orthogonal** track changes the mechanism or scientific lens while preserving a fair comparator, and the **wildcard** track permits a broader but still bounded and falsifiable departure. The tracks encourage first-principles, data-driven, and cross-domain reasoning while preserving the scientific target encoded in $\mathcal{C}_g$.

Each hypothesis is a typed object containing: a concise claim; motivation from literature; independently testable components; claim type; proposed mechanism; expected outcome; falsification conditions; dataset and compute requirements; baselines; metrics; leakage controls; ablations; and a minimum viable experiment. A candidate then traverses task-alignment checks, novelty grounding, benchmark alignment, reflection, bounded repair, finalization, and pool-diversity checks. Repair precedes final rejection when the violation is recoverable; repeated high overlap, unresolved task mismatch, or loss of falsifiability triggers a hard discard. Empty slots are backfilled without changing the semantic order of accepted tracks.

The quality validator returns a vector rather than an opaque scalar:

$$
\mathbf{q}(h)=
(q_{\mathrm{spec}},q_{\mathrm{feas}},q_{\mathrm{nov}},q_{\mathrm{meas}},q_{\mathrm{claim}})
\in[0,10]^5.
$$

These dimensions measure specificity, feasibility, novelty, measurability, and claim clarity. The default acceptance predicate requires at least four dimensions to reach $7$, with feasibility and claim clarity each reaching $7$. Missing falsification criteria, baselines, metrics, component-isolating ablations, leakage controls, or realistic compute estimates produce explicit penalties and repair instructions.

Accepted candidates receive two independent critiques. A theoretical critic evaluates scientific validity, mechanism, assumptions, and falsifiability; an implementation critic evaluates data access, computational feasibility, baselines, reproducibility, and ablation design. Cross-candidate debate identifies compatible strengths, and a grafted candidate must pass the same validation gates as every other hypothesis.

Multiple judges compare the surviving candidates on novelty, soundness, feasibility, and impact, subject to mandatory goal alignment. Judge outputs contain criterion scores and a winner vote, but the host recomputes each utility:

$$
u_{m,i}
=
\frac{\sum_{r\in\mathcal{Q}}w_{d,r}s_{m,i,r}}
{\sum_{r\in\mathcal{Q}}w_{d,r}},
\qquad
V_i=\sum_m\mathbf{1}[\operatorname{winner}_m=i].
$$

The winner maximizes $V_i$; the mean of valid host-recomputed utilities breaks vote ties, and candidate order provides the final deterministic tie-breaker. Malformed criterion vectors cannot influence the score tie-break. Close decisions trigger a bounded runoff with recorded model identities, votes, margins, retries, and abstentions.

The selected hypothesis is evolved against the accumulated critiques. A separate validator chooses the evolved or original version, or requests one bounded re-evolution. The stage preserves both versions, resolved and unresolved issues, regression risks, judge evidence, and the final selection decision.

## Host-Supervised Staged Experiment Validation

Agent Scientist separates execution from scientific admission. The experiment executor plans, writes code, acquires dependencies and data, runs experiments, diagnoses failures, repairs implementations, and materializes structured artifacts. The host-side supervisor owns the stage state, reviews method and hypothesis faithfulness, evaluates deterministic validators, records transitions, and decides whether the next stage may begin. The executor cannot approve its own stage exit.

The scientific validation sequence is:

| Stage | Purpose | Evidence required for exit |
|---|---|---|
| `stage1_basic_validation` | Establish a minimal runnable slice of the proposed method. | Executable code, a measurable completion signal, and a small real dataset with traceable provenance. Synthetic or proxy-only runs are debugging evidence, not exit evidence. |
| `stage2_real_dataset_validation` | Test the core hypothesis on domain-relevant data. | Real traceable data, executed hypothesis components, fair baselines, suitable metrics, and explicit method-faithfulness evidence. |
| `stage3_systematic_tuning` | Tune the established real-data path without silently changing the scientific claim. | Search space, selection protocol, run manifests, held-out evaluation, and tuning results. |
| `stage4_research_exploration` | Examine scientifically motivated extensions beyond parameter tuning. | Predeclared variants, controlled comparisons, and evidence that distinguishes competing explanations. |
| `stage5_component_ablation` | Isolate the contribution of the proposed components. | Controlled ablations under matched data, evaluation, and compute conditions. |

`completed` denotes host-authorized packaging of the validated experiment record; it is not an additional scientific experiment.

Every scientific stage produces the canonical artifact-key set

$$
\mathcal{O}^{\mathrm{req}}_k={
\texttt{metrics\_json},
\texttt{dataset\_manifest\_json},
\texttt{run\_manifest\_json},
\texttt{report\_md}
\}.
$$

The metrics artifact contains machine-readable measurements and analysis units. The dataset manifest records identity, source, license or access conditions, preprocessing, splits, and leakage controls. The run manifest records code, environment, seeds, commands, model settings, hardware, and output hashes. The report connects the scientific claim to the measurements, baselines, failures, and limitations. Stage-specific writer contracts fix schemas and required evidence while preserving these stable artifact keys.

Within each stage, only `implementation_review` and `stage_transition` are hard phase records. Runtime repair, dependency installation, artifact repair, and metric completion are work intents inside the same stage. An implementation review checks whether the executable method matches both the stage objective and the selected hypothesis. Exhausting a bounded review loop ends reviewer repetition but does not erase unresolved blockers or authorize transition.

The host records a stage transition only when the conjunctive gate passes:

$$
X_k=
T_k\land F_k\land A_k\land P_k\land V_k\land \neg B_k\land H_k,
$$

where $T_k$ denotes technical readiness, $F_k$ method and hypothesis faithfulness, $A_k$ artifact-contract validity, $P_k$ ordered phase completeness, $V_k$ deterministic validator readiness, $B_k$ non-waivable blockers, and $H_k$ explicit host authorization. The paper boundary additionally requires host-authorized completion of the full experimental sequence and a relocatable evidence handoff. Development-only permissive modes cannot produce canonical paper evidence.

## Evidence-Grounded Multimodal Manuscript Synthesis

The manuscript stage consumes an immutable publication view rather than mutable executor state. Its control graph is

$$
\mathcal{P}_0
\xrightarrow{\text{governance and evidence freeze}}
\mathcal{P}_1
\xrightarrow{\text{artifact preparation and visual QA}}
\mathcal{P}_2
\xrightarrow{\text{planning and citation grounding}}
\mathcal{P}_3
\xrightarrow{\text{writing and content review}}
\mathcal{P}_4
\xrightarrow{\text{compile, render, and PDF review}}
\mathcal{P}_5
\xrightarrow{\text{route audit and publish gate}}
(s,\mathcal{M}).
$$

### Governance and evidence freeze

The stage first freezes the venue profile, host judgment, manuscript request, experiment closure, citation policy, and style-exemplar policy. Evidence packaging copies admitted artifacts into a relocatable package and creates a manifest, artifact registry, formula inventory, and claim--evidence graph. Style exemplars influence presentation only; they are never promoted into scientific evidence or citation candidates.

For a manuscript claim $c$ with supporting evidence set $S(c)$, package grounding requires more than a nonempty path string:

$$
\operatorname{grounded}(c)=1
\iff
S(c)\neq\varnothing
\land
\forall e\in S(c),
\operatorname{exists}(e)
\land \operatorname{schema}(e)
\land \operatorname{hash}(e)
\land \operatorname{admissible}(e,c).
$$

The first three predicates establish package integrity; $\operatorname{admissible}(e,c)$ verifies that the evidence type is allowed to support the claim type. Scientific sufficiency remains a content-review judgment and is not inferred from file existence alone. Package-relative paths are authoritative; historical absolute paths are retained only as provenance metadata.

### Artifact preparation and visual QA

The artifact planner maps claims and data fields to tables, quantitative figures, method diagrams, and appendix assets. Each artifact records its source data, transformation, caption, intended claim, active version, and content hash. Visual QA evaluates scientific alignment, legibility, label correctness, caption completeness, scale integrity, and venue layout. Non-waivable findings block asset freeze. Bounded repair creates a new hash-linked version rather than mutating approved evidence in place.

### Planning, writing, and content review

The manuscript planner assigns each section a purpose, claim set, evidence set, artifact set, citation set, length budget, and trimming order. Citation candidates must have resolvable metadata and a recorded relevance rationale before the citation set is frozen. The writer receives only the frozen plan, evidence packets, approved assets, and citation candidates.

Normalization enforces section order, citation markers, mathematical syntax, artifact references, appendix boundaries, and a dedicated limitations section. Content review checks claim--evidence alignment, numerical consistency, citation support, figure and table use, limitations, and scope. Bounded text repair cannot alter measured values, source artifacts, or the admitted scientific claim. Canonical manuscript source is promoted only when the draft, evidence, citation, and artifact hashes agree.

### Compilation, PDF review, and publication

The compilation backend materializes the venue template, resolves references, and produces the PDF from the promoted source. The page budget is a venue-profile parameter rather than a system constant. Render capture and PDF review check overflow, overlap, clipping, caption density, font and symbol integrity, visual readability, and section boundaries. Any repair is bounded, routed to the responsible upstream owner, and followed by recompilation and renewed review.

The final route audit verifies that every terminal decision consumes the active versions and hashes recorded by the upstream gates. A pure publish gate then returns `published`, `publish_blocked`, or `upstream_rework_required`. The canonical manuscript package contains the reviewed source, compiled PDF, approved multimodal assets, citation records, evidence registry, gate ledger, and reconciled hashes.

## Architectural Invariants and Claim Boundaries

Agent Scientist follows six invariants. First, a routing label never disguises a generic capability pack as specialized expertise. Second, a generator or executor never approves its own scientific or publication transition. Third, literature, hypothesis, experiment, manuscript, and host records remain distinct and are linked by stable identifiers and hashes. Fourth, fallback benchmark context, proxy runs, and unverified citations cannot become measured scientific support. Fifth, canonical outputs are created only after their responsible gates pass; filename existence alone does not imply canonical status. Sixth, every blocker identifies the violated contract, supporting evidence, owning component, and permitted repair path.

These invariants define the method independently of a particular scientific domain, model provider, dataset, or venue profile. Empirical claims about effectiveness, domain coverage, reliability, cost, and manuscript quality must be established by the evaluation protocol rather than inferred from architectural availability.
