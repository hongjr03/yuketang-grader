"""Grading service for AI-powered batch grading of student submissions."""

import asyncio
import json
from pathlib import Path
from typing import Dict, List, Optional

from yuketang.api import OpenAIClient, YuketangClient
from yuketang.config import YuketangConfig
from yuketang.models import (
    GradeRecord,
    GradesFileInfo,
    GradingProgress,
    Student,
    StudentSubmission,
)
from yuketang.parsers import extract_submission_with_images
from yuketang.utils import (
    append_grade_record,
    debug,
    error,
    info,
    load_grades_checkpoint,
    success,
    warning,
)


class GradingService:
    """Service for grading student submissions using AI."""

    def _get_errors_path(self, grades_info: GradesFileInfo) -> Path:
        """Get the file path for errors corresponding to a grades file."""
        grades_path = self.get_grades_path(grades_info)
        # Keep errors alongside grades, with a stable suffix.
        return grades_path.with_suffix(".errors.json")

    def _append_error_record(self, errors_path: Path, record: Dict) -> None:
        """Append an error record as a JSON line (one object per line)."""
        errors_path.parent.mkdir(parents=True, exist_ok=True)
        with open(errors_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def __init__(self, config: YuketangConfig):
        """Initialize grading service.

        Args:
            config: Configuration instance
        """
        self.config = config
        self.grades_dir = config.get_grades_dir()

        # Initialize API clients
        self.yuketang_client = YuketangClient(
            base_url=config.yuketang_base_url,
            headers=config.get_yuketang_headers(),
        )

        self.ai_client = OpenAIClient(
            api_url=config.openai_api_url,
            api_key=config.openai_api_key or "",
            model=config.openai_model,
            headers=config.get_openai_headers(),
        )

    def get_grades_path(self, grades_info: GradesFileInfo) -> Path:
        """Get the file path for grades.

        Args:
            grades_info: Grades file metadata

        Returns:
            Path to grades file
        """
        return self.grades_dir / grades_info.get_filename()

    async def fetch_students(self) -> List[Student]:
        """Fetch list of students who submitted the exercise.

        Notes:
            When regrade is enabled, we must fetch *all* submitted students from Yuketang
            (including those already graded online), otherwise the API may only return
            "ungraded" submissions and regrade would miss already-scored students.

        Returns:
            List of Student objects

        Raises:
            Exception: If fetch fails
        """
        info("Fetching student list from Yuketang...")

        # Yuketang's subjective statistic endpoint uses:
        #   - status=3: 未打分
        #   - status=4: 已打分
        #
        # Regrade should cover *all submitted* students, so we merge both lists.
        students = await self.yuketang_client.get_all_submitted_students(
            exercise_id=self.config.exercise_id,
            sku_id=self.config.sku_id,
            subjective_id=self.config.subjective_id,
        )

        info(f"✓ Found {len(students)} students")
        return students

    async def fetch_submission(self, student: Student) -> StudentSubmission:
        """Fetch a student's submission details.

        Args:
            student: Student object

        Returns:
            StudentSubmission object

        Raises:
            Exception: If fetch fails
        """
        return await self.yuketang_client.get_student_submission(
            exercise_id=self.config.exercise_id,
            subjective_id=self.config.subjective_id,
            user_id=student.user_id,
            sku_id=self.config.sku_id,
        )

    async def grade_submission(
        self,
        student: Student,
        submission: StudentSubmission,
        question_content: str,
        rubric: str,
        max_score: float,
    ) -> GradeRecord:
        """Grade a single student submission.

        Args:
            student: Student object
            submission: Student's submission
            question_content: Question text
            rubric: Grading rubric
            max_score: Maximum score

        Returns:
            GradeRecord with score and comment
        """
        # Check if submission is empty (but distinguish blob URL cases)
        if submission.is_empty:
            warning(f"Empty submission for {student.name}, assigning 0 score")
            return GradeRecord(
                user_id=student.user_id,
                name=student.name,
                score=0.0,
                comment="未提交作业",
                ts=GradeRecord.create_timestamp(),
            )

        # Check if submission only has blob URLs (cannot be processed)
        has_only_blob_urls = False
        if (
            submission.pics or submission.attachments
        ) and not submission.content.strip():
            # Check if all media are blob URLs
            all_blob = True
            for pic in submission.pics:
                if pic and not pic.startswith("blob:"):
                    all_blob = False
                    break
            if all_blob:
                for att in submission.attachments:
                    if att.url and not att.url.startswith("blob:"):
                        all_blob = False
                        break
            has_only_blob_urls = all_blob

        # If only blob URLs and no text, we can't grade but student did submit
        if has_only_blob_urls:
            attachment_names = ", ".join(
                [att.filename for att in submission.attachments if att.filename]
            )
            image_count = len(submission.pics)

            comment_parts = ["学生已提交作业但附件为浏览器内部URL无法访问。"]
            if attachment_names:
                comment_parts.append(f"附件: {attachment_names}")
            if image_count:
                comment_parts.append(f"图片: {image_count}张")
            comment_parts.append("请联系学生重新提交或提供可访问的文件链接。")

            return GradeRecord(
                user_id=student.user_id,
                name=student.name,
                score=0.0,
                comment=" ".join(comment_parts),
                ts=GradeRecord.create_timestamp(),
            )

        # Extract content from submission with images
        try:
            submission_data = await extract_submission_with_images(submission)
            content = submission_data.get("content", "")
            attachment_payloads = submission_data.get("attachments", [])
            image_urls = submission_data.get("image_urls", [])
            image_binaries = submission_data.get("images", [])
            extraction_warnings = submission_data.get("warnings", [])
        except Exception as e:
            error(f"Failed to extract content for {student.name}: {e}")
            content = submission.content or "[内容提取失败]"
            attachment_payloads = []
            image_urls = []
            image_binaries = []
            extraction_warnings = ["[内容提取失败，附件未能下载]"]

        if extraction_warnings:
            warning_text = "\n".join(extraction_warnings)
            content = f"{content}\n\n{warning_text}" if content else warning_text

        # Grade using AI (unless dry-run)
        if self.config.dry_run:
            debug(f"DRY RUN: Skipping AI grading for {student.name}")
            return GradeRecord(
                user_id=student.user_id,
                name=student.name,
                score=0.0,
                comment="[DRY RUN - 未实际批改]",
                ts=GradeRecord.create_timestamp(),
            )

        try:
            grading_response = await self.ai_client.grade_submission(
                question_content=question_content,
                rubric=rubric,
                submission_content=content,
                max_score=max_score,
                attachments=attachment_payloads,
                image_urls=image_urls,
                image_binaries=image_binaries,
            )

            if not grading_response.is_success:
                # Do NOT write failed attempts into grades JSON. Record them separately.
                error(f"Grading failed for {student.name}: {grading_response.error}")
                err_record = {
                    "user_id": student.user_id,
                    "name": student.name,
                    "ts": GradeRecord.create_timestamp(),
                    "error": grading_response.error,
                }
                try:
                    # Write as JSONL (one object per line) for easy incremental appends.
                    errors_path = self._get_errors_path(
                        GradesFileInfo(
                            classroom_id=self.config.classroom_id,
                            exercise_id=self.config.exercise_id,
                            subjective_id=self.config.subjective_id,
                            tag=self.config.tag,
                        )
                    )
                    self._append_error_record(errors_path, err_record)
                except Exception as e:
                    warning(f"Failed to write error record: {e}")

                return None

            return GradeRecord(
                user_id=student.user_id,
                name=student.name,
                score=grading_response.score,
                comment=grading_response.comment,
                ts=GradeRecord.create_timestamp(),
            )

        except Exception as e:
            # Do NOT write failed attempts into grades JSON. Record them separately.
            error(f"Unexpected error grading {student.name}: {e}")
            err_record = {
                "user_id": student.user_id,
                "name": student.name,
                "ts": GradeRecord.create_timestamp(),
                "error": f"批改异常: {str(e)[:200]}",
            }
            try:
                errors_path = self._get_errors_path(
                    GradesFileInfo(
                        classroom_id=self.config.classroom_id,
                        exercise_id=self.config.exercise_id,
                        subjective_id=self.config.subjective_id,
                        tag=self.config.tag,
                    )
                )
                self._append_error_record(errors_path, err_record)
            except Exception as write_err:
                warning(f"Failed to write error record: {write_err}")

            return None

    async def grade_single_student(
        self,
        student: Student,
        question_content: str,
        rubric: str,
        max_score: float,
        existing_grades: Dict[str, Dict],
        progress: GradingProgress,
    ) -> Optional[GradeRecord]:
        """Grade a single student with error handling and checkpoint support.

        Args:
            student: Student object
            question_content: Question text
            rubric: Grading rubric
            max_score: Maximum score
            existing_grades: Dictionary of already graded students
            progress: Progress tracker

        Returns:
            GradeRecord or None if skipped/failed
        """
        # Check if already graded (checkpoint resume)
        # If regrade=True, bypass checkpoint-based skipping and re-run AI grading.
        if (not self.config.regrade) and (student.user_id in existing_grades):
            progress.skipped += 1
            return None

        try:
            # Fetch submission
            submission = await self.fetch_submission(student)

            # Grade the submission
            grade_record = await self.grade_submission(
                student=student,
                submission=submission,
                question_content=question_content,
                rubric=rubric,
                max_score=max_score,
            )

            progress.success += 1
            success(
                f"✓ {student.name}: {grade_record.score}/{max_score} - {grade_record.comment[:50]}"
            )

            return grade_record

        except Exception as e:
            progress.failed += 1
            error(f"✗ Failed to grade {student.name}: {e}")
            return None

        finally:
            progress.processed += 1

    async def grade_all_submissions(
        self,
        students: List[Student],
        question_content: str,
        rubric: str,
        max_score: float,
        grades_info: GradesFileInfo,
    ) -> GradingProgress:
        """Grade all student submissions with concurrency control.

        Args:
            students: List of students
            question_content: Question text
            rubric: Grading rubric
            max_score: Maximum score
            grades_info: Grades file metadata

        Returns:
            GradingProgress with statistics
        """
        grades_path = self.get_grades_path(grades_info)
        grades_path.parent.mkdir(parents=True, exist_ok=True)

        # Load checkpoint
        existing_grades_list, existing_grades = load_grades_checkpoint(grades_path)

        # Initialize progress
        progress = GradingProgress(
            total=len(students),
            skipped=len(existing_grades),
        )

        info(
            f"\nGrading {len(students)} students (concurrency: {self.config.concurrency})"
        )
        if existing_grades:
            info(f"Resuming from checkpoint: {len(existing_grades)} already graded")

        # Create semaphore for concurrency control
        semaphore = asyncio.Semaphore(self.config.concurrency)

        async def grade_with_semaphore(student: Student) -> Optional[GradeRecord]:
            async with semaphore:
                return await self.grade_single_student(
                    student=student,
                    question_content=question_content,
                    rubric=rubric,
                    max_score=max_score,
                    existing_grades=existing_grades,
                    progress=progress,
                )

        # Grade all students concurrently
        tasks = [grade_with_semaphore(student) for student in students]
        grade_records = await asyncio.gather(*tasks)

        # Filter out None values and save to file
        new_grades = [g for g in grade_records if g is not None]
        if new_grades:
            grade_dicts = [g.to_dict() for g in new_grades]
            append_grade_record(grades_path, grade_dicts)
            success(f"✓ Saved {len(new_grades)} new grades to {grades_path}")

        # Print final statistics
        info(f"\n{progress}")
        info(f"Grades file: {grades_path}")

        return progress

    async def grade_batch(
        self,
        question_content: str,
        rubric: str,
        max_score: float,
        tag: Optional[str] = None,
    ) -> GradingProgress:
        """Complete grading workflow: fetch students and grade all submissions.

        Args:
            question_content: Question text
            rubric: Grading rubric
            max_score: Maximum score
            tag: Optional tag for versioning

        Returns:
            GradingProgress with statistics
        """
        # Fetch students
        students = await self.fetch_students()

        if not students:
            warning("No students found")
            return GradingProgress(total=0)

        # Prepare grades file info
        grades_info = GradesFileInfo(
            classroom_id=self.config.classroom_id,
            exercise_id=self.config.exercise_id,
            subjective_id=self.config.subjective_id,
            tag=tag or self.config.tag,
        )

        # Grade all submissions
        progress = await self.grade_all_submissions(
            students=students,
            question_content=question_content,
            rubric=rubric,
            max_score=max_score,
            grades_info=grades_info,
        )

        return progress

    def load_grades(self, grades_info: GradesFileInfo) -> List[GradeRecord]:
        """Load grades from file.

        Args:
            grades_info: Grades file metadata

        Returns:
            List of GradeRecord objects
        """
        grades_path = self.get_grades_path(grades_info)
        grades_list, _ = load_grades_checkpoint(grades_path)

        return [GradeRecord.from_dict(g) for g in grades_list]
