# -*- coding: utf-8 -*- # noqa: UP009

"""
AtomicModelValidator.py --- Deep validation of atomic DEVSimPy models.

This module checks an atomic model beyond its constructor: it builds an
Experimental Frame (Generator, Acceptor, Transducer) around the model,
writes the temporary coupled model, simulates it in an isolated process and
returns the simulation log. Several models can be checked concurrently, each
one in its own worker process.

The module is importable in headless mode: wxPython is only imported by the
worker when the normal DEVSimPy modules require it, and ``GUI_FLAG`` is turned
off before those imports.
"""

import builtins
import contextlib
import hashlib
import io
import json
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile

from concurrent.futures import ThreadPoolExecutor, as_completed


### Name of the metadata file stored in an atomic ``.amd`` archive
EF_METADATA_FILE = "experimental_frame.json"
EF_METADATA_VERSION = 1

### Default duration and timeout (in seconds) of a deep check
DEFAULT_DURATION = 10.0
DEFAULT_TIMEOUT = 120.0
DEFAULT_MAX_WORKERS = 4
MAX_LOG_LENGTH = 60000

### Components of the Experimental Frame
EF_COMPONENT_NAMES = ("Generator", "Acceptor", "Transducer")

EF_BEHAVIORS = {
	"Generator": (
		"Produces the events and the stimuli that are applied to the system "
		"under study."
	),
	"Acceptor": (
		"Receives and collects the outputs that the system under study produces."
	),
	"Transducer": (
		"Analyzes the stimuli and the collected outputs, and produces the "
		"measurements of the experimental frame."
	),
}

EF_PORT_COUNTS = {
	"Generator": (0, 1),
	"Acceptor": (1, 1),
	"Transducer": (2, 1),
}


def _project_directory():
	"""Return the directory containing the DEVSimPy modules."""
	return os.path.dirname(os.path.abspath(__file__))


def _ensure_project_path():
	"""Make DEVSimPy modules importable in a worker process."""
	directory = _project_directory()

	if directory and directory not in sys.path:
		sys.path.insert(0, directory)


def _configure_headless(kernel=None, strategy=None):
	"""Configure builtins for a headless validation worker.

	The function must be called before importing ``config``, ``Utilities`` or
	any module that checks ``GUI_FLAG``.
	"""
	builtins.GUI_FLAG = False
	_ensure_project_path()

	import config

	settings = dict(getattr(config, "ALL_SETTINGS", {}) or {})

	for key, value in settings.items():
		setattr(builtins, key, value)

	builtins.GUI_FLAG = False
	builtins.NTL = False
	builtins.DYNAMIC_STRUCTURE = False
	builtins.REAL_TIME = False

	selected_kernel = str(
		kernel or getattr(builtins, "DEFAULT_DEVS_DIRNAME", "PyDEVS") or "PyDEVS"
	)

	if selected_kernel not in ("PyDEVS", "PyPDEVS_221", "PyPDEVS", "BrokerDEVS"):
		selected_kernel = "PyDEVS"

	builtins.DEFAULT_DEVS_DIRNAME = selected_kernel

	if strategy:
		builtins.DEFAULT_SIM_STRATEGY = strategy
	elif selected_kernel.startswith("PyPDEVS"):
		builtins.DEFAULT_SIM_STRATEGY = "parallel"
	elif selected_kernel == "BrokerDEVS":
		builtins.DEFAULT_SIM_STRATEGY = "ms4Me"
	else:
		builtins.DEFAULT_SIM_STRATEGY = "bag-based"


##
## Model and archive helpers
##


def _python_entry_name(python_path):
	"""Return the name of the Python file inside an archive path."""
	return os.path.basename(str(python_path or "").replace("\\", "/"))


def model_archive_path(model_info):
	"""Return the ``.amd`` archive holding the model, or an empty string."""
	archive = str((model_info or {}).get("archive") or "")

	if archive and archive.lower().endswith(".amd") and zipfile.is_zipfile(archive):
		return archive

	python_path = str((model_info or {}).get("python_path") or "")
	parent = os.path.dirname(python_path)

	if parent and parent.lower().endswith(".amd") and zipfile.is_zipfile(parent):
		return parent

	return ""


def _archive_python_entry(archive_path, python_path=None):
	"""Return the Python entry stored inside ``archive_path``."""
	preferred = _python_entry_name(python_path)

	with zipfile.ZipFile(archive_path, "r") as archive:
		names = archive.namelist()

		if preferred and preferred in names:
			return preferred

		candidates = [
			name
			for name in names
			if name.endswith((".py", ".pyc"))
			and "/" not in name
			and name not in ("plugins.py", "steps.py", "environment.py", "strategies.py")
		]

		if not candidates:
			raise ValueError(f"No Python file found in archive '{archive_path}'.")

		return candidates[0]


