"""Submission service for uploading grades to Yuketang."""

import asyncio
from pathlib import Path
from typing import List, Optional

from yuketang.api import YuketangClient
from yuketang.config import YuketangConfig
from yuketang.models import GradeRecord, GradesFileInfo, GradingProgress, SubmitResult
from yuketang.utils import (
    error,
    info,
    load_grades_checkpoint,
    success,
    warning,
)


class SubmissionService:
    """Service for submitting grades to Yuketang."""

    def __init__(self, config: YuketangConfig):
        """Initialize submission service.

        Args:
            config: Configuration instance
        """
        self.config = config
        self.grades_dir = config.get_grades_dir()

        # Initialize Yuketang client
        self.yuketang_client = YuketangClient(
            base_url=config.yuketang_base_url,
            headers=config.get_yuketang_headers(),
        )

    def get_grades_path(self, grades_info: GradesFileInfo) -> Path:
        """Get the file path for grades.

        Args:
            grades_info: Grades file metadata

        Returns:
            Path to grades file
        """
        return self.grades_dir / grades_info.get_filename()

    def load_grades(self, grades_info: GradesFileInfo) -> List[GradeRecord]:
        """Load grades from file.

        Args:
            grades_info: Grades file metadata

        Returns:
            List of GradeRecord objects

        Raises:
            FileNotFoundError: If grades file doesn't exist
        """
        grades_path = self.get_grades_path(grades_info)

        if not grades_path.exists():
            raise FileNotFoundError(f"Grades file not found: {grades_path}")

        grades_list, _ = load_grades_checkpoint(grades_path)

        if not grades_list:
            warning(f"Grades file is empty: {grades_path}")
            return []

        return [GradeRecord.from_dict(g) for g in grades_list]

    async def submit_single_grade(
        self,
        grade_record: GradeRecord,
        delay_ms: int = 0,
    ) -> SubmitResult:
        """Submit a single grade to Yuketang.

        Args:
            grade_record: Grade record to submit
            delay_ms: Delay in milliseconds before submission

        Returns:
            SubmitResult object
        """
        # Apply delay if specified
        if delay_ms > 0:
            await asyncio.sleep(delay_ms / 1000.0)

        try:
            result = await self.yuketang_client.submit_grade(
                exercise_id=self.config.exercise_id,
                subjective_id=self.config.subjective_id,
                user_id=grade_record.user_id,
                classroom_id=self.config.classroom_id,
                score=grade_record.score,
                comment=grade_record.comment,
            )

            # Update result with student name
            result.name = grade_record.name

            if result.success:
                success(f"✓ {result.name} ({result.user_id}): {grade_record.score}")
            else:
                error(f"✗ {result.name} ({result.user_id}): {result.error}")

            return result

        except Exception as e:
            error(f"✗ Exception submitting {grade_record.name}: {e}")
            return SubmitResult(
                user_id=grade_record.user_id,
                name=grade_record.name,
                success=False,
                error=str(e),
            )

    async def submit_all_grades(
        self,
        grade_records: List[GradeRecord],
    ) -> GradingProgress:
        """Submit all grades with concurrency control and rate limiting.

        Args:
            grade_records: List of grade records to submit

        Returns:
            GradingProgress with statistics
        """
        progress = GradingProgress(total=len(grade_records))

        info(
            f"\nSubmitting {len(grade_records)} grades "
            f"(concurrency: {self.config.submit_concurrency}, "
            f"delay: {self.config.submit_delay_ms}ms)"
        )

        # Create semaphore for concurrency control
        semaphore = asyncio.Semaphore(self.config.submit_concurrency)

        async def submit_with_semaphore(
            grade_record: GradeRecord,
        ) -> SubmitResult:
            async with semaphore:
                result = await self.submit_single_grade(
                    grade_record=grade_record,
                    delay_ms=self.config.submit_delay_ms,
                )
                progress.processed += 1

                if result.success:
                    progress.success += 1
                else:
                    progress.failed += 1

                return result

        # Submit all grades concurrently (with semaphore limiting)
        tasks = [submit_with_semaphore(grade) for grade in grade_records]
        results = await asyncio.gather(*tasks)

        # Print summary
        info(f"\n{progress}")

        # Print failed submissions if any
        failed_results = [r for r in results if not r.success]
        if failed_results:
            warning(f"\n{len(failed_results)} submissions failed:")
            for result in failed_results:
                error(f"  - {result}")

        return progress

    async def submit_grades_from_file(
        self,
        grades_info: GradesFileInfo,
        dry_run: bool = False,
    ) -> GradingProgress:
        """Load grades from file and submit to Yuketang.

        Args:
            grades_info: Grades file metadata
            dry_run: If True, skip actual submission

        Returns:
            GradingProgress with statistics

        Raises:
            FileNotFoundError: If grades file doesn't exist
        """
        # Load grades
        grades_path = self.get_grades_path(grades_info)
        info(f"Loading grades from: {grades_path}")

        grade_records = self.load_grades(grades_info)

        if not grade_records:
            warning("No grades to submit")
            return GradingProgress(total=0)

        info(f"✓ Loaded {len(grade_records)} grades")

        # Dry run mode
        if dry_run:
            info("\n[DRY RUN] Skipping actual submission")
            info(f"Would submit {len(grade_records)} grades to Yuketang")
            return GradingProgress(
                total=len(grade_records),
                processed=len(grade_records),
                skipped=len(grade_records),
            )

        # Submit all grades
        progress = await self.submit_all_grades(grade_records)

        return progress

    async def retry_failed_submissions(
        self,
        failed_results: List[SubmitResult],
        grade_records: List[GradeRecord],
        max_retries: int = 3,
    ) -> GradingProgress:
        """Retry failed submissions.

        Args:
            failed_results: List of failed submission results
            grade_records: Original grade records
            max_retries: Maximum number of retry attempts

        Returns:
            GradingProgress with retry statistics
        """
        # Build mapping of user_id to grade_record
        grade_map = {g.user_id: g for g in grade_records}

        # Get grades to retry
        retry_grades = []
        for result in failed_results:
            if result.user_id in grade_map:
                retry_grades.append(grade_map[result.user_id])

        if not retry_grades:
            info("No grades to retry")
            return GradingProgress(total=0)

        info(f"\nRetrying {len(retry_grades)} failed submissions...")

        progress = GradingProgress(total=0)

        for attempt in range(max_retries):
            if not retry_grades:
                break

            info(f"\nRetry attempt {attempt + 1}/{max_retries}")

            # Submit retry batch
            retry_progress = await self.submit_all_grades(retry_grades)
            progress.total += retry_progress.total
            progress.processed += retry_progress.processed
            progress.success += retry_progress.success
            progress.failed += retry_progress.failed

            # If all succeeded, we're done
            if retry_progress.failed == 0:
                break

            # Otherwise, filter to only failed ones for next retry
            # (This would require tracking which ones failed, simplified here)
            if attempt < max_retries - 1:
                warning(
                    f"{retry_progress.failed} still failed, waiting before retry..."
                )
                await asyncio.sleep(5)

        return progress

    def validate_grades_file(self, grades_info: GradesFileInfo) -> bool:
        """Validate that grades file exists and has valid content.

        Args:
            grades_info: Grades file metadata

        Returns:
            True if valid, False otherwise
        """
        grades_path = self.get_grades_path(grades_info)

        if not grades_path.exists():
            error(f"Grades file not found: {grades_path}")
            return False

        try:
            grade_records = self.load_grades(grades_info)

            if not grade_records:
                error("Grades file is empty")
                return False

            # Validate each record
            for record in grade_records:
                if not record.user_id:
                    error(f"Invalid grade record: missing user_id")
                    return False
                if record.score < 0:
                    warning(
                        f"Grade record for {record.name} has negative score: {record.score}"
                    )

            info(f"✓ Grades file is valid: {len(grade_records)} records")
            return True

        except Exception as e:
            error(f"Failed to validate grades file: {e}")
            return False
