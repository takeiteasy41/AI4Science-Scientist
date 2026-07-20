import os
from pathlib import Path

from dotenv import load_dotenv
from core.multimodal_writeup.venue_config import (
    default_compile_backend as default_writeup_compile_backend,
    default_page_limit as default_writeup_page_limit,
)
from core.experiment_backend_config import (
    DEFAULT_CODEX_FALLBACK_BACKEND,
    DEFAULT_CODEX_SHADOW_MODE,
    DEFAULT_EXPERIMENT_BACKEND,
    DEFAULT_LEGACY_BACKEND_ENABLED,
    normalize_codex_shadow_mode,
    normalize_experiment_backend,
)

try:
    import yaml
except ImportError as exc:
    raise ImportError("PyYAML is required to load config.yaml. Please install pyyaml.") from exc


load_dotenv()


CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.yaml"


def _load_yaml_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}

    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        data = yaml.safe_load(file) or {}

    if not isinstance(data, dict):
        raise ValueError("config.yaml must contain a top-level mapping")

    return data


_CONFIG = _load_yaml_config()


def _get(path: str, default=None):
    current = _CONFIG
    for key in path.split("."):
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


AI4S_FRAMEWORK_CONTRACT_MODES = frozenset({"legacy", "shadow", "active"})


def normalize_ai4s_framework_contract_mode(value) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in AI4S_FRAMEWORK_CONTRACT_MODES:
        raise ValueError(
            "ai4s_framework.contract_mode must be one of: active, legacy, shadow"
        )
    return normalized


def _get_int_list(path: str, default: list[int]) -> list[int]:
    raw_value = _get(path, default)
    if isinstance(raw_value, (list, tuple)):
        values = raw_value
    else:
        values = [raw_value]

    normalized: list[int] = []
    for item in values:
        try:
            normalized.append(int(item))
        except (TypeError, ValueError):
            continue
    return normalized or list(default)


def _get_str_list(path: str, default: list[str]) -> list[str]:
    raw_value = _get(path, default)
    if isinstance(raw_value, (list, tuple)):
        values = raw_value
    else:
        values = [raw_value]

    normalized: list[str] = []
    for item in values:
        text = _clean_str(item)
        if text:
            normalized.append(text)
    return normalized or list(default)


def _clean_str(value) -> str:
    return str(value or "").strip()


def _normalize_provider_name(provider_name: str) -> str:
    normalized = _clean_str(provider_name).lower().replace("-", "_")
    aliases = {
        "bigmodel": "zhipu",
        "zhipuai": "zhipu",
        "anthropic_compatible": "anthropic",
        "anthropic-compatible": "anthropic",
        "volcengine": "anthropic",
        "openai_compatible": "openai",
        "openai-compatible": "openai",
    }
    return aliases.get(normalized, normalized)


def _infer_provider_from_model_name(model_name: str) -> str:
    normalized = _clean_str(model_name).lower()
    if normalized.startswith("glm"):
        return "zhipu"
    if normalized.startswith(("kimi", "minimax", "deepseek", "doubao", "claude")):
        return "anthropic"
    if normalized.startswith(("gpt", "o1", "o3", "o4")):
        return "openai"
    return ""


def _default_api_key_env_for_provider(provider_name: str) -> str:
    provider = _normalize_provider_name(provider_name)
    mapping = {
        "zhipu": "ZHIPU_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "openai": "OPENAI_API_KEY",
    }
    return mapping.get(provider, "")


def _default_base_url_env_for_provider(provider_name: str) -> str:
    provider = _normalize_provider_name(provider_name)
    mapping = {
        "zhipu": "ZHIPU_BASE_URL",
        "anthropic": "ANTHROPIC_BASE_URL",
        "openai": "OPENAI_BASE_URL",
    }
    return mapping.get(provider, "")


def _default_model_registry() -> dict:
    registry = {}

    def register(alias: str, provider: str):
        registry[alias.lower()] = {
            "provider": provider,
            "model": alias,
            "api_key_env": _default_api_key_env_for_provider(provider),
            "base_url_env": _default_base_url_env_for_provider(provider),
        }

    for model_name in ("glm-5.1", "glm-5","glm-4.7"):
        register(model_name, "zhipu")

    for model_name in ("kimi-k2.5", "minimax-m2.5", "deepseek-v3.2", "doubao-seed-2.0-pro"):
        register(model_name, "anthropic")

    for model_name in ("gpt-5.4", "gpt-5", "gpt-4o", "o1", "o3", "o4"):
        register(model_name, "openai")

    return registry


def _normalize_model_entry(alias: str, raw_entry) -> dict:
    alias_name = _clean_str(alias)
    if not alias_name:
        return {}

    if isinstance(raw_entry, str):
        raw_entry = {"model": raw_entry}
    elif not isinstance(raw_entry, dict):
        raw_entry = {}

    remote_model = _clean_str(raw_entry.get("model")) or alias_name
    provider = _normalize_provider_name(
        raw_entry.get("provider")
        or _infer_provider_from_model_name(alias_name)
        or _infer_provider_from_model_name(remote_model)
    )

    return {
        "provider": provider,
        "model": remote_model,
        "api_key_env": _clean_str(raw_entry.get("api_key_env")) or _default_api_key_env_for_provider(provider),
        "base_url_env": _clean_str(raw_entry.get("base_url_env")) or _default_base_url_env_for_provider(provider),
        "api_key": _clean_str(raw_entry.get("api_key")),
        "base_url": _clean_str(raw_entry.get("base_url")),
        "reasoning_effort": _clean_str(raw_entry.get("reasoning_effort")),
        "anthropic_version": _clean_str(raw_entry.get("anthropic_version")),
    }


def _build_model_registry(raw_models) -> dict:
    registry = _default_model_registry()
    if not isinstance(raw_models, dict):
        return registry

    for alias, raw_entry in raw_models.items():
        normalized_alias = _clean_str(alias).lower()
        normalized_entry = _normalize_model_entry(alias, raw_entry)
        if normalized_alias and normalized_entry:
            registry[normalized_alias] = normalized_entry

    return registry


_MODEL_CONFIGS = _build_model_registry(_CONFIG.get("models"))