def model_python_source(python_path):
	"""Return the raw source bytes of an atomic model."""
	path = str(python_path or "")

	if not path:
		raise ValueError("The atomic model has no Python path.")

	parent = os.path.dirname(path)

	if parent and zipfile.is_zipfile(parent):
		with zipfile.ZipFile(parent, "r") as archive:
			return archive.read(_python_entry_name(path))

	with open(path, "rb") as stream:
		return stream.read()


def model_source_digest(python_path):
	"""Return the SHA-256 digest of the model Python source."""
	return hashlib.sha256(model_python_source(python_path)).hexdigest()


def model_class_name(python_path, fallback="AtomicModel"):
	"""Return the name of the DEVSimPy class declared by the model source."""
	import ast

	try:
		source = model_python_source(python_path).decode("utf-8", errors="replace")
		tree = ast.parse(source)
	except Exception:
		return fallback

	for node in ast.walk(tree):
		if not isinstance(node, ast.ClassDef):
			continue

		for base in node.bases:
			if isinstance(base, ast.Name) and base.id == "DomainBehavior":
				return node.name
			if isinstance(base, ast.Attribute) and base.attr == "DomainBehavior":
				return node.name

	return fallback


def read_experimental_frame_metadata(archive_path, python_path=None):
	"""Return the cached Experimental Frame payload of an ``.amd`` archive.

	``None`` is returned when the archive has no metadata, when the metadata
	is malformed or when the atomic model code changed since it was stored.
	"""
	if not archive_path or not zipfile.is_zipfile(archive_path):
		return None

	try:
		with zipfile.ZipFile(archive_path, "r") as archive:
			names = archive.namelist()

			if EF_METADATA_FILE not in names:
				return None

			payload = json.loads(archive.read(EF_METADATA_FILE).decode("utf-8"))
			entry = _archive_python_entry(archive_path, python_path)
			source = archive.read(entry)
	except Exception:
		return None

	if not isinstance(payload, dict):
		return None

	if payload.get("version") != EF_METADATA_VERSION:
		return None

	digest = hashlib.sha256(source).hexdigest()

	if payload.get("source_sha256") != digest:
		return None

	components = payload.get("ef_components")

	if not isinstance(components, dict):
		return None

	for name in EF_COMPONENT_NAMES:
		code = components.get(name)

		if not isinstance(code, str) or not code.strip():
			return None

	payload = dict(payload)
	payload["_source_sha256"] = digest

	return payload


def write_experimental_frame_metadata(archive_path, payload):
	"""Store ``payload`` in ``archive_path`` without touching the other files.

	The archive is rewritten in a temporary file and replaced atomically.
	"""
	if not archive_path or not zipfile.is_zipfile(archive_path):
		return False

	directory = os.path.dirname(os.path.abspath(archive_path))
	descriptor, temporary_path = tempfile.mkstemp(
		prefix=".ef_metadata_", suffix=".amd", dir=directory
	)
	os.close(descriptor)

	try:
		with (
			zipfile.ZipFile(archive_path, "r") as source,
			zipfile.ZipFile(temporary_path, "w", zipfile.ZIP_DEFLATED) as destination,
		):
			for info in source.infolist():
				if info.is_dir() or info.filename == EF_METADATA_FILE:
					continue

				destination.writestr(info, source.read(info.filename))

			destination.writestr(
				EF_METADATA_FILE,
				json.dumps(payload, indent=2).encode("utf-8"),
			)

		os.replace(temporary_path, archive_path)

		try:
			import ZipManager

			ZipManager.Zip.ClearCache(archive_path)
		except Exception:  # noqa: S110
			pass

		return True
	except Exception:
		if os.path.exists(temporary_path):
			try:
				os.remove(temporary_path)
			except OSError:
				pass
		return False
	finally:
		if os.path.exists(temporary_path):
			try:
				os.remove(temporary_path)
			except OSError:
				pass


def cached_experimental_frame(model_info):
	"""Return the cached EF metadata of ``model_info`` when still valid."""
	archive = model_archive_path(model_info)

	if not archive:
		return None

	return read_experimental_frame_metadata(
		archive,
		python_path=(model_info or {}).get("python_path"),
	)


##
## Experimental Frame components
##


