"""全局配置，统一从环境变量或 .env 读取。"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "test"                 # test | prod
    llm_provider: str = "deepseek"
    openai_compatible_base_url: str = ""
    openai_compatible_api_key: str = ""
    openai_compatible_model: str = ""
    openai_compatible_api_mode: str = "chat_completions"
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"

    chroma_dir: str = "./.data/chroma"
    knowledge_dir: str = "./knowledge"
    skills_dir: str = "./skills"
    prompts_dir: str = "./app/prompts/templates"

    rag_top_k: int = 4
    rag_score_threshold: float = 0.35     # 低于阈值视为“没找到”，转追问或人工

    max_tool_rounds: int = 3              # 取证最大轮数
    tool_timeout_s: int = 15
    tool_result_max_chars: int = 2000     # 单次工具结果回给模型的字符上限
    llm_timeout_s: int = 60

    diagnosis_timeout_s: int = 90
    tool_retries: int = 1
    session_idle_s: int = 1800
    task_retention_days: int = 90
    memory_db: str = "./.data/memory.sqlite3"
    checkpoint_db: str = "./.data/checkpoints.sqlite3"
    diagnosis_db: str = "./.data/diagnosis.sqlite3"
    tool_result_ttl_s: int = 300
    diagnosis_lease_s: int = 120
    memory_case_k: int = 3
    memory_min_score: float = 0.55
    memory_token_budget: int = 1500

    worker_count: int = 4
    stage_timeout_s: int = 90
    feishu_webhook: str = ""
    oncall_name: str = "当前值班同事"
    handoff_contact_name: str = "值班同事"
    handoff_qr_url: str = ""
    report_cron_hour: int = 9
    reindex_interval_hours: int = 6


settings = Settings()
