# -*- coding: utf-8 -*-  # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# test_pwa_exporter.py --- GUI tests for the PWA web app exporter plug-in.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  01/01/27
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

"""GUI test: the PWA exporter parses AI answers, builds the package and runs the server.

Usage:
    python test_pwa_exporter.py --autoclose
"""

import builtins
import importlib.util
import json
import os
import py_compile
import shutil
import struct
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

PLUGIN_DIR = os.path.join(
	os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
	"devsimpy",
	"plugins",
)

if PLUGIN_DIR not in sys.path:
	sys.path.insert(0, PLUGIN_DIR)

### the plug-in must not read (nor write) the settings of the user
CONFIG_DIR = tempfile.mkdtemp(prefix="pwa_exporter_test_")
os.environ["PWA_EXPORTER_CONFIG"] = os.path.join(CONFIG_DIR, "pwa_exporter.cfg")

### ApplicationController appends devsimpy/ to sys.path and updates builtins
from ApplicationController import TestApp

import wx

import Menu
import pwa_exporter as pe
from PluginManager import PluginManager

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE_YAML = os.path.join(PROJECT_DIR, "examples", "model0", "model0.yaml")


def make_http_request(url, payload=None):
	"""Return ``(status, content_type, body)`` for a GET or JSON POST request."""
	data = None
	headers = {}

	if payload is not None:
		data = json.dumps(payload).encode("utf-8")
		headers["Content-Type"] = "application/json"

	request = urllib.request.Request(url, data=data, headers=headers)

	try:
		with urllib.request.urlopen(request, timeout=10) as response:
			return (
				response.status,
				response.headers.get("Content-Type", ""),
				response.read(),
			)
	except urllib.error.HTTPError as error:
		return (error.code, error.headers.get("Content-Type", ""), error.read())


class FakeWebAdapter:
	"""AI adapter returning a fixed set of PWA files."""

	def __init__(self, files=None, error=None):
		self.files = files or AI_WEB_FILES
		self.error = error
		self.ready_called = False
		self.received_prompt = ""
		self.received_system_prompt = ""
		self.instances = 0

	def ensure_ready(self):
		self.ready_called = True
		return True

	def generate_output(
		self,
		prompt="",
		system_prompt="",
		messages_history=None,
		on_token=None,
		stop_event=None,
	):
		self.instances += 1
		self.received_prompt = prompt
		self.received_system_prompt = system_prompt

		if self.error is not None:
			raise self.error

		if on_token is not None:
			on_token("fake-token")

		return json.dumps(self.files)


AI_WEB_FILES = {
	"index.html": (
		"<!doctype html><html lang=\"en\"><head><title>Fake PWA</title>"
		"<link rel=\"manifest\" href=\"/manifest.webmanifest\"></head>"
		"<body><h1>Fake PWA</h1></body></html>"
	),
	"styles.css": "body{background:#123456;color:#fff}",
	"app.js": "fetch(\"/api/model\");",
	"manifest.webmanifest": json.dumps(pe.DEFAULT_MANIFEST),
	"service-worker.js": "self.addEventListener(\"fetch\", function () {});",
}


class FakeNotebook:
	"""Notebook stand-in for the diagram menu bindings."""

	def __getattr__(self, name):
		return lambda *args, **kwargs: None


class FakeMenuFrame:
	"""Main-window stand-in used to build the main menu bar."""

	def __init__(self):
		self.openFileList = []
		self.perspectives = {}

	def Bind(self, *args, **kwargs):
		pass

	def GetDiagramNotebook(self):
		return FakeNotebook()

	def __getattr__(self, name):
		return lambda *args, **kwargs: None


class BlockingAdapter(FakeWebAdapter):
	"""AI adapter that waits for the stop event before returning its files."""

	def generate_output(
		self,
		prompt="",
		system_prompt="",
		messages_history=None,
		on_token=None,
		stop_event=None,
	):
		self.instances += 1
		self.received_prompt = prompt
		self.received_system_prompt = system_prompt

		for _ in range(1000):
			if stop_event is not None and stop_event.is_set():
				break

			time.sleep(0.005)

		return json.dumps(self.files)


