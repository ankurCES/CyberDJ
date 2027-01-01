PY=.venv/bin/python
QE=env -u QT_PLUGIN_PATH -u QML2_IMPORT_PATH

.PHONY: test ui ui-llm demo analyze generate build-walzer

test:
	$(PY) -m pytest -q

# the auto DJ, in your browser
ui:
	$(PY) -m app.studio.server

# the earlier LLM song writer (Qt, three.js, Walzer)
ui-llm:
	$(QE) $(PY) -m app.ui.app

demo:
	$(PY) -m app.tools.render_demo --out cyberdj_demo.wav

analyze:
	$(PY) -m app.tools.analyze $(FILE) --learn

generate:
	$(PY) -m app.tools.generate --mode $(MODE) --text "$(TEXT)" --out cyberdj-out

# one-time: build the Walzer native cdylib (+ parser) inside third_party/walzer
build-walzer:
	cd third_party/walzer && npm ci && cargo build --release -p walzer
