# -*- coding: utf-8 -*-  # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# pwa_exporter.py --- Generate a PWA web application package from a model
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  01/01/27
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
# The user describes the wanted web interface in natural language. The
# interface (HTML, CSS, JavaScript, manifest and service worker) is generated
# by the AI provider selected in Preferences > AI and packaged with the
# standalone (no-GUI) simulator, the model YAML file, a small standard-library
# HTTP server and Docker files. The result is a ready-to-run PWA package.
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

import builtins
import contextlib
import gettext
import io
import json
import math
import os
import re
import struct
import sys
import tempfile
import threading
import zipfile
import zlib

### Allow running this file directly for the self-test: the plug-in is
### normally imported with the DEVSimPy package directory already on sys.path.
if __name__ == "__main__":
	_PACKAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

	if _PACKAGE_DIR not in sys.path:
		sys.path.insert(0, _PACKAGE_DIR)

	from config import UpdateBuiltins

	UpdateBuiltins()

import wx
import wx.lib.filebrowsebutton as filebrowse

from Decorators import BuzyCursorNotification  # noqa: F401
from PluginManager import PluginManager
from StandaloneGUI import ZipNameValidator
from StandaloneNoGUI import StandaloneNoGUI
from Utilities import load_and_resize_image

_ = gettext.gettext

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Constants
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

### Name used by the plug-in manager to enable/disable this plug-in
PLUGIN_NAME = __name__.rsplit(".", 1)[-1]

WINDOW_TITLE = _("PWA Web App Generator")
MENU_LABEL = _("To PWA Web App")

REQUIRED_WEB_FILES = (
	"index.html",
	"styles.css",
	"app.js",
	"manifest.webmanifest",
	"service-worker.js",
)

WEB_FILE_ALIASES = {
	"index.html": "index.html",
	"index.htm": "index.html",
	"home.html": "index.html",
	"styles.css": "styles.css",
	"style.css": "styles.css",
	"main.css": "styles.css",
	"styles/main.css": "styles.css",
	"app.js": "app.js",
	"main.js": "app.js",
	"index.js": "app.js",
	"script.js": "app.js",
	"manifest.webmanifest": "manifest.webmanifest",
	"manifest.json": "manifest.webmanifest",
	"service-worker.js": "service-worker.js",
	"serviceworker.js": "service-worker.js",
	"sw.js": "service-worker.js",
	"worker.js": "service-worker.js",
}

KERNELS = ("PyDEVS", "PyPDEVS", "BrokerDEVS")
FORMATS = ("Minimal", "Full")

DEFAULT_PORT = 8000
DEFAULT_DURATION = 10
DEFAULT_KERNEL = "PyDEVS"
DEFAULT_FORMAT = "Minimal"

### Settings file (next to this module unless PWA_EXPORTER_CONFIG is set)
PLUGIN_CONFIG_FILENAME = "pwa_exporter.cfg"
CONFIG_ENV_VAR = "PWA_EXPORTER_CONFIG"

DEFAULT_PLUGIN_CONFIG = {
	"port": DEFAULT_PORT,
	"default_duration": DEFAULT_DURATION,
	"default_ntl": False,
	"default_kernel": DEFAULT_KERNEL,
	"default_format": DEFAULT_FORMAT,
}

CONFIG_LIMITS = {
	"port": (1024, 65535),
	"default_duration": (1, 1000000),
}


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Plug-in configuration
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

_plugin_config = None
_plugin_config_key = None


def plugin_config_path():
	"""Return the settings file of the plug-in."""
	path = os.environ.get(CONFIG_ENV_VAR, "").strip()

	if path:
		return path

	return os.path.join(os.path.dirname(os.path.abspath(__file__)), PLUGIN_CONFIG_FILENAME)


def _config_stamp(path):
	"""Return a value that changes when the settings file changes."""
	try:
		info = os.stat(path)
	except OSError:
		return None

	return (info.st_mtime_ns, info.st_size)


def _config_int(value, default, key):
	"""Return an integer setting within its allowed bounds."""
	try:
		number = int(float(str(value).strip()))
	except (TypeError, ValueError):
		return default

	low, high = CONFIG_LIMITS.get(key, (None, None))

	if low is not None and number < low:
		return low

	if high is not None and number > high:
		return high

	return number


def _config_bool(value, default=False):
	"""Return a boolean setting."""
	if isinstance(value, bool):
		return value

	text = str(value or "").strip().lower()

	if text in ("1", "true", "yes", "on"):
		return True

	if text in ("0", "false", "no", "off"):
		return False

	return default


def load_plugin_config(path=None):
	"""Read the settings of the plug-in (defaults when the file is missing)."""
	path = path or plugin_config_path()
	config = dict(DEFAULT_PLUGIN_CONFIG)

	try:
		with open(path, encoding="utf-8") as stream:
			for raw in stream:
				line = raw.strip()

				if not line or line.startswith("#") or "=" not in line:
					continue

				key, _sep, value = line.partition("=")
				key = key.strip()
				value = value.strip().strip('"').strip("'")

				if key in CONFIG_LIMITS:
					config[key] = _config_int(value, config[key], key)
				elif key == "default_ntl":
					config[key] = _config_bool(value, config[key])
				elif (key == "default_kernel" and value in KERNELS) or (
					key == "default_format" and value in FORMATS
				):
					config[key] = value
	except OSError:
		pass

	return config


def plugin_config():
	"""Return the settings of the plug-in, re-read when the file changes."""
	global _plugin_config, _plugin_config_key

	path = plugin_config_path()
	key = (path, _config_stamp(path))

	if _plugin_config is None or key != _plugin_config_key:
		_plugin_config = load_plugin_config(path)
		_plugin_config_key = key

	return _plugin_config


def save_plugin_config(config, path=None):
	"""Write the settings of the plug-in; return True on success."""
	global _plugin_config, _plugin_config_key

	path = path or plugin_config_path()
	lines = [
		"# DEVSimPy PWA exporter plug-in settings",
		"# key = value (one setting per line)",
	]

	for key, default in DEFAULT_PLUGIN_CONFIG.items():
		value = config.get(key, default)
		if isinstance(value, bool):
			value = "true" if value else "false"
		lines.append(f"{key} = {value}")

	try:
		with open(path, "w", encoding="utf-8") as stream:
			stream.write("\n".join(lines) + "\n")
	except OSError as error:
		sys.stderr.write(f"[pwa_exporter] cannot write {path}: {error}\n")
		return False

	_plugin_config = None
	_plugin_config_key = None

	return True


def _plugin_enabled():
	"""Return False when the plug-in has been disabled by the plug-in manager."""
	return PLUGIN_NAME not in PluginManager.disabled_plugin


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Errors and provider helpers
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


class PWAWebAppError(RuntimeError):
	"""Raised when the AI web application or the package cannot be produced."""


MODEL_SETTING_KEYS = {
	"ChatGPT": "CHATGPT_MODEL",
	"Ollama": "OLLAMA_MODEL",
	"LM Studio": "LMSTUDIO_MODEL",
}


def provider_text():
	"""Return the AI provider and model selected in the Preferences."""
	provider = getattr(builtins, "SELECTED_IA", "") or ""

	if not provider:
		return _("no AI provider (see Preferences > AI)")

	key = MODEL_SETTING_KEYS.get(provider)
	params = getattr(builtins, "PARAMS_IA", {}) or {}
	model = str(params.get(key, "") or "") if key else ""

	if model:
		return f"{provider} / {model}"

	return provider


def get_selected_adapter(parent=None):
	"""Return the AI adapter selected in the Preferences, or None."""
	if not getattr(builtins, "SELECTED_IA", ""):
		return None

	try:
		from AIAdapter import AdapterFactory

		params = getattr(builtins, "PARAMS_IA", {}) or {}

		return AdapterFactory.get_adapter_instance(parent=parent, params=params)
	except Exception as error:
		sys.stderr.write(f"[pwa_exporter] cannot create the AI adapter: {error}\n")
		return None


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Model metadata
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def _json_safe(value):
	"""Return ``value`` in a JSON-serializable form."""
	try:
		return json.loads(json.dumps(value, default=str))
	except (TypeError, ValueError):
		return str(value)


def collect_model_metadata(yaml_path):
	"""Return the metadata of a model YAML file sent to the AI and the server."""
	name = os.path.splitext(os.path.basename(str(yaml_path or "model")))[0]
	metadata = {
		"name": name,
		"yaml_filename": os.path.basename(str(yaml_path or "")),
		"blocks": [],
		"block_count": 0,
	}

	if not yaml_path or not os.path.exists(yaml_path):
		return metadata

	try:
		from InteractionYAML import YAMLHandler

		with contextlib.redirect_stdout(io.StringIO()):
			handler = YAMLHandler(yaml_path)

		if not getattr(handler, "filename_is_valid", False):
			return metadata

		labels = handler.getYAMLBlockModelsList()

		if not isinstance(labels, list):
			return metadata

		blocks = []

		for label in labels:
			try:
				args = handler.getYAMLBlockModelArgs(label)
			except Exception:
				args = {}

			blocks.append({"label": str(label), "args": _json_safe(args)})

		metadata["blocks"] = blocks
		metadata["block_count"] = len(blocks)
	except Exception as error:
		sys.stderr.write(f"[pwa_exporter] cannot read model metadata: {error}\n")

	return metadata


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# AI web application generation
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

