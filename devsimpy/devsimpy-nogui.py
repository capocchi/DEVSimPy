#!/usr/bin/env python

# -*- coding: utf-8 -*-
"""
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# devsimpy-nogui.py --- DEVSimPy - The Python DEVS no GUI modeling and simulation software
#                     --------------------------------
#                            Copyright (c) 2025
#                              Laurent CAPOCCHI
#                        SPE - University of Corsica
#                     --------------------------------
# Version 5.1.0                                      last modified:  03/11/25
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
#
# Bach version of DEVSimPy (whitout GUI)
#
# In addition to the simulation and conversion options, this command line
# provides the AI management available in the DEVSimPy graphical interface:
#   - select the active AI provider (-ai_provider);
#   - list the models available from the active provider (-ai_models);
#   - select the model used by the provider (-ai_model);
#   - set the active API URL of the provider (-ai_api_url);
#   - store the OpenAI API key used by ChatGPT (-ai_api_key);
#   - list the supported providers and their active API URL (-ai_providers);
#   - persist the selection in the user configuration (-ai_save);
#   - generate a coupled .dsp model from a prompt (-ai_create), with
#     structure-only generation (-ai_structure_only), the Experimental Frame
#     included and wired (-with_ef) and optional simulation of the generated
#     model (-ai_test);
#   - generate a System Entity Structure (SES) JSON file with
#     -ai_create_ses PROMPT [-ai_ontology ONTOLOGY] (OUTPUT.json is created
#     or overwritten), and use an SES JSON file or a model archive to guide
#     coupled model generation (-ai_ses SES with -ai_create).
#
# It also manages the plugins available in Preferences -> Plugins:
#   - list the installed plugins and their active state (-plugin_list);
#   - install the plugin .py files of a git repository (-plugin_install URL);
#   - activate or deactivate a plugin (-plugin_activate NAME,
#     -plugin_deactivate NAME);
#   - install a plugin .cfg file (-plugin_config NAME CFG);
#   - delete a plugin, its .cfg file and its active entry (-plugin_delete NAME).
#
# Examples:
#   python devsimpy-nogui.py -ai_providers
#   python devsimpy-nogui.py -ai_provider Ollama -ai_models
#   python devsimpy-nogui.py -ai_provider "LM Studio" \
#       -ai_api_url http://localhost:1234/v1 -ai_models
#   python devsimpy-nogui.py -ai_provider ChatGPT -ai_api_key <key> \
#       -ai_model gpt-4.1-nano -ai_save
#   python devsimpy-nogui.py traffic.dsp -ai_create "a traffic light system"
#   python devsimpy-nogui.py traffic.dsp -ai_create "a traffic light system" \
#       -ai_structure_only
#   python devsimpy-nogui.py traffic.dsp -ai_create "a traffic light system" \
#       -ai_test 10 -kernel PyDEVS -name ai_run -with_progress
#   python devsimpy-nogui.py -plugin_list
#   python devsimpy-nogui.py -plugin_install https://example.org/my_plugin.git
#   python devsimpy-nogui.py -plugin_activate trace_analyst
#   python devsimpy-nogui.py -plugin_config trace_analyst trace_analyst.cfg
#   python devsimpy-nogui.py -plugin_deactivate trace_analyst
#   python devsimpy-nogui.py -plugin_delete trace_analyst
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
"""

import ast
import gettext
import os
import re
import shutil
import sys
import builtins
import json
import subprocess
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

from datetime import date

_ = gettext.gettext

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GLOBAL VARIABLES
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

### Name of the user configuration file and its settings entry prefix.
USER_CONFIG_FILENAME = ".devsimpy"
SETTINGS_ENTRY_PREFIX = "settings="


def serialize_date(obj):
	if isinstance(obj, date):
		return obj.isoformat()
	raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


from config import GLOBAL_SETTINGS, USER_SETTINGS

GLOBAL_SETTINGS["GUI_FLAG"] = False
GLOBAL_SETTINGS["INFINITY"] = float("inf")

builtins.__dict__.update(GLOBAL_SETTINGS)
builtins.__dict__.update(USER_SETTINGS)

### import here becaause they need buitlins !

from InteractionYAML import YAMLHandler
from StandaloneNoGUI import StandaloneNoGUI
from Utilities import get_version

__version__ = get_version()

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GLOBAL FUNCTIONS
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def simulate(devs, duration, simu_name, is_remote, with_progress=True):
	"""Simulate the devs model during a specific duration.

	Args:
		devs (_type_): _description_
		duration (_type_): _description_
		simu_name (_type_): _description_
		is_remote (bool): _description_
	"""

	from SimulationNoGUI import makeSimulation

	if str(duration) in ("inf", "ntl"):
		setattr(builtins, "NTL", True)  # noqa: B010
		duration = 0.0

	if not devs:
		raise Exception(_("No model to simulate"))  # noqa: TRY002

	### launch simulation
	return makeSimulation(
		master=devs,
		T=duration,
		simu_name=simu_name,
		is_remote=is_remote,
		with_progress=with_progress,
	)


def configure_kernel(kernel, real_time=False):
	"""Apply the simulation kernel selected on the command line."""
	if not kernel:
		return

	if "PyPDEVS" in kernel:
		builtins.DEFAULT_DEVS_DIRNAME = "PyPDEVS_221"
		builtins.DEFAULT_SIM_STRATEGY = "parallel"

		### Real time only for PyPDEVS...
		builtins.REAL_TIME = real_time
	elif "PyDEVS" in kernel:
		builtins.DEFAULT_DEVS_DIRNAME = "PyDEVS"
		builtins.DEFAULT_SIM_STRATEGY = "bag-based"
	elif "BrokerDEVS" in kernel:
		builtins.DEFAULT_DEVS_DIRNAME = "BrokerDEVS"
		builtins.DEFAULT_SIM_STRATEGY = "ms4Me"
	else:
		sys.stdout.write(
			_("ERROR: Invalid kernel name (must be PyDEVS, PyPDEVS or BrokerDEVS)!\n")
		)
		sys.exit(1)


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# AI MANAGEMENT
#
# The helpers below mirror the AI preferences of the graphical interface
# (Preferences -> AI) without importing wxPython, so that the no-GUI command
# line can select a provider, list its models and configure its API URL.
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

### Supported providers and the settings used by each of them.
AI_PROVIDER_DEFAULTS = {
	"ChatGPT": {
		"api_url": "https://api.openai.com/v1",
		"api_url_key": "CHATGPT_API_URL",
		"model_key": "CHATGPT_MODEL",
		"default_model": "gpt-4.1-nano",
	},
	"Ollama": {
		"api_url": "http://localhost:11434",
		"api_url_key": "OLLAMA_API_URL",
		"model_key": "OLLAMA_MODEL",
		"default_model": "mistral",
	},
	"LM Studio": {
		"api_url": "http://localhost:1234/v1",
		"api_url_key": "LMSTUDIO_BASE_URL",
		"model_key": "LMSTUDIO_MODEL",
		"default_model": "",
	},
}

### Accepted spellings of the provider names.
AI_PROVIDER_ALIASES = {
	"chatgpt": "ChatGPT",
	"chat gpt": "ChatGPT",
	"openai": "ChatGPT",
	"gpt": "ChatGPT",
	"ollama": "Ollama",
	"lm studio": "LM Studio",
	"lmstudio": "LM Studio",
	"lm-studio": "LM Studio",
}

### Prefixes of the chat-capable models exposed by OpenAI.
CHATGPT_MODEL_PREFIXES = ("gpt-", "o1", "o3", "o4")


def _ai_params():
	"""Return the AI parameters stored in builtins.PARAMS_IA."""
	params = getattr(builtins, "PARAMS_IA", None)

	if not isinstance(params, dict):
		params = {}
		builtins.PARAMS_IA = params

	return params


_AI_SETTINGS_LOADED = False


def load_ai_settings():
	"""Load the AI settings persisted in the user ``.devsimpy`` file.

	The graphical interface stores ``SELECTED_IA`` and ``PARAMS_IA`` in the
	``settings`` entry of the user configuration. Loading them here keeps the
	no-GUI AI management consistent with the values chosen in the GUI and
	prevents ``-ai_save`` from replacing them with the defaults.

	Returns:
		bool: True when persisted AI settings were found.
	"""
	global _AI_SETTINGS_LOADED

	if _AI_SETTINGS_LOADED:
		return True

	_AI_SETTINGS_LOADED = True

	from config import read_dev_sim_py_config_file_without_wx
	from Utilities import GetUserConfigDir

	config_path = os.path.join(GetUserConfigDir(), USER_CONFIG_FILENAME)

	if not os.path.exists(config_path):
		return False

	try:
		config = read_dev_sim_py_config_file_without_wx(config_path)
	except OSError:
		return False

	settings = config.get("settings")
	found = False

	if isinstance(settings, dict):
		if "SELECTED_IA" in settings:
			builtins.SELECTED_IA = settings["SELECTED_IA"] or ""
			found = True

		params = settings.get("PARAMS_IA")

		if isinstance(params, dict):
			_ai_params().update(params)
			found = True

	return found


def _reset_ai_adapter():
	"""Reset the AI adapter singleton when it has already been imported.

	Importing ``AIAdapter`` pulls in wxPython, which is not part of the no-GUI
	requirements, so the module is only inspected when it is already loaded.
	"""
	module = sys.modules.get("AIAdapter") or sys.modules.get("devsimpy.AIAdapter")

	if module is None:
		return

	factory = getattr(module, "AdapterFactory", None)
	reset = getattr(factory, "reset_instance", None)

	if callable(reset):
		try:
			reset()
		except Exception:  # noqa: S110
			pass


def normalize_ai_provider(provider):
	"""Return the canonical name of an AI provider.

	Args:
		provider (str): provider name (case-insensitive).

	Returns:
		str: ``"ChatGPT"``, ``"Ollama"`` or ``"LM Studio"``. An empty string
		means that no provider is selected (``"none"``), and ``None`` is
		returned when ``provider`` is ``None``.

	Raises:
		ValueError: when the provider is unknown.
	"""
	if provider is None:
		return None

	name = " ".join(str(provider).strip().split())

	if not name or name.lower() in ("none", "no", "off"):
		return ""

	key = name.lower()

	if key in AI_PROVIDER_ALIASES:
		return AI_PROVIDER_ALIASES[key]

	for known in AI_PROVIDER_DEFAULTS:
		if key == known.lower():
			return known

	raise ValueError(
		_("Unknown AI provider: {provider}. Available providers: {providers}").format(
			provider=provider,
			providers=", ".join(AI_PROVIDER_DEFAULTS),
		)
	)


def selected_ai_provider():
	"""Return the AI provider currently stored in builtins.SELECTED_IA."""
	return getattr(builtins, "SELECTED_IA", "") or ""


