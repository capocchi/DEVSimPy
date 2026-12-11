# -*- coding: utf-8 -*-  # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# trace_analyst.py --- Analyse the trace of a simulation with an AI provider
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/10/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
# The plug-in adds a button to the simulation manager (the dialog opened by
# the Simulate command) and opens a chat window where the trace of the
# simulation is analysed by the AI provider selected in the Preferences
# (ChatGPT, Ollama or LM Studio). Questions such as "which model made the
# most transitions?", "is a model stuck in the same state?" or "what is the
# average gap between two events?" are answered from the collected trace.
#
# The trace is collected while the simulation runs, without slowing it down:
# the simulation thread only enqueues a tuple of cheap values (put_nowait);
# a dedicated collector thread drains the queue, formats the records,
# computes the statistics and optionally writes a text file. This is the same
# source of events as the 'verbose' plug-in (the SIM_VERBOSE event), but the
# capture observes PluginManager.trigger_event: the plug-in manager
# enables/disables events globally, so a registered SIM_VERBOSE handler would
# silently stop receiving events as soon as the 'verbose' plug-in is disabled.
#
# The trace blocks are byte-for-byte the text written by the 'verbose'
# plug-in (see LongRunningProcess in verbose.py), in the same order:
#
#     \n\tEXTERNAL TRANSITION: <label> (<model id>)\n
#     \t  New State: <state>\n
#     \t  Input Port Configuration:\n
#     \t    <port>: <value>\n
#     \t  Next scheduled internal transition at <INFINITY|next time>\n
#
#     \n\tINTERNAL TRANSITION: <label> (<model id>)\n
#     \t  New State: <state>\n
#     \t  Output Port Configuration:\n
#     \t    <port>: <value|None>\n
#     \t  Next scheduled internal transition at <INFINITY|next time>\n
#
#     \n\tCollision occurred in <label>, involving:\n
#         \t   <child class name>\n
#     \t  select chooses <dstar class name>\n
#
#     \n* * * * * * * * * * CLOCK : <clock>\n
#
#     No verbose for <model> dynamic model (<model id>)!\n
#
# A trace collected by this plug-in can therefore be read by the Simulation
# Report window of 'verbose' and compared block for block with its output.
# The only differences come from the values captured in the simulation thread
# without copying them: long states, port values and labels are shortened and
# at most MAX_PORTS ports are listed (with a "... (n more port(s))" note).
#
# Nothing outside this file is modified (except the plug-in registry that
# lists this module): the button is added at run time by patching the Base
# class of SimulationGUI, and the 'Properties' button of the Preferences
# Manager opens the settings of the plug-in (Config function).
#
# Settings are stored in trace_analyst.cfg next to this module; the
# TRACE_ANALYST_CONFIG environment variable points to another file when the
# plug-in directory is read only. They edit the collection switch, the four
# display switches of the 'verbose' trace (external/internal transitions,
# clock and collisions), the number of trace blocks kept in memory, the size
# of the excerpt sent to the AI, the number of previous messages kept in the
# conversation and an optional trace file.
#
# Self-test (no graphical display needed):
#     python devsimpy/plugins/trace_analyst.py
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

import builtins
import gettext
import os
import queue
import sys
import threading
import time
from collections import deque
from functools import wraps

### Allow running this file directly for the self-test: the plug-in is
### normally imported with the DEVSimPy package directory already on sys.path.
if __name__ == "__main__":
	_PACKAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

	if _PACKAGE_DIR not in sys.path:
		sys.path.insert(0, _PACKAGE_DIR)

	### the self-test imports DEVSimPy modules that rely on the builtins set
	### by config.UpdateBuiltins (GUI_FLAG, PLUGINS_PATH...)
	from config import UpdateBuiltins

	UpdateBuiltins()

import wx

from PluginManager import PluginManager
from Utilities import load_and_resize_image

_ = gettext.gettext

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Constants
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

### Name used by the plug-in manager to enable/disable this plug-in
PLUGIN_NAME = __name__.rsplit(".", 1)[-1]

### Label of the button added to the simulation manager
BUTTON_LABEL = _("AI Trace Analysis...")

### Name displayed by the settings dialog and the chat window
WINDOW_TITLE = _("AI Trace Analysis")

### Settings file (next to this module unless TRACE_ANALYST_CONFIG is set)
PLUGIN_CONFIG_FILENAME = "trace_analyst.cfg"
CONFIG_ENV_VAR = "TRACE_ANALYST_CONFIG"

DEFAULT_PLUGIN_CONFIG = {
	"collect": True,
	"show_ext": True,
	"show_int": True,
	"show_clock": True,
	"show_coll": True,
	"max_records": 2000,
	"max_pending_events": 20000,
	"max_excerpt_chars": 12000,
	"history_messages": 4,
	"trace_file": "",
}

### Bounds applied to the integer settings read from the file
CONFIG_LIMITS = {
	"max_records": (100, 200000),
	"max_pending_events": (1000, 500000),
	"max_excerpt_chars": (2000, 200000),
	"history_messages": (0, 20),
}

### Settings read as booleans (the switches of the 'verbose' trace)
BOOLEAN_SETTINGS = ("collect", "show_ext", "show_int", "show_clock", "show_coll")

### ``PARAMS_IA`` entry holding the model of each AI provider (same keys as
### the Preferences and as the model chooser of the atomic-model assistant)
MODEL_SETTING_KEYS = {
	"ChatGPT": "CHATGPT_MODEL",
	"Ollama": "OLLAMA_MODEL",
	"LM Studio": "LMSTUDIO_MODEL",
}

### Collector tuning
COLLECTOR_POLL = 0.2
EVENT_DRAIN_BATCH = 2000

### Truncation applied to the values captured in the simulation thread
MAX_LABEL_TEXT = 80
MAX_STATE_TEXT = 160
MAX_VALUE_TEXT = 160
MAX_STATE_ITEMS = 8

### Maximum number of ports listed in one transition block
MAX_PORTS = 16

### The 'verbose' plug-in compares myTimeAdvance with this value
INFINITY = float("inf")

### Number of models listed in the trace summary
MAX_SUMMARY_MODELS = 25

### Maximum number of characters kept in the conversation with the AI
MAX_HISTORY_CHARS = 8000

### Attribute set on the patched functions to make the hooks idempotent
TRIGGER_HOOK_ATTR = "_trace_analyst_trigger_hook"
BUTTON_HOOK_ATTR = "_trace_analyst_button_hook"

SYSTEM_PROMPT = (
	"You are an expert in discrete-event simulation and in the DEVS "
	"formalism. You analyse the execution trace of a DEVSimPy simulation "
	"(PYDEVS kernel).\n"
	"Rules:\n"
	"- Use only the statistics and the trace excerpt you are given; never "
	"invent an event or a number.\n"
	"- The excerpt is truncated: say so when an answer cannot be derived "
	"from it.\n"
	"- Answer with short paragraphs or bullet lists and quote the numbers "
	"you used.\n"
	"- Point out anomalies: a model without any transition, a model stuck "
	"in one state, a sudden gap in the simulation clock, a growing number "
	"of external transitions, a single model dominating the activity.\n"
	"- If the question is not covered by the trace, say it briefly."
)

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Configuration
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


