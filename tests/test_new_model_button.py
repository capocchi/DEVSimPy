"""Tests for the green `+ New Model` toolbar button."""

import os
import sys
import types

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
	sys.path.insert(0, PROJECT_ROOT)

from ApplicationController import TestApp

import wx

from devsimpy import devsimpy as devsimpy_module

import Components
import Container
import Theme

app = TestApp(0)


class FakeNotebook:
	"""Minimal diagram notebook exposing the current page."""

	def __init__(self, selection, page):
		self.selection = selection
		self.page = page

	def GetSelection(self):
		return self.selection

	def GetPage(self, selection):
		return self.page


class FakeCanvas(Container.ShapeCanvas):
	"""ShapeCanvas stand-in recording New Model requests."""

	def __init__(self):
		self.events = []

	def OnNewModel(self, event):
		self.events.append(event)


class FakeWizard:
	"""Minimal wizard result used to inspect CreateBlock coordinates."""

	label = "FakeModel"
	id = 0
	inputs = 0
	outputs = 0
	python_path = "fake.py"
	model_path = "fake.dsp"
	specific_behavior = None
	overwrite_flag = False


def _record_create_block_kwargs(canvas, event):
	"""Run OnNewModel with a stubbed wizard and return CreateBlock kwargs."""

	recorded = []
	original_create_block = Components.BlockFactory.CreateBlock
	original_on_start_wizard = canvas.OnStartWizard
	Components.BlockFactory.CreateBlock = staticmethod(
		lambda **kwargs: recorded.append(kwargs) or None
	)
	canvas.OnStartWizard = lambda wizard_event: FakeWizard()
	try:
		Container.ShapeCanvas.OnNewModel(canvas, event)
	finally:
		Components.BlockFactory.CreateBlock = original_create_block
		canvas.OnStartWizard = original_on_start_wizard
	return recorded[0]


def test_new_model_button_is_green_and_clickable():
	"""The button carries the green label and forwards clicks to its handler."""

	frame = wx.Frame(None, title="New model button test")
	toolbar = frame.CreateToolBar()
	try:
		clicks = []
		button = devsimpy_module.CreateNewModelButton(
			toolbar, lambda event: clicks.append(event.GetEventObject())
		)
		toolbar.AddControl(button)
		toolbar.Realize()

		assert button.GetLabel() == "+ New Model"
		assert button.GetBackgroundColour() == devsimpy_module.NEW_MODEL_GREEN
		assert button.GetForegroundColour() == wx.WHITE
		assert button._devsimpy_theme_ignore is True
		assert button.GetParent() is toolbar

		event = wx.CommandEvent(wx.wxEVT_COMMAND_BUTTON_CLICKED, button.GetId())
		event.SetEventObject(button)
		button.GetEventHandler().ProcessEvent(event)
		assert clicks == [button]
	finally:
		frame.Destroy()


def test_theme_preserves_green_button():
	"""Dark/light theme application leaves the green button untouched."""

	frame = wx.Frame(None, title="New model button theme test")
	toolbar = frame.CreateToolBar()
	previous = Theme.IsDarkMode()
	try:
		button = devsimpy_module.CreateNewModelButton(toolbar, lambda event: None)
		toolbar.AddControl(button)
		toolbar.Realize()

		Theme.SetDarkMode(True)
		assert button.GetBackgroundColour() == devsimpy_module.NEW_MODEL_GREEN
		assert button.GetForegroundColour() == wx.WHITE

		Theme.SetDarkMode(False)
		assert button.GetBackgroundColour() == devsimpy_module.NEW_MODEL_GREEN
		assert button.GetForegroundColour() == wx.WHITE
	finally:
		Theme.SetDarkMode(previous)
		frame.Destroy()


def test_main_application_dispatches_new_model_to_current_diagram():
	"""The main window forwards New Model to the current diagram canvas."""

	canvas = FakeCanvas()
	notebook = FakeNotebook(0, canvas)
	host = types.SimpleNamespace(GetDiagramNotebook=lambda: notebook)
	event = object()

	devsimpy_module.MainApplication.OnNewModel(host, event)
	assert canvas.events == [event]

	empty_notebook = FakeNotebook(wx.NOT_FOUND, None)
	empty_host = types.SimpleNamespace(GetDiagramNotebook=lambda: empty_notebook)
	devsimpy_module.MainApplication.OnNewModel(empty_host, event)
	assert canvas.events == [event]


def test_new_model_button_event_uses_diagram_as_wizard_parent():
	"""Non-menu events without GetWindow fall back to the diagram canvas."""

	class ButtonEvent:
		def GetEventObject(self):
			return object()

	canvas = FakeCanvas()
	original_start_wizard = Container.ShapeCanvas.__dict__["StartWizard"]
	parents = []
	Container.ShapeCanvas.StartWizard = staticmethod(
		lambda parent: parents.append(parent) or object()
	)
	try:
		result = Container.ShapeCanvas.OnStartWizard(canvas, ButtonEvent())
	finally:
		Container.ShapeCanvas.StartWizard = original_start_wizard

	assert parents == [canvas]
	assert result is not None


def test_new_model_button_creates_model_at_visible_canvas_center():
	"""A toolbar button click ignores the toolbar mouse position and uses the canvas center."""

	class CenteredCanvas(FakeCanvas):
		def GetClientSize(self):
			return wx.Size(400, 300)

	class ButtonEvent:
		def GetEventObject(self):
			return object()

	kwargs = _record_create_block_kwargs(CenteredCanvas(), ButtonEvent())
	assert (kwargs["x"], kwargs["y"]) == (200, 150)


def test_new_model_popup_menu_keeps_mouse_position():
	"""The canvas popup menu still creates the model at the mouse position."""

	import unittest.mock

	class ScreenCanvas(FakeCanvas):
		def ScreenToClient(self, point):
			return wx.Point(point.x - 50, point.y - 100)

	class FakeMenu:
		def GetWindow(self):
			return "diagram"

	class MenuEvent:
		def GetEventObject(self):
			return FakeMenu()

	with unittest.mock.patch.object(wx, "GetMousePosition", return_value=wx.Point(150, 220)):
		kwargs = _record_create_block_kwargs(ScreenCanvas(), MenuEvent())
	assert (kwargs["x"], kwargs["y"]) == (100, 120)


if __name__ == "__main__":
	test_new_model_button_is_green_and_clickable()
	test_theme_preserves_green_button()
	test_main_application_dispatches_new_model_to_current_diagram()
	test_new_model_button_event_uses_diagram_as_wizard_parent()
	test_new_model_button_creates_model_at_visible_canvas_center()
	test_new_model_popup_menu_keeps_mouse_position()

	print("\nAll new model button tests passed!")
