"""Turn uploaded files into plain text for the model."""
from __future__ import annotations

import io
import re
import zipfile

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".html", ".htm", ".css", ".js", ".ts",
    ".jsx", ".tsx", ".py", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".sh", ".sql",
    ".ini", ".toml", ".cfg", ".log", ".tex", ".r", ".kt", ".swift",
}


class AttachmentError(Exception):
    pass


def _ext(filename: str) -> str:
    m = re.search(r"(\.[A-Za-z0-9]+)$", filename or "")
    return m.group(1).lower() if m else ""


def extract_attachment_text(filename: str, data: bytes, max_chars: int) -> tuple[str, str, bool]:
    """Return ``(mime, text, truncated)`` or raise ``AttachmentError`` with a user-facing message."""
    ext = _ext(filename)
    if ext == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise AttachmentError("This PDF is password-protected and cannot be read.")
            text = "\n\n".join((page.extract_text() or "") for page in reader.pages[:60])
        except AttachmentError:
            raise
        except Exception:
            raise AttachmentError("This PDF could not be read.")
        mime = "application/pdf"
        if not text.strip():
            raise AttachmentError("No text could be extracted from this PDF (it may be a scanned image).")
    elif ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/document.xml").decode("utf-8", "replace")
        except Exception:
            raise AttachmentError("This Word document could not be read.")
        xml = re.sub(r"</w:p>", "\n", xml)
        text = re.sub(r"<[^>]+>", "", xml)
        text = (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
                .replace("&quot;", '"').replace("&apos;", "'"))
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if not text.strip():
            raise AttachmentError("This Word document contains no text.")
    else:
        if ext and ext not in TEXT_EXTENSIONS:
            raise AttachmentError(f"Files of type {ext} are not supported. Use text, code, PDF or Word (.docx) files.")
        if b"\x00" in data[:4096]:
            raise AttachmentError("This looks like a binary file. Use text, code, PDF or Word (.docx) files.")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1", "replace")
        mime = "text/plain"
        if not text.strip():
            raise AttachmentError("The file is empty.")
    text = text.replace("\r\n", "\n").strip()
    truncated = len(text) > max_chars
    return mime, text[:max_chars], truncated
