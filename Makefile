PYTHON := .venv/bin/python

.PHONY: refresh download test app verify

download:
	$(PYTHON) src/download_data.py

refresh:
	$(PYTHON) refresh.py

verify:
	$(PYTHON) -m src.security verify

test:
	$(PYTHON) -m pytest -v

app:
	.venv/bin/streamlit run app/dashboard.py --server.address localhost
