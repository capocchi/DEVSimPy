"""Tests for the modern startup splash screen."""

import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
	sys.path.insert(0, PROJECT_ROOT)

from ApplicationController import TestApp

import wx
from pubsub import pub

# Import the main DEVSimPy module before creating the test application: its
# module-level UpdateBuiltins() call may create and release a temporary wx.App.
from devsimpy import devsimpy as devsimpy_module

app = TestApp(0)


class FakeFrame:
	"""Records the post-splash diagram loading callback."""

	def __init__(self):
		self.loaded = 0

	def OnLoadDiagram(self):
		self.loaded += 1


class FakeApp:
	"""Minimal application stand-in used by the splash lifecycle test."""

	def __init__(self):
		self.splash = None
		self.frame = FakeFrame()
		self.stdioWin = None
		self.hook_called = 0

	def SetExceptionHook(self):
		self.hook_called += 1


def _unsubscribe(splash):
	try:
		pub.unsubscribe(splash.OnObjectAdded, "object.added")
	except TypeError:
		try:
			pub.unsubscribe(splash.OnObjectAdded, data="object.added")
		except Exception:  # noqa: S110
			pass
	except Exception:  # noqa: S110
		pass


def _create_splash(fake_app):
	splash = devsimpy_module.AdvancedSplashScreen(fake_app)
	fake_app.splash = splash
	splash.fc.Stop()
	splash._close_timer.Stop()
	return splash


def _dispose_splash(splash):
	splash._closing = True
	if splash.fc.IsRunning():
		splash.fc.Stop()
	if splash._close_timer.IsRunning():
		splash._close_timer.Stop()
	_unsubscribe(splash)
	if splash:
		splash.Hide()
		splash.Destroy()


def test_status_messages_update_graphic_and_progress():
	"""Startup messages redraw the bitmap and advance the progress bar."""
	fake_app = FakeApp()
	splash = _create_splash(fake_app)
	try:
		assert splash.GetSize() == (splash.WIDTH, splash.HEIGHT)
		assert splash.GetBitmap().IsOk()

		before = bytes(splash.GetBitmap().ConvertToImage().GetData())
		initial_progress = splash._progress

		pub.sendMessage("object.added", message="Loading the libraries tree...\n")

		assert splash._status == "Loading the libraries tree..."
		assert splash._progress > initial_progress
		after = bytes(splash.GetBitmap().ConvertToImage().GetData())
		assert after != before

		splash.SetStatus("Main window ready", progress=1.0)
		assert splash._progress == 1.0
		assert splash._status == "Main window ready"
	finally:
		_dispose_splash(splash)


def test_click_closes_splash_and_loads_diagram_once():
	"""Closing the splash installs the hook and schedules diagram loading."""
	fake_app = FakeApp()
	splash = _create_splash(fake_app)

	splash.OnClick(None)
	for _ in range(5):
		wx.GetApp().Yield(True)

	assert splash._closing is True
	assert fake_app.hook_called == 1
	assert fake_app.frame.loaded == 1
	assert fake_app.splash is None


if __name__ == "__main__":
	test_status_messages_update_graphic_and_progress()
	test_click_closes_splash_and_loads_diagram_once()

	print("\nAll splash screen tests passed!")
