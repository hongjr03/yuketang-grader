"""Data models for yuketang-grader system."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class SubmissionStatus(Enum):
    """Student submission status."""

    NOT_SUBMITTED = 0
    SUBMITTED = 1
    GRADED = 2
    ALL = 3  # For API queries


@dataclass
class Student:
    """Student information."""

    user_id: str
    name: str
    score: float = -1.0  # -1 indicates not graded
    submit_time: Optional[str] = None
    uid: Optional[str] = None

    @property
    def is_graded(self) -> bool:
        """Check if student has been graded."""
        return self.score >= 0


@dataclass
class Attachment:
    """File attachment information."""

    url: str
    filename: str
    file_type: str  # pdf, docx, txt, image, etc.
    size: Optional[int] = None


@dataclass
class DownloadedAttachment:
    """Binary payload for an attachment ready for AI consumption.

    url is optional and should be set when the original attachment is a public direct link.
    This allows passing the URL to multimodal APIs (e.g., OpenRouter file inputs) without
    embedding large base64 blobs.
    """

    filename: str
    mime_type: str
    data: bytes
    url: Optional[str] = None


@dataclass
class DownloadedImage:
    """Binary payload for an inline image."""

    filename: str
    mime_type: str
    data: bytes


@dataclass
class StudentSubmission:
    """Complete student submission data."""

    user_id: str
    name: str
    content: str = ""  # Rich text or plain text answer
    pics: List[str] = field(default_factory=list)  # Image URLs
    attachments: List[Attachment] = field(default_factory=list)
    submit_time: Optional[str] = None

    @property
    def is_empty(self) -> bool:
        """Check if submission is empty."""
        return not self.content.strip() and not self.pics and not self.attachments

    @property
    def has_content(self) -> bool:
        """Check if submission has any content."""
        return bool(self.content.strip())

    @property
    def has_media(self) -> bool:
        """Check if submission has images or attachments."""
        return bool(self.pics or self.attachments)


@dataclass
class Question:
    """Question/problem information."""

    problem_id: str
    content: str  # Question body/stem
    score: float  # Max score
    subjective_id: Optional[str] = None
    problem_type: Optional[str] = None


@dataclass
class GradeRecord:
    """Grade record for a single student."""

    user_id: str
    name: str
    score: float
    comment: str
    ts: str  # ISO timestamp with : and . replaced for filename compatibility

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "user_id": self.user_id,
            "name": self.name,
            "score": self.score,
            "comment": self.comment,
            "ts": self.ts,
        }

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "GradeRecord":
        """Create from dictionary."""
        return GradeRecord(
            user_id=str(data["user_id"]),
            name=data["name"],
            score=float(data["score"]),
            comment=data["comment"],
            ts=data["ts"],
        )

    @staticmethod
    def create_timestamp() -> str:
        """Create filename-safe ISO timestamp."""
        now = datetime.utcnow()
        # Format: 2025-01-01T12-00-00-000Z
        return now.strftime("%Y-%m-%dT%H-%M-%S-") + f"{now.microsecond // 1000:03d}Z"


@dataclass
class AIGradingResponse:
    """Response from AI grading."""

    score: float
    comment: str
    raw_response: Optional[str] = None
    error: Optional[str] = None

    @property
    def is_success(self) -> bool:
        """Check if grading was successful."""
        return self.error is None


@dataclass
class SubmitResult:
    """Result of submitting a grade to Yuketang."""

    user_id: str
    name: str
    success: bool
    error: Optional[str] = None
    status_code: Optional[int] = None

    def __str__(self) -> str:
        """String representation."""
        if self.success:
            return f"✓ {self.name} ({self.user_id})"
        else:
            return f"✗ {self.name} ({self.user_id}): {self.error}"


@dataclass
class GradingProgress:
    """Progress tracking for grading operations."""

    total: int = 0
    processed: int = 0
    skipped: int = 0
    failed: int = 0
    success: int = 0

    @property
    def percentage(self) -> float:
        """Calculate completion percentage."""
        if self.total == 0:
            return 0.0
        return (self.processed / self.total) * 100

    def __str__(self) -> str:
        """Format progress string."""
        return (
            f"Progress: {self.processed}/{self.total} "
            f"({self.percentage:.1f}%) | "
            f"✓ {self.success} | "
            f"⊘ {self.skipped} | "
            f"✗ {self.failed}"
        )


@dataclass
class RubricInfo:
    """Rubric metadata."""

    classroom_id: str
    exercise_id: str
    subjective_id: str
    tag: Optional[str] = None
    content: str = ""
    created_at: Optional[str] = None

    def get_filename(self) -> str:
        """Get rubric filename."""
        base = (
            f"rubric.c{self.classroom_id}.ex{self.exercise_id}.subj{self.subjective_id}"
        )
        if self.tag:
            base += f".{self.tag}"
        return base + ".txt"


@dataclass
class GradesFileInfo:
    """Grades file metadata."""

    classroom_id: str
    exercise_id: str
    subjective_id: str
    tag: Optional[str] = None

    def get_filename(self) -> str:
        """Get grades filename."""
        base = (
            f"grades.c{self.classroom_id}.ex{self.exercise_id}.subj{self.subjective_id}"
        )
        if self.tag:
            base += f".{self.tag}"
        return base + ".json"
