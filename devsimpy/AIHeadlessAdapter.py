# -*- coding: utf-8 -*-  # noqa: UP009

"""
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# AIHeadlessAdapter.py --- Headless AI adapter for the no-GUI DEVSimPy tools.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/18/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
# This adapter reuses the prompt and schema helpers of AIAdapter without
# importing wxPython. It talks to ChatGPT, LM Studio and Ollama through their
# HTTP APIs and performs a readiness check before any generation request.
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
"""

import gettext
import json
import socket
import urllib.error
import urllib.request

from AIAdapter import (
	AI_DIR,
	AIRequestError,
	AtomicModel,
	DevsAIAdapter,
	parse_atomic_model_json,
)

_ = gettext.gettext

PROVIDERS = ("ChatGPT", "Ollama", "LM Studio")

PROVIDER_ALIASES = {
	"chatgpt": "ChatGPT",
	"chat gpt": "ChatGPT",
	"openai": "ChatGPT",
	"gpt": "ChatGPT",
	"ollama": "Ollama",
	"lm studio": "LM Studio",
	"lmstudio": "LM Studio",
	"lm-studio": "LM Studio",
}


def normalize_provider(provider):
	"""Return the canonical provider name, or ``None`` for an unknown name."""
	name = " ".join(str(provider or "").strip().split())
	return PROVIDER_ALIASES.get(name.lower())


def _model_is_available(provider, model_name, available):
	"""Return True when ``model_name`` is served by ``provider``."""
	model_name = str(model_name or "").strip()

	if not model_name:
		return False

	if model_name in available:
		return True

	if provider == "Ollama":
		base_name = model_name.split(":", 1)[0]
		for candidate in available:
			if str(candidate).split(":", 1)[0] == base_name:
				return True

	return False


def _extract_chat_content(response):
	"""Return the assistant text from an OpenAI-compatible response."""
	choices = response.get("choices") if isinstance(response, dict) else None

	if not choices:
		raise AIRequestError(_("No response received from the AI model."))

	message = choices[0].get("message") if isinstance(choices[0], dict) else None

	if not isinstance(message, dict):
		raise AIRequestError(_("No response received from the AI model."))

	content = message.get("content")

	if not content:
		content = message.get("reasoning_content")

	if not content:
		extra = message.get("extra")
		if isinstance(extra, dict):
			content = extra.get("reasoning_content")

	return str(content or "")


