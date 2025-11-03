# Spreadsheet-driven tools for AI agents

Overview
--------
This small project demonstrates how non-technical users can define tools in an Excel-compatible spreadsheet (`tools.csv` or `tools.xlsx`) and have the Python app expose those tools to an LLM tool-calling flow.

How it works
------------
- Edit `tools.csv` in Excel. Each row defines a tool with a `name`, `params` (semicolon-separated), and a `command_template`.
- `tools_loader.py` reads the sheet and dynamically creates Python functions that run the provided command.
- `test.py` loads those tools and binds them to your model.

Quick start
-----------
1. (Optional) Install requirements:

```powershell
python -m pip install -r requirements.txt
```

2. Open `tools.csv` in Excel and edit or add rows.

3. Run the app:

```powershell
python test.py
```

Notes
-----
- For simplicity the command template is formatted with Python's `.format_map(mapping)` where mapping keys are the parameter names.
- If your command needs an optional flag (like `--reencode`) you can include logic in the template by writing multiple templates or include the flag in the template and provide a boolean string param (e.g., `--reencode` when set).
- The loader also supports `.xlsx` files if `openpyxl` is installed.

Security
--------
This runs shell commands created from spreadsheet input. Do not use with untrusted users or in an environment where arbitrary commands could be dangerous.
