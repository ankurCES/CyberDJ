PY=.venv/bin/python
QE=env -u QT_PLUGIN_PATH -u QML2_IMPORT_PATH

.PHONY: test ui demo analyze generate clean-ui-env

test:
	$(PY) -m pytest -q

ui:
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
