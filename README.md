# yuketang-grader

**Automated grading system for Yuketang subjective questions using AI**

`yuketang-grader` is a comprehensive tool that automates the process of grading subjective questions on the Yuketang (雨课堂) platform. It uses AI to generate grading rubrics, evaluate student submissions, and submit grades back to the platform.

## Features

- 🤖 **AI-Powered Grading**: Uses OpenAI-compatible APIs to intelligently grade student submissions
- 📝 **Rubric Generation**: Automatically generates detailed grading rubrics based on question content
- 📄 **Multi-Format Support**: Handles text, images, PDFs, DOCX, and other attachments
- ⚡ **Concurrent Processing**: Efficiently processes multiple submissions in parallel
- 💾 **Checkpoint Resume**: Automatically resumes from last processed student on interruption
- 🔄 **Rate Limiting**: Configurable delays and concurrency for API requests
- 🎯 **Batch Operations**: Grade hundreds of students with a single command
- 📊 **Progress Tracking**: Real-time progress indicators and detailed statistics

## Installation

### Prerequisites

- Python 3.10 or higher
- pip or uv package manager

### Install from source

```bash
# Clone the repository
git clone https://github.com/yourusername/yuketang-grader.git
cd yuketang-grader

# Install dependencies
pip install -e .

# Or using uv (recommended)
uv pip install -e .
```

## Configuration

### Method 1: Configuration File (Recommended)

Create a `config.json` file in the project root:

```json
{
  "CLASSROOM_ID": "123456",
  "EXERCISE_ID": "789012",
  "SKU_ID": "345678",
  "SUBJECTIVE_ID": "901234",
  "COOKIE": "your_cookie_string_here",
  "OPENAI_API_KEY": "sk-your-api-key-here",
  "OPENAI_MODEL": "gpt-4o"
}
```

See `config.json.example` for all available options.

### Method 2: Environment Variables

```bash
export CLASSROOM_ID="123456"
export EXERCISE_ID="789012"
export SKU_ID="345678"
export SUBJECTIVE_ID="901234"
export COOKIE="your_cookie_string_here"
export OPENAI_API_KEY="sk-your-api-key-here"
```

### Configuration Fields

#### Required Fields

| Field | Description |
|-------|-------------|
| `CLASSROOM_ID` | Yuketang classroom ID |
| `EXERCISE_ID` | Exercise/assignment ID |
| `SKU_ID` | SKU ID |
| `SUBJECTIVE_ID` | Subjective question ID |
| `COOKIE` | Browser cookie string from Yuketang |
| `OPENAI_API_KEY` | API key for AI service (not required for dry-run) |

#### Optional Fields

| Field | Default | Description |
|-------|---------|-------------|
| `UNIVERSITY_ID` | `3517` | University ID (can also use `UV_ID`) |
| `YUKETANG_BASE_URL` | `https://oucbk.yuketang.cn` | Yuketang base URL |
| `CSRF_TOKEN` | Auto-extracted | CSRF token (auto-extracted from cookie if not provided) |
| `OPENAI_API_URL` | `https://api.openai.com/v1/chat/completions` | AI API endpoint |
| `OPENAI_MODEL` | `gpt-4o` | AI model name |
| `OPENAI_HTTP_REFERER` | - | Optional HTTP-Referer header (for OpenRouter) |
| `OPENAI_X_TITLE` | - | Optional X-Title header (for OpenRouter) |
| `CONCURRENCY` | `5` | Number of concurrent grading tasks (1-32) |
| `SUBMIT_CONCURRENCY` | `1` | Number of concurrent submission tasks (1-8) |
| `SUBMIT_DELAY_MS` | `500` | Delay between submissions in milliseconds |
| `DRY_RUN` | `false` | Skip AI/submission for testing |
| `DATA_DIR` | `data` | Base directory for data files |
| `RUBRICS_DIR` | `data/rubrics` | Directory for rubric files |
| `GRADES_DIR` | `data/grades` | Directory for grades files |
| `TAG` | - | Optional tag for versioning |

### Getting Required IDs

To find the required IDs, open your browser's developer tools (F12) while on the Yuketang website:

1. **CLASSROOM_ID**: Navigate to your classroom, check the URL or Network tab
2. **EXERCISE_ID**: Open the exercise/assignment page
3. **SKU_ID**: Check Network requests when viewing the exercise
4. **SUBJECTIVE_ID**: Inspect Network requests when viewing specific questions
5. **COOKIE**: Copy from Application → Cookies or use "Copy as cURL" in Network tab

## Usage

### Beginner Quick Start (Recommended)

