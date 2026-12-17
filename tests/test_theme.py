"""Tests for the DEVSimPy dark/light theme.

Usage:
    python test_theme.py --autoclose
"""

from ApplicationController import TestApp

import wx
import wx.grid as gridlib
import wx.stc as stc

import Theme  # type: ignore
from Utilities import load_and_resize_image

app = TestApp(0)

frame = wx.Frame(None, title="Theme test", size=(600, 400))
panel = wx.Panel(frame)
label = wx.StaticText(panel, label="Label")
text = wx.TextCtrl(panel, value="Diagram0")
grid = gridlib.Grid(panel)
grid.CreateGrid(2, 2)
editor = stc.StyledTextCtrl(panel)
editor.StyleSetForeground(stc.STC_STYLE_DEFAULT, wx.BLACK)
editor.StyleSetBackground(stc.STC_STYLE_DEFAULT, wx.WHITE)
editor.StyleClearAll()

toolbar = frame.CreateToolBar()
dark_tool = toolbar.AddTool(
	wx.NewIdRef(),
	"",
	load_and_resize_image("dark.png"),
	shortHelp="Dark mode",
	kind=wx.ITEM_CHECK,
)
toolbar.Realize()

sizer = wx.BoxSizer(wx.VERTICAL)
sizer.Add(label, 0, wx.ALL, 5)
sizer.Add(text, 0, wx.EXPAND | wx.ALL, 5)
sizer.Add(grid, 1, wx.EXPAND | wx.ALL, 5)
sizer.Add(editor, 1, wx.EXPAND | wx.ALL, 5)
panel.SetSizer(sizer)


def test_dark_mode_applies_palette():
	"""The dark palette is applied to panels, controls and editors."""
	Theme.SetDarkMode(True)

	assert Theme.IsDarkMode() is True
	assert panel.GetBackgroundColour() == Theme.PanelColour()
	assert text.GetBackgroundColour() == Theme.ControlColour()
	assert text.GetForegroundColour() == Theme.TextColour()
	assert label.GetForegroundColour() == Theme.TextColour()
	assert grid.GetDefaultCellBackgroundColour() == Theme.ControlColour()
	assert (
		editor.StyleGetBackground(stc.STC_STYLE_DEFAULT)
		== wx.Colour(*Theme.DARK_EDITOR_PALETTE["default_bg"])
	)


def test_light_mode_restores_editor_styles():
	"""Disabling the theme restores the original editor styles."""
	Theme.SetDarkMode(False)

	assert Theme.IsDarkMode() is False
	assert text.GetBackgroundColour() == Theme.ControlColour()
	assert editor.StyleGetBackground(stc.STC_STYLE_DEFAULT) == wx.WHITE
	assert editor.StyleGetForeground(stc.STC_STYLE_DEFAULT) == wx.BLACK


def _light_pixels(bitmap):
	image = bitmap.ConvertToImage()
	count = 0
	for y in range(image.GetHeight()):
		for x in range(image.GetWidth()):
			if image.GetAlpha(x, y) >= 32 and image.GetRed(x, y) >= 128:
				count += 1
	return count


def test_toolbar_tool_bitmap_follows_theme():
	"""The toolbar toggle icon is recoloured in dark mode and restored in light mode."""
	assert _light_pixels(dark_tool.GetNormalBitmap()) == 0

	Theme.SetDarkMode(True)
	assert _light_pixels(dark_tool.GetNormalBitmap()) > 0

	Theme.SetDarkMode(False)
	assert _light_pixels(dark_tool.GetNormalBitmap()) == 0


if __name__ == "__main__":
	test_dark_mode_applies_palette()
	test_light_mode_restores_editor_styles()
	test_toolbar_tool_bitmap_follows_theme()

	print("\nAll theme tests passed!")

	app.RunTest(frame)
