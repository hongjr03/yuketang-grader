"""Command-line interface for yuketang-grader system."""

import asyncio
import sys
from pathlib import Path
from typing import Optional

import click

from yuketang.api import YuketangClient
from yuketang.config import YuketangConfig, load_config, print_config_summary
from yuketang.models import GradesFileInfo, RubricInfo
from yuketang.services import GradingService, RubricService, SubmissionService
from yuketang.setup_wizard import build_config_from_curl, write_config_json
from yuketang.utils import error, header, info, success, warning


@click.group()
@click.version_option(version="1.0.0", prog_name="yuketang-grader")
def main():
    """yuketang-grader: Automated grading system for Yuketang subjective questions.

    This tool provides three main commands:
    - rubric: Generate or view grading rubrics
    - grade: Grade student submissions using AI
    - submit: Submit grades to Yuketang
    """
    pass


@main.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True),
    help="Path to configuration file (default: config.json)",
)
@click.option(
    "--tag",
    "-t",
    type=str,
    help="Tag for versioning (optional)",
)
@click.option(
    "--force",
    "-f",
    is_flag=True,
    help="Force regenerate rubric even if exists",
)
@click.option(
    "--language",
    "-l",
    type=str,
    default="中文",
    help="Language for rubric (default: 中文)",
)
def rubric(
    config: Optional[str],
    tag: Optional[str],
    force: bool,
    language: str,
):
    """Generate or view grading rubric for a subjective question.

    This command will:
    1. Fetch the question content from Yuketang
    2. Generate a rubric using AI (if not exists or --force)
    3. Save the rubric to data/rubrics/ directory
    4. Display the rubric content

    Example:
        yuketang-grader rubric --tag v1
        yuketang-grader rubric --force --language English
    """
    try:
        # Load configuration
        overrides = {}
        if tag:
            overrides["TAG"] = tag

        cfg = load_config(config_file=config, overrides=overrides)
        cfg.validate_for_operation("rubric")

        # Print configuration summary
        print_config_summary(cfg, "rubric")

        # Run rubric generation
        asyncio.run(_rubric_async(cfg, force, language))

    except Exception as e:
        error(f"Rubric generation failed: {e}")
        warning("Tip: run `yuketang-grader setup` to create/update `config.json`.")
        sys.exit(1)


async def _rubric_async(cfg: YuketangConfig, force: bool, language: str):
    """Async implementation of rubric command."""

    # Initialize services
    rubric_service = RubricService(cfg)
    yuketang_client = YuketangClient(
        base_url=cfg.yuketang_base_url,
        headers=cfg.get_yuketang_headers(),
    )

    # Fetch question details
    info("Fetching question details from Yuketang...")
    questions = await yuketang_client.get_problem_list(
        exercise_id=cfg.exercise_id,
        sku_id=cfg.sku_id,
        university_id=cfg.university_id,
    )

    if not questions:
        error("No questions found in this exercise")
        sys.exit(1)

    # Find the specific subjective question
    target_question = None
    for q in questions:
        if q.subjective_id == cfg.subjective_id:
            target_question = q
            break

    if not target_question:
        # If only one question, use it
        if len(questions) == 1:
            target_question = questions[0]
        else:
            error(f"Question with subjective_id={cfg.subjective_id} not found")
            info(f"Available questions: {len(questions)}")
            for i, q in enumerate(questions, 1):
                info(f"  {i}. ID={q.problem_id}, Score={q.score}")
            sys.exit(1)

    info(f"✓ Found question (max score: {target_question.score})")

    # Prepare rubric info
    rubric_info = RubricInfo(
        classroom_id=cfg.classroom_id,
        exercise_id=cfg.exercise_id,
        subjective_id=cfg.subjective_id,
        tag=cfg.tag,
    )

    # Rubric can be viewed without an API key only if an existing rubric file is used.
    if force or rubric_service.load_rubric(rubric_info) is None:
        if not cfg.dry_run and not cfg.openai_api_key:
            error("OPENAI_API_KEY is required to generate a rubric.")
            warning("Tip: run `yuketang-grader setup` to create/update `config.json`.")
            sys.exit(1)

    # Generate or load rubric
    rubric_content = await rubric_service.get_or_create_rubric(
        rubric_info=rubric_info,
        question_content=target_question.content,
        max_score=target_question.score,
        language=language,
        force_regenerate=force,
    )

    # Validate and display
    if not rubric_service.validate_rubric(rubric_content):
        warning("Generated rubric may be incomplete")

    rubric_service.display_rubric(rubric_content)

    success("\n✓ Rubric ready for use")
    success(f"  File: {rubric_service.get_rubric_path(rubric_info)}")