def experimental_frame_component_code(name):
	"""Return a deterministic atomic model implementing an EF component."""
	name = str(name or "Generator")

	if name == "Generator":
		return '''# -*- coding: utf-8 -*-

"""Experimental Frame Generator generated for atomic model checking."""

from DomainInterface import DomainBehavior
from DomainInterface.Object import Message


class Generator(DomainBehavior):
	"""Emit a periodic stimulus for the system under study."""

	def __init__(self):
		DomainBehavior.__init__(self)
		self.initPhase("ACTIVE", 1.0)

	@transition("external")
	def extTransition(self, *args):
		return self.getState()

	@handler("output")
	def outputFnc(self):
		if len(self.OPorts) > 0:
			self.poke(self.OPorts[0], Message(1.0, self.timeNext))
		return {}

	@transition("internal")
	def intTransition(self):
		self.initPhase("ACTIVE", 1.0)
		return self.getState()

	@handler("time_advance")
	def timeAdvance(self):
		return self.getSigma()

	def finish(self, msg):
		pass
'''

	if name == "Acceptor":
		return '''# -*- coding: utf-8 -*-

"""Experimental Frame Acceptor generated for atomic model checking."""

from DomainInterface import DomainBehavior
from DomainInterface.Object import Message


class Acceptor(DomainBehavior):
	"""Collect the outputs produced by the system under study."""

	def __init__(self):
		DomainBehavior.__init__(self)
		self.received = []
		self.last = None
		self.initPhase("IDLE", INFINITY)

	@transition("external")
	def extTransition(self, *args):
		for port in self.IPorts:
			msg = self.peek(port, *args)
			if msg:
				self.last = self.getMsgValue(msg)
				self.received.append(self.last)
		self.initPhase("OUTPUT", 0.0)
		return self.getState()

	@handler("output")
	def outputFnc(self):
		if len(self.OPorts) > 0:
			self.poke(self.OPorts[0], Message(self.last, self.timeNext))
		return {}

	@transition("internal")
	def intTransition(self):
		self.initPhase("IDLE", INFINITY)
		return self.getState()

	@handler("time_advance")
	def timeAdvance(self):
		return self.getSigma()

	def finish(self, msg):
		pass
'''

	if name == "Transducer":
		return '''# -*- coding: utf-8 -*-

"""Experimental Frame Transducer generated for atomic model checking."""

from DomainInterface import DomainBehavior
from DomainInterface.Object import Message


class Transducer(DomainBehavior):
	"""Measure the stimuli and the outputs collected by the frame."""

	def __init__(self):
		DomainBehavior.__init__(self)
		self.measurements = []
		self.last = None
		self.initPhase("IDLE", INFINITY)

	@transition("external")
	def extTransition(self, *args):
		for port in self.IPorts:
			msg = self.peek(port, *args)
			if msg:
				self.last = (self.getMsgValue(msg), self.getMsgTime(msg))
				self.measurements.append(self.last)
		self.initPhase("OUTPUT", 0.0)
		return self.getState()

	@handler("output")
	def outputFnc(self):
		if len(self.OPorts) > 0:
			self.poke(
				self.OPorts[0],
				Message({"count": len(self.measurements)}, self.timeNext),
			)
		return {}

	@transition("internal")
	def intTransition(self):
		self.initPhase("IDLE", INFINITY)
		return self.getState()

	@handler("time_advance")
	def timeAdvance(self):
		return self.getSigma()

	def finish(self, msg):
		pass
'''

	raise ValueError(f"Unknown Experimental Frame component: {name}")


def deterministic_experimental_frame_components():
	"""Return the deterministic code of the three EF components."""
	return {
		name: experimental_frame_component_code(name) for name in EF_COMPONENT_NAMES
	}


def experimental_frame_components_valid(components):
	"""Return True when every EF component is valid Python."""
	if not isinstance(components, dict):
		return False

	for name in EF_COMPONENT_NAMES:
		code = components.get(name)

		if not isinstance(code, str) or not code.strip():
			return False

		try:
			compile(code, f"{name}.py", "exec")
		except SyntaxError:
			return False

	return True


def create_ai_adapter():
	"""Return the selected AI adapter when it can be used without a dialog."""
	selected = str(getattr(builtins, "SELECTED_IA", "") or "").strip()

	if not selected:
		return None

	params = getattr(builtins, "PARAMS_IA", None)

	if not isinstance(params, dict):
		return None

	### Do not let AdapterFactory display a modal dialog when a setting is
	### missing: the deep check must be usable without blocking the GUI.
	if selected == "ChatGPT" and not params.get("CHATGPT_API_KEY"):
		return None
	if selected == "Ollama" and not params.get("OLLAMA_PORT"):
		return None
	if selected == "LM Studio" and not params.get("LMSTUDIO_MODEL"):
		return None

	try:
		from AIAdapter import AdapterFactory

		return AdapterFactory.get_adapter_instance(parent=None, params=params)
	except Exception:
		return None