AI_SYSTEM_PROMPT = """You are an expert in Progressive Web Apps (PWA), HTML,
CSS and vanilla JavaScript. You build front-ends for standalone DEVSimPy DEVS
simulation packages.

The package server serves your files from the web root and exposes:
- GET /api/health -> {"status": "ok", ...}
- GET /api/model -> {"name": "<model name>", "yaml_filename": "<file>",
  "default_kernel": "PyDEVS", "default_duration": 10, "default_ntl": false,
  "kernels": ["PyDEVS", "PyPDEVS", "BrokerDEVS"],
  "blocks": [{"label": "<block label>", "args": {...}}, ...],
  "api": {"health": "/api/health", "model": "/api/model",
          "simulate": "/api/simulate"}}
- POST /api/simulate with JSON body
  {"duration": 10, "kernel": "PyDEVS", "ntl": false}. For a simulation
  without time limit (NTL), send {"ntl": true, "kernel": "PyDEVS"}
  (duration is ignored when ntl is true). The response JSON is
  {"success": true, "duration": 10, "ntl": false, "kernel": "PyDEVS",
  "elapsed_seconds": 0.12, "returncode": 0, "stdout": "...", "stderr": "...",
  "report": {...}}. For NTL, "duration" is null and "ntl" is true.
  Validation errors return HTTP 400 with {"success": false, "error": "..."}.

Return ONLY one valid JSON object (no markdown fences, no commentary). Its
keys must be exactly these five file names:
  "index.html", "styles.css", "app.js", "manifest.webmanifest",
  "service-worker.js"
Each value must be the complete UTF-8 content of that file.

Requirements:
- Use only standard HTML, CSS and JavaScript. No CDN, build step, framework
  or external font/image/network request is allowed.
- index.html must load /styles.css and /app.js and link
  /manifest.webmanifest and /icon-192.png. Include an accessible layout with
  a clear heading, controls and a live status region.
- app.js must call GET /api/model on startup to fill the model information and
  render the model blocks. Provide a form to choose a finite simulation
  duration (positive number), a kernel from the kernels returned by the API,
  and a "No time limit (NTL)" checkbox/toggle. When NTL is enabled, disable
  the duration field, do not require a duration, and send "ntl": true in the
  /api/simulate JSON body; otherwise send the positive finite duration and
  "ntl": false. Initialize the form from default_duration, default_kernel and
  default_ntl returned by /api/model. Disable the run button while waiting
  and display errors, success/failure state, NTL vs duration, elapsed time,
  summary/report, stdout and stderr from the response. It must also register
  the service worker from /service-worker.js.
- manifest.webmanifest must be valid JSON with name, short_name, start_url
  "/", display "standalone", theme/background colors and icons pointing to
  /icon-192.png (192x192) and /icon-512.png (512x512).
- service-worker.js must precache the app shell (/, /index.html,
  /styles.css, /app.js, /manifest.webmanifest, /icon-192.png,
  /icon-512.png), clean old caches and use a network-first strategy for
  /api/ requests so simulation results are never stale.
- Make the interface responsive (mobile and desktop), readable and
  visually polished according to the user's request. Avoid innerHTML with
  untrusted data; use textContent or safe DOM APIs.
"""


def build_ai_user_prompt(user_prompt, model_meta):
	"""Return the user message sent to the AI provider."""
	return (
		"Create the PWA web interface requested by the user.\n\n"
		"User request:\n"
		+ str(user_prompt or "").strip()
		+ "\n\nModel metadata:\n"
		+ json.dumps(model_meta, indent=2, ensure_ascii=False, default=str)
		+ "\n\nRespond with the JSON object containing the five files only."
	)


def generate_ai_web_files(prompt, model_meta, adapter, on_token=None, stop_event=None):
	"""Ask the AI for the PWA files and return a normalized file dictionary."""
	if adapter is None:
		raise PWAWebAppError(_("No AI provider is configured."))

	if not str(prompt or "").strip():
		raise PWAWebAppError(_("A prompt describing the web interface is required."))

	ensure_ready = getattr(adapter, "ensure_ready", None)

	if callable(ensure_ready):
		ensure_ready()

	user_prompt = build_ai_user_prompt(prompt, model_meta)

	try:
		answer = adapter.generate_output(
			user_prompt,
			system_prompt=AI_SYSTEM_PROMPT,
			on_token=on_token,
			stop_event=stop_event,
		)
	except Exception as error:
		raise PWAWebAppError(str(error)) from error

	if stop_event is not None and stop_event.is_set():
		raise PWAWebAppError(_("Web application generation was stopped."))

	return normalize_generated_web_files(answer)


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# AI answer parsing
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def _normalize_web_key(key):
	"""Return the canonical file name for an AI key, or None."""
	text = str(key or "").strip().replace("\\", "/")
	text = text.strip().strip("/")

	if text.lower().startswith("./"):
		text = text[2:]

	lower = text.lower()

	lower = lower.removeprefix("web/")

	name = lower.rsplit("/", 1)[-1]

	if name in WEB_FILE_ALIASES:
		return WEB_FILE_ALIASES[name]

	if text.lower() in WEB_FILE_ALIASES:
		return WEB_FILE_ALIASES[text.lower()]

	return None


def _coerce_file_map(payload):
	"""Extract the canonical file map from a decoded JSON value."""
	if not isinstance(payload, dict):
		return {}

	for container in ("files", "web", "web_files", "output"):
		nested = payload.get(container)

		if isinstance(nested, dict) and any(
			_normalize_web_key(key) for key in nested
		):
			payload = nested
			break

	files = {}

	for key, value in payload.items():
		target = _normalize_web_key(key)

		if target and isinstance(value, str) and value.strip():
			files[target] = value

	return files


def _json_from_answer(answer):
	"""Return the file map decoded from a JSON answer, or {}."""
	text = answer.strip()
	candidates = [text]

	for match in re.finditer(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE):
		candidates.append(match.group(1).strip())

	decoder = json.JSONDecoder()

	for index, char in enumerate(text):
		if char != "{":
			continue

		try:
			payload, _end = decoder.raw_decode(text[index:])
		except ValueError:
			continue

		if isinstance(payload, dict):
			candidates.append(payload)

	for candidate in candidates:
		if isinstance(candidate, str):
			try:
				payload = json.loads(candidate)
			except (TypeError, ValueError):
				continue
		else:
			payload = candidate

		files = _coerce_file_map(payload)

		if files:
			return files

	return {}


def _files_from_fenced_blocks(answer):
	"""Extract files from conventional markdown code fences."""
	files = {}
	pattern = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)
	last_end = 0

	for match in pattern.finditer(answer):
		prefix = answer[last_end:match.start()].strip().splitlines()
		hint = prefix[-1] if prefix else ""
		last_end = match.end()

		language_text = match.group(1).strip().lower()
		language = language_text.split()[0] if language_text else ""
		body = match.group(2).strip("\n")

		if not body.strip():
			continue

		target = None
		search_text = (language_text + " " + hint).lower()

		for candidate in REQUIRED_WEB_FILES:
			if candidate in search_text:
				target = candidate
				break

		if target is None:
			for alias, canonical in WEB_FILE_ALIASES.items():
				if alias in search_text:
					target = canonical
					break

		if target is None and language in ("html", "htm"):
			target = "index.html"
		elif target is None and language == "css":
			target = "styles.css"
		elif target is None and language in ("webmanifest", "manifest", "json"):
			target = "manifest.webmanifest"
		elif target is None and language in ("js", "javascript"):
			if re.search(r"self\.addEventListener|caches\.(open|match)", body):
				target = "service-worker.js"
			elif "app.js" not in files:
				target = "app.js"
			elif "service-worker.js" not in files:
				target = "service-worker.js"

		if target is not None:
			files[target] = body

	return files


def normalize_generated_web_files(answer, fill_missing=True):
	"""Return a complete canonical ``{filename: content}`` dictionary."""
	if isinstance(answer, dict):
		files = _coerce_file_map(answer)
	elif isinstance(answer, str):
		files = _json_from_answer(answer)

		if not files:
			files = _files_from_fenced_blocks(answer)
	else:
		files = {}

	if not files:
		raise PWAWebAppError(
			_("The AI response does not contain recognizable web application files.")
		)

	defaults = default_web_files()
	result = {}

	for name in REQUIRED_WEB_FILES:
		content = files.get(name, "")

		if not isinstance(content, str) or not content.strip():
			if fill_missing:
				content = defaults[name]
			else:
				continue

		content = content.replace("\r\n", "\n").replace("\r", "\n")

		if not content.endswith("\n"):
			content += "\n"

		result[name] = content

	if not result:
		raise PWAWebAppError(_("The AI response did not produce any usable file."))

	if "manifest.webmanifest" in result:
		result["manifest.webmanifest"] = _normalize_manifest_text(
			result["manifest.webmanifest"], defaults["manifest.webmanifest"]
		)

	if "index.html" in result:
		result["index.html"] = _ensure_pwa_links(result["index.html"])

	if "app.js" in result:
		result["app.js"] = _ensure_service_worker_registration(result["app.js"])

	if "service-worker.js" in result and "service-worker.js" not in files:
		result["service-worker.js"] = defaults["service-worker.js"]

	return result


def _normalize_manifest_text(text, default_text):
	"""Return a valid manifest referring to the icons shipped in the package."""
	try:
		manifest = json.loads(text)
	except (TypeError, ValueError):
		manifest = None

	if not isinstance(manifest, dict):
		return default_text

	default_manifest = dict(DEFAULT_MANIFEST)

	for key in (
		"name",
		"short_name",
		"start_url",
		"scope",
		"display",
		"background_color",
		"theme_color",
	):
		value = manifest.get(key)

		if not isinstance(value, str) or not value.strip():
			manifest[key] = default_manifest[key]

	manifest["start_url"] = manifest["start_url"] or "/"
	manifest["display"] = manifest["display"] or "standalone"
	manifest["icons"] = [dict(icon) for icon in DEFAULT_MANIFEST["icons"]]

	return json.dumps(manifest, indent=2) + "\n"


def _insert_in_head(html, snippet):
	"""Insert ``snippet`` inside the head, creating one when necessary."""
	match = re.search(r"</head\s*>", html, re.IGNORECASE)

	if match:
		return html[: match.start()] + snippet + html[match.start() :]

	open_match = re.search(r"<head\b[^>]*>", html, re.IGNORECASE)

	if open_match:
		return html[: open_match.end()] + "\n" + snippet + html[open_match.end() :]

	block = "<head>\n" + snippet + "</head>\n"
	html_match = re.search(r"<html\b[^>]*>", html, re.IGNORECASE)

	if html_match:
		return html[: html_match.end()] + "\n" + block + html[html_match.end() :]

	doctype = re.match(r"\s*<!doctype[^>]*>", html, re.IGNORECASE)

	if doctype:
		return html[: doctype.end()] + "\n" + block + html[doctype.end() :]

	return block + html


def _ensure_pwa_links(html):
	"""Add the manifest and icon links required for PWA installation."""
	lower = html.lower()

	if "manifest.webmanifest" not in lower:
		html = _insert_in_head(
			html,
			'  <link rel="manifest" href="/manifest.webmanifest">\n',
		)
		lower = html.lower()

	if "icon-192.png" not in lower:
		html = _insert_in_head(
			html,
			'  <link rel="icon" href="/icon-192.png">\n',
		)

	return html


