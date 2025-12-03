import streamlit as st
import pandas as pd
import io
import json
import re

st.set_page_config(page_title="CSV Merger", layout="wide")

st.title("CSV Merger — Streamlit frontend")
st.write("Upload multiple CSV files, apply optional replacements, and download a single merged CSV.")

# Sidebar options
with st.sidebar:
    st.header("Options")
    union_headers = st.checkbox("Union headers (keep all columns)", value=False)
    case_insensitive = st.checkbox("Case-insensitive replacements", value=False)
    preview_rows = st.number_input("Preview rows per file / merged", min_value=1, max_value=1000, value=5, step=1)
    st.markdown("---")
    st.markdown("Replacements format:\n- JSON object: `{\"old\":\"new\", \"foo\":\"bar\"}`\n- Or `old=new` one per line.\n- To delete text: `removeMe=`")

# File uploader
uploaded_files = st.file_uploader("Choose CSV files (multiple)", type=["csv"], accept_multiple_files=True)

# Replacements input
repl_input = st.text_area("Dynamic replacements (JSON or key=value lines)", height=140, placeholder='foo=bar\nOld Value=new value\n{"hello":"Hi"}')

out_filename = st.text_input("Output filename", value="merged.csv")

# Helper: parse replacements
def parse_replacements(text: str):
    if not text or not text.strip():
        return None
    text = text.strip()
    # Try JSON
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return {str(k): ("" if v is None else str(v)) for k, v in parsed.items()}
    except Exception:
        pass
    # fallback parse lines old=new
    replacements = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            replacements[k.strip()] = v.strip()
        else:
            replacements[line] = ""
    return replacements if replacements else None

replacements = parse_replacements(repl_input)

# Load and preview uploaded files
st.subheader("Uploaded files & previews")
if uploaded_files:
    cols = st.columns(3)
    file_dfs = []
    for i, f in enumerate(uploaded_files):
        # read into DataFrame
        try:
            df = pd.read_csv(f)
        except Exception as e:
            st.error(f"Error reading {getattr(f,'name', 'file')}: {e}")
            continue
        file_dfs.append((getattr(f, "name", f"file{i}"), df))
        with cols[i % 3]:
            st.markdown(f"**{getattr(f,'name','file')}**")
            st.text(f"Rows: {len(df):,} — Columns: {len(df.columns)}")
            # show preview
            st.dataframe(df.head(preview_rows), use_container_width=True)
else:
    st.info("No files uploaded yet. Use the file uploader above.")

# Merge logic
def merge_dataframes(dfs: list[tuple], union: bool):
    """
    dfs: list of (name, df)
    return merged DataFrame
    """
    if not dfs:
        return pd.DataFrame()
    only_dfs = [df for _, df in dfs]
    if union:
        # maintain order of first appearance
        all_cols = []
        for df in only_dfs:
            for c in df.columns:
                if c not in all_cols:
                    all_cols.append(c)
        reindexed = [df.reindex(columns=all_cols) for df in only_dfs]
        combined = pd.concat(reindexed, ignore_index=True, sort=False)
    else:
        first_cols = only_dfs[0].columns.tolist()
        reindexed = [df.reindex(columns=first_cols) for df in only_dfs]
        combined = pd.concat(reindexed, ignore_index=True, sort=False)
    return combined

# Replacement logic
def apply_replacements(df: pd.DataFrame, replacements: dict, case_insensitive: bool):
    if replacements is None or df.empty:
        return df, {}
    rep_items = {str(k): ("" if v is None else str(v)) for k, v in replacements.items()}
    text_cols = df.select_dtypes(include=["object"]).columns.tolist()
    counts = {k: 0 for k in rep_items.keys()}

    if case_insensitive:
        # apply with re.sub (escape patterns), count with re.findall
        for col in text_cols:
            def apply_all_cell(val):
                if pd.isna(val):
                    return val
                s = str(val)
                for old, new in rep_items.items():
                    pattern = re.escape(old)
                    # count occurrences (case-insensitive)
                    found = re.findall(pattern, s, flags=re.IGNORECASE)
                    if found:
                        counts[old] += len(found)
                    try:
                        s = re.sub(pattern, new, s, flags=re.IGNORECASE)
                    except re.error:
                        s = s.replace(old, new)
                return s
            df[col] = df[col].apply(apply_all_cell)
    else:
        # vectorized replace (case sensitive)
        for col in text_cols:
            col_series = df[col].astype("string")
            for old, new in rep_items.items():
                # count occurrences
                occurrences = col_series.str.count(re.escape(old))
                cnt = int(occurrences.sum(skipna=True))
                if cnt:
                    counts[old] += cnt
                col_series = col_series.str.replace(old, new, regex=False)
            df[col] = col_series

    return df, counts

# Merge & action buttons
st.subheader("Merge & Download")
col1, col2, col3 = st.columns([1,1,1])

with col1:
    merge_btn = st.button("Merge (preview only)")
with col2:
    merge_and_download_btn = st.button("Merge & Download")
with col3:
    clear_btn = st.button("Clear inputs")

if clear_btn:
    # Clearing requires reloading page state; tell user how
    st.experimental_rerun()

merged_df = None
replacement_stats = {}

if (merge_btn or merge_and_download_btn) and uploaded_files:
    merged_df = merge_dataframes(file_dfs, union_headers)
    # apply replacements
    if replacements:
        merged_df, replacement_stats = apply_replacements(merged_df, replacements, case_insensitive)
    else:
        replacement_stats = {}
    # fill NaN
    merged_df = merged_df.fillna("")

    st.success(f"Merged {len(file_dfs)} files into {len(merged_df):,} rows × {len(merged_df.columns)} columns.")
    if replacement_stats:
        st.info("Replacements applied: " + ", ".join([f"{k} → {v} ({replacement_stats.get(k,0)} occurrences)" for k, v in replacements.items()]))

    st.subheader("Merged Preview (first rows)")
    st.dataframe(merged_df.head(preview_rows), use_container_width=True)

    # show download button if requested
    csv_buffer = io.StringIO()
    merged_df.to_csv(csv_buffer, index=False)
    csv_bytes = csv_buffer.getvalue().encode("utf-8")

    if merge_and_download_btn:
        # Provide Streamlit download button
        st.download_button(label="Download merged CSV",
                           data=csv_bytes,
                           file_name=(out_filename if out_filename else "merged.csv"),
                           mime="text/csv")
    else:
        st.write("Click **Merge & Download** to download the merged CSV file.")
elif not uploaded_files:
    st.info("Upload files to enable merging.")
else:
    st.write("Use the buttons above to merge and optionally download.")