def generate_experimental_frame_components(
	adapter=None,
	coupled_name="AtomicModelExperimentalFrame",
):
	"""Generate the EF component code with ``adapter`` when possible.

	Returns:
		tuple: ``(components, used_ai)``. When the AI fails at any step, the
		deterministic Experimental Frame is returned instead.
	"""
	if adapter is None:
		return deterministic_experimental_frame_components(), False

	try:
		from CoupledStructure import generate_submodel_code

		components = {}

		for name in EF_COMPONENT_NAMES:
			inputs, outputs = EF_PORT_COUNTS[name]
			submodel = {
				"label": name,
				"generate": "behavior",
				"behavior": EF_BEHAVIORS[name],
				"inputs": inputs,
				"outputs": outputs,
			}
			components[name] = generate_submodel_code(
				submodel,
				coupled_name,
				adapter,
			)

		if not experimental_frame_components_valid(components):
			raise ValueError("The AI returned invalid Experimental Frame code.")

		return components, True
	except Exception:
		return deterministic_experimental_frame_components(), False


##
## Structure construction
##


def _unique_system_label(label):
	"""Return a system label that does not collide with EF component names."""
	label = str(label or "SystemUnderStudy").strip() or "SystemUnderStudy"
	reserved = {name.lower() for name in EF_COMPONENT_NAMES}

	if label.lower() not in reserved:
		return label

	candidate = f"{label}System"
	index = 2

	while candidate.lower() in reserved:
		candidate = f"{label}System{index}"
		index += 1

	return candidate


def build_experimental_frame_structure(model_info, ef_components=None):
	"""Return the normalized structure of an atomic model inside an EF.

	Args:
		model_info (dict): Atomic model metadata: ``label``, ``python_path``,
			optional ``archive``, ``inputs``, ``outputs``, ``args``.
		ef_components (dict): Optional mapping of EF component code.

	Returns:
		dict: Normalized coupled structure with the system under study and the
		Generator, Acceptor and Transducer wired together.
	"""
	from CoupledStructure import normalize_coupled_structure
	from plugins import ses_generator

	if not isinstance(model_info, dict):
		raise TypeError("The atomic model description must be a dict.")

	python_path = str(model_info.get("python_path") or "").strip()

	if not python_path:
		raise ValueError("The atomic model has no Python path.")

	label = str(model_info.get("label") or "").strip() or model_class_name(
		python_path
	)
	system_label = _unique_system_label(label)
	class_name = str(model_info.get("class_name") or "").strip() or model_class_name(
		python_path, fallback=label
	)
	archive = model_archive_path(model_info)
	inputs = max(0, int(model_info.get("inputs", 0) or 0))
	outputs = max(0, int(model_info.get("outputs", 0) or 0))

	components = dict(ef_components or {})
	defaults = deterministic_experimental_frame_components()

	for name in EF_COMPONENT_NAMES:
		if not str(components.get(name) or "").strip():
			components[name] = defaults[name]

	### The catalog entry keeps the class name and the real model path.
	catalog_entry = {
		"name": system_label,
		"model": class_name,
		"kind": "atomic",
		"python_path": python_path,
		"archive": archive,
		"inputs": inputs,
		"outputs": outputs,
	}

	submodels = [
		{
			"label": system_label,
			"generate": "existing",
			"model": system_label,
			"inputs": inputs,
			"outputs": outputs,
		}
	]

	model_args = model_info.get("args")

	if isinstance(model_args, dict) and model_args:
		submodels[0]["args"] = dict(model_args)

	for name in EF_COMPONENT_NAMES:
		component_inputs, component_outputs = EF_PORT_COUNTS[name]
		submodels.append(
			{
				"label": name,
				"generate": "behavior",
				"behavior": EF_BEHAVIORS[name],
				"code": components[name],
				"inputs": component_inputs,
				"outputs": component_outputs,
			}
		)

	structure = {
		"name": f"{_safe_identifier(label)}ExperimentalFrame",
		"description": (
			f"Temporary Experimental Frame used to validate the atomic model '{label}'."
		),
		"inputs": 0,
		"outputs": 0,
		"submodels": submodels,
		"connections": [],
	}

	structure = ses_generator.integrate_experimental_frame(structure)
	structure = normalize_coupled_structure(
		structure,
		catalog=[catalog_entry],
		name=structure["name"],
	)

	errors = ses_generator.experimental_frame_wiring_errors(structure)

	if errors:
		raise ValueError(
			"The Experimental Frame is not correctly wired: " + " ".join(errors)
		)

	return structure


