"""OpenAI-compatible API client for AI grading.

This client supports OpenAI-compatible chat completion APIs, including OpenRouter.
For file inputs (especially PDFs), this project is configured to only send public URLs when available (no inline base64 fallback).
"""

import asyncio
import json
import re
from typing import Any, Dict, List, Optional

import httpx

from yuketang.models import AIGradingResponse, DownloadedAttachment, DownloadedImage
from yuketang.utils import error, warning


class OpenAIClientError(Exception):
    """Exception raised for OpenAI API errors."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        response_text: Optional[str] = None,
    ):
        """Initialize OpenAIClientError.

        Args:
            message: Error message
            status_code: HTTP status code
            response_text: Response body text
        """
        self.message = message
        self.status_code = status_code
        self.response_text = response_text
        super().__init__(self.message)


class OpenAIClient:
    """Client for OpenAI-compatible chat completion APIs."""

    def __init__(
        self,
        api_url: str,
        api_key: str,
        model: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 60.0,
    ):
        """Initialize OpenAI client.

        Args:
            api_url: API endpoint URL
            api_key: API key
            model: Model name
            headers: Additional headers
            timeout: Request timeout in seconds
        """
        self.api_url = api_url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

        # Build headers
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        if headers:
            self.headers.update(headers)

    async def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        retry: int = 2,
    ) -> str:
        """Send chat completion request.

        Args:
            messages: List of message dictionaries
            temperature: Sampling temperature
            max_tokens: Maximum tokens to generate
            retry: Number of retries on failure

        Returns:
            Response text from the model

        Raises:
            OpenAIClientError: If request fails
        """
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }

        if max_tokens:
            payload["max_tokens"] = max_tokens

        for attempt in range(retry):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        self.api_url,
                        json=payload,
                        headers=self.headers,
                    )

                    # Check for HTTP errors
                    if response.status_code >= 400:
                        error_text = response.text[:500]
                        raise OpenAIClientError(
                            f"HTTP {response.status_code}: {error_text}",
                            status_code=response.status_code,
                            response_text=response.text,
                        )

                    # Parse response
                    try:
                        data = response.json()
                    except Exception as e:
                        raise OpenAIClientError(
                            f"Failed to parse JSON: {e}",
                            response_text=response.text[:500],
                        )

                    # Extract message content
                    try:
                        content = (
                            data.get("choices", [{}])[0]
                            .get("message", {})
                            .get("content", "")
                        )
                        if not content:
                            # Log useful request/response context for diagnosing provider quirks.
                            # Keep logs bounded to avoid leaking large prompts or files.
                            try:
                                request_preview = json.dumps(
                                    payload, ensure_ascii=False
                                )[:2000]
                            except Exception:
                                request_preview = (
                                    "<failed to serialize payload preview>"
                                )

                            provider = data.get("provider")
                            model = data.get("model") or self.model
                            response_preview = str(data)[:2000]

                            warning(
                                "AI API returned empty content. "
                                f"provider={provider} model={model} url={self.api_url} "
                                f"request_preview={request_preview} response_preview={response_preview}"
                            )

                            raise OpenAIClientError(
                                "Empty response from API",
                                response_text=str(data)[:500],
                            )
                        return content
                    except (KeyError, IndexError) as e:
                        raise OpenAIClientError(
                            f"Unexpected response format: {e}",
                            response_text=str(data)[:500],
                        )

            except httpx.TimeoutException:
                if attempt < retry - 1:
                    warning(
                        f"OpenAI request timeout, retrying ({attempt + 1}/{retry})..."
                    )
                    await asyncio.sleep(2 * (attempt + 1))
                else:
                    raise OpenAIClientError(f"Request timeout after {retry} attempts")

            except httpx.NetworkError as e:
                if attempt < retry - 1:
                    warning(
                        f"OpenAI network error, retrying ({attempt + 1}/{retry})..."
                    )
                    await asyncio.sleep(2 * (attempt + 1))
                else:
                    raise OpenAIClientError(f"Network error: {e}")

            except OpenAIClientError:
                # Don't retry API errors
                raise

            except Exception as e:
                raise OpenAIClientError(f"Unexpected error: {e}")

        raise OpenAIClientError("Request failed after all retries")

    async def generate_rubric(
        self,
        question_content: str,
        max_score: float,
        language: str = "中文",
    ) -> str:
        """Generate grading rubric for a question.

        Args:
            question_content: Question text
            max_score: Maximum score
            language: Language for rubric (default: 中文)

        Returns:
            Generated rubric text

        Raises:
            OpenAIClientError: If generation fails
        """
        system_prompt = f"""你是一位经验丰富的助教，负责为主观题制定评分细则（Rubric）。

