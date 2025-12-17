"""Parsers for handling various file formats and content extraction."""

from yuketang.parsers.attachment import (
    AttachmentParser,
    clean_html_tags,
    extract_submission_content,
    extract_submission_with_images,
)

__all__ = [
    "AttachmentParser",
    "clean_html_tags",
    "extract_submission_content",
    "extract_submission_with_images",
]