def _ensure_service_worker_registration(script):
	"""Append service worker registration when the AI script omits it."""
	if "service-worker.js" in script and "serviceWorker" in script:
		return script

	snippet = (
		"\n(function () {\n"
		'  if ("serviceWorker" in navigator) {\n'
		'    window.addEventListener("load", function () {\n'
		'      navigator.serviceWorker.register("/service-worker.js").catch(function () {});\n'
		"    });\n"
		"  }\n"
		"})();\n"
	)

	return script.rstrip("\n") + "\n" + snippet


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Default PWA files (used as fallback for missing files)
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

DEFAULT_INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#0f172a">
  <title>DEVSimPy Simulation</title>
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="icon" href="/icon-192.png">
  <link rel="stylesheet" href="/styles.css">
</head>
<body>
  <header class="app-header">
    <div>
      <p class="eyebrow">DEVSimPy simulation</p>
      <h1 id="model-name">Loading model...</h1>
      <p id="model-meta" class="muted"></p>
    </div>
    <button id="install-button" type="button" hidden>Install app</button>
  </header>
  <main class="layout">
    <section class="card" aria-labelledby="controls-title">
      <h2 id="controls-title">Run simulation</h2>
      <form id="simulation-form">
        <label for="duration">Duration</label>
        <input id="duration" name="duration" type="number" min="1" step="1" value="10" required>
        <label class="checkbox" for="ntl">
          <input id="ntl" name="ntl" type="checkbox">
          <span>No time limit (NTL)</span>
        </label>
        <label for="kernel">Kernel</label>
        <select id="kernel" name="kernel">
          <option value="PyDEVS">PyDEVS</option>
          <option value="PyPDEVS">PyPDEVS</option>
          <option value="BrokerDEVS">BrokerDEVS</option>
        </select>
        <button id="run-button" type="submit">Run simulation</button>
      </form>
      <p id="status" role="status" class="status">Ready.</p>
    </section>
    <section class="card" aria-labelledby="blocks-title">
      <h2 id="blocks-title">Model blocks</h2>
      <ul id="blocks" class="blocks"></ul>
    </section>
    <section class="card results" aria-labelledby="results-title">
      <h2 id="results-title">Results</h2>
      <pre id="result-output">No simulation run yet.</pre>
    </section>
  </main>
  <script src="/app.js"></script>
