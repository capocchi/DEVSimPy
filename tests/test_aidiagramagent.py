# -*- coding: utf-8 -*- # noqa: UP009

"""Tests for the AI diagram agent panel and its diagram action executor.

Usage:
    python tests/test_aidiagramagent.py --autoclose
"""

import builtins
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest.mock

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
	sys.path.insert(0, PROJECT_ROOT)

from ApplicationController import TestApp

import wx

import AIDiagramAgent as agent_module
import Container
import CoupledStructure
import Menu
from DetachedFrame import DetachedFrame
from devsimpy import devsimpy as devsimpy_module

app = TestApp(0)

MODEL_TEMPLATE = '''# -*- coding: utf-8 -*-

from DomainInterface import DomainBehavior


class {name}(DomainBehavior):
	"""Minimal atomic model used by the AI diagram agent test."""

	def __init__(self):
		DomainBehavior.__init__(self)
'''


def write_model(directory, name):
	"""Create a minimal atomic model and return its python path."""
	path = os.path.join(directory, f"{name}.py")
	with open(path, "w", encoding="utf-8") as stream:
		stream.write(MODEL_TEMPLATE.format(name=name))
	return path


def make_diagram_frame():
	"""Return a real detached frame with an empty diagram."""
	diagram = Container.Diagram()
	return DetachedFrame(None, -1, "AI Diagram Agent Test", diagram)


def wait_until_idle(panel, timeout=5.0):
	"""Pump wx events until the panel worker finishes."""
	deadline = time.time() + timeout
	while panel._busy and time.time() < deadline:
		wx.GetApp().Yield(True)
		time.sleep(0.01)
	wx.GetApp().Yield(True)
	assert not panel._busy, "AI diagram agent request did not finish"


class FakeAdapter:
	"""Adapter stand-in returning a queue of responses."""

	def __init__(self, responses):
		self.responses = list(responses)
		self.calls = []
		self.ready = False

	def ensure_ready(self):
		self.ready = True

	def system_prompt(self):
		return "BASE_AGENT_PROMPT"

	def generate_output(
		self,
		prompt,
		system_prompt="",
		messages_history=None,
		on_token=None,
		stop_event=None,
	):
		self.calls.append(
			{
				"prompt": prompt,
				"system_prompt": system_prompt,
				"messages_history": list(messages_history or []),
				"on_token": on_token,
				"stop_event": stop_event,
			}
		)
		if not self.responses:
			return "{}"
		response = self.responses.pop(0)
		if callable(response):
			return response(prompt, system_prompt, messages_history, stop_event)
		return response


def make_panel(main_window, frame):
	"""Create a panel and a fake adapter factory/catalog context."""
	return agent_module.AIDiagramAgentPanel(frame, main_window=main_window)


def wait_until_voice_idle(panel, timeout=5.0):
	"""Pump wx events until recording/transcription and any request finish."""
	deadline = time.time() + timeout
	while (panel._recording or panel._busy) and time.time() < deadline:
		wx.GetApp().Yield(True)
		time.sleep(0.01)
	wx.GetApp().Yield(True)
	assert not panel._recording, "Voice capture did not finish"
	assert not panel._busy, "AI request did not finish"


def test_parse_agent_response_normalizes_actions():
	raw = """```json
	{
		"message": "Add and connect",
		"actions": [
			{"action": "add_model", "model": "AiSource", "label": "Src", "x": 120, "y": 80},
			{"action": "link", "from": "Src", "output_port": 1, "to": "Snk", "input_port": 2},
			{"action": "move", "name": "Src", "x": "200", "y": 100},
			{"action": "delete", "model": "Snk"}
		]
	}
	```"""
	parsed = agent_module.parse_agent_response(raw)

	assert parsed["message"] == "Add and connect"
	assert [action["action"] for action in parsed["actions"]] == [
		"add_model",
		"connect",
		"move_model",
		"remove_model",
	]
	assert parsed["actions"][0]["x"] == 120.0
	assert parsed["actions"][0]["y"] == 80.0
	assert parsed["actions"][1]["source"] == "Src"
	assert parsed["actions"][1]["source_port"] == 1
	assert parsed["actions"][1]["target"] == "Snk"
	assert parsed["actions"][1]["target_port"] == 2
	assert parsed["actions"][2]["x"] == 200.0
	assert parsed["actions"][2]["y"] == 100.0
	assert parsed["actions"][3]["label"] == "Snk"

	empty = agent_module.parse_agent_response({"message": "Nothing to do"})
	assert empty == {"message": "Nothing to do", "actions": []}

	ports = agent_module.parse_agent_response(
		{
			"message": "Resize ports",
			"actions": [
				{"action": "set_ports", "model": "Src", "inputs": 2},
				{
					"action": "set_model_ports",
					"label": "Snk",
					"input": "3",
					"output": 2,
				},
			],
		}
	)
	assert ports["actions"][0] == {
		"action": "set_ports",
		"label": "Src",
		"inputs": 2,
	}
	assert ports["actions"][1] == {
		"action": "set_ports",
		"label": "Snk",
		"inputs": 3,
		"outputs": 2,
	}

	lifecycle = agent_module.parse_agent_response(
		{
			"message": "Simulate and save",
			"actions": [
				{"action": "simulate"},
				{"action": "saveAs", "filename": "result.dsp"},
				{"action": "save_as"},
			],
		}
	)
	assert lifecycle["actions"] == [
		{"action": "simulate"},
		{"action": "save_as", "path": "result.dsp"},
		{"action": "save_as"},
	]


def test_parse_agent_response_rejects_invalid_payloads():
	invalid_payloads = [
		"not json at all",
		{"message": "x", "actions": "add_model"},
		{"message": "x", "actions": [{"action": "teleport"}]},
		{"actions": [{"action": "connect", "source": "OnlySource"}]},
		{"actions": [{"action": "add_model"}]},
		{"actions": [{"action": "move_model", "label": "Src"}]},
		{"actions": [{"action": "move_model", "label": "Src", "x": "abc", "y": 1}]},
		{"actions": [{"action": "add_model", "model": "Src", "inputs": "bad"}]},
		{"actions": [{"action": "set_ports", "label": "Src"}]},
		{"actions": [{"action": "set_ports", "label": "Src", "inputs": -1}]},
		{"actions": [{"action": "set_ports", "inputs": 2}]},
	]

	for payload in invalid_payloads:
		try:
			agent_module.parse_agent_response(payload)
		except agent_module.DiagramAgentError:
			continue
		raise AssertionError(f"Payload should have been rejected: {payload!r}")


