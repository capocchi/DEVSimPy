# -*- coding: utf-8 -*-  # noqa: UP009

"""
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# AiAdapter.py ---
#                    --------------------------------
#                            Copyright (c) 2020
#                    A. Dominici and L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                        last modified: 11/01/24
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# TEST PART - invoque the correspond test file in strored in tests/
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GLOBAL VARIABLES AND FUNCTIONS
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
"""

import ast
import json
import logging
from abc import ABC, abstractmethod
import re
import socket
import subprocess
import textwrap
import builtins

try:
	from ollama import chat
except ImportError:
	pass

import gettext

if getattr(builtins, "GUI_FLAG", True):
	import wx

import os
import sys
import urllib.request
import pathlib

from typing import Literal
from pydantic import BaseModel

from Decorators import cond_decorator
from Decorators import ProgressNotification
from Utilities import check_internet

_ = gettext.gettext

# Configuration de base du logging
logging.basicConfig(level=logging.DEBUG, format="%(asctime)s - %(levelname)s - %(message)s")

ERR_MSG = _("Error while generating output")
AI_DIR = pathlib.Path(__file__).resolve().parent / "AI"


class AIRequestError(RuntimeError):
	"""Raised when a generative AI request fails.

	Adapters must raise this exception instead of returning an error string so
	that callers never mistake an error message for generated code.
	"""

##########################################################
### Atomic Model JSON STRUCTURE
##########################################################
class State(BaseModel):
	name: str
	time: str | int | float  # noqa: FA102


class ModelProperty(BaseModel):
	name: str
	var_type: str
	value: str | float | int  # noqa: FA102
	description: str


class Function(BaseModel):
	description: str
	parameters: str


class Specifications(BaseModel):
	input_port: int
	output_port: int
	model_name: str
	model_type: Literal["Generator", "Collector", "Default"]
	states: list[State]
	model_description: str
	initial_state: State
	model_properties: list[ModelProperty]


class AtomicModel(BaseModel):
	specifications: Specifications
	init_function: Function
	ext_transition: Function
	int_transition: Function
	output_function: Function
	time_advance: Function


_ATOMIC_FUNCTION_DEFAULTS = {
	"init_function": "Initialize the model state and initial phase.",
	"ext_transition": "Handle incoming messages and update the state.",
	"int_transition": "Update the state after an internal event.",
	"output_function": "Emit messages on the output ports.",
	"time_advance": "Return the current sigma using getSigma().",
}

_ATOMIC_FUNCTION_ALIASES = {
	"init_function": ("init_function", "initFunction", "init", "constructor"),
	"ext_transition": (
		"ext_transition",
		"extTransition",
		"external_transition",
	),
	"int_transition": (
		"int_transition",
		"intTransition",
		"internal_transition",
	),
	"output_function": (
		"output_function",
		"outputFnc",
		"outputFunction",
		"output_function_code",
	),
	"time_advance": ("time_advance", "timeAdvance", "time_advance_function"),
}

_ATOMIC_SPECIFICATION_ALIASES = {
	"input_port": ("input_port", "input_ports", "inputs", "inputPort"),
	"output_port": ("output_port", "output_ports", "outputs", "outputPort"),
	"model_name": ("model_name", "modelName", "name", "class_name"),
	"model_type": ("model_type", "modelType", "type"),
	"states": ("states", "state"),
	"model_description": (
		"model_description",
		"modelDescription",
		"description",
		"summary",
	),
	"initial_state": ("initial_state", "initialState"),
	"model_properties": (
		"model_properties",
		"modelProperties",
		"properties",
	),
}


def _atomic_text(value, default=""):
	"""Return ``value`` as text suitable for the JSON specification."""
	if value is None:
		return default
	if isinstance(value, str):
		return value
	if isinstance(value, (dict, list)):
		try:
			return json.dumps(value, ensure_ascii=False, default=str)
		except (TypeError, ValueError):
			return str(value)
	return str(value)


def _atomic_int(value, default=0):
	"""Return a non-negative integer for port counts."""
	if isinstance(value, bool):
		return int(value)
	try:
		return max(0, int(value))
	except (TypeError, ValueError):
		return default


def _atomic_state(value, fallback_name="IDLE"):
	"""Normalize a state entry to ``{name, time}``."""
	fallback = _atomic_text(fallback_name, "IDLE").strip() or "IDLE"
	if isinstance(value, dict):
		name = (
			value.get("name")
			or value.get("state")
			or value.get("phase")
			or fallback
		)
		time = value.get("time")
		if time is None or time == "":
			time = value.get("sigma", "INFINITY")
		if not isinstance(time, (str, int, float)) or isinstance(time, bool):
			time = "INFINITY"
		return {"name": _atomic_text(name, fallback), "time": time}
	if isinstance(value, str) and value.strip():
		return {"name": value.strip(), "time": "INFINITY"}
	return {"name": fallback, "time": "INFINITY"}


def _atomic_property(value, index):
	"""Normalize one entry of ``model_properties``."""
	fallback_name = f"property_{index}"
	if not isinstance(value, dict):
		return {
			"name": fallback_name,
			"var_type": "str",
			"value": _atomic_text(value, ""),
			"description": "",
		}

	name = _atomic_text(value.get("name") or value.get("id"), fallback_name)
	var_type = _atomic_text(value.get("var_type") or value.get("type"), "str")
	raw_value = value.get("value", value.get("default", ""))
	if isinstance(raw_value, bool):
		normalized_value = "True" if raw_value else "False"
	elif isinstance(raw_value, (str, int, float)):
		normalized_value = raw_value
	elif raw_value is None:
		normalized_value = ""
	else:
		normalized_value = _atomic_text(raw_value, "")
	return {
		"name": name or fallback_name,
		"var_type": var_type or "str",
		"value": normalized_value,
		"description": _atomic_text(value.get("description"), ""),
	}