</body>
</html>
"""

DEFAULT_STYLES_CSS = """*{box-sizing:border-box}
:root{color-scheme:dark;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:#0f172a;color:#e2e8f0}
body{margin:0;min-height:100vh;background:radial-gradient(circle at top left,#1e3a5f,#0f172a 55%)}
.app-header{display:flex;align-items:center;justify-content:space-between;gap:1rem;padding:1.5rem clamp(1rem,4vw,3rem);border-bottom:1px solid #334155}
.eyebrow{margin:0 0 .25rem;color:#38bdf8;font-size:.8rem;font-weight:700;letter-spacing:.12em;text-transform:uppercase}
h1{margin:0;font-size:clamp(1.4rem,3vw,2.4rem)}
h2{margin-top:0;font-size:1.1rem}
.muted{color:#94a3b8;margin:.35rem 0 0}
.layout{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;padding:1.5rem clamp(1rem,4vw,3rem)}
.card{background:rgba(30,41,59,.82);border:1px solid #334155;border-radius:16px;padding:1.25rem;box-shadow:0 18px 40px rgba(2,6,23,.28)}
.results{grid-column:1/-1}
form{display:grid;gap:.65rem}
label{font-size:.85rem;color:#cbd5e1}
input,select,button{font:inherit}
input,select{width:100%;padding:.65rem .75rem;border-radius:10px;border:1px solid #475569;background:#0f172a;color:#f8fafc}
.checkbox{display:flex;align-items:center;gap:.55rem;cursor:pointer}
.checkbox input{width:auto;margin:0;accent-color:#38bdf8}
input:disabled{opacity:.55;cursor:not-allowed}
button{cursor:pointer;border:0;border-radius:10px;padding:.7rem 1rem;font-weight:700;background:#38bdf8;color:#082f49}
button:disabled{cursor:wait;opacity:.6}
#install-button{background:#1e293b;color:#e2e8f0;border:1px solid #475569}
.status{margin:1rem 0 0;color:#7dd3fc;font-size:.9rem}
.status.error{color:#fca5a5}
.blocks{list-style:none;margin:0;padding:0;display:grid;gap:.6rem}
.blocks li{padding:.7rem .8rem;border-radius:10px;background:#0f172a;border:1px solid #334155}
.blocks strong{color:#7dd3fc}
pre{margin:0;white-space:pre-wrap;word-break:break-word;background:#020617;color:#cbd5e1;padding:1rem;border-radius:10px;max-height:420px;overflow:auto;font-size:.85rem}
@media (max-width:640px){.app-header{align-items:flex-start;flex-direction:column}}
"""

DEFAULT_APP_JS = """(function () {
  "use strict";

  const state = { model: null };
  const installPrompt = { deferred: null };

  function byId(id) {
    return document.getElementById(id);
  }

  function setStatus(message, isError) {
    const node = byId("status");
    if (!node) return;
    node.textContent = message;
    node.classList.toggle("error", Boolean(isError));
  }

  function syncNtl() {
    const ntlNode = byId("ntl");
    const durationNode = byId("duration");
    if (!durationNode) return;
    const ntl = Boolean(ntlNode && ntlNode.checked);
    durationNode.disabled = ntl;
    durationNode.required = !ntl;
  }

  function formatValue(value) {
    if (value === null || value === undefined) return "";
    if (typeof value === "string") return value;
    try {
      return JSON.stringify(value);
    } catch (error) {
      return String(value);
    }
  }

  function renderModel(model) {
    state.model = model;
    const name = byId("model-name");
    const meta = byId("model-meta");
    if (name) name.textContent = model.name || "DEVSimPy model";
    if (meta) {
      const count = Array.isArray(model.blocks) ? model.blocks.length : 0;
      meta.textContent = (model.yaml_filename || "") +
        " · " + count + " block" + (count === 1 ? "" : "s") +
        " · default kernel " + (model.default_kernel || "PyDEVS");
    }
    const duration = byId("duration");
    if (duration && model.default_duration) duration.value = model.default_duration;
    const ntl = byId("ntl");
    if (ntl) ntl.checked = Boolean(model.default_ntl);
    syncNtl();
    const kernel = byId("kernel");
    if (kernel && Array.isArray(model.kernels) && model.kernels.length) {
      kernel.textContent = "";
      model.kernels.forEach(function (item) {
        const option = document.createElement("option");
        option.value = item;
        option.textContent = item;
        kernel.appendChild(option);
      });
      if (model.default_kernel) kernel.value = model.default_kernel;
    }
    renderBlocks(model.blocks || []);
  }

  function renderBlocks(blocks) {
    const list = byId("blocks");
    if (!list) return;
    list.textContent = "";
    if (!blocks.length) {
      const empty = document.createElement("li");
      empty.textContent = "No block metadata available.";
      list.appendChild(empty);
      return;
    }
    blocks.forEach(function (block) {
      const item = document.createElement("li");
      const title = document.createElement("strong");
      title.textContent = String(block.label || "block");
      item.appendChild(title);
      const args = block.args || {};
      const keys = Object.keys(args);
      if (keys.length) {
        const details = document.createElement("div");
        details.className = "muted";
        details.textContent = keys.map(function (key) {
          return key + "=" + formatValue(args[key]);
        }).join(", ");
        item.appendChild(details);
      }
      list.appendChild(item);
    });
  }

  function formatResult(data) {
    const lines = [];
    lines.push("Success: " + (data.success ? "yes" : "no"));
    lines.push("Duration: " + (data.ntl ? "No time limit (NTL)" : data.duration));
    lines.push("Kernel: " + data.kernel);
    if (data.elapsed_seconds !== undefined) {
      lines.push("Elapsed: " + Number(data.elapsed_seconds).toFixed(3) + " s");
    }
    if (data.error) lines.push("Error: " + data.error);
    if (data.report && Object.keys(data.report).length) {
      lines.push("");
      lines.push("Report:");
      lines.push(JSON.stringify(data.report, null, 2));
    }
    if (data.stdout) {
      lines.push("");
      lines.push("stdout:");
      lines.push(data.stdout);
    }
    if (data.stderr) {
      lines.push("");
      lines.push("stderr:");
      lines.push(data.stderr);
    }
    return lines.join("\\n");
  }

  async function loadModel() {
    try {
      const response = await fetch("/api/model", { cache: "no-store" });
      if (!response.ok) throw new Error("HTTP " + response.status);
      renderModel(await response.json());
      setStatus("Ready.", false);
    } catch (error) {
      setStatus("Cannot load model metadata: " + error.message, true);
    }
  }

  async function runSimulation(event) {
    if (event) event.preventDefault();
    const durationNode = byId("duration");
    const kernelNode = byId("kernel");
    const ntlNode = byId("ntl");
    const button = byId("run-button");
    const output = byId("result-output");
    const ntl = Boolean(ntlNode && ntlNode.checked);
    const duration = Number(durationNode ? durationNode.value : 0);
    if (!ntl && (!Number.isFinite(duration) || duration <= 0)) {
      setStatus("Please enter a positive simulation duration or enable NTL.", true);
      return;
    }
    const kernel = kernelNode ? kernelNode.value : "PyDEVS";
    if (button) button.disabled = true;
    if (output) output.textContent = "Running simulation...";
    setStatus(ntl ? "Simulation running without time limit (NTL)..." : "Simulation running...", false);
    const payload = { kernel: kernel, ntl: ntl };
    if (!ntl) payload.duration = duration;
    try {
      const response = await fetch("/api/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      let data;
      try {
        data = await response.json();
      } catch (error) {
        data = { success: false, error: "Invalid server response (HTTP " + response.status + ")" };
      }
      if (output) output.textContent = formatResult(data);
      setStatus(data.success ? "Simulation completed." : "Simulation failed.", !data.success);
    } catch (error) {
      if (output) output.textContent = "Request failed: " + error.message;
      setStatus("Request failed: " + error.message, true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) return;
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/service-worker.js").catch(function () {});
    });
  }

  function setupInstallButton() {
    const button = byId("install-button");
    if (!button) return;
    window.addEventListener("beforeinstallprompt", function (event) {
      event.preventDefault();
      installPrompt.deferred = event;
      button.hidden = false;
    });
    button.addEventListener("click", async function () {
      if (!installPrompt.deferred) return;
      installPrompt.deferred.prompt();
      try {
        await installPrompt.deferred.userChoice;
      } finally {
        installPrompt.deferred = null;
        button.hidden = true;
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    const form = byId("simulation-form");
    if (form) form.addEventListener("submit", runSimulation);
    const ntl = byId("ntl");
    if (ntl) ntl.addEventListener("change", syncNtl);
    syncNtl();
    setupInstallButton();
    loadModel();
  });

  registerServiceWorker();
})();
"""

DEFAULT_MANIFEST = {
	"name": "DEVSimPy Simulation",
	"short_name": "DEVSimPy",
	"description": "Progressive Web App for a standalone DEVSimPy model",
	"start_url": "/",
	"scope": "/",
	"display": "standalone",
	"background_color": "#0f172a",
	"theme_color": "#0f172a",
	"icons": [
		{
			"src": "/icon-192.png",
			"sizes": "192x192",
			"type": "image/png",
			"purpose": "any maskable",
		},
		{
			"src": "/icon-512.png",
			"sizes": "512x512",
			"type": "image/png",
			"purpose": "any maskable",
		},
	],
}

DEFAULT_SERVICE_WORKER_JS = """const CACHE_NAME = "devsimpy-pwa-v1";
const APP_SHELL = [
  "/",
  "/index.html",
  "/styles.css",
  "/app.js",
  "/manifest.webmanifest",
  "/icon-192.png",
  "/icon-512.png"
];

self.addEventListener("install", function (event) {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(function (cache) { return cache.addAll(APP_SHELL); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (key) {
        return key === CACHE_NAME ? undefined : caches.delete(key);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener("fetch", function (event) {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.indexOf("/api/") === 0) {
    event.respondWith(
      fetch(request).catch(function () {
        return new Response(
          JSON.stringify({ success: false, error: "Server unavailable (offline)" }),
          { status: 503, headers: { "Content-Type": "application/json" } }
        );
      })
    );
    return;
  }
  event.respondWith(
    fetch(request).then(function (response) {
      if (response && response.ok) {
        const copy = response.clone();
        caches.open(CACHE_NAME).then(function (cache) {
          cache.put(request, copy);
        });
      }
      return response;
    }).catch(function () {
      return caches.match(request).then(function (cached) {
        return cached || caches.match("/index.html");
      });
    })
  );
});
"""


def default_web_files():
	"""Return the fallback PWA file set."""
	return {
		"index.html": DEFAULT_INDEX_HTML.rstrip("\n") + "\n",
		"styles.css": DEFAULT_STYLES_CSS.rstrip("\n") + "\n",
		"app.js": DEFAULT_APP_JS.rstrip("\n") + "\n",
		"manifest.webmanifest": json.dumps(DEFAULT_MANIFEST, indent=2) + "\n",
		"service-worker.js": DEFAULT_SERVICE_WORKER_JS.rstrip("\n") + "\n",
	}


def _png_chunk(chunk_type, data):
	"""Return one PNG chunk."""
	return (
		struct.pack(">I", len(data))
		+ chunk_type
		+ data
		+ struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
	)


def make_pwa_icon(size=192):
	"""Return a simple PNG app icon generated without external libraries."""
	background = (15, 23, 42)
	panel = (30, 41, 59)
	accent = (56, 189, 248)
	margin = max(2, size // 6)
	center = size / 2.0
	radius = size * 0.27
	thickness = max(1.0, size * 0.025)
	rows = []

	for y in range(size):
		row = bytearray([0])

		for x in range(size):
			color = background

			if margin <= x < size - margin and margin <= y < size - margin:
				color = panel

				if (
					x < margin + max(2, size // 24)
					or x >= size - margin - max(2, size // 24)
					or y < margin + max(2, size // 24)
					or y >= size - margin - max(2, size // 24)
				):
					color = accent

			distance = math.hypot(x - center, y - center)

			if abs(distance - radius) <= thickness:
				color = accent

			if abs(x - center) <= thickness and abs(y - center) <= radius * 0.55:
				color = accent

			row.extend(color)

		rows.append(bytes(row))

	raw = b"".join(rows)
	return (
		b"\x89PNG\r\n\x1a\n"
		+ _png_chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
		+ _png_chunk(b"IDAT", zlib.compress(raw, 9))
		+ _png_chunk(b"IEND", b"")
	)


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Package runtime: HTTP server source
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

SERVER_SOURCE = r'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTTP server for a DEVSimPy PWA package.

It serves the generated web application from ./web and runs the standalone
DEVSimPy no-GUI simulator in a subprocess for /api/simulate.
"""

import ast
import json
import mimetypes
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
CONFIG_PATH = os.path.join(BASE_DIR, "pwa_config.json")

MAX_BODY_BYTES = 1024 * 1024
MAX_OUTPUT_CHARS = 20000
KERNELS = ("PyDEVS", "PyPDEVS", "BrokerDEVS")

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as stream:
        return json.load(stream)


def parse_json_report(text):
    text = (text or "").strip()
    if not text:
        return None
    candidates = [text]
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start:end + 1])
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            candidates.append(line)
    for candidate in candidates:
        value = None
        try:
            value = json.loads(candidate)
        except (TypeError, ValueError):
            try:
                value = ast.literal_eval(candidate)
            except (TypeError, ValueError, SyntaxError):
                continue
        if isinstance(value, dict):
            return value
    return None


def simulation_timeout():
    """Return the subprocess timeout in seconds, or None when disabled."""
    timeout_text = os.environ.get("SIMULATION_TIMEOUT", "300").strip().lower()
    if timeout_text in ("0", "none", "off", "no", "false", "inf", "infinity"):
        return None
    try:
        return max(1.0, float(timeout_text))
    except ValueError:
        return 300.0


def run_simulation(duration, kernel, ntl=False):
    ntl = bool(ntl)
    if ntl:
        duration = None
    config = load_config()
    yaml_name = config.get("yaml") or config.get("model_yaml") or ""
    model_path = os.path.join(BASE_DIR, yaml_name)
    if not yaml_name or not os.path.exists(model_path):
        return {
            "success": False,
            "duration": duration,
            "ntl": ntl,
            "kernel": kernel,
            "error": "Model YAML file is missing from the package.",
            "stdout": "",
            "stderr": "",
            "report": {},
        }, 500

    sim_name = "pwa_%d_%d" % (os.getpid(), time.time_ns())
    command = [
        sys.executable,
        os.path.join(BASE_DIR, "devsimpy-nogui.py"),
        model_path,
        "ntl" if ntl else str(duration),
        "-kernel",
        kernel,
        "-name",
        sim_name,
    ]
    timeout = simulation_timeout()

    started = time.time()
    try:
        completed = subprocess.run(
            command,
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        elapsed = time.time() - started
        stdout = error.stdout if isinstance(error.stdout, str) else ""
        stderr = error.stderr if isinstance(error.stderr, str) else ""
        return {
            "success": False,
            "duration": duration,
            "ntl": ntl,
            "kernel": kernel,
            "elapsed_seconds": round(elapsed, 4),
            "error": "Simulation timed out after %.1f s." % timeout,
            "stdout": stdout[-MAX_OUTPUT_CHARS:],
            "stderr": stderr[-MAX_OUTPUT_CHARS:],
            "report": {},
        }, 504
    except OSError as error:
        elapsed = time.time() - started
        return {
            "success": False,
            "duration": duration,
            "ntl": ntl,
            "kernel": kernel,
            "elapsed_seconds": round(elapsed, 4),
            "error": "Cannot start the simulator: %s" % error,
            "stdout": "",
            "stderr": "",
            "report": {},
        }, 500

    elapsed = time.time() - started
    stdout = (completed.stdout or "")[-MAX_OUTPUT_CHARS:]
    stderr = (completed.stderr or "")[-MAX_OUTPUT_CHARS:]
    report_path = os.path.join(BASE_DIR, "logs", sim_name + ".report")
    report = None
    try:
        with open(report_path, encoding="utf-8") as stream:
            report = json.loads(stream.read())
    except (OSError, ValueError):
        report = None
    finally:
        try:
            os.remove(report_path)
        except OSError:
            pass
    if not isinstance(report, dict):
        report = parse_json_report(stdout)
    if not isinstance(report, dict):
        report = {}
    success = completed.returncode == 0
    if report.get("success") is False:
        success = False
    result = {
        "success": success,
        "duration": duration,
        "ntl": ntl,
        "kernel": kernel,
        "elapsed_seconds": round(elapsed, 4),
        "returncode": completed.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "report": report,
    }
    if not success and not stderr:
        result["error"] = "Simulation process exited with code %s." % completed.returncode
    return result, 200


class PWARequestHandler(BaseHTTPRequestHandler):
    server_version = "DEVSimPyPWA/1.0"

    def log_message(self, format, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_static(self, relative_path):
        relative_path = unquote(relative_path).lstrip("/") or "index.html"
        if relative_path.endswith("/"):
            relative_path += "index.html"
        web_root = os.path.realpath(WEB_DIR)
        candidate = os.path.realpath(os.path.join(web_root, relative_path))
        if candidate != web_root and not candidate.startswith(web_root + os.sep):
            self.send_error(403)
            return
        if os.path.isdir(candidate):
            candidate = os.path.join(candidate, "index.html")
        if not os.path.isfile(candidate) and "." not in os.path.basename(relative_path):
            candidate = os.path.join(web_root, "index.html")
        if not os.path.isfile(candidate):
            self.send_error(404)
            return
        extension = os.path.splitext(candidate)[1].lower()
        content_type = MIME_OVERRIDES.get(extension) or mimetypes.guess_type(candidate)[0] or "application/octet-stream"
        with open(candidate, "rb") as stream:
            body = stream.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if os.path.basename(candidate) in ("index.html", "service-worker.js"):
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/health":
            self.send_json({"status": "ok"})
            return
        if path == "/api/model":
            try:
                config = load_config()
            except (OSError, ValueError) as error:
                self.send_json({"success": False, "error": "Cannot read package configuration: %s" % error}, 500)
                return
            model = config.get("model") or {}
            default_ntl = config.get("default_ntl", False)
            if isinstance(default_ntl, str):
                default_ntl = default_ntl.strip().lower() in ("1", "true", "yes", "on")
            else:
                default_ntl = bool(default_ntl)
            self.send_json({
                "name": model.get("name") or "DEVSimPy model",
                "yaml_filename": config.get("yaml") or model.get("yaml_filename") or "",
                "default_kernel": config.get("default_kernel") or "PyDEVS",
                "default_duration": config.get("default_duration") or 10,
                "default_ntl": default_ntl,
                "kernels": list(KERNELS),
                "blocks": model.get("blocks") or [],
                "block_count": model.get("block_count") or len(model.get("blocks") or []),
                "api": {
                    "health": "/api/health",
                    "model": "/api/model",
                    "simulate": "/api/simulate",
                },
            })
            return
        if path == "/api/simulate":
            self.send_json({"success": False, "error": "Use POST for /api/simulate."}, 405)
            return
        self.send_static(path)

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/simulate":
            self.send_json({"success": False, "error": "Not found."}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self.send_json({"success": False, "error": "Invalid Content-Length."}, 400)
            return
        if length <= 0 or length > MAX_BODY_BYTES:
            self.send_json({"success": False, "error": "Invalid JSON request body."}, 400)
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self.send_json({"success": False, "error": "Request body must be valid JSON."}, 400)
            return
        if not isinstance(payload, dict):
            self.send_json({"success": False, "error": "Request body must be a JSON object."}, 400)
            return
        ntl_value = payload.get("ntl", False)
        if isinstance(ntl_value, bool):
            ntl = ntl_value
        elif isinstance(ntl_value, str):
            ntl_text = ntl_value.strip().lower()
            if ntl_text in ("1", "true", "yes", "on"):
                ntl = True
            elif ntl_text in ("0", "false", "no", "off", ""):
                ntl = False
            else:
                self.send_json({"success": False, "error": "ntl must be a boolean."}, 400)
                return
        else:
            self.send_json({"success": False, "error": "ntl must be a boolean."}, 400)
            return
        duration_raw = payload.get("duration")
        if isinstance(duration_raw, str) and duration_raw.strip().lower() in ("ntl", "inf", "infinity"):
            ntl = True
        if ntl:
            duration = None
        else:
            try:
                duration_value = float(duration_raw if duration_raw is not None else 0)
            except (TypeError, ValueError):
                self.send_json({"success": False, "error": "duration must be a number."}, 400)
                return
            if not (duration_value > 0) or duration_value != duration_value or duration_value == float("inf"):
                self.send_json({"success": False, "error": "duration must be a positive finite number."}, 400)
                return
            duration = int(duration_value)
            if duration < 1:
                duration = 1
        kernel = str(payload.get("kernel") or "PyDEVS")
        if kernel not in KERNELS:
            self.send_json({"success": False, "error": "Invalid kernel. Use one of: %s" % ", ".join(KERNELS)}, 400)
            return
        result, status = run_simulation(duration, kernel, ntl=ntl)
        self.send_json(result, status)


def main():
    try:
        config = load_config()
    except (OSError, ValueError):
        config = {}
    try:
        port = int(os.environ.get("PORT") or config.get("port") or 8000)
    except (TypeError, ValueError):
        port = 8000
    port = max(1, min(65535, port))
    host = os.environ.get("HOST") or "0.0.0.0"
    server = ThreadingHTTPServer((host, port), PWARequestHandler)
    sys.stdout.write("DEVSimPy PWA server listening on http://%s:%s\n" % (host, port))
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
'''


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Package builder
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


class PWAStandaloneNoGUI(StandaloneNoGUI):
	"""Build a standalone ZIP package that also contains a PWA web app."""

	def __init__(
		self,
		yaml=None,
		outfn="devsimpy-pwa.zip",
		web_files=None,
		model_meta=None,
		format="Minimal",
		outdir=None,
		sim_time=str(DEFAULT_DURATION),
		ntl=False,
		rt=False,
		kernel="PyDEVS",
		port=DEFAULT_PORT,
		enable_log=False,
	):
		outdir = os.getcwd() if outdir is None else outdir
		self.web_files = normalize_generated_web_files(web_files or default_web_files())
		self.model_meta = model_meta or collect_model_metadata(yaml)
		self.port = int(port)
		self.ntl = bool(ntl)

		super().__init__(
			yaml=yaml,
			outfn=outfn,
			format=format,
			outdir=outdir,
			add_sim_kernel=True,
			add_dockerfile=True,
			sim_time=sim_time,
			rt=bool(rt) and not self.ntl,
			kernel=kernel,
			enable_log=enable_log,
		)

	def _slug(self):
		base = os.path.splitext(os.path.basename(self.yaml))[0].lower()
		slug = re.sub(r"[^a-z0-9_-]+", "-", base).strip("-")
		return slug or "devsimpy-model"

	def GetDockerSpec(self):
		"""Return the Dockerfile running the PWA server."""
		return (
			"FROM python:3.13-slim\n\n"
			"ENV PYTHONDONTWRITEBYTECODE=1 \\\n"
			"    PYTHONUNBUFFERED=1\n\n"
			"WORKDIR /app\n\n"
			"RUN apt-get update && apt-get install -y --no-install-recommends build-essential \\\n"
			"    && rm -rf /var/lib/apt/lists/*\n\n"
			"COPY requirements-devsimpy-nogui.txt /app/requirements-devsimpy-nogui.txt\n"
			"RUN pip install --no-cache-dir -r requirements-devsimpy-nogui.txt\n\n"
			"COPY . /app\n\n"
			f"EXPOSE {self.port}\n"
			f"ENV PORT={self.port}\n\n"
			"CMD [\"python\", \"server.py\"]\n"
		)

	def GetDockerComposeSpec(self):
		"""Return a docker-compose file exposing the PWA port."""
		slug = self._slug()
		return (
			"services:\n"
			f"  {slug}:\n"
			f"    container_name: {slug}-pwa\n"
			"    build: .\n"
			f"    image: {slug}-pwa:latest\n"
			"    ports:\n"
			f"      - \"{self.port}:{self.port}\"\n"
			"    environment:\n"
			f"      PORT: \"{self.port}\"\n"
			"    restart: unless-stopped\n"
		)

	def GetConfigSpec(self):
		"""Return the config.json embedded in the package."""
		data = {
			"simulation": [
				{
					"ntl": self.ntl,
					"duration": None if self.ntl else str(self.sim_time),
					"kernel": self.kernel,
					"rt": self.rt,
				}
			]
		}
		return json.dumps(data)

	def _pwa_config(self):
		return {
			"model": self.model_meta,
			"yaml": os.path.basename(self.yaml),
			"default_kernel": self.kernel,
			"default_duration": _config_int(self.sim_time, DEFAULT_DURATION, "default_duration"),
			"default_ntl": self.ntl,
			"port": self.port,
		}

	def _readme(self):
		slug = self._slug()
		model_name = self.model_meta.get("name") or slug
		return (
			f"# {model_name} PWA package\n\n"
			"This archive was generated by the DEVSimPy PWA Web App Generator.\n"
			"It contains the generated Progressive Web App, the model YAML file,\n"
			"the standalone DEVSimPy no-GUI simulator and Docker files.\n\n"
			"## Run with Docker\n\n"
			"```sh\n"
			"docker compose up --build\n"
			"# or\n"
			f"docker build -t {slug}-pwa .\n"
			f"docker run --rm -p {self.port}:{self.port} {slug}-pwa\n"
			"```\n\n"
			f"Open http://localhost:{self.port} in a browser. The app can be\n"
			"installed from the browser (PWA).\n\n"
			"## Run without Docker\n\n"
			"```sh\n"
			"python -m pip install -r requirements-devsimpy-nogui.txt\n"
			"python server.py\n"
			"```\n\n"
			"Set the PORT environment variable to change the listening port.\n\n"
			"## Package layout\n\n"
			"- `web/`: generated PWA (index.html, styles.css, app.js, manifest, service worker)\n"
			"- `server.py`: standard-library HTTP server exposing the PWA and simulation API\n"
			"- `devsimpy-nogui.py`: standalone DEVSimPy simulator entry point\n"
			f"- `{os.path.basename(self.yaml)}`: model used by the simulator\n"
			"- `Dockerfile` and `docker-compose.yml`: container deployment\n\n"
			"## API\n\n"
			"- `GET /api/health`: server status\n"
			"- `GET /api/model`: model metadata, blocks and default NTL setting\n"
			"- `POST /api/simulate`: run a simulation with "
			"`{\"duration\": 10, \"kernel\": \"PyDEVS\", \"ntl\": false}`; "
			"use `{\"ntl\": true, \"kernel\": \"PyDEVS\"}` for a simulation "
			"without time limit (NTL)\n\n"
			"The server applies a subprocess timeout of 300 seconds by default. "
			"Set `SIMULATION_TIMEOUT=0` to disable this timeout for long "
			"no-time-limit simulations.\n"
		)

	def _append_pwa_files(self):
		zip_path = os.path.join(self.outdir, self.outfn)
		files = normalize_generated_web_files(self.web_files)

		with zipfile.ZipFile(
			zip_path, mode="a", compression=zipfile.ZIP_DEFLATED
		) as archive:
			for name in REQUIRED_WEB_FILES:
				archive.writestr(f"web/{name}", files[name])

			archive.writestr("web/icon-192.png", make_pwa_icon(192))
			archive.writestr("web/icon-512.png", make_pwa_icon(512))
			archive.writestr("server.py", SERVER_SOURCE)
			archive.writestr(
				"pwa_config.json",
				json.dumps(self._pwa_config(), indent=2, ensure_ascii=False, default=str) + "\n",
			)
			archive.writestr("README.md", self._readme())
			archive.writestr(".dockerignore", "__pycache__/\n*.pyc\n.git/\n")

	def BuildZipPackage(self):
		"""Build the standalone archive and append the PWA runtime files."""
		if not super().BuildZipPackage():
			return False

		try:
			self._append_pwa_files()
		except Exception as error:
			sys.stderr.write(f"[pwa_exporter] cannot append PWA files: {error}\n")
			return False

		return True


def build_pwa_package(
	yaml_path,
	prompt,
	outdir=None,
	zip_name=None,
	web_files=None,
	adapter=None,
	parent=None,
	format=DEFAULT_FORMAT,
	sim_time=DEFAULT_DURATION,
	ntl=False,
	kernel=DEFAULT_KERNEL,
	port=DEFAULT_PORT,
	rt=False,
	enable_log=False,
	on_token=None,
	on_status=None,
	stop_event=None,
):
	"""Generate (if needed) the PWA files and build the complete ZIP package.

	Returns the absolute path of the created ZIP file.
	"""
	if not yaml_path or not os.path.exists(yaml_path):
		raise PWAWebAppError(_("The model YAML file does not exist."))

	if not str(yaml_path).lower().endswith(".yaml"):
		raise PWAWebAppError(_("The model file must be a .yaml file."))

	if not zip_name:
		base = os.path.splitext(os.path.basename(yaml_path))[0]
		zip_name = f"{base}-pwa.zip"

	if not str(zip_name).lower().endswith(".zip"):
		raise PWAWebAppError(_("The package name must end with .zip."))

	outdir = os.getcwd() if outdir is None else outdir
	os.makedirs(outdir, exist_ok=True)
	model_meta = collect_model_metadata(yaml_path)

	if web_files is None:
		if on_status is not None:
			on_status(_("Generating web application with AI..."))

		if adapter is None:
			adapter = get_selected_adapter(parent=parent)

		web_files = generate_ai_web_files(
			prompt,
			model_meta,
			adapter,
			on_token=on_token,
			stop_event=stop_event,
		)
	else:
		web_files = normalize_generated_web_files(web_files)

	if stop_event is not None and stop_event.is_set():
		raise PWAWebAppError(_("Package generation was stopped."))

	if on_status is not None:
		on_status(_("Building standalone PWA package..."))

	builder = PWAStandaloneNoGUI(
		yaml=yaml_path,
		outfn=zip_name,
		web_files=web_files,
		model_meta=model_meta,
		format=format,
		outdir=outdir,
		sim_time=str(sim_time),
		ntl=bool(ntl),
		rt=bool(rt) and not bool(ntl),
		kernel=kernel if kernel in KERNELS else DEFAULT_KERNEL,
		port=int(port),
		enable_log=bool(enable_log),
	)

	if not builder.BuildZipPackage():
		raise PWAWebAppError(_("The PWA package could not be built."))

	if on_status is not None:
		on_status(_("Package generated."))

	return os.path.abspath(os.path.join(outdir, zip_name))


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# wxPython user interface
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


class PWASettingsDialog(wx.Dialog):
	"""Plug-in settings edited from the Preferences Manager."""

	def __init__(self, parent, config):
		super().__init__(
			parent,
			wx.NewIdRef(),
			_("PWA Exporter Settings"),
			style=wx.DEFAULT_DIALOG_STYLE,
		)
		panel = wx.Panel(self)
		root = wx.BoxSizer(wx.VERTICAL)
		grid = wx.FlexGridSizer(rows=5, cols=2, vgap=8, hgap=12)
		grid.AddGrowableCol(1, 1)

		grid.Add(
			wx.StaticText(panel, label=_("Default HTTP port:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.port_spin = wx.SpinCtrl(
			panel,
			min=CONFIG_LIMITS["port"][0],
			max=CONFIG_LIMITS["port"][1],
			initial=int(config.get("port", DEFAULT_PORT)),
		)
		grid.Add(self.port_spin, 1, wx.EXPAND)

		grid.Add(
			wx.StaticText(panel, label=_("Default simulation duration:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.duration_spin = wx.SpinCtrl(
			panel,
			min=CONFIG_LIMITS["default_duration"][0],
			max=CONFIG_LIMITS["default_duration"][1],
			initial=int(config.get("default_duration", DEFAULT_DURATION)),
		)
		grid.Add(self.duration_spin, 1, wx.EXPAND)

		grid.Add(
			wx.StaticText(panel, label=_("Default NTL (no time limit):")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.default_ntl_cb = wx.CheckBox(panel)
		self.default_ntl_cb.SetValue(bool(config.get("default_ntl", False)))
		self.default_ntl_cb.SetToolTip(
			_("Start the exporter with No Time Limit (NTL) enabled")
		)
		grid.Add(self.default_ntl_cb, 0, wx.ALIGN_CENTER_VERTICAL)
		grid.Add(
			wx.StaticText(panel, label=_("Default kernel:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.kernel_choice = wx.Choice(panel, choices=list(KERNELS))
		self.kernel_choice.SetStringSelection(
			config.get("default_kernel", DEFAULT_KERNEL)
		)
		grid.Add(self.kernel_choice, 1, wx.EXPAND)

		grid.Add(
			wx.StaticText(panel, label=_("Default package format:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.format_choice = wx.Choice(panel, choices=list(FORMATS))
		self.format_choice.SetStringSelection(
			config.get("default_format", DEFAULT_FORMAT)
		)
		grid.Add(self.format_choice, 1, wx.EXPAND)

		root.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
		buttons = wx.BoxSizer(wx.HORIZONTAL)
		ok_button = wx.Button(panel, wx.ID_OK, _("OK"))
		ok_button.SetDefault()
		cancel_button = wx.Button(panel, wx.ID_CANCEL, _("Cancel"))
		buttons.AddStretchSpacer(1)
		buttons.Add(ok_button, 0, wx.RIGHT, 6)
		buttons.Add(cancel_button, 0)
		root.Add(buttons, 0, wx.EXPAND | wx.ALL, 12)
		panel.SetSizer(root)
		outer = wx.BoxSizer(wx.VERTICAL)
		outer.Add(panel, 1, wx.EXPAND)
		self.SetSizer(outer)
		self.Fit()
		self.SetMinSize(self.GetSize())
		self.CentreOnParent()
		self.default_ntl_cb.Bind(wx.EVT_CHECKBOX, self._on_ntl_changed)
		self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
		self.Bind(wx.EVT_BUTTON, self._on_cancel, id=wx.ID_CANCEL)
		self._on_ntl_changed(None)

	def _on_ntl_changed(self, event):
		self.duration_spin.Enable(not self.default_ntl_cb.GetValue())
		if event is not None:
			event.Skip()

	def _on_ok(self, event):
		self.EndModal(wx.ID_OK)

	def _on_cancel(self, event):
		self.EndModal(wx.ID_CANCEL)

	def values(self):
		return {
			"port": int(self.port_spin.GetValue()),
			"default_duration": int(self.duration_spin.GetValue()),
			"default_ntl": bool(self.default_ntl_cb.GetValue()),
			"default_kernel": self.kernel_choice.GetStringSelection() or DEFAULT_KERNEL,
			"default_format": self.format_choice.GetStringSelection() or DEFAULT_FORMAT,
		}


class PWAExporterFrame(wx.Frame):
	"""Frame used to generate a PWA package from the current model."""

	last_opened_directory = "."

	def __init__(self, *args, **kw):
		self.yaml = kw.pop("yaml", None)

		if self.yaml and os.path.exists(self.yaml):
			self.model_meta = collect_model_metadata(self.yaml)
			self.yaml_model_name = self.model_meta.get("name") or "model"
		else:
			self.yaml = self.yaml or ""
			self.model_meta = {
				"name": "model",
				"yaml_filename": "",
				"blocks": [],
				"block_count": 0,
			}
			self.yaml_model_name = "model"

		super().__init__(*args, **kw)
		self._running = False
		self._closed = False
		self._pending_close = False
		self._stop_event = threading.Event()
		self._adapter = None
		self._ai_chars = 0
		self._timer = None
		self._build_ui()
		self._apply_config_defaults()
		self.Centre()
		self.Bind(wx.EVT_CLOSE, self._on_close)

	def _build_ui(self):
		try:
			icon = wx.Icon()
			icon.CopyFromBitmap(load_and_resize_image("properties.png"))
			self.SetIcon(icon)
		except Exception:  # noqa: S110
			pass

		self.SetTitle(WINDOW_TITLE)
		self.SetSize((820, 860))
		self.SetMinSize((700, 680))

		panel = wx.Panel(self)
		self.panel = panel
		main = wx.BoxSizer(wx.VERTICAL)

		header = wx.BoxSizer(wx.HORIZONTAL)
		title = wx.StaticText(panel, label=WINDOW_TITLE)
		font = title.GetFont()
		font.PointSize += 2
		title.SetFont(font.Bold())
		help_button = wx.Button(panel, wx.ID_HELP, "?", size=(30, 30))
		help_button.SetToolTip(_("Show help about PWA package generation"))
		header.Add(title, 0, wx.ALIGN_CENTER_VERTICAL)
		header.AddStretchSpacer()
		header.Add(help_button, 0, wx.ALIGN_CENTER_VERTICAL)
		main.Add(header, 0, wx.ALL | wx.EXPAND, 12)

		provider_label = wx.StaticText(
			panel, label=_("AI provider: ") + provider_text()
		)
		main.Add(provider_label, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
		self.provider_label = provider_label

		model_static = wx.StaticBox(panel, label=_("Model"))
		model_box = wx.StaticBoxSizer(model_static, wx.VERTICAL)
		model_text = (
			self.yaml
			if self.yaml
			else _("No model YAML file selected")
		)
		model_label = wx.StaticText(model_static, label=model_text)
		model_label.SetToolTip(model_text)
		model_box.Add(model_label, 0, wx.ALL, 8)
		block_text = _("Blocks: ") + str(self.model_meta.get("block_count", 0))
		blocks_label = wx.StaticText(model_static, label=block_text)
		model_box.Add(blocks_label, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
		main.Add(model_box, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

		prompt_static = wx.StaticBox(panel, label=_("Web app prompt"))
		prompt_box = wx.StaticBoxSizer(prompt_static, wx.VERTICAL)
		prompt_label = wx.StaticText(
			prompt_static,
			label=_(
				"Describe the interface you want (layout, charts, controls, theme...):"
			),
		)
		prompt_box.Add(prompt_label, 0, wx.ALL, 6)
		self._prompt = wx.TextCtrl(
			prompt_static,
			value="",
			style=wx.TE_MULTILINE | wx.TE_WORDWRAP,
		)
		self._prompt.SetMinSize((-1, 120))
		self._prompt.SetHint(
			_(
				"Example: a dashboard with a large Run button, a duration slider, "
				"model blocks in cards and a live results panel with a dark theme."
			)
		)
		prompt_box.Add(self._prompt, 1, wx.EXPAND | wx.ALL, 6)
		main.Add(prompt_box, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

		config_static = wx.StaticBox(panel, label=_("Package Configuration"))
		config_box = wx.StaticBoxSizer(config_static, wx.VERTICAL)
		grid = wx.FlexGridSizer(rows=3, cols=2, vgap=8, hgap=10)
		grid.AddGrowableCol(1, 1)

		grid.Add(
			wx.StaticText(config_static, label=_("Filename:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self._tc = wx.TextCtrl(
			config_static,
			value=f"{self.yaml_model_name}-pwa.zip",
			validator=ZipNameValidator(),
		)
		self._tc.SetToolTip(_("Must end with .zip"))
		grid.Add(self._tc, 1, wx.EXPAND)

		grid.Add(
			wx.StaticText(config_static, label=_("Directory:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self._dbb = filebrowse.DirBrowseButton(
			config_static,
			-1,
			labelText="",
			buttonText=_("Browse..."),
			startDirectory=PWAExporterFrame.last_opened_directory,
			toolTip=_("Select a target directory to create the PWA package"),
			dialogTitle=_("Choose a directory"),
		)
		grid.Add(self._dbb, 1, wx.EXPAND)

		grid.Add(
			wx.StaticText(config_static, label=_("Format:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.format = wx.Choice(config_static, choices=list(FORMATS))
		self.format.SetSelection(0)
		grid.Add(self.format, 1, wx.EXPAND)
		config_box.Add(grid, 0, wx.EXPAND | wx.ALL, 8)
		main.Add(config_box, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

		options_static = wx.StaticBox(panel, label=_("Simulation and PWA Options"))
		options_box = wx.StaticBoxSizer(options_static, wx.VERTICAL)
		options_grid = wx.FlexGridSizer(rows=3, cols=4, vgap=8, hgap=10)
		options_grid.AddGrowableCol(1, 1)

		options_grid.Add(
			wx.StaticText(options_static, label=_("Kernel:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.kernel = wx.Choice(options_static, choices=list(KERNELS))
		self.kernel.SetSelection(0)
		options_grid.Add(self.kernel, 1, wx.EXPAND)

		options_grid.Add(
			wx.StaticText(options_static, label=_("Default duration:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.duration = wx.SpinCtrl(
			options_static,
			min=CONFIG_LIMITS["default_duration"][0],
			max=CONFIG_LIMITS["default_duration"][1],
			initial=DEFAULT_DURATION,
		)
		options_grid.Add(self.duration, 1, wx.EXPAND)

		options_grid.Add(
			wx.StaticText(options_static, label=_("HTTP port:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.port = wx.SpinCtrl(
			options_static,
			min=CONFIG_LIMITS["port"][0],
			max=CONFIG_LIMITS["port"][1],
			initial=DEFAULT_PORT,
		)
		options_grid.Add(self.port, 1, wx.EXPAND)

		self._cb_ntl = wx.CheckBox(options_static, label=_("No Time Limit (NTL)"))
		self._cb_ntl.SetToolTip(
			_("Run the simulation until all models are idle (no fixed duration)")
		)
		options_grid.Add(self._cb_ntl, 0, wx.ALIGN_CENTER_VERTICAL)

		self._cb4 = wx.CheckBox(options_static, label=_("Real Time"))
		self._cb4.SetToolTip(_("Real time mode (only with PyPDEVS, incompatible with NTL)"))
		options_grid.Add(self._cb4, 0, wx.ALIGN_CENTER_VERTICAL)

		self._cb_log = wx.CheckBox(options_static, label=_("Enable Logging"))
		self._cb_log.SetToolTip(_("Enable detailed logging during package generation"))
		options_grid.Add(self._cb_log, 0, wx.ALIGN_CENTER_VERTICAL)

		docker_note = wx.StaticText(
			options_static,
			label=_("The standalone simulator and Docker files are always included."),
		)
		options_grid.Add(docker_note, 0, wx.ALIGN_CENTER_VERTICAL)

		options_box.Add(options_grid, 0, wx.EXPAND | wx.ALL, 8)
		main.Add(options_box, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

		status_static = wx.StaticBox(panel, label=_("Build status"))
		status_box = wx.StaticBoxSizer(status_static, wx.VERTICAL)
		self._gauge = wx.Gauge(status_static, range=100, size=(-1, 14))
		status_box.Add(self._gauge, 0, wx.EXPAND | wx.ALL, 6)
		self._status = wx.StaticText(status_static, label=_("Ready."))
		status_box.Add(self._status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
		self._log = wx.TextCtrl(
			status_static,
			value="",
			style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
		)
		self._log.SetMinSize((-1, 90))
		status_box.Add(self._log, 1, wx.EXPAND | wx.ALL, 6)
		main.Add(status_box, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

		buttons = wx.BoxSizer(wx.HORIZONTAL)
		self._cancel_button = wx.Button(panel, wx.ID_CANCEL, _("Cancel"))
		self._ok_button = wx.Button(panel, wx.ID_OK, _("Generate Package"))
		self._ok_button.SetDefault()
		buttons.Add(self._cancel_button)
		buttons.Add(self._ok_button, 0, wx.LEFT, 6)
		main.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 12)

		panel.SetSizer(main)

		self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
		self.Bind(wx.EVT_BUTTON, self._on_cancel, id=wx.ID_CANCEL)
		self.Bind(wx.EVT_BUTTON, self._on_help, id=wx.ID_HELP)
		self.Bind(
			wx.EVT_CHOICE,
			self._on_kernel_changed,
			id=self.kernel.GetId(),
		)
		self._cb_ntl.Bind(wx.EVT_CHECKBOX, self._on_ntl_changed)
		self._prompt.SetFocus()

	def _apply_config_defaults(self):
		config = plugin_config()
		self.port.SetValue(int(config.get("port", DEFAULT_PORT)))
		self.duration.SetValue(
			int(config.get("default_duration", DEFAULT_DURATION))
		)
		self._cb_ntl.SetValue(bool(config.get("default_ntl", False)))
		self.kernel.SetStringSelection(
			config.get("default_kernel", DEFAULT_KERNEL)
		)
		self.format.SetStringSelection(
			config.get("default_format", DEFAULT_FORMAT)
		)
		self._on_kernel_changed(None)
		self._on_ntl_changed(None)

	def _on_kernel_changed(self, event):
		selected = self.kernel.GetStringSelection()
		ntl = bool(self._cb_ntl.GetValue())
		real_time_allowed = selected == "PyPDEVS" and not ntl and not self._running
		self._cb4.Enable(real_time_allowed)

		if not real_time_allowed:
			self._cb4.SetValue(False)

		if event is not None:
			event.Skip()

	def _on_ntl_changed(self, event):
		ntl = bool(self._cb_ntl.GetValue())
		self.duration.Enable(not ntl and not self._running)
		self._on_kernel_changed(None)

		if event is not None:
			event.Skip()

	def _set_running(self, running):
		self._running = running

		for control in (
			self._prompt,
			self._tc,
			self._dbb,
			self.format,
			self.kernel,
			self.duration,
			self.port,
			self._cb_ntl,
			self._cb4,
			self._cb_log,
			self._ok_button,
			self._cancel_button,
		):
			if control is not None:
				control.Enable(not running)

		if not running:
			self._on_ntl_changed(None)

		self._cancel_button.SetLabel(_("Stop") if running else _("Cancel"))

		if running:
			if self._timer is None:
				self._timer = wx.Timer(self)
				self.Bind(wx.EVT_TIMER, self._on_timer, self._timer)
			self._timer.Start(150)
			self._gauge.Pulse()
		else:
			if self._timer is not None:
				self._timer.Stop()
			self._gauge.SetValue(0)

	def _on_timer(self, event):
		if self._running:
			self._gauge.Pulse()

	def _set_status(self, text):
		if self._closed:
			return

		self._status.SetLabel(str(text))

	def _append_log(self, text):
		if self._closed:
			return

		if self._log.GetLastPosition() < 60000:
			self._log.AppendText(str(text))

		self._log.ShowPosition(self._log.GetLastPosition())

	def _on_ai_token(self, token):
		if self._closed:
			return

		if not isinstance(token, str):
			token = str(token)

		self._ai_chars += len(token)
		self._append_log(token)

		if self._running:
			self._status.SetLabel(
				_("Generating web application with AI... (%d characters)") % self._ai_chars
			)

	def _on_ok(self, event):
		if self._running:
			return

		if not self.yaml or not os.path.exists(self.yaml):
			wx.MessageBox(
				_("No model YAML file is available. Open a diagram first."),
				WINDOW_TITLE,
				wx.OK | wx.ICON_ERROR,
				self,
			)
			return

		prompt = self._prompt.GetValue().strip()

		if not prompt:
			wx.MessageBox(
				_("Please describe the web interface you want to generate."),
				WINDOW_TITLE,
				wx.OK | wx.ICON_WARNING,
				self,
			)
			self._prompt.SetFocus()
			return

		if not self._tc.GetValidator().Validate(self._tc):
			return

		zip_name = self._tc.GetValue()
		outdir = self._dbb.GetValue().strip()

		if not outdir:
			wx.MessageBox(
				_("Please select an output directory."),
				WINDOW_TITLE,
				wx.OK | wx.ICON_ERROR,
				self,
			)
			return

		if not os.path.isdir(outdir):
			try:
				os.makedirs(outdir, exist_ok=True)
			except OSError as error:
				wx.MessageBox(
					_("Cannot create the output directory:") + "\n" + str(error),
					WINDOW_TITLE,
					wx.OK | wx.ICON_ERROR,
					self,
				)
				return

		self._adapter = get_selected_adapter(self)

		if self._adapter is None:
			wx.MessageBox(
				_(
					"No AI provider is configured. Select one in "
					"Preferences > AI before generating a PWA."
				),
				WINDOW_TITLE,
				wx.OK | wx.ICON_WARNING,
				self,
			)
			return

		PWAExporterFrame.last_opened_directory = outdir
		self._stop_event.clear()
		self._ai_chars = 0
		self._log.SetValue("")
		self._status.SetLabel(_("Generating web application with AI..."))
		self._set_running(True)

		params = {
			"yaml": self.yaml,
			"prompt": prompt,
			"outdir": outdir,
			"zip_name": zip_name,
			"format": self.format.GetStringSelection(),
			"sim_time": int(self.duration.GetValue()),
			"ntl": bool(self._cb_ntl.GetValue()),
			"kernel": self.kernel.GetStringSelection(),
			"port": int(self.port.GetValue()),
			"rt": bool(self._cb4.GetValue()),
			"enable_log": bool(self._cb_log.GetValue()),
		}

		threading.Thread(
			target=self._generate_worker,
			args=(params,),
			name="DEVSimPyPWAExporter",
			daemon=True,
		).start()

	def _generate_worker(self, params):
		"""Ask the AI for the web files (network/streaming in a worker thread)."""
		try:
			web_files = generate_ai_web_files(
				params["prompt"],
				self.model_meta,
				self._adapter,
				on_token=lambda token: wx.CallAfter(self._on_ai_token, token),
				stop_event=self._stop_event,
			)
		except Exception as error:
			wx.CallAfter(self._on_generation_failed, str(error))
		else:
			### packaging uses wx objects (diagram loading): keep it on the GUI thread
			wx.CallAfter(self._on_web_files_ready, params, web_files)

	def _on_web_files_ready(self, params, web_files):
		if self._closed:
			return

		if self._stop_event.is_set():
			self._on_generation_failed(_("Web application generation was stopped."))
			return

		self._set_status(_("Building standalone PWA package..."))
		wait = None

		try:
			if getattr(builtins, "GUI_FLAG", True):
				wait = wx.BusyCursor()

			path = build_pwa_package(
				yaml_path=params["yaml"],
				prompt=params["prompt"],
				outdir=params["outdir"],
				zip_name=params["zip_name"],
				web_files=web_files,
				adapter=self._adapter,
				parent=self,
				format=params["format"],
				sim_time=params["sim_time"],
				ntl=params["ntl"],
				kernel=params["kernel"],
				port=params["port"],
				rt=params["rt"],
				enable_log=params["enable_log"],
				on_status=self._set_status,
				stop_event=self._stop_event,
			)
		except Exception as error:
			self._on_generation_failed(str(error))
		else:
			self._on_generation_done(path)
		finally:
			if wait is not None:
				del wait

	def _on_generation_done(self, path):
		if self._closed:
			return

		self._set_running(False)
		self._append_log("\n" + _("Package created:") + " " + path + "\n")
		self._status.SetLabel(_("Package generated successfully."))

		if self._pending_close:
			self.Close()
			return

		wx.MessageBox(
			_("PWA package exported successfully!") + "\n\n" + path,
			WINDOW_TITLE,
			wx.OK | wx.ICON_INFORMATION,
			self,
		)
		self.Close()

	def _on_generation_failed(self, message):
		if self._closed:
			return

		self._set_running(False)

		### stopped by the user (Stop button or closing the window): no error dialog
		if self._stop_event.is_set():
			self._status.SetLabel(_("Generation stopped."))

			if self._pending_close:
				self.Close()
			return

		self._append_log("\n" + _("Error:") + " " + message + "\n")
		self._status.SetLabel(_("Package generation failed."))
		wx.MessageBox(
			_("PWA package generation failed:") + "\n\n" + message,
			WINDOW_TITLE,
			wx.OK | wx.ICON_ERROR,
			self,
		)

		if self._pending_close:
			self.Close()

	def _on_cancel(self, event):
		if self._running and not self._stop_event.is_set():
			self._stop_event.set()
			self._status.SetLabel(_("Stopping..."))
			self._cancel_button.Enable(False)
			return

		self.Close()

	def _on_help(self, event):
		message = _(
			"PWA WEB APP GENERATOR\n\n"
			"Describe the web interface you want in natural language.\n"
			"The selected AI provider generates index.html, styles.css, app.js,\n"
			"manifest.webmanifest and service-worker.js.\n\n"
			"The package also contains the model YAML, the standalone no-GUI\n"
			"DEVSimPy simulator, a small HTTP server (server.py) and Docker files.\n\n"
			"Run the result with:\n"
			"  docker compose up --build\n"
			"or:\n"
			"  python server.py\n\n"
			"The packaged PWA calls /api/model and /api/simulate exposed by server.py.\n"
			"Enable No Time Limit (NTL) to run simulations without a fixed duration\n"
			"(the default PWA interface also offers an NTL checkbox).\n"
			"Open http://localhost:<port> and install the app from the browser."
		)
		wx.MessageBox(message, WINDOW_TITLE, wx.OK | wx.ICON_INFORMATION, self)

	def _on_close(self, event):
		if self._running:
			self._stop_event.set()
			self._pending_close = True
			self._status.SetLabel(_("Stopping..."))
			event.Veto()
			return

		self._closed = True

		if self._timer is not None:
			self._timer.Stop()

		event.Skip()


def Config(parent=None):
	"""Open the settings of the plug-in (Preferences Manager entry point)."""
	dialog = PWASettingsDialog(parent, plugin_config())

	try:
		if dialog.ShowModal() == wx.ID_OK:
			return save_plugin_config(dialog.values())
	finally:
		dialog.Destroy()

	return False


def UnConfig():
	"""Reset the cached settings when the plug-in is disabled."""
	global _plugin_config, _plugin_config_key
	_plugin_config = None
	_plugin_config_key = None


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Run-time hooks
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

_MENU_ITEMS = []


def add_export_pwa_menu(parent=None, menu=None, **kwargs):
	"""Add the 'To PWA Web App' item to the Export submenu."""
	if parent is None or menu is None:
		return None

	for item in menu.GetMenuItems():
		if item.GetItemLabelText() == MENU_LABEL:
			return item

	item = wx.MenuItem(
		menu,
		wx.NewIdRef(),
		MENU_LABEL,
		_(
			"Generate a PWA web application interface with AI and package it "
			"with the standalone simulator and Docker"
		),
	)

	try:
		item.SetBitmap(load_and_resize_image("zip.png"))
	except Exception:  # noqa: S110
		pass

	menu.Append(item)
	parent.Bind(
		wx.EVT_MENU,
		lambda event: open_pwa_exporter(parent, event),
		id=item.GetId(),
	)
	_MENU_ITEMS.append(item)
	return item


def export_current_diagram_yaml(parent, event=None):
	"""Save the current diagram as a temporary YAML file and return its path."""
	if parent is None or not hasattr(parent, "nb2"):
		return None

	try:
		page = parent.nb2.GetCurrentPage()
	except Exception as error:
		sys.stderr.write(f"[pwa_exporter] cannot access current page: {error}\n")
		return None

	if page is None:
		return None

	try:
		page.deselect()
	except Exception:  # noqa: S110
		pass

	diagram = page.GetDiagram()

	if getattr(diagram, "last_name_saved", "") == "":
		on_save = getattr(parent, "OnSaveFile", None)

		if callable(on_save):
			on_save(event)

		diagram = page.GetDiagram()

	source = getattr(diagram, "last_name_saved", "") or ""

	if not source:
		wx.MessageBox(
			_("Save the diagram before generating a PWA package."),
			WINDOW_TITLE,
			wx.OK | wx.ICON_WARNING,
			parent,
		)
		return None

	temp_yaml_path = os.path.join(
		tempfile.gettempdir(),
		os.path.splitext(os.path.basename(source))[0].lower() + ".yaml",
	)

	try:
		from Container import Diagram

		if Diagram.SaveFile(diagram, temp_yaml_path):
			return temp_yaml_path
	except Exception as error:
		sys.stderr.write(f"[pwa_exporter] cannot save the YAML model: {error}\n")

	wx.MessageBox(
		_("An error occurred while saving the model as a YAML file."),
		WINDOW_TITLE,
		wx.OK | wx.ICON_ERROR,
		parent,
	)
	return None


def open_pwa_exporter(parent=None, event=None):
	"""Open the PWA exporter frame for the current diagram."""
	yaml_path = export_current_diagram_yaml(parent, event)

	if not yaml_path:
		return None

	frame = PWAExporterFrame(
		parent,
		wx.NewIdRef(),
		WINDOW_TITLE,
		yaml=yaml_path,
	)
	frame.Show()
	return frame


### The plug-in manager only fills ``disabled_plugin`` for the modules that
### own a registered handler, so this private event (never triggered) makes
### 'pwa_exporter' enableable/disableable from the Preferences like the others.
@PluginManager.register("PWA_EXPORTER_ENABLED")
def _pwa_exporter_enabled(*args, **kwargs):
	"""Sentinel handler: keeps the plug-in visible to the plug-in manager."""


@PluginManager.register("ADD_EXPORT_PWA_MENU")
def _add_export_pwa_menu(parent=None, menu=None, **kwargs):
	"""Register the Export menu entry while the plug-in is enabled."""
	return add_export_pwa_menu(parent=parent, menu=menu, **kwargs)


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Self-test (no graphical interaction needed)
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def _self_test():
	"""Exercise parsing and the default PWA files."""
	checks = 0
	defaults = default_web_files()
	assert set(defaults) == set(REQUIRED_WEB_FILES)
	assert json.loads(defaults["manifest.webmanifest"])["start_url"] == "/"
	assert 'id="ntl"' in defaults["index.html"] and "ntl" in defaults["app.js"]
	checks += 3

	answer = json.dumps(
		{
			"web/index.html": "<!doctype html><html><body>ok</body></html>",
			"styles.css": "body{color:white}",
			"app.js": "console.log('ok');",
			"manifest.webmanifest": json.dumps(DEFAULT_MANIFEST),
			"sw.js": "self.addEventListener('fetch', function () {});",
		}
	)
	files = normalize_generated_web_files(answer)
	assert files["index.html"].startswith("<!doctype html>")
	assert files["service-worker.js"].startswith("self.addEventListener")
	checks += 2

	fenced = (
		"Here are the files:\n```html\n<h1>Test</h1>\n```\n"
		"```css\nh1{color:red}\n```\n"
		"```js\nfetch('/api/model');\n```\n"
		"```js\nself.addEventListener('install', function () {});\n```\n"
	)
	files = normalize_generated_web_files(fenced)
	assert "Test" in files["index.html"]
	assert "red" in files["styles.css"]
	assert "api/model" in files["app.js"]
	assert "self.addEventListener" in files["service-worker.js"]
	checks += 4

	assert len(make_pwa_icon(16)) > 20
	checks += 1

	sys.stdout.write(f"[pwa_exporter] {checks} checks passed\n")
	return 0


if __name__ == "__main__":
	sys.exit(_self_test())