def _config_bool(value, default):
	"""Return the boolean written in the settings file."""
	if isinstance(value, bool):
		return value

	text = str(value or "").strip().lower()

	if text in ("1", "yes", "true", "on", "y"):
		return True

	if text in ("0", "no", "false", "off", "n"):
		return False

	return default


def _config_int(value, default, key):
	"""Return the integer written in the settings file, within its bounds."""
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


def load_plugin_config(path=None):
	"""Read the settings of the plug-in (the defaults when it is missing).

	The file is a plain ``key = value`` list, one setting per line, with
	``#`` comment lines. An unknown key or an unreadable file is ignored so
	that the window always opens with usable settings.
	"""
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

				if key in BOOLEAN_SETTINGS:
					config[key] = _config_bool(value, config[key])
				elif key in CONFIG_LIMITS:
					config[key] = _config_int(value, config[key], key)
				elif key == "trace_file":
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
		"# DEVSimPy trace analyst plug-in settings",
		"# key = value (one setting per line)",
	]

	for key, default in DEFAULT_PLUGIN_CONFIG.items():
		lines.append(f"{key} = {config.get(key, default)}")

	try:
		with open(path, "w", encoding="utf-8") as stream:
			stream.write("\n".join(lines) + "\n")
	except OSError as error:
		sys.stderr.write(f"[trace_analyst] cannot write {path}: {error}\n")
		return False

	_plugin_config = None
	_plugin_config_key = None

	return True


def _plugin_enabled():
	"""Return False when the plug-in has been disabled by the plug-in manager."""
	return PLUGIN_NAME not in PluginManager.disabled_plugin


def _collection_active():
	"""Return True when the trace must be collected."""
	return _plugin_enabled() and bool(plugin_config().get("collect", True))


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Trace capture (simulation thread)
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def _as_float(value):
	"""Return ``value`` as a float, or None when it is not a number."""
	try:
		return float(value)
	except (TypeError, ValueError):
		return None


def _bounded_text(value, limit):
	"""Return a short, ``%s``-like text for ``value``.

	Only the types that are cheap to convert are rendered; a large
	container is summarised instead of being converted, because this
	function runs in the simulation thread.
	"""
	if isinstance(value, str):
		return value if len(value) <= limit else value[:limit] + "..."

	if value is None or isinstance(value, (bool, int, float)):
		return str(value)

	if isinstance(value, (dict, list, tuple, set, frozenset)):
		try:
			length = len(value)
		except TypeError:
			return f"<{type(value).__name__}>"

		if length > MAX_STATE_ITEMS:
			return f"<{type(value).__name__} with {length} items>"

		text = repr(value)

		return text if len(text) <= limit else text[:limit] + "..."

	return f"<{type(value).__name__}>"


def bounded_state(value):
	"""Return the text of a state (the ``%s`` of the 'verbose' trace)."""
	return _bounded_text(value, MAX_STATE_TEXT)


def bounded_value(value):
	"""Return the text of a port value (the ``%s`` of the 'verbose' trace)."""
	return _bounded_text(value, MAX_VALUE_TEXT)


def capture_ports(model, kind):
	"""Return the (port name, value text) pairs listed by 'verbose'.

	The external transition lists the input ports (read with ``peek``, i.e.
	the ``myInput`` dictionary); the internal transition lists the output
	ports (read in ``myOutput``). At most MAX_PORTS pairs are kept so that
	a model with many ports cannot slow the simulation down.
	"""
	attribute = "IPorts" if kind == "ext" else "OPorts"

	try:
		ports = tuple(getattr(model, attribute, None) or ())
	except Exception:
		return (), 0

	pairs = []

	for port in ports[:MAX_PORTS]:
		try:
			if kind == "ext":
				peek = getattr(model, "peek", None)
				value = peek(port) if callable(peek) else None
			else:
				value = getattr(model, "myOutput", {}).get(port, None)
		except Exception:
			value = None

		try:
			name = str(port)
		except Exception:
			name = "?"

		pairs.append((name, bounded_value(value)))

	return tuple(pairs), max(len(ports) - MAX_PORTS, 0)


def capture_transition(model, msg, dstar=None):
	"""Return the cheap tuple describing one transition of ``model``.

	This runs in the simulation thread: the values are read once and no
	line is built here. The tuple is the one accepted by
	``TraceCollector.submit``.
	"""
	try:
		model_id = str(getattr(model, "myID", "") or "")
	except Exception:
		model_id = ""

	getter = getattr(model, "getBlockModel", None)

	if not callable(getter):
		### the message of the 'verbose' plug-in for a model without block
		try:
			text = str(model)
		except Exception:
			text = type(model).__name__

		return ("novb", text[:MAX_LABEL_TEXT], model_id, None, "", (), None, 0)

	label = ""

	try:
		block = getter()
		label = str(getattr(block, "label", "") or "")
	except Exception:
		label = ""

	if not label:
		label = model_id or type(model).__name__

	label = label[:MAX_LABEL_TEXT]

	### a collision is triggered on a coupled model with the chosen model
	children = getattr(model, "immChildren", None)

	if dstar is not None and children is not None:
		try:
			names = tuple(m.__class__.__name__ for m in children)
		except Exception:
			names = ()

		return ("coll", label, model_id, None, "", names, dstar.__class__.__name__, 0)

	### msg == 1 is an external transition, anything else an internal one
	### (the 'verbose' plug-in also falls back to the internal block when an
	### external transition is hidden: this plug-in keeps the two kinds apart)
	kind = "ext" if msg == 1 else "int"

	try:
		time_value = _as_float(getattr(model, "timeLast", None))
	except Exception:
		time_value = None

	try:
		next_time = _as_float(getattr(model, "myTimeAdvance", None))
	except Exception:
		next_time = None

	if next_time is None:
		next_text = None
	elif next_time == INFINITY:
		next_text = "INFINITY"
	else:
		next_text = f"{next_time:f}"

	try:
		state = getattr(model, "state", None)
	except Exception:
		state = None

	ports, overflow = capture_ports(model, kind)

	return (
		kind,
		label,
		model_id,
		time_value,
		bounded_state(state),
		ports,
		next_text,
		overflow,
	)


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Trace formatting and statistics
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def format_event(kind, label, model_id, state_text, ports, next_text=None, overflow=0):
	"""Return the trace block of one captured event.

	The text is the one written by ``LongRunningProcess`` in verbose.py: the
	same headers, the same indentation and the same order of the sections.
	"""
	if kind == "novb":
		return _("No verbose for %s dynamic model (%s)!\n") % (label, model_id)

	if kind == "coll":
		parts = [_("\n\tCollision occurred in %s, involving:\n") % label]
		parts.extend(_("    \t   %s\n") % name for name in ports)

		if next_text:
			parts.append(_("\t  select chooses %s\n") % next_text)

		return "".join(parts)

	if kind == "ext":
		parts = [
			_("\n\tEXTERNAL TRANSITION: %s (%s)\n") % (label, model_id),
			_("\t  New State: %s\n") % state_text,
			_("\t  Input Port Configuration:\n"),
		]
	elif kind == "int":
		parts = [
			_("\n\tINTERNAL TRANSITION: %s (%s)\n") % (label, model_id),
			_("\t  New State: %s\n") % state_text,
			_("\t  Output Port Configuration:\n"),
		]
	else:
		return ""

	for name, value in ports:
		parts.append(f"\t    {name}: {value}\n")

	if overflow:
		parts.append(_("\t    ... (%d more port(s))\n") % overflow)

	if next_text is not None:
		parts.append(_("\t  Next scheduled internal transition at %s\n") % next_text)

	return "".join(parts)