def normalize_atomic_model_payload(payload, default_name="GeneratedModel"):
	"""Repair an atomic model JSON answer before schema validation.

	Small or reasoning models occasionally omit a descriptive field such as
	``model_description`` or use a camelCase/snake_case alias. Those omissions
	must not discard an otherwise usable model specification, so missing fields
	are filled with safe defaults and aliases are mapped to the canonical names
	expected by :class:`AtomicModel`.
	"""
	if not isinstance(payload, dict):
		raise ValueError(  # noqa: TRY004
			"Atomic model payload must be a JSON object."
		)

	data = dict(payload)
	if "specifications" not in data and isinstance(data.get("specification"), dict):
		data["specifications"] = data["specification"]

	raw_specifications = data.get("specifications")
	if not isinstance(raw_specifications, dict):
		raw_specifications = {
			key: data.get(key)
			for aliases in _ATOMIC_SPECIFICATION_ALIASES.values()
			for key in aliases
			if key in data
		}

	specifications = dict(raw_specifications)
	for canonical, aliases in _ATOMIC_SPECIFICATION_ALIASES.items():
		if specifications.get(canonical) not in (None, ""):
			continue
		for alias in aliases:
			if alias != canonical and specifications.get(alias) not in (None, ""):
				specifications[canonical] = specifications[alias]
				break

	fallback_name = _atomic_text(
		specifications.get("model_name") or default_name,
		"GeneratedModel",
	).strip() or "GeneratedModel"
	model_name = fallback_name

	input_port = _atomic_int(specifications.get("input_port"), 0)
	output_port = _atomic_int(specifications.get("output_port"), 0)

	model_type = _atomic_text(specifications.get("model_type"), "Default").strip()
	if model_type not in ("Generator", "Collector", "Default"):
		model_type = {
			"generator": "Generator",
			"collector": "Collector",
			"default": "Default",
		}.get(model_type.lower(), "")
	if not model_type:
		if input_port == 0 and output_port > 0:
			model_type = "Generator"
		elif input_port > 0 and output_port == 0:
			model_type = "Collector"
		else:
			model_type = "Default"

	raw_states = specifications.get("states")
	if not isinstance(raw_states, list):
		raw_states = [raw_states] if raw_states else []
	states = [
		_atomic_state(state, f"state_{index + 1}")
		for index, state in enumerate(raw_states)
	]

	raw_initial_state = specifications.get("initial_state")
	if isinstance(raw_initial_state, str):
		matched_state = next(
			(
				dict(state)
				for state in states
				if state["name"] == raw_initial_state.strip()
			),
			None,
		)
		initial_state = matched_state or _atomic_state(
			raw_initial_state,
			states[0]["name"] if states else "IDLE",
		)
	else:
		initial_state = _atomic_state(
			raw_initial_state,
			states[0]["name"] if states else "IDLE",
		)
		for state in states:
			if state["name"] == initial_state["name"]:
				initial_state = dict(state)
				break
	if not states or not any(
		state["name"] == initial_state["name"] for state in states
	):
		states.append(initial_state)

	raw_properties = specifications.get("model_properties")
	if isinstance(raw_properties, dict):
		raw_properties = [
			{"name": name, "value": value}
			for name, value in raw_properties.items()
		]
	elif not isinstance(raw_properties, list):
		raw_properties = []
	model_properties = [
		_atomic_property(item, index + 1)
		for index, item in enumerate(raw_properties)
	]

	model_description = _atomic_text(
		specifications.get("model_description"),
		f"{model_name} atomic DEVSimPy model.",
	)

	normalized = {
		"specifications": {
			"input_port": input_port,
			"output_port": output_port,
			"model_name": model_name,
			"model_type": model_type,
			"states": states,
			"model_description": model_description,
			"initial_state": initial_state,
			"model_properties": model_properties,
		}
	}

	for canonical, default_description in _ATOMIC_FUNCTION_DEFAULTS.items():
		raw_function = data.get(canonical)
		if raw_function is None:
			for alias in _ATOMIC_FUNCTION_ALIASES[canonical]:
				if alias in data and data[alias] is not None:
					raw_function = data[alias]
					break
		if isinstance(raw_function, dict):
			description = _atomic_text(
				raw_function.get("description"),
				default_description,
			)
			parameters = _atomic_text(raw_function.get("parameters"), "")
		elif isinstance(raw_function, str):
			description = raw_function.strip() or default_description
			parameters = ""
		else:
			description = default_description
			parameters = ""
		normalized[canonical] = {
			"description": description,
			"parameters": parameters,
		}

	return normalized


def validate_atomic_model_payload(payload, default_name="GeneratedModel"):
	"""Normalize ``payload`` and return a validated :class:`AtomicModel` dict."""
	normalized = normalize_atomic_model_payload(payload, default_name=default_name)
	return AtomicModel.model_validate(normalized).model_dump()


def parse_atomic_model_json(raw, default_name="GeneratedModel"):
	"""Parse a JSON answer and return a validated :class:`AtomicModel` dict."""
	from CoupledStructure import parse_json_object

	payload = parse_json_object(raw) if isinstance(raw, str) else raw
	return validate_atomic_model_payload(payload, default_name=default_name)


##########################################################
### BASE ADAPTER CLASS
##########################################################


### Canonical DEVSimPy atomic model method names. Small LLMs sometimes use
### a descriptive alias (``outputFunction``) instead of the DEVSimPy hook name.
MODEL_METHOD_ALIASES = {
	"ext_transition": "extTransition",
	"externalTransition": "extTransition",
	"internalTransition": "intTransition",
	"int_transition": "intTransition",
	"outputFunction": "outputFnc",
	"output_function": "outputFnc",
	"time_advance": "timeAdvance",
}

### JSON field requested from the model -> DEVS method it must produce.
MODEL_FUNCTION_METHODS = {
	"init_function": "__init__",
	"ext_transition": "extTransition",
	"int_transition": "intTransition",
	"output_function": "outputFnc",
	"time_advance": "timeAdvance",
}


def _strip_leading_python_prose(text):
	"""Return ``text`` from its first Python statement."""
	lines = str(text or "").split("\n")

	for index, line in enumerate(lines):
		if re.match(
			r"^[ \t]*(?:from\s+\S+\s+import|import\s+\S|class\s+\w|"
			r"(?:async\s+)?def\s+\w|@\w)",
			line,
		):
			return "\n".join(lines[index:])

	return "\n".join(lines)


def _wrap_chunk_body_in_class(text, class_name):
	"""Wrap top-level methods in a class even when imports precede them.

	Some models prepend imports and then indent the method as if it were
	already inside the class. Wrapping the dedented method block in the
	expected class lets the AST extractor parse that answer.
	"""
	lines = str(text or "").split("\n")

	for index, line in enumerate(lines):
		if re.match(r"^[ \t]*(?:@|(?:async\s+)?def\s|class\s)", line):
			break
	else:
		return None

	if re.match(r"^[ \t]*class\s", lines[index]):
		return None

	header = lines[:index]
	body = textwrap.dedent("\n".join(lines[index:])).strip("\n")

	if not body:
		return None

	if not str(class_name or "").isidentifier():
		class_name = "GeneratedModel"

	indented_body = "\n".join(
		f"\t{line}" if line.strip() else "" for line in body.splitlines()
	)
	return "\n".join(
		[*header, "", f"class {class_name}(DomainBehavior):", indented_body]
	)


def _rename_method_definition(method_code, old_name, new_name):
	"""Rename the ``def`` declared by one extracted method source."""
	if old_name == new_name:
		return method_code

	return re.sub(
		r"(^[ \t]*(?:async[ \t]+)?def[ \t]+)"
		+ re.escape(old_name)
		+ r"(?=[ \t]*\()",
		lambda match: match.group(1) + new_name,
		method_code,
		count=1,
		flags=re.MULTILINE,
	)


def _extract_python_model_parts_from_tree(source, tree):
	"""Return the parsed model parts of one candidate source."""
	lines = source.split("\n")
	imports = []
	assignments = []
	methods = []
	class_name = ""
	bases = []

	def source_of(node):
		start = getattr(node, "lineno", 0)
		end = getattr(node, "end_lineno", start) or start
		return "\n".join(lines[start - 1 : end]).strip("\n")

	def add_method(node):
		start = min(
			[node.lineno] + [decorator.lineno for decorator in node.decorator_list]
		)
		end = getattr(node, "end_lineno", node.lineno) or node.lineno
		method_code = textwrap.dedent("\n".join(lines[start - 1 : end]))
		method_name = MODEL_METHOD_ALIASES.get(node.name, node.name)
		method_code = _rename_method_definition(method_code, node.name, method_name)
		methods.append((method_name, method_code))

	for node in tree.body:
		if isinstance(node, (ast.Import, ast.ImportFrom)):
			imports.append(source_of(node))
		elif isinstance(node, (ast.Assign, ast.AnnAssign)):
			assignments.append(source_of(node))
		elif isinstance(node, ast.ClassDef):
			if not class_name:
				class_name = node.name
				bases = [ast.unparse(base) for base in node.bases]

			for child in node.body:
				if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
					add_method(child)
		elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
			add_method(node)

	return imports, assignments, methods, class_name, bases