@main.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True),
    help="Path to configuration file (default: config.json)",
)
@click.option(
    "--tag",
    "-t",
    type=str,
    help="Tag for versioning (optional)",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Skip AI grading and submission (for testing)",
)
@click.option(
    "--regrade",
    is_flag=True,
    help="Re-run AI grading for all students even if a checkpoint exists (overwrite grades file entries by user_id)",
)
@click.option(
    "--concurrency",
    type=int,
    help="Number of concurrent grading tasks (1-32)",
)
@click.option(
    "--only-user-id",
    "only_user_ids",
    multiple=True,
    help="Only grade specific Yuketang user_id(s). Can be provided multiple times.",
)
def grade(
    config: Optional[str],
    tag: Optional[str],
    dry_run: bool,
    regrade: bool,
    concurrency: Optional[int],
    only_user_ids: tuple[str, ...],
):
    """Grade student submissions using AI.

    This command will:
    1. Load or generate a rubric
    2. Fetch all student submissions
    3. Grade each submission using AI
    4. Save grades to data/grades/ directory
    5. Support checkpoint resume for interrupted runs

    Example:
        yuketang-grader grade --tag v1
        yuketang-grader grade --dry-run --concurrency 10
    """
    try:
        # Load configuration
        overrides = {}
        # NOTE: `load_config()` merges overrides into the raw config dict that is then
        # passed into `YuketangConfig(**config_data)`. Since our settings fields use
        # env-style aliases (e.g., DRY_RUN/REGRADE/TAG/CONCURRENCY), we must override
        # using those aliases (not the attribute names), otherwise pydantic will ignore them.
        if tag:
            overrides["TAG"] = tag
        if dry_run:
            overrides["DRY_RUN"] = True
        if regrade:
            overrides["REGRADE"] = True
        if concurrency:
            overrides["CONCURRENCY"] = concurrency

        cfg = load_config(config_file=config, overrides=overrides)
        cfg.validate_for_operation("grade")

        # Print configuration summary
        print_config_summary(cfg, "grade")

        # Run grading
        asyncio.run(_grade_async(cfg, only_user_ids=list(only_user_ids)))

    except Exception as e:
        error(f"Grading failed: {e}")
        warning("Tip: run `yuketang-grader setup` to create/update `config.json`.")
        sys.exit(1)