def test_describe_diagram_and_system_prompt():
	diagram = Container.Diagram()
	source = Container.Block("SourceBlock", 0, 1)
	source.move(100, 60)
	target = Container.Block("TargetBlock", 1, 0)
	target.move(300, 140)
	diagram.AddShape(source)
	diagram.AddShape(target)

	connection = Container.ConnectionShape()
	connection.setInput(source, 0)
	connection.setOutput(target, 0)
	connection.x[0], connection.y[0] = source.getPortXY("output", 0)
	connection.x[1], connection.y[1] = target.getPortXY("input", 0)
	diagram.AddShape(connection)

	canvas = types.SimpleNamespace(diagram=diagram)
	snapshot = agent_module.describe_diagram(canvas)

	assert {block["label"]: block for block in snapshot["blocks"]} == {
		"SourceBlock": {
			"label": "SourceBlock",
			"kind": "atomic",
			"inputs": 0,
			"outputs": 1,
			"x": 120.0,
			"y": 80.0,
		},
		"TargetBlock": {
			"label": "TargetBlock",
			"kind": "atomic",
			"inputs": 1,
			"outputs": 0,
			"x": 320.0,
			"y": 160.0,
		},
	}
	assert snapshot["connections"] == [
		{
			"source": "SourceBlock",
			"source_port": 0,
			"target": "TargetBlock",
			"target_port": 0,
		}
	]

	catalog = [
		{
			"name": "AiSource",
			"kind": "atomic",
			"inputs": 0,
			"outputs": 1,
			"python_path": "AiSource.py",
			"archive": "",
		}
	]
	prompt = agent_module.build_agent_system_prompt(
		snapshot, catalog, base_prompt="BASE_DEVS_PROMPT"
	)

	assert prompt.startswith("BASE_DEVS_PROMPT")
	assert "AiSource" in prompt
	assert "SourceBlock" in prompt
	assert "add_model" in prompt
	assert "connect" in prompt
	assert '"action": "simulate"' in prompt
	assert '"action": "save_as"' in prompt
	assert '"secret":' not in prompt
	assert "python_path" not in prompt


def test_diagram_agent_adds_connects_moves_and_removes_models():
	temp_dir = tempfile.mkdtemp(prefix="devsimpy_ai_agent_")
	frame = None
	try:
		write_model(temp_dir, "AiAgentSource")
		write_model(temp_dir, "AiAgentSink")
		catalog = CoupledStructure.build_model_catalog(roots=[temp_dir])

		frame = make_diagram_frame()
		canvas = frame.canvas
		agent = agent_module.DiagramAgent(canvas, catalog=catalog)

		results = agent.execute_actions(
			[
				{
					"action": "add_model",
					"model": "AiAgentSource",
					"label": "Src",
					"x": 100,
					"y": 120,
					"inputs": 0,
					"outputs": 1,
				},
				{
					"action": "add_model",
					"model": "AiAgentSink",
					"label": "Snk",
					"x": 350,
					"y": 200,
					"inputs": 1,
					"outputs": 0,
				},
				{
					"action": "connect",
					"source": "Src",
					"source_port": 0,
					"target": "Snk",
					"target_port": 0,
				},
			]
		)

		assert [result["ok"] for result in results] == [True, True, True], results

		blocks = {
			shape.label: shape
			for shape in canvas.GetDiagram().GetShapeList()
			if isinstance(shape, Container.Block)
		}
		assert set(blocks) == {"Src", "Snk"}
		source = blocks["Src"]
		sink = blocks["Snk"]

		assert (source.x[0], source.y[0]) == (100.0, 120.0)
		assert (sink.x[0], sink.y[0]) == (350.0, 200.0)
		assert source.input == 0
		assert source.output == 1
		assert sink.input == 1
		assert sink.output == 0

		connections = [
			shape
			for shape in canvas.GetDiagram().GetShapeList()
			if isinstance(shape, Container.ConnectionShape)
		]
		assert len(connections) == 1
		connection = connections[0]
		assert connection.input == (source, 0)
		assert connection.output == (sink, 0)
		assert (connection.x[0], connection.y[0]) == source.getPortXY("output", 0)
		assert (connection.x[-1], connection.y[-1]) == sink.getPortXY("input", 0)

		snapshot = agent_module.describe_diagram(canvas)
		assert {block["label"] for block in snapshot["blocks"]} == {"Src", "Snk"}
		assert snapshot["connections"] == [
			{
				"source": "Src",
				"source_port": 0,
				"target": "Snk",
				"target_port": 0,
			}
		]

		duplicate = agent.execute_actions(
			[
				{
					"action": "connect",
					"source": "Src",
					"source_port": 0,
					"target": "Snk",
					"target_port": 0,
				}
			]
		)
		assert duplicate[0]["ok"] is False
		assert "already exists" in duplicate[0]["detail"]
		assert len(
			[
				shape
				for shape in canvas.GetDiagram().GetShapeList()
				if isinstance(shape, Container.ConnectionShape)
			]
		) == 1

		missing_port = agent.execute_actions(
			[
				{
					"action": "connect",
					"source": "Src",
					"source_port": 4,
					"target": "Snk",
					"target_port": 0,
				}
			]
		)
		assert missing_port[0]["ok"] is False
		assert "output port 4" in missing_port[0]["detail"]

		unknown_model = agent.execute_actions(
			[{"action": "add_model", "model": "NoSuchModel", "label": "Ghost"}]
		)
		assert unknown_model[0]["ok"] is False
		assert "catalog" in unknown_model[0]["detail"]
		assert len(
			[
				shape
				for shape in canvas.GetDiagram().GetShapeList()
				if isinstance(shape, Container.Block)
			]
		) == 2

		duplicate_label = agent.execute_actions(
			[{"action": "add_model", "model": "AiAgentSource", "label": "Src"}]
		)
		assert duplicate_label[0]["ok"] is False
		assert "already exists" in duplicate_label[0]["detail"]

		moved = agent.execute_actions(
			[{"action": "move_model", "label": "Src", "x": 220, "y": 150}]
		)
		assert moved[0]["ok"] is True
		assert (source.x[0], source.y[0]) == (220.0, 150.0)
		assert (connection.x[0], connection.y[0]) == source.getPortXY("output", 0)

		removed = agent.execute_actions([{"action": "remove_model", "label": "Snk"}])
		assert removed[0]["ok"] is True
		assert "connection" in removed[0]["detail"]
		remaining = list(canvas.GetDiagram().GetShapeList())
		assert [shape.label for shape in remaining if isinstance(shape, Container.Block)] == [
			"Src"
		]
		assert not any(
			isinstance(shape, Container.ConnectionShape) for shape in remaining
		)

		missing_label = agent.execute_actions(
			[{"action": "remove_model", "label": "Snk"}]
		)
		assert missing_label[0]["ok"] is False
	finally:
		if frame is not None:
			frame.Destroy()
		shutil.rmtree(temp_dir, ignore_errors=True)


