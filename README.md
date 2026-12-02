# LLM File Assistant

A small file-system assistant that lets an LLM (Google Gemini) read, list, search and write resume files through **function calling / tool use**.

## Project structure

```
fs_tools.py            # Part A – the four file tools
llm_file_assistant.py  # Part B – Gemini tool-calling loop
requirements.txt       # pypdf, python-docx, python-dotenv
.env.example           # copy to .env and add your key
resumes/               # 8 dummy resumes (4 PDF, 2 DOCX, 2 TXT)
```

## Setup

Create the virtual environment:

```shell
python -m venv venv
```

Activate it using the command for your shell:

```bash
source venv/bin/activate
```

```powershell
.\venv\Scripts\Activate.ps1
```

If PowerShell blocks the activation script, allow it only for the current
PowerShell session, then activate:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

This does not change the policy permanently. Alternatively, in Command Prompt
use `venv\Scripts\activate.bat`. To skip activation in PowerShell, invoke the
environment's Python directly:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe llm_file_assistant.py
```

If you activated the environment, install dependencies and copy the
environment file:

```shell
pip install -r requirements.txt
```

On Windows, use `copy .env.example .env` in Command Prompt or PowerShell.

Edit `.env`:

```
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=<a Gemini model name available to your key>
```

Get a key at https://aistudio.google.com/apikey. The file must be named exactly `.env` (leading dot) and sit next to `llm_file_assistant.py`. Never commit it.

## Usage

```bash
python llm_file_assistant.py
Ask about files: Find resumes in the resumes folder that mention Python
```

Example queries:

- `Read all resumes in the resumes folder`
- `Find resumes mentioning Python experience`
- `Create a summary file for resumes/resume_john_doe.pdf in summaries/john_doe_summary.txt`

Use the tools directly without an LLM:

```python
from fs_tools import list_files, read_file, search_in_file, write_file

list_files("resumes", ".pdf")
read_file("resumes/resume_john_doe.pdf")
search_in_file("resumes/resume_david_kim.txt", "python")
write_file("summaries/test.txt", "hello")
```

## Tools (`fs_tools.py`)

| Tool | Signature | Returns |
|---|---|---|
| `read_file` | `(filepath)` | `{success, content, metadata, error}`; supports PDF, DOCX, TXT/MD/other text |
| `list_files` | `(directory, extension=None)` | list of `{name, filepath, extension, size, modified}`, recursive, sorted by name |
| `write_file` | `(filepath, content)` | `{success, filepath, metadata, error}`; creates parent directories |
| `search_in_file` | `(filepath, keyword)` | `{success, matches[{index, context}], count, error}`; case-insensitive, 80 chars of context each side |

All tools catch exceptions and return `success: False` with an `error` message instead of raising.

## How the LLM integration works

1. The tools are described to Gemini as `functionDeclarations`.
2. The user's message is sent to the `generateContent` endpoint.
3. If the model returns `functionCall` parts, the matching Python function runs and the output is sent back as a `functionResponse`.
4. The loop repeats (max 8 rounds) until the model answers in plain text.

The system prompt tells the model to report tool failures and to claim a file was written only when `write_file` returns `success=true`. Requests retry up to 3 times on HTTP 429/503 and on network errors.

## Known limitations

- Scanned (image-only) PDFs have no extractable text; OCR is not included.
- DOCX extraction reads paragraphs only, not tables, headers or footers.
- `write_file` can write anywhere the process has permission. For real use, restrict it to a base directory.
- Large files are sent to the model in full, so very long documents may hit context limits.

## Sample data

All resumes in `resumes/` are fictional. Some mention Python as a primary skill (John, Priya, Carlos, David, Sara), one only as a secondary skill (Emily), and one not at all (Olivia, Michael), so keyword-search queries have varied results.