class AI4SFrameworkConfig:
    """Single activation owner for the versioned AI4S framework contracts."""

    CONTRACT_MODE = normalize_ai4s_framework_contract_mode(
        _get("ai4s_framework.contract_mode", "shadow")
    )


class Config:
    ZHIPU_API_KEY_ENV = "ZHIPU_API_KEY"
    ZHIPU_API_KEY = os.getenv(ZHIPU_API_KEY_ENV, "")
    API_KEY_ENV = ZHIPU_API_KEY_ENV
    API_KEY = ZHIPU_API_KEY
    ZHIPU_BASE_URL = os.getenv("ZHIPU_BASE_URL", "https://open.bigmodel.cn/api/coding/paas/v4").rstrip("/")
    ANTHROPIC_API_KEY_ENV = "ANTHROPIC_API_KEY"
    ANTHROPIC_API_KEY = os.getenv(ANTHROPIC_API_KEY_ENV, "")
    VOLC_API_KEY_ENV = ANTHROPIC_API_KEY_ENV
    VOLC_API_KEY = ANTHROPIC_API_KEY
    ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "").rstrip("/")
    VOLC_BASE_URL = ANTHROPIC_BASE_URL
    ANTHROPIC_VERSION = os.getenv("ANTHROPIC_VERSION", "2023-06-01")
    VOLC_ANTHROPIC_VERSION = os.getenv("ANTHROPIC_VERSION", "2023-06-01")
    OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
    OPENAI_API_KEY = os.getenv(OPENAI_API_KEY_ENV, "")
    OPENAI_BASE_URL = os.getenv(
        "OPENAI_BASE_URL",
        "https://api.openai.com",
    ).rstrip("/")
    MODEL_CONFIGS = _MODEL_CONFIGS

    MODEL_NAME = _get("llm.model_name", "glm-5.1")
    FAST_MODEL_NAME = _get("llm.fast_model_name", "glm-4.7")
    TOURNAMENT_JUDGE_MODELS = _get(
        "llm.tournament_judge_models",
        ["glm-5.1", "kimi-k2.5", "minimax-m2.5", "deepseek-v3.2", "doubao-seed-2.0-pro", "gpt-5.4"],
    )
    TOURNAMENT_JUDGE_MAX_RETRIES = int(_get("llm.tournament_judge_max_retries", 3))
    TOURNAMENT_JUDGE_RETRY_DELAY = float(_get("llm.tournament_judge_retry_delay", 2.0))
    TEMPERATURE = float(_get("llm.temperature", 0.7))
    REASONING_EFFORT = _clean_str(_get("llm.reasoning_effort", ""))

    USER_PYTHON_PATH = os.getenv(
        "USER_PYTHON_PATH",
        _get("app.user_python_path", "python"),
    )

    _LEGACY_ENV_ATTRS = {
        "ZHIPU_API_KEY": "ZHIPU_API_KEY",
        "ZHIPU_BASE_URL": "ZHIPU_BASE_URL",
        "ANTHROPIC_API_KEY": "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL": "ANTHROPIC_BASE_URL",
        "ANTHROPIC_VERSION": "ANTHROPIC_VERSION",
        "OPENAI_API_KEY": "OPENAI_API_KEY",
        "OPENAI_BASE_URL": "OPENAI_BASE_URL",
    }

    @classmethod
    def _read_env_or_attr(cls, env_name: str) -> str:
        env_value = _clean_str(os.getenv(env_name, ""))
        if env_value:
            return env_value

        attr_name = cls._LEGACY_ENV_ATTRS.get(_clean_str(env_name))
        if attr_name:
            value = _clean_str(getattr(cls, attr_name, ""))
            if value:
                return value
        return ""

    @classmethod
    def _default_base_url_for_provider(cls, provider_name: str) -> str:
        provider = _normalize_provider_name(provider_name)
        if provider == "zhipu":
            return _clean_str(cls.ZHIPU_BASE_URL) or "https://open.bigmodel.cn/api/coding/paas/v4"
        if provider == "anthropic":
            return _clean_str(cls.ANTHROPIC_BASE_URL)
        if provider == "openai":
            return _clean_str(cls.OPENAI_BASE_URL) or "https://api.openai.com"
        return ""

    @classmethod
    def resolve_model_config(cls, model_name: str | None = None) -> dict:
        requested_model = _clean_str(model_name or cls.MODEL_NAME)
        if not requested_model:
            requested_model = "glm-5.1"

        registry = cls.MODEL_CONFIGS if isinstance(cls.MODEL_CONFIGS, dict) else {}
        registry_entry = dict(
            registry.get(requested_model.lower(), {})
            or registry.get(requested_model, {})
        )
        provider = _normalize_provider_name(
            registry_entry.get("provider") or _infer_provider_from_model_name(requested_model) or "zhipu"
        )
        api_model = _clean_str(registry_entry.get("model")) or requested_model
        api_key_env = _clean_str(registry_entry.get("api_key_env")) or _default_api_key_env_for_provider(provider)
        base_url_env = _clean_str(registry_entry.get("base_url_env")) or _default_base_url_env_for_provider(provider)
        api_key = _clean_str(registry_entry.get("api_key")) or cls._read_env_or_attr(api_key_env)
        base_url = _clean_str(registry_entry.get("base_url")) or cls._read_env_or_attr(base_url_env)
        if not base_url:
            base_url = cls._default_base_url_for_provider(provider)

        anthropic_version = (
            _clean_str(registry_entry.get("anthropic_version"))
            or cls._read_env_or_attr("ANTHROPIC_VERSION")
            or "2023-06-01"
        )
        reasoning_effort = _clean_str(registry_entry.get("reasoning_effort")) or cls.REASONING_EFFORT

        return {
            "alias": requested_model,
            "provider": provider,
            "model": api_model,
            "api_key": api_key,
            "api_key_env": api_key_env,
            "base_url": base_url.rstrip("/"),
            "base_url_env": base_url_env,
            "reasoning_effort": reasoning_effort,
            "anthropic_version": anthropic_version,
        }