def test_diagram_agent_sets_ports_and_checks_connections():
	frame = None
	try:
		frame = make_diagram_frame()
		canvas = frame.canvas

		collector = Container.Block("MsgCol", 1, 1)
		collector.move(200, 100)
		generator1 = Container.Block("Gen1", 0, 1)
		generator1.move(20, 40)
		generator2 = Container.Block("Gen2", 0, 1)
		generator2.move(20, 160)

		for block in (collector, generator1, generator2):
			canvas.AddShape(block)

		connections = []
		for generator in (generator1, generator2):
			connection = Container.ConnectionShape()
			connection.setInput(generator, 0)
			connection.setOutput(collector, 0)
			connection.x[0], connection.y[0] = generator.getPortXY("output", 0)
			connection.x[-1], connection.y[-1] = collector.getPortXY("input", 0)
			canvas.AddShape(connection)
			connections.append(connection)

		agent = agent_module.DiagramAgent(canvas, catalog=[])
		results = agent.execute_actions(
			[
				{"action": "set_ports", "label": "MsgCol", "inputs": 2},
				{
					"action": "connect",
					"source": "Gen2",
					"source_port": 0,
					"target": "MsgCol",
					"target_port": 1,
				},
			]
		)
		assert [result["ok"] for result in results] == [True, True]
		assert collector.input == 2
		assert collector.output == 1
		assert (connections[1].x[-1], connections[1].y[-1]) == (
			collector.getPortXY("input", 0)
		)

		new_connection = [
			shape
			for shape in canvas.GetDiagram().GetShapeList()
			if isinstance(shape, Container.ConnectionShape)
			and shape.output == (collector, 1)
		]
		assert len(new_connection) == 1
		assert new_connection[0].input == (generator2, 0)

		snapshot = agent_module.describe_diagram(canvas)
		collector_data = next(
			block for block in snapshot["blocks"] if block["label"] == "MsgCol"
		)
		assert collector_data["inputs"] == 2

		reduced = agent.execute_actions(
			[{"action": "set_ports", "label": "MsgCol", "inputs": 1}]
		)
		assert reduced[0]["ok"] is False
		assert "Cannot reduce inputs" in reduced[0]["detail"]
		assert collector.input == 2

		collector.lock_flag = True
		locked = agent.execute_actions(
			[{"action": "set_ports", "label": "MsgCol", "inputs": 3}]
		)
		assert locked[0]["ok"] is False
		assert "locked" in locked[0]["detail"]
		collector.lock_flag = False

		unchanged = agent.execute_actions(
			[{"action": "set_ports", "label": "MsgCol", "outputs": 1}]
		)
		assert unchanged[0]["ok"] is True
		assert "already has" in unchanged[0]["detail"]
	finally:
		if frame is not None:
			frame.Destroy()


def test_diagram_agent_simulates_and_saves_as_through_harness():
	frame = None
	try:
		frame = make_diagram_frame()
		canvas = frame.canvas
		calls = []

		class FakeHarness:
			simulate_result = True
			save_result = True

			def OnSimulation(self, event):
				calls.append(("simulate", event.GetEventObject()))
				return self.simulate_result

			def SaveDiagramAs(self, event=None, path=None, notify=True):
				calls.append(("save_as", event.GetEventObject(), path, notify))
				if not self.save_result:
					return None
				return path or os.path.join("dialog", "chosen.dsp")

		harness = FakeHarness()
		agent = agent_module.DiagramAgent(
			canvas, catalog=[], main_window=harness
		)

		empty = agent.execute_actions([{"action": "simulate"}])
		assert empty[0]["ok"] is False
		assert "empty" in empty[0]["detail"]
		assert calls == []

		canvas.AddShape(Container.Block("SimulationBlock", 0, 1))

		results = agent.execute_actions(
			[
				{"action": "simulate"},
				{"action": "save_as", "path": "result.dsp"},
				{"action": "save_as"},
			]
		)
		assert [result["ok"] for result in results] == [True, True, True]
		assert "Started the DEVSimPy simulation" in results[0]["detail"]
		assert "'result.dsp'" in results[1]["detail"]
		assert "chosen.dsp" in results[2]["detail"]
		assert calls == [
			("simulate", harness),
			("save_as", harness, "result.dsp", False),
			("save_as", harness, None, False),
		]

		harness.simulate_result = False
		harness.save_result = False
		failed = agent.execute_actions(
			[
				{"action": "simulate"},
				{"action": "save_as", "path": "result.dsp"},
			]
		)
		assert [result["ok"] for result in failed] == [False, False]
		assert "could not start the simulation" in failed[0]["detail"]
		assert "Could not save" in failed[1]["detail"]
	finally:
		if frame is not None:
			frame.Destroy()