def _safe_identifier(value):
	"""Return a valid Python identifier for a class or archive name."""
	import re

	text = re.sub(r"[^0-9A-Za-z_]", "_", str(value or "Model"))
	text = re.sub(r"_+", "_", text).strip("_")

	if not text:
		text = "Model"

	if text[0].isdigit():
		text = f"Model_{text}"

	return text


##
## Worker process
##


def _simulate_diagram(dsp_path, duration, timeout, log_lines):
	"""Load ``dsp_path`` and simulate its DEVS instance for ``duration``."""
	from Container import Diagram
	from SimulationNoGUI import runSimulation

	diagram = Diagram()
	loaded = diagram.LoadFile(dsp_path)

	if loaded is not True:
		raise RuntimeError(f"Could not load the generated model '{dsp_path}': {loaded}")

	master = Diagram.makeDEVSInstance(diagram)

	if not master:
		raise RuntimeError("Could not build the DEVS instance of the Experimental Frame.")

	if isinstance(master, tuple):
		raise TypeError(
			f"Could not instantiate the Experimental Frame: {master!r}"
		)

	if isinstance(master, str):
		raise TypeError(master)

	simulation = runSimulation(master, duration)
	thread = simulation.Run()

	if thread is None:
		raise RuntimeError("The simulation thread could not be created.")

	deadline = time.time() + max(1.0, float(timeout))
	is_alive = getattr(thread, "isAlive", None) or getattr(thread, "is_alive", None)

	if not callable(is_alive):
		raise TypeError("The simulation thread cannot be monitored.")

	while is_alive():
		if time.time() > deadline:
			raise TimeoutError(
				f"The simulation exceeded the {timeout:.0f}s timeout."
			)
		time.sleep(0.01)

	error = getattr(thread, "simulation_error", None)

	if error is not None:
		raise RuntimeError(f"{type(error).__name__}: {error}")

	final_time = getattr(master, "timeLast", None)
	log_lines.append(f"Simulation completed (final time: {final_time}).")

	return master


def _compose_result(
	model_info,
	success,
	status,
	log_lines,
	*,
	error="",
	warnings=None,
	cache="off",
	used_ai=False,
	structure=None,
	duration=DEFAULT_DURATION,
	archive="",
):
	"""Return the JSON-serializable result of one atomic model check."""
	label = str(model_info.get("label") or "") if isinstance(model_info, dict) else ""
	python_path = (
		str(model_info.get("python_path") or "") if isinstance(model_info, dict) else ""
	)
	log_text = "\n".join(line for line in log_lines if line is not None)

	if len(log_text) > MAX_LOG_LENGTH:
		log_text = (
			log_text[:MAX_LOG_LENGTH]
			+ f"\n... log truncated ({len(log_text) - MAX_LOG_LENGTH} characters omitted)."
		)

	return {
		"label": label,
		"python_path": python_path,
		"success": bool(success),
		"status": str(status),
		"error": str(error or ""),
		"log": log_text,
		"warnings": list(warnings or []),
		"cache": str(cache),
		"used_ai": bool(used_ai),
		"structure": structure,
		"duration": duration,
		"archive": archive,
		"elapsed": 0.0,
	}