def format_clock(value):
	"""Return the clock line written by the 'verbose' plug-in."""
	return "\n" + "* " * 10 + _("CLOCK : %f \n") % value


class TraceCollector:
	"""Collect the simulation trace in a dedicated thread.

	The simulation thread only enqueues a tuple of already-cheap values;
	formatting, statistics and the optional file writes are done by the
	collector thread, so a running simulation is not slowed down.
	"""

	def __init__(self, max_records=None, max_pending=None):
		config = plugin_config()

		self._lock = threading.Lock()
		self._events = queue.Queue(
			maxsize=int(max_pending or config.get("max_pending_events", 20000))
		)
		self._lines = deque(maxlen=int(max_records or config.get("max_records", 2000)))
		self._stats = {}
		self._counts = {"ext": 0, "int": 0, "coll": 0, "other": 0}
		self._total = 0
		self._dropped = 0
		self._errors = 0
		self._clock_count = 0
		self._clock_min = None
		self._clock_max = None
		self._runs = 0
		self._run_last_clock = None
		self._enabled = False
		self._show = {"ext": True, "int": True, "clock": True, "coll": True}
		self._file = None
		self._file_path = ""
		self._file_failed = False
		self._thread = None
		self._stop = threading.Event()

	## -- simulation thread ------------------------------------------------

	def submit(
		self,
		kind,
		label="",
		model_id="",
		time_value=None,
		state_text="",
		ports=(),
		next_text=None,
		overflow=0,
	):
		"""Queue one event (called in the simulation thread, must stay cheap)."""
		item = (kind, label, model_id, time_value, state_text, ports, next_text, overflow)

		try:
			self._events.put_nowait(item)
		except queue.Full:
			self._dropped += 1
		except Exception:
			self._dropped += 1

	def note_clock(self, clock):
		"""Queue a clock event (called in the simulation thread).

		The clock line of the 'verbose' plug-in is built by the collector
		thread; this only enqueues the float and starts a new run when the
		clock jumps backwards.
		"""
		value = _as_float(clock)

		if value is None:
			return

		last = self._run_last_clock

		if last is not None and value < last:
			self.submit("run", time_value=value)

		self._run_last_clock = value
		self.submit("clock", time_value=value)

	def note_error(self):
		"""Count a capture error without writing to the console."""
		self._errors += 1

	## -- collector thread -------------------------------------------------

	@property
	def enabled(self):
		"""True while the plug-in collects events."""
		return self._enabled

	def start(self):
		"""Start the collector thread (idempotent)."""
		if self._thread is not None and self._thread.is_alive():
			return

		self._stop.clear()
		self._thread = threading.Thread(
			target=self._run,
			name="DEVSimPyTraceCollector",
			daemon=True,
		)
		self._thread.start()

	def stop(self):
		"""Stop the collector thread."""
		self._stop.set()

		if self._thread is not None and self._thread.is_alive():
			self._thread.join(timeout=1.0)

		self._close_file()

	def clear(self):
		"""Forget the collected trace (effective when the call returns).

		The events already queued are dropped first so that they are not
		added back after the statistics have been reset. A single event
		already being processed by the collector thread may still be
		appended right after the call: it is the event in progress.
		"""
		self._drain_events()
		self._reset()

	def _run(self):
		while not self._stop.is_set():
			self._apply_config()

			try:
				item = self._events.get(timeout=COLLECTOR_POLL)
			except queue.Empty:
				self._flush_file()
				continue

			self._process(item)

			for _index in range(EVENT_DRAIN_BATCH):
				try:
					item = self._events.get_nowait()
				except queue.Empty:
					break

				self._process(item)

	def _drain_events(self):
		"""Drop the events still queued (used by clear)."""
		while True:
			try:
				self._events.get_nowait()
			except queue.Empty:
				return

	def _reset(self):
		with self._lock:
			self._lines.clear()
			self._stats.clear()
			self._counts = {"ext": 0, "int": 0, "coll": 0, "other": 0}
			self._total = 0
			self._clock_count = 0
			self._clock_min = None
			self._clock_max = None
			self._runs = 0

	def _apply_config(self):
		"""Refresh the settings used by the collector thread."""
		config = plugin_config()

		self._enabled = _collection_active()

		size = int(config.get("max_records", 2000))

		if self._lines.maxlen != size:
			with self._lock:
				self._lines = deque(self._lines, maxlen=max(size, 1))

		for key in ("ext", "int", "clock", "coll"):
			self._show[key] = bool(config.get("show_" + key, True))

		path = str(config.get("trace_file", "") or "")

		if path != self._file_path:
			self._close_file()
			self._file_path = path
			self._file_failed = False

		if self._file_path and self._file is None and not self._file_failed:
			self._open_file()

	def _process(self, item):
		kind, label, model_id, time_value, state_text, ports, next_text, overflow = item

		if kind == "run":
			with self._lock:
				self._stats.clear()
				self._counts = {"ext": 0, "int": 0, "coll": 0, "other": 0}
				self._total = 0
				self._clock_count = 0
				self._clock_min = None
				self._clock_max = None
				self._runs += 1
			return

		if kind == "clock":
			line = ""

			if time_value is not None and self._show.get("clock", True):
				line = format_clock(time_value)

			with self._lock:
				self._clock_count += 1

				if time_value is not None:
					if self._clock_min is None or time_value < self._clock_min:
						self._clock_min = time_value

					if self._clock_max is None or time_value > self._clock_max:
						self._clock_max = time_value

				if line:
					self._lines.append(line)

			if line:
				self._write_line(line)

			return

		if kind in ("ext", "int", "coll"):
			visible = self._show.get(kind, True)
		else:
			visible = True

		line = ""

		if visible:
			line = format_event(kind, label, model_id, state_text, ports, next_text, overflow)

		with self._lock:
			self._total += 1
			self._counts[kind if kind in self._counts else "other"] += 1

			entry = self._stats.get(label)

			if entry is None:
				entry = {
					"ext": 0,
					"int": 0,
					"coll": 0,
					"other": 0,
					"state": "",
					"time": None,
				}
				self._stats[label] = entry

			entry[kind if kind in ("ext", "int", "coll") else "other"] += 1

			if state_text:
				entry["state"] = state_text

			if time_value is not None:
				entry["time"] = time_value

				if self._clock_min is None or time_value < self._clock_min:
					self._clock_min = time_value

				if self._clock_max is None or time_value > self._clock_max:
					self._clock_max = time_value

			if line:
				self._lines.append(line)

		if line:
			self._write_line(line)

	## -- optional trace file ----------------------------------------------

	def _open_file(self):
		try:
			### the file receives the same blocks as the 'verbose' log file
			self._file = open(  # noqa: SIM115
				self._file_path, "a", encoding="utf-8"
			)
		except OSError as error:
			self._file = None
			self._file_failed = True
			sys.stderr.write(f"[trace_analyst] cannot open {self._file_path}: {error}\n")

	def _write_line(self, text):
		if self._file is None:
			return

		try:
			self._file.write(text)
		except Exception:
			self._file_failed = True
			self._close_file()

	def _flush_file(self):
		if self._file is None:
			return

		try:
			self._file.flush()
		except Exception:
			self._file_failed = True
			self._close_file()

	def _close_file(self):
		if self._file is None:
			return

		try:
			self._file.flush()
			self._file.close()
		except Exception:  # noqa: S110
			pass

		self._file = None

	## -- snapshots (GUI thread) -------------------------------------------

	def snapshot_lines(self):
		"""Return a copy of the collected trace lines."""
		with self._lock:
			return list(self._lines)

	def event_total(self):
		"""Return the number of captured events (current run)."""
		with self._lock:
			return self._total

	def summary_text(self):
		"""Return the statistics of the collected trace."""
		with self._lock:
			total = self._total
			counts = dict(self._counts)
			stats = {name: dict(entry) for name, entry in self._stats.items()}
			clock_min = self._clock_min
			clock_max = self._clock_max
			runs = self._runs
			kept = len(self._lines)
			capacity = self._lines.maxlen or 0
			clock_count = self._clock_count

		lines = [_("Simulation trace (verbose format)"), "-" * 42]
		lines.append(f"runs                 : {runs}")
		lines.append(f"clock events         : {clock_count}")
		lines.append(f"transitions          : {total}")
		lines.append(f"  EXTERNAL TRANSITION: {counts.get('ext', 0)}")
		lines.append(f"  INTERNAL TRANSITION: {counts.get('int', 0)}")
		lines.append(f"  collisions         : {counts.get('coll', 0)}")

		if counts.get("other", 0):
			lines.append(f"  other              : {counts['other']}")

		if clock_min is not None:
			lines.append(f"event clock range    : {clock_min:.6f} -> {clock_max:.6f}")

		current_clock = self._run_last_clock

		if current_clock is not None:
			lines.append(f"current clock        : {current_clock:.6f}")

		lines.append(f"trace blocks kept    : {kept} / {capacity}")
		lines.append(f"dropped events       : {self._dropped}")

		if self._errors:
			lines.append(f"capture errors       : {self._errors}")

		rows = sorted(
			stats.items(),
			key=lambda item: (
				-(item[1]["ext"] + item[1]["int"] + item[1]["coll"] + item[1]["other"])
			),
		)

		lines.append(f"models               : {len(rows)}")
		lines.append("")

		for label, entry in rows[:MAX_SUMMARY_MODELS]:
			name = label[:28]
			state = entry["state"] or "-"
			lines.append(f"  {name:<28} ext={entry['ext']:<5d} int={entry['int']:<5d} last={state}")

		if len(rows) > MAX_SUMMARY_MODELS:
			lines.append(f"  ... ({len(rows) - MAX_SUMMARY_MODELS} more model(s))")

		return "\n".join(lines) + "\n"

	def trace_excerpt(self, max_chars=12000):
		"""Return the most recent trace lines, limited to ``max_chars``."""
		lines = self.snapshot_lines()
		selected = []
		size = 0

		for line in reversed(lines):
			size += len(line)

			if size > max_chars and selected:
				break

			selected.append(line)

		selected.reverse()

		if len(selected) < len(lines):
			selected.insert(0, "... (older events omitted)\n")

		return "".join(selected)

	def all_text(self):
		"""Return the whole collected trace."""
		return "".join(self.snapshot_lines())


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Prompt building
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def build_trace_context(collector, config=None):
	"""Return the trace block sent to the AI with the question."""
	config = config or plugin_config()
	summary = collector.summary_text()
	excerpt = collector.trace_excerpt(int(config.get("max_excerpt_chars", 12000)))

	if not excerpt.strip():
		excerpt = _("(no event has been collected yet)")

	return "# Trace statistics\n" + summary + "\n# Trace excerpt (most recent events)\n" + excerpt