def _extract_python_model_parts(source, class_name=None):
	"""Return the imports, assignments, methods and class metadata of an answer.

	The answer may be a complete module/class, a method indented as if it
	were already in a class, or only one function. Several safe lexical
	variants are attempted until one parses; parsed parts let
	:meth:`DevsAIAdapter.generate_model_code` merge answers even when a
	model repeats a whole (possibly partial) class on every turn.
	"""
	text = (
		str(source or "")
		.replace("\r\n", "\n")
		.replace("\r", "\n")
		.replace("\ufeff", "")
		.replace("\u200b", "")
		.strip("\n")
	)

	if not text.strip():
		return [], [], [], "", []

	try:
		from CoupledStructure import normalize_code_indentation
	except Exception:
		normalize_code_indentation = None

	candidates = []

	def add(candidate):
		if candidate and candidate not in candidates:
			candidates.append(candidate)

	fenced = re.search(
		r"```[ \t]*(?:python|py)?[ \t]*\n(.*?)(?:\n[ \t]*```|```|\Z)",
		text,
		re.DOTALL | re.IGNORECASE,
	)

	bases = [text, textwrap.dedent(text)]

	if fenced:
		bases.insert(0, fenced.group(1))

	for base in list(bases):
		stripped = _strip_leading_python_prose(base)
		dedented_stripped = textwrap.dedent(stripped)
		bases.extend([stripped, dedented_stripped])

	for base in bases:
		add(base)

		if normalize_code_indentation is not None:
			normalized = normalize_code_indentation(base)
			add(normalized)
			add(textwrap.dedent(normalized))

		wrapped = _wrap_chunk_body_in_class(base, class_name)
		if wrapped:
			add(wrapped)

	first_valid = None

	for candidate in candidates:
		try:
			tree = ast.parse(candidate)
		except (SyntaxError, ValueError):
			continue

		parts = _extract_python_model_parts_from_tree(candidate, tree)

		if parts[2] or parts[3] or parts[1]:
			return parts

		if first_valid is None:
			first_valid = parts

	return first_valid or ([], [], [], "", [])


