# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# test_simulationsnapshot.py --- Tests for the suspend/restore snapshot module.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/03/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

"""Pure (non-GUI) tests for ``devsimpy/SimulationSnapshot.py``.

Run with:
    python tests/test_simulationsnapshot.py
"""

import os
import shutil
import sys
import tempfile

### Paths ---------------------------------------------------------------
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(os.path.dirname(TESTS_DIR), "devsimpy")

if PACKAGE_DIR not in sys.path:
	sys.path.append(PACKAGE_DIR)

import SimulationSnapshot as ss


### Helpers -------------------------------------------------------------
class FakeAtomic:
	"""Minimal atomic model with the attributes used by the snapshot."""

	def __init__(self, name, parent=None):
		self.name = name
		self.parent = parent
		self.state = {"status": "IDLE", "sigma": 1.0}
		self.timeLast = 0.0
		self.timeNext = 1.0
		self.myTimeAdvance = 1.0
		self.elapsed = 0.0


class FakeCoupled:
	"""Minimal coupled model with the attributes used by the snapshot."""

	def __init__(self, name, parent=None):
		self.name = name
		self.parent = parent
		self.componentSet = []
		self.timeLast = 0.0
		self.myTimeAdvance = 1.0
		self.immChildren = []

	def add(self, model):
		self.componentSet.append(model)
		model.parent = self
		return model


def build_model():
	root = FakeCoupled("root")
	coupled = root.add(FakeCoupled("coupled"))
	generator = coupled.add(FakeAtomic("generator"))
	queue = coupled.add(FakeAtomic("queue"))
	root.immChildren = [coupled]
	coupled.immChildren = [generator, queue]
	return root


### Path helpers --------------------------------------------------------
def test_snapshot_path_and_flags():
	base = os.path.join(tempfile.gettempdir(), "model0.dsp")
	path = ss.snapshot_path(base)
	assert path.endswith(".devsimpy.sim")
	assert path == os.path.normpath(base) + ".devsimpy.sim"
	assert ss.snapshot_path("") == ""


def test_discover_and_delete_snapshot():
	temp_dir = tempfile.mkdtemp()
	try:
		project = os.path.join(temp_dir, "model0.dsp")
		with open(project, "w", encoding="utf-8") as stream:
			stream.write("dummy")

		assert not ss.has_snapshot(project)
		assert ss.discover_snapshots([temp_dir]) == []

		ss.save_snapshot({"version": ss.SNAPSHOT_VERSION}, project_path=project)
		assert ss.has_snapshot(project)
		assert ss.discover_snapshots([temp_dir]) == [os.path.normpath(project)]

		ss.delete_snapshot(project)
		assert not ss.has_snapshot(project)
		assert ss.discover_snapshots([temp_dir]) == []
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_discover_and_delete_snapshot")


### Model traversal -----------------------------------------------------
def test_model_key_is_hierarchical():
	root = build_model()
	generator = root.componentSet[0].componentSet[0]
	key = ss.model_key(generator)
	assert key.endswith("generator@FakeAtomic")
	assert "coupled@FakeCoupled" in key
	assert "root@FakeCoupled" in key

	### rebuilding the same hierarchy yields the same key
	other = build_model()
	assert ss.model_key(other.componentSet[0].componentSet[0]) == key

	print("OK test_model_key_is_hierarchical")


def test_iter_models_covers_hierarchy():
	root = build_model()
	names = [model.name for model in ss.iter_models(root)]
	assert names == ["root", "coupled", "generator", "queue"]

	print("OK test_iter_models_covers_hierarchy")