def trace_analysis_prompt(context, question):
	"""Return the user message sent to the AI."""
	return (
		"Here is the trace of a DEVS simulation run (DEVSimPy).\n\n"
		+ context
		+ "\n\nQuestion: "
		+ str(question or "").strip()
	)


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
		sys.stderr.write(f"[trace_analyst] cannot create the AI adapter: {error}\n")
		return None


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Chat window
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

WELCOME_TEXT = _(
	"Ask a question about the trace of the simulation.\n"
	"Examples:\n"
	"  - Which model made the most transitions?\n"
	"  - Is a model stuck in the same state?\n"
	"  - What is the average gap between two external events?\n"
	"  - Summarise the activity of the simulation in a few bullet points.\n"
)


class TraceAnalystDialog(wx.Frame):
	"""Chat window that analyses the collected simulation trace with the AI."""

	def __init__(self, parent=None):
		wx.Frame.__init__(
			self,
			parent,
			wx.NewIdRef(),
			WINDOW_TITLE,
			size=(1000, 700),
		)
		self.SetMinSize((820, 560))

		self.parent = parent
		self.adapter = None
		self._messages = []
		self._pending_question = ""
		self._generation_active = False
		self._stop_event = threading.Event()
		self._closed = False
		self._summary_cache = ""

		self._build_ui()
		self._set_icon()
		self._refresh_summary(force=True)

		self.timer = wx.Timer(self)
		self.Bind(wx.EVT_TIMER, self._on_timer, self.timer)
		self.timer.Start(1500)

		self.Bind(wx.EVT_CLOSE, self._on_close)

	def _set_icon(self):
		try:
			icon = wx.Icon()
			icon.CopyFromBitmap(load_and_resize_image("simulation.png"))
			self.SetIcon(icon)
		except Exception:  # noqa: S110
			pass

	## -- user interface ---------------------------------------------------

	def _build_ui(self):
		panel = wx.Panel(self)
		self._main_panel = panel
		root = wx.BoxSizer(wx.VERTICAL)

		header = wx.BoxSizer(wx.HORIZONTAL)
		self.provider_label = wx.StaticText(panel, label=_("AI provider: ") + provider_text())
		header.Add(self.provider_label, 1, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 6)

		settings_button = wx.Button(panel, label=_("Settings..."))
		settings_button.SetToolTip(_("Settings of the trace analyst"))
		settings_button.Bind(wx.EVT_BUTTON, self._on_settings)
		header.Add(settings_button, 0, wx.ALL, 4)

		refresh_button = wx.Button(panel, label=_("Refresh"))
		refresh_button.SetToolTip(_("Refresh the trace statistics"))
		refresh_button.Bind(wx.EVT_BUTTON, self._on_refresh)
		header.Add(refresh_button, 0, wx.ALL, 4)

		root.Add(header, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)

		splitter = wx.SplitterWindow(panel, style=wx.SP_LIVE_UPDATE | wx.SP_3DSASH)
		splitter.SetMinimumPaneSize(220)
		self.splitter = splitter

		splitter.SplitVertically(
			self._build_trace_panel(splitter),
			self._build_chat_panel(splitter),
			400,
		)
		root.Add(splitter, 1, wx.EXPAND | wx.ALL, 6)

		panel.SetSizer(root)

		outer = wx.BoxSizer(wx.VERTICAL)
		outer.Add(panel, 1, wx.EXPAND)
		self.SetSizer(outer)

	def _build_trace_panel(self, parent):
		panel = wx.Panel(parent)
		sizer = wx.BoxSizer(wx.VERTICAL)

		sizer.Add(
			wx.StaticText(panel, label=_("Collected trace")),
			0,
			wx.ALL,
			4,
		)

		self.summary_text = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY)
		self.summary_text.SetFont(
			wx.Font(
				9,
				wx.FONTFAMILY_TELETYPE,
				wx.FONTSTYLE_NORMAL,
				wx.FONTWEIGHT_NORMAL,
			)
		)
		sizer.Add(self.summary_text, 1, wx.EXPAND | wx.ALL, 4)

		buttons = wx.BoxSizer(wx.HORIZONTAL)
		save_button = wx.Button(panel, label=_("Save trace..."))
		save_button.SetToolTip(_("Save the collected trace to a text file"))
		save_button.Bind(wx.EVT_BUTTON, self._on_save_trace)
		clear_button = wx.Button(panel, label=_("Clear trace"))
		clear_button.SetToolTip(_("Forget the collected trace"))
		clear_button.Bind(wx.EVT_BUTTON, self._on_clear_trace)

		buttons.Add(save_button, 1, wx.RIGHT, 4)
		buttons.Add(clear_button, 1)
		sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, 4)

		panel.SetSizer(sizer)
		return panel

	def _build_chat_panel(self, parent):
		panel = wx.Panel(parent)
		sizer = wx.BoxSizer(wx.VERTICAL)

		sizer.Add(
			wx.StaticText(
				panel,
				label=_("Question about the trace (Ctrl+Enter sends the message):"),
			),
			0,
			wx.ALL,
			4,
		)

		self.chat_text = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY)
		sizer.Add(self.chat_text, 1, wx.EXPAND | wx.ALL, 4)

		self.input_text = wx.TextCtrl(panel, style=wx.TE_MULTILINE)
		self.input_text.SetMinSize((-1, 80))
		self.input_text.Bind(wx.EVT_KEY_DOWN, self._on_input_key)
		sizer.Add(self.input_text, 0, wx.EXPAND | wx.ALL, 4)

		row = wx.BoxSizer(wx.HORIZONTAL)
		self.send_button = wx.Button(panel, label=_("Send"))
		self.send_button.Bind(wx.EVT_BUTTON, self._on_send)
		self.stop_button = wx.Button(panel, label=_("Stop"))
		self.stop_button.Enable(False)
		self.stop_button.Bind(wx.EVT_BUTTON, self._on_stop)
		self.clear_chat_button = wx.Button(panel, label=_("Clear conversation"))
		self.clear_chat_button.Bind(wx.EVT_BUTTON, self._on_clear_chat)

		row.Add(self.send_button, 1, wx.RIGHT, 4)
		row.Add(self.stop_button, 0, wx.RIGHT, 4)
		row.Add(self.clear_chat_button, 0)
		sizer.Add(row, 0, wx.EXPAND | wx.ALL, 4)

		self.status_text = wx.StaticText(panel, label="")
		sizer.Add(self.status_text, 0, wx.ALL, 4)

		panel.SetSizer(sizer)
		self._append_chat(WELCOME_TEXT + "\n")
		return panel

	## -- trace statistics -------------------------------------------------

	def _refresh_summary(self, force=False):
		text = _COLLECTOR.summary_text()

		if not force and text == self._summary_cache:
			return

		self._summary_cache = text
		self.summary_text.SetValue(text)

	def _on_refresh(self, event=None):
		self._refresh_summary(force=True)
		self._refresh_provider()

	def _on_timer(self, event=None):
		self._refresh_summary()

		if self._generation_active:
			self.status_text.SetLabel(_("Generating..."))

	def _refresh_provider(self):
		try:
			self.provider_label.SetLabel(_("AI provider: ") + provider_text())
		except RuntimeError:
			pass

	## -- trace actions ----------------------------------------------------

	def _on_clear_trace(self, event=None):
		if (
			wx.MessageBox(
				_("Clear the collected trace?"),
				WINDOW_TITLE,
				wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
				self,
			)
			!= wx.YES
		):
			return

		_COLLECTOR.clear()
		self._summary_cache = ""
		wx.CallLater(300, self._refresh_summary, True)

	def _on_save_trace(self, event=None):
		with wx.FileDialog(
			self,
			_("Save simulation trace"),
			wildcard=_("Text files (*.txt)|*.txt|All files (*.*)|*.*"),
			style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
		) as dialog:
			if dialog.ShowModal() == wx.ID_CANCEL:
				return

			path = dialog.GetPath()

		try:
			with open(path, "w", encoding="utf-8") as stream:
				stream.write(_COLLECTOR.summary_text())
				stream.write("\n")
				stream.write(_COLLECTOR.all_text())
		except OSError as error:
			wx.MessageBox(
				_("Cannot save the trace:") + "\n" + str(error),
				WINDOW_TITLE,
				wx.OK | wx.ICON_ERROR,
				self,
			)

	## -- chat -------------------------------------------------------------

	def _append_chat(self, text):
		if self._closed:
			return

		self.chat_text.AppendText(text)
		self.chat_text.ShowPosition(self.chat_text.GetLastPosition())

	def _append_token(self, token):
		if self._closed:
			return

		self.chat_text.AppendText(token)
		self.chat_text.ShowPosition(self.chat_text.GetLastPosition())

	def _set_generation_state(self, active):
		if self._closed:
			return

		self._generation_active = active
		self.send_button.Enable(not active)
		self.stop_button.Enable(active)
		self.clear_chat_button.Enable(not active)
		self.input_text.Enable(not active)
		self.status_text.SetLabel(_("Generating...") if active else "")

	def _on_input_key(self, event):
		if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and (event.ControlDown()):
			self._on_send(None)
			return

		event.Skip()

	def _on_send(self, event=None):
		if self._generation_active:
			return

		question = self.input_text.GetValue().strip()

		if not question:
			return

		self.adapter = get_selected_adapter(self)

		if self.adapter is None:
			self._append_chat(
				"\n"
				+ _("No AI provider is configured. Select one in the Preferences (AI panel) first.")
				+ "\n"
			)
			self._refresh_provider()
			return

		self.input_text.SetValue("")
		self._append_chat("\n" + _("You: ") + question + "\n\n" + _("AI: "))
		self._pending_question = question
		self._stop_event.clear()
		self._set_generation_state(True)

		threading.Thread(
			target=self._generate_in_background,
			args=(question,),
			name="DEVSimPyTraceAnalystAI",
			daemon=True,
		).start()

	def _generate_in_background(self, question):
		config = plugin_config()
		context = build_trace_context(_COLLECTOR, config)
		prompt = trace_analysis_prompt(context, question)
		history = [
			{"role": "system", "content": SYSTEM_PROMPT},
			*self._messages,
			{"role": "user", "content": prompt},
		]

		try:
			if self.adapter is None:
				raise RuntimeError(_("No AI provider is selected."))

			ensure_ready = getattr(self.adapter, "ensure_ready", None)

			if callable(ensure_ready):
				ensure_ready()

			answer = self.adapter.generate_output(
				"",
				messages_history=history,
				on_token=lambda token: wx.CallAfter(self._append_token, token),
				stop_event=self._stop_event,
			)
		except Exception as error:
			wx.CallAfter(self._finish, None, error, False)
		else:
			wx.CallAfter(self._finish, answer, None, self._stop_event.is_set())

	def _finish(self, answer, error, stopped):
		if self._closed:
			return

		self._set_generation_state(False)

		if error is not None:
			self._append_chat("\n" + _("[request failed] ") + str(error) + "\n")
			return

		if stopped:
			self._append_chat("\n" + _("[stopped]") + "\n")
			return

		answer = str(answer or "").strip()

		if not answer:
			self._append_chat("\n" + _("[empty answer]") + "\n")
			return

		self._append_chat(answer + "\n")
		self._messages.append({"role": "user", "content": self._pending_question})
		self._messages.append({"role": "assistant", "content": answer})
		self._trim_history()

	def _trim_history(self):
		"""Keep only the last messages, bounded by characters."""
		limit = int(plugin_config().get("history_messages", 4))

		while len(self._messages) > max(limit, 0):
			self._messages.pop(0)

		while (
			self._messages
			and sum(len(message.get("content", "")) for message in self._messages)
			> MAX_HISTORY_CHARS
		):
			self._messages.pop(0)

		### a conversation starts with a user message
		while self._messages and self._messages[0].get("role") != "user":
			self._messages.pop(0)

	def _on_stop(self, event=None):
		if not self._generation_active or self._stop_event.is_set():
			return

		self._stop_event.set()
		self.stop_button.Enable(False)
		self.status_text.SetLabel(_("Stopping..."))

	def _on_clear_chat(self, event=None):
		self._messages = []
		self.chat_text.SetValue(WELCOME_TEXT + "\n\n")
		self.status_text.SetLabel("")

	def _on_settings(self, event=None):
		Config(self)
		self._refresh_provider()
		self._refresh_summary(force=True)

	def _on_close(self, event):
		global _DIALOG

		self._closed = True
		self._stop_event.set()

		try:
			self.timer.Stop()
		except Exception:  # noqa: S110
			pass

		if _DIALOG is self:
			_DIALOG = None

		event.Skip()


