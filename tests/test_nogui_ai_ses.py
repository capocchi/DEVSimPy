# -*- coding: utf-8 -*-  # noqa: UP009

"""Headless tests for the ``devsimpy-nogui.py`` AI SES generation options.

The tests run the CLI against a local fake OpenAI-compatible server, so no
network access, wxPython or real AI provider is needed.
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

SECRET = "super-secret-ses-test-key"

SES_JSON = {
	"name": "traffic",
	"description": "traffic light system",
	"aspects": [
		{
			"name": "parts",
			"entities": [
				{
					"name": "Ticker",
					"description": "periodic source",
					"aspects": [],
					"multi_aspects": [],
					"specializations": [],
				}
			],
		}
	],
	"multi_aspects": [],
	"specializations": [],
}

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

ONTOLOGY_OWL = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
  <owl:Class rdf:about="#TrafficLight">
    <rdfs:label>Traffic Light</rdfs:label>
  </owl:Class>
  <owl:Class rdf:about="#Ticker">
    <rdfs:label>Periodic Ticker</rdfs:label>
  </owl:Class>
</rdf:RDF>
"""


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


def coupled_structure(name="traffic"):
	return json.dumps(
		{
			"name": name,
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


def ses_responder(messages):
	last = messages[-1]["content"] if messages else ""
	full = "\n".join(message.get("content", "") for message in messages)

	if "Generate code for the" in last:
		function_name = last.split("Generate code for the ", 1)[1].split(" function", 1)[0].strip()
		return GENERATED_CHUNKS[function_name]

	if "Create an atomic DEVSimPy model" in full:
		return json.dumps(ATOMIC_JSON)

	if "Design the System Entity Structure" in last:
		return json.dumps(SES_JSON)

	return coupled_structure()


def test_ses_cli_validation():
	temp_dir = tempfile.mkdtemp()

	try:
		result = run_cli(
			temp_dir,
			"traffic.dsp",
			"-ai_create_ses",
			"a traffic light",
		)
		assert result.returncode != 0
		assert ".json" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))

		result = run_cli(temp_dir, "traffic.json", "-ai_create_ses", "   ")
		assert result.returncode != 0
		assert "non-empty prompt" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))

		result = run_cli(
			temp_dir,
			"traffic.json",
			"-ai_create_ses",
			"a traffic light",
			"-ai_test",
		)
		assert result.returncode != 0
		assert "-ai_test" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))

		result = run_cli(
			temp_dir,
			"traffic.json",
			"-ai_create_ses",
			"a traffic light",
			"-ai_create",
			"a traffic light",
		)
		assert result.returncode != 0
		assert "cannot be combined" in result.stderr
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
			"-ai_create",
			"a traffic light",
			"-ai_ses",
			"traffic.ses.json",
			"-ai_ontology",
			"traffic.owl",
		)
		assert result.returncode != 0
		assert "-ai_ses and -ai_ontology" in result.stderr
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
			"-ai_ses",
			"traffic.ses.json",
		)
		assert result.returncode != 0
		assert "-ai_create" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated"))
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_ses_cli_validation")


def test_ses_generation_with_ontology_and_overwrite():
	server, url, requests = start_fake_server(lambda messages: json.dumps(SES_JSON))
	temp_dir = tempfile.mkdtemp()

	try:
		with open(os.path.join(temp_dir, "traffic.owl"), "w", encoding="utf-8") as stream:
			stream.write(ONTOLOGY_OWL)

		for attempt in range(2):
			result = run_cli(
				temp_dir,
				"traffic.ses.json",
				*ai_arguments(
					url,
					"-ai_create_ses",
					f"a traffic light system {attempt}",
					"-ai_ontology",
					"traffic.owl",
				),
			)
			assert result.returncode == 0, result.stderr
			assert "AI provider: ChatGPT" in result.stdout
			assert "AI model: fake-model" in result.stdout
			assert "Generated SES:" in result.stdout

		assert len(requests) == 2

		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		ses_path = os.path.join(run_dir, "traffic.ses.json")
		log_path = os.path.join(run_dir, "log.md")

		assert os.path.exists(ses_path)
		assert os.path.exists(log_path)
		assert not os.path.exists(os.path.join(run_dir, "traffic.dsp"))

		with open(ses_path, encoding="utf-8") as stream:
			ses = json.load(stream)

		assert ses["name"] == "traffic"
		assert ses["aspects"][0]["entities"][0]["name"] == "Ticker"

		ses_prompt = "\n".join(message.get("content", "") for message in requests[-1])
		assert "Design the System Entity Structure" in ses_prompt
		assert "TrafficLight" in ses_prompt
		assert "a traffic light system 1" in ses_prompt

		with open(log_path, encoding="utf-8") as stream:
			trace = stream.read()

		assert "AI provider: ChatGPT" in trace
		assert "AI model: fake-model" in trace
		assert "Ontology extracted: traffic.owl" in trace
		assert "a traffic light system 1" in trace
		assert "a traffic light system 0" not in trace
		assert "SES generated:" in trace
		assert "Generation failed" not in trace
		assert SECRET not in trace
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_ses_generation_with_ontology_and_overwrite")


