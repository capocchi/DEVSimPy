# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# test_lmstudioadapter.py --- Tests for the LM Studio AI adapter.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  14/11/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

"""Pure (non-GUI) tests for ``LMStudioDevsAdapter``.

They run without an LM Studio server: the OpenAI client is replaced by a fake
that records the request payload and returns a canned answer.

Run with:
    python tests/test_lmstudioadapter.py
"""

import json
import os
import sys

### Paths ---------------------------------------------------------------
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(os.path.dirname(TESTS_DIR), "devsimpy")

if PACKAGE_DIR not in sys.path:
	sys.path.append(PACKAGE_DIR)

### ApplicationController sets sys.path and the builtins used by DEVSimPy.
from ApplicationController import TestApp  # noqa: F401

from AIAdapter import AIRequestError, AtomicModel, LMStudioDevsAdapter


### Helpers -------------------------------------------------------------
def sample_payload():
	"""Return a valid ``AtomicModel`` JSON document."""
	return AtomicModel(
		specifications={
			"input_port": 0,
			"output_port": 1,
			"model_name": "Gen",
			"model_type": "Generator",
			"states": [{"name": "active", "time": "active"}],
			"model_description": "Generator emitting a job every second.",
			"initial_state": {"name": "active", "time": "active"},
			"model_properties": [],
		},
		init_function={"description": "", "parameters": ""},
		ext_transition={"description": "", "parameters": ""},
		int_transition={"description": "", "parameters": ""},
		output_function={"description": "", "parameters": ""},
		time_advance={"description": "", "parameters": ""},
	).model_dump_json()


class FakeMessage:
	def __init__(self, content=None, reasoning_content=None):
		self.content = content
		self.reasoning_content = reasoning_content
		self.model_extra = {}


class FakeChoice:
	def __init__(self, message):
		self.message = message


class FakeResponse:
	def __init__(self, content=None, reasoning_content=None):
		self.choices = [
			FakeChoice(FakeMessage(content, reasoning_content))
		]


class FakeDelta:
	def __init__(self, content=None, reasoning_content=None):
		self.content = content
		self.reasoning_content = reasoning_content
		self.model_extra = {}


class FakeChunk:
	def __init__(self, content=None, reasoning_content=None):
		self.choices = [type("Choice", (), {"delta": FakeDelta(content, reasoning_content)})()]


class FakeCompletions:
	def __init__(self, owner):
		self.owner = owner

	def create(self, **kwargs):
		self.owner.calls.append(kwargs)
		if self.owner.reject_first and len(self.owner.calls) == 1:
			raise RuntimeError("'response_format.type' must be 'json_schema' or 'text'")
		if kwargs.get("stream"):
			return iter(self.owner.chunks)
		return self.owner.response


class FakeClient:
	def __init__(self, response=None, chunks=None, reject_first=False):
		self.response = response
		self.chunks = chunks or []
		self.reject_first = reject_first
		self.calls = []
		self.chat = type("Chat", (), {"completions": FakeCompletions(self)})()


def make_adapter(client):
	adapter = LMStudioDevsAdapter("http://localhost:1234/v1", "qwen3.5-9b")
	adapter.api_client = client
	return adapter


### Tests ---------------------------------------------------------------
def test_request_uses_json_schema():
	payload = sample_payload()
	client = FakeClient(FakeResponse(payload))
	adapter = make_adapter(client)

	result = adapter.generate_model_json("A generator")

	assert result["specifications"]["model_name"] == "Gen"
	response_format = client.calls[0]["response_format"]
	assert response_format["type"] == "json_schema", response_format
	assert response_format["json_schema"]["strict"] is True
	assert response_format["json_schema"]["schema"] == AtomicModel.model_json_schema()
	### LM Studio rejects json_object: make sure it is never sent
	assert "json_object" not in json.dumps(response_format)
	print("OK test_request_uses_json_schema")


def test_fallback_to_text_when_schema_rejected():
	payload = sample_payload()
	client = FakeClient(FakeResponse("```json\n" + payload + "\n```"), reject_first=True)
	adapter = make_adapter(client)

	result = adapter.generate_model_json("A generator")

	assert result["specifications"]["model_name"] == "Gen"
	formats = [call["response_format"]["type"] for call in client.calls]
	assert formats == ["json_schema", "text"], formats
	print("OK test_fallback_to_text_when_schema_rejected")


def test_reasoning_content_is_used_as_fallback():
	payload = sample_payload()
	client = FakeClient(FakeResponse(content=None, reasoning_content=payload))
	adapter = make_adapter(client)

	result = adapter.generate_model_json("A generator")

	assert result["specifications"]["model_name"] == "Gen"
	print("OK test_reasoning_content_is_used_as_fallback")


