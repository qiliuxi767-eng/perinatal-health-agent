"""Run from the project root with .venv/bin/python -m streamlit run streamlit_app.py."""
from html import escape
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
st.set_page_config(page_title="Perinatal Atlas", layout="centered")

# Derive foreground and surfaces from the current Streamlit theme.
st.markdown("""
<style>
.stApp {
  --display:"Avenir Next",Avenir,"Trebuchet MS","Segoe UI",system-ui,sans-serif;
  --body:-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;
  --line:color-mix(in srgb,currentColor 22%,transparent);
  --wash:color-mix(in srgb,currentColor 5%,transparent);
  --tint:color-mix(in srgb,#21ae95 13%,transparent);
}
.stApp .block-container {max-width:900px;padding:4.5rem clamp(1.2rem,4vw,3rem) 4rem}
.brand,.atlas-note,.atlas-results,.atlas-sql,.mode-name {font-family:var(--body);color:inherit}
.brand {display:flex;align-items:center;gap:10px;font-size:15px;font-weight:650;margin-bottom:20px}
.brand i {width:22px;height:22px;border-radius:50%;background:conic-gradient(#81d5bc 25%,#0a8676 25%)}
.brand span {margin-left:auto;font-size:12px;letter-spacing:.09em}
.atlas-title,.atlas-section {
  font-family:var(--display)!important;font-weight:600!important;
  letter-spacing:-.032em!important;color:inherit!important;line-height:1.2!important;
}
.atlas-title {font-size:clamp(34px,5vw,48px)!important;margin:0 0 10px!important;padding:0!important}
.atlas-section {font-size:25px!important;margin:30px 0 14px!important;padding:0!important}
.atlas-note {font-size:15px;line-height:1.6}
.mode-name {font-weight:650;font-size:16px;display:flex;align-items:center;gap:9px;margin-bottom:4px}
.mode-name:before {content:"";height:9px;width:9px;background:#1ba28a;border-radius:50%}
.stApp .st-key-mode_bar {margin-top:22px;padding:18px 20px;background:var(--tint);border-radius:16px}
.stApp .st-key-mode_bar button,.stApp [data-testid="stFormSubmitButton"] button {
  background:#08695f!important;border:1px solid #379588!important;
  color:white!important;border-radius:12px;padding:10px 18px;min-height:46px;
}
.stApp .st-key-mode_bar button p,.stApp [data-testid="stFormSubmitButton"] button p {
  font:600 15px var(--body)!important;color:white!important;
}
.stApp .st-key-mode_bar button:hover,.stApp [data-testid="stFormSubmitButton"] button:hover {background:#045148!important}
.stApp button:focus-visible,.atlas-sql summary:focus-visible {outline:3px solid #39ae99;outline-offset:3px}
.atlas-results {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(200px,100%),1fr));gap:16px;margin-bottom:20px}
.atlas-stat {background:var(--wash);border:1px solid var(--line);border-radius:15px;padding:23px 20px}
.atlas-stat.rate {background:var(--tint);border-color:#359a88}
.field {font-size:14px;font-weight:550}
.value {font:650 32px/1.3 var(--display);font-variant-numeric:tabular-nums;letter-spacing:-.025em;margin-top:10px}
.atlas-sql {border-radius:14px;border:1px solid var(--line);overflow:hidden}
.atlas-sql summary {cursor:pointer;list-style:none;display:flex;align-items:center;
  justify-content:space-between;padding:16px 20px;font-weight:600;background:var(--wash);color:inherit}
.atlas-sql summary::-webkit-details-marker {display:none}
.atlas-sql summary:after {content:"+";font:500 22px var(--body)}
.atlas-sql[open] summary:after {content:"−"}
.atlas-sql summary:hover,.atlas-sql summary:focus-visible {background:var(--tint)}
.atlas-sql .sql-body {white-space:pre-wrap;overflow-wrap:anywhere;background:transparent!important;
  color:inherit!important;font:14px/1.7 ui-monospace,Menlo,monospace;margin:0;padding:18px 20px}
.stApp hr {margin:1.8rem 0 .8rem}
@media(max-width:600px){.stApp .st-key-mode_bar {padding:16px}.atlas-section {margin-top:20px!important}}
</style>
<div class="brand"><i></i>Perinatal Atlas<span>US &nbsp; / &nbsp; 2025</span></div>
""", unsafe_allow_html=True)


def section(title):
    st.markdown(f'<h2 class="atlas-section">{escape(title)}</h2>', unsafe_allow_html=True)


def reference_sql(sql):
    # The disclosure and its text always share the surrounding theme.
    for word in ("FROM", "WHERE", "AND", "GROUP BY", "WHEN"):
        sql = sql.replace(f" {word} ", f"\n{word} ")
    st.markdown('<details class="atlas-sql"><summary>Reference SQL</summary>'
                f'<div class="sql-body">{escape(sql)}</div></details>', unsafe_allow_html=True)


def note(text):
    st.markdown(f'<div class="atlas-note">{escape(text)}</div>', unsafe_allow_html=True)


def show_metrics(values):
    names = {"births": "Births", "total_births": "Eligible births",
             "lbw_births": "Low birth weight births", "lbw_percentage": "Prevalence",
             "age_group": "Maternal age group"}
    cards = []
    for field, value in values.items():
        label = names.get(field, field.replace("_", " ").capitalize())
        rate = field == "lbw_percentage"
        if rate:
            display = f"{value:.3f}%"
        elif isinstance(value, int):
            display = f"{value:,}"
        else:
            display = str(value)
        style = "atlas-stat rate" if rate else "atlas-stat"
        cards.append(f'<div class="{style}"><div class="field">{escape(label)}</div>'
                     f'<div class="value">{escape(display)}</div></div>')
    st.markdown('<div class="atlas-results">' + "".join(cards) + '</div>', unsafe_allow_html=True)