def test_coupled_generation_from_ontology_and_ses():
	server, url, requests = start_fake_server(ses_responder)
	temp_dir = tempfile.mkdtemp()

	try:
		with open(os.path.join(temp_dir, "traffic.owl"), "w", encoding="utf-8") as stream:
			stream.write(ONTOLOGY_OWL)

		result = run_cli(
			temp_dir,
			"traffic.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"a traffic light generator",
				"-ai_ontology",
				"traffic.owl",
				"-ai_test",
				"4",
				"-kernel",
				"PyDEVS",
				"-name",
				"ses_run",
				"-with_progress",
			),
		)
		assert result.returncode == 0, result.stderr
		assert "Generated model:" in result.stdout
		assert "Progress:" in result.stdout

		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		expected = [
			os.path.join(run_dir, "traffic.dsp"),
			os.path.join(run_dir, "traffic.cmd"),
			os.path.join(run_dir, "traffic_Ticker.amd"),
			os.path.join(run_dir, "traffic.ses.json"),
			os.path.join(run_dir, "log.md"),
		]

		for path in expected:
			assert os.path.exists(path), path

		### The ontology was sent when the SES was generated.
		ses_request = [
			messages
			for messages in requests
			if "Design the System Entity Structure"
			in "\n".join(message.get("content", "") for message in messages)
		]
		assert len(ses_request) == 1
		ses_prompt = "\n".join(message.get("content", "") for message in ses_request[0])
		assert "TrafficLight" in ses_prompt
		assert "a traffic light generator" in ses_prompt

		### The coupled model request received the generated SES.
		coupled_request = [
			messages
			for messages in requests
			if "pruned instance of the System Entity Structure"
			in "\n".join(message.get("content", "") for message in messages)
		]
		assert len(coupled_request) == 1
		coupled_prompt = "\n".join(
			message.get("content", "") for message in coupled_request[0]
		)
		assert '"Ticker"' in coupled_prompt
		assert "a traffic light generator" in coupled_prompt

		with zipfile.ZipFile(expected[1]) as archive:
			names = archive.namelist()
			assert "ses.json" in names
			payload = json.loads(archive.read("ses.json").decode("utf-8"))

		assert payload["ses"]["name"] == "traffic"
		assert payload["structure"]["submodels"][0]["label"] == "Ticker"
		assert payload["prompt"] == "a traffic light generator"
		assert payload["ontology"]["path"] == "traffic.owl"
		assert "TrafficLight" in payload["ontology"]["text"]

		with open(expected[4], encoding="utf-8") as stream:
			trace = stream.read()

		assert "Ontology extracted: traffic.owl" in trace
		assert "Generating System Entity Structure from the ontology..." in trace
		assert "SES stored in the coupled model archive (ses.json)." in trace
		assert "Test simulation completed." in trace
		assert "Generation failed" not in trace
		assert SECRET not in trace
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_coupled_generation_from_ontology_and_ses")