def _worker_check(job):
	"""Run one deep atomic-model check inside the current process."""
	started = time.time()
	model_info = dict(job.get("model") or {})
	duration = float(job.get("duration", DEFAULT_DURATION) or DEFAULT_DURATION)
	timeout = float(job.get("timeout", DEFAULT_TIMEOUT) or DEFAULT_TIMEOUT)
	store_ef = bool(job.get("store_ef", False))
	log_lines = []
	warnings = []

	log_lines.append("=== Atomic model deep check ===")
	log_lines.append(f"Model: {model_info.get('label', '')}")
	log_lines.append(f"Python path: {model_info.get('python_path', '')}")
	log_lines.append(f"Duration: {duration}")
	log_lines.append(f"Kernel: {job.get('kernel') or 'default'}")
	log_lines.append("")

	python_path = str(model_info.get("python_path") or "")
	archive = model_archive_path(model_info)

	structure = None
	cache_status = "off"
	used_ai = False

	try:
		_configure_headless(job.get("kernel"), job.get("strategy"))

		from CoupledStructure import (
			missing_atomic_methods,
			write_coupled_model,
		)
		from plugins import ses_generator

		source_bytes = model_python_source(python_path)
		digest = hashlib.sha256(source_bytes).hexdigest()
		source_text = source_bytes.decode("utf-8", errors="replace")

		log_lines.append(f"Source SHA-256: {digest}")
		log_lines.append(f"Source size: {len(source_bytes)} byte(s)")

		try:
			compile(source_text, python_path, "exec")
		except SyntaxError as error:
			raise SyntaxError(
				f"Invalid Python source at line {error.lineno}: {error.msg}"
			) from error

		class_name = model_class_name(python_path, fallback=model_info.get("label") or "")
		model_info.setdefault("class_name", class_name)

		if not model_info.get("class_name"):
			model_info["class_name"] = class_name

		missing = missing_atomic_methods(source_text, class_name=class_name)

		if missing:
			warnings.append(
				"The class does not define the DEVS method(s): "
				+ ", ".join(missing)
				+ ". The base DomainBehavior implementation is used."
			)
			log_lines.append("Warning: " + warnings[-1])

		### Reuse the Experimental Frame stored in the archive when the
		### atomic-model code has not changed.
		metadata = cached_experimental_frame(model_info)
		ai_components = job.get("ef_components")

		if metadata:
			ef_components = metadata["ef_components"]
			used_ai = bool(metadata.get("used_ai"))
			cache_status = "hit"
			log_lines.append("Experimental Frame reused from the .amd cache.")
		elif isinstance(ai_components, dict) and experimental_frame_components_valid(
			ai_components
		):
			ef_components = dict(ai_components)
			cache_status = "miss"
			used_ai = bool(job.get("used_ai"))
			log_lines.append(
				"Experimental Frame generated with AI."
				if used_ai
				else "Experimental Frame provided by the caller."
			)
		else:
			ef_components = deterministic_experimental_frame_components()
			cache_status = "generated"
			log_lines.append("Deterministic Experimental Frame generated.")

		structure = build_experimental_frame_structure(model_info, ef_components)
		log_lines.append(
			f"Experimental Frame built: {len(structure.get('submodels') or [])} "
			f"submodel(s), {len(structure.get('connections') or [])} connection(s)."
		)

		temporary_directory = tempfile.mkdtemp(prefix="devsimpy_ef_check_")
		captured = io.StringIO()
		success = False
		error_message = ""
		status = "failed"

		try:
			model_name = f"{_safe_identifier(model_info.get('label') or 'Model')}EF"
			dsp_path = os.path.join(temporary_directory, f"{model_name}.dsp")
			generated = write_coupled_model(
				structure,
				dsp_path,
				model_name=model_name,
				verify=True,
			)
			log_lines.append(f"Temporary Experimental Frame: {dsp_path}")
			log_lines.append(f"Temporary coupled archive: {generated.get('cmd', '')}")

			### Check the wiring on the loaded diagram as well.
			try:
				from Container import Diagram

				diagram = Diagram()
				diagram.LoadFile(dsp_path)
				wiring_errors = ses_generator.diagram_experimental_frame_wiring_errors(
					diagram
				)
			except Exception:
				wiring_errors = []

			if wiring_errors:
				raise RuntimeError(
					"The Experimental Frame wiring is incomplete: "
					+ " ".join(wiring_errors)
				)

			log_lines.append("Simulation started.")
			log_lines.append("")

			with (
				contextlib.redirect_stdout(captured),
				contextlib.redirect_stderr(captured),
			):
				_simulate_diagram(dsp_path, duration, timeout, log_lines)

			success = True
			status = "ok"
		except Exception as error:
			error_message = f"{type(error).__name__}: {error}"
			log_lines.append("")
			log_lines.append("=== Simulation error ===")
			log_lines.append(error_message)
			log_lines.append(traceback.format_exc())
		finally:
			output = captured.getvalue()

			if output:
				log_lines.append("")
				log_lines.append("=== Simulation output ===")
				log_lines.append(output.rstrip())

			shutil.rmtree(temporary_directory, ignore_errors=True)

		if success and store_ef and archive:
			payload = {
				"version": EF_METADATA_VERSION,
				"source_sha256": digest,
				"model_label": model_info.get("label", ""),
				"model_class": model_info.get("class_name", ""),
				"inputs": int(model_info.get("inputs", 0) or 0),
				"outputs": int(model_info.get("outputs", 0) or 0),
				"ef_components": ef_components,
				"used_ai": used_ai,
				"duration": duration,
				"created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
			}

			if write_experimental_frame_metadata(archive, payload):
				log_lines.append(f"Experimental Frame stored in {archive}.")
			else:
				warnings.append(
					f"Could not store the Experimental Frame in '{archive}'."
				)
				log_lines.append("Warning: " + warnings[-1])

		result = _compose_result(
			model_info,
			success,
			status,
			log_lines,
			error=error_message,
			warnings=warnings,
			cache=cache_status,
			used_ai=used_ai,
			structure=structure,
			duration=duration,
			archive=archive,
		)
	except Exception as error:
		error_message = f"{type(error).__name__}: {error}"
		log_lines.append("")
		log_lines.append("=== Deep check error ===")
		log_lines.append(error_message)
		log_lines.append(traceback.format_exc())
		result = _compose_result(
			model_info,
			False,
			"failed",
			log_lines,
			error=error_message,
			warnings=warnings,
			cache="off",
			used_ai=False,
			structure=None,
			duration=duration,
			archive=archive,
		)

	result["elapsed"] = round(time.time() - started, 3)
	return result