class ExperimentConfig:
    _RAW_PAPER_GATE_MODE = str(
        _get("experiment.paper_gate_mode", "strict") or "strict"
    ).strip().lower()
    if _RAW_PAPER_GATE_MODE in {"loose", "relaxed", "permissive"}:
        PAPER_GATE_MODE = "loose"
    else:
        PAPER_GATE_MODE = "strict"
    EXPERIMENT_BACKEND = normalize_experiment_backend(
        _get("experiment.experiment_backend", DEFAULT_EXPERIMENT_BACKEND),
        DEFAULT_EXPERIMENT_BACKEND,
    )
    CODEX_SHADOW_MODE = normalize_codex_shadow_mode(
        _get("experiment.codex_shadow_mode", DEFAULT_CODEX_SHADOW_MODE)
    )
    CODEX_FALLBACK_BACKEND = normalize_experiment_backend(
        _get(
            "experiment.codex_fallback_backend",
            DEFAULT_CODEX_FALLBACK_BACKEND,
        ),
        DEFAULT_CODEX_FALLBACK_BACKEND,
    )
    LEGACY_BACKEND_ENABLED = bool(
        _get(
            "experiment.legacy_backend_enabled",
            DEFAULT_LEGACY_BACKEND_ENABLED,
        )
    )
    CODEX_BACKEND_ENABLED = bool(_get("experiment.codex_backend_enabled", True))
    CODEX_CLI_BINARY = str(_get("experiment.codex_cli_binary", "codex") or "codex").strip()
    CODEX_DOCKER_BINARY = str(_get("experiment.codex_docker_binary", "docker") or "docker").strip()
    CODEX_DOCKER_IMAGE = str(
        _get("experiment.codex_docker_image", "ai4s-codex-executor:latest")
        or "ai4s-codex-executor:latest"
    ).strip()
    CODEX_MOUNT_HOST_CLI = bool(
        _get("experiment.codex_mount_host_cli", False)
    )
    CODEX_SANDBOX = str(
        _get("experiment.codex_sandbox", "workspace-write") or "workspace-write"
    ).strip()
    CODEX_ASK_FOR_APPROVAL = str(
        _get("experiment.codex_ask_for_approval", "never") or "never"
    ).strip()
    CODEX_EXEC_TIMEOUT_SECONDS = int(
        _get("experiment.codex_exec_timeout_seconds", 600)
    )
    CODEX_DOCKER_TIMEOUT_SECONDS = int(
        _get("experiment.codex_docker_timeout_seconds", 900)
    )
    CODEX_DOCKER_OBSERVABLE_MODE = bool(
        _get("experiment.codex_docker_observable_mode", False)
    )
    CODEX_DOCKER_CONTAINER_NAME_PREFIX = str(
        _get("experiment.codex_docker_container_name_prefix", "codex-observe")
        or "codex-observe"
    ).strip()
    CODEX_EXECUTION_MODE = str(
        _get("experiment.codex_execution_mode", "live") or "live"
    ).strip().lower()
    EXPERIMENT_DATASET_POLICY = str(
        _get(
            "experiment.dataset_policy",
            "ai4s_datasets_then_hf_then_openml_then_uci",
        )
    )
    EXPERIMENT_START_STAGE = str(
        _get("experiment.start_stage", "") or ""
    ).strip()
    EXPERIMENT_GPU_MODE = str(_get("experiment.gpu_mode", "prefer")).strip().lower()
    EXPERIMENT_PAPER_ENTRY_POLICY = str(
        _get("experiment.paper_entry_policy", "stage5_only")
    ).strip().lower()
    ENFORCE_STAGE2_HYPOTHESIS_FAITHFULNESS = bool(
        _get("experiment.enforce_stage2_hypothesis_faithfulness", True)
    )
    AUTO_FIX_MAX_ATTEMPTS = 5
    PARAMETER_TUNING_MAX_ITERATIONS = int(_get("experiment.parameter_tuning_max_iterations", 3))


class LiteratureSearchConfig:
    MIN_PAPERS = int(_get("literature_search.min_papers", 50))
    MAX_PAPERS = int(_get("literature_search.max_papers", 100))
    BATCH_SIZE = int(_get("literature_search.batch_size", 10))
    FALLBACK_PAPERS = int(_get("literature_search.fallback_papers", 5))

    USE_PARALLEL_SEARCH = bool(_get("literature_search.use_parallel_search", True))
    MAX_PARALLEL_WORKERS = int(_get("literature_search.max_parallel_workers", 3))
    PARALLEL_DELAY = float(_get("literature_search.parallel_delay", 1.5))

    USE_HYBRID_SEARCH = bool(_get("literature_search.use_hybrid_search", True))
    BM25_WEIGHT = float(_get("literature_search.bm25_weight", 0.4))
    DENSE_WEIGHT = float(_get("literature_search.dense_weight", 0.4))
    CITATION_WEIGHT = float(_get("literature_search.citation_weight", 0.2))
    ARXIV_ENABLED = bool(_get("literature_search.arxiv_enabled", True))
    ARXIV_SERIAL_MODE = bool(_get("literature_search.arxiv_serial_mode", True))
    ARXIV_MIN_INTERVAL = float(_get("literature_search.arxiv_min_interval", 6.0))
    ARXIV_RATE_LIMIT_COOLDOWN = float(_get("literature_search.arxiv_rate_limit_cooldown", 30.0))
    ARXIV_MAX_RESULTS_PER_QUERY = int(_get("literature_search.arxiv_max_results_per_query", 10))

    USE_SEMANTIC_DEDUP = True
    SEMANTIC_THRESHOLD = 0.9
    EDIT_DISTANCE_THRESHOLD = 5
    ADAPTIVE_RATE_LIMIT = True
    CIRCUIT_RESET_TIME = 60
    CIRCUIT_FAILURE_THRESHOLD = 10
    DEFAULT_RATES = {
        "arxiv": {"rate": 1.0 / max(ARXIV_MIN_INTERVAL, 1.0), "capacity": 1},
        "openalex": {"rate": 2.0, "capacity": 10},
        "crossref": {"rate": 1.5, "capacity": 5},
        "europe_pmc": {"rate": 2.0, "capacity": 10},
        "duckduckgo": {"rate": 0.5, "capacity": 10},
    }
    DUCKDUCKGO_TIMEOUT = 20
    DUCKDUCKGO_MAX_RETRIES = 2
    DUCKDUCKGO_RETRY_BASE_DELAY = 3
    DEDUP_JACCARD_THRESHOLD = 0.95
    DEDUP_EDIT_DISTANCE_THRESHOLD = 10
    DEDUP_MIN_TITLE_LEN_DIFF = 10
    CITATION_EXPANSION_MIN_SEEDS = 5
    CITATION_EXPANSION_MAX_SEEDS = 10
    CITATION_EXPANSION_CITATIONS_PER_PAPER = 3
    CITATION_EXPANSION_REFERENCES_PER_PAPER = 2
    PARALLEL_QUERY_TIMEOUT = 60
    PARALLEL_EXTRACT_TIMEOUT = 120
    HYBRID_TOP_K = 100