If this is for teachers who don’t want to deal with lots of IDs/CLI options, use the guided setup + one-command run:

```bash
# 0) Create or update config.json (interactive)
yuketang-grader setup

# Optional: If you have a browser "Copy as cURL" snippet saved to a file:
# yuketang-grader setup --from-curl curl.txt

# 1) Verify cookie/IDs connectivity
yuketang-grader doctor

# 2) Run the full workflow (rubric → grade → submit)
yuketang-grader run
```

### Complete Workflow

```bash
# 1. Generate or view rubric
yuketang-grader rubric

# 2. Grade all submissions
yuketang-grader grade

# 3. Submit grades to Yuketang
yuketang-grader submit
```

### Command: `rubric`

Generate or view grading rubric for a subjective question.

```bash
# Basic usage
yuketang-grader rubric

# With custom tag
yuketang-grader rubric --tag v1

# Force regenerate rubric
yuketang-grader rubric --force

# Generate in English
yuketang-grader rubric --language English

# Use custom config file
yuketang-grader rubric --config my-config.json
```

**Options:**
- `-c, --config PATH`: Path to configuration file
- `-t, --tag TEXT`: Tag for versioning
- `-f, --force`: Force regenerate rubric even if exists
- `-l, --language TEXT`: Language for rubric (default: 中文)

### Command: `grade`

Grade student submissions using AI.

```bash
# Basic usage
yuketang-grader grade

# With custom tag
yuketang-grader grade --tag v1

# Dry run (no actual AI calls)
yuketang-grader grade --dry-run

# High concurrency
yuketang-grader grade --concurrency 10

# Combined options
yuketang-grader grade --tag v1 --concurrency 8
```

**Options:**
- `-c, --config PATH`: Path to configuration file
- `-t, --tag TEXT`: Tag for versioning
- `--dry-run`: Skip AI grading (for testing)
- `--concurrency INTEGER`: Number of concurrent tasks (1-32)

**Features:**
- Automatically loads or generates rubric
- Fetches all student submissions from Yuketang
- Processes submissions concurrently
- Saves grades to JSON file after each batch
- Supports checkpoint resume (run again to continue)
- Handles empty submissions (assigns 0 score)
- Extracts content from PDFs, DOCX, images, etc.

### Command: `submit`

Submit grades to Yuketang.

```bash
# Basic usage
yuketang-grader submit

# With custom tag
yuketang-grader submit --tag v1

# Dry run (no actual submission)
yuketang-grader submit --dry-run

# Conservative rate limiting
yuketang-grader submit --concurrency 1 --delay 1000

# Combined options
yuketang-grader submit --tag v1 --concurrency 2 --delay 500
```

**Options:**
- `-c, --config PATH`: Path to configuration file
- `-t, --tag TEXT`: Tag for versioning
- `--dry-run`: Skip actual submission (for testing)
- `--concurrency INTEGER`: Number of concurrent tasks (1-8)
- `--delay INTEGER`: Delay between submissions in milliseconds

**Features:**
- Loads grades from JSON file
- Submits to Yuketang with rate limiting
- Validates grades before submission
- Provides detailed progress and error reporting
- Can be re-run to retry failed submissions

### Command: `help`

Show detailed help information.

```bash
yuketang-grader help
```

## Data Files

### Directory Structure

```
data/
├── rubrics/
│   └── rubric.c{classroom}.ex{exercise}.subj{subjective}[.tag].txt
└── grades/
    └── grades.c{classroom}.ex{exercise}.subj{subjective}[.tag].json
```

### Rubric File

Plain text file containing the grading rubric. You can manually edit this file to refine the rubric before grading.

**Example:**
```
data/rubrics/rubric.c123456.ex789012.subj901234.txt
data/rubrics/rubric.c123456.ex789012.subj901234.v1.txt  # with tag
```

### Grades File

JSON file containing grade records. Each record includes:

```json
{
  "user_id": "123456",
  "name": "张三",
  "score": 8.5,
  "comment": "回答完整，逻辑清晰，但部分细节可以更深入。",
  "ts": "2025-01-15T08-30-45-123Z"
}
```

**Fields:**
- `user_id`: Student's user ID
- `name`: Student's name
- `score`: Assigned score (0 to max_score)
- `comment`: Grading comment/feedback
- `ts`: Timestamp in UTC (ISO format with colons/dots replaced)

## Advanced Usage

### Using Tags for Multiple Versions

Tags allow you to maintain multiple versions of rubrics and grades:

