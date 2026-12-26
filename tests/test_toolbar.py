"""Tests for the main and detached-frame toolbars.

Run with:
    python tests/test_toolbar.py --autoclose
"""

import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
	sys.path.insert(0, PROJECT_ROOT)

from ApplicationController import TestApp

import wx

import Container
import Menu
from DetachedFrame import DetachedFrame
from devsimpy import devsimpy as devsimpy_module

app = TestApp(0)


class _FakePage:
	"""Minimal diagram page for building the main toolbar."""

	def GetCurrentLevel(self):
		return 0


class _FakeNotebook:
	"""Minimal notebook exposing a current diagram page."""

	def GetCurrentPage(self):
		return _FakePage()


def _toolbar_items(toolbar):
	"""Return ``(kind, position, tool)`` entries for a toolbar."""

	items = []
	for position in range(toolbar.GetToolsCount()):
		tool = toolbar.GetToolByPos(position)
		if tool.IsStretchableSpace():
			kind = "stretch"
		elif tool.IsSeparator():
			kind = "separator"
		elif tool.IsControl():
			kind = "control"
		else:
			kind = "tool"
		items.append((kind, position, tool))
	return items


def _tool_groups(toolbar):
	"""Split toolbar tool identifiers into groups separated by separators."""

	groups = []
	current = []
	for kind, _position, tool in _toolbar_items(toolbar):
		if kind == "separator":
			groups.append(current)
			current = []
		elif kind == "tool":
			current.append(tool.GetId())
	groups.append(current)
	return groups


def _assert_hover_help(toolbar):
	"""Every toolbar icon must expose tooltip and long-help text."""

	tools = []
	for kind, _position, tool in _toolbar_items(toolbar):
		if kind != "tool":
			continue
		short_help = toolbar.GetToolShortHelp(tool.GetId())
		long_help = toolbar.GetToolLongHelp(tool.GetId())
		assert short_help and short_help.strip(), (tool.GetId(), short_help)
		assert long_help and long_help.strip(), (tool.GetId(), long_help)
		assert short_help != long_help, (tool.GetId(), short_help)
		assert "glongHelpString" not in long_help, long_help
		tools.append((tool.GetId(), short_help, long_help))
	assert tools
	return tools


def _send_tool_event(frame, tool_id):
	"""Deliver a toolbar command event to ``frame``."""

	event = wx.CommandEvent(wx.wxEVT_TOOL, tool_id)
	event.SetEventObject(frame.GetToolBar())
	frame.GetEventHandler().ProcessEvent(event)


def _make_main_toolbar_host():
	"""Create a lightweight frame and populate its real main toolbar."""

	frame = wx.Frame(None, title="Toolbar test")
	frame.nb2 = _FakeNotebook()
	calls = {"help": 0, "down": 0, "up": 0}

	for name in (
		"OnNew",
		"OnOpenFile",
		"OnPrintPreview",
		"OnSaveFile",
		"OnSaveAsFile",
		"OnUndo",
		"OnRedo",
		"OnZoom",
		"OnUnZoom",
		"AnnuleZoom",
		"OnPriorityGUI",
		"OnCheck",
		"OnPlugins",
		"OnSimulation",
		"OnDirectConnector",
		"OnSquareConnector",
		"OnLinearConnector",
		"OnCurveConnector",
		"OnDownWard",
		"OnUpWard",
		"OnShowToolbarHelp",
		"OnNewModel",
		"OnSpin",
	):
		setattr(frame, name, lambda event: None)

	frame.OnShowToolbarHelp = lambda event: calls.__setitem__("help", calls["help"] + 1)
	frame.OnDownWard = lambda event: calls.__setitem__("down", calls["down"] + 1)
	frame.OnUpWard = lambda event: calls.__setitem__("up", calls["up"] + 1)
	frame.CheckSuspendedSimulations = lambda: None

	devsimpy_module.MainApplication.MakeToolBar(frame)
	return frame, calls