def test_coupled_generation_reuses_ses_file_and_archive():
	server, url, requests = start_fake_server(ses_responder)
	temp_dir = tempfile.mkdtemp()

	try:
		ses_path = os.path.join(temp_dir, "available.ses.json")
		with open(ses_path, "w", encoding="utf-8") as stream:
			json.dump(SES_JSON, stream, indent=2)

		result = run_cli(
			temp_dir,
			"reused.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"reuse the available SES",
				"-ai_ses",
				ses_path,
			),
		)
		assert result.returncode == 0, result.stderr

		run_dir = os.path.join(temp_dir, "ai_generated", "reused")
		dsp_path = os.path.join(run_dir, "reused.dsp")
		cmd_path = os.path.join(run_dir, "reused.cmd")
		copy_path = os.path.join(run_dir, "reused.ses.json")

		assert os.path.exists(dsp_path)
		assert os.path.exists(cmd_path)
		assert os.path.exists(copy_path)

		coupled_prompt = "\n".join(
			message.get("content", "") for message in requests[0]
		)
		assert "pruned instance of the System Entity Structure" in coupled_prompt
		assert '"Ticker"' in coupled_prompt
		assert "reuse the available SES" in coupled_prompt

		with zipfile.ZipFile(cmd_path) as archive:
			assert "ses.json" in archive.namelist()
			payload = json.loads(archive.read("ses.json").decode("utf-8"))

		assert payload["ses"]["name"] == "traffic"
		assert payload["prompt"] == "reuse the available SES"

		### The generated .cmd archive is itself a valid SES source.
		requests.clear()
		result = run_cli(
			temp_dir,
			os.path.join("custom", "from_archive.dsp"),
			*ai_arguments(
				url,
				"-ai_create",
				"reuse the SES from the archive",
				"-ai_ses",
				cmd_path,
				"-ai_structure_only",
			),
		)
		assert result.returncode == 0, result.stderr

		archive_prompt = "\n".join(
			message.get("content", "") for message in requests[0]
		)
		assert "pruned instance of the System Entity Structure" in archive_prompt
		assert '"Ticker"' in archive_prompt
		assert "reuse the SES from the archive" in archive_prompt

		archive_run_dir = os.path.join(temp_dir, "custom")
		for name in (
			"from_archive.dsp",
			"from_archive.cmd",
			"from_archive_Ticker.amd",
			"from_archive.ses.json",
			"log.md",
		):
			assert os.path.exists(os.path.join(archive_run_dir, name)), name

		with zipfile.ZipFile(os.path.join(archive_run_dir, "from_archive.cmd")) as archive:
			payload = json.loads(archive.read("ses.json").decode("utf-8"))

		assert payload["ses"]["name"] == "traffic"
		assert payload["prompt"] == "reuse the SES from the archive"
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_coupled_generation_reuses_ses_file_and_archive")


def test_coupled_generation_with_experimental_frame_from_ontology():
	server, url, requests = start_fake_server(ses_responder)
	temp_dir = tempfile.mkdtemp()

	try:
		with open(os.path.join(temp_dir, "traffic.owl"), "w", encoding="utf-8") as stream:
			stream.write(ONTOLOGY_OWL)

		result = run_cli(
			temp_dir,
			"traffic.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"a traffic light generator",
				"-ai_ontology",
				"traffic.owl",
				"-with_ef",
				"-ai_structure_only",
			),
		)
		assert result.returncode == 0, result.stderr
		assert "Generated model:" in result.stdout

		run_dir = os.path.join(temp_dir, "ai_generated", "traffic")
		for name in (
			"traffic.dsp",
			"traffic.cmd",
			"traffic_Ticker.amd",
			"traffic_Generator.amd",
			"traffic_Acceptor.amd",
			"traffic_Transducer.amd",
			"traffic.ses.json",
			"log.md",
		):
			assert os.path.exists(os.path.join(run_dir, name)), name

		ses_request = [
			messages
			for messages in requests
			if "Design the System Entity Structure"
			in "\n".join(message.get("content", "") for message in messages)
		]
		assert len(ses_request) == 1
		ses_prompt = "\n".join(
			message.get("content", "") for message in ses_request[0]
		)
		assert "ExperimentalFrame" in ses_prompt

		with zipfile.ZipFile(os.path.join(run_dir, "traffic.cmd")) as archive:
			payload = json.loads(archive.read("ses.json").decode("utf-8"))

		assert payload["experimental_frame"] is True
		structure = payload["structure"]
		labels = {entry["label"] for entry in structure["submodels"]}
		assert labels == {"Ticker", "Generator", "Acceptor", "Transducer"}

		connections = {
			(
				connection["source"],
				connection["source_port"],
				connection["target"],
				connection["target_port"],
			)
			for connection in structure["connections"]
		}
		assert {
			("Ticker", 0, "Acceptor", 0),
			("Generator", 0, "Transducer", 0),
			("Acceptor", 0, "Transducer", 1),
		} <= connections

		with open(os.path.join(run_dir, "log.md"), encoding="utf-8") as stream:
			trace = stream.read()

		assert "Experimental Frame included in the generated SES." in trace
		assert "Experimental Frame wiring added:" in trace
		assert "Experimental Frame wiring verified:" in trace
		assert "Structure validated: 4 submodel(s), 3 connection(s)." in trace
		assert "Generation failed" not in trace
		assert SECRET not in trace
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_coupled_generation_with_experimental_frame_from_ontology")


