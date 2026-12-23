"""Tests for the dark mode toggle in the status bar."""

import builtins
import os
import sys
import types

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
	sys.path.insert(0, PROJECT_ROOT)

from ApplicationController import TestApp

import wx

from devsimpy import devsimpy as devsimpy_module

import Theme

app = TestApp(0)


def _new_status_frame():
	frame = wx.Frame(None, title="Dark mode status button test", size=(700, 450))
	statusbar = frame.CreateStatusBar(1, wx.STB_SIZEGRIP)
	statusbar.SetFieldsCount(3)
	statusbar.SetStatusWidths([-2, -5, -1])
	button = devsimpy_module.CreateDarkModeStatusButton(statusbar, lambda event: None)
	frame.dark_mode_button = button
	frame.Show()
	frame.Layout()
	statusbar.Update()
	wx.GetApp().Yield(True)
	devsimpy_module.PositionDarkModeStatusButton(statusbar, button)
	return frame, statusbar, button


def _light_pixels(bitmap):
	image = bitmap.ConvertToImage()
	count = 0
	for y in range(image.GetHeight()):
		for x in range(image.GetWidth()):
			if image.GetAlpha(x, y) >= 32 and image.GetRed(x, y) >= 128:
				count += 1
	return count


def test_dark_mode_toggle_is_bottom_right_in_status_bar():
	frame, statusbar, button = _new_status_frame()
	try:
		rect = statusbar.GetFieldRect(2)
		position = button.GetPosition()
		size = button.GetSize()

		assert button.GetParent() is statusbar
		assert button.GetToolTipText()
		assert size == (20, 20)
		assert rect.x <= position.x < rect.x + rect.width
		assert rect.x < position.x + size.width <= rect.x + rect.width
		assert position.y >= rect.y
		assert position.y + size.height <= rect.y + rect.height
		assert position.x + size.width >= rect.x + rect.width - 5
	finally:
		frame.Destroy()


def test_status_button_toggles_dark_mode_and_stays_synced():
	previous_dark = bool(getattr(builtins, "DARK_MODE", False))
	previous_theme = Theme.IsDarkMode()
	Theme.SetDarkMode(False, native=False)
	host = types.SimpleNamespace(SaveUserSettings=lambda: None)
	frame, _statusbar, button = _new_status_frame()
	button.Unbind(wx.EVT_TOGGLEBUTTON)
	button.Bind(
		wx.EVT_TOGGLEBUTTON,
		lambda event: devsimpy_module.MainApplication.OnDarkMode(host, event),
	)
	try:
		button.SetValue(True)
		event = wx.CommandEvent(wx.wxEVT_TOGGLEBUTTON, button.GetId())
		event.SetEventObject(button)
		event.SetInt(1)
		button.GetEventHandler().ProcessEvent(event)
		assert Theme.IsDarkMode() is True
		assert builtins.DARK_MODE is True
		assert button.GetValue() is True

		button.SetValue(False)
		event = wx.CommandEvent(wx.wxEVT_TOGGLEBUTTON, button.GetId())
		event.SetEventObject(button)
		event.SetInt(0)
		button.GetEventHandler().ProcessEvent(event)
		assert Theme.IsDarkMode() is False
		assert builtins.DARK_MODE is False
		assert button.GetValue() is False
	finally:
		builtins.DARK_MODE = previous_dark
		Theme.SetDarkMode(previous_theme, native=False)
		frame.Destroy()


def test_status_button_icon_follows_theme():
	previous_theme = Theme.IsDarkMode()
	Theme.SetDarkMode(False, native=False)
	frame, _statusbar, button = _new_status_frame()
	try:
		assert _light_pixels(button.GetBitmap()) == 0

		Theme.SetDarkMode(True)
		assert _light_pixels(button.GetBitmap()) > 0
		assert button.GetValue() is True

		Theme.SetDarkMode(False)
		assert _light_pixels(button.GetBitmap()) == 0
		assert button.GetValue() is False
	finally:
		Theme.SetDarkMode(previous_theme, native=False)
		frame.Destroy()


if __name__ == "__main__":
	test_dark_mode_toggle_is_bottom_right_in_status_bar()
	test_status_button_toggles_dark_mode_and_stays_synced()
	test_status_button_icon_follows_theme()

	print("\nAll dark mode status bar tests passed!")