def test_main_toolbar_separators_and_hover_help():
	"""The main toolbar has clear groups and informative hover text."""

	frame, calls = _make_main_toolbar_host()
	try:
		toolbar = frame.GetToolBar()
		toggle_list = frame.toggle_list

		assert _tool_groups(toolbar) == [
			[wx.ID_NEW, wx.ID_OPEN, wx.ID_PREVIEW_PRINT, wx.ID_SAVE, wx.ID_SAVEAS],
			[wx.ID_UNDO, wx.ID_REDO],
			[Menu.ID_ZOOMIN_DIAGRAM, Menu.ID_ZOOMOUT_DIAGRAM, Menu.ID_UNZOOM_DIAGRAM],
			[
				Menu.ID_PRIORITY_DIAGRAM,
				Menu.ID_CHECK_DIAGRAM,
				Menu.ID_PLUGINS_SHAPE,
				Menu.ID_SIM_DIAGRAM,
			],
			[
				toggle_list[0],
				toggle_list[1],
				toggle_list[2],
				toggle_list[3],
			],
			[toggle_list[5], toggle_list[4]],
			[toggle_list[6]],
		]

		tools = _assert_hover_help(toolbar)
		help_by_id = {tool_id: (short, long) for tool_id, short, long in tools}

		curve_short, curve_long = help_by_id[toggle_list[3]]
		assert "Curve" in curve_short
		assert "routed around" in curve_short
		assert "model blocks" in curve_long
		assert "right-angle" in help_by_id[toggle_list[1]][0]
		assert "history" in help_by_id[wx.ID_UNDO][1]

		control_entries = [
			(position, tool.GetControl())
			for kind, position, tool in _toolbar_items(toolbar)
			if kind == "control"
		]
		assert len(control_entries) == 3
		assert "Abstraction level" in control_entries[0][1].GetToolTipText()
		assert "Select the abstraction level" in control_entries[1][1].GetToolTipText()
		assert "model generator wizard" in control_entries[2][1].GetToolTipText()

		stretch_positions = [
			position for kind, position, _tool in _toolbar_items(toolbar) if kind == "stretch"
		]
		assert len(stretch_positions) == 1
		assert stretch_positions[0] < control_entries[-1][0]

		_send_tool_event(frame, toggle_list[6])
		assert calls == {"help": 1, "down": 0, "up": 0}
		_send_tool_event(frame, toggle_list[5])
		_send_tool_event(frame, toggle_list[4])
		assert calls == {"help": 1, "down": 1, "up": 1}
	finally:
		frame.Destroy()


def test_detached_toolbar_separators_and_hover_help():
	"""Detached diagram toolbars expose the same groups and hover help."""

	diagram = Container.Diagram()
	frame = DetachedFrame(None, -1, "Toolbar detached test", diagram)
	try:
		toolbar = frame.GetToolBar()
		toggle_list = frame.toggle_list

		assert _tool_groups(toolbar) == [
			[Menu.ID_SAVE, Menu.ID_SAVEAS],
			[wx.ID_UNDO, wx.ID_REDO, Menu.ID_AUTOLAYOUT_DIAGRAM],
			[Menu.ID_ZOOMIN_DIAGRAM, Menu.ID_ZOOMOUT_DIAGRAM, Menu.ID_UNZOOM_DIAGRAM],
			[Menu.ID_PRIORITY_DIAGRAM, Menu.ID_CHECK_DIAGRAM, Menu.ID_SIM_DIAGRAM],
			[toggle_list[0], toggle_list[1], toggle_list[2]],
			[toggle_list[5], toggle_list[4]],
			[toggle_list[6]],
		]

		tools = _assert_hover_help(toolbar)
		help_by_id = {tool_id: (short, long) for tool_id, short, long in tools}
		assert "Autolayout" in help_by_id[Menu.ID_AUTOLAYOUT_DIAGRAM][0]
		assert "reset zoom" in help_by_id[Menu.ID_UNZOOM_DIAGRAM][0].lower()
		assert "straight connections" in help_by_id[toggle_list[0]][1]

		controls = [
			tool.GetControl()
			for kind, _position, tool in _toolbar_items(toolbar)
			if kind == "control"
		]
		assert len(controls) == 2
		assert "Abstraction level" in controls[0].GetToolTipText()
		assert "Select the abstraction level" in controls[1].GetToolTipText()
	finally:
		frame.Destroy()


if __name__ == "__main__":
	test_main_toolbar_separators_and_hover_help()
	test_detached_toolbar_separators_and_hover_help()

	print("\nAll toolbar tests passed!")