class HypothesisConfig:
    USE_PARALLEL_EVAL = bool(_get("hypothesis.use_parallel_eval", True))
    USE_BATCH_VALIDATION = bool(_get("hypothesis.use_batch_validation", True))
    BATCH_VALIDATION_SINGLE_FALLBACK = bool(_get("hypothesis.batch_validation_single_fallback", True))
    MAX_PARALLEL_WORKERS = int(_get("hypothesis.max_parallel_workers", 2))
    PARALLEL_DELAY = float(_get("hypothesis.parallel_delay", 2.0))
    CANDIDATE_COUNT = int(_get("hypothesis.candidate_count", 3))
    IDEATION_LOOP_ENABLED = bool(_get("hypothesis.ideation_loop_enabled", False))
    IDEATION_SLOT_ATTEMPT_BUDGETS = _get_int_list(
        "hypothesis.ideation_slot_attempt_budgets",
        [1] * max(1, CANDIDATE_COUNT),
    )
    IDEATION_OVERFLOW_ATTEMPTS = max(
        0,
        int(_get("hypothesis.ideation_overflow_attempts", 6)),
    )
    IDEATION_PREACCEPT_QUALITY_GATE_ENABLED = bool(
        _get("hypothesis.ideation_preaccept_quality_gate_enabled", False)
    )
    IDEATION_PREACCEPT_MIN_FEASIBILITY = max(
        0.0,
        float(_get("hypothesis.ideation_preaccept_min_feasibility", 0.0)),
    )
    IDEATION_PREACCEPT_MIN_CLAIM_CLARITY = max(
        0.0,
        float(_get("hypothesis.ideation_preaccept_min_claim_clarity", 0.0)),
    )
    IDEATION_PREACCEPT_MIN_MEASURABILITY = max(
        0.0,
        float(_get("hypothesis.ideation_preaccept_min_measurability", 0.0)),
    )
    IDEATION_PREACCEPT_REPAIR_ROUNDS = max(
        0,
        int(_get("hypothesis.ideation_preaccept_repair_rounds", 0)),
    )
    IDEATION_REFLECTION_ROUNDS = max(
        0,
        int(_get("hypothesis.ideation_reflection_rounds", 2)),
    )
    IDEATION_GROUNDING_TOP_K = max(
        1,
        int(_get("hypothesis.ideation_grounding_top_k", 5)),
    )
    IDEATION_ARCHIVE_ENABLED = bool(_get("hypothesis.ideation_archive_enabled", True))
    IDEATION_ARCHIVE_RECENT_ITEMS = max(
        1,
        int(_get("hypothesis.ideation_archive_recent_items", 4)),
    )
    IDEATION_USE_BENCHMARK_CONTRACT = bool(
        _get("hypothesis.ideation_use_benchmark_contract", True)
    )
    IDEATION_FINALIZE_REQUIRE_GROUNDING = bool(
        _get("hypothesis.ideation_finalize_require_grounding", True)
    )
    REFINE_ITERATIONS = int(_get("hypothesis.refine_iterations", 3))
    TARGET_GRADE = _get("hypothesis.target_grade", "B")
    VALIDATOR_REQUIRE_STRICT_JSON = bool(_get("hypothesis.validator_require_strict_json", True))
    MIN_FEASIBILITY_FOR_B = float(_get("hypothesis.min_feasibility_for_b", 7.0))
    MIN_CLAIM_CLARITY_FOR_B = float(_get("hypothesis.min_claim_clarity_for_b", 7.0))
    MIN_FEASIBILITY_FOR_A = float(_get("hypothesis.min_feasibility_for_a", 8.0))
    MIN_CLAIM_CLARITY_FOR_A = float(_get("hypothesis.min_claim_clarity_for_a", 8.0))
    LITERATURE_SUMMARY_ENABLED = bool(_get("hypothesis.literature_summary_enabled", True))
    LITERATURE_SUMMARY_MAX_CHARS = int(_get("hypothesis.literature_summary_max_chars", 6000))
    LITERATURE_SUMMARY_RETRY_ATTEMPTS = max(
        1,
        int(_get("hypothesis.literature_summary_retry_attempts", 3)),
    )
    JUDGE_USE_STRUCTURED_SUMMARIES = bool(_get("hypothesis.judge_use_structured_summaries", True))
    JUDGE_USE_STRUCTURED_DEBATE_SUMMARY = bool(_get("hypothesis.judge_use_structured_debate_summary", True))
    JUDGE_STRUCTURED_DEBATE_SUMMARY_CHARS = int(_get("hypothesis.judge_structured_debate_summary_chars", 420))
    JUDGE_HYPOTHESIS_EXCERPT_CHARS = int(_get("hypothesis.judge_hypothesis_excerpt_chars", 900))
    JUDGE_DEBATE_EXCERPT_CHARS = int(_get("hypothesis.judge_debate_excerpt_chars", 900))
    JUDGE_SIGNAL_MAX_ITEMS = int(_get("hypothesis.judge_signal_max_items", 4))
    JUDGE_SIGNAL_MAX_CHARS = int(_get("hypothesis.judge_signal_max_chars", 320))
    JUDGE_ENABLE_ADAPTIVE_BRANCHING = bool(_get("hypothesis.judge_enable_adaptive_branching", True))
    JUDGE_CLOSE_CALL_MAX_VOTE_MARGIN = int(_get("hypothesis.judge_close_call_max_vote_margin", 1))
    JUDGE_CLOSE_CALL_MAX_SCORE_MARGIN = float(_get("hypothesis.judge_close_call_max_score_margin", 0.35))
    JUDGE_CLEAR_WIN_MIN_VOTE_MARGIN = int(_get("hypothesis.judge_clear_win_min_vote_margin", 2))
    JUDGE_CLEAR_WIN_MIN_SCORE_MARGIN = float(_get("hypothesis.judge_clear_win_min_score_margin", 0.75))
    JUDGE_RUNOFF_TOP_K = int(_get("hypothesis.judge_runoff_top_k", 2))
    CRITIC_USE_QUALITY_REPORT = bool(_get("hypothesis.critic_use_quality_report", True))
    CRITIC_USE_DEBATE_HISTORY = bool(_get("hypothesis.critic_use_debate_history", True))
    CROSS_DEBATE_COMPACT_CONTEXT = bool(_get("hypothesis.cross_debate_compact_context", True))
    CROSS_DEBATE_HYPOTHESIS_MAX_CHARS = int(_get("hypothesis.cross_debate_hypothesis_max_chars", 420))
    CROSS_DEBATE_DEBATE_MAX_CHARS = int(_get("hypothesis.cross_debate_debate_max_chars", 420))
    CROSS_DEBATE_RAW_HISTORY_MAX_CHARS = int(_get("hypothesis.cross_debate_raw_history_max_chars", 2000))
    CRITIC_QUALITY_REPORT_MAX_CHARS = int(_get("hypothesis.critic_quality_report_max_chars", 1200))
    CRITIC_DEBATE_HISTORY_MAX_CHARS = int(_get("hypothesis.critic_debate_history_max_chars", 1400))
    CRITIC_PERSPECTIVE_MAX_CHARS = int(_get("hypothesis.critic_perspective_max_chars", 1000))
    DIVERSITY_RESAMPLING_MAX_ATTEMPTS = int(_get("hypothesis.diversity_resampling_max_attempts", 3))
    DIVERSITY_SIMILARITY_THRESHOLD = float(_get("hypothesis.diversity_similarity_threshold", 0.72))
    DIVERSITY_AVOIDANCE_EXCERPT_CHARS = int(_get("hypothesis.diversity_avoidance_excerpt_chars", 220))
    SAVE_HYPOTHESIS_STAGE_SNAPSHOTS = bool(_get("hypothesis.save_hypothesis_stage_snapshots", True))
    SNAPSHOT_SUMMARY_ONLY = bool(_get("hypothesis.snapshot_summary_only", True))
    HYPOTHESIS_STAGE_SNAPSHOT_MAX_FILES = max(
        1,
        int(_get("hypothesis.hypothesis_stage_snapshot_max_files", 10)),
    )
    TRACK_STAGE_METRICS = bool(_get("hypothesis.track_stage_metrics", True))
    GRAFTING_CLEAR_WIN_DIRECT_ADOPT = bool(_get("hypothesis.grafting_clear_win_direct_adopt", False))
    REFINE_REVALIDATE_IN_BATCH = bool(_get("hypothesis.refine_revalidate_in_batch", True))
    DEBATE_USE_STRUCTURED_HISTORY = bool(_get("hypothesis.debate_use_structured_history", True))
    DEBATE_STEP_RETRY_ATTEMPTS = max(0, int(_get("hypothesis.debate_step_retry_attempts", 1)))
    DEBATE_HISTORY_SUMMARY_MAX_CHARS = int(_get("hypothesis.debate_history_summary_max_chars", 1200))
    DEBATE_COMPACT_QUALITY_CONTEXT = bool(_get("hypothesis.debate_compact_quality_context", True))
    DEBATE_QUALITY_CONTEXT_MAX_CHARS = int(_get("hypothesis.debate_quality_context_max_chars", 900))
    DEBATE_COMPACT_REBUTTAL_CONTEXT = bool(_get("hypothesis.debate_compact_rebuttal_context", True))
    DEBATE_CRITIQUE_MAX_CHARS = int(_get("hypothesis.debate_critique_max_chars", 900))
    DEBATE_ADAPTIVE_SECOND_ROUND = bool(_get("hypothesis.debate_adaptive_second_round", True))
    DEBATE_ADAPTIVE_MAX_FINALISTS = int(_get("hypothesis.debate_adaptive_max_finalists", 2))
    DEBATE_ADAPTIVE_SCORE_MARGIN = float(_get("hypothesis.debate_adaptive_score_margin", 2.5))
    GENERATOR_AUX_USE_STRUCTURED_CONTEXT = bool(_get("hypothesis.generator_aux_use_structured_context", True))
    GENERATOR_AUX_ENABLE_RAW_FALLBACK = bool(_get("hypothesis.generator_aux_enable_raw_fallback", True))
    GENERATOR_AUX_CONTEXT_MAX_CHARS = int(_get("hypothesis.generator_aux_context_max_chars", 2200))
    GENERATOR_AUX_RAW_CONTEXT_MAX_CHARS = int(_get("hypothesis.generator_aux_raw_context_max_chars", 6000))
    GENERATOR_AUX_MAX_SIGNALS = int(_get("hypothesis.generator_aux_max_signals", 6))
    SCIENTIFIC_STORY_SOFT_MAX_CHARS = int(
        _get("hypothesis.scientific_story_soft_max_chars", 1200)
    )
    SCIENTIFIC_STORY_HARD_MAX_CHARS = int(
        _get("hypothesis.scientific_story_hard_max_chars", 2200)
    )
    FINDINGS_MEMORY_ENABLED = bool(_get("hypothesis.findings_memory_enabled", True))
    FINDINGS_MEMORY_STORE_HYPOTHESIS_OUTCOMES = bool(
        _get("hypothesis.findings_memory_store_hypothesis_outcomes", True)
    )
    FINDINGS_MEMORY_USE_HYPOTHESIS_CONTEXT = bool(
        _get("hypothesis.findings_memory_use_hypothesis_context", True)
    )
    FINDINGS_MEMORY_HYPOTHESIS_MAX_ITEMS = max(
        1,
        int(_get("hypothesis.findings_memory_hypothesis_max_items", 3)),
    )
    FINDINGS_MEMORY_HYPOTHESIS_MAX_CHARS = int(
        _get("hypothesis.findings_memory_hypothesis_max_chars", 1200)
    )
    FINDINGS_MEMORY_MAX_ENTRIES = max(
        10,
        int(_get("hypothesis.findings_memory_max_entries", 300)),
    )
    EVOLUTION_VALIDATION_PARSE_FAILURE_STRATEGY = str(
        _get("hypothesis.evolution_validation_parse_failure_strategy", "use_original")
    ).strip().lower()
    EVOLUTION_RETRY_ON_USE_ORIGINAL = bool(_get("hypothesis.evolution_retry_on_use_original", False))

    VALIDATION_TIMEOUT = int(_get("hypothesis.validation_timeout", 60))
    REFINE_TIMEOUT = int(_get("hypothesis.refine_timeout", 120))
    DEBATE_TIMEOUT = int(_get("hypothesis.debate_timeout", 300))
    CRITIC_LLM_TIMEOUT = int(_get("hypothesis.critic_llm_timeout", 180))
    REFINE_LLM_TIMEOUT = int(_get("hypothesis.refine_llm_timeout", 180))
    GENERATOR_DEBATE_LLM_TIMEOUT = int(_get("hypothesis.generator_debate_llm_timeout", 180))
    EVOLVE_LLM_TIMEOUT = int(_get("hypothesis.evolve_llm_timeout", 240))
    EVOLUTION_VALIDATION_LLM_TIMEOUT = int(_get("hypothesis.evolution_validation_llm_timeout", 180))
    CROSS_DEBATE_LLM_TIMEOUT = int(_get("hypothesis.cross_debate_llm_timeout", 180))
    GRAFTING_LLM_TIMEOUT = int(_get("hypothesis.grafting_llm_timeout", 180))
    GRAFT_EVALUATION_LLM_TIMEOUT = int(_get("hypothesis.graft_evaluation_llm_timeout", 180))
    GRADE_A_MIN = 8.0
    GRADE_B_MIN = 7.0
    GRADE_C_MIN = 6.0
    DEFAULT_SCORE = 5.0


