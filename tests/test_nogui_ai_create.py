# -*- coding: utf-8 -*-  # noqa: UP009

"""Headless tests for the ``devsimpy-nogui.py -ai_create`` command.

These tests do not use wxPython: a local fake HTTP server mimics the selected
AI provider and the CLI is executed in a temporary working directory.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import zipfile

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(TESTS_DIR)
SCRIPT = os.path.join(REPO_DIR, "devsimpy", "devsimpy-nogui.py")

SECRET = "super-secret-test-key"

ATOMIC_JSON = {
	"specifications": {
		"input_port": 0,
		"output_port": 1,
		"model_name": "Ticker",
		"model_type": "Generator",
		"states": [{"name": "IDLE", "time": "INFINITY"}],
		"model_description": "periodic source",
		"initial_state": {"name": "IDLE", "time": "INFINITY"},
		"model_properties": [],
	},
	"init_function": {"description": "constructor", "parameters": ""},
	"ext_transition": {"description": "ignore external", "parameters": ""},
	"int_transition": {"description": "stay idle", "parameters": ""},
	"output_function": {"description": "no output", "parameters": ""},
	"time_advance": {"description": "infinity", "parameters": ""},
}

GENERATED_CHUNKS = {
	"init_function": (
		"from DomainInterface import DomainBehavior\n\n\n"
		"class Ticker(DomainBehavior):\n"
		"\tdef __init__(self):\n"
		'\t\tself.initPhase("IDLE", INFINITY)\n'
	),
	"ext_transition": (
		'@transition("external")\ndef extTransition(self, *args):\n\treturn self.getState()\n'
	),
	"int_transition": (
		'@transition("internal")\ndef intTransition(self):\n\treturn self.getState()\n'
	),
	"output_function": ('@handler("output")\ndef outputFnc(self):\n\treturn {}\n'),
	"time_advance": (
		'@handler("time_advance")\ndef timeAdvance(self):\n\treturn self.getSigma()\n'
	),
}


def start_fake_server(responder):
	"""Start a local OpenAI-compatible server and return its URL."""
	requests = []

	class Handler(BaseHTTPRequestHandler):
		def log_message(self, *args):
			pass

		def _send(self, payload):
			data = json.dumps(payload).encode("utf-8")
			self.send_response(200)
			self.send_header("Content-Type", "application/json")
			self.send_header("Content-Length", str(len(data)))
			self.end_headers()
			self.wfile.write(data)

		def do_GET(self):
			if self.path.endswith("/models"):
				self._send({"data": [{"id": "fake-model"}]})
			else:
				self.send_error(404)

		def do_POST(self):
			length = int(self.headers.get("Content-Length", "0"))
			body = json.loads(self.rfile.read(length).decode("utf-8"))
			messages = body.get("messages", [])
			requests.append(messages)
			content = responder(messages)
			self._send(
				{
					"choices": [
						{
							"message": {
								"role": "assistant",
								"content": content,
							}
						}
					]
				}
			)

	server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
	thread = threading.Thread(target=server.serve_forever, daemon=True)
	thread.start()

	return server, f"http://127.0.0.1:{server.server_address[1]}/v1", requests


def run_cli(cwd, *arguments, timeout=180):
	"""Run devsimpy-nogui.py in ``cwd`` and return the completed process."""
	return subprocess.run(
		[sys.executable, SCRIPT, *arguments],
		cwd=cwd,
		capture_output=True,
		text=True,
		timeout=timeout,
		check=False,
	)


def ai_arguments(url, *extra):
	return [
		"-ai_provider",
		"ChatGPT",
		"-ai_model",
		"fake-model",
		"-ai_api_url",
		url,
		"-ai_api_key",
		SECRET,
		*extra,
	]


def simple_structure():
	return json.dumps(
		{
			"name": "traffic",
			"description": "single ticker",
			"inputs": 0,
			"outputs": 0,
			"submodels": [
				{
					"label": "Ticker",
					"generate": "stub",
					"behavior": "periodic source",
					"inputs": 0,
					"outputs": 1,
				}
			],
			"connections": [],
		}
	)


def system_structure():
	return json.dumps(
		{
			"name": "traffic",
			"description": "source to sink system",
			"inputs": 0,
			"outputs": 0,
			"submodels": [
				{
					"label": "Source",
					"generate": "behavior",
					"behavior": "periodic source",
					"inputs": 0,
					"outputs": 1,
				},
				{
					"label": "Sink",
					"generate": "behavior",
					"behavior": "collects values",
					"inputs": 1,
					"outputs": 1,
				},
			],
			"connections": [
				{
					"source": "Source",
					"source_port": 0,
					"target": "Sink",
					"target_port": 0,
				},
			],
		}
	)


def full_responder(messages):
	last = messages[-1]["content"] if messages else ""
	full = "\n".join(message.get("content", "") for message in messages)

	if "Generate code for the" in last:
		function_name = last.split("Generate code for the ", 1)[1].split(" function", 1)[0].strip()
		return GENERATED_CHUNKS[function_name]

	if "Create an atomic DEVSimPy model" in full:
		return json.dumps(ATOMIC_JSON)

	return json.dumps(
		{
			"name": "traffic",
			"description": "single ticker",
			"inputs": 0,
			"outputs": 0,
			"submodels": [
				{
					"label": "Ticker",
					"generate": "behavior",
					"behavior": "periodic source",
					"inputs": 0,
					"outputs": 1,
				}
			],
			"connections": [],
		}
	)


def system_full_responder(messages):
	last = messages[-1]["content"] if messages else ""
	full = "\n".join(message.get("content", "") for message in messages)

	if "Generate code for the" in last:
		function_name = last.split("Generate code for the ", 1)[1].split(" function", 1)[0].strip()
		return GENERATED_CHUNKS[function_name]

	if "Create an atomic DEVSimPy model" in full:
		return json.dumps(ATOMIC_JSON)

	return system_structure()


INSPECT_MODEL_SCRIPT = r'''import builtins
import json
import sys

package_dir, model_path, output_path = sys.argv[1:4]

if package_dir not in sys.path:
	sys.path.insert(0, package_dir)

import config

builtins.__dict__.update(config.GLOBAL_SETTINGS)
builtins.__dict__.update(config.USER_SETTINGS)
builtins.GUI_FLAG = False

from Container import Block, ConnectionShape, ContainerBlock, iPort, oPort
from InteractionYAML import YAMLHandler
from plugins import ses_generator

handler = YAMLHandler(model_path)
diagram = handler.getDiagram()
root_shapes = list(diagram.GetShapeList() or [])
container = next(
	(shape for shape in root_shapes if isinstance(shape, ContainerBlock)),
	None,
)

if container is not None:
	root_shapes = list(container.GetShapeList() or [])

labels = []
ports = {}
connections = []

for shape in root_shapes:
	if isinstance(shape, ConnectionShape):
		source_shape, source_port = shape.getInput()
		target_shape, target_port = shape.getOutput()
		connections.append(
			[
				str(source_shape.label),
				int(source_port),
				str(target_shape.label),
				int(target_port),
			]
		)
	elif isinstance(shape, Block) and not isinstance(
		shape, (iPort, oPort, ContainerBlock)
	):
		label = str(shape.label)
		labels.append(label)
		ports[label] = [int(shape.input), int(shape.output)]

result = {
	"valid": bool(getattr(handler, "filename_is_valid", False)),
	"labels": sorted(labels),
	"ports": ports,
	"connections": sorted(connections),
	"ef_errors": ses_generator.diagram_experimental_frame_wiring_errors(diagram),
}

with open(output_path, "w", encoding="utf-8") as stream:
	json.dump(result, stream)
'''


def inspect_generated_model(model_path):
	temp_dir = tempfile.mkdtemp()

	try:
		script_path = os.path.join(temp_dir, "inspect_model.py")
		result_path = os.path.join(temp_dir, "inspection.json")

		with open(script_path, "w", encoding="utf-8") as stream:
			stream.write(INSPECT_MODEL_SCRIPT)

		result = subprocess.run(
			[
				sys.executable,
				script_path,
				os.path.join(REPO_DIR, "devsimpy"),
				model_path,
				result_path,
			],
			cwd=REPO_DIR,
			capture_output=True,
			text=True,
			timeout=120,
			check=False,
		)
		assert result.returncode == 0, result.stderr

		with open(result_path, "r", encoding="utf-8") as stream:
			return json.load(stream)
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)


def test_cli_validation():
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			"-ai_provider",
			"ChatGPT",
			"-ai_model",
			"fake-model",
			"-ai_api_key",
			SECRET,
			"-ai_create",
			"a traffic light",
			"-ai_structure_only",
			"-ai_test",
		)
		assert result.returncode != 0
		assert "-ai_test cannot be used with -ai_structure_only" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))

		result = run_cli(temp_dir, "traffic.dsp", "-ai_create", "   ")
		assert result.returncode != 0
		assert "non-empty prompt" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))

		result = run_cli(
			temp_dir,
			"traffic.txt",
			"-ai_provider",
			"ChatGPT",
			"-ai_model",
			"fake-model",
			"-ai_api_key",
			SECRET,
			"-ai_create",
			"a traffic light",
		)
		assert result.returncode != 0
		assert ".dsp" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "traffic.txt"))

		result = run_cli(
			temp_dir,
			"traffic.dsp",
			"-ai_provider",
			"ChatGPT",
			"-ai_model",
			"fake-model",
			"-ai_api_key",
			SECRET,
			"-ai_structure_only",
		)
		assert result.returncode != 0
		assert "-ai_create" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))

		result = run_cli(
			temp_dir,
			"traffic.dsp",
			"-ai_provider",
			"ChatGPT",
			"-ai_model",
			"fake-model",
			"-ai_api_key",
			SECRET,
			"-with_ef",
		)
		assert result.returncode != 0
		assert "-with_ef requires -ai_create" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))

		result = run_cli(
			temp_dir,
			"traffic.json",
			"-ai_provider",
			"ChatGPT",
			"-ai_model",
			"fake-model",
			"-ai_api_key",
			SECRET,
			"-ai_create_ses",
			"a traffic light",
			"-with_ef",
		)
		assert result.returncode != 0
		assert "-with_ef cannot be used with -ai_create_ses" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_cli_validation")


def test_structure_only_generation_and_overwrite():
	server, url, requests = start_fake_server(
		lambda messages: json.dumps(
			{
				"name": "traffic",
				"description": "single ticker",
				"inputs": 0,
				"outputs": 0,
				"submodels": [
					{
						"label": "Ticker",
						"generate": "behavior",
						"behavior": "periodic source",
						"code": "class ShouldNotBeUsed:\n\tpass\n",
						"inputs": 0,
						"outputs": 1,
					}
				],
				"connections": [],
			}
		)
	)
	temp_dir = tempfile.mkdtemp()

	try:
		for attempt in range(2):
			result = run_cli(
				temp_dir,
				"traffic.dsp",
				*ai_arguments(
					url,
					"-ai_create",
					f"generate traffic model {attempt}",
					"-ai_structure_only",
				),
			)
			assert result.returncode == 0, result.stderr
			assert "AI provider: ChatGPT" in result.stdout
			assert "AI model: fake-model" in result.stdout
			assert "Generated model:" in result.stdout

		assert len(requests) == 2

		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		expected = [
			os.path.join(run_dir, "traffic.dsp"),
			os.path.join(run_dir, "traffic.cmd"),
			os.path.join(run_dir, "traffic_Ticker.amd"),
			os.path.join(run_dir, "log.md"),
		]

		for path in expected:
			assert os.path.exists(path), path

		with zipfile.ZipFile(expected[2]) as archive:
			python_entries = [name for name in archive.namelist() if name.endswith(".py")]
			assert len(python_entries) == 1
			code = archive.read(python_entries[0]).decode("utf-8")
			assert "ShouldNotBeUsed" not in code
			assert "Empty atomic model generated" in code

		inspection = inspect_generated_model(os.path.join(run_dir, "traffic.dsp"))
		assert inspection["valid"] is True
		assert any(
			"Experimental Frame Generator" in error
			for error in inspection["ef_errors"]
		)

		with open(expected[3], "r", encoding="utf-8") as log_file:
			trace = log_file.read()

		assert "AI provider: ChatGPT" in trace
		assert "AI model: fake-model" in trace
		assert "generate traffic model 1" in trace
		assert "Structure only" in trace
		assert "Generation failed" not in trace
		assert SECRET not in trace
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_structure_only_generation_and_overwrite")


def test_structure_only_grows_declared_ports():
	structure = {
		"name": "traffic",
		"description": "ports grow to fit connections",
		"inputs": 0,
		"outputs": 0,
		"submodels": [
			{
				"label": "Source",
				"generate": "behavior",
				"behavior": "periodic source",
				"inputs": 0,
				"outputs": 1,
			},
			{
				"label": "Sink",
				"generate": "behavior",
				"behavior": "counter",
				"inputs": 1,
				"outputs": 1,
			},
		],
		"connections": [
			{
				"source": "Source",
				"source_port": 0,
				"target": "Sink",
				"target_port": 1,
			},
			{
				"source": "Sink",
				"source_port": 1,
				"target": "__output__",
				"target_port": 1,
			},
		],
	}
	server, url, _requests = start_fake_server(lambda messages: json.dumps(structure))
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"generate traffic model",
				"-ai_structure_only",
			),
		)
		assert result.returncode == 0, result.stderr

		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		with open(os.path.join(run_dir, "log.md"), "r", encoding="utf-8") as log_file:
			trace = log_file.read()

		assert "Structure validated: 2 submodel(s), 2 connection(s)." in trace
		assert "Generation failed" not in trace
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_structure_only_grows_declared_ports")


def test_with_ef_structure_only_generation():
	server, url, requests = start_fake_server(lambda messages: system_structure())
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"a source sink system",
				"-with_ef",
				"-ai_structure_only",
			),
		)
		assert result.returncode == 0, result.stderr
		assert "Generated model:" in result.stdout
		assert len(requests) == 1

		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		dsp_path = os.path.join(run_dir, "traffic.dsp")
		expected = [
			dsp_path,
			os.path.join(run_dir, "traffic.cmd"),
			os.path.join(run_dir, "traffic_Source.amd"),
			os.path.join(run_dir, "traffic_Sink.amd"),
			os.path.join(run_dir, "traffic_Generator.amd"),
			os.path.join(run_dir, "traffic_Acceptor.amd"),
			os.path.join(run_dir, "traffic_Transducer.amd"),
			os.path.join(run_dir, "log.md"),
		]

		for path in expected:
			assert os.path.exists(path), path

		structure_request = "\n".join(
			message.get("content", "") for message in requests[0]
		)
		assert "Experimental Frame (EF)" in structure_request

		with open(expected[-1], "r", encoding="utf-8") as log_file:
			trace = log_file.read()

		assert "Experimental Frame: included (-with_ef)" in trace
		assert (
			"Experimental Frame wiring verified: Generator -> system inputs, "
			"system outputs -> Acceptor, Generator/Acceptor -> Transducer."
		) in trace
		assert "Structure validated: 5 submodel(s), 6 connection(s)." in trace
		assert "Generation failed" not in trace
		assert SECRET not in trace

		inspection = inspect_generated_model(dsp_path)
		assert inspection["valid"] is True
		assert inspection["labels"] == sorted(
			["Source", "Sink", "Generator", "Acceptor", "Transducer"]
		)
		assert inspection["ports"]["Generator"] == [1, 1]
		assert inspection["ports"]["Acceptor"] == [1, 1]
		assert inspection["ports"]["Transducer"] == [2, 1]
		assert inspection["ef_errors"] == []

		connections = {tuple(item) for item in inspection["connections"]}
		expected_connections = {
			("Source", 0, "Sink", 0),
			("Source", 0, "Acceptor", 0),
			("Sink", 0, "Acceptor", 0),
			("Generator", 0, "Sink", 0),
			("Generator", 0, "Transducer", 0),
			("Acceptor", 0, "Transducer", 1),
		}

		assert expected_connections <= connections
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_with_ef_structure_only_generation")


def test_explicit_output_directory():
	server, url, _requests = start_fake_server(lambda messages: simple_structure())
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(
			temp_dir,
			os.path.join("custom", "path", "traffic.dsp"),
			*ai_arguments(
				url,
				"-ai_create",
				"generate traffic model",
			),
		)
		assert result.returncode == 0, result.stderr

		run_dir = os.path.join(temp_dir, "custom", "path")
		for name in (
			"traffic.dsp",
			"traffic.cmd",
			"traffic_Ticker.amd",
			"log.md",
		):
			assert os.path.exists(os.path.join(run_dir, name)), name

		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_explicit_output_directory")


def test_full_generation_and_ai_test():
	server, url, requests = start_fake_server(full_responder)
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"a traffic light generator",
				"-ai_test",
				"4",
				"-kernel",
				"PyDEVS",
				"-name",
				"ai_run",
				"-with_progress",
			),
		)
		assert result.returncode == 0, result.stderr
		assert "Generated model:" in result.stdout
		assert "Progress:" in result.stdout

		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		amd_path = os.path.join(run_dir, "traffic_Ticker.amd")

		with zipfile.ZipFile(amd_path) as archive:
			python_entries = [name for name in archive.namelist() if name.endswith(".py")]
			code = archive.read(python_entries[0]).decode("utf-8")
			assert "class Ticker(DomainBehavior)" in code
			assert "DomainBehavior.__init__(self)" in code
			assert "Empty atomic model generated" not in code

		with open(os.path.join(run_dir, "log.md"), "r", encoding="utf-8") as log_file:
			trace = log_file.read()

		assert "Mode: full generation" in trace
		assert "Atomic model 'Ticker' generated." in trace
		assert "Test simulation started: time=4, kernel=PyDEVS, name=ai_run" in trace
		assert "Test simulation completed." in trace
		assert SECRET not in trace
		assert len(requests) >= 7
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_full_generation_and_ai_test")


def test_ai_test_verifies_experimental_frame():
	server, url, _requests = start_fake_server(system_full_responder)
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"a source sink system",
				"-with_ef",
				"-ai_test",
				"4",
				"-kernel",
				"PyDEVS",
				"-name",
				"ef_run",
			),
		)
		assert result.returncode == 0, result.stderr
		assert "Generated model:" in result.stdout

		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		dsp_path = os.path.join(run_dir, "traffic.dsp")
		log_path = os.path.join(run_dir, "log.md")

		assert os.path.exists(dsp_path)
		assert os.path.exists(log_path)

		with open(log_path, "r", encoding="utf-8") as log_file:
			trace = log_file.read()

		assert "Experimental Frame: included (-with_ef)" in trace
		assert "Experimental Frame analysis verified in the generated model." in trace
		assert "Test simulation completed." in trace
		assert "Test simulation failed" not in trace
		assert SECRET not in trace

		inspection = inspect_generated_model(dsp_path)
		assert inspection["valid"] is True
		assert inspection["ef_errors"] == []
		assert set(inspection["labels"]) == {
			"Source",
			"Sink",
			"Generator",
			"Acceptor",
			"Transducer",
		}

		connections = {tuple(item) for item in inspection["connections"]}
		assert ("Generator", 0, "Sink", 0) in connections
		assert ("Source", 0, "Acceptor", 0) in connections
		assert ("Sink", 0, "Acceptor", 0) in connections
		assert ("Generator", 0, "Transducer", 0) in connections
		assert ("Acceptor", 0, "Transducer", 1) in connections
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_ai_test_verifies_experimental_frame")


def test_ai_test_reports_simulation_error():
	def broken_responder(messages):
		last = messages[-1]["content"] if messages else ""
		full = "\n".join(message.get("content", "") for message in messages)

		if "Generate code for the" in last:
			function_name = last.split("Generate code for the ", 1)[1].split(" function", 1)[0].strip()
			if function_name == "init_function":
				return (
					"from DomainInterface import DomainBehavior\n\n\n"
					"class Ticker(DomainBehavior):\n"
					"\tdef __init__(self):\n"
					'\t\tself.initPhase("IDLE", 1.0)\n'
				)
			if function_name == "time_advance":
				return (
					'@handler("time_advance")\n'
					"def timeAdvance(self):\n"
					'\treturn 1 + "x"\n'
				)
			return GENERATED_CHUNKS[function_name]

		if "Create an atomic DEVSimPy model" in full:
			return json.dumps(ATOMIC_JSON)

		return json.dumps(
			{
				"name": "traffic",
				"description": "broken generator",
				"inputs": 0,
				"outputs": 0,
				"submodels": [
					{
						"label": "Ticker",
						"generate": "behavior",
						"behavior": "periodic source",
						"inputs": 0,
						"outputs": 1,
					}
				],
				"connections": [],
			}
		)

	server, url, _requests = start_fake_server(broken_responder)
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"a broken generator",
				"-ai_test",
				"4",
				"-kernel",
				"PyDEVS",
			),
		)
		assert result.returncode != 0
		assert "Test simulation failed" in result.stderr
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_ai_test_reports_simulation_error")


def test_preflight_failure_leaves_no_dsp():
	temp_dir = tempfile.mkdtemp()

	with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
		sock.bind(("127.0.0.1", 0))
		port = sock.getsockname()[1]

	url = f"http://127.0.0.1:{port}/v1"

	try:
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			*ai_arguments(url, "-ai_create", "a traffic light generator"),
		)
		assert result.returncode != 0
		assert "AI preflight failed" in result.stderr

		dsp_files = []
		for root, _dirs, files in os.walk(temp_dir):
			dsp_files.extend(os.path.join(root, name) for name in files if name.endswith(".dsp"))

		assert dsp_files == []
		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		log_path = os.path.join(run_dir, "log.md")
		assert os.path.exists(log_path)

		with open(log_path, "r", encoding="utf-8") as log_file:
			trace = log_file.read()

		assert "AI preflight failed" in trace
		assert SECRET not in trace

		### A missing API key must fail clearly before any request.
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			"-ai_provider",
			"ChatGPT",
			"-ai_model",
			"fake-model",
			"-ai_api_url",
			url,
			"-ai_api_key",
			"",
			"-ai_create",
			"a traffic light generator",
		)
		assert result.returncode != 0
		assert "API key" in result.stderr
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_preflight_failure_leaves_no_dsp")


def test_ai_management_flags_unchanged():
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(temp_dir, "-ai_providers")
		assert result.returncode == 0, result.stderr
		providers = json.loads(result.stdout)
		assert "ChatGPT" in providers
		assert "Ollama" in providers
		assert "LM Studio" in providers
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_ai_management_flags_unchanged")


if __name__ == "__main__":
	print("Running devsimpy-nogui AI generation tests...\n")

	test_cli_validation()
	test_structure_only_generation_and_overwrite()
	test_structure_only_grows_declared_ports()
	test_with_ef_structure_only_generation()
	test_explicit_output_directory()
	test_full_generation_and_ai_test()
	test_ai_test_verifies_experimental_frame()
	test_ai_test_reports_simulation_error()
	test_preflight_failure_leaves_no_dsp()
	test_ai_management_flags_unchanged()

	print("\nAll tests passed!")