def resolve_ai_provider(provider=None):
	"""Return the provider to use, falling back to the active selection.

	Raises:
		ValueError: when no provider is selected or when the name is unknown.
	"""
	if provider is not None:
		return normalize_ai_provider(provider)

	selected = selected_ai_provider()

	if not selected:
		raise ValueError(
			_(
				"No AI provider is selected. "
				"Use -ai_provider with one of: {providers}."
			).format(providers=", ".join(AI_PROVIDER_DEFAULTS))
		)

	return normalize_ai_provider(selected)


def select_ai_provider(provider):
	"""Select the active AI provider.

	Args:
		provider (str): provider name, or ``none`` to clear the selection.

	Returns:
		str: the canonical provider name that was stored.
	"""
	provider = normalize_ai_provider(provider)
	builtins.SELECTED_IA = provider
	_reset_ai_adapter()

	return provider


def get_ai_api_url(provider=None):
	"""Return the active API URL of an AI provider.

	For Ollama, the URL is rebuilt from ``OLLAMA_HOST`` and ``OLLAMA_PORT``
	when no explicit ``OLLAMA_API_URL`` has been stored.
	"""
	provider = resolve_ai_provider(provider)

	if not provider:
		return ""

	params = _ai_params()

	if provider == "Ollama":
		api_url = str(params.get("OLLAMA_API_URL", "") or "").strip()

		if api_url:
			return api_url.rstrip("/")

		host = str(params.get("OLLAMA_HOST", "localhost") or "localhost").strip()
		port = str(params.get("OLLAMA_PORT", "11434") or "11434").strip()

		### Ollama serves its local API over clear-text HTTP by default.
		return urllib.parse.urlunsplit(("http", f"{host}:{port}", "", "", ""))

	defaults = AI_PROVIDER_DEFAULTS[provider]
	api_url = params.get(defaults["api_url_key"], defaults["api_url"])

	return str(api_url or defaults["api_url"]).rstrip("/")


def set_ai_api_url(api_url, provider=None):
	"""Set the active API URL of an AI provider.

	The URL is stored in ``builtins.PARAMS_IA``. For Ollama, the host and the
	port are also extracted into ``OLLAMA_HOST`` and ``OLLAMA_PORT`` so that
	the existing Ollama adapter uses the same server.

	Args:
		api_url (str): an absolute http(s) URL.
		provider (str, optional): provider to configure; defaults to the
			active provider.

	Returns:
		str: the normalized URL that was stored.

	Raises:
		ValueError: when the provider or the URL is invalid.
	"""
	provider = resolve_ai_provider(provider)

	if not provider:
		raise ValueError(_("Select an AI provider before setting an API URL."))

	api_url = str(api_url or "").strip().rstrip("/")
	parsed = urllib.parse.urlparse(api_url)

	if not api_url or parsed.scheme not in ("http", "https") or not parsed.netloc:
		raise ValueError(_("Invalid API URL: {url}").format(url=api_url))

	params = _ai_params()
	params[AI_PROVIDER_DEFAULTS[provider]["api_url_key"]] = api_url

	if provider == "Ollama":
		if parsed.hostname:
			params["OLLAMA_HOST"] = parsed.hostname
		params["OLLAMA_PORT"] = str(parsed.port or 11434)

	_reset_ai_adapter()

	return api_url


def current_ai_model(provider=None):
	"""Return the model selected for an AI provider."""
	provider = resolve_ai_provider(provider)

	if not provider:
		return ""

	defaults = AI_PROVIDER_DEFAULTS[provider]
	params = _ai_params()

	return str(params.get(defaults["model_key"], defaults["default_model"]) or "")


def set_ai_model(model_name, provider=None):
	"""Select the model used by an AI provider.

	Args:
		model_name (str): model identifier.
		provider (str, optional): provider to configure; defaults to the
			active provider.

	Returns:
		str: the model name that was stored.
	"""
	provider = resolve_ai_provider(provider)

	if not provider:
		raise ValueError(_("Select an AI provider before setting a model."))

	model_name = str(model_name or "").strip()
	_ai_params()[AI_PROVIDER_DEFAULTS[provider]["model_key"]] = model_name
	_reset_ai_adapter()

	return model_name


def set_ai_api_key(api_key):
	"""Store the OpenAI API key used by ChatGPT."""
	api_key = str(api_key or "").strip()
	_ai_params()["CHATGPT_API_KEY"] = api_key
	_reset_ai_adapter()

	return api_key


def _read_json(url, headers=None, timeout=15):
	"""Read a JSON document from ``url``."""
	request = urllib.request.Request(url, headers=headers or {})

	with urllib.request.urlopen(request, timeout=timeout) as response:
		return json.loads(response.read().decode("utf-8"))


def _http_error_message(error):
	"""Return a readable message for an HTTP or network error."""
	if isinstance(error, urllib.error.HTTPError):
		try:
			detail = error.read().decode("utf-8", "replace").strip()
		except Exception:
			detail = ""

		return f"HTTP {error.code}: {detail or error.reason}"

	return str(error)


def _parse_ollama_list(output):
	"""Parse the output of ``ollama list``."""
	models = []

	for line in str(output or "").splitlines():
		line = line.strip()

		if not line:
			continue

		parts = line.split()

		if not parts:
			continue

		name = parts[0].strip()

		if not name or name.upper() in ("NAME", "MODEL"):
			continue

		models.append(name)

	return models


def _list_chatgpt_models():
	"""Return the chat models available to the configured OpenAI account."""
	params = _ai_params()
	api_key = str(params.get("CHATGPT_API_KEY", "") or "").strip()

	if not api_key:
		raise ValueError(
			_("An OpenAI API key is required. Use -ai_api_key or set CHATGPT_API_KEY.")
		)

	base_url = get_ai_api_url("ChatGPT")

	try:
		payload = _read_json(
			f"{base_url}/models",
			{"Authorization": f"Bearer {api_key}"},
		)
	except Exception as error:
		raise RuntimeError(
			_("Could not list ChatGPT models from {url}: {error}").format(
				url=base_url,
				error=_http_error_message(error),
			)
		) from error

	models = {
		item.get("id")
		for item in payload.get("data", [])
		if isinstance(item, dict) and item.get("id")
	}

	return sorted(
		model for model in models if str(model).startswith(CHATGPT_MODEL_PREFIXES)
	)


def _list_ollama_models():
	"""Return the models installed on the configured Ollama server."""
	base_url = get_ai_api_url("Ollama")

	try:
		payload = _read_json(f"{base_url}/api/tags")
		models = {
			item.get("name") or item.get("model")
			for item in payload.get("models", [])
			if isinstance(item, dict)
		}

		return sorted(str(model) for model in models if model)
	except Exception as error:
		### The server may not be running: fall back to the local CLI, which is
		### the method used by the graphical interface.
		try:
			result = subprocess.run(
				["ollama", "list"],
				capture_output=True,
				text=True,
				check=True,
				timeout=15,
			)
		except (OSError, subprocess.SubprocessError) as cli_error:
			raise RuntimeError(
				_("Could not list Ollama models from {url}: {error}").format(
					url=base_url,
					error=_http_error_message(error),
				)
			) from cli_error

		return sorted(_parse_ollama_list(result.stdout))


def _list_lmstudio_models():
	"""Return the models currently served by LM Studio."""
	base_url = get_ai_api_url("LM Studio")

	try:
		payload = _read_json(f"{base_url}/models")
	except Exception as error:
		raise RuntimeError(
			_("Could not list LM Studio models from {url}: {error}").format(
				url=base_url,
				error=_http_error_message(error),
			)
		) from error

	models = {
		item.get("id")
		for item in payload.get("data", [])
		if isinstance(item, dict) and item.get("id")
	}

	return sorted(str(model) for model in models)


def get_ai_models(provider=None):
	"""Return the models available from an AI provider.

	Args:
		provider (str, optional): provider name; defaults to the active one.

	Returns:
		list[str]: sorted model identifiers.

	Raises:
		ValueError: when no provider is selected or the name is unknown.
		RuntimeError: when the provider cannot be reached.
	"""
	provider = resolve_ai_provider(provider)

	if not provider:
		raise ValueError(_("Select an AI provider before listing models."))

	if provider == "ChatGPT":
		return _list_chatgpt_models()

	if provider == "Ollama":
		return _list_ollama_models()

	if provider == "LM Studio":
		return _list_lmstudio_models()

	return []


def list_ai_providers():
	"""Return the supported providers and their current configuration."""
	selected = selected_ai_provider()

	return {
		provider: {
			"api_url": get_ai_api_url(provider),
			"model": current_ai_model(provider),
			"selected": provider == selected,
		}
		for provider in AI_PROVIDER_DEFAULTS
	}


def current_ai_settings():
	"""Return the active AI provider, model and API URL."""
	provider = selected_ai_provider()

	if not provider:
		return {"provider": None, "model": "", "api_url": ""}

	if provider not in AI_PROVIDER_DEFAULTS:
		raise ValueError(
			_("Unknown AI provider stored in the configuration: {provider}").format(
				provider=provider
			)
		)

	return {
		"provider": provider,
		"model": current_ai_model(provider),
		"api_url": get_ai_api_url(provider),
	}


def save_ai_settings():
	"""Persist SELECTED_IA and PARAMS_IA in the user ``.devsimpy`` file.

	The function updates the ``settings`` entry in place so that the other
	user preferences are preserved. It requires an existing configuration
	file, which DEVSimPy creates on its first graphical launch.

	Returns:
		str: path of the updated configuration file.

	Raises:
		FileNotFoundError: when the user configuration does not exist.
		ValueError: when the settings entry cannot be read.
	"""
	from Utilities import GetUserConfigDir

	config_path = os.path.join(GetUserConfigDir(), USER_CONFIG_FILENAME)

	if not os.path.exists(config_path):
		raise FileNotFoundError(
			_("User configuration not found: {path}").format(path=config_path)
		)

	with open(config_path, "r", encoding="utf-8", newline="") as stream:
		lines = stream.readlines()

	settings_index = None
	settings = None

	for index, line in enumerate(lines):
		if line.strip().startswith(SETTINGS_ENTRY_PREFIX):
			try:
				settings = ast.literal_eval(line.split("=", 1)[1].strip())
			except (SyntaxError, ValueError) as error:
				raise ValueError(
					_("Cannot read the settings entry of {path}").format(
						path=config_path
					)
				) from error
			settings_index = index
			break

	if settings_index is None or not isinstance(settings, dict):
		raise ValueError(
			_("Cannot update {path}: the settings entry is missing or invalid.").format(
				path=config_path
			)
		)

	settings["SELECTED_IA"] = selected_ai_provider()

	existing_params = settings.get("PARAMS_IA")
	current_params = _ai_params()

	if isinstance(existing_params, dict):
		merged_params = dict(existing_params)
		merged_params.update(current_params)
		current_params = merged_params

	settings["PARAMS_IA"] = current_params

	line_ending = "\r\n" if lines[settings_index].endswith("\r\n") else "\n"
	lines[settings_index] = SETTINGS_ENTRY_PREFIX + repr(settings) + line_ending

	temp_path = config_path + ".tmp"

	with open(temp_path, "w", encoding="utf-8", newline="") as stream:
		stream.writelines(lines)

	os.replace(temp_path, config_path)

	return config_path


