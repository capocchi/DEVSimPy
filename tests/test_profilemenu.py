"""Tests for the Profile menu refresh after profiling simulations."""

import os
import uuid
from tempfile import gettempdir

import wx
from pubsub import pub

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
		self.perspectives = {}
		self.bindings = []

	def Bind(self, *args, **kwargs):
		self.bindings.append((args, kwargs))

	def Unbind(self, *args, **kwargs):
		binding_id = kwargs.get("id")
		self.bindings = [
			(bind_args, bind_kwargs)
			for bind_args, bind_kwargs in self.bindings
			if bind_kwargs.get("id") != binding_id
		]

	def GetDiagramNotebook(self):
		return FakeNotebook()

	def __getattr__(self, name):
		"""Accept the handlers bound by the menus."""
		return lambda *args, **kwargs: None


def menu_labels(menu):
	"""Return the labels of ``menu`` in display order."""
	return [item.GetItemLabelText() for item in menu.GetMenuItems()]


def test_profile_menu_refreshes_after_profile_saved():
	"""The Options->Profile list is rebuilt without restarting DEVSimPy."""
	frame = FakeFrame()
	bar = Menu.MainMenuBar(frame)

	profile_menu = bar.profile_menu
	assert profile_menu is not None
	assert "Delete all" in menu_labels(profile_menu)

	profile_name = f"test_profile_{uuid.uuid4().hex}.prof"
	profile_path = os.path.join(os.path.realpath(gettempdir()), profile_name)
	with open(profile_path, "w", encoding="utf-8") as stream:
		stream.write("profile")

	try:
		assert bar.RefreshProfileMenu() is True
		labels = menu_labels(profile_menu)
		assert profile_name in labels
		assert labels[-1] == "Delete all"

		### Refreshing again replaces entries in place instead of duplicating.
		assert bar.RefreshProfileMenu() is True
		assert menu_labels(profile_menu).count(profile_name) == 1

		### The Delete all handler is rebound once per refresh.
		delete_bindings = [
			bind_kwargs
			for _, bind_kwargs in frame.bindings
			if bind_kwargs.get("id") == Menu.ID_DELETE_PROFILES
		]
		assert len(delete_bindings) == 1
	finally:
		os.remove(profile_path)
		bar.RefreshProfileMenu()

	assert profile_name not in menu_labels(profile_menu)


def test_hotshotit_notifies_profile_saved():
	"""A profiled simulation publishes the profile.saved event."""
	from Decorators import hotshotit

	saved = []

	def on_profile_saved(path=None):
		saved.append(path)

	pub.subscribe(on_profile_saved, "profile.saved")

	class FakeBlock:
		label = "TestUnit"

	class FakeModel:
		def getBlockModel(self):
			return FakeBlock()

	class FakeSimThread:
		prof = True
		model = FakeModel()

	@hotshotit
	def run(thread):
		return 42

	try:
		assert run(FakeSimThread()) == 42
		for _ in range(10):
			wx.GetApp().Yield(True)
			if saved:
				break
		assert len(saved) == 1
		assert os.path.basename(saved[0]).startswith("run_TestUnit_")
		assert saved[0].endswith(".prof")
		assert os.path.exists(saved[0])
	finally:
		pub.unsubscribe(on_profile_saved, "profile.saved")
		for path in saved:
			if os.path.exists(path):
				os.remove(path)


if __name__ == "__main__":
	test_profile_menu_refreshes_after_profile_saved()
	test_hotshotit_notifies_profile_saved()

	print("\nAll profile menu tests passed!")