请根据题目内容，生成一份详细的评分标准。评分标准应该：
1. 列出答案的关键要点
2. 说明每个要点的分值分配
3. 描述扣分规则和常见错误
4. 使用{language}

满分为 {max_score} 分，最低分为 {max_score * 0.5} 分。"""

        user_prompt = f"""题目内容：
{question_content}

请生成评分细则。"""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        return await self.chat_completion(messages, temperature=0.7)

    async def grade_submission(
        self,
        question_content: str,
        rubric: str,
        submission_content: str,
        max_score: float,
        attachments: Optional[List[DownloadedAttachment]] = None,
        image_urls: Optional[List[str]] = None,
        image_binaries: Optional[List[DownloadedImage]] = None,
    ) -> AIGradingResponse:
        """Grade a student submission with optional image support.

        Args:
            question_content: Question text
            rubric: Grading rubric
            submission_content: Student's answer
            max_score: Maximum score
            attachments: List of downloaded attachments to pass directly
            image_urls: List of image URLs (for models accepting URLs)
            image_binaries: List of downloaded images to embed as base64

        Returns:
            AIGradingResponse with score and comment

        Raises:
            OpenAIClientError: If grading fails
        """
        system_prompt = f"""你是一位助教，负责根据评分细则（Rubric）批改学生的主观题答案。

评分细则：
{rubric}

要求：
1. 严格按照评分细则打分
2. 给出 {max_score * 0.5} 到 {max_score} 分之间的分数（可以是小数）
3. 提供简洁但有针对性的评语
4. 输出必须是有效的 JSON 格式：{{"score": 分数, "comment": "评语"}}
5. 不要输出其他任何内容，只输出 JSON"""

        submission_parts = []
        if submission_content.strip():
            submission_parts.append(f"文字答案：\n{submission_content}")

        rich_attachments = attachments or []
        rich_image_urls = image_urls or []
        rich_image_binaries = image_binaries or []

        attachment_blocks: List[Dict[str, Any]] = []
        attachment_warnings: List[str] = []
        attachment_text_parts: List[str] = []

        for attachment in rich_attachments:
            filename = (attachment.filename or "").lower()

            # For doc/docx/txt, we rely on extracted_text and do NOT send as file inputs.
            extracted_text = getattr(attachment, "extracted_text", None)
            if filename.endswith((".doc", ".docx", ".txt")):
                if isinstance(extracted_text, str) and extracted_text.strip():
                    attachment_text_parts.append(
                        f"\n\n附件《{attachment.filename}》内容（已提取为文本）：\n{extracted_text.strip()}\n"
                    )
                else:
                    warning_text = (
                        f"[附件: {attachment.filename} 文本提取失败，AI 无法读取]"
                    )
                    attachment_warnings.append(warning_text)
                    warning(warning_text)
                continue

            # Only send file URLs to the AI for PDFs.
            if filename.endswith(".pdf"):
                block = self._encode_attachment_for_request(attachment)
                if block is None:
                    warning_text = (
                        f"[附件: {attachment.filename} 无法发送给 AI（缺少可用直链）]"
                    )
                    attachment_warnings.append(warning_text)
                    warning(warning_text)
                else:
                    attachment_blocks.append(block)
                continue

            # Other file types are not sent as file inputs; rely on extracted text if present.
            if isinstance(extracted_text, str) and extracted_text.strip():
                attachment_text_parts.append(
                    f"\n\n附件《{attachment.filename}》内容（已提取为文本）：\n{extracted_text.strip()}\n"
                )
            else:
                warning_text = f"[附件: {attachment.filename} 未支持的附件类型，已跳过]"
                attachment_warnings.append(warning_text)
                warning(warning_text)

        if attachment_text_parts:
            submission_parts.append("".join(attachment_text_parts))

        if attachment_warnings:
            submission_parts.append("\n".join(attachment_warnings))

        if not submission_parts and not (
            rich_image_urls or rich_image_binaries or attachment_blocks
        ):
            submission_parts.append("[学生未提交任何内容]")

        submission_text = "".join(submission_parts)

        user_prompt = f"""题目：
{question_content}

学生提交：
{submission_text}