class PWAExporterTestFrame(wx.Frame):
	"""Run the checks of the plug-in and close the test application."""

	def __init__(self):
		wx.Frame.__init__(self, None, wx.NewIdRef(), "PWA exporter test")

		self.failures = []
		self.temp_dir = tempfile.mkdtemp(prefix="pwa_exporter_build_")
		wx.CallAfter(self.run_checks)

	def check(self, label, condition):
		if not condition:
			self.failures.append(label)
			sys.stdout.write(f"FAILED: {label}\n")

	def run_checks(self):
		try:
			self.check_default_files()
			self.check_answer_parser()
			self.check_plugin_config()
			self.check_model_metadata()
			self.check_ai_generation()
			self.check_package_build()
			self.check_menu_hook()
			self.check_menu_dynamic_refresh()
			self.check_exporter_frame()
			self.check_exporter_export_flow()
			self.check_exporter_stop_flow()
			self.check_settings_dialog()

			if self.failures:
				sys.stdout.write(
					f"PWA EXPORTER: {len(self.failures)} check(s) failed\n"
				)
			else:
				sys.stdout.write("PWA EXPORTER: all checks passed\n")
		except Exception as error:
			import traceback

			traceback.print_exc()
			self.failures.append(f"exception: {error}")
		finally:
			shutil.rmtree(CONFIG_DIR, ignore_errors=True)
			shutil.rmtree(self.temp_dir, ignore_errors=True)
			wx.CallAfter(self.Close)

	def check_default_files(self):
		files = pe.default_web_files()

		self.check(
			"default web files",
			set(files) == set(pe.REQUIRED_WEB_FILES),
		)
		self.check(
			"default index",
			"<html" in files["index.html"]
			and "/app.js" in files["index.html"]
			and 'id="ntl"' in files["index.html"],
		)
		self.check(
			"default app API calls",
			"/api/model" in files["app.js"]
			and "/api/simulate" in files["app.js"]
			and "default_ntl" in files["app.js"]
			and "ntl: ntl" in files["app.js"],
		)
		manifest = json.loads(files["manifest.webmanifest"])
		self.check(
			"default manifest",
			manifest["display"] == "standalone"
			and manifest["start_url"] == "/"
			and len(manifest["icons"]) == 2,
		)
		self.check(
			"default service worker",
			"caches.open" in files["service-worker.js"]
			and "/api/" in files["service-worker.js"],
		)

		icon = pe.make_pwa_icon(32)
		self.check("icon PNG signature", icon[:8] == b"\x89PNG\r\n\x1a\n")
		self.check(
			"icon dimensions",
			struct.unpack(">II", icon[16:24]) == (32, 32),
		)

	def check_answer_parser(self):
		answer = json.dumps(
			{
				"web/index.html": "<!doctype html><html><body>AI</body></html>",
				"main.css": "body{color:red}",
				"web/app.js": "console.log(1);",
				"manifest.json": json.dumps(pe.DEFAULT_MANIFEST),
				"sw.js": "self.addEventListener('install', function () {});",
			}
		)
		files = pe.normalize_generated_web_files(answer)
		self.check("json answer: index", "AI" in files["index.html"])
		self.check("json answer: css alias", "red" in files["styles.css"])
		self.check("json answer: app alias", "console.log" in files["app.js"])
		self.check(
			"json answer: manifest alias",
			json.loads(files["manifest.webmanifest"])["display"] == "standalone",
		)
		self.check(
			"json answer: sw alias",
			"self.addEventListener" in files["service-worker.js"],
		)

		fenced = (
			"Here are the files:\n```html\n<h1>Test</h1>\n```\n"
			"```css\nh1{color:red}\n```\n"
			"```js\nfetch('/api/model');\n```\n"
			"```js\nself.addEventListener('install', function () {});\n```\n"
		)
		files = pe.normalize_generated_web_files(fenced)
		self.check("fenced answer: index", "Test" in files["index.html"])
		self.check("fenced answer: css", "red" in files["styles.css"])
		self.check("fenced answer: app", "api/model" in files["app.js"])
		self.check(
			"fenced answer: service worker",
			"self.addEventListener" in files["service-worker.js"],
		)
		self.check(
			"fenced answer: manifest fallback",
			"manifest.webmanifest" in files,
		)

		partial = pe.normalize_generated_web_files(
			{
				"index.html": "<html><head></head><body>partial</body></html>",
				"app.js": "fetch('/api/model');",
				"manifest.webmanifest": json.dumps(
					{"name": "Custom name", "icons": [{"src": "/missing.png"}]}
				),
			}
		)
		partial_manifest = json.loads(partial["manifest.webmanifest"])
		self.check(
			"missing files are filled",
			set(partial) == set(pe.REQUIRED_WEB_FILES) and "partial" in partial["index.html"],
		)
		self.check(
			"manifest link injected",
			'rel="manifest"' in partial["index.html"]
			and 'rel="icon"' in partial["index.html"],
		)
		self.check(
			"service worker registration injected",
			'register("/service-worker.js")' in partial["app.js"],
		)
		self.check(
			"manifest fields and icons guaranteed",
			partial_manifest["name"] == "Custom name"
			and partial_manifest["start_url"] == "/"
			and partial_manifest["display"] == "standalone"
			and sorted(icon["src"] for icon in partial_manifest["icons"])
			== ["/icon-192.png", "/icon-512.png"],
		)

		bad_manifest = pe.normalize_generated_web_files(
			{
				"index.html": "<html></html>",
				"manifest.webmanifest": "not json",
			}
		)
		self.check(
			"invalid manifest is replaced",
			json.loads(bad_manifest["manifest.webmanifest"])["start_url"] == "/",
		)

		try:
			pe.normalize_generated_web_files("no files at all")
		except pe.PWAWebAppError:
			self.check("invalid answer rejected", True)
		else:
			self.check("invalid answer rejected", False)

	def check_plugin_config(self):
		saved = pe.save_plugin_config(
			{
				"port": 9000,
				"default_duration": 15,
				"default_ntl": True,
				"default_kernel": "PyPDEVS",
				"default_format": "Full",
			}
		)
		self.check("config saved", saved)
		config = pe.plugin_config()
		self.check(
			"config values",
			config["port"] == 9000
			and config["default_duration"] == 15
			and config["default_ntl"] is True
			and config["default_kernel"] == "PyPDEVS"
			and config["default_format"] == "Full",
		)

		with open(os.environ["PWA_EXPORTER_CONFIG"], "w", encoding="utf-8") as stream:
			stream.write(
				"port = 80\n"
				"default_duration = 0\n"
				"default_ntl = maybe\n"
				"default_kernel = Unknown\n"
				"default_format = Weird\n"
			)

		clamped = pe.plugin_config()
		self.check(
			"config clamped",
			clamped["port"] == pe.CONFIG_LIMITS["port"][0]
			and clamped["default_duration"] == pe.CONFIG_LIMITS["default_duration"][0]
			and clamped["default_ntl"] is False
			and clamped["default_kernel"] == pe.DEFAULT_KERNEL
			and clamped["default_format"] == pe.DEFAULT_FORMAT,
		)

		pe.save_plugin_config(pe.DEFAULT_PLUGIN_CONFIG)

	def check_model_metadata(self):
		meta = pe.collect_model_metadata(EXAMPLE_YAML)
		labels = [block["label"] for block in meta["blocks"]]

		self.check("metadata name", meta["name"] == "model0")
		self.check("metadata yaml filename", meta["yaml_filename"] == "model0.yaml")
		self.check(
			"metadata blocks",
			"RandomGenerator_1" in labels and "To_Disk_0" in labels,
		)
		self.check(
			"metadata block args",
			any("maxValue" in block["args"] for block in meta["blocks"]),
		)

		missing = pe.collect_model_metadata(os.path.join(self.temp_dir, "missing.yaml"))
		self.check(
			"missing metadata is safe",
			missing["block_count"] == 0 and missing["blocks"] == [],
		)

	def check_ai_generation(self):
		meta = pe.collect_model_metadata(EXAMPLE_YAML)
		adapter = FakeWebAdapter()
		tokens = []
		files = pe.generate_ai_web_files(
			"a dashboard for the model",
			meta,
			adapter,
			on_token=tokens.append,
		)

		self.check("adapter ready called", adapter.ready_called)
		self.check(
			"prompt sent to AI",
			"a dashboard for the model" in adapter.received_prompt
			and "RandomGenerator_1" in adapter.received_prompt,
		)
		self.check(
			"system prompt asks for files",
			"index.html" in adapter.received_system_prompt
			and "service-worker.js" in adapter.received_system_prompt,
		)
		self.check(
			"system prompt mentions NTL",
			"No time limit (NTL)" in adapter.received_system_prompt
			and '"ntl"' in adapter.received_system_prompt,
		)
		self.check("streamed token forwarded", tokens == ["fake-token"])
		self.check(
			"AI files returned",
			set(files) == set(pe.REQUIRED_WEB_FILES)
			and "Fake PWA" in files["index.html"],
		)

		failing = FakeWebAdapter(error=RuntimeError("boom"))
		try:
			pe.generate_ai_web_files("prompt", meta, failing)
		except pe.PWAWebAppError as error:
			self.check("AI error wrapped", "boom" in str(error))
		else:
			self.check("AI error wrapped", False)

		try:
			pe.generate_ai_web_files("", meta, adapter)
		except pe.PWAWebAppError:
			self.check("empty prompt rejected", True)
		else:
			self.check("empty prompt rejected", False)

		try:
			pe.generate_ai_web_files("prompt", meta, None)
		except pe.PWAWebAppError:
			self.check("missing adapter rejected", True)
		else:
			self.check("missing adapter rejected", False)

	def check_package_build(self):
		outdir = os.path.join(self.temp_dir, "package")
		adapter = FakeWebAdapter()
		tokens = []
		zip_name = "model0-pwa.zip"
		path = pe.build_pwa_package(
			yaml_path=EXAMPLE_YAML,
			prompt="a dashboard for the model",
			outdir=outdir,
			zip_name=zip_name,
			adapter=adapter,
			format="Minimal",
			sim_time=12,
			kernel="PyDEVS",
			port=8123,
			on_token=tokens.append,
		)

		self.check("package path", path == os.path.abspath(os.path.join(outdir, zip_name)))
		self.check("package exists", os.path.isfile(path))
		self.check("package adapter used", adapter.instances == 1)
		self.check("package streamed token", tokens == ["fake-token"])

		with zipfile.ZipFile(path) as archive:
			names = set(archive.namelist())
			required = {
				"model0.yaml",
				"devsimpy-nogui.py",
				"server.py",
				"pwa_config.json",
				"Dockerfile",
				"docker-compose.yml",
				"README.md",
				"requirements-devsimpy-nogui.txt",
			}
			required |= {f"web/{name}" for name in pe.REQUIRED_WEB_FILES}
			required |= {"web/icon-192.png", "web/icon-512.png"}
			missing = sorted(required - names)
			self.check(f"package entries present ({missing})", not missing)

			index_html = archive.read("web/index.html").decode("utf-8")
			self.check("AI index packaged", "Fake PWA" in index_html)

			config = json.loads(archive.read("pwa_config.json").decode("utf-8"))
			self.check("package yaml config", config["yaml"] == "model0.yaml")
			self.check("package port config", config["port"] == 8123)
			self.check("package duration config", config["default_duration"] == 12)
			self.check("package NTL default off", config.get("default_ntl") is False)
			self.check("package kernel config", config["default_kernel"] == "PyDEVS")
			self.check(
				"package model config",
				config["model"]["name"] == "model0"
				and config["model"]["block_count"] == 2,
			)
			embedded = json.loads(archive.read("config.json").decode("utf-8"))
			self.check(
				"package embedded simulation config",
				embedded["simulation"][0]["ntl"] is False
				and embedded["simulation"][0]["duration"] == "12",
			)

			dockerfile = archive.read("Dockerfile").decode("utf-8")
			compose = archive.read("docker-compose.yml").decode("utf-8")
			readme = archive.read("README.md").decode("utf-8")
			self.check(
				"dockerfile serves PWA",
				'"python", "server.py"' in dockerfile and "EXPOSE 8123" in dockerfile,
			)
			self.check(
				"compose exposes port",
				'"8123:8123"' in compose and "build: ." in compose,
			)
			self.check(
				"readme instructions",
				"docker compose up --build" in readme
				and "python server.py" in readme
				and "SIMULATION_TIMEOUT=0" in readme,
			)

			extract_dir = os.path.join(self.temp_dir, "extracted")
			archive.extractall(extract_dir)

		ntl_archive_path = pe.build_pwa_package(
			yaml_path=EXAMPLE_YAML,
			prompt="an NTL dashboard",
			outdir=outdir,
			zip_name="model0-ntl-pwa.zip",
			web_files=pe.default_web_files(),
			format="Minimal",
			sim_time=12,
			ntl=True,
			rt=True,
			kernel="PyPDEVS",
			port=8124,
		)
		with zipfile.ZipFile(ntl_archive_path) as archive:
			ntl_config = json.loads(
				archive.read("pwa_config.json").decode("utf-8")
			)
			ntl_embedded = json.loads(
				archive.read("config.json").decode("utf-8")
			)
			self.check(
				"package NTL config",
				ntl_config.get("default_ntl") is True
				and ntl_config.get("default_duration") == 12,
			)
			self.check(
				"package NTL disables real time",
				ntl_embedded["simulation"][0]["ntl"] is True
				and ntl_embedded["simulation"][0]["duration"] is None
				and ntl_embedded["simulation"][0]["rt"] is False,
			)

		server_path = os.path.join(extract_dir, "server.py")
		py_compile.compile(server_path, doraise=True)
		self.check("server compiles", True)

		spec = importlib.util.spec_from_file_location(
			"pwa_package_server_test", server_path
		)
		server_module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(server_module)
		self.check(
			"server report parser",
			server_module.parse_json_report('log\n{"success": true, "time": 5}\n')[
				"success"
			]
			is True,
		)
		self.check(
			"server report parser accepts python dict",
			server_module.parse_json_report("{'mem_before_in_MB': 1.5}")[
				"mem_before_in_MB"
			]
			== 1.5,
		)

		class QuietHandler(server_module.PWARequestHandler):
			def log_message(self, format, *args):
				pass

		httpd = server_module.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
		port = httpd.server_address[1]
		thread = threading.Thread(target=httpd.serve_forever, daemon=True)
		thread.start()

		try:
			base = f"http://127.0.0.1:{port}"
			status, _ctype, body = make_http_request(base + "/api/health")
			self.check(
				"server health",
				status == 200 and json.loads(body)["status"] == "ok",
			)

			status, _ctype, body = make_http_request(base + "/api/model")
			model = json.loads(body)
			self.check(
				"server model API",
				status == 200
				and model["name"] == "model0"
				and model["yaml_filename"] == "model0.yaml"
				and model["block_count"] == 2
				and model["default_ntl"] is False
				and "PyDEVS" in model["kernels"],
			)

			status, ctype, body = make_http_request(base + "/")
			self.check(
				"server index page",
				status == 200
				and "text/html" in ctype
				and b"Fake PWA" in body,
			)

			status, ctype, body = make_http_request(base + "/manifest.webmanifest")
			self.check(
				"server manifest",
				status == 200
				and "manifest" in ctype
				and json.loads(body)["display"] == "standalone",
			)

			status, _ctype, body = make_http_request(
				base + "/api/simulate", {"duration": -5, "kernel": "PyDEVS"}
			)
			self.check(
				"server rejects bad duration",
				status == 400 and json.loads(body)["success"] is False,
			)

			status, _ctype, body = make_http_request(
				base + "/api/simulate", {"duration": 10, "kernel": "Unknown"}
			)
			self.check(
				"server rejects bad kernel",
				status == 400 and json.loads(body)["success"] is False,
			)

			status, _ctype, body = make_http_request(
				base + "/api/simulate",
				{"duration": 5, "kernel": "PyDEVS", "ntl": "maybe"},
			)
			self.check(
				"server rejects bad ntl",
				status == 400 and json.loads(body)["success"] is False,
			)

			status, _ctype, body = make_http_request(
				base + "/api/simulate", {"duration": 1, "kernel": "PyDEVS"}
			)
			simulation = json.loads(body)
			self.check(
				"server runs simulation",
				status == 200
				and simulation["success"] is True
				and simulation["returncode"] == 0
				and simulation["ntl"] is False,
			)
			self.check(
				"server returns simulator report",
				isinstance(simulation["report"], dict)
				and "mem_before_in_MB" in simulation["report"],
			)

			original_run_simulation = server_module.run_simulation
			captured = {}

			def fake_run_simulation(duration, kernel, ntl=False):
				captured.update(duration=duration, kernel=kernel, ntl=ntl)
				return {
					"success": True,
					"duration": duration,
					"ntl": ntl,
					"kernel": kernel,
				}, 200

			server_module.run_simulation = fake_run_simulation

			try:
				status, _ctype, body = make_http_request(
					base + "/api/simulate", {"ntl": True, "kernel": "PyDEVS"}
				)
				ntl_response = json.loads(body)
				self.check(
					"server forwards NTL without duration",
					status == 200
					and ntl_response["success"] is True
					and ntl_response["ntl"] is True
					and captured == {
						"duration": None,
						"kernel": "PyDEVS",
						"ntl": True,
					},
				)
				captured.clear()
				status, _ctype, body = make_http_request(
					base + "/api/simulate",
					{"duration": "ntl", "kernel": "BrokerDEVS"},
				)
				self.check(
					"server accepts duration ntl alias",
					status == 200
					and captured == {
						"duration": None,
						"kernel": "BrokerDEVS",
						"ntl": True,
					},
				)
			finally:
				server_module.run_simulation = original_run_simulation
		finally:
			httpd.shutdown()
			httpd.server_close()
			thread.join(timeout=5)

		probe_dir = os.path.join(self.temp_dir, "ntl_probe")
		os.makedirs(probe_dir, exist_ok=True)
		with open(os.path.join(probe_dir, "model0.yaml"), "w", encoding="utf-8") as stream:
			stream.write("dummy: true\n")
		with open(
			os.path.join(probe_dir, "pwa_config.json"), "w", encoding="utf-8"
		) as stream:
			json.dump({"yaml": "model0.yaml"}, stream)
		with open(
			os.path.join(probe_dir, "devsimpy-nogui.py"), "w", encoding="utf-8"
		) as stream:
			stream.write(
				"import json, sys\n"
				"print(json.dumps({'argv': sys.argv[1:], 'success': True}))\n"
			)
		original_base_dir = server_module.BASE_DIR
		original_config_path = server_module.CONFIG_PATH
		server_module.BASE_DIR = probe_dir
		server_module.CONFIG_PATH = os.path.join(probe_dir, "pwa_config.json")
		try:
			ntl_result, ntl_status = server_module.run_simulation(
				10, "PyDEVS", ntl=True
			)
		finally:
			server_module.BASE_DIR = original_base_dir
			server_module.CONFIG_PATH = original_config_path
		ntl_argv = ntl_result.get("report", {}).get("argv", [])
		self.check(
			"server NTL passes ntl to simulator",
			ntl_status == 200
			and ntl_result["success"] is True
			and ntl_result["ntl"] is True
			and ntl_result["duration"] is None
			and "ntl" in ntl_argv
			and "10" not in ntl_argv,
		)

		invalid_cases = [
			(
				os.path.join(self.temp_dir, "missing.yaml"),
				"ok.zip",
			),
			(
				os.path.join(self.temp_dir, "model.dsp"),
				"ok.zip",
			),
			(
				EXAMPLE_YAML,
				"bad-name.tar",
			),
		]

		for yaml_path, zip_name in invalid_cases:
			if yaml_path.endswith(".dsp"):
				with open(yaml_path, "w", encoding="utf-8") as stream:
					stream.write("dummy")

			try:
				pe.build_pwa_package(
					yaml_path=yaml_path,
					prompt="prompt",
					outdir=outdir,
					zip_name=zip_name,
					web_files=pe.default_web_files(),
				)
			except pe.PWAWebAppError:
				self.check(f"rejects {os.path.basename(yaml_path)}/{zip_name}", True)
			else:
				self.check(f"rejects {os.path.basename(yaml_path)}/{zip_name}", False)

	def check_menu_hook(self):
		menu = wx.Menu()
		item = pe.add_export_pwa_menu(parent=self, menu=menu)

		self.check("menu item added", item is not None and menu.GetMenuItemCount() == 1)
		self.check("menu item label", item is not None and item.GetItemLabelText() == pe.MENU_LABEL)

		again = pe.add_export_pwa_menu(parent=self, menu=menu)
		self.check(
			"menu item not duplicated",
			again is item and menu.GetMenuItemCount() == 1,
		)

		handlers = PluginManager.plugins.get("ADD_EXPORT_PWA_MENU", [])
		self.check(
			"menu event registered",
			any(getattr(handler, "__name__", "") == "_add_export_pwa_menu" for handler in handlers),
		)
		self.check(
			"plugin enabled event registered",
			bool(PluginManager.plugins.get("PWA_EXPORTER_ENABLED")),
		)

		old_gui_flag = getattr(builtins, "GUI_FLAG", True)
		builtins.GUI_FLAG = True
		disabled = "ADD_EXPORT_PWA_MENU" in PluginManager.disabled_event

		if not disabled:
			PluginManager.disabled_event.append("ADD_EXPORT_PWA_MENU")

		try:
			trigger_menu = wx.Menu()
			PluginManager.trigger_event(
				"ADD_EXPORT_PWA_MENU", parent=self, menu=trigger_menu
			)
			self.check(
				"menu event respects disabled state",
				trigger_menu.GetMenuItemCount() == 0,
			)
		finally:
			if not disabled and "ADD_EXPORT_PWA_MENU" in PluginManager.disabled_event:
				PluginManager.disabled_event.remove("ADD_EXPORT_PWA_MENU")

			builtins.GUI_FLAG = old_gui_flag

		try:
			trigger_menu = wx.Menu()
			PluginManager.trigger_event(
				"ADD_EXPORT_PWA_MENU", parent=self, menu=trigger_menu
			)
			self.check(
				"menu event adds item",
				trigger_menu.GetMenuItemCount() == 1,
			)
		finally:
			trigger_menu.Destroy()

		self.check(
			"export without diagram is ignored",
			pe.export_current_diagram_yaml(None) is None
			and pe.open_pwa_exporter(None) is None,
		)

	def check_menu_dynamic_refresh(self):
		"""Enabling/disabling the plug-in refreshes the Export submenu live."""
		from PluginsGUI import GeneralPluginsList

		old_enabled_plugin = list(PluginManager.enabled_plugin)
		old_disabled_plugin = list(PluginManager.disabled_plugin)
		old_enabled_event = list(PluginManager.enabled_event)
		old_disabled_event = list(PluginManager.disabled_event)
		old_gui_flag = getattr(builtins, "GUI_FLAG", True)

		class FakeConfig:
			def __init__(self):
				self.values = {}

			def Write(self, key, value):
				self.values[key] = value

			def Flush(self):
				pass

		class FakeMainWindow:
			def __init__(self, bar):
				self.cfg = FakeConfig()
				self.bar = bar
				self.refreshes = 0

			def RefreshPluginMenus(self):
				self.refreshes += 1
				self.bar.RefreshPluginMenus()

		class FakePluginList:
			def __init__(self, module, checked, main_window):
				self.module = module
				self.checked = checked
				self.mainW = main_window

			def GetItemCount(self):
				return 1

			def GetPyData(self, index):
				return (self.module, None)

			def IsChecked(self, index):
				return self.checked

		builtins.GUI_FLAG = True
		PluginManager.enable_plugin("pwa_exporter")

		try:
			frame = FakeMenuFrame()
			bar = Menu.MainMenuBar(frame)
			main_window = FakeMainWindow(bar)

			def export_labels():
				item = bar.FindItemById(Menu.ID_EXPORT)
				return [entry.GetItemLabelText() for entry in item.GetSubMenu().GetMenuItems()]

			self.check(
				"dynamic menu starts enabled",
				pe.MENU_LABEL in export_labels(),
			)

			disabled_list = FakePluginList(pe, False, main_window)
			GeneralPluginsList.OnApply(disabled_list, None)

			self.check(
				"disabling plugin removes menu item",
				not PluginManager.is_enable("pwa_exporter")
				and pe.MENU_LABEL not in export_labels()
				and main_window.refreshes == 1
				and main_window.cfg.values.get("active_plugins") == "[]",
			)

			enabled_list = FakePluginList(pe, True, main_window)
			GeneralPluginsList.OnApply(enabled_list, None)

			self.check(
				"enabling plugin adds menu item",
				PluginManager.is_enable("pwa_exporter")
				and pe.MENU_LABEL in export_labels()
				and main_window.refreshes == 2,
			)

			bar.RefreshPluginMenus()
			self.check(
				"refreshing plugin menu does not duplicate item",
				export_labels().count(pe.MENU_LABEL) == 1,
			)
		finally:
			PluginManager.enabled_plugin[:] = old_enabled_plugin
			PluginManager.disabled_plugin[:] = old_disabled_plugin
			PluginManager.enabled_event[:] = old_enabled_event
			PluginManager.disabled_event[:] = old_disabled_event
			builtins.GUI_FLAG = old_gui_flag

	def check_exporter_frame(self):
		frame = pe.PWAExporterFrame(
			self,
			wx.NewIdRef(),
			pe.WINDOW_TITLE,
			yaml=EXAMPLE_YAML,
		)

		try:
			config = pe.plugin_config()
			self.check("frame title", frame.GetTitle() == pe.WINDOW_TITLE)
			self.check("frame yaml", frame.yaml == EXAMPLE_YAML)
			self.check(
				"frame model label",
				"model0.yaml" in frame.model_meta["yaml_filename"],
			)
			self.check(
				"frame filename default",
				frame._tc.GetValue() == "model0-pwa.zip",
			)
			self.check(
				"frame provider label",
				frame.provider_label.GetLabel().startswith("AI provider:"),
			)
			self.check(
				"frame config defaults",
				frame.port.GetValue() == int(config["port"])
				and frame.duration.GetValue() == int(config["default_duration"])
				and frame.kernel.GetStringSelection() == config["default_kernel"]
				and frame.format.GetStringSelection() == config["default_format"],
			)
			self.check(
				"frame provider text",
				isinstance(pe.provider_text(), str) and bool(pe.provider_text()),
			)

			frame.kernel.SetStringSelection("PyPDEVS")
			frame._on_kernel_changed(None)
			self.check("real time enabled for PyPDEVS", frame._cb4.IsEnabled())

			frame._cb4.SetValue(True)
			frame.kernel.SetStringSelection("PyDEVS")
			frame._on_kernel_changed(None)
			self.check(
				"real time disabled for other kernels",
				not frame._cb4.IsEnabled() and not frame._cb4.GetValue(),
			)

			frame.kernel.SetStringSelection("PyPDEVS")
			frame._on_kernel_changed(None)
			frame._cb_ntl.SetValue(True)
			frame._on_ntl_changed(None)
			self.check("NTL disables duration", not frame.duration.IsEnabled())
			self.check(
				"NTL disables real time",
				not frame._cb4.IsEnabled() and not frame._cb4.GetValue(),
			)
			frame._cb_ntl.SetValue(False)
			frame._on_ntl_changed(None)
			self.check(
				"NTL off restores duration and real time",
				frame.duration.IsEnabled() and frame._cb4.IsEnabled(),
			)

			frame._set_running(True)
			self.check(
				"running state",
				not frame._prompt.IsEnabled()
				and not frame._ok_button.IsEnabled()
				and not frame._cb_ntl.IsEnabled()
				and frame._cancel_button.GetLabel() == "Stop"
				and frame._timer is not None
				and frame._timer.IsRunning(),
			)

			frame._set_running(False)
			self.check(
				"idle state",
				frame._prompt.IsEnabled()
				and frame._ok_button.IsEnabled()
				and frame._cancel_button.IsEnabled()
				and frame._cancel_button.GetLabel() == "Cancel"
				and frame._cb_ntl.IsEnabled()
				and frame.duration.IsEnabled()
				and not frame._timer.IsRunning(),
			)
		finally:
			frame.Close(True)

	def check_exporter_export_flow(self):
		original_message_box = wx.MessageBox
		original_get_adapter = pe.get_selected_adapter
		messages = []

		def fake_message_box(message, *args, **kwargs):
			messages.append(str(message))
			return wx.OK

		pe.get_selected_adapter = lambda parent=None: FakeWebAdapter()
		wx.MessageBox = fake_message_box
		outdir = os.path.join(self.temp_dir, "frame_export")
		frame = pe.PWAExporterFrame(
			self,
			wx.NewIdRef(),
			pe.WINDOW_TITLE,
			yaml=EXAMPLE_YAML,
		)
		tokens = []
		original_on_ai_token = frame._on_ai_token

		def capture_token(token):
			tokens.append(token)
			original_on_ai_token(token)

		frame._on_ai_token = capture_token

		try:
			frame._prompt.SetValue("a dashboard for the model")
			frame._tc.SetValue("frame-pwa.zip")
			frame._dbb.SetValue(outdir)
			frame.format.SetStringSelection("Minimal")
			frame._cb_ntl.SetValue(True)
			frame._on_ntl_changed(None)
			frame._on_ok(None)

			self.check("frame export starts", frame._running)

			deadline = time.monotonic() + 120

			while not frame._closed and time.monotonic() < deadline:
				wx.Yield()
				time.sleep(0.02)

			self.check("frame export completes", frame._closed)
			frame_zip = os.path.join(outdir, "frame-pwa.zip")
			self.check(
				"frame export zip created",
				os.path.isfile(frame_zip),
			)
			if os.path.isfile(frame_zip):
				with zipfile.ZipFile(frame_zip) as archive:
					frame_pwa_config = json.loads(
						archive.read("pwa_config.json").decode("utf-8")
					)
				self.check(
					"frame export NTL config",
					frame_pwa_config.get("default_ntl") is True,
				)
			self.check("frame export streams tokens", tokens == ["fake-token"])
			self.check(
				"frame export success message",
				any(
					"PWA package exported successfully" in message
					for message in messages
				),
			)
			self.check(
				"frame export no failure message",
				not any("failed" in message.lower() for message in messages),
			)
		finally:
			wx.MessageBox = original_message_box
			pe.get_selected_adapter = original_get_adapter

			try:
				if not frame._closed:
					frame.Destroy()
			except RuntimeError:
				pass

	def check_exporter_stop_flow(self):
		original_message_box = wx.MessageBox
		original_get_adapter = pe.get_selected_adapter
		messages = []

		def fake_message_box(message, *args, **kwargs):
			messages.append(str(message))
			return wx.OK

		pe.get_selected_adapter = lambda parent=None: BlockingAdapter()
		wx.MessageBox = fake_message_box
		frame = pe.PWAExporterFrame(
			self,
			wx.NewIdRef(),
			pe.WINDOW_TITLE,
			yaml=EXAMPLE_YAML,
		)

		try:
			frame._prompt.SetValue("a dashboard for the model")
			frame._tc.SetValue("stopped-pwa.zip")
			frame._dbb.SetValue(os.path.join(self.temp_dir, "frame_stop"))
			frame.format.SetStringSelection("Minimal")
			frame._on_ok(None)
			frame._on_cancel(None)

			deadline = time.monotonic() + 60

			while frame._running and time.monotonic() < deadline:
				wx.Yield()
				time.sleep(0.02)

			self.check("stop flow finishes", not frame._running)
			self.check(
				"stop flow labels status",
				frame._status.GetLabel() == "Generation stopped.",
			)
			self.check(
				"stop flow re-enables cancel",
				frame._cancel_button.IsEnabled()
				and frame._cancel_button.GetLabel() == "Cancel",
			)
			self.check(
				"stop flow no error dialog",
				not any("failed" in message.lower() for message in messages),
			)
		finally:
			wx.MessageBox = original_message_box
			pe.get_selected_adapter = original_get_adapter

			try:
				frame.Destroy()
			except RuntimeError:
				pass

	def check_settings_dialog(self):
		config = {
			"port": 9100,
			"default_duration": 20,
			"default_ntl": True,
			"default_kernel": "BrokerDEVS",
			"default_format": "Full",
		}
		dialog = pe.PWASettingsDialog(self, config)

		try:
			values = dialog.values()
			self.check(
				"settings dialog values",
				values["port"] == 9100
				and values["default_duration"] == 20
				and values["default_ntl"] is True
				and values["default_kernel"] == "BrokerDEVS"
				and values["default_format"] == "Full",
			)
			self.check(
				"settings NTL disables duration",
				not dialog.duration_spin.IsEnabled(),
			)

			dialog.port_spin.SetValue(9200)
			dialog.duration_spin.SetValue(30)
			dialog.default_ntl_cb.SetValue(False)
			dialog._on_ntl_changed(None)
			dialog.kernel_choice.SetStringSelection("PyDEVS")
			dialog.format_choice.SetStringSelection("Minimal")
			values = dialog.values()
			self.check(
				"settings dialog edits",
				values["port"] == 9200
				and values["default_duration"] == 30
				and values["default_ntl"] is False
				and values["default_kernel"] == "PyDEVS"
				and values["default_format"] == "Minimal"
				and dialog.duration_spin.IsEnabled(),
			)
		finally:
			dialog.Destroy()


if __name__ == "__main__":
	app = TestApp(0)
	frame = PWAExporterTestFrame()
	app.RunTest(frame)

	if frame.failures:
		sys.exit(1)