def handle_ai_arguments(args):
	"""Apply the AI management options and write the result as JSON."""
	load_ai_settings()

	if args.ai_provider is not None:
		select_ai_provider(args.ai_provider)

	if args.ai_api_key is not None:
		set_ai_api_key(args.ai_api_key)

	if args.ai_model is not None:
		set_ai_model(args.ai_model)

	if args.ai_api_url is not None:
		set_ai_api_url(args.ai_api_url)

	if args.ai_providers:
		output = list_ai_providers()
	elif args.ai_models:
		output = get_ai_models()
	else:
		output = current_ai_settings()

	if args.ai_save:
		saved_to = save_ai_settings()

		if isinstance(output, dict):
			output["saved_to"] = saved_to
		else:
			output = {"models": output, "saved_to": saved_to}

	sys.stdout.write(json.dumps(output, indent=2) + "\n")


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# PLUGIN MANAGEMENT
#
# The helpers below mirror the plugin preferences of the graphical interface
# (Preferences -> Plugins) without importing wxPython: list installed plugins,
# install plugins from a git repository, activate/deactivate them in the user
# configuration, install a plugin .cfg file and delete plugins.
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

PLUGIN_NAME_PATTERN = re.compile(r"^[A-Za-z_]\w*$", re.ASCII)
PLUGINS_INIT_FILENAME = "__init__.py"
IGNORED_PLUGIN_FILES = frozenset(
	{PLUGINS_INIT_FILENAME, "setup.py", "conftest.py", "tests.py"}
)
ACTIVE_PLUGINS_PREFIX = "active_plugins="
GIT_URL_SCHEMES = frozenset({"file", "ftp", "ftps", "git", "http", "https", "ssh"})
GIT_SCP_URL_PATTERN = re.compile(
	r"^[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+:[A-Za-z0-9_./~-]+$", re.ASCII
)
GIT_CLONE_TIMEOUT = 120


def _user_config_path():
	"""Return the path of the user ``.devsimpy`` configuration file."""
	from Utilities import GetUserConfigDir

	return os.path.join(GetUserConfigDir(), USER_CONFIG_FILENAME)


def _read_user_settings():
	"""Return the ``settings`` dictionary stored in ``.devsimpy``."""
	config_path = _user_config_path()

	if not os.path.exists(config_path):
		return {}

	try:
		with open(config_path, encoding="utf-8", newline="") as stream:
			for line in stream:
				if line.strip().startswith(SETTINGS_ENTRY_PREFIX):
					settings = ast.literal_eval(line.split("=", 1)[1].strip())
					return settings if isinstance(settings, dict) else {}
	except (OSError, SyntaxError, ValueError):
		return {}

	return {}


def plugins_directory():
	"""Return the directory where DEVSimPy plugins are installed."""
	directory = str(getattr(builtins, "PLUGINS_PATH", "") or "")

	settings = _read_user_settings()
	saved_path = settings.get("PLUGINS_PATH")

	if isinstance(saved_path, str) and saved_path.strip():
		directory = saved_path

	if not directory.strip():
		raise ValueError(_("PLUGINS_PATH is not configured."))

	return os.path.abspath(directory)


def _validate_plugin_name(name):
	"""Return a valid plugin module name."""
	name = str(name or "").strip()

	if name.lower().endswith(".py"):
		name = name[:-3]

	if name == "__init__" or not PLUGIN_NAME_PATTERN.fullmatch(name):
		raise ValueError(_("Invalid plugin name: {name}").format(name=name or "<empty>"))

	return name


def _plugin_path(name, directory=None):
	return os.path.join(directory or plugins_directory(), f"{name}.py")


def _plugin_config_path(name, directory=None):
	return os.path.join(directory or plugins_directory(), f"{name}.cfg")


def _plugin_not_found_error(name):
	"""Return the error raised when ``name`` is not an installed plugin."""
	return ValueError(_("Plugin not found: {name}").format(name=name))


def _plugins_init_path(directory=None):
	return os.path.join(directory or plugins_directory(), PLUGINS_INIT_FILENAME)


def _read_registered_plugin_names(directory=None):
	"""Return the plugin names listed in the plugins ``__init__.py`` file."""
	init_path = _plugins_init_path(directory)

	if not os.path.isfile(init_path):
		return []

	try:
		with open(init_path, encoding="utf-8") as stream:
			tree = ast.parse(stream.read(), filename=init_path)
	except (OSError, SyntaxError, ValueError):
		return []

	for node in tree.body:
		if not isinstance(node, ast.Assign):
			continue

		if not any(
			isinstance(target, ast.Name) and target.id == "__all__"
			for target in node.targets
		):
			continue

		try:
			value = ast.literal_eval(node.value)
		except (SyntaxError, ValueError):
			return []

		if isinstance(value, (list, tuple)):
			return [str(item) for item in value if isinstance(item, str)]

	return []


def _write_registered_plugin_names(names, directory=None):
	"""Rewrite the plugin names into the plugins ``__init__.py`` file."""
	init_path = _plugins_init_path(directory)
	lines = ["__all__ = [\n"]

	for index, name in enumerate(names):
		comma = "," if index < len(names) - 1 else ""
		lines.append(f"\t{name!r}{comma}\n")

	lines.append("]\n")

	with open(init_path, "w", encoding="utf-8") as stream:
		stream.writelines(lines)


def _update_registered_plugins(add=(), remove=(), directory=None):
	"""Add and/or remove plugin names in the plugins ``__init__.py`` file."""
	names = _read_registered_plugin_names(directory)
	changed = False

	for name in remove:
		if name in names:
			names.remove(name)
			changed = True

	for name in add:
		if name not in names:
			names.append(name)
			changed = True

	if changed or not os.path.exists(_plugins_init_path(directory)):
		_write_registered_plugin_names(names, directory)

	return names


def _read_active_plugins():
	"""Return the list of active plugins stored in ``.devsimpy``."""
	config_path = _user_config_path()

	if not os.path.exists(config_path):
		return []

	with open(config_path, encoding="utf-8", newline="") as stream:
		for line in stream:
			if not line.strip().startswith(ACTIVE_PLUGINS_PREFIX):
				continue

			value = line.split("=", 1)[1].strip()

			if not value:
				return []

			try:
				plugins = ast.literal_eval(value)
			except (SyntaxError, ValueError) as error:
				raise ValueError(
					_("Cannot read active_plugins in {path}").format(path=config_path)
				) from error

			if isinstance(plugins, (list, tuple)):
				return [str(plugin) for plugin in plugins]

			raise ValueError(
				_("Cannot read active_plugins in {path}").format(path=config_path)
			)

	return []


def _line_ending(line):
	"""Return the line ending used by ``line``."""
	if line.endswith("\r\n"):
		return "\r\n"
	if line.endswith("\n"):
		return "\n"
	return ""


def _write_active_plugins(active_plugins):
	"""Write the active plugins list in ``.devsimpy`` preserving other entries."""
	config_path = _user_config_path()

	if not os.path.exists(config_path):
		raise FileNotFoundError(
			_("User configuration not found: {path}").format(path=config_path)
		)

	with open(config_path, encoding="utf-8", newline="") as stream:
		lines = stream.readlines()

	line_ending = "\r\n" if any(line.endswith("\r\n") for line in lines) else "\n"
	entry = ACTIVE_PLUGINS_PREFIX + repr(list(active_plugins)) + line_ending
	replaced = False

	for index, line in enumerate(lines):
		if line.strip().startswith(ACTIVE_PLUGINS_PREFIX):
			lines[index] = entry[: -len(line_ending)] + _line_ending(line)
			replaced = True
			break

	if not replaced:
		if lines and not lines[-1].endswith(("\n", "\r")):
			lines[-1] += line_ending
		lines.append(entry)

	temp_path = config_path + ".tmp"

	with open(temp_path, "w", encoding="utf-8", newline="") as stream:
		stream.writelines(lines)

	os.replace(temp_path, config_path)

	return config_path


def list_plugins():
	"""Return the installed plugins with their active state and config file."""
	directory = plugins_directory()
	active_plugins = _read_active_plugins()
	registered = set(_read_registered_plugin_names(directory))
	names = set(active_plugins)

	if os.path.isdir(directory):
		for entry in os.listdir(directory):
			if entry.endswith(".py") and entry != PLUGINS_INIT_FILENAME and not entry.startswith("_"):
				names.add(entry[:-3])

	plugins = []

	for name in sorted(names):
		module_path = _plugin_path(name, directory)
		config_path = _plugin_config_path(name, directory)
		installed = os.path.isfile(module_path)

		plugins.append(
			{
				"name": name,
				"installed": installed,
				"active": name in active_plugins,
				"registered": name in registered,
				"path": module_path if installed else None,
				"config": config_path if os.path.isfile(config_path) else None,
			}
		)

	return {
		"plugins_path": directory,
		"active_plugins": active_plugins,
		"plugins": plugins,
	}


def activate_plugin(name):
	"""Activate an installed plugin and persist the choice in ``.devsimpy``."""
	name = _validate_plugin_name(name)
	directory = plugins_directory()

	if not os.path.isfile(_plugin_path(name, directory)):
		raise _plugin_not_found_error(name)

	active_plugins = _read_active_plugins()

	if name not in active_plugins:
		active_plugins.append(name)
		_write_active_plugins(active_plugins)

	_update_registered_plugins(add=[name], directory=directory)

	return {"plugin": name, "active_plugins": active_plugins}


def deactivate_plugin(name):
	"""Deactivate a plugin and persist the choice in ``.devsimpy``."""
	name = _validate_plugin_name(name)
	active_plugins = _read_active_plugins()

	if name not in active_plugins and not os.path.isfile(_plugin_path(name)):
		raise _plugin_not_found_error(name)

	if name in active_plugins:
		active_plugins.remove(name)
		_write_active_plugins(active_plugins)

	return {"plugin": name, "active_plugins": active_plugins}


