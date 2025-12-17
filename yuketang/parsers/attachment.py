"""Attachment parser for extracting content from various file formats."""

import mimetypes
import re
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from bs4 import BeautifulSoup

from yuketang.models import Attachment, DownloadedAttachment, DownloadedImage
from yuketang.utils import error, warning


class AttachmentParser:
    """Parser for extracting content from file attachments."""

    def _detect_encoding(self, data: bytes) -> str:
        """Best-effort encoding detection for plain text files.

        The project aims to support common encodings used by students on Windows/macOS.
        """
        # UTF-8 with BOM
        if data.startswith(b"\xef\xbb\xbf"):
            return "utf-8-sig"

        # Try utf-8 first
        try:
            data.decode("utf-8")
            return "utf-8"
        except Exception:
            pass

        # Common Chinese encodings fallback
        for enc in ("gb18030", "gbk", "gb2312"):
            try:
                data.decode(enc)
                return enc
            except Exception:
                continue

        # Last resort
        return "latin-1"

    def _doc_to_text_via_libreoffice(
        self,
        data: bytes,
        filename: str,
        timeout_seconds: int = 60,
    ) -> Optional[str]:
        """Convert legacy .doc to text via LibreOffice (soffice) using a stable temp-dir workflow.

        This requires LibreOffice to be installed and `soffice` to be accessible in PATH.

        Strategy (stable across LibreOffice versions):
        1) Write the .doc bytes to a temporary directory.
        2) Run: soffice --headless --convert-to txt:Text --outdir <tmpdir> <input.doc>
        3) Read the generated .txt and decode it with best-effort encoding detection.

        If conversion fails, returns None.
        """
        try:
            base = Path(filename).stem if filename else "document"
            # Keep the basename filesystem-safe-ish (very small surface)
            base = re.sub(r"[^0-9A-Za-z._-]+", "_", base).strip("._-") or "document"

            with tempfile.TemporaryDirectory(prefix="yuketang-doc-") as tmpdir:
                tmp_path = Path(tmpdir)
                in_path = tmp_path / f"{base}.doc"
                out_path = tmp_path / f"{base}.txt"

                in_path.write_bytes(data)

                cmd = [
                    "soffice",
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--nolockcheck",
                    "--norestore",
                    "--convert-to",
                    "txt:Text",
                    "--outdir",
                    str(tmp_path),
                    str(in_path),
                ]

                result = subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=timeout_seconds,
                    check=False,
                )

                if result.returncode != 0:
                    warning(
                        f"LibreOffice conversion failed for {filename} (exit={result.returncode}): "
                        f"{(result.stderr or b'')[:400].decode('utf-8', errors='replace')}"
                    )
                    return None

                # LibreOffice may choose a slightly different output filename; try to locate any .txt.
                if out_path.exists():
                    out_bytes = out_path.read_bytes()
                else:
                    txt_candidates = sorted(tmp_path.glob("*.txt"))
                    if not txt_candidates:
                        warning(
                            f"LibreOffice conversion produced no .txt output for {filename}"
                        )
                        return None
                    out_bytes = txt_candidates[0].read_bytes()

                if not out_bytes.strip():
                    warning(
                        f"LibreOffice conversion produced empty output for {filename}"
                    )
                    return None

                enc = self._detect_encoding(out_bytes)
                return out_bytes.decode(enc, errors="replace").strip()

        except FileNotFoundError:
            warning(
                f"LibreOffice (soffice) not found; cannot convert legacy .doc attachment {filename}. "
                f"Please ensure LibreOffice is installed and `soffice` is in PATH."
            )
            return None
        except subprocess.TimeoutExpired:
            warning(f"LibreOffice conversion timed out for {filename}")
            return None
        except Exception as e:
            warning(f"LibreOffice conversion error for {filename}: {e}")
            return None

    def _as_text(self, data: bytes, filename: str) -> Optional[str]:
        """Convert attachment bytes to plain text when possible."""
        ext = (
            (filename or "").lower().rsplit(".", 1)[-1]
            if "." in (filename or "")
            else ""
        )

        # TXT
        if ext == "txt":
            try:
                enc = self._detect_encoding(data)
                return data.decode(enc, errors="replace").strip()
            except Exception as e:
                warning(f"Failed to decode txt attachment {filename}: {e}")
                return None

        # DOCX
        if ext == "docx":
            try:
                from docx import Document  # python-docx

                doc = Document(BytesIO(data))
                parts: List[str] = []
                for p in doc.paragraphs:
                    if p.text and p.text.strip():
                        parts.append(p.text.strip())

                # Also include table text (common for assignments)
                for table in doc.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            t = (cell.text or "").strip()
                            if t:
                                parts.append(t)

                return "\n".join(parts).strip() if parts else ""
            except Exception as e:
                warning(f"Failed to parse docx attachment {filename}: {e}")
                return None

        # DOC (legacy Word) - try LibreOffice conversion if available.
        if ext == "doc":
            converted = self._doc_to_text_via_libreoffice(data, filename)
            if converted is not None:
                return converted

            warning(
                f"Unsupported .doc attachment {filename} (legacy Word format). "
                f"LibreOffice conversion failed; please ask the student to re-submit as .docx or .pdf."
            )
            return None

        return None

    def __init__(self, timeout: float = 30.0):
        """Initialize attachment parser.

        Args:
            timeout: Download timeout in seconds
        """
        self.timeout = timeout

    async def download_file(self, url: str) -> Optional[bytes]:
        """Download file from URL.

        Args:
            url: File URL

        Returns:
            File content as bytes, or None if download fails
        """
        # Skip invalid URLs
        if not url or not url.strip():
            warning("Empty URL provided for download")
            return None

        # Skip blob: URLs (browser-internal URLs)
        if url.startswith("blob:"):
            warning(f"Cannot download blob: URL: {url[:80]}")
            return None

        # Ensure URL has proper protocol
        if not url.startswith(("http://", "https://")):
            warning(f"Invalid URL protocol: {url[:80]}")
            return None

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(url, follow_redirects=True)
                response.raise_for_status()
                return response.content
        except Exception as e:
            error(f"Failed to download file from {url}: {e}")
            return None

    def _detect_mime_type(
        self, filename: str, fallback: str = "application/octet-stream"
    ) -> str:
        """Guess mime type from filename."""
        mime_type, _ = mimetypes.guess_type(filename)
        return mime_type or fallback

    async def download_attachment_payload(
        self, url: str, filename: str
    ) -> Optional[DownloadedAttachment]:
        """Download attachment and return binary payload.

        For text-based attachments (txt/docx), we also extract plain text content
        and store it on the returned object as a dynamic attribute `extracted_text`
        so the grader can include it in the prompt without sending the whole file.

        Args:
            url: File URL
            filename: Original filename

        Returns:
            DownloadedAttachment or None if unavailable
        """
        if not url or not url.strip():
            warning(f"Empty URL for attachment: {filename}")
            return None

        if url.startswith("blob:"):
            warning(
                f"Attachment {filename} has blob URL; cannot download in headless environment"
            )
            return None

        content = await self.download_file(url)
        if content is None:
            warning(f"Failed to download attachment {filename}")
            return None

        mime_type = self._detect_mime_type(filename)
        downloaded = DownloadedAttachment(
            filename=filename or "attachment",
            mime_type=mime_type,
            data=content,
            url=url,
        )

        # Extract text for docx/txt so we can include it directly in the AI prompt.
        # We attach it dynamically to avoid breaking existing dataclass usage.
        extracted = self._as_text(content, filename or "")
        if extracted is not None:
            try:
                setattr(downloaded, "extracted_text", extracted)
            except Exception:
                # If setting attribute fails for any reason, ignore gracefully.
                pass

        return downloaded

    async def parse_html_content(self, html: str) -> str:
        """Parse HTML content to extract plain text.

        Args:
            html: HTML content string

        Returns:
            Plain text extracted from HTML
        """
        try:
            soup = BeautifulSoup(html, "lxml")

            # Remove script and style elements
            for script in soup(["script", "style"]):
                script.extract()

            # Get text
            text = soup.get_text()

            # Clean up whitespace
            lines = (line.strip() for line in text.splitlines())
            chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
            text = "\n".join(chunk for chunk in chunks if chunk)

            return text
        except Exception as e:
            error(f"Failed to parse HTML content: {e}")
            # Return original if parsing fails
            return html

    async def parse_all_attachments(
        self, attachments: List[Attachment]
    ) -> Tuple[List[DownloadedAttachment], List[str]]:
        """Download all attachments.

        Returns tuple of (downloaded attachments, warnings for blob URLs)."""
        payloads: List[DownloadedAttachment] = []
        warnings_list: List[str] = []

        if not attachments:
            return payloads, warnings_list

        for attachment in attachments:
            if not attachment.url:
                continue

            if attachment.url.startswith("blob:"):
                warnings_list.append(
                    f"[附件: {attachment.filename or '未知文件'} 为浏览器内部URL，无法下载]"
                )
                continue

            payload = await self.download_attachment_payload(
                attachment.url, attachment.filename
            )
            if payload:
                payloads.append(payload)

        return payloads, warnings_list

    async def download_image_payloads(
        self, pics: Optional[List[str]] = None
    ) -> Tuple[List[str], List[DownloadedImage], List[str]]:
        """Prepare image data for AI models.

        Returns:
            Tuple of (public image URLs, downloaded binary images, warnings)
        """
        public_urls: List[str] = []
        binary_images: List[DownloadedImage] = []
        warnings_list: List[str] = []

        if not pics:
            return public_urls, binary_images, warnings_list

        for i, pic_url in enumerate(pics):
            if not pic_url:
                continue

            if pic_url.startswith("blob:"):
                warnings_list.append(
                    f"图片 {i + 1}: [学生已提交但为浏览器内部URL无法访问]"
                )
                continue

            if pic_url.startswith(("http://", "https://")):
                public_urls.append(pic_url)
                continue

            content = await self.download_file(pic_url)
            if not content:
                continue

            mime_type = self._detect_mime_type(pic_url, "image/png")
            binary_images.append(
                DownloadedImage(
                    filename=pic_url.split("/")[-1] or "image",
                    mime_type=mime_type,
                    data=content,
                )
            )

        return public_urls, binary_images, warnings_list

    async def download_all_images(
        self, pics: Optional[List[str]] = None
    ) -> Tuple[List[str], List[bytes]]:
        """Deprecated: kept for backward compatibility."""
        urls, binaries, _ = await self.download_image_payloads(pics)
        return urls, [img.data for img in binaries]


