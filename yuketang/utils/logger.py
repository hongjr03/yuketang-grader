"""Logging utilities for yuketang-grader system."""

import sys
from datetime import datetime
from enum import Enum
from typing import Optional


class LogLevel(Enum):
    """Log level enumeration."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    ERROR = "ERROR"


class Colors:
    """ANSI color codes for terminal output."""

    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"

    # Regular colors
    BLACK = "\033[30m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"

    # Bright colors
    BRIGHT_BLACK = "\033[90m"
    BRIGHT_RED = "\033[91m"
    BRIGHT_GREEN = "\033[92m"
    BRIGHT_YELLOW = "\033[93m"
    BRIGHT_BLUE = "\033[94m"
    BRIGHT_MAGENTA = "\033[95m"
    BRIGHT_CYAN = "\033[96m"
    BRIGHT_WHITE = "\033[97m"


class Logger:
    """Simple logger with colored output."""

    def __init__(self, enable_colors: bool = True, enable_timestamp: bool = True):
        """Initialize logger.

        Args:
            enable_colors: Enable colored output (auto-detected if terminal)
            enable_timestamp: Include timestamp in log messages
        """
        self.enable_colors = enable_colors and sys.stdout.isatty()
        self.enable_timestamp = enable_timestamp

    def _format_message(self, level: LogLevel, message: str, color: str = "") -> str:
        """Format a log message.

        Args:
            level: Log level
            message: Message text
            color: ANSI color code

        Returns:
            Formatted message string
        """
        parts = []

        # Timestamp
        if self.enable_timestamp:
            timestamp = datetime.now().strftime("%H:%M:%S")
            if self.enable_colors:
                parts.append(f"{Colors.DIM}[{timestamp}]{Colors.RESET}")
            else:
                parts.append(f"[{timestamp}]")

        # Level badge
        level_badges = {
            LogLevel.DEBUG: "🐛 DEBUG",
            LogLevel.INFO: "ℹ️  INFO",
            LogLevel.SUCCESS: "✓ SUCCESS",
            LogLevel.WARNING: "⚠️  WARN",
            LogLevel.ERROR: "✗ ERROR",
        }
        badge = level_badges.get(level, level.value)

        if self.enable_colors and color:
            parts.append(f"{color}{badge}{Colors.RESET}")
        else:
            parts.append(badge)

        # Message
        if self.enable_colors and color:
            parts.append(f"{color}{message}{Colors.RESET}")
        else:
            parts.append(message)

        return " ".join(parts)

    def debug(self, message: str) -> None:
        """Log debug message.

        Args:
            message: Debug message
        """
        formatted = self._format_message(LogLevel.DEBUG, message, Colors.BRIGHT_BLACK)
        print(formatted, file=sys.stdout)

    def info(self, message: str) -> None:
        """Log info message.

        Args:
            message: Info message
        """
        formatted = self._format_message(LogLevel.INFO, message, Colors.CYAN)
        print(formatted, file=sys.stdout)

    def success(self, message: str) -> None:
        """Log success message.

        Args:
            message: Success message
        """
        formatted = self._format_message(LogLevel.SUCCESS, message, Colors.GREEN)
        print(formatted, file=sys.stdout)

    def warning(self, message: str) -> None:
        """Log warning message.

        Args:
            message: Warning message
        """
        formatted = self._format_message(LogLevel.WARNING, message, Colors.YELLOW)
        print(formatted, file=sys.stderr)

    def error(self, message: str) -> None:
        """Log error message.

        Args:
            message: Error message
        """
        formatted = self._format_message(LogLevel.ERROR, message, Colors.RED)
        print(formatted, file=sys.stderr)

    def print(self, message: str, color: Optional[str] = None) -> None:
        """Print a plain message (no level badge).

        Args:
            message: Message to print
            color: Optional ANSI color code
        """
        if self.enable_colors and color:
            print(f"{color}{message}{Colors.RESET}", file=sys.stdout)
        else:
            print(message, file=sys.stdout)

    def separator(self, char: str = "=", length: int = 60) -> None:
        """Print a separator line.

        Args:
            char: Character to use for separator
            length: Length of separator line
        """
        self.print(char * length, Colors.DIM)

    def header(self, title: str, width: int = 60) -> None:
        """Print a formatted header.

        Args:
            title: Header title
            width: Header width
        """
        self.separator("=", width)
        self.print(title.center(width), Colors.BOLD + Colors.BRIGHT_WHITE)
        self.separator("=", width)


# Global logger instance
_default_logger: Optional[Logger] = None


def get_logger() -> Logger:
    """Get or create the default logger instance.

    Returns:
        Logger instance
    """
    global _default_logger
    if _default_logger is None:
        _default_logger = Logger()
    return _default_logger


# Convenience functions using default logger
def debug(message: str) -> None:
    """Log debug message."""
    get_logger().debug(message)


def info(message: str) -> None:
    """Log info message."""
    get_logger().info(message)


def success(message: str) -> None:
    """Log success message."""
    get_logger().success(message)


def warning(message: str) -> None:
    """Log warning message."""
    get_logger().warning(message)


def error(message: str) -> None:
    """Log error message."""
    get_logger().error(message)


def print_message(message: str, color: Optional[str] = None) -> None:
    """Print a plain message."""
    get_logger().print(message, color)


def separator(char: str = "=", length: int = 60) -> None:
    """Print a separator line."""
    get_logger().separator(char, length)


def header(title: str, width: int = 60) -> None:
    """Print a formatted header."""
    get_logger().header(title, width)
