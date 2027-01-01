# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# CoupledStructure.py --- Build a coupled model from an AI description.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/11/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
# A DEVSimPy coupled model (a .cmd archive) stores its structure in the
# diagram (.dat): submodels, ports and couplings. This module validates the
# JSON structure proposed by the AI assistant and turns it into real diagram
# shapes (Block and ConnectionShape) so the generated model is usable.
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

import ast
import builtins
import difflib
import json
import os
import pickle
import re
import shutil
import sys
import textwrap
import zipfile

### Names accepted for the coupled model external ports in a connection
INPUT_REFERENCES = frozenset(("__input__", "$input", "input", "__in__", "in"))

OUTPUT_REFERENCES = frozenset(("__output__", "$output", "output", "__out__", "out"))

### Directories never scanned when building the model catalog
SKIP_DIRECTORIES = frozenset(
	(
		"__pycache__",
		".git",
		".hg",
		".svn",
		"node_modules",
	)
)

### Python files that never contain a DEVSimPy model class
SKIP_PYTHON_FILES = frozenset(
	(
		"__init__",
		"plugins",
		"steps",
		"environment",
		"strategies",
		"configuration",
		"sample",
		"Atomic",
		"Coupled",
	)
)

### Maximum number of models exposed to the AI
MAX_CATALOG_SIZE = 200

### How a submodel is obtained:
### - "existing": bind an existing catalog model (default);
### - "copy": adapt an atomic catalog model with similar behavior;
### - "behavior": generate the atomic model from a behavior description;
### - "stub": generate an empty atomic model with the declared ports.
GENERATE_MODES = frozenset(("existing", "copy", "behavior", "stub"))

GENERATE_ALIASES = {
	"": "existing",
	"existing": "existing",
	"catalog": "existing",
	"generate": "behavior",
	"generated": "behavior",
	"ai": "behavior",
	"empty": "stub",
	"placeholder": "stub",
}

### Layout used when the AI does not provide coordinates
DEFAULT_X = 160
DEFAULT_Y = 80
DEFAULT_COLUMN_WIDTH = 180
DEFAULT_ROW_HEIGHT = 130
DEFAULT_COLUMNS = 3


class CoupledStructureError(ValueError):
	"""Raised when a coupled model structure is invalid."""


class TruncatedJSONError(CoupledStructureError):
	"""Raised when the AI answer stops before the end of the JSON object."""


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# JSON helpers
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

### escapes accepted by the JSON grammar after a backslash
JSON_ESCAPES = frozenset('"\\/bfnrtu')

### Python literals that small models write instead of JSON values
JSON_LITERALS = (("True", "true"), ("False", "false"), ("None", "null"))

### characters that may follow the closing quote of a JSON string
JSON_STRING_FOLLOWERS = frozenset(":,}]")

### opening quote -> closing quote (curly quotes included)
JSON_QUOTE_PAIRS = {
	'"': '"',
	"\u201c": "\u201d",
	"\u201d": "\u201d",
	"'": "'",
	"\u2018": "\u2019",
	"\u2019": "\u2019",
}


def _strip_code_fences(text):
	"""Return ``text`` without the markdown fences around a JSON answer."""
	if not text.startswith("```"):
		return text

	lines = [line for line in text.splitlines() if not line.strip().startswith("```")]

	return "\n".join(lines).strip()


def _next_significant(text, index):
	"""Return the index of the next non-space, non-comment character."""
	length = len(text)

	while index < length:
		char = text[index]

		if char.isspace():
			index += 1
			continue

		if char == "/" and index + 1 < length:
			if text[index + 1] == "/":
				index += 2
				while index < length and text[index] not in "\r\n":
					index += 1
				continue

			if text[index + 1] == "*":
				index += 2
				while index + 1 < length and not (
					text[index] == "*" and text[index + 1] == "/"
				):
					index += 1
				index += 2
				continue

		return index

	return length


def _remove_trailing_commas(text):
	"""Return ``text`` without the commas that precede a closing brace or bracket."""
	output = []
	index = 0
	length = len(text)
	in_string = False
	escaped = False

	while index < length:
		char = text[index]

		if in_string:
			if escaped:
				escaped = False
			elif char == "\\":
				escaped = True
			elif char == '"':
				in_string = False
		elif char == '"':
			in_string = True
		elif char == ",":
			following = _next_significant(text, index + 1)

			if following < length and text[following] in "}]":
				index += 1
				continue

		output.append(char)
		index += 1

	return "".join(output)


def _repair_json_text(text):
	"""Return ``text`` with the usual defects of a generated JSON object fixed.

	The repair is purely lexical: markdown fences, comments, trailing commas,
	Python literals (``True``, ``False``, ``None``), single-quoted strings,
	raw control characters inside strings, unescaped inner quotes, curly
	quotes and stray backslashes are corrected. The structure is never
	changed. The returned flag tells whether the answer is truncated.
	"""
	output = []
	index = 0
	length = len(text)
	quote = ""
	closing_quote = ""
	escaped = False
	depth = 0

	while index < length:
		char = text[index]

		if not quote:
			### comments are dropped
			if char == "/" and index + 1 < length:
				if text[index + 1] == "/":
					index += 2
					while index < length and text[index] not in "\r\n":
						index += 1
					continue

				if text[index + 1] == "*":
					index += 2
					while index + 1 < length and not (
						text[index] == "*" and text[index + 1] == "/"
					):
						index += 1
					index += 2
					continue

			### Python literals are replaced by their JSON spelling
			for literal, replacement in JSON_LITERALS:
				if text.startswith(literal, index):
					end = index + len(literal)

					if end >= length or not (text[end].isalnum() or text[end] == "_"):
						output.append(replacement)
						index = end
						break
			else:
				if char in JSON_QUOTE_PAIRS:
					quote = char
					closing_quote = JSON_QUOTE_PAIRS[char]
					output.append('"')
				else:
					if char in "{[":
						depth += 1
					elif char in "}]":
						depth = max(0, depth - 1)

					output.append(char)

				index += 1

			continue

		### inside a string
		if escaped:
			if char == closing_quote and quote != '"':
				output.append(char)
			elif char == '"':
				output.append('\\"')
			elif char in JSON_ESCAPES:
				output.append("\\" + char)
			else:
				output.append("\\\\" + char)

			escaped = False
			index += 1
			continue

		if char == "\\":
			escaped = True
			index += 1
			continue

		if char == closing_quote:
			### a double quote only closes the string when a JSON delimiter
			### follows it: an inner quote of a description is escaped
			if quote == '"':
				following = _next_significant(text, index + 1)

				if following < length and text[following] not in JSON_STRING_FOLLOWERS:
					output.append('\\"')
					index += 1
					continue

			output.append('"')
			quote = ""
			closing_quote = ""
			index += 1
			continue

		if quote != '"' and char == '"':
			output.append('\\"')
		elif char == "\n":
			output.append("\\n")
		elif char == "\r":
			output.append("\\r")
		elif char == "\t":
			output.append("\\t")
		elif ord(char) < 0x20:
			output.append(f"\\u{ord(char):04x}")
		else:
			output.append(char)

		index += 1

	truncated = bool(quote) or depth > 0
	repaired = "".join(output)

	return _remove_trailing_commas(repaired), truncated


def parse_json_object(raw):
	"""Return the first JSON object found in an AI response.

	Providers often wrap JSON in markdown fences or add a short sentence
	around it, so the outermost braces are used when a direct parse fails.
	Small local models also return JSON that is only slightly broken (trailing
	commas, comments, Python literals, single quotes, unescaped quotes or raw
	newlines): those defects are repaired locally before the answer is
	rejected, which avoids a whole repair round-trip with the model.
	"""
	if not isinstance(raw, str) or not raw.strip():
		raise CoupledStructureError("The AI response is empty.")

	text = _strip_code_fences(raw.strip().lstrip("\ufeff"))

	try:
		data = json.loads(text)
	except json.JSONDecodeError:
		data = None

	if data is None:
		start = text.find("{")
		end = text.rfind("}")

		if start < 0:
			raise CoupledStructureError("The AI response does not contain a JSON object.")

		candidate = text[start : end + 1] if end > start else text[start:]
		repaired, truncated = _repair_json_text(candidate)

		try:
			data = json.loads(repaired)
		except json.JSONDecodeError as error:
			if truncated:
				raise TruncatedJSONError(
					"The AI response was cut off before the end of the JSON "
					"object: the answer is incomplete."
				) from error

			raise CoupledStructureError(
				f"The AI response is not valid JSON: {error}"
			) from error

	if not isinstance(data, dict):
		raise CoupledStructureError("The AI response must be a JSON object.")

	return data


def _first_value(mapping, keys, default=None):
	"""Return the first non-empty value among ``keys``."""
	for key in keys:
		if key in mapping:
			value = mapping[key]
			if value is not None and value != "":
				return value
	return default


def _as_int(value, default=0, minimum=0):
	"""Convert ``value`` to an int, clamped to ``minimum``."""
	try:
		value = int(value)
	except (TypeError, ValueError):
		return default

	return max(minimum, value)


def _as_float(value, default=None):
	"""Convert ``value`` to a float, or return ``default``."""
	try:
		return float(value)
	except (TypeError, ValueError):
		return default


def _is_input_reference(reference):
	"""Return True when ``reference`` denotes the coupled model inputs."""
	return str(reference or "").strip().lower() in INPUT_REFERENCES


def _is_output_reference(reference):
	"""Return True when ``reference`` denotes the coupled model outputs."""
	return str(reference or "").strip().lower() in OUTPUT_REFERENCES


def _sanitize_identifier(value, fallback="GeneratedModel"):
	"""Return a valid Python identifier built from ``value``."""
	text = "".join(
		character if (character.isalnum() or character == "_") else "_"
		for character in str(value or "")
	)

	text = text.strip("_")

	if not text:
		text = fallback

	if text[0].isdigit():
		text = f"_{text}"

	return text


def generated_submodel_name(coupled_name, label):
	"""Return the class/archive stem used for a generated submodel."""
	return _sanitize_identifier(f"{coupled_name}_{label}", "GeneratedModel")