_DIALOG = None


def open_trace_analyst_dialog(parent=None):
	"""Open (or raise) the chat window of the plug-in."""
	global _DIALOG

	if _DIALOG is not None:
		try:
			if _DIALOG.IsShown():
				_DIALOG.Raise()
				_DIALOG.SetFocus()
				return _DIALOG
		except RuntimeError:
			_DIALOG = None

	_DIALOG = TraceAnalystDialog(parent)
	_DIALOG.Show()

	return _DIALOG


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Settings dialog
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


class TraceAnalystSettingsDialog(wx.Dialog):
	"""Settings of the plug-in, opened by 'Config' and by the chat window."""

	def __init__(self, parent, config):
		wx.Dialog.__init__(
			self,
			parent,
			wx.NewIdRef(),
			_("Trace Analyst Settings"),
			size=(580, 470),
		)

		panel = wx.Panel(self)
		root = wx.BoxSizer(wx.VERTICAL)

		grid = wx.FlexGridSizer(0, 2, 8, 8)
		grid.AddGrowableCol(1, 1)

		self.collect_check = wx.CheckBox(
			panel,
			label=_("Collect the simulation trace in the background"),
		)
		self.collect_check.SetValue(bool(config.get("collect", True)))
		grid.Add(wx.StaticText(panel, label=_("Collection:")), 0, wx.ALIGN_CENTER_VERTICAL)
		grid.Add(self.collect_check, 0, wx.EXPAND)

		### the four display switches of the 'verbose' trace
		self.show_ext_check = wx.CheckBox(panel, label=_("External transitions"))
		self.show_int_check = wx.CheckBox(panel, label=_("Internal transitions"))
		self.show_clock_check = wx.CheckBox(panel, label=_("Clock"))
		self.show_coll_check = wx.CheckBox(panel, label=_("Collisions"))
		self.show_ext_check.SetValue(bool(config.get("show_ext", True)))
		self.show_int_check.SetValue(bool(config.get("show_int", True)))
		self.show_clock_check.SetValue(bool(config.get("show_clock", True)))
		self.show_coll_check.SetValue(bool(config.get("show_coll", True)))
		display_sizer = wx.BoxSizer(wx.VERTICAL)
		display_sizer.Add(self.show_ext_check, 0, wx.EXPAND)
		display_sizer.Add(self.show_int_check, 0, wx.EXPAND)
		display_sizer.Add(self.show_clock_check, 0, wx.EXPAND)
		display_sizer.Add(self.show_coll_check, 0, wx.EXPAND)
		grid.Add(wx.StaticText(panel, label=_("Trace content:")), 0, wx.ALIGN_TOP)
		grid.Add(display_sizer, 1, wx.EXPAND)

		grid.Add(
			wx.StaticText(panel, label=_("Trace blocks kept in memory:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.lines_spin = wx.SpinCtrl(
			panel,
			min=CONFIG_LIMITS["max_records"][0],
			max=CONFIG_LIMITS["max_records"][1],
			initial=int(config.get("max_records", 2000)),
		)
		grid.Add(self.lines_spin, 0)

		grid.Add(
			wx.StaticText(panel, label=_("Characters of trace sent to the AI:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.chars_spin = wx.SpinCtrl(
			panel,
			min=CONFIG_LIMITS["max_excerpt_chars"][0],
			max=CONFIG_LIMITS["max_excerpt_chars"][1],
			initial=int(config.get("max_excerpt_chars", 12000)),
		)
		grid.Add(self.chars_spin, 0)

		grid.Add(
			wx.StaticText(panel, label=_("Previous messages kept:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.history_spin = wx.SpinCtrl(
			panel,
			min=CONFIG_LIMITS["history_messages"][0],
			max=CONFIG_LIMITS["history_messages"][1],
			initial=int(config.get("history_messages", 4)),
		)
		grid.Add(self.history_spin, 0)

		grid.Add(
			wx.StaticText(panel, label=_("Also write the trace to:")),
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)
		self.file_picker = wx.FilePickerCtrl(
			panel,
			message=_("Trace file (leave empty to keep it in memory only)"),
			wildcard=_("Text files (*.txt)|*.txt|All files (*.*)|*.*"),
			style=wx.FLP_USE_TEXTCTRL | wx.FLP_SAVE | wx.FLP_OVERWRITE_PROMPT,
		)

		if config.get("trace_file"):
			self.file_picker.SetPath(str(config["trace_file"]))

		grid.Add(self.file_picker, 1, wx.EXPAND)

		root.Add(grid, 1, wx.EXPAND | wx.ALL, 12)
		root.Add(
			wx.StaticText(
				panel,
				label=_("Settings are stored in trace_analyst.cfg next to the plug-in."),
			),
			0,
			wx.ALL,
			12,
		)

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

	def values(self):
		"""Return the settings edited in the dialog."""
		return {
			"collect": bool(self.collect_check.GetValue()),
			"show_ext": bool(self.show_ext_check.GetValue()),
			"show_int": bool(self.show_int_check.GetValue()),
			"show_clock": bool(self.show_clock_check.GetValue()),
			"show_coll": bool(self.show_coll_check.GetValue()),
			"max_records": int(self.lines_spin.GetValue()),
			"max_pending_events": int(plugin_config().get("max_pending_events", 20000)),
			"max_excerpt_chars": int(self.chars_spin.GetValue()),
			"history_messages": int(self.history_spin.GetValue()),
			"trace_file": str(self.file_picker.GetPath() or "").strip(),
		}


def Config(parent=None):
	"""Open the settings of the plug-in (Preferences Manager entry point)."""
	dialog = TraceAnalystSettingsDialog(parent, plugin_config())

	try:
		if dialog.ShowModal() == wx.ID_OK:
			return save_plugin_config(dialog.values())
	finally:
		dialog.Destroy()

	return False


def UnConfig():
	"""Release the collected trace when the plug-in is disabled."""
	_COLLECTOR.clear()


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Run-time hooks (no DEVSimPy file is modified)
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


### The plug-in manager only fills ``disabled_plugin`` for the modules that
### own a registered handler, so this private event (never triggered) makes
### 'trace_analyst' enableable/disableable from the Preferences like the
### other plug-ins.
@PluginManager.register("TRACE_ANALYST_ENABLED")
def _plugin_marker(*args, **kwargs):
	"""Sentinel handler: keeps the plug-in visible to the plug-in manager."""


def observe_sim_verbose(args, kwargs):
	"""Feed the collector from a SIM_VERBOSE trigger (simulation thread)."""
	collector = _COLLECTOR

	if not collector.enabled:
		return

	try:
		model = kwargs.get("model")

		if model is None:
			clock = kwargs.get("clock")

			if clock is not None:
				collector.note_clock(clock)

			return

		collector.submit(*capture_transition(model, kwargs.get("msg"), kwargs.get("dstar")))
	except Exception:
		collector.note_error()


def install_trigger_hook():
	"""Observe SIM_VERBOSE in PluginManager.trigger_event.

	``PluginManager.disable_plugin`` disables an *event* for every plug-in,
	so a handler registered on SIM_VERBOSE stops being called as soon as the
	'verbose' plug-in is disabled (which happens when the Plug-ins tab of
	the Preferences is opened). Observing the trigger keeps the capture
	independent of the other plug-ins; ``trigger_event`` is only wrapped
	once and everything else is delegated to the original function.
	"""
	current = PluginManager.trigger_event

	if getattr(current, TRIGGER_HOOK_ATTR, False):
		return True

	@wraps(current)
	def trigger_event(event, *args, **kwargs):
		if event == "SIM_VERBOSE" and getattr(builtins, "GUI_FLAG", True):
			observe_sim_verbose(args, kwargs)

		return current(event, *args, **kwargs)

	setattr(trigger_event, TRIGGER_HOOK_ATTR, True)
	PluginManager.trigger_event = staticmethod(trigger_event)

	return True


def _simulation_control_box(sizer):
	"""Return the 'Simulation Controls' box of the simulation manager."""
	for item in sizer.GetChildren():
		box = item.GetSizer()

		if not isinstance(box, wx.StaticBoxSizer):
			continue

		for sub_item in box.GetChildren():
			if isinstance(sub_item.GetSizer(), wx.GridSizer):
				return box

	return None


def add_trace_button(dialog):
	"""Add the 'AI Trace Analysis' button to a simulation manager."""
	panel = getattr(dialog, "panel", None)

	if panel is None:
		return None

	if getattr(dialog, "_trace_analyst_button", None) is not None:
		return dialog._trace_analyst_button

	sizer = panel.GetSizer()

	if sizer is None:
		return None

	button = wx.Button(panel, wx.NewIdRef(), BUTTON_LABEL)
	button.SetToolTip(_("Ask the AI about the trace of the simulation"))
	button.Bind(
		wx.EVT_BUTTON,
		lambda event: open_trace_analyst_dialog(dialog),
	)
	dialog._trace_analyst_button = button

	control_box = _simulation_control_box(sizer)

	if control_box is not None:
		### same row as Run/Stop/Suspend/Log: the height is unchanged
		control_box.Add(button, 0, wx.EXPAND | wx.ALL, 5)
	else:
		sizer.Add(button, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

	try:
		panel.Layout()
	except RuntimeError:
		pass

	return button


def install_simulation_button_hook():
	"""Add the button to the simulation manager at run time.

	``SimulationGUI.Base`` belongs to the project and is not modified: its
	constructor is wrapped once and the button is only added while the
	plug-in is enabled.
	"""
	if not getattr(builtins, "GUI_FLAG", True):
		return False

	try:
		import SimulationGUI as module
	except Exception as error:
		sys.stderr.write(f"[trace_analyst] simulation manager not importable: {error}\n")
		return False

	base = getattr(module, "Base", None)

	if base is None or not hasattr(base, "__init__"):
		return False

	current = base.__init__

	if getattr(current, BUTTON_HOOK_ATTR, False):
		return True

	@wraps(current)
	def __init__(self, *args, **kwargs):
		current(self, *args, **kwargs)

		if not _plugin_enabled():
			return

		try:
			add_trace_button(self)
		except Exception as error:
			sys.stderr.write(f"[trace_analyst] cannot add the button: {error}\n")

	setattr(__init__, BUTTON_HOOK_ATTR, True)
	base.__init__ = __init__

	return True


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Plug-in start-up
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

### one collector per DEVSimPy instance, started before any simulation
_COLLECTOR = TraceCollector()
_COLLECTOR.start()

install_trigger_hook()

if not install_simulation_button_hook():
	sys.stderr.write("[trace_analyst] the simulation button hook is not installed\n")


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Self-test (no graphical display needed)
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def _wait_until(predicate, timeout=3.0):
	"""Wait until ``predicate`` returns True (self-test helper)."""
	deadline = time.time() + timeout

	while time.time() < deadline:
		if predicate():
			return True

		time.sleep(0.02)

	return predicate()


def _self_test():
	"""Exercise the capture, the statistics and the settings (no GUI)."""
	import tempfile

	checks = 0

	### settings ---------------------------------------------------------
	with tempfile.TemporaryDirectory() as folder:
		path = os.path.join(folder, "trace_analyst.cfg")

		config = load_plugin_config(path)
		assert config == DEFAULT_PLUGIN_CONFIG, config
		checks += 1

		config["max_records"] = 1234
		config["collect"] = False
		config["show_clock"] = False
		config["history_messages"] = 99
		assert save_plugin_config(config, path)
		reloaded = load_plugin_config(path)
		assert reloaded["max_records"] == 1234, reloaded
		assert reloaded["collect"] is False, reloaded
		assert reloaded["show_clock"] is False, reloaded
		assert reloaded["history_messages"] == CONFIG_LIMITS["history_messages"][1]
		checks += 4

	### values -----------------------------------------------------------
	assert bounded_state("active") == "active"
	assert bounded_state({"a": 1}) == "{'a': 1}"
	assert bounded_state(list(range(MAX_STATE_ITEMS + 2))) == "<list with 10 items>"
	assert bounded_state(object()) == "<object>"
	assert bounded_state("x" * 1000).endswith("...")
	assert bounded_value(1.5) == "1.5"
	checks += 6

	### the blocks are the text of the 'verbose' plug-in ------------------
	line = format_event("ext", "Generator", "g1", "active", (("IN1", "3"),), "5.000000")
	assert line == (
		"\n\tEXTERNAL TRANSITION: Generator (g1)\n"
		"\t  New State: active\n"
		"\t  Input Port Configuration:\n"
		"\t    IN1: 3\n"
		"\t  Next scheduled internal transition at 5.000000\n"
	), repr(line)
	checks += 1

	line = format_event("int", "Generator", "g1", "{'sigma': 1}", (("OUT1", "None"),), "INFINITY")
	assert line == (
		"\n\tINTERNAL TRANSITION: Generator (g1)\n"
		"\t  New State: {'sigma': 1}\n"
		"\t  Output Port Configuration:\n"
		"\t    OUT1: None\n"
		"\t  Next scheduled internal transition at INFINITY\n"
	), repr(line)
	checks += 1

	assert format_clock(2.0) == "\n* * * * * * * * * * CLOCK : 2.000000 \n"
	assert format_event("novb", "model", "m1", "", (), None) == (
		"No verbose for model dynamic model (m1)!\n"
	)
	assert format_event("coll", "Coupled", "c1", "", ("A", "B"), "Model") == (
		"\n\tCollision occurred in Coupled, involving:\n"
		"    \t   A\n"
		"    \t   B\n"
		"\t  select chooses Model\n"
	)
	checks += 3

	### capture ----------------------------------------------------------
	collector = TraceCollector(max_records=200, max_pending=1000)
	collector.start()

	try:
		collector.note_clock(0.0)
		collector.submit("ext", "Generator", "g1", 0.0, "active", (("IN1", "1"),), "5.000000")
		collector.note_clock(5.0)
		collector.submit("int", "Generator", "g1", 5.0, "passive", (("OUT1", "2"),), "INFINITY")
		collector.submit("ext", "Transducer", "t1", 5.0, "busy", (), "6.000000")

		assert _wait_until(lambda: collector.event_total() == 3), collector.event_total()
		checks += 1

		summary = collector.summary_text()
		assert "Generator" in summary, summary
		assert "Transducer" in summary, summary
		assert "EXTERNAL TRANSITION: 2" in summary, summary
		assert "INTERNAL TRANSITION: 1" in summary, summary
		assert "clock events         : 2" in summary, summary
		checks += 5

		excerpt = collector.trace_excerpt(100000)
		assert "\n\tEXTERNAL TRANSITION: Generator (g1)\n" in excerpt, excerpt
		assert "\t  New State: passive\n" in excerpt, excerpt
		assert "* * * * * * * * * * CLOCK : 5.000000 \n" in excerpt, excerpt
		checks += 3

		context = build_trace_context(collector, {"max_excerpt_chars": 100000})
		assert "# Trace statistics" in context, context
		assert "Generator" in context, context
		checks += 2

		prompt = trace_analysis_prompt(context, "Which model is the most active?")
		assert prompt.rstrip().endswith("Which model is the most active?"), prompt
		assert SYSTEM_PROMPT.splitlines()[0] in SYSTEM_PROMPT
		checks += 2

		### a backward jump starts a new run
		previous_runs = collector._runs
		collector.note_clock(0.0)
		assert _wait_until(lambda: collector._runs == previous_runs + 1), collector._runs
		assert collector.event_total() == 0, collector.event_total()
		checks += 2

		### clear
		collector.submit("ext", "Other", "o1", 1.0, "None")
		assert _wait_until(lambda: collector.event_total() == 1)
		collector.clear()
		assert _wait_until(lambda: collector.event_total() == 0), collector.event_total()
		checks += 1

		### an excerpt never exceeds the budget by much
		for index in range(50):
			collector.submit("int", f"Model{index % 3}", "id", float(index), "'s'")

		assert _wait_until(lambda: collector.event_total() == 50)
		small = collector.trace_excerpt(200)
		assert len(small) <= 400, len(small)
		checks += 2
	finally:
		collector.stop()

	### hooks ------------------------------------------------------------
	assert install_trigger_hook()
	assert getattr(PluginManager.trigger_event, TRIGGER_HOOK_ATTR, False)
	checks += 2

	if getattr(builtins, "GUI_FLAG", True):
		assert install_simulation_button_hook()
		checks += 1

	sys.stdout.write(f"[trace_analyst] {checks} checks passed\n")
	return 0


if __name__ == "__main__":
	sys.exit(_self_test())
