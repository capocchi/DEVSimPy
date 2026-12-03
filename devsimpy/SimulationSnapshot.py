# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# SimulationSnapshot.py --- Suspend / restore a simulation across restarts
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/03/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# A suspended simulation is stored next to its .dsp (or .yaml) file as
# ``<model>.dsp.devsimpy.sim``.  The file is a pickled dictionary that holds
# the simulation clock, the simulation settings and, when the active kernel
# supports it, the runtime state of every DEVS model.
#
# The module is intentionally free of wxPython imports so that it can be used
# from the simulation thread as well as from the GUI.
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

import copy
import os
import pickle
import time

### suffix appended to the project file name
SNAPSHOT_SUFFIX = ".devsimpy.sim"

### snapshot format version (bump when the payload changes)
SNAPSHOT_VERSION = 1

### kernels that can restore the exact runtime state of their models
EXACT_KERNELS = ("PyDEVS",)

### timing attributes used by the different DEVS kernels
_TIMING_ATTRIBUTES = (
	"timeLast",
	"timeNext",
	"myTimeAdvance",
	"elapsed",
	"time_last",
	"time_next",
	"my_time_advance",
)


class SnapshotError(Exception):
	"""Raised when a simulation snapshot cannot be captured or restored."""


def snapshot_path(project_path):
	"""Return the snapshot path associated with a .dsp/.yaml project file."""

	if not project_path:
		return ""
	return os.path.normpath(project_path) + SNAPSHOT_SUFFIX


def has_snapshot(project_path):
	"""Return True when a snapshot exists for *project_path*."""

	return bool(project_path) and os.path.isfile(snapshot_path(project_path))


def delete_snapshot(project_path):
	"""Remove the snapshot of *project_path* if it exists."""

	try:
		os.remove(snapshot_path(project_path))
	except OSError:
		pass


def discover_snapshots(directories):
	"""Return the project paths that have a snapshot in *directories*."""

	project_paths = set()
	for directory in directories:
		if not directory or not os.path.isdir(directory):
			continue
		try:
			names = os.listdir(directory)
		except OSError:
			continue
		for name in names:
			if not name.endswith(SNAPSHOT_SUFFIX):
				continue
			project_path = os.path.join(directory, name[: -len(SNAPSHOT_SUFFIX)])
			if os.path.isfile(project_path):
				project_paths.add(os.path.normpath(project_path))
	return sorted(project_paths)


def model_key(model):
	"""Return a stable hierarchical key for *model*.

	The key is built from the model names (which DEVSimPy sets to the block
	labels) and the class name, so that it survives a diagram rebuild.
	"""

	parts = []
	node = model
	while node is not None:
		name = getattr(node, "name", "") or ""
		parts.append(f"{name}@{type(node).__name__}")
		node = getattr(node, "parent", None)
	return "/".join(reversed(parts))


def iter_models(model, _seen=None):
	"""Yield *model* and all its sub-models (depth first)."""

	if _seen is None:
		_seen = set()
	if id(model) in _seen:
		return
	_seen.add(id(model))
	yield model
	for child in getattr(model, "componentSet", None) or []:
		yield from iter_models(child, _seen)


def _capture_imm_children(model):
	"""Return the imminent children of *model* as model keys."""

	children = getattr(model, "immChildren", None)
	if children is None:
		return None
	return [model_key(child) for child in children]


def capture_snapshot(master, clock=None, kernel="PyDEVS", settings=None):
	"""Capture the runtime state of *master*.

	The snapshot is always usable: when the kernel does not support exact
	restoration (or when a model state cannot be serialized), the returned
	snapshot falls back to a ``replay`` snapshot that only stores the clock.
	"""

	kernel = str(kernel or "PyDEVS")
	settings = dict(settings or {})
	models = {}
	mode = "exact" if kernel in EXACT_KERNELS else "replay"

	if mode == "exact":
		try:
			for model in iter_models(master):
				data = {}
				if hasattr(model, "state"):
					data["state"] = copy.deepcopy(model.state)
				for attribute in _TIMING_ATTRIBUTES:
					if hasattr(model, attribute):
						data[attribute] = getattr(model, attribute)
				imm_children = _capture_imm_children(model)
				if imm_children is not None:
					data["immChildren"] = imm_children
				if data:
					models[model_key(model)] = data
			### make sure the payload can be written to disk
			pickle.dumps(models, protocol=pickle.HIGHEST_PROTOCOL)
		except Exception:
			models = {}
			mode = "replay"

	return {
		"version": SNAPSHOT_VERSION,
		"mode": mode,
		"created": time.time(),
		"clock": clock,
		"kernel": kernel,
		"settings": settings,
		"models": models,
	}


def _resolve_model(master, key):
	"""Return the model of *master* whose key is *key* (or None)."""

	for model in iter_models(master):
		if model_key(model) == key:
			return model
	return None


def apply_snapshot(master, snapshot):
	"""Apply an exact *snapshot* to the freshly rebuilt *master*.

	Returns the number of models that were restored.  Raises
	:class:`SnapshotError` when the snapshot is not an exact one.
	"""

	if not snapshot or snapshot.get("mode") != "exact":
		raise SnapshotError("snapshot does not contain an exact model state")

	models = snapshot.get("models") or {}
	restored = 0

	for key, data in models.items():
		model = _resolve_model(master, key)
		if model is None:
			continue

		if "state" in data:
			model.state = copy.deepcopy(data["state"])

		for attribute in _TIMING_ATTRIBUTES:
			if attribute in data:
				setattr(model, attribute, data[attribute])

		imm_children = data.get("immChildren")
		if imm_children is not None:
			children = []
			for child_key in imm_children:
				child = _resolve_model(master, child_key)
				if child is not None:
					children.append(child)
			try:
				model.immChildren = children
			except AttributeError:
				pass

		restored += 1

	if restored == 0:
		raise SnapshotError("no model of the snapshot matched the current diagram")

	return restored


def save_snapshot(snapshot, path=None, project_path=None):
	"""Write *snapshot* to *path* (or to the snapshot path of *project_path*)."""

	if path is None:
		path = snapshot_path(project_path)
	if not path:
		raise SnapshotError("no snapshot destination given")

	directory = os.path.dirname(os.path.abspath(path))
	if directory and not os.path.isdir(directory):
		os.makedirs(directory, exist_ok=True)

	temporary = path + ".tmp"
	try:
		with open(temporary, "wb") as stream:
			pickle.dump(snapshot, stream, protocol=pickle.HIGHEST_PROTOCOL)
			stream.flush()
			os.fsync(stream.fileno())
		os.replace(temporary, path)
	except OSError as error:
		try:
			os.remove(temporary)
		except OSError:
			pass
		raise SnapshotError(str(error)) from error
	return path


def load_snapshot(path):
	"""Load a snapshot from *path*."""

	try:
		with open(path, "rb") as stream:
			snapshot = pickle.load(stream)
	except Exception as error:
		raise SnapshotError(str(error)) from error

	if not isinstance(snapshot, dict) or "version" not in snapshot:
		raise SnapshotError("invalid snapshot file")
	if snapshot.get("version") != SNAPSHOT_VERSION:
		raise SnapshotError(
			f"unsupported snapshot version {snapshot.get('version')!r}"
		)
	return snapshot


def load_snapshot_for(project_path):
	"""Load the snapshot associated with *project_path*."""

	return load_snapshot(snapshot_path(project_path))