async def _grade_async(cfg: YuketangConfig, only_user_ids: Optional[list[str]] = None):
    """Async implementation of grade command."""

    # Initialize services
    rubric_service = RubricService(cfg)
    grading_service = GradingService(cfg)
    yuketang_client = YuketangClient(
        base_url=cfg.yuketang_base_url,
        headers=cfg.get_yuketang_headers(),
    )

    # Fetch question details
    info("Fetching question details from Yuketang...")
    questions = await yuketang_client.get_problem_list(
        exercise_id=cfg.exercise_id,
        sku_id=cfg.sku_id,
        university_id=cfg.university_id,
    )

    if not questions:
        error("No questions found in this exercise")
        sys.exit(1)

    # Find target question
    target_question = None
    for q in questions:
        if q.subjective_id == cfg.subjective_id:
            target_question = q
            break

    if not target_question:
        if len(questions) == 1:
            target_question = questions[0]
        else:
            error(f"Question with subjective_id={cfg.subjective_id} not found")
            sys.exit(1)

    info(f"✓ Found question (max score: {target_question.score})")

    # Prepare rubric info
    rubric_info = RubricInfo(
        classroom_id=cfg.classroom_id,
        exercise_id=cfg.exercise_id,
        subjective_id=cfg.subjective_id,
        tag=cfg.tag,
    )

    # Load or generate rubric
    info("\nLoading rubric...")
    rubric_content = await rubric_service.get_or_create_rubric(
        rubric_info=rubric_info,
        question_content=target_question.content,
        max_score=target_question.score,
    )

    if not rubric_service.validate_rubric(rubric_content):
        error("Rubric validation failed")
        sys.exit(1)

    # Display rubric summary
    rubric_preview = (
        rubric_content[:200] + "..." if len(rubric_content) > 200 else rubric_content
    )
    info(f"Rubric preview: {rubric_preview}")

    # Grade all submissions
    header("Starting Batch Grading")

    # Optional: grade only selected students (by user_id)
    if only_user_ids:
        # Normalize to strings and build a set for fast lookup
        only_set = {str(x).strip() for x in only_user_ids if str(x).strip()}
        if not only_set:
            warning("No valid --only-user-id provided; proceeding with all students.")
        else:
            # Wrap the grading service's student fetcher to filter to the selected IDs.
            original_fetch_students = grading_service.fetch_students

            async def _filtered_fetch_students():
                students = await original_fetch_students()
                filtered = [s for s in students if str(s.user_id) in only_set]
                if not filtered:
                    warning(
                        f"--only-user-id specified but no matching students were found: {sorted(only_set)}"
                    )
                else:
                    info(
                        f"Filtering to {len(filtered)} student(s) via --only-user-id: {sorted(only_set)}"
                    )
                return filtered

            grading_service.fetch_students = _filtered_fetch_students  # type: ignore[method-assign]

    progress = await grading_service.grade_batch(
        question_content=target_question.content,
        rubric=rubric_content,
        max_score=target_question.score,
        tag=cfg.tag,
    )

    # Print summary
    header("Grading Complete")

    if progress.total == 0:
        warning("No students to grade")
    else:
        success(f"✓ Processed: {progress.processed}/{progress.total}")
        success(f"✓ Success: {progress.success}")
        if progress.skipped > 0:
            info(f"⊘ Skipped (already graded): {progress.skipped}")
        if progress.failed > 0:
            warning(f"✗ Failed: {progress.failed}")

    # Show grades file location
    grades_info = GradesFileInfo(
        classroom_id=cfg.classroom_id,
        exercise_id=cfg.exercise_id,
        subjective_id=cfg.subjective_id,
        tag=cfg.tag,
    )
    grades_path = grading_service.get_grades_path(grades_info)
    success(f"\nGrades saved to: {grades_path}")


@main.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True),
    help="Path to configuration file (default: config.json)",
)
@click.option(
    "--tag",
    "-t",
    type=str,
    help="Tag for versioning (optional)",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Skip actual submission (for testing)",
)
@click.option(
    "--concurrency",
    type=int,
    help="Number of concurrent submission tasks (1-8)",
)
@click.option(
    "--delay",
    type=int,
    help="Delay between submissions in milliseconds",
)
def submit(
    config: Optional[str],
    tag: Optional[str],
    dry_run: bool,
    concurrency: Optional[int],
    delay: Optional[int],
):
    """Submit grades to Yuketang.

    This command will:
    1. Load grades from data/grades/ directory
    2. Submit each grade to Yuketang
    3. Support rate limiting and retry on failure

    Example:
        yuketang-grader submit --tag v1
        yuketang-grader submit --dry-run
        yuketang-grader submit --concurrency 2 --delay 1000
    """
    try:
        # Load configuration
        overrides = {}
        if tag:
            overrides["TAG"] = tag
        if concurrency:
            overrides["SUBMIT_CONCURRENCY"] = concurrency
        if delay:
            overrides["SUBMIT_DELAY_MS"] = delay

        cfg = load_config(config_file=config, overrides=overrides)
        cfg.validate_for_operation("submit")

        # Print configuration summary
        print_config_summary(cfg, "submit")

        # Run submission
        asyncio.run(_submit_async(cfg, dry_run))

    except Exception as e:
        error(f"Submission failed: {e}")
        warning("Tip: run `yuketang-grader setup` to create/update `config.json`.")
        sys.exit(1)


