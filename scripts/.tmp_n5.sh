/opt/marketmind/mia/.venv/bin/python - <<PY
import importlib
for m in ["pyarrow","polars","duckdb","numba","hypothesis","coverage","freezegun","numpy","pandas","scipy"]:
    try:
        importlib.import_module(m); print(m,"OK")
    except Exception as e: print(m,"MISSING")
PY
cd /tmp/N/base/mia && /opt/marketmind/mia/.venv/bin/python -m pytest signal_engine/tests -q -p no:cacheprovider -rs -W ignore 2>&1 | tail -40