def generated_submodel_class_name(label):
	"""Return the Python class name of a generated submodel.

	The class is named after the submodel label because it must be the same
	as the name of its code block in the coupled model diagram.
	"""
	return _sanitize_identifier(label, "GeneratedModel")


def _class_name_from_code(code):
	"""Return the first top-level class declared in ``code``."""
	try:
		tree = ast.parse(code)
	except (SyntaxError, ValueError):
		return None

	for node in tree.body:
		if isinstance(node, ast.ClassDef):
			return node.name

	return None


def _rename_class(code, old_name, new_name):
	"""Rename the class ``old_name`` to ``new_name`` in ``code``."""
	if not old_name or old_name == new_name:
		return code

	return re.sub(
		rf"\bclass\s+{re.escape(old_name)}\b",
		f"class {new_name}",
		code,
		count=1,
	)


### Methods every generated atomic DEVSimPy model must provide
REQUIRED_ATOMIC_METHODS = (
	"__init__",
	"extTransition",
	"intTransition",
	"outputFnc",
	"timeAdvance",
)

### Safe defaults used when the AI omitted one of the DEVS hooks
DEFAULT_ATOMIC_METHODS = {
	"__init__": (
		"def __init__(self):",
		"\tDomainBehavior.__init__(self)",
		'\tself.initPhase("IDLE", INFINITY)',
	),
	"extTransition": (
		'@transition("external")',
		"def extTransition(self, *args):",
		"\treturn self.getState()",
	),
	"intTransition": (
		'@transition("internal")',
		"def intTransition(self):",
		"\treturn self.getState()",
	),
	"outputFnc": (
		'@handler("output")',
		"def outputFnc(self):",
		"\treturn {}",
	),
	"timeAdvance": (
		'@handler("time_advance")',
		"def timeAdvance(self):",
		"\treturn self.getSigma()",
	),
}


def _base_name(base):
	"""Return the simple name of a class base expression when available."""
	if isinstance(base, ast.Name):
		return base.id
	if isinstance(base, ast.Attribute):
		return base.attr
	return ""


def _class_inherits_domain_behavior(class_node):
	"""Return True when ``class_node`` directly inherits DomainBehavior."""
	return any(
		_base_name(base) == "DomainBehavior" for base in class_node.bases
	)


def _method_calls_base_init(method_node, class_node):
	"""Return True when ``method_node`` already calls its base constructor."""
	base_names = {
		_base_name(base) for base in class_node.bases if _base_name(base)
	}

	for child in ast.walk(method_node):
		if not isinstance(child, ast.Call):
			continue

		func = child.func
		if not isinstance(func, ast.Attribute) or func.attr != "__init__":
			continue

		value = func.value
		if (
			isinstance(value, ast.Call)
			and isinstance(value.func, ast.Name)
			and value.func.id == "super"
		):
			return True

		if isinstance(value, ast.Name) and (
			value.id == "super" or value.id in base_names
		):
			return True

		if isinstance(value, ast.Attribute) and value.attr in base_names:
			return True

	return False


def _base_init_call(class_node):
	"""Return the statement that initializes the base class."""
	for base in class_node.bases:
		name = _base_name(base)
		if isinstance(base, ast.Name) and name and name != "object":
			return f"{name}.__init__(self)"
	return "super().__init__()"


def _expand_single_line_class(code, class_name=None):
	"""Expand ``class X(Base): pass`` into a regular indented class block."""
	try:
		tree = ast.parse(code)
	except (SyntaxError, ValueError, TypeError):
		return code

	class_node = None
	for node in tree.body:
		if isinstance(node, ast.ClassDef) and (
			class_name is None or node.name == class_name
		):
			class_node = node
			break

	if class_node is None or not class_node.body:
		return code

	if class_node.body[0].lineno != class_node.lineno:
		return code

	lines = code.split("\n")
	index = class_node.lineno - 1
	line = lines[index]
	colon = line.find(":")
	if colon < 0:
		return code

	suite = line[colon + 1 :].strip()
	if not suite:
		return code

	lines[index] = line[: colon + 1]
	lines.insert(index + 1, f"\t{suite}")
	return "\n".join(lines)


def _ensure_python_import(code, name, import_line):
	"""Add ``import_line`` when ``name`` is used but not imported."""
	try:
		tree = ast.parse(code)
	except (SyntaxError, ValueError, TypeError):
		return code

	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			for alias in node.names:
				if (alias.asname or alias.name) == name:
					return code
				if alias.asname and alias.name.endswith(f".{name}"):
					return code
		elif isinstance(node, ast.ImportFrom):
			for alias in node.names:
				if (alias.asname or alias.name) == name:
					return code

	lines = code.split("\n")
	insert_at = 0
	for index, line in enumerate(lines):
		if line.strip().startswith("from __future__ import"):
			insert_at = index + 1
	lines.insert(insert_at, import_line)
	return "\n".join(lines)


def _ensure_base_initialization(code, class_node):
	"""Make sure ``__init__`` calls the DEVSimPy base constructor."""
	init_node = None
	for child in class_node.body:
		if isinstance(child, ast.FunctionDef) and child.name == "__init__":
			init_node = child
			break

	if init_node is None or _method_calls_base_init(init_node, class_node):
		return code

	lines = code.split("\n")
	def_index = init_node.lineno - 1
	def_line = lines[def_index]
	def_indent = def_line[: len(def_line) - len(def_line.lstrip(" \t"))]
	call = _base_init_call(class_node)

	body = init_node.body
	if body and getattr(body[0], "lineno", 0) == init_node.lineno:
		colon = def_line.find(":")
		if colon >= 0:
			suite = def_line[colon + 1 :].strip()
			if suite:
				lines[def_index] = def_line[: colon + 1]
				lines.insert(def_index + 1, f"{def_indent}\t{call}")
				lines.insert(def_index + 2, f"{def_indent}\t{suite}")
				return "\n".join(lines)
		return code

	insert_index = None
	insert_indent = None
	first_index = 0

	if (
		body
		and isinstance(body[0], ast.Expr)
		and isinstance(getattr(body[0], "value", None), ast.Constant)
		and isinstance(body[0].value.value, str)
	):
		first_index = 1

	if first_index < len(body):
		target = body[first_index]
		insert_index = target.lineno - 1
		body_line = lines[insert_index]
		insert_indent = body_line[
			: len(body_line) - len(body_line.lstrip(" \t"))
		]
	elif body:
		target = body[-1]
		insert_index = getattr(target, "end_lineno", target.lineno) or target.lineno
		target_line = lines[target.lineno - 1]
		insert_indent = target_line[
			: len(target_line) - len(target_line.lstrip(" \t"))
		]

	if insert_index is None:
		insert_index = init_node.end_lineno or init_node.lineno

	if not insert_indent:
		insert_indent = f"{def_indent}\t"

	lines.insert(insert_index, f"{insert_indent}{call}")
	return "\n".join(lines)


def _normalize_peek_poke_port_arguments(code):
	"""Use port objects instead of integer indices in peek/poke calls.

	DEVSimPy's ``peek``/``poke`` helpers expect entries from ``IPorts`` and
	``OPorts``. Small models sometimes write ``self.peek(0, *args)``; left
	as-is, the model compiles and loads but fails at simulation time.
	"""
	code = re.sub(
		r"(\bself\.peek\(\s*)(\d+)(\s*(?:,|\)))",
		lambda match: (
			f"{match.group(1)}self.IPorts[{match.group(2)}]{match.group(3)}"
		),
		code,
	)
	return re.sub(
		r"(\bself\.poke\(\s*)(\d+)(\s*(?:,|\)))",
		lambda match: (
			f"{match.group(1)}self.OPorts[{match.group(2)}]{match.group(3)}"
		),
		code,
	)


def _ast_node_offset(code, node, end=False):
	"""Return the character offset of an AST node in ``code``."""
	lineno = node.end_lineno if end else node.lineno
	column = node.end_col_offset if end else node.col_offset
	if not lineno:
		return None
	lines = code.splitlines(keepends=True)
	prefix = "".join(lines[: lineno - 1])
	line = lines[lineno - 1]
	### ast column offsets are UTF-8 byte offsets
	line_prefix = line.encode("utf-8")[:column].decode("utf-8", "ignore")
	return len(prefix) + len(line_prefix)


def _replace_ast_spans(code, replacements):
	"""Replace ``(start, end)`` spans of ``code`` from right to left."""
	for start, end, replacement in sorted(replacements, reverse=True):
		code = f"{code[:start]}{replacement}{code[end:]}"
	return code


def _is_infinity_literal(node):
	"""Return True for a quoted ``INFINITY`` literal used as a delay."""
	if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
		return False
	return node.value.strip().upper() in ("INFINITY", "+INFINITY", "SELF.INFINITY")


def _normalize_quoted_infinity(code):
	"""Replace quoted ``INFINITY`` delay arguments by the built-in constant.

	LLMs sometimes emit ``self.initPhase("Red", "INFINITY")`` although the
	delay must be the numeric ``INFINITY`` constant. Other string literals
	(message payloads, comments, docstrings) are left untouched.
	"""
	try:
		tree = ast.parse(code)
	except (SyntaxError, ValueError, TypeError):
		return code

	replacements = []

	for node in ast.walk(tree):
		if isinstance(node, ast.Call):
			function = node.func
			name = None
			if isinstance(function, ast.Attribute):
				name = function.attr
			elif isinstance(function, ast.Name):
				name = function.id
			if name not in ("initPhase", "holdIn"):
				continue

			delay_nodes = []
			if len(node.args) >= 2:
				delay_nodes.append(node.args[1])
			for keyword in node.keywords:
				if keyword.arg == "sigma":
					delay_nodes.append(keyword.value)

			for delay in delay_nodes:
				if _is_infinity_literal(delay):
					start = _ast_node_offset(code, delay)
					end = _ast_node_offset(code, delay, end=True)
					if start is not None and end is not None:
						replacements.append((start, end, "INFINITY"))

		if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
			node.name == "timeAdvance"
		):
			for child in ast.walk(node):
				if (
					isinstance(child, ast.Return)
					and _is_infinity_literal(child.value)
				):
					start = _ast_node_offset(code, child.value)
					end = _ast_node_offset(code, child.value, end=True)
					if start is not None and end is not None:
						replacements.append((start, end, "INFINITY"))

	if not replacements:
		return code

	return _replace_ast_spans(code, replacements)


