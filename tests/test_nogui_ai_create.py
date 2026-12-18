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
		"\t\tDomainBehavior.__init__(self)\n"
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
	test_explicit_output_directory()
	test_full_generation_and_ai_test()
	test_preflight_failure_leaves_no_dsp()
	test_ai_management_flags_unchanged()

	print("\nAll tests passed!")