def _worker_main():
	"""Entry point of a validation worker process.

	The parent process starts the worker in its private temporary working
	directory, so fixed file names are used instead of command-line paths.
	"""

	job_path = "job.pkl"
	result_path = "result.json"

	try:
		with open(job_path, "rb") as stream:
			job = pickle.load(stream)
	except Exception as error:
		result = {
			"label": "",
			"python_path": "",
			"success": False,
			"status": "failed",
			"error": f"Could not read the job: {error}",
			"log": traceback.format_exc(),
			"warnings": [],
			"cache": "off",
			"used_ai": False,
			"structure": None,
			"duration": DEFAULT_DURATION,
			"archive": "",
			"elapsed": 0.0,
		}
	else:
		try:
			result = _worker_check(job)
		except Exception as error:
			result = {
				"label": str((job.get("model") or {}).get("label") or ""),
				"python_path": str(
					(job.get("model") or {}).get("python_path") or ""
				),
				"success": False,
				"status": "failed",
				"error": f"{type(error).__name__}: {error}",
				"log": traceback.format_exc(),
				"warnings": [],
				"cache": "off",
				"used_ai": False,
				"structure": None,
				"duration": float(job.get("duration", DEFAULT_DURATION) or DEFAULT_DURATION),
				"archive": "",
				"elapsed": 0.0,
			}

	try:
		with open(result_path, "w", encoding="utf-8") as stream:
			json.dump(result, stream, indent=2)
	except Exception:
		sys.stderr.write(traceback.format_exc())
		return 1

	return 0 if result.get("success") else 1


def _run_worker_process(job, timeout):
	"""Run one job in a separate Python process and return its result."""
	work_directory = tempfile.mkdtemp(prefix="devsimpy_ef_job_")
	job_path = os.path.join(work_directory, "job.pkl")
	result_path = os.path.join(work_directory, "result.json")
	model_info = dict(job.get("model") or {})
	label = str(model_info.get("label") or "")

	try:
		try:
			with open(job_path, "wb") as stream:
				pickle.dump(job, stream, protocol=pickle.HIGHEST_PROTOCOL)
		except Exception:
			### Constructor arguments can be unpicklable: retry without them.
			job = dict(job)
			model_info = dict(model_info)
			model_info.pop("args", None)
			job["model"] = model_info
			with open(job_path, "wb") as stream:
				pickle.dump(job, stream, protocol=pickle.HIGHEST_PROTOCOL)

		environment = os.environ.copy()
		project_directory = _project_directory()
		previous = environment.get("PYTHONPATH", "")
		environment["PYTHONPATH"] = (
			project_directory
			if not previous
			else project_directory + os.pathsep + previous
		)
		environment.setdefault("PYTHONIOENCODING", "utf-8")

		command = [
			sys.executable,
			os.path.abspath(__file__),
		]

		try:
			completed = subprocess.run(
				command,
				cwd=work_directory,
				env=environment,
				capture_output=True,
				text=True,
				timeout=max(1.0, float(timeout)),
				check=False,
			)
			process_output = (completed.stdout or "") + (completed.stderr or "")
		except subprocess.TimeoutExpired as error:
			output = ""

			for value in (error.stdout, error.stderr):
				if isinstance(value, bytes):
					value = value.decode("utf-8", errors="replace")
				if value:
					output += value

			return {
				"label": label,
				"python_path": str(model_info.get("python_path") or ""),
				"success": False,
				"status": "timeout",
				"error": f"The check exceeded the {timeout:.0f}s timeout.",
				"log": output,
				"warnings": [],
				"cache": "off",
				"used_ai": False,
				"structure": None,
				"duration": float(job.get("duration", DEFAULT_DURATION) or DEFAULT_DURATION),
				"archive": model_archive_path(model_info),
				"elapsed": float(timeout),
			}

		if os.path.isfile(result_path):
			try:
				with open(result_path, "r", encoding="utf-8") as stream:
					result = json.load(stream)

				if not result.get("log") and process_output:
					result["log"] = process_output

				return result
			except Exception:  # noqa: S110
				### The worker did not produce a JSON result: report the exit code.
				pass

		return {
			"label": label,
			"python_path": str(model_info.get("python_path") or ""),
			"success": False,
			"status": "failed",
			"error": f"The validation worker failed (exit code {completed.returncode}).",
			"log": process_output,
			"warnings": [],
			"cache": "off",
			"used_ai": False,
			"structure": None,
			"duration": float(job.get("duration", DEFAULT_DURATION) or DEFAULT_DURATION),
			"archive": model_archive_path(model_info),
			"elapsed": 0.0,
		}
	finally:
		shutil.rmtree(work_directory, ignore_errors=True)