def test_invalid_ses_and_ontology_failures():
	server, url, requests = start_fake_server(
		lambda messages: json.dumps(
			{
				"name": "Broken",
				"aspects": [{"name": "parts", "entities": []}],
			}
		)
	)
	temp_dir = tempfile.mkdtemp()

	try:
		### An ontology file must exist and be non-empty.
		result = run_cli(
			temp_dir,
			"missing.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"a traffic light",
				"-ai_ontology",
				"does_not_exist.owl",
			),
		)
		assert result.returncode != 0
		assert "does not exist" in result.stderr
		assert not os.path.exists(os.path.join(temp_dir, "ai_generated", "missing", "missing.dsp"))

		empty_ontology = os.path.join(temp_dir, "empty.owl")
		with open(empty_ontology, "w", encoding="utf-8") as stream:
			stream.write("   \n")

		result = run_cli(
			temp_dir,
			"missing.ses.json",
			*ai_arguments(
				url,
				"-ai_create_ses",
				"a traffic light",
				"-ai_ontology",
				"empty.owl",
			),
		)
		assert result.returncode != 0
		assert "is empty" in result.stderr
		assert not os.path.exists(
			os.path.join(temp_dir, "ai_generated", "missing", "missing.ses.json")
		)

		### An AI answer that stays invalid after the repair round is rejected.
		result = run_cli(
			temp_dir,
			"broken.ses.json",
			*ai_arguments(url, "-ai_create_ses", "a broken model"),
		)
		assert result.returncode != 0
		assert "AI SES generation failed" in result.stderr
		assert SECRET not in result.stderr
		assert len(requests) == 2
		assert not os.path.exists(
			os.path.join(temp_dir, "ai_generated", "broken", "broken.ses.json")
		)

		log_path = os.path.join(temp_dir, "ai_generated", "broken", "log.md")
		assert os.path.exists(log_path)
		with open(log_path, encoding="utf-8") as stream:
			trace = stream.read()
		assert "Generation failed:" in trace
		assert SECRET not in trace

		### An invalid SES file is rejected before any model is written.
		invalid_path = os.path.join(temp_dir, "invalid.ses.json")
		with open(invalid_path, "w", encoding="utf-8") as stream:
			json.dump({"ses": {"name": "Broken", "aspects": [{"entities": []}]}}, stream)

		requests.clear()
		result = run_cli(
			temp_dir,
			"from_invalid.dsp",
			*ai_arguments(
				url,
				"-ai_create",
				"a traffic light",
				"-ai_ses",
				invalid_path,
			),
		)
		assert result.returncode != 0
		assert "invalid" in result.stderr
		assert requests == []
		assert not os.path.exists(
			os.path.join(temp_dir, "ai_generated", "from_invalid", "from_invalid.dsp")
		)
	finally:
		server.shutdown()
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_invalid_ses_and_ontology_failures")


def test_ses_preflight_failure_creates_no_ses_file():
	temp_dir = tempfile.mkdtemp()

	with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
		sock.bind(("127.0.0.1", 0))
		port = sock.getsockname()[1]

	url = f"http://127.0.0.1:{port}/v1"

	try:
		result = run_cli(
			temp_dir,
			"traffic.ses.json",
			*ai_arguments(url, "-ai_create_ses", "a traffic light"),
		)
		assert result.returncode != 0
		assert "AI preflight failed" in result.stderr

		ses_files = []
		for root, _dirs, files in os.walk(temp_dir):
			ses_files.extend(os.path.join(root, name) for name in files if name.endswith(".json"))

		assert ses_files == []

		log_path = os.path.join(temp_dir, "ai_generated", "traffic", "log.md")
		assert os.path.exists(log_path)
		with open(log_path, encoding="utf-8") as stream:
			trace = stream.read()

		assert "AI preflight failed" in trace
		assert SECRET not in trace
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)

	print("OK test_ses_preflight_failure_creates_no_ses_file")


if __name__ == "__main__":
	print("Running devsimpy-nogui AI SES generation tests...\n")

	test_ses_cli_validation()
	test_ses_generation_with_ontology_and_overwrite()
	test_coupled_generation_from_ontology_and_ses()
	test_coupled_generation_reuses_ses_file_and_archive()
	test_coupled_generation_with_experimental_frame_from_ontology()
	test_invalid_ses_and_ontology_failures()
	test_ses_preflight_failure_creates_no_ses_file()

	print("\nAll tests passed!")