def _parse_plugin_cfg(path):
	"""Return the key/value settings read from a plugin ``.cfg`` file."""
	settings = {}

	try:
		with open(path, encoding="utf-8") as stream:
			lines = stream.readlines()
	except UnicodeDecodeError as error:
		raise ValueError(
			_("The configuration file is not valid UTF-8 text: {path}").format(path=path)
		) from error

	for raw in lines:
		line = raw.strip()

		if not line or line.startswith(("#", ";", "[")) or "=" not in line:
			continue

		key, _separator, value = line.partition("=")
		settings[key.strip()] = value.strip().strip('"').strip("'")

	return settings


def _resolve_allowed_path(path, allow_temporary=False):
	"""Return the resolved path when inside the working, home or allowed directory."""
	expanded = os.path.abspath(os.path.expanduser(str(path or "").strip()))
	resolved = os.path.realpath(expanded)
	allowed_roots = [
		os.path.realpath(os.getcwd()),
		os.path.realpath(os.path.expanduser("~")),
	]

	if allow_temporary:
		allowed_roots.append(os.path.realpath(tempfile.gettempdir()))

	for allowed_root in allowed_roots:
		try:
			if os.path.commonpath([resolved, allowed_root]) == allowed_root:
				return resolved
		except ValueError:
			continue

	return None


def _validate_config_file_path(config_file):
	"""Return the allowed absolute path of a plugin ``.cfg`` file."""
	source = _resolve_allowed_path(config_file, allow_temporary=True)

	if source is None:
		raise ValueError(
			_(
				"Configuration file must be inside the working, home or "
				"temporary directory: {path}"
			).format(path=config_file)
		)

	if not source.lower().endswith(".cfg"):
		raise ValueError(
			_("The configuration file must end with .cfg: {path}").format(path=source)
		)

	if not os.path.isfile(source):
		raise FileNotFoundError(
			_("Configuration file not found: {path}").format(path=source)
		)

	return source


def configure_plugin(name, config_file):
	"""Install ``config_file`` as the ``<plugin>.cfg`` file of a plugin."""
	name = _validate_plugin_name(name)
	directory = plugins_directory()

	if not os.path.isfile(_plugin_path(name, directory)):
		raise _plugin_not_found_error(name)

	source = _validate_config_file_path(config_file)
	target = _plugin_config_path(name, directory)
	shutil.copyfile(source, target)
	settings = _parse_plugin_cfg(target)

	return {"plugin": name, "config_path": target, "settings": settings}


def delete_plugin(name):
	"""Delete an installed plugin, its configuration file and active entry."""
	name = _validate_plugin_name(name)
	directory = plugins_directory()
	module_path = _plugin_path(name, directory)
	config_path = _plugin_config_path(name, directory)
	active_plugins = _read_active_plugins()
	registered = name in _read_registered_plugin_names(directory)

	if not os.path.isfile(module_path) and name not in active_plugins and not registered:
		raise _plugin_not_found_error(name)

	removed = []

	if os.path.isfile(module_path):
		os.remove(module_path)
		removed.append(module_path)

	if os.path.isfile(config_path):
		os.remove(config_path)
		removed.append(config_path)

	pyc_path = os.path.join(directory, f"{name}.pyc")

	if os.path.isfile(pyc_path):
		os.remove(pyc_path)
		removed.append(pyc_path)

	pycache = os.path.join(directory, "__pycache__")

	if os.path.isdir(pycache):
		for entry in os.listdir(pycache):
			if entry.startswith(f"{name}.") and entry.endswith(".pyc"):
				cache_path = os.path.join(pycache, entry)
				os.remove(cache_path)
				removed.append(cache_path)

	deactivated = False

	if name in active_plugins:
		active_plugins.remove(name)
		_write_active_plugins(active_plugins)
		deactivated = True

	_update_registered_plugins(remove=[name], directory=directory)

	return {
		"plugin": name,
		"removed": removed,
		"deactivated": deactivated,
		"active_plugins": active_plugins,
	}


def _is_plugin_candidate(filename):
	"""Return True when a repository file looks like a DEVSimPy plugin."""
	if not filename.endswith(".py"):
		return False

	if filename in IGNORED_PLUGIN_FILES:
		return False

	if filename.startswith(("_", ".")):
		return False

	return not (filename.startswith("test_") or filename.endswith("_test.py"))


def _find_plugin_files(repository):
	"""Find the plugin files of a cloned repository."""
	candidates = []
	directories = [os.path.join(repository, "plugins"), repository]

	for directory in directories:
		if not os.path.isdir(directory):
			continue

		for entry in sorted(os.listdir(directory)):
			path = os.path.join(directory, entry)

			if os.path.isfile(path) and _is_plugin_candidate(entry):
				candidates.append(path)

		if candidates:
			break

	return candidates


def _is_valid_git_remote(url):
	"""Return whether ``url`` is a supported remote git URL."""
	parsed = urllib.parse.urlsplit(url)
	scheme = parsed.scheme.lower()

	if scheme in GIT_URL_SCHEMES:
		if scheme == "file":
			return bool(parsed.netloc or parsed.path)

		return bool(parsed.netloc)

	return not scheme and GIT_SCP_URL_PATTERN.fullmatch(url) is not None


def _validate_git_url(url):
	"""Return a validated git repository URL or local repository path."""
	url = str(url or "").strip()

	if not url:
		raise ValueError(_("A git repository URL is required."))

	if url.startswith("-") or any(
		char.isspace() or ord(char) < 32 for char in url
	):
		raise ValueError(_("Invalid git repository URL: {url}").format(url=url))

	if _is_valid_git_remote(url):
		return url

	local_path = _resolve_allowed_path(url, allow_temporary=True)

	if local_path is not None and os.path.isdir(local_path):
		return local_path

	raise ValueError(_("Invalid git repository URL: {url}").format(url=url))


def _git_clone(url, destination):
	"""Clone a git repository into ``destination``."""
	url = _validate_git_url(url)
	git_executable = shutil.which("git")

	if not git_executable:
		raise RuntimeError(_("git executable not found in PATH."))

	environment = os.environ.copy()
	environment["GIT_TERMINAL_PROMPT"] = "0"

	try:
		# The URL is validated and passed after "--" so it cannot be read as an
		# option; subprocess runs without a shell.
		result = subprocess.run(  # NOSONAR: URL is allowlist-validated and follows --
			[git_executable, "clone", "--depth", "1", "--", url, destination],
			capture_output=True,
			text=True,
			check=False,
			timeout=GIT_CLONE_TIMEOUT,
			env=environment,
			shell=False,
		)
	except subprocess.TimeoutExpired as error:
		raise RuntimeError(
			_("Cloning {url} timed out after {timeout} seconds.").format(
				url=url, timeout=GIT_CLONE_TIMEOUT
			)
		) from error

	if result.returncode != 0:
		detail = (result.stderr or result.stdout or "").strip()

		raise RuntimeError(
			_("Could not clone {url}: {error}").format(
				url=url, error=detail[-1000:] or _("git clone failed")
			)
		)


def install_plugin_from_git(url):
	"""Install the plugin files found in a git repository."""
	url = _validate_git_url(url)
	directory = plugins_directory()

	if not os.path.isdir(directory):
		raise FileNotFoundError(
			_("Plugins directory not found: {path}").format(path=directory)
		)

	temp_root = tempfile.mkdtemp(prefix="devsimpy_plugin_")

	try:
		repository = os.path.join(temp_root, "repository")
		_git_clone(url, repository)
		candidates = _find_plugin_files(repository)

		if not candidates:
			raise ValueError(
				_(
					"No plugin .py file found in {url}: expected .py files at the "
					"repository root or in its plugins/ directory."
				).format(url=url)
			)

		installed = []
		updated = []
		config_files = []

		for source in candidates:
			name = _validate_plugin_name(os.path.splitext(os.path.basename(source))[0])

			try:
				with open(source, encoding="utf-8") as stream:
					source_code = stream.read()

				compile(source_code, source, "exec")
			except (OSError, UnicodeDecodeError, SyntaxError) as error:
				raise ValueError(
					_("Invalid plugin file {name}: {error}").format(name=name, error=error)
				) from error

			target = _plugin_path(name, directory)

			if os.path.isfile(target):
				updated.append(name)
			else:
				installed.append(name)

			shutil.copyfile(source, target)

			source_config = os.path.join(os.path.dirname(source), f"{name}.cfg")
			target_config = _plugin_config_path(name, directory)

			if os.path.isfile(source_config) and not os.path.exists(target_config):
				shutil.copyfile(source_config, target_config)
				config_files.append(f"{name}.cfg")

		names = sorted(set(installed) | set(updated))
		_update_registered_plugins(add=names, directory=directory)

		return {
			"source": url,
			"plugins_path": directory,
			"installed": installed,
			"updated": updated,
			"config_files": config_files,
		}
	finally:
		shutil.rmtree(temp_root, ignore_errors=True)


def handle_plugin_arguments(args):
	"""Apply the plugin management options and write the result as JSON."""
	output = {}
	action_done = False

	if args.plugin_install is not None:
		output["install"] = install_plugin_from_git(args.plugin_install)
		action_done = True

	if args.plugin_config is not None:
		name, config_file = args.plugin_config
		output["config"] = configure_plugin(name, config_file)
		action_done = True

	if args.plugin_activate is not None:
		output["activate"] = activate_plugin(args.plugin_activate)
		action_done = True

	if args.plugin_deactivate is not None:
		output["deactivate"] = deactivate_plugin(args.plugin_deactivate)
		action_done = True

	if args.plugin_delete is not None:
		output["delete"] = delete_plugin(args.plugin_delete)
		action_done = True

	if args.plugin_list or not action_done:
		output.update(list_plugins())

	sys.stdout.write(json.dumps(output, indent=2) + "\n")


def _redact_text(value, secrets):
	"""Return ``value`` as text with every configured secret removed."""
	text = str(value)

	for secret in secrets or []:
		secret = str(secret or "")

		if secret:
			text = text.replace(secret, "***")

	return text


class AITrace:
	"""Append a timestamped, secret-free trace to ``log.md``."""

	def __init__(self, log_path, secrets=None):
		self.log_path = log_path
		self.secrets = [secret for secret in (secrets or []) if secret]

	def redact(self, value):
		return _redact_text(value, self.secrets)

	def start(self, title):
		self._write_line(title, mode="w")

	def write(self, message):
		self._write_line(message, mode="a")

	def _write_line(self, message, mode):
		timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
		text = self.redact(message)
		with open(self.log_path, mode, encoding="utf-8") as stream:
			stream.write(f"[{timestamp}] {text}\n")


def ai_output_stem(output_file):
	"""Return the model stem of an AI output path.

	A ``.ses.json`` suffix is ignored so ``traffic.ses.json`` uses the
	``traffic`` model name, like ``traffic.dsp``.
	"""
	basename = os.path.basename(str(output_file))
	lower = basename.lower()

	if lower.endswith(".ses.json"):
		return basename[: -len(".ses.json")]

	return os.path.splitext(basename)[0]