def test_main_window_save_diagram_as_with_path():
	temp_dir = tempfile.mkdtemp(prefix="devsimpy_ai_save_as_")
	frame = None
	try:
		frame = make_diagram_frame()
		canvas = frame.canvas
		canvas.AddShape(Container.Block("SavedBlock", 0, 1))

		class FakeNotebook:
			def __init__(self):
				self.texts = ["Diagram0*"]
				self.added = []

			def GetCurrentPage(self):
				return canvas

			def GetSelection(self):
				return 0

			def SetPageText(self, selection, text):
				self.texts[selection] = text

			def AddEditPage(self, label, diagram):
				self.added.append((label, diagram))

		class FakeToolbar:
			def __init__(self):
				self.enabled = []

			def EnableTool(self, tool_id, flag):
				self.enabled.append((tool_id, flag))

		notebook = FakeNotebook()
		toolbar = FakeToolbar()
		host = types.SimpleNamespace(
			nb2=notebook,
			home=temp_dir,
			openFileList=[""],
			GetWindowByEvent=lambda event: None,
			GetToolBar=lambda: toolbar,
		)

		target = os.path.join(temp_dir, "saved_model")
		saved = devsimpy_module.MainApplication.SaveDiagramAs(
			host, path=target, notify=False
		)
		assert saved == f"{target}.dsp"
		assert os.path.exists(saved)
		assert canvas.GetDiagram().last_name_saved == saved
		assert canvas.GetDiagram().modify is False
		assert notebook.texts == ["saved_model"]
		assert notebook.added == []
		assert toolbar.enabled == [(Menu.ID_SAVE, False)]

		second = devsimpy_module.MainApplication.SaveDiagramAs(
			host, path="copy_model.dsp", notify=False
		)
		assert second == os.path.join(temp_dir, "copy_model.dsp")
		assert os.path.exists(second)
		assert [label for label, _ in notebook.added] == ["copy_model"]
	finally:
		if frame is not None:
			frame.Destroy()
		shutil.rmtree(temp_dir, ignore_errors=True)


def test_diagram_agent_actions_support_undo_and_redo():
	temp_dir = tempfile.mkdtemp(prefix="devsimpy_ai_agent_undo_")
	frame = None
	try:
		write_model(temp_dir, "AiAgentUndoModel")
		catalog = CoupledStructure.build_model_catalog(roots=[temp_dir])

		frame = make_diagram_frame()
		canvas = frame.canvas
		agent = agent_module.DiagramAgent(canvas, catalog=catalog)

		results = agent.execute_actions(
			[
				{
					"action": "add_model",
					"model": "AiAgentUndoModel",
					"label": "Undoable",
					"x": 140,
					"y": 90,
				}
			]
		)
		assert results[0]["ok"] is True
		assert len(canvas.GetDiagram().GetShapeList()) == 1

		assert canvas.ApplyUndo() is True
		assert list(canvas.GetDiagram().GetShapeList()) == []

		assert canvas.ApplyRedo() is True
		restored = list(canvas.GetDiagram().GetShapeList())
		assert len(restored) == 1
		assert restored[0].label == "Undoable"
	finally:
		if frame is not None:
			frame.Destroy()
		shutil.rmtree(temp_dir, ignore_errors=True)


def test_panel_send_applies_actions_and_repairs_invalid_response():
	temp_dir = tempfile.mkdtemp(prefix="devsimpy_ai_agent_panel_")
	frame = None
	previous_ia = getattr(builtins, "SELECTED_IA", "")
	try:
		write_model(temp_dir, "AiPanelSource")
		write_model(temp_dir, "AiPanelSink")
		catalog = CoupledStructure.build_model_catalog(roots=[temp_dir])

		frame = make_diagram_frame()
		canvas = frame.canvas
		notebook = types.SimpleNamespace(
			GetSelection=lambda: 0,
			GetPage=lambda selection: canvas,
		)
		main_window = types.SimpleNamespace(
			GetDiagramNotebook=lambda: notebook,
		)
		panel = make_panel(main_window, frame)

		valid_response = json.dumps(
			{
				"message": "Created and connected the models.",
				"actions": [
					{
						"action": "add_model",
						"model": "AiPanelSource",
						"label": "Src",
						"x": 120,
						"y": 100,
						"inputs": 0,
						"outputs": 1,
					},
					{
						"action": "add_model",
						"model": "AiPanelSink",
						"label": "Snk",
						"x": 360,
						"y": 180,
						"inputs": 1,
						"outputs": 0,
					},
					{
						"action": "connect",
						"source": "Src",
						"source_port": 0,
						"target": "Snk",
						"target_port": 0,
					},
				],
			}
		)
		adapter = FakeAdapter(["this is not JSON", valid_response])

		with unittest.mock.patch.object(
			agent_module.AdapterFactory,
			"get_adapter_instance",
			return_value=adapter,
		) as get_adapter, unittest.mock.patch.object(
			agent_module.CoupledStructure,
			"build_model_catalog",
			return_value=catalog,
		):
			panel.prompt_input.SetValue("Add a source and a sink and connect them")
			panel._on_send()
			wait_until_idle(panel)

		assert get_adapter.call_count == 1
		assert len(adapter.calls) == 2
		assert adapter.calls[0]["prompt"] == "Add a source and a sink and connect them"
		assert "BASE_AGENT_PROMPT" in adapter.calls[0]["system_prompt"]
		assert "AiPanelSource" in adapter.calls[0]["system_prompt"]
		assert "Current diagram:" in adapter.calls[0]["system_prompt"]
		assert adapter.calls[0]["messages_history"][0]["role"] == "system"
		assert adapter.calls[0]["messages_history"][-1]["content"].startswith(
			"Add a source and a sink"
		)

		repair_history = adapter.calls[1]["messages_history"]
		assert repair_history[-2]["role"] == "assistant"
		assert repair_history[-2]["content"] == "this is not JSON"
		assert repair_history[-1]["role"] == "user"
		assert "previous answer was not valid" in repair_history[-1]["content"]

		output = panel.output.GetValue()
		assert "Assistant: Created and connected the models." in output
		assert output.count("[OK]") == 3
		assert "[OK] add_model:" in output
		assert "[OK] connect:" in output
		assert "3/3 action(s) applied." in output
		assert "Invalid AI responses: 1" in output
		assert "attempt 1:" in output
		assert "Work details:" in output
		assert "AI attempts: 2" in output
		assert "Actions: 3/3 succeeded" in output
		assert "[ERROR]" not in output
		assert panel.prompt_input.GetValue() == ""
		assert panel._busy is False
		assert panel.send_button.IsEnabled()
		assert not panel.stop_button.IsEnabled()
		assert len(panel._history) == 2

		blocks = [
			shape
			for shape in canvas.GetDiagram().GetShapeList()
			if isinstance(shape, Container.Block)
		]
		connections = [
			shape
			for shape in canvas.GetDiagram().GetShapeList()
			if isinstance(shape, Container.ConnectionShape)
		]
		assert sorted(shape.label for shape in blocks) == ["Snk", "Src"]
		assert len(connections) == 1
	finally:
		builtins.SELECTED_IA = previous_ia
		if frame is not None:
			frame.Destroy()
		shutil.rmtree(temp_dir, ignore_errors=True)