def test_streamed_reasoning_content_is_used_as_fallback():
	payload = sample_payload()
	chunks = [
		FakeChunk(reasoning_content=payload[: len(payload) // 2]),
		FakeChunk(reasoning_content=payload[len(payload) // 2 :]),
	]
	client = FakeClient(chunks=chunks)
	adapter = make_adapter(client)
	tokens = []

	result = adapter.generate_model_json("A generator", on_token=tokens.append)

	assert result["specifications"]["model_name"] == "Gen"
	assert "".join(tokens) == payload
	print("OK test_streamed_reasoning_content_is_used_as_fallback")


def test_extract_json_text():
	assert LMStudioDevsAdapter._extract_json_text('  {"a": 1}  ') == '{"a": 1}'
	assert LMStudioDevsAdapter._extract_json_text('```\n{"a": 1}\n```') == '{"a": 1}'
	assert LMStudioDevsAdapter._extract_json_text('Thinking...\n{"a": 1}\nDone') == '{"a": 1}'
	assert LMStudioDevsAdapter._extract_json_text("") == ""
	print("OK test_extract_json_text")


def test_generate_model_code_repairs_malformed_chunks():
	"""The assembled code stays valid when the model over-indents its answers."""
	adapter = make_adapter(FakeClient(FakeResponse(sample_payload())))
	answers = iter(
		[
			### fenced answer, indented, preceded by a sentence
			(
				"Here is the code:\n    ```python\n"
				"    from DomainInterface import DomainBehavior\n\n\n"
				"    class Gen(DomainBehavior):\n"
				"    \tdef __init__(self):\n"
				"    \t\tDomainBehavior.__init__(self)\n"
				"    ```"
			),
			### methods already indented by one tab
			"```python\n\tdef intTransition(self):\n\t\treturn self.getState()\n```",
			"```python\n\tdef extTransition(self, *args):\n\t\treturn self.getState()\n```",
			"```python\n\tdef outputFnc(self):\n\t\treturn {}\n```",
			"```python\n\tdef timeAdvance(self):\n\t\treturn self.getSigma()\n```",
		]
	)

	def fake_generate_output(*args, **kwargs):
		return next(answers)

	adapter.generate_output = fake_generate_output

	code = adapter.generate_model_code(
		{
			"specifications": {"model_name": "Gen"},
			"init_function": {"description": "", "parameters": ""},
			"ext_transition": {"description": "", "parameters": ""},
			"int_transition": {"description": "", "parameters": ""},
			"output_function": {"description": "", "parameters": ""},
			"time_advance": {"description": "", "parameters": ""},
		}
	)

	compile(code, "Gen.py", "exec")
	assert "class Gen(DomainBehavior)" in code
	assert "\n\tdef __init__" in code
	assert "\n\tdef outputFnc" in code
	assert "\n\t\tdef " not in code
	print("OK test_generate_model_code_repairs_malformed_chunks")


def test_generate_model_code_handles_full_class_answers():
	"""A model answering every function with the complete class stays valid."""
	adapter = make_adapter(FakeClient())
	model_json = json.loads(sample_payload())
	functions = [
		("__init__", "def __init__(self):\n\tDomainBehavior.__init__(self)"),
		("extTransition", "def extTransition(self, *args):\n\treturn self.getState()"),
		("intTransition", "def intTransition(self):\n\treturn self.getState()"),
		("outputFnc", "def outputFnc(self):\n\treturn {}"),
		("timeAdvance", "def timeAdvance(self):\n\treturn self.getSigma()"),
	]
	answers = []

	for count in range(1, len(functions) + 1):
		methods = "\n".join(
			"\t" + body.replace("\n", "\n\t")
			for _name, body in functions[:count]
		)
		answers.append(
			"from DomainInterface import DomainBehavior\n\n\n"
			"class Gen(DomainBehavior):\n"
			f"{methods}\n"
		)

	iterator = iter(answers)
	adapter.generate_output = lambda *args, **kwargs: next(iterator)

	code = adapter.generate_model_code(model_json)

	compile(code, "Gen.py", "exec")
	assert code.count("class Gen(DomainBehavior):") == 1
	assert "\n\tdef __init__" in code
	assert "\n\tdef extTransition" in code
	assert "\n\tdef timeAdvance" in code
	assert "\n\tclass Gen" not in code
	print("OK test_generate_model_code_handles_full_class_answers")


def test_generate_model_code_handles_indented_import_chunks_and_aliases():
	"""Answers shaped like live LM Studio chunks stay valid and complete."""
	adapter = make_adapter(FakeClient())
	model_json = json.loads(sample_payload())
	answers = iter(
		[
			(
				"\n\nfrom DomainInterface import DomainBehavior\n\n"
				"class Gen(DomainBehavior):\n"
				"    def __init__(self):\n"
				"        super().__init__()\n"
				'        self.initPhase("IDLE", INFINITY)\n'
			),
			(
				"\n\nfrom DomainInterface import DomainBehavior\n\n"
				"\tdef extTransition(self, *args):\n"
				"\t\treturn self.getState()\n"
			),
			(
				"\n\ndef intTransition(self):\n"
				"\treturn self.getState()\n"
			),
			(
				"\n\nfrom DomainInterface.Object import Message\n\n"
				"\tdef outputFunction(self):\n"
				"\t\treturn {}\n"
			),
			(
				"\n\n\t\tdef timeAdvance(self):\n"
				"\t\t\treturn self.getSigma()\n"
			),
		]
	)

	adapter.generate_output = lambda *args, **kwargs: next(answers)

	code = adapter.generate_model_code(model_json)

	compile(code, "Gen.py", "exec")
	assert code.count("class Gen(DomainBehavior):") == 1
	assert "\n\tdef __init__" in code
	assert "\n\tdef extTransition(self, *args):" in code
	assert "\n\tdef intTransition(self):" in code
	assert "\n\tdef outputFnc(self):" in code
	assert "def outputFunction" not in code
	assert "\n\tdef timeAdvance(self):" in code
	print("OK test_generate_model_code_handles_indented_import_chunks_and_aliases")


def test_generate_model_code_retries_missing_method():
	"""A malformed chunk triggers one repair request instead of losing a method."""
	adapter = make_adapter(FakeClient())
	model_json = json.loads(sample_payload())
	answers = iter(
		[
			(
				"from DomainInterface import DomainBehavior\n\n\n"
				"class Gen(DomainBehavior):\n"
				"\tdef __init__(self):\n"
				"\t\tDomainBehavior.__init__(self)\n"
			),
			'@transition("external")',  # incomplete: no method definition
			"\tdef intTransition(self):\n\t\treturn self.getState()",
			"\tdef outputFnc(self):\n\t\treturn {}",
			"\tdef timeAdvance(self):\n\t\treturn self.getSigma()",
			"\tdef extTransition(self, *args):\n\t\treturn self.getState()",
		]
	)

	adapter.generate_output = lambda *args, **kwargs: next(answers)

	code = adapter.generate_model_code(model_json)

	compile(code, "Gen.py", "exec")
	assert "\n\tdef extTransition(self, *args):" in code
	assert code.count("class Gen(DomainBehavior):") == 1
	print("OK test_generate_model_code_retries_missing_method")


def test_validation_error_is_reported():
	client = FakeClient(FakeResponse("not json"))
	adapter = make_adapter(client)

	try:
		adapter.generate_model_json("A generator")
	except AIRequestError as error:
		assert "Validation error" in str(error), error
	else:
		raise AssertionError("AIRequestError was not raised")

	print("OK test_validation_error_is_reported")


def test_file_attachments_supported():
	adapter = make_adapter(FakeClient(FakeResponse(sample_payload())))
	assert adapter.supports_file_attachments() is True
	print("OK test_file_attachments_supported")


def test_atomic_payload_is_normalized_before_validation():
	payload = json.loads(sample_payload())
	del payload["specifications"]["model_description"]
	payload["specifications"]["initial_state"] = "active"
	payload["extTransition"] = "React to incoming messages."
	payload["intTransition"] = {"description": "React to internal events."}
	payload["outputFnc"] = {"description": "Send results."}
	payload["timeAdvance"] = {"description": "Return sigma."}
	del payload["ext_transition"]
	del payload["int_transition"]
	del payload["output_function"]
	del payload["time_advance"]

	client = FakeClient(FakeResponse(json.dumps(payload)))
	adapter = make_adapter(client)
	model_json = adapter.generate_model_json("A generator")

	specifications = model_json["specifications"]
	assert specifications["model_description"] == "Gen atomic DEVSimPy model."
	assert specifications["initial_state"] == {"name": "active", "time": "active"}
	assert model_json["ext_transition"]["description"] == "React to incoming messages."
	assert model_json["output_function"]["description"] == "Send results."
	assert model_json["time_advance"]["description"] == "Return sigma."
	print("OK test_atomic_payload_is_normalized_before_validation")


def test_code_generation_history_is_bounded():
	adapter = make_adapter(FakeClient())
	history = [{"role": "system", "content": "base rules"}]
	for index in range(10):
		history.append(
			{"role": "user", "content": f"user {index} " + "x" * 80}
		)
		history.append(
			{"role": "assistant", "content": f"assistant {index} " + "y" * 80}
		)

	trimmed = adapter._trim_code_history(history, max_chars=600)

	assert trimmed[0] == {"role": "system", "content": "base rules"}
	assert trimmed[-1]["content"].startswith("assistant 9")
	assert "user 0" not in " ".join(
		item["content"] for item in trimmed
	)
	total = sum(len(item["content"]) for item in trimmed)
	assert total <= 600
	assert adapter._trim_code_history(history[:2], max_chars=600) == history[:2]
	print("OK test_code_generation_history_is_bounded")


### Main ----------------------------------------------------------------
if __name__ == "__main__":
	test_request_uses_json_schema()
	test_fallback_to_text_when_schema_rejected()
	test_reasoning_content_is_used_as_fallback()
	test_streamed_reasoning_content_is_used_as_fallback()
	test_extract_json_text()
	test_generate_model_code_repairs_malformed_chunks()
	test_generate_model_code_handles_full_class_answers()
	test_generate_model_code_handles_indented_import_chunks_and_aliases()
	test_generate_model_code_retries_missing_method()
	test_validation_error_is_reported()
	test_file_attachments_supported()
	test_atomic_payload_is_normalized_before_validation()
	test_code_generation_history_is_bounded()

	print("\nAll tests passed!")
