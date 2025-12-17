"""Configuration management for yuketang-grader system.

Supports loading configuration from:
1. Environment variables
2. CONFIG_FILE JSON file (path from env or default to config.json)
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class YuketangConfig(BaseSettings):
    """Configuration for yuketang-grader system."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="allow",
    )

    # Yuketang required fields
    classroom_id: str = Field(..., alias="CLASSROOM_ID")
    exercise_id: str = Field(..., alias="EXERCISE_ID")
    sku_id: str = Field(..., alias="SKU_ID")
    subjective_id: str = Field(..., alias="SUBJECTIVE_ID")

    # Yuketang optional fields with defaults
    university_id: str = Field(
        default="3517", alias="UNIVERSITY_ID", validation_alias="UV_ID"
    )
    yuketang_base_url: str = Field(
        default="https://oucbk.yuketang.cn", alias="YUKETANG_BASE_URL"
    )

    # Authentication
    cookie: str = Field(..., alias="COOKIE")
    csrf_token: Optional[str] = Field(default=None, alias="CSRF_TOKEN")

    # OpenAI/AI configuration
    openai_api_key: Optional[str] = Field(default=None, alias="OPENAI_API_KEY")
    openai_api_url: str = Field(
        default="https://api.openai.com/v1/chat/completions",
        alias="OPENAI_API_URL",
    )
    openai_model: str = Field(default="gpt-4o", alias="OPENAI_MODEL")
    openai_http_referer: Optional[str] = Field(
        default=None, alias="OPENAI_HTTP_REFERER"
    )
    openai_x_title: Optional[str] = Field(default=None, alias="OPENAI_X_TITLE")

    # Concurrency and rate limiting
    concurrency: int = Field(default=5, alias="CONCURRENCY")
    submit_concurrency: int = Field(default=1, alias="SUBMIT_CONCURRENCY")
    submit_delay_ms: int = Field(default=500, alias="SUBMIT_DELAY_MS")

    # Operation mode
    dry_run: bool = Field(default=False, alias="DRY_RUN")

    # Regrade behavior
    regrade: bool = Field(
        default=False,
        alias="REGRADE",
        description="If true, re-run AI grading for all students even if a grades checkpoint exists.",
    )

    # Data directories
    data_dir: str = Field(default="data", alias="DATA_DIR")
    rubrics_dir: Optional[str] = Field(default=None, alias="RUBRICS_DIR")
    grades_dir: Optional[str] = Field(default=None, alias="GRADES_DIR")

    # Optional tag for versioning
    tag: Optional[str] = Field(default=None, alias="TAG")

    @field_validator("concurrency")
    @classmethod
    def validate_concurrency(cls, v: int) -> int:
        """Validate concurrency is within acceptable range."""
        if not 1 <= v <= 32:
            raise ValueError("CONCURRENCY must be between 1 and 32")
        return v

    @field_validator("submit_concurrency")
    @classmethod
    def validate_submit_concurrency(cls, v: int) -> int:
        """Validate submit concurrency is within acceptable range."""
        if not 1 <= v <= 8:
            raise ValueError("SUBMIT_CONCURRENCY must be between 1 and 8")
        return v

    @field_validator("submit_delay_ms")
    @classmethod
    def validate_submit_delay(cls, v: int) -> int:
        """Validate submit delay is non-negative."""
        if v < 0:
            raise ValueError("SUBMIT_DELAY_MS must be non-negative")
        return v

    @field_validator("csrf_token", mode="after")
    @classmethod
    def extract_csrf_from_cookie(cls, v: Optional[str], info) -> Optional[str]:
        """Extract CSRF token from cookie if not explicitly provided."""
        if v:
            return v

        # Try to extract from cookie
        cookie = info.data.get("cookie", "")
        if not cookie:
            return None

        # Look for csrftoken in cookie string
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("csrftoken="):
                return part.split("=", 1)[1]

        return None

    def get_rubrics_dir(self) -> Path:
        """Get absolute path for rubrics directory."""
        if self.rubrics_dir:
            return Path(self.rubrics_dir).resolve()
        return Path(self.data_dir).resolve() / "rubrics"

    def get_grades_dir(self) -> Path:
        """Get absolute path for grades directory."""
        if self.grades_dir:
            return Path(self.grades_dir).resolve()
        return Path(self.data_dir).resolve() / "grades"

    def get_yuketang_headers(self) -> Dict[str, str]:
        """Get standard headers for Yuketang API requests."""
        headers = {
            "Cookie": self.cookie,
            "classroom-id": self.classroom_id,
            "university-id": self.university_id,
            "Content-Type": "application/json",
            "xtbz": "cloud",
        }

        if self.csrf_token:
            headers["x-csrftoken"] = self.csrf_token

        return headers

    def get_openai_headers(self) -> Dict[str, str]:
        """Get headers for OpenAI-compatible API requests."""
        headers = {
            "Content-Type": "application/json",
        }

        if self.openai_api_key:
            headers["Authorization"] = f"Bearer {self.openai_api_key}"

        if self.openai_http_referer:
            headers["HTTP-Referer"] = self.openai_http_referer

        if self.openai_x_title:
            headers["X-Title"] = self.openai_x_title

        return headers

    def validate_for_operation(self, operation: str) -> None:
        """Validate configuration for specific operation.

        Args:
            operation: One of 'rubric', 'grade', 'submit'

        Raises:
            ValueError: If required configuration is missing
        """
        # All operations need basic Yuketang config
        required_fields = [
            "classroom_id",
            "exercise_id",
            "sku_id",
            "subjective_id",
            "cookie",
        ]

        missing = [f for f in required_fields if not getattr(self, f, None)]
        if missing:
            raise ValueError(
                f"Missing required configuration for {operation}: {', '.join(missing)}"
            )

        # Grade operation needs AI config (unless dry-run)
        if operation == "grade" and not self.dry_run:
            if not self.openai_api_key:
                raise ValueError(
                    "OPENAI_API_KEY is required for grade operation (or use --dry-run)"
                )


