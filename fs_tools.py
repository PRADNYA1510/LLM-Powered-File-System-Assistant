from pathlib import Path
from datetime import datetime


def _metadata(path: Path) -> dict:
    stat = path.stat()
    return {
        "name": path.name,
        "filepath": str(path.resolve()),
        "extension": path.suffix.lower(),
        "size": stat.st_size,
        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
    }


def read_file(filepath: str) -> dict:
    """Read text, PDF, or DOCX content and return a structured response."""
    path = Path(filepath)

    if not path.exists():
        return {"success": False, "content": None, "metadata": None, "error": "File not found"}
    if not path.is_file():
        return {"success": False, "content": None, "metadata": None, "error": "Path is not a file"}

    try:
        extension = path.suffix.lower()

        if extension == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            content = "\n".join(page.extract_text() or "" for page in reader.pages)
        elif extension == ".docx":
            from docx import Document

            document = Document(str(path))
            content = "\n".join(paragraph.text for paragraph in document.paragraphs)
        elif extension in ("", ".txt", ".md", ".text"):
            content = path.read_text(encoding="utf-8")
        else:
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                return {
                    "success": False,
                    "content": None,
                    "metadata": _metadata(path),
                    "error": f"Unsupported binary file format: {extension or 'unknown'}",
                }

        return {
            "success": True,
            "content": content,
            "metadata": _metadata(path),
            "error": None,
        }
    except Exception as exc:
        return {
            "success": False,
            "content": None,
            "metadata": _metadata(path),
            "error": f"{type(exc).__name__}: {exc}",
        }


def list_files(directory: str, extension: str = None) -> list:
    """Recursively list files, optionally filtered by extension."""
    path = Path(directory)
    if not path.exists() or not path.is_dir():
        return []

    normalized_extension = None
    if extension:
        normalized_extension = extension.lower()
        if not normalized_extension.startswith("."):
            normalized_extension = "." + normalized_extension

    files = []
    for item in path.rglob("*"):
        if item.is_file():
            if normalized_extension is None or item.suffix.lower() == normalized_extension:
                files.append(_metadata(item))

    return sorted(files, key=lambda item: item["name"].lower())


def write_file(filepath: str, content: str) -> dict:
    """Write text content, creating parent directories when necessary."""
    path = Path(filepath)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {
            "success": True,
            "filepath": str(path.resolve()),
            "metadata": _metadata(path),
            "error": None,
        }
    except Exception as exc:
        return {
            "success": False,
            "filepath": str(path.resolve()),
            "metadata": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


def search_in_file(filepath: str, keyword: str) -> dict:
    """Search file content case-insensitively and return surrounding context."""
    if not keyword:
        return {"success": False, "matches": [], "count": 0, "error": "Keyword cannot be empty"}

    result = read_file(filepath)
    if not result["success"]:
        return {"success": False, "matches": [], "count": 0, "error": result["error"]}

    content = result["content"]
    lowered_content = content.lower()
    lowered_keyword = keyword.lower()
    matches = []
    start = 0

    while True:
        index = lowered_content.find(lowered_keyword, start)
        if index == -1:
            break

        context_start = max(0, index - 80)
        context_end = min(len(content), index + len(keyword) + 80)
        matches.append({
            "index": index,
            "context": content[context_start:context_end].replace("\n", " "),
        })
        start = index + len(keyword)

    return {
        "success": True,
        "matches": matches,
        "count": len(matches),
        "error": None,
    }