async def _submit_async(cfg: YuketangConfig, dry_run: bool):
    """Async implementation of submit command."""

    # Initialize service
    submission_service = SubmissionService(cfg)

    # Prepare grades info
    grades_info = GradesFileInfo(
        classroom_id=cfg.classroom_id,
        exercise_id=cfg.exercise_id,
        subjective_id=cfg.subjective_id,
        tag=cfg.tag,
    )

    # Validate grades file
    grades_path = submission_service.get_grades_path(grades_info)
    info(f"Checking grades file: {grades_path}")

    if not submission_service.validate_grades_file(grades_info):
        error("Grades file validation failed")
        sys.exit(1)

    # Submit grades
    header("Starting Grade Submission")

    progress = await submission_service.submit_grades_from_file(
        grades_info=grades_info,
        dry_run=dry_run,
    )

    # Print summary
    header("Submission Complete")

    if progress.total == 0:
        warning("No grades to submit")
    else:
        success(f"✓ Processed: {progress.processed}/{progress.total}")
        success(f"✓ Success: {progress.success}")
        if progress.failed > 0:
            error(f"✗ Failed: {progress.failed}")
            warning("\nSome submissions failed. Check the logs above for details.")
            warning("You can re-run this command to retry failed submissions.")


@main.command()
@click.option(
    "--output",
    "-o",
    type=click.Path(dir_okay=False, path_type=Path),
    default=Path("config.json"),
    show_default=True,
    help="Where to write the generated config JSON",
)
@click.option(
    "--from-curl",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Parse IDs/cookie from a file containing a browser 'Copy as cURL' snippet",
)
@click.option(
    "--non-interactive",
    is_flag=True,
    help="Fail instead of prompting for missing fields",
)
def setup(output: Path, from_curl: Optional[Path], non_interactive: bool):
    """Create or update config.json with a guided wizard."""
    try:
        config_data: dict[str, object] = {}

        if from_curl:
            curl_text = from_curl.read_text(encoding="utf-8")
            config_data.update(build_config_from_curl(curl_text))

        def _need(key: str) -> bool:
            v = str(config_data.get(key, "")).strip()
            return not v

        def _ask(
            key: str,
            prompt: str,
            *,
            default: Optional[str] = None,
            hide: bool = False,
        ) -> None:
            if non_interactive:
                raise ValueError(f"Missing required field: {key}")
            value = click.prompt(
                prompt,
                default=default,
                hide_input=hide,
                show_default=default is not None,
            )
            config_data[key] = str(value).strip()

        if _need("CLASSROOM_ID"):
            _ask("CLASSROOM_ID", "CLASSROOM_ID (课堂ID)")
        if _need("EXERCISE_ID"):
            _ask("EXERCISE_ID", "EXERCISE_ID (作业/练习ID)")
        if _need("SKU_ID"):
            _ask("SKU_ID", "SKU_ID")
        if _need("SUBJECTIVE_ID"):
            _ask("SUBJECTIVE_ID", "SUBJECTIVE_ID (主观题ID)")
        if _need("COOKIE"):
            _ask("COOKIE", "COOKIE (从浏览器复制，建议包含 csrftoken=...)", hide=True)

        if _need("UNIVERSITY_ID") and not non_interactive:
            config_data["UNIVERSITY_ID"] = click.prompt(
                "UNIVERSITY_ID (学校ID)", default="3517", show_default=True
            )

        if _need("YUKETANG_BASE_URL") and not non_interactive:
            config_data["YUKETANG_BASE_URL"] = click.prompt(
                "YUKETANG_BASE_URL",
                default="https://oucbk.yuketang.cn",
                show_default=True,
            )

        if _need("OPENAI_API_URL") and not non_interactive:
            config_data["OPENAI_API_URL"] = click.prompt(
                "OPENAI_API_URL",
                default="https://api.openai.com/v1/chat/completions",
                show_default=True,
            )

        if _need("OPENAI_MODEL") and not non_interactive:
            config_data["OPENAI_MODEL"] = click.prompt(
                "OPENAI_MODEL", default="gpt-4o", show_default=True
            )

        if _need("OPENAI_API_KEY") and not non_interactive:
            config_data["OPENAI_API_KEY"] = click.prompt(
                "OPENAI_API_KEY (用于生成 rubric/批改)",
                hide_input=True,
            )

        out = write_config_json(output, config_data)
        success(f"✓ Wrote config: {out}")
        info(
            "Next: run `yuketang-grader doctor` to verify, or `yuketang-grader run` to start."
        )

    except Exception as e:
        error(f"Setup failed: {e}")
        warning(
            "Tip: save a browser 'Copy as cURL' snippet to a file and pass `--from-curl <file>`."
        )
        sys.exit(1)