def test_panel_runs_simulate_and_save_as_actions():
	temp_dir = tempfile.mkdtemp(prefix="devsimpy_ai_panel_lifecycle_")
	frame = None
	previous_ia = getattr(builtins, "SELECTED_IA", "")
	try:
		frame = make_diagram_frame()
		canvas = frame.canvas
		canvas.AddShape(Container.Block("PanelSimulationBlock", 0, 1))
		notebook = types.SimpleNamespace(
			GetSelection=lambda: 0,
			GetPage=lambda selection: canvas,
		)
		calls = []

		class FakeMainWindow:
			def GetDiagramNotebook(self):
				return notebook

			def OnSimulation(self, event):
				calls.append(("simulate", event.GetEventObject()))
				return True

			def SaveDiagramAs(self, event=None, path=None, notify=True):
				calls.append(("save_as", event.GetEventObject(), path, notify))
				return os.path.join(temp_dir, path or "dialog.dsp")

		main_window = FakeMainWindow()
		panel = make_panel(main_window, frame)
		builtins.SELECTED_IA = "DummyAI"
		adapter = FakeAdapter(
			[
				json.dumps(
					{
						"message": "Simulating and saving the diagram.",
						"actions": [
							{"action": "simulate"},
							{"action": "saveAs", "filename": "result.dsp"},
						],
					}
				)
			]
		)

		with unittest.mock.patch.object(
			agent_module.AdapterFactory,
			"get_adapter_instance",
			return_value=adapter,
		), unittest.mock.patch.object(
			agent_module.CoupledStructure,
			"build_model_catalog",
			return_value=[],
		):
			panel.prompt_input.SetValue(
				"Simulate the diagram and save it as result.dsp"
			)
			panel._on_send()
			wait_until_idle(panel)

		assert calls == [
			("simulate", main_window),
			("save_as", main_window, "result.dsp", False),
		]
		output = panel.output.GetValue()
		assert "Assistant: Simulating and saving the diagram." in output
		assert "[OK] simulate:" in output
		assert "[OK] save_as:" in output
		assert "2/2 action(s) applied." in output
		assert "[ERROR]" not in output
	finally:
		builtins.SELECTED_IA = previous_ia
		if frame is not None:
			frame.Destroy()
		shutil.rmtree(temp_dir, ignore_errors=True)


def test_panel_reports_invalid_response_after_retries_and_missing_provider():
	frame = None
	previous_ia = getattr(builtins, "SELECTED_IA", "")
	try:
		frame = make_diagram_frame()
		canvas = frame.canvas
		notebook = types.SimpleNamespace(
			GetSelection=lambda: 0,
			GetPage=lambda selection: canvas,
		)
		main_window = types.SimpleNamespace(GetDiagramNotebook=lambda: notebook)
		panel = make_panel(main_window, frame)

		builtins.SELECTED_IA = ""
		panel.prompt_input.SetValue("Do something")
		panel._on_send()
		assert "Select an AI provider in Preferences first." in panel.output.GetValue()
		assert panel._busy is False

		builtins.SELECTED_IA = "DummyAI"
		adapter = FakeAdapter(["bad one", "bad two"])
		with unittest.mock.patch.object(
			agent_module.AdapterFactory,
			"get_adapter_instance",
			return_value=adapter,
		), unittest.mock.patch.object(
			agent_module.CoupledStructure,
			"build_model_catalog",
			return_value=[],
		):
			panel.prompt_input.SetValue("Still invalid")
			panel._on_send()
			wait_until_idle(panel)

		assert len(adapter.calls) == 2
		output = panel.output.GetValue()
		assert "Request failed:" in output
		assert panel._busy is False
		assert list(canvas.GetDiagram().GetShapeList()) == []
	finally:
		builtins.SELECTED_IA = previous_ia
		if frame is not None:
			frame.Destroy()


def test_show_menu_and_main_window_toggle_ai_agent_panel():
	class FakeFrame:
		def __init__(self):
			self.bindings = []
			self.openFileList = []

		def Bind(self, *args, **kwargs):
			self.bindings.append((args, kwargs))

		def GetDiagramNotebook(self):
			return types.SimpleNamespace()

		def OnShowAIAgent(self, event):
			pass

		def __getattr__(self, name):
			return lambda *args, **kwargs: None

	class FakeMenuBar:
		def __init__(self, frame):
			self.frame = frame

		def GetParent(self):
			return self.frame

	frame = FakeFrame()
	show_menu = Menu.ShowMenu(FakeMenuBar(frame)).get()
	items = {item.GetItemLabelText(): item for item in show_menu.GetMenuItems()}

	assert "AI Diagram Agent" in items
	assert items["AI Diagram Agent"].GetId() == Menu.ID_SHOW_AI_AGENT
	assert not items["AI Diagram Agent"].IsChecked()
	assert any(
		args[1].__name__ == "OnShowAIAgent"
		and kwargs.get("id") == Menu.ID_SHOW_AI_AGENT
		for args, kwargs in frame.bindings
	)

	class FakePane:
		def __init__(self):
			self.shown = None

		def Show(self, flag):
			self.shown = flag
			return self

	class FakeManager:
		def __init__(self):
			self.pane = FakePane()
			self.pane_name = None
			self.updates = 0

		def GetPane(self, name):
			self.pane_name = name
			return self.pane

		def Update(self):
			self.updates += 1

	class FakeMenuItem:
		def IsChecked(self):
			return True

	class FakeMenuBar2:
		def FindItemById(self, item_id):
			self.item_id = item_id
			return FakeMenuItem()

	manager = FakeManager()
	menu_bar = FakeMenuBar2()
	host = types.SimpleNamespace(
		GetMenuBar=lambda: menu_bar,
		GetMGR=lambda: manager,
	)
	event = types.SimpleNamespace(GetId=lambda: Menu.ID_SHOW_AI_AGENT)

	devsimpy_module.MainApplication.OnShowAIAgent(host, event)

	assert manager.pane_name == "ai_agent"
	assert manager.pane.shown is True
	assert manager.updates == 1
	assert menu_bar.item_id == Menu.ID_SHOW_AI_AGENT

	panel = object()
	assert (
		devsimpy_module.MainApplication.GetAIDiagramAgentPanel(
			types.SimpleNamespace(ai_agent_panel=panel)
		)
		is panel
	)