##
## Public parallel entry point
##


def run_deep_checks(
	model_infos,
	duration=DEFAULT_DURATION,
	timeout=DEFAULT_TIMEOUT,
	store_ef=False,
	max_workers=None,
	kernel=None,
	strategy=None,
	progress=None,
	use_ai=True,
):
	"""Check several atomic models in parallel worker processes.

	Args:
		model_infos (list): Dictionaries describing the atomic models.
		duration (float): Simulation duration in time units.
		timeout (float): Timeout of each worker process in seconds.
		store_ef (bool): Store the Experimental Frame in each ``.amd`` archive
			when the atomic model code is unchanged.
		max_workers (int, optional): Maximum number of parallel workers.
		kernel (str, optional): DEVSimPy simulation kernel.
		strategy (int, optional): Simulation strategy.
		progress (callable, optional): Called with keyword arguments
			``label`` and ``message``.
		use_ai (bool): Try to generate the Experimental Frame with the
			selected AI provider when available.

	Returns:
		list: One result dictionary per input model, in input order.
	"""
	models = [dict(info) for info in (model_infos or []) if isinstance(info, dict)]

	if not models:
		return []

	notify = progress if callable(progress) else (lambda **_kwargs: None)
	ef_components = None
	used_ai = False

	if use_ai:
		needs_ai = False

		for model_info in models:
			try:
				if cached_experimental_frame(model_info) is None:
					needs_ai = True
					break
			except Exception:
				needs_ai = True
				break

		if needs_ai:
			notify(label="", message=_translate("Generating the Experimental Frame with AI..."))
			adapter = create_ai_adapter()

			if adapter is not None:
				ef_components, used_ai = generate_experimental_frame_components(adapter)
			else:
				ef_components = deterministic_experimental_frame_components()
				used_ai = False

	if max_workers is None or int(max_workers) <= 0:
		max_workers = min(DEFAULT_MAX_WORKERS, os.cpu_count() or 1)

	worker_count = max(1, min(int(max_workers), len(models)))
	jobs = []

	for model_info in models:
		jobs.append(
			{
				"model": model_info,
				"ef_components": ef_components,
				"used_ai": used_ai,
				"duration": float(duration or DEFAULT_DURATION),
				"timeout": float(timeout or DEFAULT_TIMEOUT),
				"store_ef": bool(store_ef),
				"kernel": kernel,
				"strategy": strategy,
			}
		)

	results = [None] * len(jobs)
	notify(
		label="",
		message=_translate(
			"Checking {count} atomic model(s) in {workers} parallel process(es)..."
		).format(count=len(jobs), workers=worker_count),
	)

	with ThreadPoolExecutor(max_workers=worker_count) as executor:
		future_to_index = {
			executor.submit(_run_worker_process, job, job["timeout"]): index
			for index, job in enumerate(jobs)
		}

		for future in as_completed(future_to_index):
			index = future_to_index[future]
			label = str(models[index].get("label") or "")

			try:
				result = future.result()
			except Exception as error:
				result = {
					"label": label,
					"python_path": str(models[index].get("python_path") or ""),
					"success": False,
					"status": "failed",
					"error": f"{type(error).__name__}: {error}",
					"log": traceback.format_exc(),
					"warnings": [],
					"cache": "off",
					"used_ai": False,
					"structure": None,
					"duration": float(duration or DEFAULT_DURATION),
					"archive": model_archive_path(models[index]),
					"elapsed": 0.0,
				}

			results[index] = result
			notify(
				label=label,
				message=(
					_Translate("Deep check OK: {label}").format(label=label)
					if result.get("success")
					else _Translate("Deep check failed: {label} - {error}").format(
						label=label,
						error=result.get("error") or result.get("status") or "",
					)
				),
			)

	return [result for result in results if result is not None]


### Lightweight translation helpers so the module can run without wxPython.
try:
	from gettext import gettext as _translate
except Exception:  # pragma: no cover
	def _translate(message):
		return message


def _Translate(message):
	return _translate(message)


if __name__ == "__main__":
	sys.exit(_worker_main())