def resolve_ai_output_path(output_file):
	"""Return ``(run_directory, output_path)`` for an AI generated file.

	A bare ``traffic.dsp`` is written to ``ai_generated/traffic/traffic.dsp``.
	An explicit path such as ``custom/path/traffic.dsp`` keeps its directory.
	The same layout is used for a generated SES JSON file; a bare
	``traffic.ses.json`` is written to
	``ai_generated/traffic/traffic.ses.json``.
	"""
	normalized = os.path.normpath(str(output_file))
	directory, basename = os.path.split(normalized)

	if not directory:
		stem = ai_output_stem(basename)
		directory = os.path.join("ai_generated", stem)

	return directory, os.path.join(directory, basename)


def write_ai_ses_file(ses, path):
	"""Write the normalized SES JSON to ``path`` atomically."""
	path = str(path)
	directory = os.path.dirname(os.path.abspath(path))

	if directory:
		os.makedirs(directory, exist_ok=True)

	temporary = f"{path}.tmp"

	try:
		with open(temporary, "w", encoding="utf-8", newline="\n") as stream:
			json.dump(ses, stream, indent=2, ensure_ascii=False)
			stream.write("\n")

		os.replace(temporary, path)
	finally:
		if os.path.exists(temporary):
			try:
				os.remove(temporary)
			except OSError:
				pass

	return path


def load_ai_ontology_file(path):
	"""Return ``(path, extracted_text)`` for the ontology ``path``."""
	path = str(path or "").strip()

	if not path:
		return "", ""

	if not os.path.isfile(path):
		raise ValueError(
			_("Ontology file '{path}' does not exist.").format(path=path)
		)

	try:
		from plugins import ses_generator

		text = ses_generator.extract_ontology_text(path)
	except OSError as error:
		raise ValueError(
			_("Ontology file '{path}' cannot be read: {error}").format(
				path=path, error=error
			)
		) from error
	except Exception as error:
		raise ValueError(str(error)) from error

	if not str(text or "").strip():
		raise ValueError(
			_("Ontology file '{path}' is empty.").format(path=path)
		)

	return path, text


def load_ai_ses_file(path):
	"""Load and normalize an SES from a JSON file or a model archive.

	Returns:
		tuple: ``(normalized_ses, metadata)`` where ``metadata`` is the
			payload stored in an archive or JSON payload file, or None.
	"""
	path = str(path or "").strip()

	if not path:
		raise ValueError(_("No SES file was provided."))

	if not os.path.isfile(path):
		raise ValueError(_("SES file '{path}' does not exist.").format(path=path))

	### Restrict reads to the working directory or the user's home directory.
	resolved_path = _resolve_allowed_path(path)

	if resolved_path is None:
		raise ValueError(
			_("SES file '{path}' is outside the allowed directories.").format(
				path=path
			)
		)

	path = resolved_path

	def ses_generator_module():
		from plugins import ses_generator

		return ses_generator

	try:
		ses_module = ses_generator_module()
	except Exception as error:
		raise ValueError(str(error)) from error

	metadata = None

	if path.lower().endswith((".cmd", ".amd")):
		payload = ses_module.read_ses(path)

		if not isinstance(payload, dict) or not isinstance(payload.get("ses"), dict):
			raise ValueError(
				_(
					"The model archive '{path}' does not contain a readable "
					"SES (ses.json)."
				).format(path=path)
			)

		data = payload["ses"]
		metadata = payload
	else:
		try:
			raw = ses_module.read_ses_file(path)
		except OSError as error:
			raise ValueError(
				_("SES file '{path}' cannot be read: {error}").format(
					path=path, error=error
				)
			) from error

		try:
			data = json.loads(raw)
		except ValueError as error:
			raise ValueError(
				_("SES file '{path}' is not valid JSON: {error}").format(
					path=path, error=error
				)
			) from error

		if isinstance(data, dict) and isinstance(data.get("ses"), dict):
			metadata = data
			data = data["ses"]

	if not isinstance(data, dict):
		raise ValueError(  # noqa: TRY004
			_("SES file '{path}' does not contain a JSON object.").format(path=path)
		)

	try:
		ses = ses_module.normalize_ses(data)
	except Exception as error:
		raise ValueError(
			_("SES file '{path}' is invalid: {error}").format(path=path, error=error)
		) from error

	return ses, metadata


def _ai_submodel_list(structure):
	"""Return the mutable list of submodels of a raw coupled structure."""
	raw_submodels = (
		structure.get("submodels")
		or structure.get("models")
		or structure.get("components")
		or []
	)

	return raw_submodels if isinstance(raw_submodels, list) else []


def disable_ai_submodel_generation(structure, trace=None):
	"""Turn generated or copied submodels into empty stubs.

	Used by ``-ai_structure_only``: no atomic code is requested from the AI.
	"""
	from CoupledStructure import GENERATE_ALIASES

	for position, submodel in enumerate(_ai_submodel_list(structure)):
		if not isinstance(submodel, dict):
			continue

		mode = str(
			submodel.get("generate", "existing") or "existing"
		).strip().lower()
		mode = GENERATE_ALIASES.get(mode, mode)

		if mode not in ("behavior", "copy"):
			continue

		label = str(submodel.get("label") or f"Model{position + 1}").strip()
		submodel["generate"] = "stub"
		submodel["code"] = ""

		if trace is not None:
			trace.write(
				f"Structure only: '{label}' is created as an empty atomic model."
			)

	return structure


def generate_ai_submodel_codes(structure, coupled_name, adapter, catalog, trace=None):
	"""Generate the atomic code requested by the coupled structure.

	Submodels whose code generation fails are replaced by empty stubs so a
	single malformed answer does not abort the whole coupled model.
	"""
	from CoupledStructure import GENERATE_ALIASES, generate_submodel_code

	for position, submodel in enumerate(_ai_submodel_list(structure)):
		if not isinstance(submodel, dict):
			continue

		mode = str(
			submodel.get("generate", "existing") or "existing"
		).strip().lower()
		mode = GENERATE_ALIASES.get(mode, mode)

		if mode not in ("behavior", "copy"):
			continue

		if str(submodel.get("code") or "").strip():
			continue

		label = str(submodel.get("label") or f"Model{position + 1}").strip()
		behavior = str(
			submodel.get("behavior")
			or submodel.get("behaviour")
			or submodel.get("specification")
			or submodel.get("description")
			or ""
		).strip()

		if not behavior:
			continue

		if trace is not None:
			trace.write(f"Generating atomic model '{label}'...")

		try:
			code = generate_submodel_code(
				submodel,
				coupled_name,
				adapter,
				catalog=catalog,
			)
		except Exception as error:
			submodel["generate"] = "stub"
			submodel["code"] = ""

			if trace is not None:
				trace.write(
					f"Atomic model '{label}' could not be generated: {error}. "
					"An empty atomic model is used instead."
				)

			continue

		if not str(code or "").strip():
			submodel["generate"] = "stub"
			submodel["code"] = ""

			if trace is not None:
				trace.write(
					f"Atomic model '{label}' returned no code; an empty atomic "
					"model is used instead."
				)

			continue

		submodel["code"] = code

		if trace is not None:
			trace.write(f"Atomic model '{label}' generated.")

	return structure


def parse_ai_test_duration(simulation_time):
	"""Return the duration used by ``-ai_test`` (default: 10)."""
	text = str(simulation_time or "").strip()

	if not text:
		text = "10"

	if text in ("ntl", "inf"):
		return float("inf")

	try:
		return int(text)
	except ValueError as error:
		raise ValueError(
			_("Invalid simulation time: {value}").format(value=simulation_time)
		) from error


def apply_ai_generation_settings(args):
	"""Apply the AI CLI options and return the resolved provider settings."""
	load_ai_settings()

	if args.ai_provider is not None:
		select_ai_provider(args.ai_provider)

	if args.ai_api_key is not None:
		set_ai_api_key(args.ai_api_key)

	if args.ai_model is not None:
		set_ai_model(args.ai_model)

	if args.ai_api_url is not None:
		set_ai_api_url(args.ai_api_url)

	if args.ai_save:
		save_ai_settings()

	provider = resolve_ai_provider()
	model = current_ai_model(provider)
	api_url = get_ai_api_url(provider)
	stored_key = str(_ai_params().get("CHATGPT_API_KEY", "") or "").strip()
	api_key = stored_key if provider == "ChatGPT" else ""

	return provider, model, api_url, api_key, stored_key


def _run_ai_ses_generation(args, trace, adapter, prompt, model_name, output_path):
	"""Generate an SES JSON file and return the CLI exit code."""
	try:
		from plugins import ses_generator

		ontology_path = ""
		ontology_text = ""

		if args.ai_ontology:
			ontology_path, ontology_text = load_ai_ontology_file(args.ai_ontology)
			trace.write(
				f"Ontology extracted: {ontology_path} "
				f"({len(ontology_text)} character(s))"
			)
		else:
			trace.write("No ontology provided.")

		trace.write("Generating System Entity Structure...")
		ses = ses_generator.generate_ses(
			adapter,
			prompt,
			ontology_text=ontology_text,
			model_name=model_name,
		)
		stats = ses_generator.ses_statistics(ses)
		trace.write(
			f"SES generated: {stats['entities']} entities, "
			f"{stats['aspects']} aspect(s), "
			f"{stats['multi_aspects']} multiple-aspect(s), "
			f"{stats['specializations']} specialization(s)."
		)
		write_ai_ses_file(ses, output_path)
		trace.write(f"Generated SES: {output_path}")
	except Exception as error:
		detail = f"{type(error).__name__}: {error}"
		trace.write(f"Generation failed: {detail}")
		trace.write(traceback.format_exc())
		sys.stderr.write(
			_("ERROR: AI SES generation failed: {error}\n").format(
				error=trace.redact(detail)
			)
		)
		return 1

	sys.stdout.write(_("Generated SES: {path}\n").format(path=output_path))
	sys.stdout.flush()
	return 0