@main.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True),
    help="Path to configuration file (default: config.json)",
)
@click.option(
    "--tag",
    "-t",
    type=str,
    help="Tag for versioning (optional)",
)
def doctor(config: Optional[str], tag: Optional[str]):
    """Validate configuration and check Yuketang connectivity."""
    try:
        overrides = {}
        if tag:
            overrides["TAG"] = tag

        cfg = load_config(config_file=config, overrides=overrides)
        cfg.validate_for_operation("submit")

        header("Doctor Check")
        print_config_summary(cfg, "submit")

        yuketang_client = YuketangClient(
            base_url=cfg.yuketang_base_url,
            headers=cfg.get_yuketang_headers(),
        )

        info("Fetching problem list from Yuketang...")
        questions = asyncio.run(
            yuketang_client.get_problem_list(
                exercise_id=cfg.exercise_id,
                sku_id=cfg.sku_id,
                university_id=cfg.university_id,
            )
        )

        if not questions:
            error("No questions found; check IDs and permissions.")
            sys.exit(1)

        info(f"✓ Found {len(questions)} question(s).")
        matches = [q for q in questions if q.subjective_id == cfg.subjective_id]
        if matches:
            info(f"✓ SUBJECTIVE_ID matched (max score: {matches[0].score})")
        elif len(questions) == 1:
            warning(
                f"SUBJECTIVE_ID not matched, but this exercise has only one question; you can set SUBJECTIVE_ID to {questions[0].subjective_id}"
            )
        else:
            warning("SUBJECTIVE_ID not matched. Available questions:")
            for i, q in enumerate(questions, 1):
                info(f"  {i}. subjective_id={q.subjective_id}, score={q.score}")

        success("✓ Doctor check passed (basic connectivity).")

    except Exception as e:
        error(f"Doctor check failed: {e}")
        warning("Tip: run `yuketang-grader setup` to create/update `config.json`.")
        sys.exit(1)


