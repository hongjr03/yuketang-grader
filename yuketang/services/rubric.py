"""Rubric service for generating and managing grading rubrics."""

from pathlib import Path
from typing import Optional

from yuketang.api import OpenAIClient
from yuketang.config import YuketangConfig
from yuketang.models import RubricInfo
from yuketang.utils import atomic_write_text, info, read_text, success, warning


class RubricService:
    """Service for managing grading rubrics."""

    def __init__(self, config: YuketangConfig):
        """Initialize rubric service.

        Args:
            config: Configuration instance
        """
        self.config = config
        self.rubrics_dir = config.get_rubrics_dir()

        # Initialize AI client
        self.ai_client = OpenAIClient(
            api_url=config.openai_api_url,
            api_key=config.openai_api_key or "",
            model=config.openai_model,
            headers=config.get_openai_headers(),
        )

    def get_rubric_path(self, rubric_info: RubricInfo) -> Path:
        """Get the file path for a rubric.

        Args:
            rubric_info: Rubric metadata

        Returns:
            Path to rubric file
        """
        return self.rubrics_dir / rubric_info.get_filename()

    def load_rubric(self, rubric_info: RubricInfo) -> Optional[str]:
        """Load existing rubric from file.

        Args:
            rubric_info: Rubric metadata

        Returns:
            Rubric content or None if not found
        """
        rubric_path = self.get_rubric_path(rubric_info)
        if rubric_path.exists():
            content = read_text(rubric_path)
            if content.strip():
                return content
        return None

    def save_rubric(self, rubric_info: RubricInfo, content: str) -> None:
        """Save rubric to file.

        Args:
            rubric_info: Rubric metadata
            content: Rubric content
        """
        rubric_path = self.get_rubric_path(rubric_info)
        rubric_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(rubric_path, content)

    async def generate_rubric(
        self,
        question_content: str,
        max_score: float,
        language: str = "中文",
    ) -> str:
        """Generate a new rubric using AI.

        Args:
            question_content: Question text
            max_score: Maximum score
            language: Language for rubric

        Returns:
            Generated rubric content

        Raises:
            Exception: If generation fails
        """
        info(f"Generating rubric with AI (model: {self.config.openai_model})...")

        rubric = await self.ai_client.generate_rubric(
            question_content=question_content,
            max_score=max_score,
            language=language,
        )

        return rubric

    async def get_or_create_rubric(
        self,
        rubric_info: RubricInfo,
        question_content: str,
        max_score: float,
        language: str = "中文",
        force_regenerate: bool = False,
    ) -> str:
        """Get existing rubric or generate a new one.

        Args:
            rubric_info: Rubric metadata
            question_content: Question text
            max_score: Maximum score
            language: Language for rubric
            force_regenerate: Force regeneration even if rubric exists

        Returns:
            Rubric content
        """
        rubric_path = self.get_rubric_path(rubric_info)

        # Check if rubric already exists
        if not force_regenerate:
            existing_rubric = self.load_rubric(rubric_info)
            if existing_rubric:
                info(f"✓ Using existing rubric: {rubric_path}")
                return existing_rubric

        # Generate new rubric
        info(
            f"Generating new rubric for subjective question {rubric_info.subjective_id}..."
        )

        if self.config.dry_run:
            rubric = (
                "[DRY RUN] Placeholder rubric (no AI call was made).\n"
                f"- Maximum score: {max_score}\n"
                "- Suggested scoring: full credit for complete/correct answers; partial credit for partial reasoning; 0 for empty.\n"
                "- Feedback: keep comments short and actionable.\n"
            )
            self.save_rubric(rubric_info, rubric)
            success(f"✓ Rubric saved to: {rubric_path}")
            return rubric

        rubric = await self.generate_rubric(
            question_content=question_content,
            max_score=max_score,
            language=language,
        )

        # Save to file
        self.save_rubric(rubric_info, rubric)
        success(f"✓ Rubric saved to: {rubric_path}")

        return rubric

    def display_rubric(self, rubric_content: str, max_width: int = 80) -> None:
        """Display rubric content in a formatted way.

        Args:
            rubric_content: Rubric text
            max_width: Maximum line width for display
        """
        info("\n" + "=" * max_width)
        info("RUBRIC CONTENT")
        info("=" * max_width)
        print(rubric_content)
        info("=" * max_width + "\n")

    def validate_rubric(self, rubric_content: str) -> bool:
        """Validate rubric content.

        Args:
            rubric_content: Rubric text

        Returns:
            True if valid, False otherwise
        """
        if not rubric_content or not rubric_content.strip():
            warning("Rubric is empty")
            return False

        # Check minimum length (rubrics should be reasonably detailed)
        if len(rubric_content.strip()) < 50:
            warning("Rubric is too short (less than 50 characters)")
            return False

        return True
