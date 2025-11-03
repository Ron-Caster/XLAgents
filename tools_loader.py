"""Simple loader that reads tool definitions from a spreadsheet (CSV or XLSX)
and dynamically creates Python callables for each tool.

Spreadsheet columns (CSV or Excel):
- name: unique tool name (will be converted to a valid python identifier)
- params: semicolon-separated parameter names (e.g. first_video;second_video;output_video)
- command_template: a Python format string using the param names, e.g.
    python merge_trim_ffmpeg.py merge {first_video} {second_video} {output_video}
- description: (optional) human description

The loader returns a list of callables. Each callable accepts the named parameters
from the params column (strings or numbers) and runs the command via subprocess.

This keeps code minimal for non-technical users: they edit `tools.csv` in Excel
and the Python app automatically exposes those tools.
"""
from __future__ import annotations

import csv
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Callable, List, Dict


def _make_valid_name(name: str) -> str:
    """Return a safe python identifier from arbitrary name."""
    out = []
    for ch in name.strip().replace(" ", "_"):
        if ch.isalnum() or ch == "_":
            out.append(ch)
        else:
            out.append("_")
    candidate = "".join(out)
    if candidate and candidate[0].isdigit():
        candidate = "t_" + candidate
    return candidate or "tool"


def _read_csv(path: Path) -> List[Dict[str, str]]:
    with path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = [r for r in reader]
    return rows


def _read_xlsx(path: Path) -> List[Dict[str, str]]:
    try:
        from openpyxl import load_workbook
    except Exception as e:
        raise RuntimeError("openpyxl is required to read xlsx files; install it or use CSV") from e

    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.rows)
    if not rows:
        return []
    headers = [str(c.value).strip() if c.value is not None else "" for c in rows[0]]
    out = []
    for r in rows[1:]:
        entry = {}
        for h, cell in zip(headers, r):
            entry[h] = "" if cell.value is None else str(cell.value)
        out.append(entry)
    return out


def _create_tool_func(name: str, params: List[str], template: str, description: str = "") -> Callable:
    """Dynamically create a tool function with the given parameters.

    The returned function will format the `template` using the provided params
    and run it as a subprocess (using shlex.split). It returns the subprocess
    stdout (or the command string if no stdout).
    """
    pyname = _make_valid_name(name)
    params_sig = ", ".join(f"{p}: object" for p in params)

    # Build function source
    func_src_lines = [f"def {pyname}({params_sig}):"]
    func_src_lines.append(f"    \"\"\"{description}\"\"\"")
    func_src_lines.append("    # prepare mapping for formatting")
    func_src_lines.append("    mapping = {}")
    for p in params:
        func_src_lines.append("    mapping['%s'] = %s" % (p, p))
    # Build command (template may reference params). Embed the template as a literal
    # without using f-strings at code-generation time to avoid evaluating braces.
    safe_template = template.replace("'''", "\\'\\'\\'")
    func_src_lines.append("    cmd = '''" + safe_template + "'''.format_map(mapping)")
    func_src_lines.append("    # If command is empty, return an informative message")
    func_src_lines.append("    if not cmd:")
    func_src_lines.append("        return 'empty command'")
    func_src_lines.append("    # split safely and run")
    func_src_lines.append("    args = shlex.split(cmd)")
    func_src_lines.append("    try:")
    func_src_lines.append("        proc = subprocess.run(args, capture_output=True, text=True, check=True)")
    func_src_lines.append("    except subprocess.CalledProcessError as e:")
    func_src_lines.append("        # return both exit code and stderr to help non-technical users debug")
    func_src_lines.append("        return f'ERROR (exit {e.returncode}): {e.stderr}\nCommand: {cmd}'")
    func_src_lines.append("    # prefer stdout if available, otherwise return the command executed")
    func_src_lines.append("    return proc.stdout if proc.stdout else cmd")

    func_src = "\n".join(func_src_lines)

    namespace: Dict[str, object] = {"subprocess": subprocess, "shlex": shlex}
    # Execute the function source to get the function object
    try:
        exec(func_src, namespace)
    except Exception as e:
        raise RuntimeError(f"Failed to create tool function {name}: {e}\nSource:\n{func_src}") from e

    fn = namespace[pyname]
    fn.__doc__ = description or fn.__doc__
    fn.__name__ = pyname
    return fn


def load_tools_from_sheet(path: str) -> List[Callable]:
    """Load tools defined in CSV or XLSX and return a list of callables.

    Example CSV columns: name, params, command_template, description
    params are semicolon-separated.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Tools file not found: {path}")

    if p.suffix.lower() == ".csv":
        rows = _read_csv(p)
    else:
        rows = _read_xlsx(p)

    tools: List[Callable] = []
    # Backwards-compatible: if CSV defines command_template we keep old behavior.
    # But for simpler non-technical usage we also support rows with 'triggers' and 'response'.
    for r in rows:
        name = (r.get("name") or r.get("tool_name") or "tool").strip()
        # prefer simple mode: triggers + response
        triggers_raw = (r.get("triggers") or "").strip()
        response = (r.get("response") or "").strip()
        if triggers_raw and response:
            # Create a simple tool that checks for any trigger substring in input_text
            triggers = [t.strip() for t in triggers_raw.split(";") if t.strip()]
            # create function source that accepts input_text
            pyname = _make_valid_name(name)
            func_lines = [f"def {pyname}(input_text: object):"]
            func_lines.append(f"    \"\"\"Auto-generated simple tool: returns response when any trigger matches.\"\"\"")
            func_lines.append("    text = '' if input_text is None else str(input_text).lower()")
            func_lines.append("    # check triggers (case-insensitive substring)")
            
            # Special handling for __FALLBACK__ trigger - always return response
            is_fallback = any(t.upper() == "__FALLBACK__" for t in triggers)
            if is_fallback:
                func_lines.append("    # This is a fallback tool - always return the response")
                func_lines.append("    return '''" + response.replace("'''", "\\'\\'\\'") + "'''")
            else:
                for t in triggers:
                    safe_t = t.replace("'", "\\'")
                    func_lines.append("    if '" + safe_t.lower() + "' in text:")
                    func_lines.append("        return '''" + response.replace("'''", "\\'\\'\\'") + "'''")
                func_lines.append("    return ''")
            func_src = "\n".join(func_lines)
            namespace: Dict[str, object] = {}
            try:
                exec(func_src, namespace)
            except Exception as e:
                raise RuntimeError(f"Failed to create simple tool {name}: {e}\nSource:\n{func_src}") from e
            fn = namespace[pyname]
            fn.__doc__ = f"Simple tool from spreadsheet. Triggers: {triggers_raw}."
            fn.__name__ = pyname
            tools.append(fn)
            continue

        # Fallback to legacy command-template behavior
        params_raw = (r.get("params") or "").strip()
        template = (r.get("command_template") or r.get("command") or "").strip()
        desc = (r.get("description") or "").strip()
        params = [p.strip() for p in params_raw.split(";") if p.strip()]
        if not name or not template:
            # skip invalid rows
            continue
        fn = _create_tool_func(name, params, template, desc)
        tools.append(fn)

    return tools


if __name__ == "__main__":
    print("Tools loader test: reading tools.csv")
    try:
        t = load_tools_from_sheet("tools.csv")
        print("Loaded tools:", [fn.__name__ for fn in t])
    except Exception as e:
        print("Error:", e, file=sys.stderr)