@main.command()
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=True),
    help="Path to configuration file (default: config.json)",
)
@click.option("--tag", "-t", type=str, help="Tag for versioning (optional)")
@click.option("--force-rubric", is_flag=True, help="Force regenerate rubric")
@click.option("--language", "-l", type=str, default="中文", show_default=True)
@click.option(
    "--dry-run", is_flag=True, help="Skip AI calls and submissions (test end-to-end)"
)
@click.option(
    "--concurrency", type=int, help="Number of concurrent grading tasks (1-32)"
)
@click.option(
    "--submit-concurrency", type=int, help="Number of concurrent submission tasks (1-8)"
)
@click.option("--delay", type=int, help="Delay between submissions in milliseconds")
@click.option("--yes", is_flag=True, help="Do not ask for confirmation")
def run(
    config: Optional[str],
    tag: Optional[str],
    force_rubric: bool,
    language: str,
    dry_run: bool,
    concurrency: Optional[int],
    submit_concurrency: Optional[int],
    delay: Optional[int],
    yes: bool,
):
    """Run the full workflow: rubric → grade → submit."""
    try:
        overrides = {}
        if tag:
            overrides["TAG"] = tag
        if dry_run:
            overrides["DRY_RUN"] = True
        if concurrency:
            overrides["CONCURRENCY"] = concurrency
        if submit_concurrency:
            overrides["SUBMIT_CONCURRENCY"] = submit_concurrency
        if delay is not None:
            overrides["SUBMIT_DELAY_MS"] = delay

        cfg = load_config(config_file=config, overrides=overrides)
        cfg.validate_for_operation("submit")
        if not dry_run:
            cfg.validate_for_operation("grade")

        header("Run: Full Workflow")
        print_config_summary(cfg, "grade" if not dry_run else "submit")

        if not yes:
            proceed = click.confirm(
                "Proceed with rubric → grade → submit?", default=False
            )
            if not proceed:
                warning("Canceled.")
                sys.exit(0)

        asyncio.run(_rubric_async(cfg, force_rubric, language))
        asyncio.run(_grade_async(cfg))
        asyncio.run(_submit_async(cfg, dry_run=dry_run))

        success("✓ All done.")

    except Exception as e:
        error(f"Run failed: {e}")
        warning("Tip: run `yuketang-grader doctor` to verify IDs/cookie connectivity.")
        sys.exit(1)


@main.command()
def help():
    """Show detailed help information."""

    help_text = """
yuketang-grader: Automated Grading System
========================================

This tool automates the grading of Yuketang subjective questions using AI.

WORKFLOW:
---------
1. rubric  - Generate or view grading rubric
2. grade   - Grade all student submissions
3. submit  - Submit grades to Yuketang
4. run     - Run rubric→grade→submit in one command
5. setup   - Create/update config.json interactively
6. doctor  - Validate config and connectivity

CONFIGURATION:
--------------
Create a config.json file or set environment variables:

Required:
  CLASSROOM_ID       - Yuketang classroom ID
  EXERCISE_ID        - Exercise/assignment ID
  SKU_ID             - SKU ID
  SUBJECTIVE_ID      - Subjective question ID
  COOKIE             - Browser cookie string
  OPENAI_API_KEY     - AI API key (for rubric/grading)

Optional:
  UNIVERSITY_ID      - University ID (default: 3517)
  YUKETANG_BASE_URL  - Yuketang base URL
  OPENAI_API_URL     - AI API endpoint
  OPENAI_MODEL       - AI model name
  CONCURRENCY        - Grading concurrency (default: 5)
  SUBMIT_CONCURRENCY - Submission concurrency (default: 1)
  SUBMIT_DELAY_MS    - Delay between submissions (default: 500)
  TAG                - Version tag for data files

EXAMPLES:
---------
1. Generate rubric:
   $ yuketang-grader rubric

2. Grade submissions:
   $ yuketang-grader grade --concurrency 10

3. Submit grades:
   $ yuketang-grader submit --delay 1000

4. Complete workflow:
   $ yuketang-grader rubric --tag v1
   $ yuketang-grader grade --tag v1
   $ yuketang-grader submit --tag v1

DATA FILES:
-----------
Rubrics: data/rubrics/rubric.c{classroom}.ex{exercise}.subj{subjective}[.tag].txt
Grades:  data/grades/grades.c{classroom}.ex{exercise}.subj{subjective}[.tag].json

For more information, visit: https://github.com/yourusername/yuketang-grader
"""

    print(help_text)


if __name__ == "__main__":
    main()
