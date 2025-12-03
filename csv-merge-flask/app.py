from flask import Flask, request, Response, jsonify, send_from_directory
import pandas as pd
import io
import os
import json
import re

app = Flask(__name__)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


def merge_with_pandas(
    files,
    union_headers: bool = False,
    replacements: dict | None = None,
    case_insensitive: bool = False,
):
    """
    Merge uploaded CSVs into a single DataFrame.
    - union_headers: if True, keep union of all columns; else align to first file's columns
    - replacements: dict old->new to replace in text columns
    - case_insensitive: perform case-insensitive replacements
    """
    dfs = []
    for f in files:
        try:
            # pandas can read from FileStorage directly
            df = pd.read_csv(f)
        except pd.errors.EmptyDataError:
            continue
        except Exception as e:
            raise ValueError(f"Error reading file '{getattr(f, 'filename', 'unknown')}': {e}")
        dfs.append(df)

    if not dfs:
        return pd.DataFrame()

    if union_headers:
        # keep column order by first appearance across files
        all_cols = []
        for df in dfs:
            for c in df.columns:
                if c not in all_cols:
                    all_cols.append(c)
        dfs = [df.reindex(columns=all_cols) for df in dfs]
        combined = pd.concat(dfs, ignore_index=True, sort=False)
    else:
        first_cols = dfs[0].columns.tolist()
        dfs = [df.reindex(columns=first_cols) for df in dfs]
        combined = pd.concat(dfs, ignore_index=True, sort=False)

    # Apply replacements on text/object columns
    if replacements:
        rep_items = {str(k): ("" if v is None else str(v)) for k, v in replacements.items()}
        text_cols = combined.select_dtypes(include=["object"]).columns.tolist()

        if case_insensitive:
            # Use re.sub with IGNORECASE; re.escape to treat patterns literally
            for col in text_cols:
                # Convert to pandas string dtype for safer operations
                col_series = combined[col].astype("string")
                def apply_all(s):
                    if s is None or pd.isna(s):
                        return s
                    out = s
                    for old, new in rep_items.items():
                        try:
                            out = re.sub(re.escape(old), new, out, flags=re.IGNORECASE)
                        except re.error:
                            out = out.replace(old, new)
                    return out
                combined[col] = col_series.apply(lambda v: apply_all(v) if pd.notna(v) else v)
        else:
            # Case-sensitive, efficient vectorized replace
            for col in text_cols:
                col_series = combined[col].astype("string")
                for old, new in rep_items.items():
                    col_series = col_series.str.replace(old, new, regex=False)
                combined[col] = col_series

    # Fill NaN with empty string to make CSV tidy
    combined = combined.fillna("")

    return combined


@app.route("/")
def serve_index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/download-merge", methods=["POST"])
def download_merge():
    files = request.files.getlist("files")
    if not files:
        return jsonify({"error": "no files uploaded (use form field 'files')"}), 400

    union = request.args.get("union", "false").lower() in ("1", "true", "yes")

    # Parse replacements (optional) — JSON or key=value lines
    replacements_raw = request.form.get("replacements")
    replacements = None
    case_insensitive = request.form.get("case_insensitive", "false").lower() in ("1", "true", "yes")

    if replacements_raw:
        try:
            parsed = json.loads(replacements_raw)
            if isinstance(parsed, dict):
                replacements = parsed
            else:
                raise ValueError("replacements must be a JSON object mapping old->new")
        except Exception:
            # fallback to parsing lines: old=new
            replacements = {}
            for line in replacements_raw.splitlines():
                line = line.strip()
                if not line:
                    continue
                if "=" in line:
                    k, v = line.split("=", 1)
                    replacements[k.strip()] = v.strip()
                else:
                    # single token -> delete occurrences
                    replacements[line] = ""

    try:
        result = merge_with_pandas(files, union_headers=union, replacements=replacements, case_insensitive=case_insensitive)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    if result.empty:
        return jsonify({"error": "no CSV data found"}), 400

    buffer = io.StringIO()
    result.to_csv(buffer, index=False)
    csv_bytes = buffer.getvalue().encode("utf-8")

    return Response(
        csv_bytes,
        mimetype="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename=merged.csv",
            "Content-Type": "text/csv",
            "Content-Length": str(len(csv_bytes)),
        },
    )


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
