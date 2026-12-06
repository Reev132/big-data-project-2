"""
t5_app.py — kept for backwards compatibility.

The Task 5 web app now lives in app.py (the assignment specifies
`streamlit run app.py`). Running this file simply executes app.py.
"""
import runpy

runpy.run_path("app.py", run_name="__main__")