class LLMConfig:
    USE_BATCH_MODE = bool(_get("llm.use_batch_mode", True))
    BATCH_SIZE = int(_get("llm.batch_size", 3))
    BATCH_TIMEOUT = float(_get("llm.batch_timeout", 3.0))
    BATCH_REQUEST_TIMEOUT_FLOOR = int(_get("llm.batch_request_timeout_floor", 30))
    BATCH_RESULT_WAIT_TIMEOUT_FLOOR = int(_get("llm.batch_result_wait_timeout_floor", 30))
    REQUEST_DELAY = float(_get("llm.request_delay", 1.0))
    REQUEST_TIMEOUT = int(_get("llm.request_timeout", 600))
    RETRY_BASE_DELAY = float(_get("llm.retry_base_delay", 0.6))
    RETRY_BACKOFF_MULTIPLIER = float(_get("llm.retry_backoff_multiplier", 1.35))
    RETRY_JITTER_MAX = float(_get("llm.retry_jitter_max", 0.25))
    RATE_LIMIT_COOLDOWN = float(_get("llm.rate_limit_cooldown", 5.0))
    REASONING_EFFORT = _clean_str(_get("llm.reasoning_effort", ""))

    @classmethod
    def reasoning_effort_for_model(cls, model_name: str | None = None) -> str:
        resolved = Config.resolve_model_config(model_name)
        return _clean_str(resolved.get("reasoning_effort"))