```bash
# Create rubric for version 1
yuketang-grader rubric --tag v1

# Grade with version 1
yuketang-grader grade --tag v1

# Submit version 1 grades
yuketang-grader submit --tag v1

# Create alternative rubric
yuketang-grader rubric --tag strict --force

# Grade with strict rubric
yuketang-grader grade --tag strict
```

### Checkpoint Resume

If grading is interrupted, simply run the command again:

```bash
# Start grading
yuketang-grader grade --tag v1
# ... process interrupted at 50/100 students ...

# Resume from checkpoint
yuketang-grader grade --tag v1
# ✓ Will skip the first 50 already-graded students
```

### Dry Run Mode

Test your configuration without making actual API calls:

```bash
# Test rubric generation (needs API key)
yuketang-grader rubric --dry-run  # Not applicable for rubric

# Test grading workflow
yuketang-grader grade --dry-run

# Test submission workflow
yuketang-grader submit --dry-run
```

### Using OpenRouter or Alternative APIs

```json
{
  "OPENAI_API_URL": "https://openrouter.ai/api/v1/chat/completions",
  "OPENAI_API_KEY": "sk-or-v1-...",
  "OPENAI_MODEL": "openai/gpt-4o",
  "OPENAI_HTTP_REFERER": "https://yourdomain.com",
  "OPENAI_X_TITLE": "Yuketang Grading"
}
```

### Custom Concurrency and Rate Limiting

```bash
# Fast grading (high concurrency)
yuketang-grader grade --concurrency 20

# Slow, careful submission
yuketang-grader submit --concurrency 1 --delay 2000

# Balanced approach
yuketang-grader grade --concurrency 10
yuketang-grader submit --concurrency 2 --delay 1000
```

## API Reference

### Yuketang API Endpoints

All API requests require these headers:
```
Cookie: <COOKIE>
x-csrftoken: <CSRF_TOKEN>
classroom-id: <CLASSROOM_ID>
university-id: <UNIVERSITY_ID>
Content-Type: application/json
xtbz: cloud
```

#### Get Student List
```
GET /c27/online_courseware/exercise/statistic/{exerciseId}/{skuId}/subjective/{subjectiveId}/
```

#### Get Student Submission
```
GET /c27/online_courseware/exercise/get_subject_answer_info/{exerciseId}/{subjectiveId}/{userId}/?sku_id={skuId}
```

#### Get Problem List
```
GET /c27/online_courseware/exercise/statistic/{exerciseId}/{skuId}/problem_list/?no_loading=true&term=latest&uv_id={universityId}
```

#### Submit Grade
```
POST /c27/online_courseware/exercise/correct_subject_answer_info/{exerciseId}/{subjectiveId}/{userId}/
```

## Troubleshooting

### "Configuration error: Missing required configuration"

Make sure all required fields are set in your config file or environment variables.

### "HTTP 401/403 errors"

Your cookie may have expired. Get a fresh cookie from your browser.

### "Failed to parse JSON response"

Check that your IDs are correct and you have permission to access the exercise.

### "OpenAI API rate limit"

Reduce concurrency:
```bash
yuketang-grader grade --concurrency 3
```

### "PDF parsing failed"

The tool will fallback to a placeholder. For image-based PDFs, consider using OCR-enabled AI models.

### Grades not appearing in Yuketang

- Verify the submission completed successfully
- Check that you're looking at the correct exercise/question
- Wait a few minutes and refresh the page
- Check the log output for error messages

## Security

⚠️ **Important Security Notes:**

1. **Never commit sensitive data**: The `.gitignore` file excludes `config.json`, `config.local.json`, `.env`, and `data/` by default
2. **Cookie security**: Your cookie provides full access to your Yuketang account
3. **API key security**: Treat your OpenAI API key like a password
4. **Use environment variables**: For CI/CD or shared environments, prefer environment variables over config files

## Contributing

Contributions are welcome! Please feel free to submit issues or pull requests.

### Development Setup

```bash
# Clone repository
git clone https://github.com/yourusername/yuketang-grader.git
cd yuketang-grader

# Install in development mode
pip install -e ".[dev]"

# Run tests
pytest

# Format code
black yuketang/
ruff check yuketang/
```

## License

[MIT License](LICENSE)

## Acknowledgments

- Yuketang (雨课堂) platform
- OpenAI and compatible AI providers
- All contributors to this project

## Support

For questions, issues, or feature requests:
- Open an issue on GitHub
- Check existing documentation
- Review the troubleshooting section

---

**Disclaimer**: This tool is for educational purposes. Users are responsible for ensuring compliance with their institution's policies and Yuketang's terms of service.