st.markdown('<h1 class="atlas-title">Ask the birth data</h1>', unsafe_allow_html=True)
note("Explore 3,619,990 U.S. live births recorded by NCHS in 2025.")
cases = json.loads((ROOT / "questions/test_cases.json").read_text())


def run_live(question):
    """Use the existing agent and keep a copy of tool calls for the result panel."""
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    folder = os.getenv("NATALITY_PARQUET_DIR")
    if not os.getenv("OPENAI_API_KEY") or not folder or not Path(folder).is_dir():
        st.error("Check OPENAI_API_KEY and NATALITY_PARQUET_DIR in your local .env.")
        st.stop()

    from agent import run_agent, connect_database, OpenAI
    trace = []

    def create(**kwargs):
        # Each model turn includes the preceding tool calls and their outputs.
        trace[:] = list(kwargs["input"])
        return client.responses.create(**kwargs)

    with OpenAI(timeout=60, max_retries=0) as client:
        connection = connect_database(Path(folder))
        try:
            observed = SimpleNamespace(responses=SimpleNamespace(create=create))
            result = run_agent(question, observed, connection, os.getenv("OPENAI_MODEL", "gpt-6-luna"))
        finally:
            connection.close()

    calls = {item.call_id: item for item in trace if getattr(item, "type", "") == "function_call"}
    steps = [(calls[item["call_id"]], json.loads(item["output"])) for item in trace
             if isinstance(item, dict) and item.get("type") == "function_call_output"]
    return question, result, steps


def show_result(question, result, steps):
    section("Results")
    st.text(question)
    st.markdown(result["answer"], unsafe_allow_html=False)
    if not any(call.name == "query_sql" and data.get("ok") for call, data in steps):
        st.warning("No successful SQL query. Numerical claims are unverified.")
    for i, (call, data) in enumerate(steps, 1):
        with st.expander(f"{i}. {call.name}", expanded=call.name == "query_sql"):
            if call.name != "query_sql" or not data.get("ok"):
                st.json(data)
                continue
            st.code(json.loads(call.arguments)["sql"], language="sql")
            cols, rows = data["columns"], data["rows"]
            st.dataframe([dict(zip(cols, row)) for row in rows])
            if data.get("suppressed_small_groups"):
                note("Small groups suppressed.")
            if len(rows) > 1:
                choices = [j for j in range(1, len(cols))
                           if all(isinstance(row[j], (int, float)) for row in rows)]
                if choices:
                    j = st.selectbox("Plot by " + cols[0], choices,
                                     format_func=lambda n: cols[n], key=f"{i}-{cols}")
                    chart = {cols[0]: [str(r[0]) for r in rows], cols[j]: [r[j] for r in rows]}
                    st.bar_chart(chart, x=cols[0], y=cols[j], color="#199b88")


def report_error(exc):
    # Never print raw API errors, credentials or local paths.
    if getattr(exc, "status_code", None) == 429:
        code = getattr(exc, "code", "") or ""
        if code == "insufficient_quota":
            st.error("API quota unavailable. Check the organization's billing and credits.")
        elif code.endswith("spend_limit_exceeded"):
            st.error("Spending limit reached. Check usage and the key, project or organization limits.")
        elif code in ("rate_limit_exceeded", "slow_down"):
            st.error("Request or token rate limit reached. Wait before trying again.")
        else:
            st.error("API 429. Check quota, spending limits and request limits.")
    else:
        st.error(f"Analysis failed ({type(exc).__name__}). Check project dependencies, data and model access.")


def switch_mode():
    st.session_state.live = not st.session_state.live


st.session_state.setdefault("live", False)
st.session_state.setdefault("selected", 2)
live = st.session_state.live
with st.container(key="mode_bar"):
    info, action = st.columns([2.1, 1], vertical_alignment="center")
    with info:
        label = "Live Agent" if live else "Reference Mode"
        st.markdown(f'<div class="mode-name">{label}</div>', unsafe_allow_html=True)
        note("Run a new query using API credits." if live else "Explore saved results without using API credits.")
    with action:
        st.button("← Reference Mode" if live else "Live Agent →", on_click=switch_mode,
                  width="stretch", key="change_mode")

section("Research question")
if not live:
    index = st.selectbox("Research question", range(len(cases)), index=st.session_state.selected, key="reference_picker",
                         format_func=lambda i: cases[i]["question"], label_visibility="collapsed")
    st.session_state.selected = index
    case = cases[index]
    section("Results")
    show_metrics(case["expected"])
    reference_sql(case["sql"])
else:
    note("Questions, SQL and aggregate results go to OpenAI. Do not enter personal information.")
    with st.form("ask", border=False):
        question = st.text_area("Research question", cases[st.session_state.selected]["question"],
                                height=132, max_chars=600, label_visibility="collapsed")
        submit = st.form_submit_button("Run analysis", type="primary")
    if submit:
        if not question.strip():
            st.warning("Enter a research question.")
            st.stop()
        try:
            with st.spinner("Analyzing local birth records…"):
                st.session_state.last = run_live(question.strip())
        except Exception as exc:
            report_error(exc)
            st.stop()
    if "last" in st.session_state:
        show_result(*st.session_state.last)

st.divider()
note("NCHS Natality 2025  ·  Descriptive statistics only")