class DevsAIAdapter(ABC):
	"""
	Parent class to interface the DEVS software with generative AI models.
	This class defines the base methods that child classes can override
	or use as is to interact with specific generative AI models.
	"""

	def __init__(self, parent=None):
		logging.info("DevsAIAdapter initialized.")  # noqa: LOG015
		self.base_prompt = self._load_base_prompt(
			AI_DIR / "DEVS_Explanation.txt"
		)

	def ensure_ready(self):
		"""Return True when the provider is ready to serve a request.

		Subclasses override this method to perform a provider-specific
		preflight check (server reachable, model loaded, ...). Adapters that
		need no check keep this default implementation.
		"""
		return True

	def _load_base_prompt(self, file_path):
		"""
		Loads the base prompt from the DEVS model explanation file.
		"""
		try:
			with open(file_path, "r") as file:
				return file.read()
		except FileNotFoundError:
			logging.exception(f"File not found: {file_path}")  # noqa: LOG015
			raise

	def create_prompt(self, model_name, num_inputs, num_outputs, model_type, prompt):
		"""
		Creates a prompt to generate a DEVS model based on the type and the provided details.
		The prompt is based on instructions from the DEVS explanation file.
		"""
		logging.info("Creating prompt for model: %s, type: %s", model_name, model_type)  # noqa: LOG015

		# Constructing the prompt for the AI
		full_prompt = f"""
		You are an expert in DEVS modeling. Create a DEVS model called '{model_name}'.
		This model has {num_inputs} inputs and {num_outputs} outputs.
		It is a '{model_type}' type model.

		Use the following guidelines for DEVS model creation:
		{self.base_prompt}

		Include only the model code. Do not include any code block markers like ```python.
		Do not provide any explanations, only the code. All the tabulation with be made using tab and not space.

		Additional details:
		{prompt}
		"""
		logging.debug(f"Prompt created successfully for model: {model_name}")  # noqa: LOG015
		return full_prompt

	def modify_model_prompt(self, code, prompt):
		"""
		Generates a prompt to modify an existing DEVS model.
		Takes into account the model name, the current code, and additional details.

		The static DEVSimPy guidelines are sent separately as the system message
		(see :meth:`system_prompt`), so this user message only carries the
		changing code and request. This keeps the cached prefix stable.
		"""
		logging.info("Modifying model")  # noqa: LOG015

		# Constructing the prompt for the AI
		full_prompt = f"""
		You are an expert in DEVS modeling. You need to modify a DEVS model.
		Here is the current model code:
		{code}

		Here are the specific details to modify the model:
		{prompt}

		Include only the modified model code. Do not include any code block markers like ```python.
		Do not provide any explanations, only the code.

		IMPORTANT: Preserve the header block at the beginning of the code (the block enclosed by 
		'-------------------------------------------------------------------------------'). This header is used for atomic and coupled models.
		The AI should generate new code without worrying about this header - it must include in its output
		the header from the reference code that was used as context.
		"""
		logging.debug("Modification prompt created for model.")  # noqa: LOG015
		return full_prompt

	def system_prompt(self):
		"""Return the static system message shared by all requests.

		It contains the DEVSimPy model-authoring guidelines. Because it never
		changes between requests it forms a stable, cacheable prefix.
		"""
		return (
			"You are an expert in DEVS modeling.\n\n"
			+ self.base_prompt
		)

	### File text is extracted locally and sent as plain text, so every
	### text LLM can receive it. Adapters can override this to opt out.
	SUPPORTS_FILE_ATTACHMENTS = True

	def supports_file_attachments(self):
		"""Return True when local documents can be added to the prompt.

		Attachments are converted to text by :mod:`AIFileContext` and sent as
		part of the user message, so no multimodal model is required.
		"""
		return self.SUPPORTS_FILE_ATTACHMENTS

	def generate_coupled_model_json(
		self,
		prompt,
		catalog=None,
		model_name=None,
		inputs=None,
		outputs=None,
		previous_structure=None,
		history=None,
		generate_atomic_code=True,
		on_token=None,
		stop_event=None,
	):
		"""Generate a JSON structure describing a coupled model.

		Unlike :meth:`generate_model_json`, which describes the behaviour of an
		atomic model, the returned object describes the coupled model structure
		(submodels and couplings). The raw answer is returned as a string; the
		caller validates it with
		:func:`CoupledStructure.normalize_coupled_structure`.

		When ``previous_structure`` is given, the assistant updates that
		structure instead of creating a new one. ``history`` carries the
		previous turns of the coupled-model conversation so a reopened session
		keeps its context. Set ``generate_atomic_code`` to False to obtain the
		structure only: the assistant then declares submodels as ``stub``
		instead of describing atomic model behaviors.
		"""
		from CoupledStructure import coupled_system_prompt, coupled_user_prompt

		system_prompt = coupled_system_prompt(
			catalog,
			generate_atomic_code=generate_atomic_code,
		)
		user_prompt = coupled_user_prompt(
			prompt,
			model_name=model_name,
			inputs=inputs,
			outputs=outputs,
			previous_structure=previous_structure,
			generate_atomic_code=generate_atomic_code,
		)

		messages = self._coupled_messages(system_prompt, history, user_prompt)

		return self.generate_output(
			"" if messages else user_prompt,
			system_prompt=system_prompt,
			messages_history=messages,
			on_token=on_token,
			stop_event=stop_event,
		)

	### Maximum characters kept per conversation turn sent to the model
	MAX_HISTORY_MESSAGE_CHARS = 20_000

	def _coupled_messages(self, system_prompt, history, user_prompt):
		"""Build the chat messages of a coupled-model request.

		Returns ``None`` when there is no history, so adapters keep using the
		single-shot system/user prompt.
		"""
		history = [message for message in history or [] if isinstance(message, dict)]

		if not history:
			return None

		messages = [{"role": "system", "content": system_prompt}]

		for message in history:
			role = message.get("role")
			content = message.get("content")

			if role not in ("user", "assistant") or not isinstance(content, str):
				continue

			if not content.strip():
				continue

			if len(content) > self.MAX_HISTORY_MESSAGE_CHARS:
				content = content[: self.MAX_HISTORY_MESSAGE_CHARS] + "\n...[truncated]"

			messages.append({"role": role, "content": content})

		messages.append({"role": "user", "content": user_prompt})

		return messages

	def modify_model_part_prompt(self, code, prompt):
		"""
		Generates a prompt to modify a specific part of an existing DEVS model.
		Takes into account the model name, the current code, and details about the part to modify.
		"""
		logging.info("Modifying part of model.")  # noqa: LOG015

		# Constructing the prompt for the AI
		full_prompt = f"""
		You are an expert in DEVS modeling. You need to modify a specific part of a DEVS model.
		Here is the current model code:
		<{code}>

		Here are the specific details to modify this part of the model:
		{prompt}

		Include only the code of the modified part of the model. Do not include any code block markers like ```python.
		Do not provide any explanations, only the code. Keep the indentation, it is really important.
		"""
		logging.debug("Modification part prompt created for model")  # noqa: LOG015
		return full_prompt

	@abstractmethod
	def generate_output(
		self,
		prompt,
		system_prompt="",
		messages_history=None,
		output_format=None,
		**kwargs,
	):
		"""
		Abstract method to generate an output from the AI model.
		Child classes should override this method to specify how the generative AI produces outputs based on a prompt.
		`**kwargs` can include parameters such as the API key for models that require it.
		"""
		pass  # noqa: PIE790

	### Maximum characters kept in the function-by-function code chat history
	MAX_CODE_HISTORY_CHARS = 36000

	def _trim_code_history(self, messages_history, max_chars=None):
		"""Keep the system prompt and the most recent code-generation turns.

		The function-by-function conversation grows with every generated method
		and retry. Bounding it keeps the atomic model stage inside a small local
		context window.
		"""
		if not messages_history:
			return messages_history

		limit = int(max_chars or self.MAX_CODE_HISTORY_CHARS)
		total = sum(
			len(str(message.get("content") or ""))
			for message in messages_history
			if isinstance(message, dict)
		)
		if total <= limit:
			return messages_history

		system = []
		rest = []
		for message in messages_history:
			if not isinstance(message, dict):
				continue
			if message.get("role") == "system" and not system:
				system.append(message)
			else:
				rest.append(message)

		used = sum(len(str(message.get("content") or "")) for message in system)
		kept = []
		for message in reversed(rest):
			content = str(message.get("content") or "")
			remaining = limit - used
			if remaining <= 0:
				break
			if len(content) > remaining:
				if kept:
					break
				truncated = dict(message)
				marker = "\n...[truncated]"
				if remaining > len(marker):
					truncated["content"] = content[: remaining - len(marker)] + marker
				else:
					truncated["content"] = content[:remaining]
				kept.append(truncated)
				used += len(truncated["content"])
				break
			kept.append(message)
			used += len(content)

		kept.reverse()
		return system + kept

	def generate_model_code(self, model_json=None, on_token=None, stop_event=None):
		"""Generates code for an atomic model function by function, using a JSON representation of the atomic model. Use the chat history to simulate a conversation between the llm and the user.

		The functions are : init (class init), intTransition, extTransition, outputFunction and timeAdvance()
		"""
		system_prompt = f"""You are an expert in DEVS modeling. You need to generate code for different functions of an atomic model.
		All the information needed is in the json. The fields 'input_ports' and 'output_ports' refer to the number of ports.

		Follow the DEVSimPy API and simulator contract below:
		{self.base_prompt}

		Use the 'specification' dictionary for basic informations on the model.
		If 'starting_source_code' is present in the specification, use that
		library model as the starting point and adapt its implementation to the
		requested behavior. Reuse relevant state and logic, but do not copy
		unrelated behavior verbatim.
		The user will tell you which function to generate, and will give you indications to follow. Only output code for the function asked, without any textual explanations.

		Focus only on what is asked of you, ignore information unrelated to the model's specifications or the specific function needed. If the class has already been defined, there's no need to define it a second time.
		
		The model specification:
		{json.dumps(model_json["specifications"])}
		"""

		# store chat messages for current discussion
		messages_history = [{"role": "system", "content": system_prompt}]

		model_code = ""
		imports = []
		assignments = []
		methods = {}
		method_order = []
		class_name = ""
		bases = []

		specifications = (
			model_json.get("specifications") if isinstance(model_json, dict) else None
		)
		expected_name = ""
		if isinstance(specifications, dict):
			expected_name = str(specifications.get("model_name") or "").strip()

		if expected_name and expected_name.isidentifier():
			class_name = expected_name

		json_fields_functions = [
			"init_function",
			"ext_transition",
			"int_transition",
			"output_function",
			"time_advance",
		]

		def merge_parsed_chunk(cleaned):
			"""Parse one answer and merge its parts, returning what was found."""
			nonlocal class_name, bases
			chunk_imports, chunk_assignments, chunk_methods, name, chunk_bases = (
				_extract_python_model_parts(cleaned, expected_name or None)
			)

			for item in chunk_imports:
				if item and item not in imports:
					imports.append(item)

			for item in chunk_assignments:
				if item and item not in assignments:
					assignments.append(item)

			if name and not class_name:
				class_name = name

			if chunk_bases and not bases:
				bases = chunk_bases

			for method_name, method_code in chunk_methods:
				if method_name not in methods:
					method_order.append(method_name)
				methods[method_name] = method_code

			return chunk_imports, chunk_assignments, chunk_methods, name

		# generates a response for every function
		for function_name in json_fields_functions:
			if stop_event is not None and stop_event.is_set():
				break
			if on_token is not None:
				on_token(f"\n[{function_name}]\n")
			function_guidelines = self._load_base_prompt(
				AI_DIR / "functions_prompt" / f"{function_name}.txt"
			)
			user_prompt = f"""Generate code for the {function_name} function.
			Use the following guidelines :
			{function_guidelines}
			and {model_json[function_name]} for specific details.
			Return only this function (its decorators and def); do not repeat the imports, class declaration or other methods.
			"""

			messages_history.append({"role": "user", "content": user_prompt})
			messages_history[:] = self._trim_code_history(messages_history)
			response = self.generate_output(
				"", "", messages_history, on_token=on_token, stop_event=stop_event
			)

			# handle indentation and codeblock markers
			cleaned = self._clean_generated_chunk(response)
			chunk_imports, chunk_assignments, chunk_methods, name = (
				merge_parsed_chunk(cleaned)
			)

			### Some models repeat the complete class (or a partial class) on
			### every turn. Concatenation is kept as a fallback for answers
			### that cannot be parsed, but parsed methods are assembled below.
			if chunk_methods or name or chunk_imports or chunk_assignments:
				response = cleaned
			else:
				response = cleaned
				if function_name != json_fields_functions[0]:
					response = self.indent_code(response)
				model_code += f"{response}\n"

			messages_history.append({"role": "assistant", "content": response})

			if stop_event is not None and stop_event.is_set():
				break

		### One malformed chunk must not silently remove a DEVS method from the
		### assembled class. Ask once for each missing method before giving up.
		missing_functions = [
			function_name
			for function_name in json_fields_functions
			if MODEL_FUNCTION_METHODS[function_name] not in methods
		]

		for function_name in missing_functions:
			if stop_event is not None and stop_event.is_set():
				break

			expected_method = MODEL_FUNCTION_METHODS[function_name]

			if on_token is not None:
				on_token(f"\n[{function_name}:retry]\n")

			repair_prompt = f"""The previous answer for the {function_name} function could not be parsed as valid Python.
			Return only the complete Python method '{expected_method}' (its decorators and def included) inside a single code block.
			Do not include imports, class declaration, explanations or other methods.
			"""

			messages_history.append({"role": "user", "content": repair_prompt})
			messages_history[:] = self._trim_code_history(messages_history)

			try:
				response = self.generate_output(
					"", "", messages_history, on_token=on_token, stop_event=stop_event
				)
			except Exception as error:
				logging.warning(  # noqa: LOG015
					"Repair request for %s failed: %s", function_name, error
				)
				continue

			cleaned = self._clean_generated_chunk(response)
			merge_parsed_chunk(cleaned)
			messages_history.append({"role": "assistant", "content": cleaned})

		if methods:
			if expected_name and expected_name.isidentifier():
				class_name = expected_name
			elif not class_name or not str(class_name).isidentifier():
				class_name = "GeneratedModel"

			default_imports = [
				"from DomainInterface import DomainBehavior",
				"from DomainInterface.Object import Message",
			]
			future_imports = [
				item for item in imports if item.startswith("from __future__ import")
			]
			other_imports = [item for item in imports if item not in future_imports]
			ordered_imports = []

			for item in [
				*default_imports,
				*other_imports,
			]:
				if item and item not in ordered_imports:
					ordered_imports.append(item)

			base_text = ", ".join(bases) if bases else "DomainBehavior"
			sections = [*future_imports, *ordered_imports]
			if assignments:
				sections.append("")
				sections.extend(assignments)
			sections.append("")
			sections.append("")
			sections.append(f"class {class_name}({base_text}):")

			preferred = [
				"__init__",
				"extTransition",
				"intTransition",
				"outputFnc",
				"timeAdvance",
				"finish",
			]
			ordered_methods = [name for name in preferred if name in methods] + [
				name for name in method_order if name not in preferred
			]

			for method_name in ordered_methods:
				method_code = methods[method_name]
				sections.append(
					"\n".join(
						f"\t{line}" if line.strip() else ""
						for line in method_code.splitlines()
					)
				)

			model_code = "\n".join(sections)

		# the chunks must share a single tab-based indentation
		from CoupledStructure import complete_generated_atomic_code, normalize_code_indentation

		model_code = normalize_code_indentation(model_code)
		return complete_generated_atomic_code(model_code, class_name=class_name or None)

	@abstractmethod
	def generate_model_json(self, prompt, on_token=None, stop_event=None):
		"""Abstract method used to generate a json representing an atomic model. The json describes the model specifications (states, properties) and its behaviors.
		Json generated with llm using structured outputs.

		Args:
			prompt (_type_): _description_
		"""
		pass  # noqa: PIE790

	def validate_model(self, model_name):
		"""
		Placeholder method for future implementation.
		"""
		logging.info("Validation not implemented for model: %s", model_name)  # noqa: LOG015
		pass  # noqa: PIE790

	def parse_codeblock_marker(self, code):
		"""Return code without codeblock marker.

		The fence may be preceded by prose or leading whitespace and its
		language tag is optional. A stray fence line (for example from a
		truncated answer) is removed as well.
		"""
		text = str(code or "").replace("\r\n", "\n").replace("\r", "\n")
		pattern = r"```[ \t]*(?:python|py)?[ \t]*\n(.*?)(?:\n[ \t]*```|```|\Z)"
		match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)

		if match:
			# Si un bloc est trouvé, on retourne le code à l'intérieur des backticks
			return match.group(1)

		# Sinon, on retire les lignes de fence orphelines
		return re.sub(r"^[ \t]*```[^\n]*$", "", text, flags=re.MULTILINE)

	@staticmethod
	def _strip_prose_before_code(code):
		"""Return ``code`` from its first Python statement."""
		lines = str(code or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")

		for index, line in enumerate(lines):
			if re.match(
				r"^[ \t]*(?:from\s+\S+\s+import|import\s+\S|class\s+\w|def\s+\w|@\w)",
				line,
			):
				return "\n".join(lines[index:])

		return "\n".join(lines)

	def _clean_generated_chunk(self, code):
		"""Return one generated function without prose or extra indentation.

		Every chunk is dedented before its class-level indentation is added:
		an answer that is already indented would otherwise produce an
		unexpected indent once the class body tab is prepended.
		"""
		from CoupledStructure import normalize_code_indentation

		text = self.parse_codeblock_marker(code)
		text = self._strip_prose_before_code(text)
		text = textwrap.dedent(text).strip("\n")

		return normalize_code_indentation(text)

	def indent_code(self, code: str):
		"""Add a tab to every non-blank line in the provided code.
		Used to avoid indentation errors when generating a class function by function
		"""
		indented_lines = []
		for line in code.splitlines(True):
			if line.strip():
				indented_lines.append("\t")
			indented_lines.append(line)

		return "".join(indented_lines)


##########################################################
###
### FACTORY
###
##########################################################
class AdapterFactory:
	_instance = None
	_current_selected_ia = None  # Suivi de l'état actuel de l'IA sélectionnée

	@staticmethod
	def verify_adapter_instance():
		"""
		Verifie que l'instance de l'adapteur fonctionne
		"""
		return not AdapterFactory._instance is None

	@staticmethod
	def get_adapter_instance(parent=None, params=None):
		"""
		Retourne une instance unique de l'adaptateur sélectionné.
		Réinitialise l'instance si `selected_ia` a changé en cours d'exécution.
		"""

		selected_ia = getattr(builtins, "SELECTED_IA", "")

		# Vérifie si l'IA sélectionnée a changé
		if AdapterFactory._current_selected_ia != selected_ia:
			AdapterFactory._instance = None  # Réinitialise l'instance
			AdapterFactory._current_selected_ia = selected_ia  # Met à jour la sélection

		# Crée une nouvelle instance si nécessaire
		if AdapterFactory._instance is None:
			# Récupère les paramètres d'API et de port de PARAMS_IA

			params = params or {}
			api_key = params.get("CHATGPT_API_KEY")
			port = params.get("OLLAMA_PORT")

			# Validation pour ChatGPT
			if selected_ia == "ChatGPT":
				if not api_key:
					AdapterFactory._show_error(_("API key is required for ChatGPT."))
					return None
					# raise ValueError(_("API key is required for ChatGPT."))
				else:
					model_name = params.get("CHATGPT_MODEL", "gpt-4.1-nano")
					AdapterFactory._instance = ChatGPTDevsAdapter(
						parent=parent, api_key=api_key, model_name=model_name
					)

			# Validation pour Ollama
			elif selected_ia == "Ollama":
				if not port:
					AdapterFactory._show_error(_("Port is required for Ollama."))
					return None
					# raise ValueError(_("Port is required for Ollama."))
				else:
					model_name = params.get("OLLAMA_MODEL") if params else None
					if not model_name:
						model_name = "mistral"
					AdapterFactory._instance = OllamaDevsAdapter(
						parent=parent, port=port, model_name=model_name
					)
			elif selected_ia == "LM Studio":
				base_url = params.get("LMSTUDIO_BASE_URL", "http://localhost:1234/v1")
				model_name = params.get("LMSTUDIO_MODEL", "")
				if not model_name:
					AdapterFactory._show_error(_("Select an LM Studio model first."))
					return None
				AdapterFactory._instance = LMStudioDevsAdapter(
					base_url=base_url, model_name=model_name, parent=parent
				)
			else:
				AdapterFactory._show_error(_("No AI selected or unknown AI."))
				# raise ValueError(_("No AI selected or unknown AI."))

		return AdapterFactory._instance

	@staticmethod
	def reset_instance():
		"""Réinitialise manuellement l'instance et l'IA sélectionnée."""
		AdapterFactory._instance = None
		AdapterFactory._current_selected_ia = None

	@staticmethod
	def _show_error(message):
		"""Display an error message in the GUI, or on stderr in no-GUI mode."""
		if getattr(builtins, "GUI_FLAG", True):
			wx.MessageBox(message, _("Error"), wx.ICON_ERROR)
		else:
			sys.stderr.write(str(message) + "\n")


##########################################################
###
### CHATGPT
###
##########################################################


class ChatGPTDevsAdapter(DevsAIAdapter):
	"""
	Adaptateur spécifique pour ChatGPT, utilisant GPT-4 pour générer des modèles DEVS.
	"""

	def __init__(self, api_key=None, parent=None, model_name="gpt-4.1-nano"):
		super().__init__()
		# if not api_key:
		# raise ValueError(_("API key is required for ChatGPT."))
		self.api_key = api_key
		self.model_name = model_name
		self.wxparent = parent
		from openai import OpenAI

		self.api_client = OpenAI(api_key=self.api_key)  # Instancie le client API ici
		logging.info(_("ChatGPTDevsAdapter initialized with provided API key."))  # noqa: LOG015

	def get_available_models(self):
		"""Return chat-capable OpenAI model IDs available to this account."""
		prefixes = ("gpt-", "o1", "o3", "o4")
		return [
			model.id
			for model in self.api_client.models.list().data
			if model.id.startswith(prefixes)
		]

	def generate_model_json(self, prompt, on_token=None, stop_event=None):
		"""Generate a json representing an atomic model based on user's natural language description.
		Use openai chat API with structured output.
		Handle response to return the json as dict
		"""
		system_prompt = self._load_base_prompt(
			AI_DIR / "json_gen_prompt.txt"
		)
		try:
			system_prompt += (
				"\nReturn a single JSON object conforming to this schema:\n"
				+ json.dumps(AtomicModel.model_json_schema())
			)
			completion = self.api_client.chat.completions.create(
				model=self.model_name,
				messages=[
					{"role": "system", "content": system_prompt},
					{"role": "user", "content": prompt},
				],
				response_format={"type": "json_object"},
				stream=on_token is not None or stop_event is not None,
			)
			if on_token is not None or stop_event is not None:
				content_parts = []
				for chunk in completion:
					if stop_event is not None and stop_event.is_set():
						completion.close()
						break
					if not chunk.choices:
						continue
					content = chunk.choices[0].delta.content
					if content:
						content_parts.append(content)
						if on_token is not None:
							on_token(content)
				content = "".join(content_parts)
			else:
				content = completion.choices[0].message.content
			return parse_atomic_model_json(content)
		except ValueError as ve:
			logging.exception(_("Validation error"))  # noqa: LOG015
			raise AIRequestError(_(f"Validation error: {ve}")) from ve  # noqa: INT001

		except Exception as e:
			# Journalisation de l'erreur avec les détails de l'exception
			logging.exception(ERR_MSG)  # noqa: LOG015
			raise AIRequestError(_(f"An error occurred while generating the output: {e}")) from e  # noqa: INT001

	def generate_output(
		self, prompt="", system_prompt="", messages_history=None, on_token=None, stop_event=None
	):
		"""
		Génère une sortie en utilisant l'API ChatGPT basée sur le prompt donné (génération unique) ou un historique de conversation.

		"""
		try:
			# Validation de la présence du prompt ou de l'historique
			if not prompt and not messages_history:
				raise ValueError("Prompt cannot be empty")

			# Envoi de la requête à l'API
			response = self.api_client.chat.completions.create(
				model=self.model_name,
				messages=messages_history
				if messages_history
				else [
					{"role": "system", "content": system_prompt},
					{"role": "user", "content": prompt},
				],
				stream=on_token is not None or stop_event is not None,
			)
			if on_token is not None or stop_event is not None:
				content_parts = []
				for chunk in response:
					if stop_event is not None and stop_event.is_set():
						response.close()
						break
					if not chunk.choices:
						continue
					content = chunk.choices[0].delta.content
					if content:
						content_parts.append(content)
						if on_token is not None:
							on_token(content)
				return "".join(content_parts)

			# Validation de la réponse
			if not hasattr(response, "choices") or not response.choices:
				logging.exception("No choices found in response.")  # noqa: LOG015
				raise AIRequestError(_("No response received from the AI model."))

			# Retourner le contenu du message
			return response.choices[0].message.content

		except ValueError as ve:
			logging.exception(_("Validation error"))  # noqa: LOG015
			raise AIRequestError(_(f"Validation error: {ve}")) from ve  # noqa: INT001

		except Exception as e:
			# Journalisation de l'erreur avec les détails de l'exception
			logging.exception(ERR_MSG)  # noqa: LOG015
			raise AIRequestError(_(f"An error occurred while generating the output: {e}")) from e  # noqa: INT001


##########################################################
###
### OLLAMA
###
##########################################################
class OllamaDevsAdapter(DevsAIAdapter):
	"""
	Adaptateur spécifique pour Ollama, utilisé pour générer des modèles DEVS.
	"""

	def __init__(self, port="11434", model_name="qwen2.5-coder", parent=None):
		super().__init__()

		if not port:
			raise ValueError("Le port est requis pour Ollama.")

		### local copy
		self.port = port
		self.wxparent = parent
		self.model_name = model_name
		logging.info(_(f"OllamaDevsAdapter initialized with port {port} and model {model_name}."))  # noqa: INT001, LOG015

		# Vérification de l'installation d'Ollama
		if not self._is_ollama_installed():
			if check_internet():
				self._prompt_install_ollama()
			else:
				message = _(
					"No internet connection. Please check your internet connection and try again."
				)
				wx.CallAfter(wx.MessageBox, message, _("Information"), wx.ICON_INFORMATION)
				logging.info(message)  # noqa: LOG015
		else:
			# Vérification si le serveur est lancé au démarrage
			if not self._is_server_running():
				logging.info(_("The Ollama server is not running. Attempting to start..."))  # noqa: LOG015
				self._start_server()
			else:
				logging.info(_("The Ollama server is already running."))  # noqa: LOG015

			# Obtenir la liste des modèles téléchargés localement
			self.local_model = self.get_available_models()

			# Téléchargement du modèle spécifié
			self._ensure_model_downloaded()

	def _is_ollama_installed(self):
		"""Vérifie si Ollama est installé en cherchant son exécutable."""
		command = ["where", "ollama"] if sys.platform == "win32" else ["which", "ollama"]
		return subprocess.run(command, check=False, capture_output=True).returncode == 0

	def _prompt_install_ollama(self):
		"""Affiche une fenêtre `wx` pour proposer l'installation d'Ollama."""

		message = _("Ollama is not installed. Would you like to install it now?")
		dialog = wx.MessageDialog(None, message, _("Ollama install"), wx.YES_NO | wx.ICON_QUESTION)

		if dialog.ShowModal() == wx.ID_YES:
			logging.info(_("Starting the installation of Ollama..."))  # noqa: LOG015
			self._install_ollama()
		else:
			logging.exception(_("Ollama is required to run this class."))  # noqa: LOG015
			raise RuntimeError(_("Ollama is not installed and is required to run this class."))

		dialog.Destroy()

	@cond_decorator(getattr(builtins, "GUI_FLAG", True), ProgressNotification(_("Download")))
	def _install_ollama(self):
		"""Installe Ollama selon le système d'exploitation."""
		platform = sys.platform

		try:
			if platform == "darwin":  # macOS
				subprocess.run(
					"curl -O https://ollama.com/download/Ollama-darwin.zip && unzip Ollama-darwin.zip -d /usr/local/bin && rm Ollama-darwin.zip",
					shell=True,
					check=True,
				)
			elif platform.startswith("linux"):  # Linux
				subprocess.run(
					"curl -fsSL https://ollama.com/install.sh | sh", shell=True, check=True
				)
			elif platform == "win32":  # Windows
				ollama_path = os.path.join(
					os.environ["USERPROFILE"], "Downloads", "OllamaSetup.exe"
				)
				download_url = "https://ollama.com/download/OllamaSetup.exe"

				# Téléchargement avec message de chargement
				# self._show_download_message(download_url, ollama_path)
				# Effectue le téléchargement
				urllib.request.urlretrieve(download_url, ollama_path)

				# Exécution de l'installateur
				subprocess.run([ollama_path], check=True)

			logging.info(  # noqa: LOG015
				_("Ollama installation completed. Restart devsimpy and the terminal if necessary.")
			) 

		except subprocess.CalledProcessError:
			logging.exception(_("Error during Ollama installation"))  # noqa: LOG015
			raise RuntimeError(_("Ollama installation failed."))

	def _is_server_running(self):
		"""Vérifie si le serveur Ollama est en cours d'exécution sur le port spécifié."""
		with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
			result = sock.connect_ex(("localhost", int(self.port)))
			return result == 0  # Renvoie True si le port est ouvert

	@cond_decorator(getattr(builtins, "GUI_FLAG", True), ProgressNotification(_("Starting Server")))
	def _start_server(self):
		"""Démarre le serveur Ollama en arrière-plan."""
		try:
			subprocess.Popen(["ollama", "serve"])
			logging.info(_("Ollama starts with success."))  # noqa: LOG015
		except Exception:
			logging.exception(_("Failed to start the Ollama server"))  # noqa: LOG015
			raise RuntimeError(_("Failed to start the Ollama server"))

	def _stop_server(self):
		"""Stop the Ollama server."""
		if not self._is_server_running():
			return

		try:
			# This is a placeholder command; replace it with the actual command to stop your server
			subprocess.run(["ollama", "stop"], check=True)
			logging.info("Ollama server stopped successfully.")  # noqa: LOG015
		except subprocess.CalledProcessError:
			logging.exception("Failed to stop the Ollama server")  # noqa: LOG015
			raise RuntimeError("Could not stop the Ollama server.")

	def _restart_server(self):
		"""Restart the Ollama server."""

		if not self._is_server_running():
			return

		if self._is_server_running():
			logging.info("Stopping the Ollama server...")  # noqa: LOG015
			self._stop_server()  # Stop the server first

		logging.info("Starting the Ollama server...")  # noqa: LOG015
		self._start_server()  # Start it again

	@staticmethod
	def get_available_models():
		# Commande pour lister les modèles disponibles localement
		cmd = ["ollama", "list"]

		try:
			logging.info(_("Start the command 'ollama list'..."))  # noqa: LOG015

			# Exécuter la commande et capturer la sortie
			result = subprocess.run(cmd, capture_output=True, text=True, check=True)

			models = []
			for line in result.stdout.splitlines():
				line = line.strip()
				if not line or line.lower().startswith("model"):
					continue
				parts = line.split()
				if parts:
					models.append(parts[0].strip())

			logging.info(_(f"Found Ollama models: {models}"))  # noqa: INT001, LOG015
			return models

		except (subprocess.CalledProcessError, FileNotFoundError):
			logging.exception("Erreur lors de l'exécution de la commande ollama list")  # noqa: LOG015
			return []

	@cond_decorator(getattr(builtins, "GUI_FLAG", True), ProgressNotification(_("Pulling process")))
	def _pull(self):
		try:
			# Commande pour effectuer le pull via la ligne de commande
			cmd = ["ollama", "pull", self.model_name]

			# Lancer la commande sans redirection
			result = subprocess.run(cmd, text=True, check=True)

			# Vérifier si le processus a réussi
			if result.returncode != 0:
				logging.exception(  # noqa: LOG015
					f"Error while downloading model {self.model_name}: {result.stderr.strip()}"
				)
				raise RuntimeError(f"Failed to download model {self.model_name}.")

		except subprocess.CalledProcessError:
			logging.exception(f"Error while downloading model {self.model_name}")  # noqa: LOG015
			raise RuntimeError(f"Failed to download model {self.model_name}.")
		except Exception:
			logging.exception(f"Error while downloading model {self.model_name}")  # noqa: LOG015
			raise RuntimeError(f"Failed to download model {self.model_name}.")
		else:
			logging.info(f"Model '{self.model_name}' downloaded successfully.")  # noqa: LOG015

	def _ensure_model_downloaded(self):
		"""Télécharge ou met à jour le modèle spécifié via Ollama."""

		if self.model_name in self.local_model:
			logging.info(  # noqa: LOG015
				f"The model '{self.model_name}' is already downloaded and is ready to start."
			)
		else:
			logging.info(f"The model '{self.model_name}' is not downloaded. Starting pull...")  # noqa: LOG015
			if check_internet():
				self._pull()
			else:
				message = _(
					"No internet connection. Please check your internet connection and try again."
				)
				wx.CallAfter(wx.MessageBox, message, _("Information"), wx.ICON_INFORMATION)
				logging.info(message)  # noqa: LOG015

	def generate_model_json(self, prompt, on_token=None, stop_event=None):
		"""Generate a json representing an atomic model based on user's natural language description.
		Use Ollama's API with structured output.
		Handle response to return the json as dict
		"""
		if not self._is_server_running():
			logging.info(_("The Ollama server is not active. Attempting to start..."))  # noqa: LOG015
			self._start_server()
		try:
			system_prompt = self._load_base_prompt(
					AI_DIR / "json_gen_prompt.txt"
			)
			# Send the prompt to the Ollama server
			# Sends the conversation history (if it exists) or the prompt
			response = chat(
				model=self.model_name,
				messages=[
					{"role": "system", "content": system_prompt},
					{"role": "user", "content": prompt},
				],
				format=AtomicModel.model_json_schema(),
				stream=on_token is not None or stop_event is not None,
			)
			if on_token is not None or stop_event is not None:
				content_parts = []
				for chunk in response:
					if stop_event is not None and stop_event.is_set():
						response.close()
						break
					content = chunk["message"]["content"]
					if content:
						content_parts.append(content)
						if on_token is not None:
							on_token(content)
				content = "".join(content_parts)
			else:
				content = response["message"]["content"]
			return parse_atomic_model_json(content)
		except Exception as e:
			logging.exception(ERR_MSG)  # noqa: LOG015
			raise AIRequestError(_(f"An error occurred while generating the output: {e}")) from e  # noqa: INT001


	def generate_output(
		self, prompt, system_prompt="", messages_history=None, on_token=None, stop_event=None
	):
		"""
		Génère une sortie en utilisant l'API Ollama basée sur le prompt donné.
		Vérifie d'abord si le serveur est en cours d'exécution, et le démarre si nécessaire.
		"""
		# Check if the server is running before sending the prompt
		if not self._is_server_running():
			logging.info(_("The Ollama server is not active. Attempting to start..."))  # noqa: LOG015
			self._start_server()

		try:
			# Send the prompt to the Ollama server
			# Sends the conversation history (if it exists) or the prompt
			response = chat(
				model=self.model_name,
				messages=messages_history
				if messages_history
				else [
					{"role": "system", "content": system_prompt},
					{"role": "user", "content": prompt},
				],
				stream=on_token is not None or stop_event is not None,
			)
			if on_token is not None or stop_event is not None:
				content_parts = []
				for chunk in response:
					if stop_event is not None and stop_event.is_set():
						response.close()
						break
					content = chunk["message"]["content"]
					if content:
						content_parts.append(content)
						if on_token is not None:
							on_token(content)
				return "".join(content_parts)
			return response["message"]["content"]
		except Exception as e:
			logging.exception(ERR_MSG)  # noqa: LOG015
			raise AIRequestError(_(f"An error occurred while generating the output: {e}")) from e  # noqa: INT001

##########################################################
###
### LM Studio
###
##########################################################
class LMStudioDevsAdapter(DevsAIAdapter):
	"""Adapter for LM Studio's OpenAI-compatible local server."""

	def __init__(self, base_url="http://localhost:1234/v1", model_name="", parent=None):
		super().__init__(parent)
		from openai import OpenAI

		self.base_url = base_url.rstrip("/")
		self.model_name = model_name.strip()
		self.wxparent = parent
		self.api_client = OpenAI(
			base_url=self.base_url,
			api_key="lm-studio",
			timeout=120.0,
			max_retries=0,
		)

	### Timeout (seconds) used by the readiness check
	CONNECT_TIMEOUT = 1.0

	def _server_address(self):
		"""Return the (host, port) pair of the configured LM Studio server."""
		from urllib.parse import urlparse

		parsed = urlparse(self.base_url)
		host = parsed.hostname or "localhost"
		port = parsed.port or (443 if parsed.scheme == "https" else 80)

		return host, port

	def _not_reachable_message(self):
		"""Return an actionable message when the LM Studio server is down."""
		return _(
			"LM Studio server is not reachable at %s. "
			"Open LM Studio, go to Developer -> Start Server, and load a model."
		) % self.base_url

	def ensure_ready(self):
		"""Check that LM Studio is running and serves the selected model."""
		host, port = self._server_address()

		try:
			with socket.create_connection(
				(host, port), timeout=self.CONNECT_TIMEOUT
			):
				pass
		except OSError as error:
			raise AIRequestError(self._not_reachable_message()) from error

		try:
			models = self.get_available_models()
		except Exception as error:
			raise AIRequestError(self._not_reachable_message()) from error

		if not models:
			raise AIRequestError(
				_("LM Studio is reachable, but no model is loaded.")
			)

		if self.model_name not in models:
			raise AIRequestError(
				_(
					"Model '%s' is not loaded in LM Studio. "
					"Available models: %s"
				)
				% (self.model_name, ", ".join(models))
			)

		return True

	def get_available_models(self):
		"""Return the model IDs currently served by LM Studio."""
		return [model.id for model in self.api_client.models.list().data]

	def test_connection(self):
		"""Verify that LM Studio is reachable and the selected model is served."""
		return self.ensure_ready()

	def _wrap_request_error(self, error):
		"""Translate OpenAI client errors into actionable messages."""
		try:
			from openai import APIConnectionError, APITimeoutError

			connection_errors = (APIConnectionError, APITimeoutError)
		except ImportError:
			connection_errors = ()

		if connection_errors and isinstance(error, connection_errors):
			return AIRequestError(self._not_reachable_message())

		return AIRequestError(
			_("An error occurred while generating the output: %s") % error
		)

	@staticmethod
	def _is_unsupported_response_format(error):
		"""Return True when the server rejected the requested ``response_format``.

		Recent LM Studio builds only accept ``json_schema`` or ``text`` and
		answer ``'response_format.type' must be 'json_schema' or 'text'`` when
		``json_object`` is requested. They may also reject ``json_schema`` when
		the loaded model has no structured-output support.
		"""
		message = str(error).lower()
		return (
			"response_format" in message
			or "json_schema" in message
			or "structured output" in message
		)

	@staticmethod
	def _extract_json_text(content):
		"""Return the JSON payload contained in an LLM answer.

		When the request falls back to ``response_format={"type": "text"}`` the
		model may wrap its answer in a Markdown code fence. Strip the fence (or
		any surrounding prose) before validating the payload.
		"""
		if not content:
			return ""

		text = content.strip()
		fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
		if fence:
			return fence.group(1).strip()

		start = text.find("{")
		end = text.rfind("}")
		if start != -1 and end > start:
			return text[start : end + 1]

		return text

	@staticmethod
	def _collect_completion_content(response, on_token=None, stop_event=None):
		"""Return the full text of a streamed or non-streamed completion.

		Some LM Studio models are reasoning models: the final answer is returned
		in ``reasoning_content`` while ``content`` stays empty. Fall back to the
		reasoning text so the answer is never silently lost.
		"""

		def _reasoning_text(message):
			text = getattr(message, "reasoning_content", None)
			if text:
				return text
			extra = getattr(message, "model_extra", None) or {}
			return extra.get("reasoning_content")

		if on_token is None and stop_event is None:
			message = response.choices[0].message
			return message.content or _reasoning_text(message) or ""

		content_parts = []
		reasoning_parts = []
		for chunk in response:
			if stop_event is not None and stop_event.is_set():
				response.close()
				break
			if not chunk.choices:
				continue
			delta = chunk.choices[0].delta
			content = delta.content
			if content:
				content_parts.append(content)
				if on_token is not None:
					on_token(content)
			reasoning = _reasoning_text(delta)
			if reasoning:
				reasoning_parts.append(reasoning)
				if on_token is not None and not content_parts:
					on_token(reasoning)

		return "".join(content_parts) or "".join(reasoning_parts)

	def _request_json_completion(self, messages, on_token=None, stop_event=None):
		"""Request a JSON completion, retrying with plain text when needed."""
		schema = AtomicModel.model_json_schema()
		response_formats = [
			{
				"type": "json_schema",
				"json_schema": {
					"name": "atomic_model",
					"strict": True,
					"schema": schema,
				},
			},
			{"type": "text"},
		]

		stream = on_token is not None or stop_event is not None
		last_error = None

		for response_format in response_formats:
			try:
				response = self.api_client.chat.completions.create(
					model=self.model_name,
					messages=messages,
					response_format=response_format,
					stream=stream,
				)
			except Exception as error:
				if last_error is not None or not self._is_unsupported_response_format(error):
					raise
				logging.warning(  # noqa: LOG015
					"LM Studio rejected response_format %s, retrying with plain text: %s",
					response_format.get("type"),
					error,
				)
				last_error = error
				continue

			return self._collect_completion_content(response, on_token, stop_event)

		raise last_error

	def generate_model_json(self, prompt, on_token=None, stop_event=None):
		system_prompt = self._load_base_prompt(AI_DIR / "json_gen_prompt.txt")
		system_prompt += (
			"\nReturn a single JSON object conforming to this schema:\n"
			+ json.dumps(AtomicModel.model_json_schema())
		)
		messages = [
			{"role": "system", "content": system_prompt},
			{"role": "user", "content": prompt},
		]
		try:
			content = self._request_json_completion(messages, on_token, stop_event)
			payload = self._extract_json_text(content)
			return parse_atomic_model_json(payload)
		except AIRequestError:
			raise
		except ValueError as error:
			logging.exception(_("Validation error"))  # noqa: LOG015
			raise AIRequestError(_("Validation error: %s") % error) from error
		except Exception as error:
			logging.exception(ERR_MSG)  # noqa: LOG015
			raise self._wrap_request_error(error) from error

	def generate_output(
		self, prompt="", system_prompt="", messages_history=None, on_token=None, stop_event=None
	):
		try:
			if not prompt and not messages_history:
				raise ValueError("Prompt cannot be empty")
			response = self.api_client.chat.completions.create(
				model=self.model_name,
				messages=messages_history
				if messages_history
				else [
					{"role": "system", "content": system_prompt},
					{"role": "user", "content": prompt},
				],
				stream=on_token is not None or stop_event is not None,
			)
			return self._collect_completion_content(response, on_token, stop_event)
		except AIRequestError:
			raise
		except ValueError as error:
			logging.exception(_("Validation error"))  # noqa: LOG015
			raise AIRequestError(_("Validation error: %s") % error) from error
		except Exception as error:
			logging.exception(ERR_MSG)  # noqa: LOG015
			raise self._wrap_request_error(error) from error