### Capture / restore ---------------------------------------------------
def test_capture_and_apply_exact_snapshot():
	root = build_model()
	generator = root.componentSet[0].componentSet[0]
	generator.state = {"status": "BUSY", "sigma": 2.5}
	generator.timeLast = 4.0
	generator.timeNext = 6.5
	generator.myTimeAdvance = 6.5
	root.componentSet[0].immChildren = [generator]

	snapshot = ss.capture_snapshot(
		root, clock=6.5, kernel="PyDEVS", settings={"strategy": "bag-based"}
	)
	assert snapshot["mode"] == "exact"
	assert snapshot["clock"] == 6.5
	assert snapshot["kernel"] == "PyDEVS"

	### rebuild a fresh model and restore it
	fresh = build_model()
	fresh_generator = fresh.componentSet[0].componentSet[0]
	restored = ss.apply_snapshot(fresh, snapshot)
	assert restored >= 4
	assert fresh_generator.state == {"status": "BUSY", "sigma": 2.5}
	assert fresh_generator.timeLast == 4.0
	assert fresh_generator.timeNext == 6.5
	assert fresh_generator.myTimeAdvance == 6.5
	assert fresh.componentSet[0].immChildren == [fresh_generator]

	print("OK test_capture_and_apply_exact_snapshot")


def test_apply_snapshot_rejects_replay():
	snapshot = {"version": ss.SNAPSHOT_VERSION, "mode": "replay", "models": {}}
	try:
		ss.apply_snapshot(build_model(), snapshot)
	except ss.SnapshotError:
		pass
	else:
		raise AssertionError("SnapshotError was not raised")

	print("OK test_apply_snapshot_rejects_replay")


def test_capture_falls_back_to_replay_for_unpicklable_state():
	root = build_model()
	generator = root.componentSet[0].componentSet[0]
	generator.state = {"status": "IDLE", "sigma": 1.0, "lock": lambda: None}

	snapshot = ss.capture_snapshot(root, clock=1.0, kernel="PyDEVS")
	assert snapshot["mode"] == "replay"
	assert snapshot["models"] == {}
	assert snapshot["clock"] == 1.0

	print("OK test_capture_falls_back_to_replay_for_unpicklable_state")


def test_capture_non_exact_kernel_is_replay():
	root = build_model()
	snapshot = ss.capture_snapshot(root, clock=3.0, kernel="PyPDEVS")
	assert snapshot["mode"] == "replay"
	assert snapshot["kernel"] == "PyPDEVS"

	print("OK test_capture_non_exact_kernel_is_replay")


### Disk round trip -----------------------------------------------------
def test_save_and_load_snapshot():
	temp_dir = tempfile.mkdtemp()
	try:
		project = os.path.join(temp_dir, "model0.dsp")
		root = build_model()
		root.componentSet[0].componentSet[0].state = {"status": "BUSY", "sigma": 2.0}
		snapshot = ss.capture_snapshot(root, clock=2.0, kernel="PyDEVS")

		ss.save_snapshot(snapshot, project_path=project)
		loaded = ss.load_snapshot_for(project)
		assert loaded["clock"] == 2.0
		assert loaded["mode"] == "exact"

		fresh = build_model()
		ss.apply_snapshot(fresh, loaded)
		assert fresh.componentSet[0].componentSet[0].state == {
			"status": "BUSY",
			"sigma": 2.0,
		}
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_save_and_load_snapshot")


def test_load_invalid_snapshot_raises():
	temp_dir = tempfile.mkdtemp()
	try:
		path = os.path.join(temp_dir, "broken.devsimpy.sim")
		with open(path, "wb") as stream:
			stream.write(b"not a pickle")
		try:
			ss.load_snapshot(path)
		except ss.SnapshotError:
			pass
		else:
			raise AssertionError("SnapshotError was not raised")
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_load_invalid_snapshot_raises")


if __name__ == "__main__":
	print("Running Simulation Snapshot tests...\n")

	test_snapshot_path_and_flags()
	test_discover_and_delete_snapshot()
	test_model_key_is_hierarchical()
	test_iter_models_covers_hierarchy()
	test_capture_and_apply_exact_snapshot()
	test_apply_snapshot_rejects_replay()
	test_capture_falls_back_to_replay_for_unpicklable_state()
	test_capture_non_exact_kernel_is_replay()
	test_save_and_load_snapshot()
	test_load_invalid_snapshot_raises()

	print("\nAll tests passed!")
