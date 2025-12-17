"""File utilities for atomic operations and safe I/O."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List


def atomic_write_json(path: Path, data: Any, indent: int = 2) -> None:
    """Atomically write JSON data to a file.

    Writes to a temporary file first, then renames it to the target path.
    This ensures the file is never in a partially written state.

    Args:
        path: Target file path
        data: Data to serialize as JSON
        indent: JSON indentation level

    Raises:
        IOError: If write operation fails
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # Write to temporary file in the same directory
    fd, temp_path = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())

        # Atomic rename
        os.replace(temp_path, path)
    except Exception:
        # Clean up temp file on error
        try:
            os.unlink(temp_path)
        except Exception:
            pass
        raise


def read_json(path: Path, default: Any = None) -> Any:
    """Safely read JSON from a file.

    Args:
        path: File path to read
        default: Default value if file doesn't exist

    Returns:
        Parsed JSON data or default value

    Raises:
        json.JSONDecodeError: If file contains invalid JSON
    """
    path = Path(path)
    if not path.exists():
        return default

    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write text content to a file.

    Args:
        path: Target file path
        content: Text content to write

    Raises:
        IOError: If write operation fails
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # Write to temporary file in the same directory
    fd, temp_path = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

        # Atomic rename
        os.replace(temp_path, path)
    except Exception:
        # Clean up temp file on error
        try:
            os.unlink(temp_path)
        except Exception:
            pass
        raise


def read_text(path: Path, default: str = "") -> str:
    """Safely read text from a file.

    Args:
        path: File path to read
        default: Default value if file doesn't exist

    Returns:
        File content or default value
    """
    path = Path(path)
    if not path.exists():
        return default

    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def ensure_directory(path: Path) -> Path:
    """Ensure a directory exists, creating it if necessary.

    Args:
        path: Directory path

    Returns:
        Resolved absolute path
    """
    path = Path(path).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_grades_checkpoint(
    grades_file: Path,
) -> tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Load existing grades file for checkpoint resume.

    Args:
        grades_file: Path to grades JSON file

    Returns:
        Tuple of (grades_list, grades_dict) where grades_dict maps user_id to grade
    """
    grades_list = read_json(grades_file, default=[])
    grades_dict = {str(grade["user_id"]): grade for grade in grades_list}
    return grades_list, grades_dict


def append_grade_record(grades_file: Path, grade_records: List[Dict[str, Any]]) -> None:
    """Append or update grade records in the grades file.

    This function loads existing grades, merges new records (by user_id),
    and atomically writes the result.

    Args:
        grades_file: Path to grades JSON file
        grade_records: New grade records to add/update
    """
    existing_grades, grades_dict = load_grades_checkpoint(grades_file)

    # Update with new records
    for record in grade_records:
        user_id = str(record["user_id"])
        grades_dict[user_id] = record

    # Convert back to list and sort by user_id for consistency
    updated_grades = sorted(grades_dict.values(), key=lambda x: str(x["user_id"]))

    # Atomically write
    atomic_write_json(grades_file, updated_grades)


def get_file_size_mb(path: Path) -> float:
    """Get file size in megabytes.

    Args:
        path: File path

    Returns:
        File size in MB, or 0 if file doesn't exist
    """
    path = Path(path)
    if not path.exists():
        return 0.0
    return path.stat().st_size / (1024 * 1024)


def sanitize_filename(filename: str, max_length: int = 255) -> str:
    """Sanitize a string to be safe for use as a filename.

    Args:
        filename: Original filename
        max_length: Maximum filename length

    Returns:
        Sanitized filename
    """
    # Replace problematic characters
    invalid_chars = '<>:"/\\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, "_")

    # Truncate if too long
    if len(filename) > max_length:
        name, ext = os.path.splitext(filename)
        max_name_len = max_length - len(ext)
        filename = name[:max_name_len] + ext

    return filename