def clean_html_tags(text: str) -> str:
    """Remove HTML tags from text using regex (fallback method).

    Args:
        text: Text with HTML tags

    Returns:
        Text without HTML tags
    """
    # Remove HTML tags
    text = re.sub(r"<[^>]+>", "", text)
    # Decode HTML entities
    text = text.replace("&nbsp;", " ")
    text = text.replace("&lt;", "<")
    text = text.replace("&gt;", ">")
    text = text.replace("&amp;", "&")
    text = text.replace("&quot;", '"')
    text = text.replace("&#39;", "'")
    return text


async def extract_submission_content(submission) -> str:
    """Extract plain text content from submission body (HTML stripped)."""
    parser = AttachmentParser()

    if submission.content and submission.content.strip():
        if "<" in submission.content and ">" in submission.content:
            return await parser.parse_html_content(submission.content)
        return submission.content.strip()

    return ""


async def extract_submission_with_images(
    submission,
) -> Dict[str, Any]:
    """Extract submission content including images for AI vision.

    Args:
        submission: StudentSubmission object

    Returns:
        Dictionary with text, attachment payloads, images, and warnings
    """
    parser = AttachmentParser()

    text_content = await extract_submission_content(submission)
    attachments, attachment_warnings = await parser.parse_all_attachments(
        submission.attachments
    )
    image_urls, binary_images, image_warnings = await parser.download_image_payloads(
        submission.pics
    )

    warnings_combined = attachment_warnings + image_warnings

    return {
        "content": text_content,
        "attachments": attachments,
        "image_urls": image_urls,
        "images": binary_images,
        "warnings": warnings_combined,
    }
