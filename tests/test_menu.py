"""Tests for the main menu layout of DEVSimPy."""

from ApplicationController import TestApp

import Menu

app = TestApp(0)


class FakeNotebook:
	"""Notebook stand-in for the diagram menu bindings."""

	def __getattr__(self, name):
		return lambda *args, **kwargs: None


class FakeFrame:
	"""Main-window stand-in recording the menu bindings."""

	def __init__(self):
		self.openFileList = []
		self.bindings = []

	def Bind(self, *args, **kwargs):
		self.bindings.append((args, kwargs))

	def GetDiagramNotebook(self):
		return FakeNotebook()

	def __getattr__(self, name):
		"""Accept the handlers bound by the menus."""
		return lambda *args, **kwargs: None


class FakeMenuBar:
	"""Menu bar stand-in exposing the main window."""

	def __init__(self, frame):
		self.frame = frame

	def GetParent(self):
		return self.frame


def menu_labels(menu):
	"""Return the labels of ``menu`` in display order."""
	return [item.GetItemLabelText() for item in menu.GetMenuItems()]


def test_suspended_simulation_items_are_in_the_diagram_simulation_menu():
	"""Restore/Delete live in Diagram > Simulation, not in File."""
	frame = FakeFrame()
	bar = FakeMenuBar(frame)

	file_menu = Menu.FileMenu(bar).get()
	diagram_menu = Menu.DiagramMenu(bar).get()

	file_labels = menu_labels(file_menu)

	assert "Restore suspended simulation" not in file_labels
	assert "Delete suspended simulation" not in file_labels

	simulation_item = next(
		item
		for item in diagram_menu.GetMenuItems()
		if item.GetItemLabelText() == "Simulation"
	)

	assert simulation_item.GetSubMenu() is not None
	assert menu_labels(simulation_item.GetSubMenu()) == [
		"Restore suspended simulation",
		"Delete suspended simulation",
	]

	assert [
		item.GetId() for item in simulation_item.GetSubMenu().GetMenuItems()
	] == [Menu.ID_RESTORE_SUSPENDED, Menu.ID_DELETE_SUSPENDED]


if __name__ == "__main__":
	test_suspended_simulation_items_are_in_the_diagram_simulation_menu()

	print("\nAll main menu tests passed!")