class HeadlessDevsAdapter(DevsAIAdapter):
	"""HTTP-only adapter shared by the no-GUI AI generation commands."""

	PREFLIGHT_TIMEOUT = 10.0
	REQUEST_TIMEOUT = 180.0

	def __init__(self, provider, model_name="", api_url="", api_key="", parent=None):
		self.provider = normalize_provider(provider)

		if not self.provider:
			raise ValueError(_("Unknown AI provider: {provider}").format(provider=provider))

		self.model_name = str(model_name or "").strip()
		self.api_url = str(api_url or "").strip().rstrip("/")
		self.api_key = str(api_key or "").strip()
		self.wxparent = parent

		if not self.api_url:
			raise ValueError(
				_("No API URL is configured for {provider}.").format(provider=self.provider)
			)

		super().__init__(parent)

	def _url(self, path):
		return f"{self.api_url}{path}"

	def _headers(self):
		headers = {
			"Content-Type": "application/json",
			"Accept": "application/json",
		}

		if self.provider == "ChatGPT":
			headers["Authorization"] = f"Bearer {self.api_key}"
		elif self.provider == "LM Studio":
			headers["Authorization"] = "Bearer lm-studio"

		return headers

	@staticmethod
	def _error_detail(error):
		"""Return a readable error message without exposing request headers."""
		if isinstance(error, urllib.error.HTTPError):
			try:
				body = error.read().decode("utf-8", "replace").strip()
			except Exception:
				body = ""

			if len(body) > 1000:
				body = body[:1000] + "..."

			return f"HTTP {error.code}: {body or error.reason}"

		reason = getattr(error, "reason", None)
		return str(reason or error)

	def _open_request(self, method, path, payload=None, timeout=None):
		"""Send an HTTP request and return the open response."""
		url = self._url(path)
		data = None

		if payload is not None:
			data = json.dumps(payload).encode("utf-8")

		request = urllib.request.Request(
			url,
			data=data,
			headers=self._headers(),
			method=method,
		)

		try:
			return urllib.request.urlopen(
				request,
				timeout=timeout or self.REQUEST_TIMEOUT,
			)
		except urllib.error.HTTPError as error:
			if error.code in (401, 403):
				raise AIRequestError(
					_("{provider} rejected the credentials at {url} (HTTP {code}).").format(
						provider=self.provider, url=url, code=error.code
					)
				) from error

			raise AIRequestError(
				_("{provider} request failed at {url}: {error}").format(
					provider=self.provider,
					url=url,
					error=self._error_detail(error),
				)
			) from error
		except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as error:
			raise AIRequestError(
				_("{provider} is not reachable at {url}: {error}").format(
					provider=self.provider,
					url=url,
					error=self._error_detail(error),
				)
			) from error

	def _request_json(self, method, path, payload=None, timeout=None):
		"""Send an HTTP request and return the decoded JSON body."""
		url = self._url(path)

		with self._open_request(method, path, payload, timeout) as response:
			body = response.read().decode("utf-8", "replace")

		try:
			return json.loads(body)
		except ValueError as error:
			raise AIRequestError(
				_("{provider} returned an invalid JSON response from {url}.").format(
					provider=self.provider,
					url=url,
				)
			) from error

	def _available_models(self, timeout=None):
		"""Return the model identifiers exposed by the configured provider."""
		if self.provider == "Ollama":
			payload = self._request_json(
				"GET",
				"/api/tags",
				timeout=timeout,
			)
			models = []

			for item in payload.get("models", []) if isinstance(payload, dict) else []:
				if isinstance(item, dict):
					name = item.get("name") or item.get("model")
					if name:
						models.append(str(name))

			return sorted(set(models))

		payload = self._request_json(
			"GET",
			"/models",
			timeout=timeout,
		)
		models = []

		for item in payload.get("data", []) if isinstance(payload, dict) else []:
			if isinstance(item, dict) and item.get("id"):
				models.append(str(item["id"]))

		return sorted(set(models))

	def get_available_models(self):
		"""Return the models available from this provider."""
		return self._available_models()

	def ensure_ready(self):
		"""Check configuration, reachability, authentication and model availability."""
		if not self.provider:
			raise AIRequestError(_("No AI provider is selected."))

		if self.provider == "ChatGPT" and not self.api_key:
			raise AIRequestError(_("An OpenAI API key is required for ChatGPT. Use -ai_api_key."))

		if not self.model_name:
			raise AIRequestError(
				_("No model is configured for {provider}. Use -ai_model to select one.").format(
					provider=self.provider
				)
			)

		available = self._available_models(timeout=self.PREFLIGHT_TIMEOUT)

		if not available:
			raise AIRequestError(
				_("{provider} is reachable at {url}, but no model is available.").format(
					provider=self.provider, url=self.api_url
				)
			)

		if not _model_is_available(self.provider, self.model_name, available):
			shown = ", ".join(available[:10])
			if len(available) > 10:
				shown += ", ..."

			raise AIRequestError(
				_(
					"Model '{model}' is not available from {provider} at {url}. "
					"Available models: {models}"
				).format(
					model=self.model_name,
					provider=self.provider,
					url=self.api_url,
					models=shown,
				)
			)

		return True

	@staticmethod
	def _stream_text_fields(message):
		"""Return the content and reasoning texts of a message object."""
		if not isinstance(message, dict):
			return "", ""

		content = str(message.get("content") or "")
		reasoning = (
			message.get("reasoning_content")
			or message.get("reasoning")
			or message.get("thinking")
			or ""
		)
		extra = message.get("extra")

		if not reasoning and isinstance(extra, dict):
			reasoning = extra.get("reasoning_content") or ""

		return content, str(reasoning or "")

	def _read_openai_stream(self, response, on_token=None, stop_event=None):
		"""Return the text of an OpenAI-compatible streamed completion."""
		content_parts = []
		reasoning_parts = []

		while True:
			if stop_event is not None and stop_event.is_set():
				break

			raw_line = response.readline()

			if not raw_line:
				break

			line = raw_line.decode("utf-8", "replace").strip()

			if not line:
				continue

			if line.startswith("data:"):
				data = line[5:].strip()

				if not data:
					continue

				if data == "[DONE]":
					break

				try:
					chunk = json.loads(data)
				except ValueError:
					continue

				if isinstance(chunk, dict) and chunk.get("error"):
					raise AIRequestError(
						_("{provider} stream error: {error}").format(
							provider=self.provider, error=chunk.get("error")
						)
					)

				choices = chunk.get("choices") if isinstance(chunk, dict) else None

				if not choices:
					continue

				choice = choices[0] if isinstance(choices[0], dict) else {}
				delta = choice.get("delta")

				if not isinstance(delta, dict):
					delta = choice.get("message") or {}

				content, reasoning = self._stream_text_fields(delta)

				if content:
					content_parts.append(content)

					if on_token is not None:
						on_token(content)

				if reasoning:
					reasoning_parts.append(reasoning)

					if on_token is not None and not content_parts:
						on_token(reasoning)

				continue

			if line.startswith("{"):
				### The server ignored ``stream`` and returned one JSON body.
				body = line
				rest = response.read()

				if rest:
					body += "\n" + rest.decode("utf-8", "replace")

				try:
					payload = json.loads(body)
				except ValueError as error:
					raise AIRequestError(
						_("{provider} returned an invalid JSON response from {url}.").format(
							provider=self.provider,
							url=self._url("/chat/completions"),
						)
					) from error

				if isinstance(payload, dict) and payload.get("error"):
					raise AIRequestError(
						_("{provider} stream error: {error}").format(
							provider=self.provider, error=payload.get("error")
						)
					)

				text = _extract_chat_content(payload)

				if on_token is not None and text:
					on_token(text)

				return text

		return "".join(content_parts) or "".join(reasoning_parts)

	def _read_ollama_stream(self, response, on_token=None, stop_event=None):
		"""Return the text of an Ollama streamed chat completion."""
		content_parts = []
		reasoning_parts = []
		buffer = ""

		while True:
			if stop_event is not None and stop_event.is_set():
				break

			raw_line = response.readline()

			if not raw_line:
				break

			line = raw_line.decode("utf-8", "replace").strip()

			if not line:
				continue

			if buffer:
				buffer += "\n" + line
			else:
				buffer = line

			try:
				chunk = json.loads(buffer)
			except ValueError:
				### A pretty-printed response can span several lines.
				continue

			buffer = ""

			if isinstance(chunk, dict) and chunk.get("error"):
				raise AIRequestError(
					_("{provider} stream error: {error}").format(
						provider=self.provider, error=chunk.get("error")
					)
				)

			message = chunk.get("message") if isinstance(chunk, dict) else None
			content, reasoning = self._stream_text_fields(message)

			if content:
				content_parts.append(content)

				if on_token is not None:
					on_token(content)

			if reasoning:
				reasoning_parts.append(reasoning)

				if on_token is not None and not content_parts:
					on_token(reasoning)

			if isinstance(chunk, dict) and chunk.get("done"):
				break

		if buffer:
			try:
				chunk = json.loads(buffer)
			except ValueError as error:
				raise AIRequestError(
					_("{provider} returned an invalid JSON response from {url}.").format(
						provider=self.provider,
						url=self._url("/api/chat"),
					)
				) from error

			message = chunk.get("message") if isinstance(chunk, dict) else None
			content, reasoning = self._stream_text_fields(message)

			if content:
				content_parts.append(content)

				if on_token is not None:
					on_token(content)

			if reasoning:
				reasoning_parts.append(reasoning)

				if on_token is not None and not content_parts:
					on_token(reasoning)

		return "".join(content_parts) or "".join(reasoning_parts)

	def _chat_completion(self, messages, format_schema=None, on_token=None, stop_event=None):
		"""Send a streamed chat completion request and return its text.

		Streaming keeps the HTTP connection active while a slow model (or a
		reasoning model that thinks for minutes) produces its answer, so the
		request no longer times out as a whole. Servers that ignore ``stream``
		and answer with a single JSON document are supported too.
		"""
		if stop_event is not None and stop_event.is_set():
			return ""

		if self.provider == "Ollama":
			payload = {
				"model": self.model_name,
				"messages": messages,
				"stream": True,
			}
			if format_schema is not None:
				payload["format"] = format_schema

			with self._open_request("POST", "/api/chat", payload) as response:
				content = self._read_ollama_stream(response, on_token, stop_event)
		else:
			payload = {
				"model": self.model_name,
				"messages": messages,
				"stream": True,
			}

			with self._open_request("POST", "/chat/completions", payload) as response:
				content = self._read_openai_stream(response, on_token, stop_event)

		if stop_event is not None and stop_event.is_set():
			return content

		return content

	def generate_output(
		self,
		prompt="",
		system_prompt="",
		messages_history=None,
		output_format=None,
		on_token=None,
		stop_event=None,
		**kwargs,
	):
		"""Generate an answer from the configured HTTP provider."""
		if not prompt and not messages_history:
			raise AIRequestError(_("Prompt cannot be empty"))

		messages = (
			list(messages_history)
			if messages_history
			else [
				{"role": "system", "content": system_prompt},
				{"role": "user", "content": prompt},
			]
		)

		try:
			return self._chat_completion(
				messages,
				on_token=on_token,
				stop_event=stop_event,
			)
		except AIRequestError:
			raise
		except Exception as error:
			raise AIRequestError(
				_("An error occurred while generating the output: {error}").format(error=error)
			) from error

	def generate_model_json(self, prompt, on_token=None, stop_event=None):
		"""Generate the JSON specification of an atomic DEVSimPy model."""
		schema = AtomicModel.model_json_schema()
		system_prompt = self._load_base_prompt(AI_DIR / "json_gen_prompt.txt")
		system_prompt += "\nReturn a single JSON object conforming to this schema:\n" + json.dumps(
			schema
		)

		messages = [
			{"role": "system", "content": system_prompt},
			{"role": "user", "content": prompt},
		]

		try:
			content = self._chat_completion(
				messages,
				format_schema=schema,
				on_token=on_token,
				stop_event=stop_event,
			)
			return parse_atomic_model_json(content)
		except AIRequestError:
			raise
		except Exception as error:
			raise AIRequestError(_("Validation error: {error}").format(error=error)) from error