def missing_atomic_methods(code, class_name=None):
	"""Return the required DEVS hooks missing from a generated atomic model."""
	try:
		tree = ast.parse(code)
	except (SyntaxError, ValueError, TypeError):
		return list(REQUIRED_ATOMIC_METHODS)

	classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
	if not classes:
		return list(REQUIRED_ATOMIC_METHODS)

	class_node = next(
		(node for node in classes if node.name == class_name),
		classes[0],
	)
	names = {
		child.name
		for child in class_node.body
		if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
	}
	return [name for name in REQUIRED_ATOMIC_METHODS if name not in names]


def complete_generated_atomic_code(code, class_name=None):
	"""Repair a generated atomic DEVSimPy source without replacing it.

	The repair is intentionally deterministic and limited to safe fixes:
	normalizing indentation, adding the missing DomainBehavior/Message
	imports, expanding a single-line class, ensuring ``__init__`` calls the
	base constructor, using port objects in peek/poke calls, replacing quoted
	``INFINITY`` delays by the constant, and filling missing DEVS hooks with
	inert defaults. Other generated method bodies are never rewritten.
	"""
	if not code:
		return code

	repaired = normalize_code_indentation(code)
	repaired = _expand_single_line_class(repaired, class_name=class_name)

	try:
		tree = ast.parse(repaired)
	except (SyntaxError, ValueError, TypeError):
		return repaired

	classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
	if not classes:
		return repaired

	class_node = next(
		(node for node in classes if node.name == class_name),
		classes[0],
	)
	if not _class_inherits_domain_behavior(class_node):
		return repaired

	repaired = _ensure_python_import(
		repaired,
		"DomainBehavior",
		"from DomainInterface import DomainBehavior",
	)

	uses_message = any(
		isinstance(node, ast.Name) and node.id == "Message"
		for node in ast.walk(tree)
	)
	if uses_message:
		repaired = _ensure_python_import(
			repaired,
			"Message",
			"from DomainInterface.Object import Message",
		)

	try:
		tree = ast.parse(repaired)
		class_node = next(
			(
				node
				for node in tree.body
				if isinstance(node, ast.ClassDef)
				and node.name == class_node.name
			),
			next(
				(node for node in tree.body if isinstance(node, ast.ClassDef)),
				None,
			),
		)
	except (SyntaxError, ValueError, TypeError):
		return repaired

	if class_node is None:
		return repaired

	repaired = _ensure_base_initialization(repaired, class_node)

	try:
		tree = ast.parse(repaired)
		class_node = next(
			(
				node
				for node in tree.body
				if isinstance(node, ast.ClassDef)
				and node.name == class_node.name
			),
			next(
				(node for node in tree.body if isinstance(node, ast.ClassDef)),
				None,
			),
		)
	except (SyntaxError, ValueError, TypeError):
		return repaired

	if class_node is None:
		return repaired

	repaired = _normalize_peek_poke_port_arguments(repaired)
	repaired = _normalize_quoted_infinity(repaired)

	try:
		tree = ast.parse(repaired)
		class_node = next(
			(
				node
				for node in tree.body
				if isinstance(node, ast.ClassDef)
				and node.name == class_node.name
			),
			next(
				(node for node in tree.body if isinstance(node, ast.ClassDef)),
				None,
			),
		)
	except (SyntaxError, ValueError, TypeError):
		return repaired

	if class_node is None:
		return repaired

	missing = missing_atomic_methods(repaired, class_name=class_node.name)
	if not missing:
		return repaired

	lines = repaired.split("\n")
	method_indent = ""
	for child in class_node.body:
		if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
			def_line = lines[child.lineno - 1]
			method_indent = def_line[
				: len(def_line) - len(def_line.lstrip(" \t"))
			]
			break

	if not method_indent:
		for child in class_node.body:
			body_line = lines[child.lineno - 1]
			indent = body_line[: len(body_line) - len(body_line.lstrip(" \t"))]
			if indent:
				method_indent = indent
				break

	if not method_indent:
		method_indent = "\t"

	insert_index = getattr(class_node, "end_lineno", None) or class_node.lineno
	new_lines = []

	for method_name in missing:
		new_lines.append("")
		for raw_line in DEFAULT_ATOMIC_METHODS[method_name]:
			new_lines.append(
				f"{method_indent}{raw_line}" if raw_line else ""
			)

	lines[insert_index:insert_index] = new_lines
	return "\n".join(lines)


### a Markdown fence opened anywhere, with or without a language tag
CODE_FENCE_PATTERN = re.compile(
	r"```[ \t]*(?:python|py)?[ \t]*\n(.*?)(?:\n[ \t]*```|```|\Z)",
	re.DOTALL | re.IGNORECASE,
)

### a line that starts actual Python code (used to drop leading prose)
CODE_START_PATTERN = re.compile(
	r"^[ \t]*(?:from\s+\S+\s+import|import\s+\S|class\s+\w|def\s+\w|@\w)",
)


def _code_from_markdown(text):
	"""Return the Python code contained in a Markdown fence.

	The fence may start anywhere in the answer (some models add a sentence
	before it), and the language tag is optional. When several blocks are
	present, the one declaring a class is preferred.
	"""
	blocks = CODE_FENCE_PATTERN.findall(text)

	if not blocks:
		### remove the stray fence lines left by an unclosed block
		return re.sub(r"^[ \t]*```[^\n]*$", "", text, flags=re.MULTILINE)

	for block in blocks:
		if re.search(r"^[ \t]*class\s+\w+", block, re.MULTILINE):
			return block

	return max(blocks, key=len)


def _strip_leading_prose(text):
	"""Return ``text`` from its first Python statement."""
	lines = str(text or "").split("\n")

	for index, line in enumerate(lines):
		if CODE_START_PATTERN.match(line):
			return "\n".join(lines[index:])

	return "\n".join(lines)