class PaperConfig:
    USE_PARALLEL_WRITE = bool(_get("paper.use_parallel_write", True))
    MAX_PARALLEL_WORKERS = int(_get("paper.max_parallel_workers", 2))
    PARALLEL_DELAY = 2.0
    USE_STYLE_UNIFY = bool(_get("paper.use_style_unify", True))
    PIPELINE_MODE = (
        _clean_str(_get("paper.pipeline_mode", "multimodal_only")).lower()
        or "multimodal_only"
    )
    if PIPELINE_MODE != "multimodal_only":
        PIPELINE_MODE = "multimodal_only"
    STAGE_IMPL = (
        _clean_str(_get("paper.stage_impl", "multimodal_v2")).lower()
        or "multimodal_v2"
    )
    if STAGE_IMPL != "multimodal_v2":
        STAGE_IMPL = "multimodal_v2"
    STAGE_V2_ENABLED = bool(_get("paper.stage_v2_enabled", True))
    STAGE_V2_OUTPUT_ROOT = _clean_str(
        _get("paper.stage_v2_output_root", "results/paper_multimodal_v2")
    ) or "results/paper_multimodal_v2"
    STAGE_V2_GOVERNANCE_POLICY = (
        _get("paper.stage_v2_governance_policy", {}) or {}
    )
    STAGE_V2_COMPILE_BACKEND = (
        _clean_str(
            _get(
                "paper.stage_v2_compile_backend",
                default_writeup_compile_backend(None),
            )
        ).lower()
        or default_writeup_compile_backend(None)
    )
    if STAGE_V2_COMPILE_BACKEND not in {
        "deterministic_markdown_pdf",
        "aaai_latex",
    }:
        raise ValueError(
            "paper.stage_v2_compile_backend must be deterministic_markdown_pdf "
            "or aaai_latex"
        )
    STAGE_V2_COMPILE_REQUIRE_TEX = bool(
        _get(
            "paper.stage_v2_compile_require_tex",
            STAGE_V2_COMPILE_BACKEND == "aaai_latex",
        )
    )
    MULTIMODAL_ENABLED = bool(_get("paper.multimodal_enabled", True))
    MULTIMODAL_ROUTE_MODE = (
        _clean_str(_get("paper.multimodal_route_mode", "native")).lower()
        or "native"
    )
    if MULTIMODAL_ROUTE_MODE not in {"native", "codex_skills"}:
        MULTIMODAL_ROUTE_MODE = "native"
    MULTIMODAL_OUTPUT_ROOT = _clean_str(
        _get("paper.multimodal_output_root", "results/paper_multimodal")
    ) or "results/paper_multimodal"
    MULTIMODAL_PACKAGE_NAME = _clean_str(
        _get("paper.multimodal_package_name", "final_paper_package")
    ) or "final_paper_package"
    MULTIMODAL_MODEL_WRITEUP = (
        _clean_str(
            _get("paper.multimodal_model_writeup", Config.MODEL_NAME)
        )
        or Config.MODEL_NAME
    )
    MULTIMODAL_MODEL_WRITEUP_SMALL = (
        _clean_str(
            _get("paper.multimodal_model_writeup_small", Config.FAST_MODEL_NAME)
        )
        or Config.FAST_MODEL_NAME
    )
    MULTIMODAL_MODEL_WRITEUP_FALLBACKS = _get_str_list(
        "paper.multimodal_model_writeup_fallbacks",
        [],
    )
    MULTIMODAL_MODEL_WRITEUP_SMALL_FALLBACKS = _get_str_list(
        "paper.multimodal_model_writeup_small_fallbacks",
        [],
    )
    MULTIMODAL_MODEL_VLM = _clean_str(_get("paper.multimodal_model_vlm", ""))
    MULTIMODAL_MODEL_VLM_FALLBACKS = _get_str_list(
        "paper.multimodal_model_vlm_fallbacks",
        [],
    )
    MULTIMODAL_FORCE_NO_WRITING = bool(
        _get("paper.multimodal_force_no_writing", False)
    )
    MULTIMODAL_PRESERVE_EXISTING_MARKDOWN = bool(
        _get("paper.multimodal_preserve_existing_markdown", False)
    )
    MULTIMODAL_NUM_CITE_ROUNDS = max(
        0,
        int(_get("paper.multimodal_num_cite_rounds", 8)),
    )
    MULTIMODAL_WRITEUP_REFLECTIONS = max(
        0,
        int(_get("paper.multimodal_writeup_reflections", 2)),
    )
    MULTIMODAL_PAGE_LIMIT = max(
        1,
        int(
            _get(
                "paper.multimodal_page_limit",
                default_writeup_page_limit(None),
            )
        ),
    )
    MULTIMODAL_MAIN_TEXT_PAGE_POLICY = (
        _clean_str(
            _get("paper.multimodal_main_text_page_policy", "exact")
        ).lower()
        or "exact"
    )
    if MULTIMODAL_MAIN_TEXT_PAGE_POLICY not in {"exact", "upper_bound"}:
        MULTIMODAL_MAIN_TEXT_PAGE_POLICY = "exact"
    MULTIMODAL_MAIN_TEXT_PAGE_TARGET = max(
        1,
        int(_get("paper.multimodal_main_text_page_target", MULTIMODAL_PAGE_LIMIT)),
    )
    MULTIMODAL_CODEX_WRITER_SESSION_REUSE = bool(
        _get("paper.multimodal_codex_writer_session_reuse", True)
    )
    MULTIMODAL_CODEX_WRITER_EXTRA_SKILL_PATHS = _get_str_list(
        "paper.multimodal_codex_writer_extra_skill_paths",
        [],
    )
    MULTIMODAL_TIMEOUT_SECONDS = max(
        60,
        int(_get("paper.multimodal_timeout_seconds", 1800)),
    )
    MULTIMODAL_RETRY_ATTEMPTS = max(
        1,
        int(_get("paper.multimodal_retry_attempts", 2)),
    )
    MULTIMODAL_RETRY_BACKOFF_SECONDS = max(
        0,
        int(_get("paper.multimodal_retry_backoff_seconds", 5)),
    )
    MULTIMODAL_LOCAL_PLOT_TIMEOUT_SECONDS = max(
        10,
        int(_get("paper.multimodal_local_plot_timeout_seconds", 120)),
    )
    MULTIMODAL_REFLECTION_STATELESS = bool(
        _get("paper.multimodal_reflection_stateless", True)
    )
    MULTIMODAL_CITATION_LOCAL_FIRST = bool(
        _get("paper.multimodal_citation_local_first", True)
    )
    MULTIMODAL_CITATION_EXTERNAL_POLICY = (
        _clean_str(_get("paper.multimodal_citation_external_policy", "auto")).lower()
        or "auto"
    )
    if MULTIMODAL_CITATION_EXTERNAL_POLICY not in {"auto", "always", "never"}:
        MULTIMODAL_CITATION_EXTERNAL_POLICY = "auto"
    MULTIMODAL_CITATION_LOCAL_SKIP_MIN_CANDIDATES = max(
        0,
        int(_get("paper.multimodal_citation_local_skip_min_candidates", 10)),
    )
    MULTIMODAL_FIGURE_DESCRIPTION_MODE = (
        _clean_str(_get("paper.multimodal_figure_description_mode", "missing_only")).lower()
        or "missing_only"
    )
    if MULTIMODAL_FIGURE_DESCRIPTION_MODE not in {
        "disabled",
        "missing_only",
        "missing_or_heuristic",
        "all",
    }:
        MULTIMODAL_FIGURE_DESCRIPTION_MODE = "missing_only"
    MULTIMODAL_PRECOMPUTED_FIGURE_ALLOW_APPENDIX_GAPS = bool(
        _get("paper.multimodal_precomputed_figure_allow_appendix_gaps", True)
    )
    MULTIMODAL_CODEX_ROUTE_SCRIPT = _clean_str(
        _get(
            "paper.multimodal_codex_route_script",
            "scripts/multimodal_codex_paper_route.py",
        )
    ) or "scripts/multimodal_codex_paper_route.py"
    MULTIMODAL_CODEX_MODEL = (
        _clean_str(_get("paper.multimodal_codex_model", Config.MODEL_NAME))
        or Config.MODEL_NAME
    )
    MULTIMODAL_METHOD_FIGURE_IMAGE_MODEL = _clean_str(
        _get("paper.multimodal_method_figure_image_model", "gpt-image-2")
    )
    MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE = (
        _clean_str(_get("paper.multimodal_method_figure_image_size", "1024x1024"))
        or "1024x1024"
    )
    _MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE_CANDIDATES = _get_str_list(
        "paper.multimodal_method_figure_image_size_candidates",
        ["1536x1024", "1792x1024", "1024x1024"],
    )
    MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE_CANDIDATES = list(
        dict.fromkeys(
            [
                MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE,
                *_MULTIMODAL_METHOD_FIGURE_IMAGE_SIZE_CANDIDATES,
            ]
        )
    )
    MULTIMODAL_METHOD_FIGURE_IMAGE_RESPONSE_FORMAT = (
        _clean_str(
            _get("paper.multimodal_method_figure_image_response_format", "url")
        ).lower()
        or "url"
    )
    if MULTIMODAL_METHOD_FIGURE_IMAGE_RESPONSE_FORMAT not in {"url", "b64_json"}:
        MULTIMODAL_METHOD_FIGURE_IMAGE_RESPONSE_FORMAT = "url"
    MULTIMODAL_METHOD_FIGURE_REVIEWER_MODEL = _clean_str(
        _get(
            "paper.multimodal_method_figure_reviewer_model",
            MULTIMODAL_MODEL_VLM,
        )
    )
    MULTIMODAL_METHOD_FIGURE_REVIEWER_REQUIRED = bool(
        _get("paper.multimodal_method_figure_reviewer_required", False)
    )
    MULTIMODAL_METHOD_FIGURE_VLM_RETRY_ATTEMPTS = max(
        1,
        int(_get("paper.multimodal_method_figure_vlm_retry_attempts", 3)),
    )
    MULTIMODAL_METHOD_FIGURE_VLM_CONNECT_TIMEOUT_SECONDS = max(
        1,
        int(
            _get(
                "paper.multimodal_method_figure_vlm_connect_timeout_seconds",
                60,
            )
        ),
    )
    MULTIMODAL_METHOD_FIGURE_VLM_READ_TIMEOUT_SECONDS = max(
        MULTIMODAL_METHOD_FIGURE_VLM_CONNECT_TIMEOUT_SECONDS,
        int(
            _get(
                "paper.multimodal_method_figure_vlm_read_timeout_seconds",
                180,
            )
        ),
    )
    MULTIMODAL_METHOD_FIGURE_REVIEW_REPAIR_ATTEMPTS = max(
        0,
        int(_get("paper.multimodal_method_figure_review_repair_attempts", 2)),
    )
    MULTIMODAL_MANAGED_IMAGE_REVIEW_REPAIR_ATTEMPTS = max(
        0,
        int(_get("paper.multimodal_managed_image_review_repair_attempts", 1)),
    )
    MULTIMODAL_METHOD_FIGURE_IMAGE_REQUEST_TIMEOUT_SECONDS = max(
        1,
        int(
            _get(
                "paper.multimodal_method_figure_image_request_timeout_seconds",
                180,
            )
        ),
    )
    MULTIMODAL_METHOD_FIGURE_IMAGE_REQUEST_RETRY_ATTEMPTS = max(
        0,
        int(
            _get(
                "paper.multimodal_method_figure_image_request_retry_attempts",
                1,
            )
        ),
    )
    MULTIMODAL_MANAGED_IMAGE_ALLOW_LOCAL_FALLBACK = bool(
        _get("paper.multimodal_managed_image_allow_local_fallback", False)
    )
    MULTIMODAL_VISUAL_GATE_APPROVE_AFTER_RETRY_EXHAUSTION = bool(
        _get(
            "paper.multimodal_visual_gate_approve_after_retry_exhaustion",
            False,
        )
    )
    _MULTIMODAL_VISUAL_GATE_MODE = _clean_str(
        _get("paper.multimodal_visual_gate_mode", "strict")
    ).lower()
    MULTIMODAL_VISUAL_GATE_MODE = (
        "loose"
        if _MULTIMODAL_VISUAL_GATE_MODE in {"loose", "relaxed", "permissive"}
        else "strict"
    )
    MULTIMODAL_CODEX_CONFIG_OVERRIDES = _get_str_list(
        "paper.multimodal_codex_config_overrides",
        [],
    )
    MULTIMODAL_CODEX_DEBUG_MODE = bool(
        _get("paper.multimodal_codex_debug_mode", False)
    )
    MULTIMODAL_CODEX_TIMEOUT_SECONDS = max(
        60,
        int(_get("paper.multimodal_codex_timeout_seconds", 1800)),
    )
    # The Docker CLI must confirm container creation before a full Codex run
    # can be allowed to consume the long execution timeout.
    MULTIMODAL_CODEX_STARTUP_TIMEOUT_SECONDS = max(
        10,
        int(_get("paper.multimodal_codex_startup_timeout_seconds", 90)),
    )
    MULTIMODAL_CODEX_IMAGE_PREFLIGHT_TIMEOUT_SECONDS = max(
        1,
        int(
            _get(
                "paper.multimodal_codex_image_preflight_timeout_seconds",
                15,
            )
        ),
    )
    MULTIMODAL_CODEX_DRY_RUN = bool(
        _get("paper.multimodal_codex_dry_run", False)
    )
    MULTIMODAL_CODEX_SANDBOX = (
        _clean_str(_get("paper.multimodal_codex_sandbox", "workspace-write")).lower()
        or "workspace-write"
    )
    if MULTIMODAL_CODEX_SANDBOX not in {
        "workspace-write",
        "danger-full-access",
    }:
        MULTIMODAL_CODEX_SANDBOX = "workspace-write"
    _PROMPT_BUDGETS = _get("paper.multimodal_prompt_budget_chars", {}) or {}
    if not isinstance(_PROMPT_BUDGETS, dict):
        _PROMPT_BUDGETS = {}
    MULTIMODAL_PROMPT_BUDGET_MAIN = max(
        10000,
        int(_PROMPT_BUDGETS.get("main", 180000)),
    )
    MULTIMODAL_PROMPT_BUDGET_SECTION = max(
        4000,
        int(_PROMPT_BUDGETS.get("section", 30000)),
    )
    MULTIMODAL_PROMPT_BUDGET_REFLECTION = max(
        4000,
        int(_PROMPT_BUDGETS.get("reflection", 40000)),
    )
    MULTIMODAL_PROMPT_BUDGET_CITATION = max(
        4000,
        int(_PROMPT_BUDGETS.get("citation", 60000)),
    )


class GitHubConfig:
    MAX_REPOS = int(_get("github.max_repos", 5))
    MAX_RESULTS_PER_QUERY = int(_get("github.max_results_per_query", 10))

    RATE_LIMIT_REQUESTS = 30
    RATE_LIMIT_WINDOW_SECONDS = 60
    REQUEST_TIMEOUT = 30
    SUMMARY_TIMEOUT = 60
    SEARCH_TERMS_COUNT = 5
    MAX_CORE_FILES = 2
    MAX_CORE_FILE_LINES = 300
    TREE_MAX_DEPTH = 3
    INTER_SEARCH_DELAY = 0.3


class WorkflowConfig:
    GENERATION_MAX_RETRIES = 3
    GENERATION_RETRY_DELAY = 2
