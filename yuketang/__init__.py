"""Yuketang-lazi: Automated grading system for Yuketang subjective questions.

This package provides tools for:
- Generating grading rubrics using AI
- Batch grading student submissions
- Submitting grades to Yuketang platform

Main modules:
- api: API clients for Yuketang and OpenAI
- config: Configuration management
- models: Data models and types
- parsers: Content extraction from various file formats
- services: High-level business logic
- utils: Utility functions
- cli: Command-line interface
"""

__version__ = "1.0.0"
__author__ = "Yuketang-lazi Contributors"

from yuketang.config import YuketangConfig, load_config

__all__ = [
    "YuketangConfig",
    "load_config",
    "__version__",
]
