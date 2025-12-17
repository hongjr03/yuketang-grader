"""Yuketang API client for fetching student data and submitting grades."""

import asyncio
from typing import Any, Dict, List, Optional

import httpx

from yuketang.models import (
    Attachment,
    Question,
    Student,
    StudentSubmission,
    SubmitResult,
)
from yuketang.utils import warning


class YuketangApiError(Exception):
    """Exception raised for Yuketang API errors."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        response_text: Optional[str] = None,
    ):
        """Initialize YuketangApiError.

        Args:
            message: Error message
            status_code: HTTP status code
            response_text: Response body text
        """
        self.message = message
        self.status_code = status_code
        self.response_text = response_text
        super().__init__(self.message)

    def __str__(self) -> str:
        """String representation."""
        parts = [self.message]
        if self.status_code:
            parts.append(f"(HTTP {self.status_code})")
        return " ".join(parts)


class YuketangClient:
    """Client for interacting with Yuketang API."""

    def __init__(
        self,
        base_url: str,
        headers: Dict[str, str],
        timeout: float = 30.0,
    ):
        """Initialize Yuketang client.

        Args:
            base_url: Base URL for Yuketang API
            headers: Common headers for all requests
            timeout: Request timeout in seconds
        """
        self.base_url = base_url.rstrip("/")
        self.headers = headers
        self.timeout = timeout

    async def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_data: Optional[Dict[str, Any]] = None,
        retry: int = 3,
    ) -> Dict[str, Any]:
        """Make HTTP request to Yuketang API.

        Args:
            method: HTTP method (GET, POST, etc.)
            path: API endpoint path
            params: Query parameters
            json_data: JSON request body
            retry: Number of retries on failure

        Returns:
            Response JSON data

        Raises:
            YuketangApiError: If request fails
        """
        url = f"{self.base_url}{path}"

        for attempt in range(retry):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.request(
                        method=method,
                        url=url,
                        params=params,
                        json=json_data,
                        headers=self.headers,
                    )

                    # Check for HTTP errors
                    if response.status_code >= 400:
                        raise YuketangApiError(
                            f"HTTP error {response.status_code}: {response.text[:200]}",
                            status_code=response.status_code,
                            response_text=response.text,
                        )

                    # Parse JSON response
                    try:
                        data = response.json()
                    except Exception as e:
                        raise YuketangApiError(
                            f"Failed to parse JSON response: {e}",
                            status_code=response.status_code,
                            response_text=response.text[:200],
                        )

                    # Check for API-level errors
                    if not isinstance(data, dict):
                        raise YuketangApiError(
                            f"Unexpected response format: {type(data)}",
                            response_text=str(data)[:200],
                        )

                    # Some Yuketang APIs return error codes
                    if "code" in data and data["code"] != 0:
                        error_msg = data.get("message", "Unknown API error")
                        raise YuketangApiError(
                            f"API error (code {data['code']}): {error_msg}",
                            response_text=str(data),
                        )

                    return data

            except httpx.TimeoutException:
                if attempt < retry - 1:
                    warning(f"Request timeout, retrying ({attempt + 1}/{retry})...")
                    await asyncio.sleep(1 * (attempt + 1))
                else:
                    raise YuketangApiError(f"Request timeout after {retry} attempts")

            except httpx.NetworkError as e:
                if attempt < retry - 1:
                    warning(f"Network error, retrying ({attempt + 1}/{retry})...")
                    await asyncio.sleep(1 * (attempt + 1))
                else:
                    raise YuketangApiError(f"Network error: {e}")

            except YuketangApiError:
                # Don't retry API errors
                raise

            except Exception as e:
                raise YuketangApiError(f"Unexpected error: {e}")

        # Should never reach here
        raise YuketangApiError("Request failed after all retries")

    async def get_student_list(
        self,
        exercise_id: str,
        sku_id: str,
        subjective_id: str,
        page: int = 1,
        page_size: int = 10000,
        status: int = 3,
    ) -> List[Student]:
        """Get list of students who submitted the exercise.

        Notes:
             Yuketang's `status` values for this endpoint are:
               - 3: 未打分
               - 4: 已打分
             There is no single "ALL" value for this endpoint, so callers that need
             the complete submitted set should merge results from status=3 and status=4.

         Args:
             exercise_id: Exercise ID
             sku_id: SKU ID
             subjective_id: Subjective question ID
             page: Page number
             page_size: Page size
             status: Submission status for this endpoint (3 = ungraded, 4 = graded)

         Returns:
             List of Student objects

         Raises:
             YuketangApiError: If request fails
        """
        path = f"/c27/online_courseware/exercise/statistic/{exercise_id}/{sku_id}/subjective/{subjective_id}/"
        params = {
            "page": page,
            "page_size": page_size,
            "status": status,
            "order_key": "submit_time",
            "reverse": 1,
        }

        data = await self._request("GET", path, params=params)

        # Try different response formats
        user_list = (
            data.get("data", {}).get("user_exercise_list")
            or data.get("data", {}).get("exercise_list")
            or []
        )

        students: List[Student] = []
        for item in user_list:
            student = Student(
                user_id=str(item.get("user_id") or item.get("uid", "")),
                name=item.get("name", "Unknown"),
                score=float(item.get("score", -1)),
                submit_time=item.get("submit_time"),
                uid=item.get("uid"),
            )
            students.append(student)

        return students

    async def get_all_submitted_students(
        self,
        exercise_id: str,
        sku_id: str,
        subjective_id: str,
        page: int = 1,
        page_size: int = 10000,
    ) -> List[Student]:
        """Fetch all submitted students (both ungraded and graded) for a subjective question.

        This merges:
          - status=3 (未打分)
          - status=4 (已打分)

        Deduplication is done by `user_id`.
        """
        ungraded = await self.get_student_list(
            exercise_id=exercise_id,
            sku_id=sku_id,
            subjective_id=subjective_id,
            page=page,
            page_size=page_size,
            status=3,
        )
        graded = await self.get_student_list(
            exercise_id=exercise_id,
            sku_id=sku_id,
            subjective_id=subjective_id,
            page=page,
            page_size=page_size,
            status=4,
        )

        merged: Dict[str, Student] = {}
        for s in ungraded + graded:
            if s and s.user_id:
                merged[str(s.user_id)] = s

        return list(merged.values())

    async def get_student_submission(
        self,
        exercise_id: str,
        subjective_id: str,
        user_id: str,
        sku_id: str,
    ) -> StudentSubmission:
        """Get student's submission details.

        Args:
            exercise_id: Exercise ID
            subjective_id: Subjective question ID
            user_id: Student user ID
            sku_id: SKU ID

        Returns:
            StudentSubmission object

        Raises:
            YuketangApiError: If request fails
        """
        path = f"/c27/online_courseware/exercise/get_subject_answer_info/{exercise_id}/{subjective_id}/{user_id}/"
        params = {"sku_id": sku_id}

        data = await self._request("GET", path, params=params)

        subj_result = data.get("data", {}).get("subj_result", {})

        # Extract text content
        content = subj_result.get("content", "")

        # Extract image URLs
        pics = subj_result.get("pics", [])
        pic_urls = []
        if isinstance(pics, list):
            for pic in pics:
                # Try multiple possible field names for image URL
                if isinstance(pic, str):
                    pic_url = pic
                else:
                    # Try fileUrl first (actual download URL), then fall back to url field
                    pic_url = (
                        pic.get("fileUrl", "")
                        or pic.get("picUrl", "")
                        or pic.get("url", "")
                        or pic.get("pic_url", "")
                        or pic.get("image", "")
                        or pic.get("imageUrl", "")
                    )

                # Keep all valid URLs
                if pic_url and pic_url.strip():
                    # Skip blob: URLs if we have the real URL
                    if pic_url.startswith("blob:"):
                        continue

                    pic_urls.append(pic_url)

        # Extract attachments
        attachments = []
        o_subject = subj_result.get("oSubject", {})
        if o_subject:
            attachment_data = o_subject.get("attachments", {})
            filelist = attachment_data.get("filelist", [])

            for file_item in filelist:
                if isinstance(file_item, dict):
                    # Use actual API field names: fileUrl, fileName, fileID
                    url = file_item.get("fileUrl", "") or file_item.get("url", "")
                    filename = (
                        file_item.get("fileName", "")
                        or file_item.get("name", "")
                        or file_item.get("filename", "")
                    )
                    file_id = file_item.get("fileID") or file_item.get("file_id")
                    resource_id = file_item.get("resourceid") or file_item.get(
                        "resource_id"
                    )

                    # Try to construct real URL from file_id or resource_id if URL is blob: or invalid
                    if url and url.startswith("blob:") and (file_id or resource_id):
                        # Try to construct real download URL
                        # Common Yuketang patterns: /api/v1/files/{file_id} or resource endpoints
                        if file_id:
                            url = f"{self.base_url}/api/v1/files/{file_id}"
                        elif resource_id:
                            url = f"{self.base_url}/api/v1/resources/{resource_id}"

                    # Skip only if completely missing URL
                    if not url or not url.strip():
                        warning(
                            f"Attachment {filename} has no valid URL and no file_id"
                        )
                        continue

                    # Note: blob: URLs are kept to indicate student submitted something

                    if url.startswith("blob:"):
                        # Student submitted but we can't download - still track it
                        file_type = self._detect_file_type(filename)
                    else:
                        file_type = self._detect_file_type(filename)

                    attachment = Attachment(
                        url=url,
                        filename=filename,
                        file_type=file_type,
                        size=file_item.get("size"),
                    )
                    attachments.append(attachment)

        return StudentSubmission(
            user_id=user_id,
            name=subj_result.get("name", "Unknown"),
            content=content,
            pics=pic_urls,
            attachments=attachments,
            submit_time=subj_result.get("submit_time"),
        )

    async def get_problem_list(
        self,
        exercise_id: str,
        sku_id: str,
        university_id: str,
    ) -> List[Question]:
        """Get list of problems/questions in the exercise.

        Args:
            exercise_id: Exercise ID
            sku_id: SKU ID
            university_id: University ID

        Returns:
            List of Question objects

        Raises:
            YuketangApiError: If request fails
        """
        path = f"/c27/online_courseware/exercise/statistic/{exercise_id}/{sku_id}/problem_list/"
        params = {
            "no_loading": "true",
            "term": "latest",
            "uv_id": university_id,
        }

        data = await self._request("GET", path, params=params)

        problem_list = data.get("data", {}).get("problem_list", [])

        questions = []
        for item in problem_list:
            # Try different formats for content
            content_data = item.get("content", {})
            if isinstance(content_data, dict):
                body = content_data.get("Body") or content_data.get("body", "")
                score = content_data.get("Score") or content_data.get("score", 0)
            else:
                body = item.get("Body") or item.get("body", "")
                score = item.get("Score") or item.get("score", 0)

            question = Question(
                problem_id=str(item.get("problem_id", "")),
                content=body,
                score=float(score),
                subjective_id=item.get("subjective_id"),
                problem_type=item.get("problem_type"),
            )
            questions.append(question)

        return questions

    async def submit_grade(
        self,
        exercise_id: str,
        subjective_id: str,
        user_id: str,
        classroom_id: str,
        score: float,
        comment: str,
        dt: Optional[int] = None,
    ) -> SubmitResult:
        """Submit grade for a student's submission.

        Args:
            exercise_id: Exercise ID
            subjective_id: Subjective question ID
            user_id: Student user ID
            classroom_id: Classroom ID
            score: Score to assign
            comment: Comment/feedback
            dt: Timestamp (milliseconds since epoch), defaults to now

        Returns:
            SubmitResult object
        """
        if dt is None:
            import time

            dt = int(time.time() * 1000)

        path = f"/c27/online_courseware/exercise/correct_subject_answer_info/{exercise_id}/{subjective_id}/{user_id}/"

        json_data = {
            "classroom_id": classroom_id,
            "score": score,
            # Web client sends both `comment.content` and `remark`
            "comment": {"content": comment},
            "remark": comment,
            "teacher_score": score,
            "is_final": False,
            "dt": dt,
        }

        try:
            data = await self._request("POST", path, json_data=json_data)

            # Check if submission was successful
            success = data.get("code") == 0 or "data" in data

            return SubmitResult(
                user_id=user_id,
                name="",  # Name not returned in response
                success=success,
                status_code=200,
            )

        except YuketangApiError as e:
            return SubmitResult(
                user_id=user_id,
                name="",
                success=False,
                error=str(e),
                status_code=e.status_code,
            )

    @staticmethod
    def _detect_file_type(filename: str) -> str:
        """Detect file type from filename extension.

        Args:
            filename: File name

        Returns:
            File type string (pdf, docx, txt, image, etc.)
        """
        filename_lower = filename.lower()

        if filename_lower.endswith(".pdf"):
            return "pdf"
        elif filename_lower.endswith((".doc", ".docx")):
            return "docx"
        elif filename_lower.endswith(".txt"):
            return "txt"
        elif filename_lower.endswith(
            (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp")
        ):
            return "image"
        else:
            return "unknown"
