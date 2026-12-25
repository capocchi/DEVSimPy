# -*- coding: utf-8 -*- # noqa: UP009

"""Headless tests for ``devsimpy/AtomicModelValidator.py``.

Run with:
    python tests/test_atomicmodelvalidator.py
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import zipfile

### Paths ---------------------------------------------------------------
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(os.path.dirname(TESTS_DIR), "devsimpy")

if PACKAGE_DIR not in sys.path:
	sys.path.insert(0, PACKAGE_DIR)

import AtomicModelValidator as validator


MODEL_SOURCE = '''# -*- coding: utf-8 -*-
from DomainInterface import DomainBehavior
from DomainInterface.Object import Message


class SimpleCounter(DomainBehavior):
\tdef __init__(self):
\t\tDomainBehavior.__init__(self)
\t\tself.count = 0
\t\tself.initPhase("IDLE", 0.5)

\tdef extTransition(self, *args):
\t\tfor port in self.IPorts:
\t\t\tmsg = self.peek(port, *args)
\t\t\tif msg:
\t\t\t\tself.count += 1
\t\tself.holdIn("ACTIVE", 0.5)
\t\treturn self.getState()

\tdef intTransition(self):
\t\tself.holdIn("ACTIVE", 0.5)
\t\treturn self.getState()

\tdef outputFnc(self):
\t\tif len(self.OPorts) > 0:
\t\t\tself.poke(self.OPorts[0], Message(self.count, self.timeNext))
\t\treturn {}

\tdef timeAdvance(self):
\t\treturn self.getSigma()

\tdef finish(self, msg):
\t\tpass
'''


def write_model(directory, name="SimpleCounter", source=MODEL_SOURCE):
	"""Write an atomic model and return its path."""
	path = os.path.join(directory, f"{name}.py")

	with open(path, "w", encoding="utf-8") as stream:
		stream.write(source)

	return path


def make_archive(directory, source=MODEL_SOURCE, name="SimpleCounter"):
	"""Create a minimal ``.amd`` archive containing an atomic model."""
	archive = os.path.join(directory, f"{name}.amd")

	with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
		zf.writestr(f"{name}.py", source.encode("utf-8"))
		zf.writestr("DEVSimPyModel.dat", b"")

	return archive


def model_info(path, archive="", label="SimpleCounter", inputs=1, outputs=1):
	"""Return a model description for the validator."""
	return {
		"label": label,
		"python_path": path,
		"archive": archive,
		"inputs": inputs,
		"outputs": outputs,
		"args": {},
	}


### Tests ---------------------------------------------------------------
def test_deterministic_experimental_frame_components():
	components = validator.deterministic_experimental_frame_components()

	assert sorted(components) == ["Acceptor", "Generator", "Transducer"]
	assert validator.experimental_frame_components_valid(components)

	for name, code in components.items():
		compile(code, f"{name}.py", "exec")
		assert f"class {name}(DomainBehavior):" in code

	print("OK test_deterministic_experimental_frame_components")


def test_ai_generation_and_fallback():
	class FakeAdapter:
		def generate_model_json(self, prompt, on_token=None, stop_event=None):
			return {"specifications": {}}

		def generate_model_code(self, model_json, on_token=None, stop_event=None):
			name = model_json["specifications"]["model_name"]
			return (
				"from DomainInterface import DomainBehavior\n\n\n"
				f"class {name}(DomainBehavior):\n"
				"\tdef __init__(self):\n"
				"\t\tDomainBehavior.__init__(self)\n"
				'\t\tself.initPhase("IDLE", float("inf"))\n\n'
				"\tdef extTransition(self, *args):\n"
				"\t\treturn self.getState()\n\n"
				"\tdef intTransition(self):\n"
				"\t\treturn self.getState()\n\n"
				"\tdef outputFnc(self):\n"
				"\t\treturn {}\n\n"
				"\tdef timeAdvance(self):\n"
				"\t\treturn self.getSigma()\n\n"
				"\tdef finish(self, msg):\n"
				"\t\tpass\n"
			)

	class FailingAdapter(FakeAdapter):
		def generate_model_json(self, prompt, on_token=None, stop_event=None):
			raise RuntimeError("AI unavailable")

	components, used_ai = validator.generate_experimental_frame_components(
		FakeAdapter()
	)
	assert used_ai is True
	assert validator.experimental_frame_components_valid(components)
	assert "class Generator(DomainBehavior):" in components["Generator"]
	assert "class Acceptor(DomainBehavior):" in components["Acceptor"]
	assert "class Transducer(DomainBehavior):" in components["Transducer"]

	fallback, used_ai = validator.generate_experimental_frame_components(
		FailingAdapter()
	)
	assert used_ai is False
	assert fallback == validator.deterministic_experimental_frame_components()

	print("OK test_ai_generation_and_fallback")


def test_build_experimental_frame_structure():
	work = tempfile.mkdtemp(prefix="validator_structure_")
	try:
		path = write_model(work)
		info = model_info(path, inputs=2, outputs=2)
		structure = validator.build_experimental_frame_structure(info)

		labels = [submodel["label"] for submodel in structure["submodels"]]
		assert "SimpleCounter" in labels
		assert {"Generator", "Acceptor", "Transducer"}.issubset(labels)

		by_label = {submodel["label"]: submodel for submodel in structure["submodels"]}
		assert by_label["SimpleCounter"]["generate"] == "existing"
		assert by_label["Generator"]["inputs"] == 0
		assert by_label["Generator"]["outputs"] >= 1
		assert by_label["Acceptor"]["inputs"] >= 1
		assert by_label["Transducer"]["inputs"] == 2

		connections = {
			(
				connection["source"],
				connection["source_port"],
				connection["target"],
				connection["target_port"],
			)
			for connection in structure["connections"]
		}

		assert ("Generator", 0, "SimpleCounter", 0) in connections
		assert ("Generator", 0, "SimpleCounter", 1) in connections
		assert ("SimpleCounter", 0, "Acceptor", 0) in connections
		assert ("SimpleCounter", 1, "Acceptor", 0) in connections
		assert ("Generator", 0, "Transducer", 0) in connections
		assert ("Acceptor", 0, "Transducer", 1) in connections
		assert len(connections) == 6
	finally:
		shutil.rmtree(work, ignore_errors=True)

	print("OK test_build_experimental_frame_structure")


def test_deep_check_reports_simulation_log():
	work = tempfile.mkdtemp(prefix="validator_run_")
	try:
		path = write_model(work)
		info = model_info(path)
		results = validator.run_deep_checks(
			[info],
			duration=1.0,
			timeout=60.0,
			store_ef=False,
			use_ai=False,
		)

		assert len(results) == 1
		result = results[0]
		assert result["success"] is True, result["error"]
		assert result["status"] == "ok"
		assert "Simulation completed" in result["log"]
		assert result["structure"] is not None
		assert result["cache"] == "generated"
		assert result["trace"]["events"]
		summary = result["trace"]["summary"]
		assert summary["generator_outputs"]
		assert summary["transducer_inputs"]
		assert "Experimental Frame simulation trace" in result["trace_text"]
		assert "Events generated by Generator" in result["trace_text"]
		assert "Transducer measurements" in result["trace_text"]
		assert json.loads(json.dumps(result))["label"] == "SimpleCounter"
	finally:
		shutil.rmtree(work, ignore_errors=True)

	print("OK test_deep_check_reports_simulation_log")


def test_deep_check_reports_invalid_source():
	work = tempfile.mkdtemp(prefix="validator_invalid_")
	try:
		path = write_model(work, source="class Broken(DomainBehavior)\n\tpass\n")
		results = validator.run_deep_checks(
			[model_info(path, label="Broken")],
			duration=1.0,
			timeout=60.0,
			use_ai=False,
		)

		assert len(results) == 1
		result = results[0]
		assert result["success"] is False
		assert result["status"] == "failed"
		assert "SyntaxError" in result["error"]
		assert "Deep check error" in result["log"]
	finally:
		shutil.rmtree(work, ignore_errors=True)

	print("OK test_deep_check_reports_invalid_source")


def test_parallel_deep_checks():
	work = tempfile.mkdtemp(prefix="validator_parallel_")
	try:
		path = write_model(work)
		first = model_info(path, label="SimpleCounter")
		second = model_info(path, label="SimpleCounterCopy")
		progress = []
		results = validator.run_deep_checks(
			[first, second],
			duration=1.0,
			timeout=60.0,
			max_workers=2,
			use_ai=False,
			progress=lambda **kwargs: progress.append(kwargs),
		)

		assert [result["label"] for result in results] == [
			"SimpleCounter",
			"SimpleCounterCopy",
		]
		assert all(result["success"] for result in results), [
			result["error"] for result in results
		]
		assert all("Simulation completed" in result["log"] for result in results)
		assert progress
	finally:
		shutil.rmtree(work, ignore_errors=True)

	print("OK test_parallel_deep_checks")


def test_experimental_frame_cache_reuse_and_invalidation():
	work = tempfile.mkdtemp(prefix="validator_cache_")
	try:
		archive = make_archive(work)
		path = os.path.join(archive, "SimpleCounter.py")
		info = model_info(path, archive=archive)

		assert validator.cached_experimental_frame(info) is None

		first = validator.run_deep_checks(
			[info],
			duration=1.0,
			timeout=60.0,
			store_ef=True,
			use_ai=False,
		)[0]
		assert first["success"] is True, first["error"]
		assert first["cache"] == "generated"

		with zipfile.ZipFile(archive, "r") as zf:
			assert validator.EF_METADATA_FILE in zf.namelist()
			payload = json.loads(zf.read(validator.EF_METADATA_FILE).decode("utf-8"))
			assert payload["version"] == validator.EF_METADATA_VERSION
			assert payload["source_sha256"] == hashlib.sha256(
				MODEL_SOURCE.encode("utf-8")
			).hexdigest()
			assert sorted(payload["ef_components"]) == [
				"Acceptor",
				"Generator",
				"Transducer",
			]

		metadata = validator.cached_experimental_frame(info)
		assert metadata is not None
		assert metadata["_source_sha256"] == payload["source_sha256"]

		second = validator.run_deep_checks(
			[info],
			duration=1.0,
			timeout=60.0,
			store_ef=False,
			use_ai=False,
		)[0]
		assert second["success"] is True, second["error"]
		assert second["cache"] == "hit"
		assert "reused from the .amd cache" in second["log"]

		### Modify the model source inside the archive: the cache is stale.
		with zipfile.ZipFile(archive, "r") as zf:
			entries = {name: zf.read(name) for name in zf.namelist()}
		entries["SimpleCounter.py"] = entries["SimpleCounter.py"] + b"\n# changed\n"
		with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
			for name, data in entries.items():
				zf.writestr(name, data)

		assert validator.cached_experimental_frame(info) is None

		third = validator.run_deep_checks(
			[info],
			duration=1.0,
			timeout=60.0,
			store_ef=False,
			use_ai=False,
		)[0]
		assert third["success"] is True, third["error"]
		assert third["cache"] == "generated"
	finally:
		shutil.rmtree(work, ignore_errors=True)

	print("OK test_experimental_frame_cache_reuse_and_invalidation")


def test_experimental_frame_generation_respects_stop_event():
	class CountingAdapter:
		calls = 0

		def generate_model_json(self, prompt, on_token=None, stop_event=None):
			self.calls += 1
			return {"specifications": {}}

		def generate_model_code(self, model_json, on_token=None, stop_event=None):
			return ""

	adapter = CountingAdapter()
	stop_event = threading.Event()
	stop_event.set()
	components, used_ai = validator.generate_experimental_frame_components(
		adapter,
		stop_event=stop_event,
	)

	assert used_ai is False
	assert adapter.calls == 0
	assert components == validator.deterministic_experimental_frame_components()

	print("OK test_experimental_frame_generation_respects_stop_event")


def test_stop_cancels_deep_check_worker():
	work = tempfile.mkdtemp(prefix="validator_stop_")
	try:
		marker = os.path.join(work, "worker_started.txt")
		slow_source = f'''# -*- coding: utf-8 -*-
from DomainInterface import DomainBehavior
import time


class SlowCounter(DomainBehavior):
\tdef __init__(self):
\t\twith open({marker!r}, "w", encoding="utf-8") as stream:
\t\t\tstream.write("started")
\t\ttime.sleep(10)
\t\tDomainBehavior.__init__(self)
\t\tself.initPhase("IDLE", 1.0)

\tdef extTransition(self, *args):
\t\treturn self.getState()

\tdef intTransition(self):
\t\treturn self.getState()

\tdef outputFnc(self):
\t\treturn {{}}

\tdef timeAdvance(self):
\t\treturn self.getSigma()

\tdef finish(self, msg):
\t\tpass
'''
		path = write_model(work, name="SlowCounter", source=slow_source)
		info = model_info(path, label="SlowCounter")

		### With an already-set stop event no worker is launched at all.
		pre_stopped = threading.Event()
		pre_stopped.set()
		pre_results = validator.run_deep_checks(
			[info],
			duration=1.0,
			timeout=60.0,
			use_ai=False,
			stop_event=pre_stopped,
		)
		assert len(pre_results) == 1
		assert pre_results[0]["status"] == "cancelled"
		assert not os.path.exists(marker)

		### A stop event during the simulation terminates the worker process.
		stop_event = threading.Event()
		holder = {}

		def run_checks():
			holder["results"] = validator.run_deep_checks(
				[info],
				duration=1.0,
				timeout=60.0,
				max_workers=1,
				use_ai=False,
				stop_event=stop_event,
			)

		thread = threading.Thread(target=run_checks, daemon=True)
		started = time.time()
		thread.start()

		deadline = started + 10.0
		while not os.path.exists(marker) and time.time() < deadline:
			time.sleep(0.05)

		assert os.path.exists(marker), "The validation worker did not start."
		stop_event.set()
		thread.join(timeout=8.0)

		assert not thread.is_alive(), "The stopped validation worker hung."
		results = holder.get("results")
		assert results is not None
		assert len(results) == 1
		assert results[0]["status"] == "cancelled"
		assert results[0]["success"] is False
		assert time.time() - started < 8.0
	finally:
		shutil.rmtree(work, ignore_errors=True)

	print("OK test_stop_cancels_deep_check_worker")


if __name__ == "__main__":
	print("Running Atomic Model Validator tests...\n")

	test_deterministic_experimental_frame_components()
	test_ai_generation_and_fallback()
	test_build_experimental_frame_structure()
	test_deep_check_reports_simulation_log()
	test_deep_check_reports_invalid_source()
	test_parallel_deep_checks()
	test_experimental_frame_cache_reuse_and_invalidation()
	test_experimental_frame_generation_respects_stop_event()
	test_stop_cancels_deep_check_worker()

	print("\nAll tests passed!")