def test_main_window_persists_and_restores_open_views():
	class FakeConfig:
		def __init__(self):
			self.values = {}
			self.flushed = 0

		def Exists(self, key):
			return key in self.values

		def Read(self, key):
			return self.values.get(key, "")

		def Write(self, key, value):
			self.values[key] = value

		def Flush(self):
			self.flushed += 1

	class FakeManager:
		def __init__(self):
			self.perspective = "layout|ai_agent=shown"
			self.loaded = []
			self.updates = 0

		def SavePerspective(self):
			return self.perspective

		def LoadPerspective(self, layout):
			self.loaded.append(layout)
			return layout == self.perspective

		def Update(self):
			self.updates += 1

	config = FakeConfig()
	manager = FakeManager()
	host = types.SimpleNamespace(
		cfg=config,
		_mgr=manager,
		SanitizeLayoutPerspective=devsimpy_module.MainApplication.SanitizeLayoutPerspective,
	)

	devsimpy_module.MainApplication.SaveLayoutProfile(host)
	assert config.values["layout"] == "layout|ai_agent=shown"
	assert config.flushed == 1

	manager.perspective = "different"
	manager.loaded = []
	assert devsimpy_module.MainApplication.RestoreLayoutProfile(host) is False
	assert manager.loaded == ["layout|ai_agent=shown"]
	assert manager.updates == 0

	manager.perspective = "layout|ai_agent=shown"
	manager.loaded = []
	assert devsimpy_module.MainApplication.RestoreLayoutProfile(host) is True
	assert manager.loaded == ["layout|ai_agent=shown"]
	assert manager.updates == 1

	invalid_center = (
		"layout3|name=nb1;state=1|"
		"name=nb2;caption=;state=768;dir=5;layer=2;row=3;pos=4;"
		"bestw=20;besth=21|dock_size(5,0,1)=22|"
	)
	fixed_center = devsimpy_module.MainApplication.SanitizeLayoutPerspective(
		invalid_center
	)
	assert "name=nb2;caption=;state=768;dir=5;layer=0;row=0;pos=0;" in fixed_center
	assert "name=nb1;state=1" in fixed_center

	empty_host = types.SimpleNamespace(cfg=FakeConfig(), _mgr=FakeManager())
	assert devsimpy_module.MainApplication.RestoreLayoutProfile(empty_host) is False

	class FakeItem:
		def __init__(self):
			self.checked = None

		def Check(self, flag):
			self.checked = flag

	class FakePane:
		def __init__(self, shown):
			self.shown = shown

		def IsShown(self):
			return self.shown

	class FakeViewManager:
		def __init__(self):
			self.panes = {
				"shell": FakePane(False),
				"editor": FakePane(False),
				"ai_agent": FakePane(True),
			}

		def GetPane(self, name):
			return self.panes[name]

	items = {
		Menu.ID_SHOW_SHELL: FakeItem(),
		Menu.ID_SHOW_EDITOR: FakeItem(),
		Menu.ID_SHOW_AI_AGENT: FakeItem(),
	}
	menu_bar = types.SimpleNamespace(
		FindItemById=lambda item_id: items.get(item_id)
	)
	view_host = types.SimpleNamespace(
		GetMenuBar=lambda: menu_bar,
		_mgr=FakeViewManager(),
	)
	devsimpy_module.MainApplication.SyncViewMenuChecks(view_host)
	assert items[Menu.ID_SHOW_SHELL].checked is False
	assert items[Menu.ID_SHOW_EDITOR].checked is False
	assert items[Menu.ID_SHOW_AI_AGENT].checked is True


def test_read_context_files_and_prompt_include_context():
	temp_dir = tempfile.mkdtemp(prefix="devsimpy_ai_agent_context_")
	try:
		notes_path = os.path.join(temp_dir, "notes.txt")
		other_path = os.path.join(temp_dir, "other.txt")
		missing_path = os.path.join(temp_dir, "missing.txt")
		binary_path = os.path.join(temp_dir, "binary.dat")

		with open(notes_path, "w", encoding="utf-8") as stream:
			stream.write("Hello context world")
		with open(other_path, "w", encoding="utf-8") as stream:
			stream.write("Second file")
		with open(binary_path, "wb") as stream:
			stream.write(b"\x00\x01\x02binary")

		files, errors = agent_module.read_context_files(
			[notes_path, notes_path, missing_path, binary_path]
		)
		assert [item["name"] for item in files] == ["notes.txt"]
		assert files[0]["content"] == "Hello context world"
		assert files[0]["truncated"] is False
		error_paths = {item["path"] for item in errors}
		assert os.path.abspath(missing_path) in error_paths
		assert os.path.abspath(binary_path) in error_paths

		truncated_files, _ = agent_module.read_context_files(
			[notes_path], max_file_chars=5
		)
		assert truncated_files[0]["content"] == "Hello"
		assert truncated_files[0]["truncated"] is True

		limited_files, limited_errors = agent_module.read_context_files(
			[notes_path, other_path], max_files=1
		)
		assert [item["name"] for item in limited_files] == ["notes.txt"]
		assert any("Too many files" in item["error"] for item in limited_errors)

		prompt = agent_module.build_agent_system_prompt(
			diagram={"blocks": [], "connections": []},
			catalog=[],
			context_files=files,
		)
		assert "Attached context files" in prompt
		assert f"=== FILE: {os.path.abspath(notes_path)} ===" in prompt
		assert "Hello context world" in prompt
	finally:
		shutil.rmtree(temp_dir, ignore_errors=True)