def normalize_code_indentation(code):
	"""Return ``code`` with its leading whitespace rewritten as tabs.

	The block structure is preserved: a line indented deeper than the
	previous meaningful line opens a level, a line indented like an
	enclosing line returns to that level. Mixed tabs and spaces (a frequent
	LLM defect) are accepted, and the alignment inside parentheses does not
	affect the levels.
	"""
	lines = str(code or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
	widths = []

	for line in lines:
		if not line.strip():
			widths.append(None)
			continue

		expanded = line.expandtabs(4)
		widths.append(len(expanded) - len(expanded.lstrip(" ")))

	### (indentation width, block level) of the enclosing blocks
	stack = [(0, 0)]
	normalized = []

	for line, width in zip(lines, widths):
		if width is None:
			normalized.append("")
			continue

		if width == 0:
			normalized.append(line.lstrip(" \t"))
			continue

		while len(stack) > 1 and width < stack[-1][0]:
			stack.pop()

		if width == stack[-1][0]:
			level = stack[-1][1]
		else:
			level = stack[-1][1] + 1
			stack.append((width, level))

		normalized.append("\t" * level + line.lstrip(" \t"))

	return "\n".join(normalized)


def _dedent_class_block(text):
	"""Move a class declaration nested in prose back to column zero."""
	match = re.search(r"^([ \t]+)class\s+\w+", text, re.MULTILINE)

	if not match:
		return text

	prefix = match.group(1)
	lines = []

	for line in text.split("\n"):
		lines.append(line.removeprefix(prefix))

	return "\n".join(lines)


def _wrap_in_class(text, class_name):
	"""Wrap top-level methods in the expected atomic model class.

	Some models forget the class declaration and only return the DEVS
	methods. The imports are kept at module level and the remaining code
	becomes the class body.
	"""
	if re.search(r"^[ \t]*class\s+\w+", text, re.MULTILINE):
		return text

	lines = text.split("\n")
	split = 0

	while split < len(lines):
		stripped = lines[split].strip()

		if not stripped or stripped.startswith("#") or re.match(
			r"^(?:from\s+\S+\s+import|import\s+\S)",
			lines[split],
		):
			split += 1
			continue

		break

	header = lines[:split]
	body = lines[split:]

	while body and not body[0].strip():
		body.pop(0)

	if not body or not any(
		re.match(r"^[ \t]*(?:def\s+\w|@\w)", line) for line in body
	):
		return text

	if not any("DomainBehavior" in line for line in header):
		header.append("from DomainInterface import DomainBehavior")

	class_name = _sanitize_identifier(class_name, "GeneratedModel")
	header += ["", f"class {class_name}(DomainBehavior):"]
	body = ["\t" + line if line.strip() else line for line in body]

	return "\n".join(header + body)


def sanitize_generated_code(code, class_name=None):
	"""Return a compilable atomic source from an AI-generated answer.

	LLMs sometimes wrap the answer in a Markdown fence, add a sentence before
	the code, indent the whole block, or mix spaces and tabs. The usual
	defects are repaired candidate by candidate; every candidate is compiled
	and must declare a class. An empty string is returned when no candidate is
	valid Python, so the caller can fall back to an empty atomic model.
	"""
	text = (
		str(code or "")
		.replace("\r\n", "\n")
		.replace("\r", "\n")
		.replace("\ufeff", "")
		.replace("\u200b", "")
		.strip("\n")
	)

	if not text.strip():
		return ""

	candidates = []

	def add(candidate):
		if not candidate:
			return

		candidate = candidate.strip("\n")

		if candidate.strip() and candidate not in candidates:
			candidates.append(candidate)

	bases = [text]
	fenced = _code_from_markdown(text)

	if fenced != text:
		bases.append(fenced)

	for base in bases:
		tabs = normalize_code_indentation(base)
		code_only = _strip_leading_prose(base)
		add(base)
		add(_dedent_class_block(base))
		add(textwrap.dedent(base))
		add(textwrap.dedent(code_only))
		add(tabs)
		add(_dedent_class_block(tabs))
		add(normalize_code_indentation(_strip_leading_prose(tabs)))
		add(_wrap_in_class(normalize_code_indentation(textwrap.dedent(code_only)), class_name))

	for candidate in candidates:
		try:
			compile(candidate, "<generated>", "exec")
		except (SyntaxError, ValueError, TypeError):
			continue

		if _class_name_from_code(candidate) is None:
			continue

		completed = complete_generated_atomic_code(candidate, class_name=class_name)

		try:
			compile(completed, "<generated>", "exec")
		except (SyntaxError, ValueError, TypeError):
			continue

		### generated archives keep the usual trailing newline of a Python file
		return completed if completed.endswith("\n") else f"{completed}\n"

	return ""


def _normalize_generate_mode(raw_submodel):
	"""Return the validated ``generate`` mode of a raw submodel."""
	mode = str(raw_submodel.get("generate", "existing") or "existing").strip().lower()
	mode = GENERATE_ALIASES.get(mode, mode)

	if mode not in GENERATE_MODES:
		raise CoupledStructureError(
			f"Unknown generate mode '{mode}'. Use one of: "
			f"{', '.join(sorted(GENERATE_MODES))}."
		)

	return mode


def stub_atomic_code(class_name, inputs=1, outputs=1):
	"""Return a complete, empty atomic DEVSimPy model.

	The generated stub only declares the DEVS functions; its ports are
	created by DEVSimPy from the diagram metadata, as for any CodeBlock.
	"""
	class_name = _sanitize_identifier(class_name, "GeneratedModel")

	return f'''# -*- coding: utf-8 -*-

"""
 Name:                  {class_name}.py
 Model description:     Generated stub ({inputs} input(s), {outputs} output(s))
 Organization:          DEVSimPy
 License:               GPL v3.0
"""

### Specific import ------------------------------------------------------------
from DomainInterface import DomainBehavior
from DomainInterface.Object import Message

### Model class ----------------------------------------------------------------
class {class_name}(DomainBehavior):
	"""Empty atomic model generated for a coupled model submodel."""

	def __init__(self):
		"""Constructor."""
		DomainBehavior.__init__(self)

		self.initPhase("IDLE", INFINITY)

	@transition("external")
	def extTransition(self, *args):
		"""DEVS external transition function."""
		return self.getState()

	@handler("output")
	def outputFnc(self):
		"""DEVS output function."""
		if len(self.OPorts) > 0:
			self.poke(self.OPorts[0], Message(1, self.timeNext))
		return {{}}

	@transition("internal")
	def intTransition(self):
		"""DEVS internal transition function."""
		return self.getState()

	@handler("time_advance")
	def timeAdvance(self):
		"""DEVS time advance function."""
		return self.getSigma()

	def finish(self, msg):
		"""Function called just before the end of the simulation."""
		pass
'''


def atomic_submodel_prompt(submodel, coupled_name):
	"""Return the atomic-model prompt used to generate a submodel behavior."""
	label = str(submodel.get("label") or "Submodel").strip()
	class_name = generated_submodel_class_name(label)
	inputs = _as_int(submodel.get("inputs"), 1)
	outputs = _as_int(submodel.get("outputs"), 1)
	behavior = str(
		_first_value(
			submodel,
			("behavior", "behaviour", "specification", "description"),
			"",
		)
		or ""
	).strip()

	lines = [
		f"Create an atomic DEVSimPy model whose Python class is '{class_name}'.",
		f"It has {inputs} input port(s) and {outputs} output port(s).",
	]

	if behavior:
		lines.append("")
		lines.append("Behavior to implement:")
		lines.append(behavior)

	if _normalize_generate_mode(submodel) == "copy":
		source_model = str(
			submodel.get("source_model") or submodel.get("model") or ""
		).strip()
		if source_model:
			lines.append("")
			lines.append(
				f"A similar library model, '{source_model}', is provided as "
				"starting source. Adapt its code to implement the requested "
				"behavior."
			)

	lines.append("")
	lines.append(
		f"Naming rule: the class must inherit from DomainBehavior and must be "
		f"named exactly '{class_name}', like the code block that represents "
		"this submodel in the coupled model diagram. Do not add a prefix or a "
		"suffix to the class name."
	)

	lines.append("")
	lines.append(
		"The model is a submodel of the coupled model "
		f"'{coupled_name}'. Implement the behavior described above; do not "
		"create ports in the constructor because DEVSimPy creates them from "
		"the diagram metadata."
	)

	return "\n".join(lines)


def generate_submodel_code(
	submodel,
	coupled_name,
	adapter,
	on_token=None,
	stop_event=None,
	catalog=None,
):
	"""Generate atomic source for a ``behavior`` or ``copy`` submodel.

	The adapter is used twice, exactly like the atomic-model wizard: once to
	obtain the model specification (JSON) and once to generate the code.
	"""
	generate_mode = _normalize_generate_mode(submodel)
	source_entry = None
	source_code = None
	if generate_mode == "copy":
		source_reference = submodel.get("source_model") or submodel.get("model")
		source_entry = _resolve_model_reference(
			source_reference,
			_catalog_index(catalog),
		)
		if source_entry.get("kind") != "atomic":
			raise CoupledStructureError(
				f"Cannot copy non-atomic model '{source_reference}'."
			)

		source_code = _read_catalog_model_source(source_entry)
		submodel["source_model"] = (
			source_entry.get("model") or source_entry.get("name")
		)
		submodel["source_archive"] = source_entry.get("archive", "")

	model_json = adapter.generate_model_json(
		atomic_submodel_prompt(submodel, coupled_name),
		on_token=on_token,
		stop_event=stop_event,
	)

	if stop_event is not None and stop_event.is_set():
		return ""

	if not isinstance(model_json, dict):
		raise TypeError(str(model_json))

	if source_code is not None:
		specifications = model_json.get("specifications")
		if not isinstance(specifications, dict):
			raise TypeError("The generated model specification must be a dict.")

		specifications["starting_source_code"] = source_code

	### The generated class must be named like its code block. Force the
	### model name used by the code generator instead of trusting the LLM.
	specifications = model_json.get("specifications")
	if isinstance(specifications, dict):
		specifications["model_name"] = generated_submodel_class_name(
			submodel.get("label") or "Submodel"
		)
		### port counts in the structure are authoritative for the submodel
		specifications["input_port"] = _as_int(submodel.get("inputs", 1), 1)
		specifications["output_port"] = _as_int(submodel.get("outputs", 1), 1)

	code = adapter.generate_model_code(
		model_json,
		on_token=on_token,
		stop_event=stop_event,
	)

	if stop_event is not None and stop_event.is_set():
		return ""

	### the LLM answer may be wrapped, indented or mixed with prose: repair it
	### now so a malformed answer never reaches the archive compile check
	sanitized = sanitize_generated_code(
		code,
		class_name=generated_submodel_class_name(submodel.get("label") or "Submodel"),
	)

	if not sanitized:
		raise CoupledStructureError(
			f"The code generated for submodel '{submodel.get('label') or 'Submodel'}' "
			"is not valid Python."
		)

	return sanitized



## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Model catalog
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def _classify_python_model(path):
	"""Return ``(class_name, kind)`` for a DEVSimPy model file.

	The file is parsed (not imported) so scanning the library has no side
	effect on the running application.
	"""
	try:
		with open(path, "r", encoding="utf-8", errors="ignore") as stream:
			tree = ast.parse(stream.read(), filename=path)
	except (OSError, SyntaxError, ValueError):
		return None

	for node in ast.walk(tree):
		if not isinstance(node, ast.ClassDef):
			continue

		for base in node.bases:
			if isinstance(base, ast.Name):
				base_name = base.id
			elif isinstance(base, ast.Attribute):
				base_name = base.attr
			else:
				continue

			if base_name == "DomainBehavior":
				return node.name, "atomic"
			if base_name == "DomainStructure":
				return node.name, "coupled"

	return None


def _catalog_roots():
	"""Return the directories scanned to build the model catalog."""
	roots = []

	domain_path = getattr(builtins, "DOMAIN_PATH", None)
	if domain_path:
		roots.append(domain_path)

	try:
		from Utilities import getTopLevelWindow

		main_window = getTopLevelWindow()
		export_paths = getattr(main_window, "exportPathsList", None) or []
		for path in export_paths:
			if path and path not in roots:
				roots.append(path)
	except Exception:  # noqa: S110
		pass

	return [root for root in roots if root and os.path.isdir(root)]


def build_model_catalog(roots=None, limit=MAX_CATALOG_SIZE):
	"""Return the DEVSimPy models available to compose a coupled model.

	Each entry is a dict with ``name``, ``kind``, ``python_path``, ``archive``,
	``inputs`` and ``outputs``. Archives (.amd/.cmd) are resolved to the python
	entry they embed; plain .py files are classified by parsing their base
	class, so no model is imported.
	"""
	import ZipManager

	search_roots = roots if roots is not None else _catalog_roots()

	catalog = []
	seen_names = set()

	for root in search_roots:
		for dirpath, dirnames, filenames in os.walk(root):
			dirnames[:] = sorted(
				name for name in dirnames if name not in SKIP_DIRECTORIES
			)

			for filename in sorted(filenames):
				lower_name = filename.lower()
				stem = os.path.splitext(filename)[0]
				key = stem.lower()

				if key in seen_names:
					continue

				if lower_name.endswith((".amd", ".cmd")):
					archive = os.path.join(dirpath, filename)

					try:
						python_entry = ZipManager.getPythonModelFileName(archive)
					except Exception:  # noqa: S112
						continue

					if not python_entry:
						continue

					catalog.append(
						{
							"name": stem,
							"kind": "coupled"
							if lower_name.endswith(".cmd")
							else "atomic",
							"python_path": os.path.join(archive, python_entry),
							"archive": archive,
							"inputs": 1,
							"outputs": 1,
						}
					)
					seen_names.add(key)

				elif lower_name.endswith(".py") and stem not in SKIP_PYTHON_FILES:
					path = os.path.join(dirpath, filename)
					info = _classify_python_model(path)

					if info is None:
						continue

					class_name, kind = info
					catalog.append(
						{
							"name": stem,
							"model": class_name,
							"kind": kind,
							"python_path": path,
							"archive": "",
							"inputs": 1,
							"outputs": 1,
						}
					)
					seen_names.add(key)

				if len(catalog) >= limit:
					return catalog

	return catalog


def catalog_for_prompt(catalog):
	"""Return a compact, JSON-friendly view of the catalog for the AI."""
	return [
		{
			"name": entry.get("name"),
			"kind": entry.get("kind", "atomic"),
			"inputs": entry.get("inputs", 1),
			"outputs": entry.get("outputs", 1),
		}
		for entry in catalog or []
	]


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Prompt
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def coupled_system_prompt(catalog=None, generate_atomic_code=True):
	"""Return the system prompt used to generate a coupled model structure.

	When ``generate_atomic_code`` is False the assistant returns the structure
	only: a submodel missing from the catalog is declared as a ``stub`` and no
	atomic model code is generated.
	"""
	available = json.dumps(
		catalog_for_prompt(catalog),
		indent=2,
		ensure_ascii=False,
	)

	if generate_atomic_code:
		generate_rules = """2. Every submodel must declare how it is obtained with "generate":
   - "existing" (default): "model" must be one of the catalog names above.
     Use it when a catalog model already implements the requested behavior
     exactly; it remains a direct reference to the library model.
   - "copy": "model" must be a similar atomic catalog model. Include a
     precise "behavior" description; the wizard copies its source and adapts
     it to the requested behavior without modifying the library model.
   - "behavior": the submodel does not exist in the catalog but its behavior
     is described in the request. Provide a precise "behavior" description
     (inputs, outputs, state, timing, message content). Do not provide a
     "model" name: the wizard generates the atomic model code from
     "behavior".
   - "stub": the submodel does not exist and no behavior is described.
     The wizard creates an empty atomic model with the declared ports.
3. Never bind a described behavior to an unrelated catalog model. If a
   catalog model has similar logic but needs changes, use
   "generate": "copy" and provide that model name plus a precise "behavior"
   description. When no catalog model is similar, use "generate": "behavior".
   Only use "stub" when the request gives no behavior at all."""
		generate_example = """Another mistake to avoid: the request describes a "Formatter" that converts
tokens, but the catalog only contains an unrelated "Converter". Do not use
"Converter"; answer with:
  {"label": "Formatter", "generate": "behavior", "behavior": "converts ...",
    "inputs": 1, "outputs": 1}"""
		generate_json_example = """    {
      "label": "Formatter1",
      "generate": "behavior",
      "behavior": "receives a token and changes its shape according to its color",
      "inputs": 1,
      "outputs": 1,
      "x": 340,
      "y": 80
    }"""
	else:
		generate_rules = """2. Every submodel must declare how it is obtained with "generate":
   - "existing" (default): "model" must be one of the catalog names above.
     Use it when a catalog model already implements the requested behavior.
   - "stub": the submodel does not exist in the catalog. The wizard creates
     an empty atomic model with the declared ports and the user writes its
     behavior later.
   Atomic model code generation is disabled for this request: never use
   "generate": "behavior" or "generate": "copy".
3. Never bind a described behavior to an unrelated catalog model. When the
   request describes what a submodel does and no catalog model does exactly
   that, use "generate": "stub" so an empty atomic model with the declared
   ports is created."""
		generate_example = """Another mistake to avoid: the request describes a "Formatter" that converts
tokens, but the catalog only contains an unrelated "Converter". Do not use
"Converter"; answer with:
  {"label": "Formatter", "generate": "stub", "inputs": 1, "outputs": 1}"""
		generate_json_example = """    {
      "label": "Formatter1",
      "generate": "stub",
      "inputs": 1,
      "outputs": 1,
      "x": 340,
      "y": 80
    }"""

	return f"""You are an expert in DEVS coupled models built with DEVSimPy.

A DEVSimPy coupled model is a structure (DomainStructure) made of:
- submodels, each being either an existing DEVSimPy model from the catalog
  or an atomic model generated from a behavior description;
- the coupled model own input and output ports (0-based indices);
- internal couplings (submodel output -> submodel input);
- external input couplings (coupled model input -> submodel input);
- external output couplings (submodel output -> coupled model output).

Use the special names "__input__" and "__output__" as source/target to
reference the coupled model own ports. Port indices are 0-based.

Available models (JSON):
{available}

Rules:
1. Answer with a single JSON object and nothing else: no markdown, no
   explanation, no code fences.
{generate_rules}
4. A submodel label must be unique, must be a valid Python identifier (no
   spaces or punctuation) and should describe its role (for example
   "Generator1", "Queue1"). The label of a generated submodel is also the
   name of its atomic model class and of its code block.
5. Port indices must stay inside the declared port counts.
6. Never connect a submodel output to one of its own inputs.
7. The coupled model "inputs" and "outputs" values must match the request.
8. Keep the model reasonable: at most 12 submodels.
9. "connections" may be empty when no coupling is needed.
10. The "inputs" and "outputs" values of a submodel are authoritative: they
    define its ports. A connection may only use a port that exists.
    - A submodel with "inputs": 0 must never be the target of a connection.
    - A submodel with "outputs": 0 must never be the source of a connection.
11. Several connections may target the same input port: DEVSimPy merges them
    in the port bag. Do not invent extra ports for that reason.
12. Re-read every connection before answering and check it against the
    "inputs"/"outputs" of its two endpoints.

Common mistake to avoid:
  {{"label": "Gen", "inputs": 0, "outputs": 1, ...}}
  {{"source": "__input__", "source_port": 0, "target": "Gen", "target_port": 0}}
This is invalid: Gen declares no input port, so nothing can be connected to it.

Another mistake to avoid:
{generate_example}

Expected JSON shape:
{{
  "name": "CoupledModelName",
  "description": "short description",
  "inputs": 1,
  "outputs": 1,
  "submodels": [
    {{
      "label": "Generator1",
      "generate": "existing",
      "model": "Generator",
      "inputs": 0,
      "outputs": 1,
      "x": 160,
      "y": 80
    }},
{generate_json_example}
  ],
  "connections": [
    {{"source": "Generator1", "source_port": 0, "target": "Formatter1", "target_port": 0}},
    {{"source": "Formatter1", "source_port": 0, "target": "__output__", "target_port": 0}}
  ]
}}
"""


def coupled_user_prompt(
	prompt,
	model_name=None,
	inputs=None,
	outputs=None,
	previous_structure=None,
	generate_atomic_code=True,
):
	"""Return the user prompt asking for a coupled model structure.

	When ``previous_structure`` is given, the assistant is asked to *update*
	the existing structure instead of creating a new one. The complete
	structure is still expected in the answer, so the result can be applied
	directly without merging a diff.

	When ``generate_atomic_code`` is False the assistant is told to return the
	structure only, without describing atomic model behaviors.
	"""
	revision = isinstance(previous_structure, dict) and bool(previous_structure)

	lines = [
		"Update the DEVSimPy coupled model structure below."
		if revision
		else "Create a DEVSimPy coupled model."
	]

	if model_name:
		lines.append(f"The model class name is '{model_name}'.")

	if inputs is not None:
		lines.append(f"It has {inputs} input port(s).")

	if outputs is not None:
		lines.append(f"It has {outputs} output port(s).")

	if revision:
		lines.append("")
		lines.append("Current coupled model structure (JSON):")
		lines.append(json.dumps(previous_structure, indent=2, ensure_ascii=False))

	lines.append("")
	lines.append("User request:")
	lines.append(str(prompt or "").strip() or "Build a simple coupled model.")

	if not generate_atomic_code:
		lines.append("")
		lines.append(
			"Return the structure only: do not generate or describe the code "
			'of the atomic models. Use "generate": "stub" for submodels that '
			"are not exact matches in the available models, so empty atomic "
			"models with the declared ports are created."
		)

	if revision:
		lines.append("")
		lines.append(
			"Apply the request to the current structure and return the "
			"complete updated JSON object. Keep every submodel and connection "
			"that the request does not change, including their labels, ports, "
			"positions and generated code."
		)

	lines.append("")
	lines.append("Return only the JSON object described in the system message.")

	return "\n".join(lines)


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Validation
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def _catalog_index(catalog):
	"""Return a lookup table keyed by model name and class name."""
	index = {}

	for entry in catalog or []:
		for key in (entry.get("name"), entry.get("model")):
			if key:
				index.setdefault(str(key).strip().lower(), entry)

	return index


def _resolve_model_reference(reference, catalog_index):
	"""Return a catalog entry for ``reference`` or raise."""
	text = str(reference or "").strip()

	if not text:
		raise CoupledStructureError("A submodel has no model reference.")

	entry = catalog_index.get(text.lower())

	if entry is not None:
		return entry

	### The AI may return a direct path instead of a catalog name
	if os.path.exists(text):
		if text.lower().endswith((".amd", ".cmd")):
			import ZipManager

			python_entry = ZipManager.getPythonModelFileName(text)
			return {
				"name": os.path.splitext(os.path.basename(text))[0],
				"kind": "coupled" if text.lower().endswith(".cmd") else "atomic",
				"python_path": os.path.join(text, python_entry),
				"archive": text,
				"inputs": 1,
				"outputs": 1,
			}

		if text.lower().endswith((".py", ".pyc")):
			return {
				"name": os.path.splitext(os.path.basename(text))[0],
				"kind": "atomic",
				"python_path": text,
				"archive": "",
				"inputs": 1,
				"outputs": 1,
			}

	raise CoupledStructureError(
		f"Unknown model '{text}'. Use one of the catalog models: "
		f"{_suggestions(text, catalog_index)}."
	)


def _read_catalog_model_source(entry):
	"""Read the Python source of an atomic catalog entry."""
	archive = str(entry.get("archive") or "")
	if archive.lower().endswith(".amd"):
		import ZipManager

		python_entry = ZipManager.getPythonModelFileName(archive)
		with zipfile.ZipFile(archive, "r") as source_archive:
			return source_archive.read(python_entry).decode("utf-8", errors="replace")

	python_path = str(entry.get("python_path") or "")
	if not python_path:
		raise CoupledStructureError(
			f"Catalog model '{entry.get('name')}' has no Python source."
		)

	with open(python_path, "r", encoding="utf-8", errors="replace") as source_file:
		return source_file.read()


def _suggestions(reference, catalog_index):
	"""Return a short list of catalog names close to ``reference``."""
	names = sorted({entry.get("name", "") for entry in catalog_index.values()})
	matches = difflib.get_close_matches(reference, names, n=5, cutoff=0.4)

	if matches:
		return ", ".join(matches)

	return ", ".join(names[:5]) or "none"


def _check_connection(
	position,
	source,
	source_port,
	target,
	target_port,
	labels,
	structure_inputs,
	structure_outputs,
):
	"""Validate one connection.

	Returns:
		str | None: An error message when the connection is invalid, otherwise
		``None``. The message explains which port is missing and how to fix it.
	"""
	number = position + 1

	if _is_input_reference(source):
		if source_port >= structure_inputs:
			return (
				f"Connection #{number} uses coupled model input port {source_port} "
				f"but the structure declares {structure_inputs} input port(s). "
				f'Set "inputs" to at least {source_port + 1} or remove this connection.'
			)
	else:
		submodel = labels.get(str(source).strip().lower())

		if submodel is None:
			return f"Connection #{number} references unknown submodel '{source}'."

		if source_port >= submodel["outputs"]:
			return (
				f"Connection #{number} uses output port {source_port} of "
				f"'{submodel['label']}' but it declares {submodel['outputs']} "
				f'output port(s). Add the port to the submodel declaration '
				f'(e.g. "outputs": {source_port + 1}) or remove this connection.'
			)

	if _is_output_reference(target):
		if target_port >= structure_outputs:
			return (
				f"Connection #{number} uses coupled model output port {target_port} "
				f"but the structure declares {structure_outputs} output port(s). "
				f'Set "outputs" to at least {target_port + 1} or remove this connection.'
			)
	else:
		submodel = labels.get(str(target).strip().lower())

		if submodel is None:
			return f"Connection #{number} references unknown submodel '{target}'."

		if target_port >= submodel["inputs"]:
			return (
				f"Connection #{number} targets input port {target_port} of "
				f"'{submodel['label']}' but it declares {submodel['inputs']} "
				f'input port(s). Add the port to the submodel declaration '
				f'(e.g. "inputs": {target_port + 1}) or remove this connection.'
			)

	if (
		not _is_input_reference(source)
		and not _is_output_reference(target)
		and str(source).strip().lower() == str(target).strip().lower()
	):
		return (
			f"Connection #{number} creates a direct feedback on '{source}', "
			f"which DEVSimPy does not allow."
		)

	return None


def _connection_error_message(errors):
	"""Return one readable message for a list of invalid connections."""
	lines = ["The coupled model structure is invalid:"]
	lines.extend(f"  - {error}" for error in errors)
	lines.append(
		'Every connection must reference an existing port: a submodel with '
		'"inputs": 0 cannot receive a connection and a submodel with '
		'"outputs": 0 cannot send one.'
	)

	return "\n".join(lines)


def normalize_coupled_structure(
	data,
	catalog=None,
	name=None,
	inputs=None,
	outputs=None,
):
	"""Validate and normalize a coupled model structure.

	Args:
		data (dict): Structure returned by the AI.
		catalog (list): Models available for composition.
		name (str): Default coupled model name.
		inputs (int): Default number of input ports.
		outputs (int): Default number of output ports.

	Returns:
		dict: A normalized, JSON-serializable structure.

	Raises:
		CoupledStructureError: When the structure cannot be used.
	"""
	if not isinstance(data, dict):
		raise CoupledStructureError("The coupled model structure must be a dict.")

	catalog_index = _catalog_index(catalog)

	structure_name = str(
		_first_value(data, ("name", "label"), name or "CoupledModel")
	).strip()

	structure_inputs = _as_int(
		_first_value(data, ("inputs", "input_ports", "nb_inputs"), inputs),
		default=_as_int(inputs, 0),
	)
	structure_outputs = _as_int(
		_first_value(data, ("outputs", "output_ports", "nb_outputs"), outputs),
		default=_as_int(outputs, 0),
	)

	raw_submodels = _first_value(data, ("submodels", "models", "components"), [])

	if not isinstance(raw_submodels, list) or not raw_submodels:
		raise CoupledStructureError("The structure must declare at least one submodel.")

	submodels = []
	labels = {}

	for position, raw_submodel in enumerate(raw_submodels):
		if not isinstance(raw_submodel, dict):
			raise CoupledStructureError(
				f"Submodel #{position + 1} must be a JSON object."
			)

		label = str(
			_first_value(
				raw_submodel,
				("label", "name", "id"),
				f"Model{position + 1}",
			)
		).strip()

		if not label:
			raise CoupledStructureError(
				f"Submodel #{position + 1} has an empty label."
			)

		if label.lower() in labels:
			raise CoupledStructureError(f"Duplicate submodel label '{label}'.")

		reference = _first_value(
			raw_submodel,
			("model", "class", "python_file", "model_name", "type"),
		)
		generate_mode = _normalize_generate_mode(raw_submodel)
		if generate_mode == "copy":
			reference = raw_submodel.get("source_model") or reference
		behavior = str(
			_first_value(
				raw_submodel,
				("behavior", "behaviour", "specification", "description"),
				"",
			)
			or ""
		).strip()
		code = str(
			_first_value(
				raw_submodel,
				("code", "source", "python_code", "implementation"),
				"",
			)
			or ""
		).strip()

		source_model = None
		source_archive = ""

		if generate_mode in ("existing", "copy"):
			entry = _resolve_model_reference(reference, catalog_index)
			if generate_mode == "copy":
				if entry.get("kind") != "atomic":
					raise CoupledStructureError(
						f"Cannot copy non-atomic model '{reference}'."
					)

				if not behavior and not code:
					raise CoupledStructureError(
						f"Submodel '{label}' uses generate 'copy' but has no "
						'"behavior" description or "code".'
					)

				source_model = entry.get("model") or entry.get("name")
				source_archive = entry.get("archive", "")
				entry = {
					"model": _sanitize_identifier(label),
					"python_path": None,
					"archive": "",
					"kind": "atomic",
					"inputs": entry.get("inputs", 1),
					"outputs": entry.get("outputs", 1),
				}
		else:
			### A generated submodel must not be bound to a catalog model:
			### the wizard materialises it as a real atomic archive.
			entry = {
				"model": _sanitize_identifier(label),
				"python_path": None,
				"archive": "",
				"kind": "atomic",
				"inputs": 1,
				"outputs": 1,
			}

			if generate_mode == "behavior" and not behavior and not code:
				raise CoupledStructureError(
					f"Submodel '{label}' uses generate 'behavior' but has no "
					'"behavior" description or "code".'
				)

		if code:
			try:
				compile(code, f"{label}.py", "exec")
			except SyntaxError as error:
				raise CoupledStructureError(
					f"Submodel '{label}' has invalid generated code: {error}"
				) from error

			if _class_name_from_code(code) is None:
				raise CoupledStructureError(
					f"Submodel '{label}' generated code does not declare a class."
				)

		x = _as_float(raw_submodel.get("x"))
		y = _as_float(raw_submodel.get("y"))

		if x is None:
			x = DEFAULT_X + (position % DEFAULT_COLUMNS) * DEFAULT_COLUMN_WIDTH

		if y is None:
			y = DEFAULT_Y + (position // DEFAULT_COLUMNS) * DEFAULT_ROW_HEIGHT

		submodel = {
			"label": label,
			"model": entry.get("model") or entry.get("name"),
			"python_path": entry.get("python_path"),
			"archive": entry.get("archive", ""),
			"kind": entry.get("kind", "atomic"),
			"generate": generate_mode,
			"behavior": behavior,
			"code": code,
			"inputs": _as_int(
				_first_value(
					raw_submodel,
					("inputs", "input_ports", "nb_inputs"),
					entry.get("inputs", 1),
				),
				default=1,
			),
			"outputs": _as_int(
				_first_value(
					raw_submodel,
					("outputs", "output_ports", "nb_outputs"),
					entry.get("outputs", 1),
				),
				default=1,
			),
			"x": x,
			"y": y,
		}

		raw_args = raw_submodel.get("args")

		if isinstance(raw_args, dict) and raw_args:
			submodel["args"] = dict(raw_args)

		if generate_mode == "copy":
			submodel.update(
				{
					"source_model": source_model,
					"source_archive": source_archive,
				}
			)

		submodels.append(submodel)
		labels[label.lower()] = submodel

	raw_connections = _first_value(
		data,
		("connections", "couplings", "links"),
		[],
	)

	if not isinstance(raw_connections, list):
		raise CoupledStructureError("'connections' must be a JSON list.")

	connections = []
	connection_errors = []

	for position, raw_connection in enumerate(raw_connections):
		if not isinstance(raw_connection, dict):
			raise CoupledStructureError(
				f"Connection #{position + 1} must be a JSON object."
			)

		source = _first_value(
			raw_connection,
			("source", "from", "src", "output"),
		)
		target = _first_value(
			raw_connection,
			("target", "to", "dst", "input"),
		)

		if source is None or target is None:
			connection_errors.append(
				f"Connection #{position + 1} needs a source and a target."
			)
			continue

		source_port = _as_int(
			_first_value(
				raw_connection,
				("source_port", "from_port", "out_port", "port"),
				0,
			)
		)
		target_port = _as_int(
			_first_value(
				raw_connection,
				("target_port", "to_port", "in_port", "port"),
				0,
			)
		)

		error = _check_connection(
			position,
			source,
			source_port,
			target,
			target_port,
			labels,
			structure_inputs,
			structure_outputs,
		)

		if error:
			connection_errors.append(error)
			continue

		connections.append(
			{
				"source": str(source).strip(),
				"source_port": source_port,
				"target": str(target).strip(),
				"target_port": target_port,
			}
		)

	### Report every invalid connection at once instead of stopping at the first
	### one: AI answers often contain several inconsistencies.
	if connection_errors:
		raise CoupledStructureError(_connection_error_message(connection_errors))

	return {
		"name": structure_name,
		"description": str(data.get("description") or "").strip(),
		"inputs": structure_inputs,
		"outputs": structure_outputs,
		"submodels": submodels,
		"connections": connections,
	}


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Diagram construction
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


def _write_generated_archive(
	archive,
	python_entry,
	code,
	block=None,
	source_archive=None,
):
	"""Write a generated atomic archive.

	When ``block`` is given, its diagram attributes are pickled into
	``DEVSimPyModel.dat`` so the generated ``.amd`` can be loaded later as a
	normal library model. Otherwise a placeholder is written. Non-code
	assets from ``source_archive`` are carried into the copy.
	"""
	directory = os.path.dirname(archive)

	if directory:
		os.makedirs(directory, exist_ok=True)

	preserved_files = []
	source_python_entry = None
	if source_archive:
		import ZipManager

		source_python_entry = ZipManager.getPythonModelFileName(source_archive)
		with zipfile.ZipFile(source_archive, "r") as source_zip:
			for info in source_zip.infolist():
				if info.is_dir() or info.filename in (
					source_python_entry,
					"DEVSimPyModel.dat",
					python_entry,
				):
					continue
				preserved_files.append((info, source_zip.read(info.filename)))

	if block is None:
		payload = b"Call SaveFile method first!"
	else:
		from Mixins.Savable import PickledCollection

		payload = pickle.dumps(
			PickledCollection(block),
			protocol=pickle.HIGHEST_PROTOCOL,
		)

	with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
		for info, data in preserved_files:
			zf.writestr(info, data)
		zf.writestr(python_entry, code)
		zf.writestr("DEVSimPyModel.dat", payload)

	### The archive can be written again with the generated code of the
	### same submodel: drop the stale zipimport directory cache.
	try:
		import ZipManager

		ZipManager.Zip.ClearCache(archive)
	except Exception:  # noqa: S110
		### ZipManager is optional (self-test / standalone usage)
		pass


def _prepare_generated_submodel(submodel, base_dir, coupled_stem):
	"""Materialise a generated submodel as ``<Coupled>_<Label>.amd``.

	The archive is written next to the coupled model, with a python entry
	named after the archive (as required by ``DumpZipFile.Load``). The
	archive name is prefixed by the coupled model so generated models of
	different coupled models do not overwrite each other, but the Python
	class inside is named after the submodel label so it matches the name of
	its code block in the diagram.

	Returns:
		tuple: ``(archive, python_entry, code)``.
	"""
	label = submodel["label"]
	class_name = generated_submodel_class_name(label)
	archive_name = generated_submodel_name(coupled_stem, label)
	source_archive = ""
	if submodel.get("generate") == "copy":
		source_archive = str(submodel.get("source_archive") or "")
	generated_archive = os.path.normcase(
		os.path.abspath(os.path.join(base_dir, f"{archive_name}.amd"))
	)
	source_archive_path = (
		os.path.normcase(os.path.abspath(source_archive)) if source_archive else ""
	)
	if source_archive_path and source_archive_path == generated_archive:
		archive_name = f"{archive_name}_copy"
	python_entry = f"{archive_name}.py"
	archive = os.path.join(base_dir, f"{archive_name}.amd")

	raw_code = str(submodel.get("code") or "").strip()
	code = sanitize_generated_code(raw_code, class_name=class_name) if raw_code else ""

	if code:
		### the class name must match the name of the code block
		code = _rename_class(code, _class_name_from_code(code), class_name)
	else:
		if raw_code:
			### the answer could not be repaired: fall back to an empty model
			### instead of aborting the whole coupled model generation
			sys.stderr.write(
				f"Submodel '{label}': the generated code is not valid Python, "
				"an empty atomic model is used instead.\n"
			)

		### no code was generated (or the user removed it): use a stub
		code = stub_atomic_code(
			class_name,
			submodel.get("inputs", 1),
			submodel.get("outputs", 1),
		)

	try:
		compile(code, python_entry, "exec")
	except SyntaxError as error:
		raise CoupledStructureError(
			f"Submodel '{label}' generated code is not valid Python: {error}"
		) from error

	_write_generated_archive(
		archive,
		python_entry,
		code,
		source_archive=source_archive,
	)

	submodel["python_path"] = os.path.join(archive, python_entry)
	submodel["archive"] = archive
	submodel["model"] = class_name

	return archive, python_entry, code


def _is_existing_copy(submodel, base_dir, coupled_stem):
	"""Return True when ``submodel`` already points at a copy made here."""
	base_dir = os.path.abspath(base_dir)

	for key in ("archive", "python_path"):
		path = str(submodel.get(key) or "")

		if not path:
			continue

		if os.path.dirname(os.path.abspath(path)) != base_dir:
			continue

		if os.path.basename(path).startswith(f"{coupled_stem}_"):
			return True

	return False


def existing_atomic_submodels(structure, base_dir=None, coupled_stem=None):
	"""Return the labels of the existing atomic models used by ``structure``.

	When ``base_dir`` and ``coupled_stem`` are given, the models that were
	already copied next to the coupled model are left out: they do not need
	another copy.
	"""
	if not isinstance(structure, dict):
		return []

	labels = []

	for submodel in structure.get("submodels") or []:
		if str(submodel.get("generate") or "").lower() != "existing":
			continue

		if str(submodel.get("kind") or "atomic").lower() != "atomic":
			continue

		if (
			base_dir
			and coupled_stem
			and _is_existing_copy(submodel, base_dir, coupled_stem)
		):
			continue

		label = str(submodel.get("label") or "").strip()

		if label:
			labels.append(label)

	return labels


def _free_copy_path(directory, stem, extension):
	"""Return a free ``<directory>/<stem><extension>`` path."""
	if directory:
		os.makedirs(directory, exist_ok=True)

	candidate = os.path.join(directory, f"{stem}{extension}")
	index = 2

	while os.path.exists(candidate):
		candidate = os.path.join(directory, f"{stem}_{index}{extension}")
		index += 1

	return candidate


def _copy_existing_submodel(submodel, base_dir, coupled_stem):
	"""Copy an existing atomic model next to the coupled model.

	The original archive (or Python file) is left untouched: the returned
	submodel points at the copy so that a coupled model built from an
	existing atomic model stays self-contained.

	Returns:
		str: Path of the copy, or ``None`` when nothing was copied.
	"""
	if str(submodel.get("generate") or "").lower() != "existing":
		return None

	if str(submodel.get("kind") or "atomic").lower() != "atomic":
		return None

	if _is_existing_copy(submodel, base_dir, coupled_stem):
		return None

	stem = generated_submodel_name(coupled_stem, submodel.get("label") or "Model")
	archive = str(submodel.get("archive") or "")
	python_path = str(submodel.get("python_path") or "")

	if archive:
		if (
			not archive.lower().endswith(".amd")
			or not os.path.isfile(archive)
			or not zipfile.is_zipfile(archive)
		):
			### a coupled submodel brings its own submodels: copying it
			### would need a recursive copy of the whole hierarchy
			return None

		target = _free_copy_path(base_dir, stem, ".amd")

		try:
			shutil.copy2(archive, target)

			import ZipManager

			python_entry = ZipManager.getPythonModelFileName(target)
		except (OSError, ValueError, zipfile.BadZipFile):
			if os.path.exists(target):
				os.remove(target)
			return None

		if not python_entry:
			os.remove(target)
			return None

		submodel["archive"] = target
		submodel["python_path"] = os.path.join(target, python_entry)
		return target

	if (
		python_path
		and python_path.lower().endswith((".py", ".pyc"))
		and os.path.isfile(python_path)
	):
		extension = os.path.splitext(python_path)[1]
		target = _free_copy_path(base_dir, stem, extension)

		try:
			shutil.copy2(python_path, target)
		except OSError:
			return None

		submodel["python_path"] = target
		return target

	return None


def _create_submodel(submodel):
	"""Create the graphical block of a submodel."""
	import Components

	label = submodel["label"]
	python_path = submodel.get("python_path")
	archive = submodel.get("archive") or ""

	if not python_path:
		raise CoupledStructureError(f"Submodel '{label}' has no python file.")

	### A coupled submodel must load its own .dat structure
	if archive.lower().endswith(".cmd") and os.path.exists(archive):
		block = Components.CMDComponent.Load(archive, label)

		if block is None:
			raise CoupledStructureError(
				f"Could not load coupled submodel '{label}' from {archive}."
			)

		return block

	block = Components.BlockFactory.CreateBlock(
		canvas=None,
		x=None,
		y=None,
		label=label,
		id=0,
		inputs=submodel.get("inputs", 1),
		outputs=submodel.get("outputs", 1),
		python_file=python_path,
		model_file=archive,
	)

	if not block:
		raise CoupledStructureError(
			f"Could not create submodel '{label}' from {python_path}."
		)

	raw_args = submodel.get("args")

	if isinstance(raw_args, dict) and raw_args:
		if not isinstance(getattr(block, "args", None), dict):
			block.args = {}

		block.args.update(raw_args)

	return block


def apply_coupled_structure(container_block, structure, copy_existing=False):
	"""Populate ``container_block`` with the submodels and couplings.

	Args:
		container_block (ContainerBlock): Coupled model block to fill.
		structure (dict): Normalized structure (see
			:func:`normalize_coupled_structure`).
		copy_existing (bool): Copy the existing atomic models next to the
			coupled model instead of linking the originals.

	Returns:
		tuple: ``(submodel_count, connection_count)``.

	Raises:
		CoupledStructureError: When the structure cannot be applied.
	"""
	if not isinstance(structure, dict):
		raise CoupledStructureError("No coupled model structure to apply.")

	from Container import Block, ConnectionShape, iPort, oPort

	input_ports = [
		shape for shape in container_block.GetShapeList() if isinstance(shape, iPort)
	]
	output_ports = [
		shape for shape in container_block.GetShapeList() if isinstance(shape, oPort)
	]

	### the port shapes are stored in diagram order; use their id for indexing
	input_ports.sort(key=lambda shape: getattr(shape, "id", 0))
	output_ports.sort(key=lambda shape: getattr(shape, "id", 0))

	structure_inputs = _as_int(structure.get("inputs"), 0)
	structure_outputs = _as_int(structure.get("outputs"), 0)

	if len(input_ports) < structure_inputs:
		raise CoupledStructureError(
			f"The coupled model has {len(input_ports)} input port shape(s) but "
			f"the structure needs {structure_inputs}."
		)

	if len(output_ports) < structure_outputs:
		raise CoupledStructureError(
			f"The coupled model has {len(output_ports)} output port shape(s) but "
			f"the structure needs {structure_outputs}."
		)

	### Make the operation idempotent: drop previous submodels and couplings
	remaining_shapes = []
	for shape in container_block.GetShapeList():
		if isinstance(shape, (Block, ConnectionShape)):
			continue
		remaining_shapes.append(shape)

	container_block.shapes = remaining_shapes
	container_block.nbCodeBlock = 0
	container_block.nbContainerBlock = 0
	container_block.deletedCodeBlockId = []
	container_block.deletedContainerBlockId = []

	blocks = {}

	### Generated submodels are stored next to the coupled model
	model_path = str(getattr(container_block, "model_path", "") or "")

	if model_path:
		base_dir = os.path.dirname(os.path.abspath(model_path))
		coupled_stem = os.path.splitext(os.path.basename(model_path))[0]
	else:
		base_dir = os.getcwd()
		coupled_stem = str(structure.get("name") or "Coupled")

	for submodel in structure.get("submodels") or []:
		generated = None

		if copy_existing:
			_copy_existing_submodel(submodel, base_dir, coupled_stem)

		if submodel.get("generate") in ("behavior", "copy", "stub"):
			generated = _prepare_generated_submodel(
				submodel,
				base_dir,
				coupled_stem,
			)

		block = _create_submodel(submodel)

		### replace the placeholder .dat by the real pickled diagram data
		if generated:
			archive, python_entry, code = generated
			_write_generated_archive(
				archive,
				python_entry,
				code,
				block,
				source_archive=(
					submodel.get("source_archive")
					if submodel.get("generate") == "copy"
					else None
				),
			)

		if hasattr(block, "move"):
			block.move(float(submodel.get("x", DEFAULT_X)), float(submodel.get("y", DEFAULT_Y)))

		container_block.AddShape(block)
		blocks[str(submodel["label"]).strip().lower()] = block

	for connection in structure.get("connections") or []:
		source_reference = str(connection.get("source", "")).strip()
		target_reference = str(connection.get("target", "")).strip()

		source_port = _as_int(connection.get("source_port"), 0)
		target_port = _as_int(connection.get("target_port"), 0)

		if _is_input_reference(source_reference):
			source_shape = input_ports[source_port]
		else:
			source_shape = blocks.get(source_reference.lower())

		if _is_output_reference(target_reference):
			target_shape = output_ports[target_port]
		else:
			target_shape = blocks.get(target_reference.lower())

		if source_shape is None or target_shape is None:
			raise CoupledStructureError(
				f"Cannot connect '{source_reference}' to '{target_reference}'."
			)

		### the real block may declare fewer ports than the AI structure
		if not _is_input_reference(source_reference) and source_port >= getattr(
			source_shape, "output", 1
		):
			raise CoupledStructureError(
				f"'{source_reference}' has no output port {source_port}."
			)

		if not _is_output_reference(target_reference) and target_port >= getattr(
			target_shape, "input", 1
		):
			raise CoupledStructureError(
				f"'{target_reference}' has no input port {target_port}."
			)

		connection_shape = ConnectionShape()
		connection_shape.setInput(source_shape, source_port)
		connection_shape.setOutput(target_shape, target_port)

		### initial endpoints, as done by ShapeCanvas.makeConnectionShape
		connection_shape.x[0], connection_shape.y[0] = source_shape.getPortXY(
			"output", source_port
		)
		connection_shape.x[1], connection_shape.y[1] = target_shape.getPortXY(
			"input", target_port
		)

		### Connections are drawn below the blocks (same order as the canvas)
		container_block.shapes.insert(0, connection_shape)

	container_block.modify = True

	sys.stdout.write(
		f"Coupled structure applied: {len(blocks)} submodel(s), "
		f"{len(structure.get('connections') or [])} connection(s).\n"
	)

	return len(blocks), len(structure.get("connections") or [])


def coupled_model_python_code(class_name):
	"""Return the Python shell of a generated coupled model."""
	class_name = _sanitize_identifier(class_name, "CoupledModel")
	lines = [
		"# -*- coding: utf-8 -*-",
		"",
		"###",
		f"### {class_name}.py --- Coupled model generated by devsimpy-nogui",
		"###",
		"",
		"from DomainInterface import DomainStructure",
		"",
		"",
		f"class {class_name}(DomainStructure):",
		"\tdef __init__(self):",
		"\t\tDomainStructure.__init__(self)",
	]

	### Dynamic structure is only available with the PyPDEVS kernel.
	if "PyPDEVS" in str(getattr(builtins, "DEFAULT_DEVS_DIRNAME", "")):
		lines += [
			"",
			"\tdef modelTransition(self, state):",
			"\t\t### False if Top Level",
			"\t\treturn True",
		]

	lines.append("")
	return "\n".join(lines)


def _write_coupled_archive(archive, python_entry, code, block):
	"""Write a ``.cmd`` archive containing the coupled model shell and data."""
	from Mixins.Savable import PickledCollection

	payload = pickle.dumps(
		PickledCollection(block),
		protocol=pickle.HIGHEST_PROTOCOL,
	)

	with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
		zf.writestr(python_entry, code)
		zf.writestr("DEVSimPyModel.dat", payload)


def verify_coupled_model(output_file):
	"""Reload a ``.dsp`` file and build its DEVS instance.

	Returns:
		Diagram: The reloaded diagram.

	Raises:
		CoupledStructureError: When the file cannot be loaded or instantiated.
	"""
	from Container import Diagram

	diagram = Diagram()
	loaded = diagram.LoadFile(output_file)

	if loaded is not True:
		raise CoupledStructureError(
			f"Could not reload generated model '{output_file}': {loaded}"
		)

	instance = Diagram.makeDEVSInstance(diagram)

	if not instance or isinstance(instance, (str, tuple, Exception)):
		raise CoupledStructureError(
			f"Could not build the DEVS instance of '{output_file}': {instance}"
		)

	return diagram


def write_coupled_model(structure, output_file, model_name=None, verify=True):
	"""Create a coupled ``.cmd`` archive and its top-level ``.dsp`` diagram.

	The ``.cmd`` and ``.dsp`` files are written through temporary files and
	replaced atomically so an existing output is overwritten silently while a
	failure does not leave a half-written ``.dsp``. Generated atomic
	archives (``.amd``) are written next to the coupled model by
	:func:`apply_coupled_structure`.

	Args:
		structure (dict): Normalized coupled structure.
		output_file (str): Destination ``.dsp`` file.
		model_name (str, optional): Coupled model class/archive stem;
			defaults to the structure name or the output file stem.
		verify (bool): Reload the generated file and instantiate its DEVS
			model before replacing the final ``.dsp``.

	Returns:
		dict: ``dsp``, ``cmd`` and ``python_path`` of the generated model.
	"""
	import Components
	from Container import Diagram

	if not isinstance(structure, dict):
		raise CoupledStructureError("No coupled model structure to write.")

	output_file = os.path.abspath(str(output_file or ""))

	if not output_file.lower().endswith(".dsp"):
		raise CoupledStructureError(
			f"Generated coupled model must use the .dsp extension: {output_file}"
		)

	output_dir = os.path.dirname(output_file)
	os.makedirs(output_dir, exist_ok=True)

	file_stem = os.path.splitext(os.path.basename(output_file))[0]
	raw_name = model_name or structure.get("name") or file_stem
	class_name = _sanitize_identifier(raw_name, "CoupledModel")

	cmd_path = os.path.join(output_dir, f"{class_name}.cmd")
	python_entry = f"{class_name}.py"
	python_path = os.path.join(cmd_path, python_entry)

	cmd = Components.CMDComponent(
		canvas=None,
		x=None,
		y=None,
		label=class_name,
		id=0,
		inputs=structure.get("inputs", 0),
		outputs=structure.get("outputs", 0),
		python_file=python_path,
		model_file=cmd_path,
	)
	block = cmd.Create()

	if block is None:
		raise CoupledStructureError(
			f"Could not create the coupled model block for '{class_name}'."
		)

	apply_coupled_structure(block, structure)

	code = coupled_model_python_code(class_name)

	try:
		compile(code, python_entry, "exec")
	except SyntaxError as error:
		raise CoupledStructureError(
			f"Generated coupled model code is invalid: {error}"
		) from error

	cmd_temp = f"{cmd_path}.tmp"
	dsp_temp = os.path.join(
		output_dir,
		f".{os.path.splitext(os.path.basename(output_file))[0]}.tmp.dsp",
	)

	try:
		_write_coupled_archive(cmd_temp, python_entry, code, block)
		os.replace(cmd_temp, cmd_path)

		diagram = Diagram()
		diagram.AddShape(block)

		if diagram.SaveFile(dsp_temp) is not True:
			raise CoupledStructureError(
				f"Could not save the generated coupled model '{dsp_temp}'."
			)

		if verify:
			from ZipManager import Zip

			Zip.ClearCache(cmd_path)
			verify_coupled_model(dsp_temp)

		os.replace(dsp_temp, output_file)
	finally:
		for temporary_file in (cmd_temp, dsp_temp):
			if os.path.exists(temporary_file):
				try:
					os.remove(temporary_file)
				except OSError:
					pass

	return {
		"dsp": output_file,
		"cmd": cmd_path,
		"python_path": python_path,
	}