def _run_ai_coupled_generation(
	args, trace, adapter, prompt, model_name, output_path, run_dir, duration
):
	"""Generate a coupled model (optionally from an SES) and return the exit code."""
	try:
		from CoupledStructure import (
			build_model_catalog,
			normalize_coupled_structure,
			parse_json_object,
			write_coupled_model,
		)

		ses_module = None
		ses_used = None
		ontology_path = ""
		ontology_text = ""
		ses_file_path = ""
		catalog = build_model_catalog()
		trace.write(f"Model catalog: {len(catalog)} model(s)")
		with_ef = bool(getattr(args, "with_ef", False))

		if args.ai_ses:
			from plugins import ses_generator

			ses_module = ses_generator
			ses_used, metadata = load_ai_ses_file(args.ai_ses)

			if isinstance(metadata, dict):
				ontology = metadata.get("ontology")

				if isinstance(ontology, dict):
					ontology_path = str(ontology.get("path") or "")
					ontology_text = str(ontology.get("text") or "")

			stats = ses_module.ses_statistics(ses_used)
			trace.write(
				f"SES loaded from {args.ai_ses}: {stats['entities']} entities, "
				f"{stats['aspects']} aspect(s), "
				f"{stats['specializations']} specialization(s)."
			)

			if with_ef:
				had_frame = ses_module.experimental_frame_present(ses_used)
				ses_used = ses_module.ensure_experimental_frame(ses_used)
				trace.write(
					"Experimental Frame included in the SES."
					if not had_frame
					else "Experimental Frame already present in the SES."
				)
		elif args.ai_ontology:
			from plugins import ses_generator

			ses_module = ses_generator
			ontology_path, ontology_text = load_ai_ontology_file(args.ai_ontology)
			trace.write(
				f"Ontology extracted: {ontology_path} "
				f"({len(ontology_text)} character(s))"
			)
			trace.write("Generating System Entity Structure from the ontology...")
			ses_used = ses_module.generate_ses(
				adapter,
				prompt,
				ontology_text=ontology_text,
				model_name=model_name,
				experimental_frame=with_ef,
			)
			stats = ses_module.ses_statistics(ses_used)
			trace.write(
				f"SES generated: {stats['entities']} entities, "
				f"{stats['aspects']} aspect(s), "
				f"{stats['specializations']} specialization(s)."
			)

			if with_ef:
				trace.write("Experimental Frame included in the generated SES.")

			ses_file_path = os.path.join(run_dir, f"{model_name}.ses.json")
			write_ai_ses_file(ses_used, ses_file_path)
			trace.write(f"SES file: {ses_file_path}")

		if ses_used is not None:
			trace.write("Generating coupled model structure from the SES...")
			structure = ses_module.generate_coupled_structure(
				adapter,
				prompt,
				ses_used,
				catalog=catalog,
				model_name=model_name,
				generate_atomic_code=not args.ai_structure_only,
			)
			trace.write("Coupled model structure received.")

			if ses_module.experimental_frame_present(ses_used):
				trace.write(
					"Experimental Frame wiring added: Generator -> system inputs, "
					"system outputs -> Acceptor, Generator/Acceptor -> Transducer."
				)

			if args.ai_structure_only:
				structure = disable_ai_submodel_generation(structure, trace)
			else:
				structure = generate_ai_submodel_codes(
					structure,
					model_name,
					adapter,
					catalog,
					trace=trace,
				)

			ses_module.normalize_submodel_code(structure)
		else:
			from plugins import ses_generator

			if with_ef:
				ses_module = ses_generator

			trace.write("Generating coupled model structure...")
			request_prompt = (
				ses_generator.coupled_prompt_without_ses(
					prompt, experimental_frame=True
				)
				if with_ef
				else prompt
			)
			raw_structure = adapter.generate_coupled_model_json(
				request_prompt,
				catalog=catalog,
				model_name=model_name,
				generate_atomic_code=not args.ai_structure_only,
			)
			trace.write("Coupled model structure received.")
			structure = parse_json_object(raw_structure)

			if with_ef:
				structure = ses_generator.integrate_experimental_frame(structure)
				trace.write(
					"Experimental Frame wiring added: Generator -> system inputs, "
					"system outputs -> Acceptor, Generator/Acceptor -> Transducer."
				)
			else:
				### Raise declared port counts to the ports used by connections
				### before generating atomic models, exactly like the GUI workflow.
				structure = ses_generator.grow_declared_ports(structure)

			if args.ai_structure_only:
				structure = disable_ai_submodel_generation(structure, trace)
			else:
				structure = generate_ai_submodel_codes(
					structure,
					model_name,
					adapter,
					catalog,
					trace=trace,
				)

		trace.write("Validating coupled model structure...")
		structure = normalize_coupled_structure(
			structure,
			catalog=catalog,
			name=model_name,
		)
		ef_required = bool(
			with_ef
			or (
				ses_used is not None
				and ses_module is not None
				and ses_module.experimental_frame_present(ses_used)
			)
		)

		if ef_required:
			ef_errors = ses_module.experimental_frame_wiring_errors(
				structure, ses_used
			)

			if ef_errors:
				raise RuntimeError(
					_("Experimental Frame wiring is incomplete: {errors}").format(
						errors=" ".join(ef_errors)
					)
				)

			trace.write(
				"Experimental Frame wiring verified: Generator -> system inputs, "
				"system outputs -> Acceptor, Generator/Acceptor -> Transducer."
			)

		trace.write(
			"Structure validated: "
			f"{len(structure.get('submodels') or [])} submodel(s), "
			f"{len(structure.get('connections') or [])} connection(s)."
		)
		trace.write("Writing coupled model files...")
		generated = write_coupled_model(
			structure,
			output_path,
			model_name=model_name,
			verify=True,
		)
		trace.write(f"Generated model: {output_path}")
		trace.write(f"Coupled archive: {generated['cmd']}")

		if ses_used is not None:
			expected_ses_path = os.path.join(run_dir, f"{model_name}.ses.json")

			if os.path.abspath(ses_file_path) != os.path.abspath(expected_ses_path):
				write_ai_ses_file(ses_used, expected_ses_path)
				ses_file_path = expected_ses_path
				trace.write(f"SES file: {ses_file_path}")

			payload = ses_module.build_ses_payload(
				ses_used,
				structure=structure,
				prompt=prompt,
				ontology_path=ontology_path,
				ontology_text=ontology_text,
				model_name=model_name,
				output_dir=run_dir,
				experimental_frame=ef_required,
			)

			if not ses_module.write_ses(generated["cmd"], payload):
				raise RuntimeError(
					_("The SES could not be stored in the coupled model archive.")
				)

			trace.write("SES stored in the coupled model archive (ses.json).")

		for submodel in structure.get("submodels") or []:
			archive = submodel.get("archive")

			if archive:
				trace.write(
					f"Submodel '{submodel.get('label')}': {archive}"
				)

	except Exception as error:
		detail = f"{type(error).__name__}: {error}"
		trace.write(f"Generation failed: {detail}")
		trace.write(traceback.format_exc())
		sys.stderr.write(
			_("ERROR: AI model generation failed: {error}\n").format(
				error=trace.redact(detail)
			)
		)
		return 1

	sys.stdout.write(
		_("Generated model: {path}\n").format(path=output_path)
	)
	sys.stdout.flush()

	if args.ai_test:
		trace.write(
			f"Test simulation started: time={duration}, kernel={args.kernel}, "
			f"name={args.name}"
		)

		try:
			yaml_handler = YAMLHandler(output_path)

			if not getattr(yaml_handler, "filename_is_valid", False):
				raise RuntimeError(
					_("Generated model '{path}' is invalid.").format(
						path=output_path
					)
				)

			if ef_required:
				from plugins import ses_generator

				ef_errors = ses_generator.diagram_experimental_frame_wiring_errors(
					yaml_handler.getDiagram(), ses_used
				)

				if ef_errors:
					raise RuntimeError(
						_(
							"The coupled model is not analysed by the "
							"Experimental Frame: {errors}"
						).format(errors=" ".join(ef_errors))
					)

				trace.write(
					"Experimental Frame analysis verified in the generated model."
				)

			devs_model = yaml_handler.getDevsInstance()

			if not devs_model:
				raise RuntimeError(_("No model to simulate!"))

			simulation_result = simulate(
				devs_model,
				duration,
				args.name,
				args.remote,
				args.with_progress,
			)

			if simulation_result is False:
				raise RuntimeError(_("The simulation reported a failure."))
		except Exception as error:
			detail = f"{type(error).__name__}: {error}"
			trace.write(f"Test simulation failed: {detail}")
			trace.write(traceback.format_exc())
			sys.stderr.write(
				_("ERROR: Test simulation failed: {error}\n").format(
					error=trace.redact(detail)
				)
			)
			return 1

		trace.write("Test simulation completed.")

	return 0


def run_ai_generation(args):
	"""Generate an SES or a coupled ``.dsp`` model and optionally simulate it."""
	ses_only = args.ai_create_ses is not None
	prompt = str(
		args.ai_create_ses if ses_only else args.ai_create or ""
	).strip()
	run_dir, output_path = resolve_ai_output_path(args.filename)
	title = "AI SES generation" if ses_only else "AI coupled model generation"

	try:
		provider, model, api_url, api_key, stored_key = (
			apply_ai_generation_settings(args)
		)
	except Exception as error:
		secrets = [
			str(_ai_params().get("CHATGPT_API_KEY", "") or "").strip(),
			str(args.ai_api_key or "").strip(),
		]
		detail = _redact_text(f"{error}", secrets)

		try:
			os.makedirs(run_dir, exist_ok=True)
			trace = AITrace(os.path.join(run_dir, "log.md"), secrets=secrets)
			trace.start(title)
			trace.write(f"AI configuration failed: {detail}")
		except OSError:
			pass

		sys.stderr.write(_("ERROR: {error}\n").format(error=detail))
		return 1

	secrets = [stored_key, str(args.ai_api_key or "").strip()]
	model_name = ai_output_stem(output_path)

	duration = None

	if not ses_only and args.ai_test:
		try:
			duration = parse_ai_test_duration(args.simulation_time)
		except ValueError as error:
			sys.stderr.write(_("ERROR: {error}\n").format(error=error))
			return 1

	sys.stdout.write(f"AI provider: {provider}\n")
	sys.stdout.write(f"AI model: {model}\n")
	sys.stdout.flush()

	try:
		os.makedirs(run_dir, exist_ok=True)
	except OSError as error:
		sys.stderr.write(_("ERROR: {error}\n").format(error=error))
		return 1

	trace = AITrace(os.path.join(run_dir, "log.md"), secrets=secrets)

	try:
		trace.start(title)
		trace.write(f"AI provider: {provider}")
		trace.write(f"AI model: {model}")
		trace.write(f"Prompt: {prompt}")
		trace.write(f"Output file: {output_path}")

		if ses_only:
			if args.ai_ontology:
				trace.write(f"Ontology file: {args.ai_ontology}")
			else:
				trace.write("No ontology file provided.")
		else:
			trace.write(
				"Mode: structure only"
				if args.ai_structure_only
				else "Mode: full generation"
			)
			trace.write(
				"Experimental Frame: included (-with_ef)"
				if getattr(args, "with_ef", False)
				else "Experimental Frame: not requested"
			)

			if args.ai_ses:
				trace.write(f"SES input: {args.ai_ses}")
			elif args.ai_ontology:
				trace.write(f"Ontology file: {args.ai_ontology}")
	except OSError as error:
		sys.stderr.write(_("ERROR: {error}\n").format(error=error))
		return 1

	try:
		from AIHeadlessAdapter import HeadlessDevsAdapter

		adapter = HeadlessDevsAdapter(
			provider,
			model_name=model,
			api_url=api_url,
			api_key=api_key,
		)
	except Exception as error:
		detail = _redact_text(f"{error}", secrets)
		trace.write(f"AI adapter initialization failed: {detail}")
		sys.stderr.write(_("ERROR: {error}\n").format(error=detail))
		return 1

	### Preflight runs before generation: an unreachable or misconfigured
	### provider must never leave a generated .dsp or SES file behind.
	try:
		adapter.ensure_ready()
	except Exception as error:
		detail = _redact_text(f"{error}", secrets)
		trace.write(f"AI preflight failed: {detail}")
		sys.stderr.write(
			_("ERROR: AI preflight failed: {error}\n").format(error=detail)
		)
		return 1

	trace.write("AI preflight: OK")

	if ses_only:
		return _run_ai_ses_generation(
			args, trace, adapter, prompt, model_name, output_path
		)

	return _run_ai_coupled_generation(
		args, trace, adapter, prompt, model_name, output_path, run_dir, duration
	)