def test_panel_context_files_and_work_details():
	temp_dir = tempfile.mkdtemp(prefix="devsimpy_ai_agent_panel_context_")
	frame = None
	previous_ia = getattr(builtins, "SELECTED_IA", "")
	try:
		notes_path = os.path.join(temp_dir, "agent_notes.txt")
		missing_path = os.path.join(temp_dir, "missing.txt")
		with open(notes_path, "w", encoding="utf-8") as stream:
			stream.write("Important context: use AiPanelSource first.")

		frame = make_diagram_frame()
		canvas = frame.canvas
		notebook = types.SimpleNamespace(
			GetSelection=lambda: 0,
			GetPage=lambda selection: canvas,
		)
		main_window = types.SimpleNamespace(
			GetDiagramNotebook=lambda: notebook,
		)
		panel = make_panel(main_window, frame)

		added = panel.add_context_files([notes_path, notes_path, missing_path])
		assert added == 1
		assert panel.get_context_files() == [os.path.abspath(notes_path)]
		assert panel.context_list.GetStrings() == [os.path.abspath(notes_path)]
		assert "Context files (1)" in panel.context_label.GetLabel()
		assert "Skipped missing context file:" in panel.output.GetValue()

		builtins.SELECTED_IA = "DummyAI"
		adapter = FakeAdapter(
			[json.dumps({"message": "Acknowledged.", "actions": []})]
		)
		with unittest.mock.patch.object(
			agent_module.AdapterFactory,
			"get_adapter_instance",
			return_value=adapter,
		), unittest.mock.patch.object(
			agent_module.CoupledStructure,
			"build_model_catalog",
			return_value=[],
		):
			panel.output.Clear()
			panel.prompt_input.SetValue("Use the attached notes")
			panel._on_send()
			wait_until_idle(panel)

		assert len(adapter.calls) == 1
		system_prompt = adapter.calls[0]["system_prompt"]
		assert "Attached context files" in system_prompt
		assert "agent_notes.txt" in system_prompt
		assert "Important context: use AiPanelSource first." in system_prompt

		output = panel.output.GetValue()
		assert "Assistant: Acknowledged." in output
		assert "Context files sent: agent_notes.txt" in output
		assert "No diagram actions were requested." in output
		assert "Work details:" in output
		assert "AI attempts: 1" in output
		assert "Context files: 1" in output

		panel.context_list.SetSelection(0)
		assert panel.remove_selected_context_files() == 1
		assert panel.get_context_files() == []
		assert panel.context_list.IsEmpty()

		panel.add_context_files([notes_path])
		panel.clear_context_files()
		assert panel.get_context_files() == []
		assert "Context files (0)" in panel.context_label.GetLabel()
	finally:
		builtins.SELECTED_IA = previous_ia
		if frame is not None:
			frame.Destroy()
		shutil.rmtree(temp_dir, ignore_errors=True)


def test_voice_helpers_language_code():
	assert agent_module.voice_language_code("fr") == "fr-FR"
	assert agent_module.voice_language_code("en_US") == "en-US"
	assert agent_module.voice_language_code("fr-CA") == "fr-CA"


def test_capture_microphone_records_until_stop_and_transcribes():
	import threading

	import numpy as np

	rate = 16000
	blocksize = int(rate * agent_module.VOICE_BLOCK_SECONDS)
	block = np.full((blocksize, 1), 500, dtype=np.int16)
	stop_event = threading.Event()
	reads = {"count": 0}

	class FakeStream:
		def __init__(self, **kwargs):
			self.kwargs = kwargs

		def __enter__(self):
			return self

		def __exit__(self, exc_type, exc, tb):
			return False

		def read(self, frames):
			assert frames == blocksize
			reads["count"] += 1
			if reads["count"] >= 3:
				stop_event.set()
			return block, False

	fake_sounddevice = types.SimpleNamespace(
		query_devices=lambda kind="input": {"default_samplerate": rate},
		InputStream=FakeStream,
	)
	captured = {}

	class FakeAudioData:
		def __init__(self, frame_data, sample_rate, sample_width):
			captured["frame_data"] = frame_data
			captured["sample_rate"] = sample_rate
			captured["sample_width"] = sample_width

	class UnknownValueError(Exception):
		pass

	class RequestError(Exception):
		pass

	class FakeRecognizer:
		def recognize_google(self, audio, language="en-US"):
			captured["recognized"] = language
			return "hello diagram"

	fake_speech_recognition = types.SimpleNamespace(
		Recognizer=FakeRecognizer,
		AudioData=FakeAudioData,
		UnknownValueError=UnknownValueError,
		RequestError=RequestError,
	)

	with unittest.mock.patch.dict(
		sys.modules,
		{
			"sounddevice": fake_sounddevice,
			"speech_recognition": fake_speech_recognition,
		},
	):
		audio_bytes, sample_rate = agent_module.capture_microphone(
			stop_event
		)
		result = agent_module.transcribe_audio(
			audio_bytes, sample_rate, language="en"
		)

	assert result == "hello diagram"
	assert reads["count"] == 3
	assert sample_rate == rate
	assert captured["sample_rate"] == rate
	assert captured["sample_width"] == 2
	assert captured["recognized"] == "en-US"
	assert len(audio_bytes) == blocksize * 2 * 3

	### an immediately stopped recording must fail with a clear error
	stopped = threading.Event()
	stopped.set()
	with unittest.mock.patch.dict(
		sys.modules, {"sounddevice": fake_sounddevice}
	):
		try:
			agent_module.capture_microphone(stopped)
		except agent_module.VoiceIntegrationError as error:
			assert "No audio was recorded" in str(error)
		else:
			raise AssertionError("Expected VoiceIntegrationError")


def test_transcript_refinement_prompt_and_cleanup():
	prompt = agent_module.build_transcript_refinement_prompt(
		{"blocks": [{"label": "PromptBlock"}], "connections": []}
	)
	assert "speech-to-text" in prompt
	assert "PromptBlock" in prompt
	assert "Return only the corrected request" in prompt

	assert (
		agent_module.clean_refined_transcript(
			'```\nCorrected: Create a source.\n```'
		)
		== "Create a source."
	)
	assert (
		agent_module.clean_refined_transcript('"Add a sink"')
		== "Add a sink"
	)
	assert (
		agent_module.clean_refined_transcript("  Add a sink  ")
		== "Add a sink"
	)