def load_config(
    config_file: Optional[str] = None, overrides: Optional[Dict[str, Any]] = None
) -> YuketangConfig:
    """Load configuration from environment and JSON file.

    Args:
        config_file: Path to JSON config file (default: $CONFIG_FILE or config.json)
        overrides: Additional configuration overrides from CLI

    Returns:
        YuketangConfig instance

    Raises:
        FileNotFoundError: If config file is specified but not found
        ValueError: If required configuration is missing
    """
    # Determine config file path
    if config_file is None:
        config_file = os.environ.get("CONFIG_FILE", "config.json")

    config_data = {}

    # Load from JSON file if it exists
    config_path = Path(config_file)
    if config_path.exists():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config_data = json.load(f)
                print(f"✓ Loaded configuration from {config_file}")
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in config file {config_file}: {e}")
    elif config_file != "config.json":
        # Only error if non-default config file is explicitly specified but missing
        raise FileNotFoundError(f"Config file not found: {config_file}")

    # Apply overrides from CLI
    if overrides:
        config_data.update(overrides)

    # Create config instance (will also read from environment)
    try:
        config = YuketangConfig(**config_data)
        return config
    except Exception as e:
        raise ValueError(f"Configuration error: {e}")


def print_config_summary(config: YuketangConfig, operation: str) -> None:
    """Print configuration summary for user verification.

    Args:
        config: Configuration instance
        operation: Operation name (rubric/grade/submit)
    """
    print("\n" + "=" * 60)
    print(f"Configuration Summary - {operation.upper()}")
    print("=" * 60)
    print(f"Classroom ID:    {config.classroom_id}")
    print(f"Exercise ID:     {config.exercise_id}")
    print(f"SKU ID:          {config.sku_id}")
    print(f"Subjective ID:   {config.subjective_id}")
    print(f"University ID:   {config.university_id}")

    if config.tag:
        print(f"Tag:             {config.tag}")

    if operation == "grade":
        print(f"Regrade:         {config.regrade}")

    print(f"\nYuketang Base:   {config.yuketang_base_url}")
    print(
        f"Cookie:          {'***' + config.cookie[-20:] if config.cookie else 'NOT SET'}"
    )
    print(
        f"CSRF Token:      {'***' + config.csrf_token[-10:] if config.csrf_token else 'NOT SET'}"
    )

    if operation in ["grade", "rubric"]:
        print(f"\nAI Model:        {config.openai_model}")
        print(f"API URL:         {config.openai_api_url}")
        print(
            f"API Key:         {'***' + config.openai_api_key[-10:] if config.openai_api_key else 'NOT SET'}"
        )

    if operation == "grade":
        print(f"\nConcurrency:     {config.concurrency}")
        print(f"Dry Run:         {config.dry_run}")

    if operation == "submit":
        print(f"\nSubmit Concur:   {config.submit_concurrency}")
        print(f"Submit Delay:    {config.submit_delay_ms}ms")

    print(f"\nRubrics Dir:     {config.get_rubrics_dir()}")
    print(f"Grades Dir:      {config.get_grades_dir()}")
    print("=" * 60 + "\n")