# -------------------------------------------------------------------
if __name__ == "__main__":
	import argparse

	### Arguments forwarded by devsimpy.py --nogui through the environment
	### instead of the command line (avoids argument-injection sinks).
	forwarded_arguments = os.environ.pop("DEVSIMPY_NOGUI_ARGS", "")
	if forwarded_arguments:
		sys.argv[1:1] = json.loads(forwarded_arguments)

	parser = argparse.ArgumentParser(
		prog="devsimpy-nogui.py",
		description=_(
			"DEVSimPy without GUI: simulate a DEVS model, convert or export a model,\n"
			"inspect its atomic models, or manage the AI settings used to generate\n"
			"models.\n"
			"\n"
			"Available modes:\n"
			"  simulation          filename SIMULATION_TIME [-kernel KERNEL] [-remote]\n"
			"                      [-name NAME] [-rt] [-with_progress]\n"
			"  zip export          filename -zip ARCHIVE.zip [-kernel KERNEL] [-rt]\n"
			"                      [-docker] [-sim_kernel]\n"
			"  javascript export   filename -js\n"
			"  json export         filename -json\n"
			"  blocks list         filename -blockslist\n"
			"  block parameters    filename -blockargs LABEL [-updateblockargs DICT]\n"
			"  memory diagnostic   filename -tracemalloc\n"
			"  AI management       -ai_provider ... (no model file required)\n"
			"  AI model generation  OUTPUT.dsp -ai_create PROMPT\n"
			"                      [-ai_structure_only] [-with_ef]\n"
			"                      [-ai_test [SIMULATION_TIME]]\n"
			"                      [-ai_ontology ONTOLOGY | -ai_ses SES]\n"
			"  AI SES generation    OUTPUT.json -ai_create_ses PROMPT [-ai_ontology ONTOLOGY]\n"
			"  plugin management   -plugin_list | -plugin_install URL |\n"
			"                      -plugin_activate NAME | -plugin_deactivate NAME |\n"
			"                      -plugin_config NAME CFG | -plugin_delete NAME\n"
			"                      (no model file required)\n"
			"\n"
			"The model file can be a .dsp or a YAML file. The simulation time is\n"
			"expressed in time units; use 'inf' or 'ntl' for no time limit."
		),
		epilog=_(
			"Examples:\n"
			"  # Simulate for 10 time units with the default PyDEVS kernel\n"
			"  python devsimpy-nogui.py model.dsp 10\n"
			"\n"
			"  # Simulate with PyPDEVS in real time\n"
			"  python devsimpy-nogui.py model.dsp 50 -kernel PyPDEVS -rt\n"
			"\n"
			"  # Simulate without time limit (NTL) with BrokerDEVS\n"
			"  python devsimpy-nogui.py model.dsp ntl -kernel BrokerDEVS\n"
			"\n"
			"  # Name the simulation and print its progress\n"
			"  python devsimpy-nogui.py model.dsp 10 -name my_run -with_progress\n"
			"\n"
			"  # Build a standalone archive with the simulation kernel and a Dockerfile\n"
			"  python devsimpy-nogui.py model.dsp -zip package.zip -sim_kernel -docker\n"
			"\n"
			"  # Export the model to JavaScript or to JSON\n"
			"  python devsimpy-nogui.py model.dsp -js\n"
			"  python devsimpy-nogui.py model.dsp -json\n"
			"\n"
			"  # List the atomic models, then read or update their parameters\n"
			"  python devsimpy-nogui.py model.dsp -blockslist\n"
			"  python devsimpy-nogui.py model.dsp -blockargs my_block\n"
			"  python devsimpy-nogui.py model.dsp -blockargs my_block "
			"-updateblockargs \"{'param': 2}\"\n"
			"\n"
			"AI management examples (no model file needed):\n"
			"  python devsimpy-nogui.py -ai_providers\n"
			"  python devsimpy-nogui.py -ai_provider Ollama -ai_models\n"
			"  python devsimpy-nogui.py -ai_provider 'LM Studio' "
			"-ai_api_url http://localhost:1234/v1 -ai_models\n"
			"  python devsimpy-nogui.py -ai_provider ChatGPT -ai_api_key <key> "
			"-ai_model gpt-4.1-nano -ai_save\n"
			"\n"
			"AI generation examples (OUTPUT.dsp is created or overwritten):\n"
			"  python devsimpy-nogui.py traffic.dsp -ai_create 'a traffic light system'\n"
			"  python devsimpy-nogui.py traffic.dsp -ai_create 'a traffic light system' "
			"-ai_structure_only\n"
			"  python devsimpy-nogui.py traffic.dsp -ai_create 'a traffic light system' "
			"-with_ef -ai_test 10 -with_progress\n"
			"  python devsimpy-nogui.py traffic.dsp -ai_create 'a traffic light system' "
			"-ai_test 10 -with_progress\n"
			"  python devsimpy-nogui.py traffic.ses.json -ai_create_ses "
			"'a traffic light system' -ai_ontology traffic.owl\n"
			"  python devsimpy-nogui.py traffic.dsp -ai_create 'a traffic light system' "
			"-ai_ses traffic.ses.json -ai_test 10\n"
			"\n"
			"Plugin management examples (no model file needed):\n"
			"  python devsimpy-nogui.py -plugin_list\n"
			"  python devsimpy-nogui.py -plugin_install "
			"https://example.org/my_plugin.git\n"
			"  python devsimpy-nogui.py -plugin_config trace_analyst "
			"trace_analyst.cfg\n"
			"  python devsimpy-nogui.py -plugin_activate trace_analyst\n"
			"  python devsimpy-nogui.py -plugin_deactivate trace_analyst\n"
			"  python devsimpy-nogui.py -plugin_delete trace_analyst\n"
			"\n"
			"Notes:\n"
			"  - The AI and plugin management options are handled before the model\n"
			"    file and exit after printing their result as JSON.\n"
			"  - JSON results are written on stdout; errors are written on stderr and\n"
			"    exit with code 1.\n"
			"  - -docker and -sim_kernel only apply together with -zip, and\n"
			"    -updateblockargs only applies together with -blockargs."
		),
		formatter_class=argparse.RawDescriptionHelpFormatter,
	)
	# model file (optional only for the AI management options)
	parser.add_argument(
		"filename",
		nargs="?",
		help=_(
			"DEVSimPy model file (.dsp or YAML); required unless AI or plugin "
			"options are used"
		),
	)
	# simulation duration (required in simulation mode)
	parser.add_argument(
		"simulation_time",
		nargs="?",
		help=_(
			"Simulation time in time units, or 'inf'/'ntl' for no time limit; "
			"required for a simulation"
		),
		default="",
		type=str,
	)

	simulation = parser.add_argument_group(_("simulation options"))
	simulation.add_argument(
		"-kernel",
		help=_("Simulation kernel: PyDEVS (default), PyPDEVS (parallel) or BrokerDEVS (ms4Me)"),
		type=str,
		default="PyDEVS",
	)
	simulation.add_argument(
		"-rt",
		help=_("Run in real time; only with PyPDEVS (simulation) or -zip"),
		action="store_true",
	)
	simulation.add_argument(
		"-remote", help=_("Remote execution of the simulation"), action="store_true"
	)
	simulation.add_argument(
		"-name", help=_("Simulation name (default: simu)"), type=str, default="simu"
	)
	simulation.add_argument(
		"-with_progress",
		help=_("Print simulation progress information on stdout"),
		action="store_true",
	)

	export = parser.add_argument_group(_("conversion, export and inspection options"))
	export.add_argument(
		"-zip",
		nargs="?",
		help=_("Build a standalone archive; the name must end with .zip"),
		type=str,
	)
	export.add_argument(
		"-docker",
		help=_("With -zip: add a Dockerfile that runs the exported model"),
		action="store_true",
	)
	export.add_argument(
		"-sim_kernel",
		help=_("With -zip: include the simulation kernel in the archive"),
		action="store_true",
	)
	export_mode = export.add_mutually_exclusive_group()
	export_mode.add_argument(
		"-js",
		"--javascript",
		help=_("Generate the JavaScript version of the model"),
		action="store_true",
	)
	export_mode.add_argument(
		"-json", help=_("Print the model as JSON on stdout"), action="store_true"
	)
	export_mode.add_argument(
		"-blockslist",
		help=_("Print the labels of the atomic models of the master model (JSON)"),
		action="store_true",
	)
	export_mode.add_argument(
		"-blockargs",
		help=_("Print the parameters of the atomic model LABEL (JSON)"),
		type=str,
		metavar="LABEL",
	)
	export_mode.add_argument(
		"-tracemalloc",
		help=_("Trace Python memory allocations (diagnostic)"),
		action="store_true",
	)
	export.add_argument(
		"-updateblockargs",
		help=_("With -blockargs: update the parameters from a JSON/Python dict"),
		type=str,
		default="",
		metavar="DICT",
	)

	ai = parser.add_argument_group(_("AI management options"))
	ai.add_argument(
		"-ai_provider",
		"--ai-provider",
		help=_("Select the active provider: ChatGPT, Ollama, LM Studio or none"),
		type=str,
		default=None,
		metavar="PROVIDER",
	)
	ai.add_argument(
		"-ai_model",
		"--ai-model",
		help=_("Select the model used by the active AI provider"),
		type=str,
		default=None,
		metavar="MODEL",
	)
	ai.add_argument(
		"-ai_models",
		"--ai-models",
		help=_("List the models available from the active AI provider"),
		action="store_true",
	)
	ai.add_argument(
		"-ai_api_url",
		"--ai-api-url",
		help=_("Set the active API URL of the selected AI provider"),
		type=str,
		default=None,
		metavar="URL",
	)
	ai.add_argument(
		"-ai_api_key",
		"--ai-api-key",
		help=_("Set the OpenAI API key used by ChatGPT"),
		type=str,
		default=None,
		metavar="KEY",
	)
	ai.add_argument(
		"-ai_providers",
		"--ai-providers",
		help=_("List the supported providers with their API URL and model"),
		action="store_true",
	)
	ai.add_argument(
		"-ai_save",
		"--ai-save",
		help=_("Save the AI selection in the user configuration (.devsimpy)"),
		action="store_true",
	)
	ai.add_argument(
		"-ai_create",
		"--ai-create",
		help=_("Generate a coupled .dsp model from the PROMPT (requires OUTPUT.dsp)"),
		type=str,
		default=None,
		metavar="PROMPT",
	)
	ai.add_argument(
		"-ai_structure_only",
		"--ai-structure-only",
		help=_("With -ai_create: skip atomic code generation and create stubs"),
		action="store_true",
	)
	ai.add_argument(
		"-ai_test",
		"--ai-test",
		help=_(
			"With -ai_create: simulate the generated model after generation "
			"(simulation time defaults to 10)"
		),
		action="store_true",
	)
	ai.add_argument(
		"-with_ef",
		"--with-ef",
		help=_(
			"With -ai_create: include the Experimental Frame (Generator, "
			"Acceptor and Transducer) and wire it to the coupled model"
		),
		action="store_true",
	)
	ai.add_argument(
		"-ai_create_ses",
		"--ai-create-ses",
		help=_(
			"Generate a System Entity Structure JSON file from PROMPT "
			"(requires OUTPUT.json)"
		),
		type=str,
		default=None,
		metavar="PROMPT",
	)
	ai.add_argument(
		"-ai_ontology",
		"--ai-ontology",
		help=_(
			"With -ai_create_ses or -ai_create: ontology file used to derive the SES"
		),
		type=str,
		default=None,
		metavar="PATH",
	)
	ai.add_argument(
		"-ai_ses",
		"--ai-ses",
		help=_(
			"With -ai_create: SES JSON file or model archive used to guide "
			"the coupled model generation"
		),
		type=str,
		default=None,
		metavar="PATH",
	)

	plugins = parser.add_argument_group(_("plugin management options"))
	plugins.add_argument(
		"-plugin_list",
		"--plugin-list",
		help=_("List the installed plugins with their active state and configuration"),
		action="store_true",
	)
	plugins.add_argument(
		"-plugin_install",
		"--plugin-install",
		help=_(
			"Clone a git URL and install the plugin .py files found at its "
			"root or in its plugins/ directory"
		),
		type=str,
		default=None,
		metavar="URL",
	)
	plugins.add_argument(
		"-plugin_config",
		"--plugin-config",
		help=_("Install CFG as the .cfg configuration file of the plugin NAME"),
		nargs=2,
		default=None,
		metavar=("NAME", "CFG"),
	)
	plugins.add_argument(
		"-plugin_activate",
		"--plugin-activate",
		help=_("Activate the plugin NAME and persist it in the user configuration"),
		type=str,
		default=None,
		metavar="NAME",
	)
	plugins.add_argument(
		"-plugin_deactivate",
		"--plugin-deactivate",
		help=_("Deactivate the plugin NAME and persist it in the user configuration"),
		type=str,
		default=None,
		metavar="NAME",
	)
	plugins.add_argument(
		"-plugin_delete",
		"--plugin-delete",
		help=_("Delete the plugin NAME, its .cfg file and its active entry"),
		type=str,
		default=None,
		metavar="NAME",
	)

	args = parser.parse_args()

	### AI coupled model or SES generation
	ai_create_mode = (
		args.ai_create is not None
		or args.ai_create_ses is not None
		or args.ai_structure_only
		or args.ai_test
		or args.with_ef
		or args.ai_ontology is not None
		or args.ai_ses is not None
	)

	if ai_create_mode:
		ses_only = args.ai_create_ses is not None

		if args.ai_create is not None and ses_only:
			sys.stderr.write(
				_("ERROR: -ai_create and -ai_create_ses cannot be combined.\n")
			)
			sys.exit(1)

		if args.with_ef and ses_only:
			sys.stderr.write(
				_("ERROR: -with_ef cannot be used with -ai_create_ses.\n")
			)
			sys.exit(1)

		if args.with_ef and not args.ai_create:
			sys.stderr.write(
				_("ERROR: -with_ef requires -ai_create.\n")
			)
			sys.exit(1)

		if args.ai_create is None and not ses_only:
			sys.stderr.write(
				_(
					"ERROR: -ai_structure_only, -ai_test, -with_ef, "
					"-ai_ontology and -ai_ses require -ai_create or "
					"-ai_create_ses.\n"
				)
			)
			sys.exit(1)

		if args.ai_ses is not None and not args.ai_create:
			sys.stderr.write(
				_("ERROR: -ai_ses requires -ai_create.\n")
			)
			sys.exit(1)

		if not args.filename:
			parser.error(_("the following arguments are required: filename"))

		prompt = str(
			args.ai_create_ses if ses_only else args.ai_create or ""
		).strip()

		if not prompt:
			flag = "-ai_create_ses" if ses_only else "-ai_create"
			sys.stderr.write(
				_("ERROR: {flag} requires a non-empty prompt.\n").format(flag=flag)
			)
			sys.exit(1)

		if ses_only and not str(args.filename).lower().endswith(".json"):
			sys.stderr.write(
				_("ERROR: the SES output file must end with .json!\n")
			)
			sys.exit(1)

		if not ses_only and not str(args.filename).lower().endswith(".dsp"):
			sys.stderr.write(
				_("ERROR: the output file must end with .dsp!\n")
			)
			sys.exit(1)

		if ses_only and (args.ai_structure_only or args.ai_test):
			sys.stderr.write(
				_(
					"ERROR: -ai_structure_only and -ai_test cannot be used "
					"with -ai_create_ses.\n"
				)
			)
			sys.exit(1)

		if args.ai_structure_only and args.ai_test:
			sys.stderr.write(
				_("ERROR: -ai_test cannot be used with -ai_structure_only.\n")
			)
			sys.exit(1)

		if args.ai_ses is not None and args.ai_ontology is not None:
			sys.stderr.write(
				_(
					"ERROR: -ai_ses and -ai_ontology cannot be combined: "
					"the SES already carries its ontology.\n"
				)
			)
			sys.exit(1)

		if args.ai_providers or args.ai_models:
			sys.stderr.write(
				_(
					"ERROR: -ai_providers and -ai_models cannot be combined "
					"with -ai_create or -ai_create_ses.\n"
				)
			)
			sys.exit(1)

		if args.ai_test:
			try:
				parse_ai_test_duration(args.simulation_time)
			except ValueError as error:
				sys.stderr.write(_("ERROR: {error}\n").format(error=error))
				sys.exit(1)

		configure_kernel(args.kernel, args.rt)
		sys.exit(run_ai_generation(args))

	### AI management is handled before any model file is required
	ai_action = any(
		(
			args.ai_provider is not None,
			args.ai_model is not None,
			args.ai_models,
			args.ai_api_url is not None,
			args.ai_api_key is not None,
			args.ai_providers,
			args.ai_save,
		)
	)

	if ai_action:
		try:
			handle_ai_arguments(args)
		except Exception as error:
			sys.stderr.write(_("ERROR: {error}\n").format(error=error))
			sys.exit(1)

		sys.exit(0)

	### plugin management is handled before any model file is required
	plugin_action = any(
		(
			args.plugin_list,
			args.plugin_install is not None,
			args.plugin_config is not None,
			args.plugin_activate is not None,
			args.plugin_deactivate is not None,
			args.plugin_delete is not None,
		)
	)

	if plugin_action:
		try:
			handle_plugin_arguments(args)
		except Exception as error:
			sys.stderr.write(_("ERROR: {error}\n").format(error=error))
			sys.exit(1)

		sys.exit(0)

	if not args.filename:
		parser.error(_("the following arguments are required: filename"))

	configure_kernel(args.kernel, args.rt)

	filename = args.filename

	assert os.path.exists(filename), _(f"ERROR: {filename} file does not exist!\n")  # noqa: INT001

	yamlHandler = YAMLHandler(filename)

	assert yamlHandler.filename_is_valid, _(f"ERROR: {filename} is invalid!\n")  # noqa: INT001

	if args.zip:
		# zip exportation
		assert args.zip.endswith(".zip"), _(
			f"ERROR: {filename} Invalid file type (must be zip file)!\n" # noqa: INT001
		)  
		standalone = StandaloneNoGUI(
			filename,
			args.zip,
			add_sim_kernel=args.sim_kernel,
			add_dockerfile=args.docker,
			rt=args.rt,
			kernel=args.kernel,
		)
		standalone.BuildZipPackage()

	elif args.javascript:
		# Javascript generation
		yamlHandler.getJS()

	elif args.json:
		# Just output JSON
		diagram = yamlHandler.getDiagram()
		j = diagram.toJSON()
		sys.stdout.write(json.dumps(j))

	elif args.blockslist:
		# get the list of models in a master model
		models_list = yamlHandler.getYAMLBlockModelsList()
		sys.stdout.write(json.dumps(models_list))

	elif args.blockargs:
		# model block parameters read or update
		label = args.blockargs
		models_list = yamlHandler.getYAMLBlockModelsList()
		assert label in models_list, _(f"ERROR: Model must belong to the list {models_list}\n")  # noqa: INT001
		if args.updateblockargs:
			# model block is updated
			args = json.loads(args.updateblockargs)
			if isinstance(args, str):
				args = ast.literal_eval(args)
			new_args = list(args.keys())
			real_args = yamlHandler.getYAMLBlockModelArgs(label)
			if all(elem in real_args for elem in new_args):
				new_args = yamlHandler.setYAMLBlockModelArgs(label, args)
			else:
				print(
					f"ERROR: Invalid arguments keys for the model: {list(set(new_args) - set(real_args))}\n"
				)
				sys.exit(1)
		else:
			new_args = yamlHandler.getYAMLBlockModelArgs(label)

		sys.stdout.write(json.dumps(new_args, default=serialize_date))

	else:
		### simulation mode

		### get the simulation duration
		duration_val = args.simulation_time
		duration = float("inf") if duration_val in ("ntl", "inf") else int(duration_val)

		### get the devs model
		devs_model = yamlHandler.getDevsInstance()

		### launch simulation
		if devs_model:
			simulate(devs_model, duration, args.name, args.remote, args.with_progress)
		else:
			sys.stdout.write(_("ERROR: No model to simulate!\n"))
			sys.exit(1)