def test_panel_start_stop_recording_refines_transcript_with_ai():
	frame = None
	previous_ia = getattr(builtins, "SELECTED_IA", "")
	try:
		frame = make_diagram_frame()
		canvas = frame.canvas
		canvas.AddShape(Container.Block("PromptBlock", 0, 1))
		notebook = types.SimpleNamespace(
			GetSelection=lambda: 0,
			GetPage=lambda selection: canvas,
		)
		main_window = types.SimpleNamespace(
			GetDiagramNotebook=lambda: notebook,
			language="en",
		)
		panel = make_panel(main_window, frame)
		builtins.SELECTED_IA = "DummyAI"

		captured_languages = []
		error_to_raise = {"value": None}
		result_text = {"value": "voice request"}

		def fake_record_and_transcribe(stop_event, language=None, **kwargs):
			captured_languages.append(language)
			stop_event.wait(2.0)
			assert stop_event.is_set(), "Recording was not stopped"
			if error_to_raise["value"] is not None:
				raise error_to_raise["value"]
			return result_text["value"]

		def fail_refinement(*args, **kwargs):
			raise RuntimeError("provider offline")

		adapter = FakeAdapter(
			[
				"```\nCorrected: Create a source and connect it.\n```",
				'"Append second part"',
				fail_refinement,
			]
		)

		with unittest.mock.patch.object(
			agent_module,
			"record_and_transcribe_microphone",
			fake_record_and_transcribe,
		), unittest.mock.patch.object(
			agent_module.AdapterFactory,
			"get_adapter_instance",
			return_value=adapter,
		), unittest.mock.patch.object(
			agent_module.CoupledStructure,
			"build_model_catalog",
			return_value=[],
		):
			assert panel.record_button.IsEnabled()
			assert not panel.stop_recording_button.IsEnabled()
			panel._on_start_recording()
			assert panel._recording is True
			assert not panel.record_button.IsEnabled()
			assert not panel.send_button.IsEnabled()
			assert panel.stop_recording_button.IsEnabled()
			assert "Recording..." in panel.output.GetValue()

			panel._on_stop_recording()
			assert panel._recording_stopping is True
			assert not panel.stop_recording_button.IsEnabled()
			wait_until_voice_idle(panel)

			assert captured_languages == ["en-US"]
			assert (
				panel.prompt_input.GetValue()
				== "Create a source and connect it."
			)
			assert len(adapter.calls) == 1
			assert adapter.calls[0]["prompt"] == "voice request"
			assert "speech-to-text" in adapter.calls[0]["system_prompt"]
			assert "PromptBlock" in adapter.calls[0]["system_prompt"]
			assert (
				"Refining transcript with the AI provider..."
				in panel.output.GetValue()
			)
			assert (
				"Transcribed: Create a source and connect it."
				in panel.output.GetValue()
			)
			assert (
				"User: Create a source and connect it."
				not in panel.output.GetValue()
			)
			assert panel.record_button.IsEnabled()
			assert not panel.stop_recording_button.IsEnabled()
			assert panel.send_button.IsEnabled()

			### refined transcript is appended to existing prompt text
			panel.prompt_input.SetValue("Existing request")
			result_text["value"] = "second part"
			panel._on_start_recording()
			panel._on_stop_recording()
			wait_until_voice_idle(panel)
			assert (
				panel.prompt_input.GetValue()
				== "Existing request Append second part"
			)

			### AI refinement failure falls back to the raw transcript
			panel.prompt_input.SetValue("")
			result_text["value"] = "noisy raw request"
			panel._on_start_recording()
			panel._on_stop_recording()
			wait_until_voice_idle(panel)
			assert panel.prompt_input.GetValue() == "noisy raw request"
			assert "provider offline" in panel.output.GetValue()
			assert "using the raw transcript" in panel.output.GetValue()

			error_to_raise["value"] = agent_module.VoiceIntegrationError(
				"No audio was recorded."
			)
			panel.prompt_input.SetValue("")
			panel._on_start_recording()
			panel._on_stop_recording()
			wait_until_voice_idle(panel)
			assert "Voice input failed: No audio was recorded." in (
				panel.output.GetValue()
			)
			assert panel.prompt_input.GetValue() == ""
			assert panel.record_button.IsEnabled()

			error_to_raise["value"] = None
			result_text["value"] = "   "
			panel._on_start_recording()
			panel._on_stop_recording()
			wait_until_voice_idle(panel)
			assert "No speech was recognized." in panel.output.GetValue()
			assert len(adapter.calls) == 3

			### without a selected provider the raw transcript is used
			builtins.SELECTED_IA = ""
			result_text["value"] = "raw request"
			panel._on_start_recording()
			panel._on_stop_recording()
			wait_until_voice_idle(panel)
			assert panel.prompt_input.GetValue() == "raw request"
			assert len(adapter.calls) == 3
	finally:
		builtins.SELECTED_IA = previous_ia
		if frame is not None:
			frame.Destroy()


if __name__ == "__main__":
	test_parse_agent_response_normalizes_actions()
	test_parse_agent_response_rejects_invalid_payloads()
	test_describe_diagram_and_system_prompt()
	test_diagram_agent_adds_connects_moves_and_removes_models()
	test_diagram_agent_sets_ports_and_checks_connections()
	test_diagram_agent_simulates_and_saves_as_through_harness()
	test_main_window_save_diagram_as_with_path()
	test_diagram_agent_actions_support_undo_and_redo()
	test_panel_send_applies_actions_and_repairs_invalid_response()
	test_panel_runs_simulate_and_save_as_actions()
	test_panel_reports_invalid_response_after_retries_and_missing_provider()
	test_show_menu_and_main_window_toggle_ai_agent_panel()
	test_main_window_persists_and_restores_open_views()
	test_read_context_files_and_prompt_include_context()
	test_panel_context_files_and_work_details()
	test_voice_helpers_language_code()
	test_capture_microphone_records_until_stop_and_transcribes()
	test_transcript_refinement_prompt_and_cleanup()
	test_panel_start_stop_recording_refines_transcript_with_ai()

	print("\nAll AI diagram agent tests passed!")
