"""LLM file assistant: lets an LLM call the tools in fs_tools.py.

Supported providers (set LLM_PROVIDER, or it is auto-detected from your keys):
  * groq      - Groq (OpenAI-compatible API)
  * openai    - OpenAI, or any OpenAI-compatible API (OpenRouter, Ollama...)
  * anthropic - Anthropic Claude
"""
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

from fs_tools import list_files, read_file, search_in_file, write_file


load_dotenv(Path(__file__).resolve().with_name(".env"))

MAX_ATTEMPTS = 4  # attempts for transient API errors (rate limit, overload)
RETRYABLE_CODES = (429, 500, 502, 503, 504, 529)
USER_AGENT = "resume-assistant/1.0"  # default urllib UA is blocked by Cloudflare (error 1010)
SYSTEM_PROMPT = (
    "You are a file assistant for a folder of resumes located in the 'resumes' "
    "directory. Use the provided tools to complete file tasks. "
    "To find resumes mentioning a skill, call list_files once, then call "
    "search_in_file on every resume in a single step (issue all the calls together "
    "rather than one at a time). Prefer search_in_file over read_file unless you "
    "need the full text. Always report tool failures clearly and do not claim that "
    "a file was written unless the write_file tool reports success=true."
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read text content and metadata from a PDF, DOCX, TXT, or text-like file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "filepath": {"type": "string", "description": "Path to the file to read."},
                },
                "required": ["filepath"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in a directory (recursively), optionally filtered by extension.",
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {
                        "type": "string",
                        "description": "Directory to search, e.g. 'resumes'.",
                    },
                    "extension": {
                        "type": ["string", "null"],
                        "description": "File extension filter such as 'pdf'. Omit or use null for all files.",
                    },
                },
                "required": ["directory"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write text content to a file and create parent directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "filepath": {"type": "string", "description": "Path of the file to write."},
                    "content": {"type": "string", "description": "Text content to write."},
                },
                "required": ["filepath", "content"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_in_file",
            "description": "Search a file for a keyword and return matches with surrounding context.",
            "parameters": {
                "type": "object",
                "properties": {
                    "filepath": {"type": "string", "description": "Path to the file to search."},
                    "keyword": {"type": "string", "description": "Keyword to look for (case-insensitive)."},
                },
                "required": ["filepath", "keyword"],
                "additionalProperties": False,
            },
        },
    },
]


AVAILABLE_TOOLS = {
    "read_file": read_file,
    "list_files": list_files,
    "write_file": write_file,
    "search_in_file": search_in_file,
}


def _post(url: str, headers: dict, payload: dict) -> dict:
    """POST JSON and return the decoded response, retrying transient errors."""
    data = json.dumps(payload).encode("utf-8")
    last_error = "unknown error"
    for attempt in range(MAX_ATTEMPTS):
        request = urllib.request.Request(
            url, data=data, method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
                **headers,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            last_error = f"HTTP {exc.code}: {details}"
            if exc.code not in RETRYABLE_CODES:
                raise RuntimeError(f"API {last_error}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = str(getattr(exc, "reason", exc))
        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(2 ** (attempt + 1))  # 2s, 4s, 8s
    raise RuntimeError(f"API failed after {MAX_ATTEMPTS} attempts. Last error: {last_error}")


def _execute_tool(name: str, arguments: dict):
    """Run one tool and always return something JSON-serialisable."""
    tool = AVAILABLE_TOOLS.get(name)
    if tool is None:
        return {"success": False, "error": f"Unknown tool: {name}"}
    # Some models send null for optional arguments; drop them so defaults apply.
    arguments = {k: v for k, v in (arguments or {}).items() if v is not None}
    print(f"[tool] {name}({arguments})")
    try:
        result = tool(**arguments)
    except Exception as exc:
        return {"success": False, "error": f"{type(exc).__name__}: {exc}"}
    return result


def _run_openai_compatible(user_message: str, max_rounds: int, api_key: str,
                           base_url: str, model: str, key_name: str) -> str:
    """Tool-calling loop for any OpenAI-style /chat/completions API."""
    base_url = base_url.rstrip("/")
    if not api_key and "localhost" not in base_url and "127.0.0.1" not in base_url:
        raise RuntimeError(f"{key_name} is not set. Add it to your .env file.")

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message},
    ]

    for _ in range(max_rounds):
        result = _post(
            f"{base_url}/chat/completions", headers,
            {"model": model, "messages": messages, "tools": TOOLS},
        )
        if not result.get("choices"):
            return "The model returned no response."
        message = result["choices"][0]["message"]
        messages.append(message)

        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            return (message.get("content") or "").strip()

        for call in tool_calls:
            try:
                arguments = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                arguments = {}
            output = _execute_tool(call["function"]["name"], arguments)
            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "content": json.dumps(output, default=str),
            })

    return "The assistant reached the tool-call limit before completing the request."


def _run_anthropic(user_message: str, max_rounds: int) -> str:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set. Add it to your .env file.")
    model = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")

    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    tools = [
        {
            "name": t["function"]["name"],
            "description": t["function"]["description"],
            "input_schema": t["function"]["parameters"],
        }
        for t in TOOLS
    ]
    messages = [{"role": "user", "content": user_message}]

    for _ in range(max_rounds):
        result = _post(
            "https://api.anthropic.com/v1/messages", headers,
            {"model": model, "max_tokens": 4096, "system": SYSTEM_PROMPT,
             "messages": messages, "tools": tools},
        )
        blocks = result.get("content", [])
        messages.append({"role": "assistant", "content": blocks})

        tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
        if not tool_uses:
            return "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()

        results = []
        for block in tool_uses:
            output = _execute_tool(block["name"], block.get("input", {}))
            results.append({
                "type": "tool_result",
                "tool_use_id": block["id"],
                "content": json.dumps(output, default=str),
            })
        messages.append({"role": "user", "content": results})

    return "The assistant reached the tool-call limit before completing the request."


def run_assistant(user_message: str, max_tool_rounds: int = 20) -> str:
    """Send a request to the configured LLM, executing any tool calls it makes."""
    provider = os.getenv("LLM_PROVIDER", "").lower()
    if not provider:
        if os.getenv("GROQ_API_KEY"):
            provider = "groq"
        elif os.getenv("ANTHROPIC_API_KEY"):
            provider = "anthropic"
        else:
            provider = "openai"

    if provider == "groq":
        return _run_openai_compatible(
            user_message, max_tool_rounds,
            api_key=os.getenv("GROQ_API_KEY", ""),
            base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
            model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
            key_name="GROQ_API_KEY",
        )
    if provider == "openai":
        return _run_openai_compatible(
            user_message, max_tool_rounds,
            api_key=os.getenv("OPENAI_API_KEY", ""),
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            key_name="OPENAI_API_KEY",
        )
    if provider == "anthropic":
        return _run_anthropic(user_message, max_tool_rounds)
    raise RuntimeError(f"Unknown LLM_PROVIDER '{provider}'. Use 'groq', 'openai' or 'anthropic'.")


if __name__ == "__main__":
    query = input("Ask about files: ").strip()
    if query:
        try:
            print(run_assistant(query))
        except RuntimeError as exc:
            print(f"Error: {exc}")