请按照评分细则打分并给出评语。"""

        messages = [{"role": "system", "content": system_prompt}]

        if attachment_blocks or rich_image_urls or rich_image_binaries:
            user_content = [{"type": "text", "text": user_prompt}]

            for file_block in attachment_blocks:
                user_content.append(file_block)

            for img_url in rich_image_urls:
                if img_url and not img_url.startswith("blob:"):
                    user_content.append(
                        {"type": "image_url", "image_url": {"url": img_url}}
                    )

            for img in rich_image_binaries:
                try:
                    encoded = base64.b64encode(img.data).decode("utf-8")
                    data_url = f"data:{img.mime_type};base64,{encoded}"
                    user_content.append(
                        {"type": "image_url", "image_url": {"url": data_url}}
                    )
                except Exception as e:
                    warning(f"Failed to encode image for request: {e}")

            messages.append({"role": "user", "content": user_content})
        else:
            messages.append({"role": "user", "content": user_prompt})

        async def _attempt_grade(attempt_no: int) -> AIGradingResponse:
            if attempt_no > 1:
                warning(
                    f"Retrying grading due to previous failure (attempt {attempt_no}/2)..."
                )
            response_text = await self.chat_completion(messages, temperature=0.3)
            score, comment = self._parse_grading_response(response_text, max_score)
            return AIGradingResponse(
                score=score,
                comment=comment,
                raw_response=response_text,
            )

        last_error: Optional[str] = None
        for attempt_no in (1, 2):
            try:
                return await _attempt_grade(attempt_no)
            except Exception as e:
                last_error = f"Failed to grade: {e}"
                error(last_error)

                # If this was the final attempt, fall through and return a failure response.
                if attempt_no >= 2:
                    break

                # Small backoff to reduce transient provider issues / rate limits.
                await asyncio.sleep(1.5)

        return AIGradingResponse(
            score=0.0,
            comment="批改失败",
            raw_response=None,
            error=last_error or "Failed to grade: unknown error",
        )

    def _encode_attachment_for_request(
        self, attachment: DownloadedAttachment
    ) -> Optional[Dict[str, Any]]:
        """Encode attachment for request.

        Policy:
        - Only send public URLs (DownloadedAttachment.url) for file inputs.
        - No inline base64 fallback (to avoid size limits and provider incompatibilities).
        """
        url = getattr(attachment, "url", None)
        if isinstance(url, str) and url.strip().startswith(("http://", "https://")):
            return {
                "type": "file",
                "file": {
                    "filename": attachment.filename,
                    "file_data": url,
                },
            }

        return None

    def _parse_grading_response(
        self, response_text: str, max_score: float
    ) -> tuple[float, str]:
        """Parse AI grading response to extract score and comment.

        Args:
            response_text: Raw response text from AI
            max_score: Maximum allowed score

        Returns:
            Tuple of (score, comment)

        Raises:
            ValueError: If parsing fails
        """
        # Try to extract JSON from response
        # Handle markdown code blocks
        json_text = response_text.strip()

        # Remove markdown code block markers
        if json_text.startswith("```"):
            lines = json_text.split("\n")
            # Remove first line (```json or ```)
            lines = lines[1:]
            # Remove last line if it's ```
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            json_text = "\n".join(lines)

        # Try to find JSON object with brace matching
        json_match = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", json_text)
        if json_match:
            json_text = json_match.group(0)

        # Parse JSON
        try:
            data = json.loads(json_text)
        except json.JSONDecodeError:
            # Try to extract score and comment with regex
            score_match = re.search(r'"score"\s*:\s*([0-9.]+)', json_text)
            comment_match = re.search(r'"comment"\s*:\s*"([^"]*)"', json_text)

            if score_match and comment_match:
                score = float(score_match.group(1))
                comment = comment_match.group(1)
            else:
                raise ValueError(f"Failed to parse grading response: {json_text[:200]}")
        else:
            # Extract from parsed JSON
            if not isinstance(data, dict):
                raise ValueError(f"Expected dict, got {type(data)}")

            score = float(data.get("score", 0))
            comment = str(data.get("comment", ""))

        # Validate and clamp score
        if score < 0:
            warning(f"Negative score {score}, clamping to 0")
            score = 0.0
        elif score > max_score:
            warning(f"Score {score} exceeds max {max_score}, clamping")
            score = max_score

        # Ensure comment is not empty
        if not comment.strip():
            comment = "已批改"

        return score, comment
