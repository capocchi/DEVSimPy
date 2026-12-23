# -*- coding: utf-8 -*-  # noqa: UP009

"""Dark/light theme handling for the DEVSimPy application.

On wxPython 4.3+ for Windows, the native dark appearance is requested through
``wx.App.MSWEnableDarkMode`` and ``wx.DarkModeSettings`` so that title bars,
menus, buttons and scroll bars use the system dark theme.  A palette is applied
to the widgets (and to owner-drawn areas such as the diagram canvas and the
Scintilla editor) to keep the whole interface consistent.  On older wxPython
versions, or when the native appearance is unavailable, the palette alone is
used.
"""

import builtins
import os
import sys

import wx
import wx.adv
import wx.grid
import wx.stc

#: Colours used by the dark theme (RGB tuples).
DARK_PALETTE = {
	"window": (30, 30, 30),
	"panel": (37, 37, 38),
	"control": (45, 45, 48),
	"text": (224, 224, 224),
	"muted": (150, 150, 150),
	"canvas": (30, 30, 30),
	"border": (63, 63, 70),
}

#: Syntax colours used by the dark theme for Scintilla editors.
DARK_EDITOR_PALETTE = {
	"default_fg": (212, 212, 212),
	"default_bg": (30, 30, 30),
	"margin_fg": (133, 133, 133),
	"margin_bg": (37, 37, 38),
	"comment": (106, 153, 85),
	"number": (181, 206, 168),
	"string": (206, 145, 120),
	"keyword": (86, 156, 214),
	"classname": (78, 201, 176),
	"defname": (220, 220, 170),
	"operator": (212, 212, 212),
	"triple": (206, 145, 120),
	"brace_light_bg": (38, 79, 120),
	"brace_bad_bg": (255, 0, 0),
}

_dark = False
_native_dark = False
_watcher = None
_toolbar_states = {}
_button_states = {}
_imagelist_states = {}
_menu_states = {}


###
def IsDarkMode():
	"""Return True when the dark theme is currently enabled."""
	return _dark


###
def IsNativeDarkMode():
	"""Return True when the native dark appearance is currently active."""
	return _native_dark


###
def WindowColour():
	"""Background colour of top-level windows."""
	if _dark:
		return wx.Colour(*DARK_PALETTE["window"])
	return wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)


###
def PanelColour():
	"""Background colour of panels and notebooks."""
	if _dark:
		return wx.Colour(*DARK_PALETTE["panel"])
	return wx.SystemSettings.GetColour(wx.SYS_COLOUR_3DFACE)


###
def ControlColour():
	"""Background colour of text, list and tree controls."""
	if _dark:
		return wx.Colour(*DARK_PALETTE["control"])
	return wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)


###
def TextColour():
	"""Default text colour."""
	if _dark:
		return wx.Colour(*DARK_PALETTE["text"])
	return wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)


###
def MutedTextColour():
	"""Colour used for secondary information."""
	if _dark:
		return wx.Colour(*DARK_PALETTE["muted"])
	return wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)


###
def BorderColour():
	"""Colour used for separators and grid lines."""
	if _dark:
		return wx.Colour(*DARK_PALETTE["border"])
	return wx.SystemSettings.GetColour(wx.SYS_COLOUR_3DSHADOW)


###
def CanvasBackgroundColour():
	"""Background colour of the diagram canvas."""
	if _dark:
		return wx.Colour(*DARK_PALETTE["canvas"])
	return wx.Colour(255, 255, 255)


###
def CanvasTextColour():
	"""Default text colour used when drawing on the diagram canvas."""
	if _dark:
		return wx.Colour(*DARK_PALETTE["text"])
	return wx.Colour(0, 0, 0)


###
def _selection_colours():
	"""Return the system highlight background and text colours."""
	return (
		wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT),
		wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHTTEXT),
	)


###
def _native_appearance_disabled():
	"""Return True when the native appearance has been explicitly disabled."""
	return os.environ.get("DEVSIMPY_NATIVE_APPEARANCE", "").strip().lower() in (
		"0",
		"false",
		"no",
		"off",
	)


###
def _set_native_appearance(enabled):
	"""Ask wxWidgets for a native dark/light appearance when supported.

	Returns True when a native appearance change was applied.  Set the
	``DEVSIMPY_NATIVE_APPEARANCE=0`` environment variable to force the palette
	fallback (useful on toolkits where the native appearance is unreliable).
	"""

	if _native_appearance_disabled():
		return False

	app = wx.GetApp()
	if app is None:
		return False

	try:
		if wx.Platform == "__WXMSW__" and hasattr(app, "MSWEnableDarkMode"):
			flags = None
			if hasattr(wx, "PyApp"):
				flags = getattr(
					wx.PyApp,
					"DarkMode_Always" if enabled else "DarkMode_Never",
					None,
				)
			if flags is None:
				flags = getattr(
					wx.App,
					"DarkMode_Always" if enabled else "DarkMode_Never",
					None,
				)
			if flags is not None and hasattr(wx, "DarkModeSettings"):
				settings = wx.DarkModeSettings()
				return bool(app.MSWEnableDarkMode(flags, settings))
		elif wx.Platform != "__WXMSW__" and hasattr(app, "SetAppearance"):
			appearance = (
				wx.App.Appearance.Dark if enabled else wx.App.Appearance.Light
			)
			app.SetAppearance(appearance)
			return True
	except Exception:  # noqa: S110
		pass

	return False


###
def _set_gtk_dark_preference(enabled):
	"""Prefer the dark GTK theme on Linux, when PyGObject is available."""

	if not sys.platform.startswith("linux"):
		return

	try:
		import gi

		gi.require_version("Gtk", "3.0")
		from gi.repository import Gtk

		settings = Gtk.Settings.get_default()
		if settings is not None:
			settings.set_property("gtk-application-prefer-dark-theme", bool(enabled))
	except Exception:  # noqa: S110
		pass


###
def SetDarkMode(enabled, apply=True, persist=False, native=True):
	"""Enable or disable the dark theme.

	Args:
		enabled (bool): True to enable the dark theme, False for the light one.
		apply (bool): apply the theme to all the existing windows.
		persist (bool): also update ``builtins.DARK_MODE`` and save the user
			settings.  DEVSimPy normally saves its settings when it closes, so
			the default is False.
		native (bool): request the native appearance from the toolkit.  This is
			safe before windows are created as well as at runtime on Windows
			(wxPython 4.3+), but can be disabled for tests or on toolkits where
			the native appearance is unreliable.
	"""

	global _dark, _native_dark
	_dark = bool(enabled)

	if persist:
		builtins.DARK_MODE = _dark
		try:
			mainW = wx.GetApp().GetTopWindow()
			if mainW is not None and hasattr(mainW, "SaveUserSettings"):
				mainW.SaveUserSettings()
		except Exception:  # noqa: S110
			pass

	if native:
		applied = _set_native_appearance(_dark)
		if _dark:
			_native_dark = applied
		else:
			_native_dark = False
		_set_gtk_dark_preference(_dark)

	if apply:
		ApplyToAllWindows()

	RefreshMenuChecks()


###
def ToggleDarkMode():
	"""Toggle the dark theme and return the new state."""
	SetDarkMode(not _dark)
	return _dark


###
def StartWatcher(owner=None):
	"""Watch for new top-level windows and theme them automatically."""

	global _watcher
	if _watcher is not None:
		return

	try:
		# A timer without a window owner keeps running during modal dialogs.
		_watcher = wx.Timer()
		_watcher.Bind(wx.EVT_TIMER, _on_watch_timer)
		_watcher.Start(500)
	except Exception:
		_watcher = None


###
def _on_watch_timer(event):
	"""Theme top-level windows (dialogs, detached frames) created after startup."""

	if _dark:
		ApplyToAllWindows(only_new=True)


###
def ApplyToAllWindows(only_new=False):
	"""Apply the current theme to every top-level window."""

	if wx.GetApp() is None:
		return

	for window in wx.GetTopLevelWindows():
		try:
			if window is None or window.IsBeingDeleted():
				continue
			if isinstance(window, wx.adv.SplashScreen):
				continue
			if only_new and getattr(window, "_devsimpy_theme_dark", None) == _dark:
				continue
		except Exception:  # noqa: S112
			# A window may have been destroyed while we were iterating.
			continue

		try:
			ApplyToWindow(window)
		except Exception:  # noqa: S110
			pass


###
def ApplyToWindow(window, recursive=True):
	"""Apply the current theme to a window and, optionally, its children."""

	if window is None:
		return
	if getattr(window, "_devsimpy_theme_ignore", False):
		return

	try:
		window._devsimpy_theme_dark = _dark
	except Exception:  # noqa: S110
		pass

	try:
		_apply_widget(window)
	except Exception:  # noqa: S110
		pass

	if recursive:
		try:
			children = window.GetChildren()
		except Exception:
			children = []
		for child in children:
			ApplyToWindow(child, recursive=True)


###
def _apply_widget(window):
	"""Apply the palette to a single widget."""

	if isinstance(window, wx.stc.StyledTextCtrl):
		_apply_styled_text(window)
		return

	if isinstance(window, wx.grid.Grid):
		_apply_grid(window)
		return

	if _is_property_grid(window):
		_apply_property_grid(window)
		return

	if hasattr(window, "SetTabAreaColour") and hasattr(window, "SetGradientColourFrom"):
		_apply_flat_notebook(window)
		_apply_image_list(window)
		return

	if isinstance(window, wx.MenuBar):
		# Menu bar colours are controlled by the native toolkit.
		return

	if isinstance(window, wx.ToolBar):
		_apply_toolbar(window)
		return

	if isinstance(window, wx.StatusBar):
		window.SetBackgroundColour(PanelColour())
		window.SetForegroundColour(TextColour())
		return

	if isinstance(window, wx.ScrolledWindow):
		# Diagram canvases and other owner-drawn scrolled areas.
		window.SetBackgroundColour(CanvasBackgroundColour())
		window.SetForegroundColour(CanvasTextColour())
		return

	if isinstance(window, (wx.TextCtrl, wx.ComboBox, wx.SpinCtrl, wx.SpinCtrlDouble)):
		window.SetBackgroundColour(ControlColour())
		window.SetForegroundColour(TextColour())
		return

	if isinstance(window, (wx.ListCtrl, wx.TreeCtrl, wx.ListBox, wx.Choice, wx.CheckListBox)):
		window.SetBackgroundColour(ControlColour())
		window.SetForegroundColour(TextColour())
		if isinstance(window, (wx.ListCtrl, wx.TreeCtrl)):
			_apply_image_list(window)
		return

	if isinstance(window, (wx.Button, wx.ToggleButton)):
		# Native buttons ignore custom colours and would end up dark-on-dark.
		_apply_button_bitmap(window)
		return

	if isinstance(window, (wx.CheckBox, wx.RadioButton, wx.StaticText, wx.StaticBox)):
		window.SetBackgroundColour(PanelColour())
		window.SetForegroundColour(TextColour())
		return

	if isinstance(window, (wx.Frame, wx.Dialog)):
		window.SetBackgroundColour(WindowColour())
		window.SetForegroundColour(TextColour())
		_apply_dock_art(window)
		_apply_menu_bitmaps(window)
		return

	if isinstance(window, (wx.Panel, wx.Notebook, wx.Toolbook, wx.SplitterWindow)):
		window.SetBackgroundColour(PanelColour())
		window.SetForegroundColour(TextColour())
		return

	if hasattr(window, "SetForegroundColour"):
		window.SetForegroundColour(TextColour())
	if hasattr(window, "SetBackgroundColour"):
		window.SetBackgroundColour(PanelColour())


###
def _flatnotebook_module():
	"""Return the FlatNotebook module in use, or None."""

	try:
		import wx.lib.agw.flatnotebook as fnb
	except Exception:
		try:
			import wx.lib.flatnotebook as fnb  # type: ignore
		except Exception:
			return None
	return fnb


###
def _apply_flat_notebook_style(notebook):
	"""Use the gradient renderer in dark mode to avoid light system colours."""

	fnb = _flatnotebook_module()
	if fnb is None or not hasattr(notebook, "SetAGWWindowStyleFlag"):
		return
	if not hasattr(notebook, "GetAGWWindowStyleFlag"):
		return
	try:
		current = notebook.GetAGWWindowStyleFlag()
	except Exception:
		return
	original = getattr(notebook, "_devsimpy_original_agw_style", None)
	if original is None:
		original = current
		notebook._devsimpy_original_agw_style = original
	fancy = getattr(fnb, "FNB_FANCY_TABS", 0)
	if not fancy:
		return
	target = (original | fancy) if _dark else original
	if current == target:
		return
	try:
		notebook.SetAGWWindowStyleFlag(target)
		notebook.Refresh()
	except Exception:  # noqa: S110
		pass


###
def _apply_flat_notebook(notebook):
	"""Theme an AGW FlatNotebook (ControlNotebook, DiagramNotebook)."""

	active = ControlColour()
	border = BorderColour()
	setters = (
		("SetTabAreaColour", PanelColour()),
		("SetActiveTabColour", active),
		("SetActiveTabTextColour", TextColour()),
		("SetNonActiveTabTextColour", MutedTextColour()),
		("SetGradientColourFrom", active),
		("SetGradientColourTo", active),
		("SetGradientColourBorder", border),
	)
	for name, colour in setters:
		method = getattr(notebook, name, None)
		if method is None:
			continue
		try:
			method(colour)
		except Exception:  # noqa: S110
			pass

	_apply_flat_notebook_style(notebook)
	notebook.SetBackgroundColour(WindowColour())
	notebook.SetForegroundColour(TextColour())
	notebook.Refresh()


###
def _apply_dock_art(frame):
	"""Theme the AUI dock art of a frame, if any."""

	mgr = getattr(frame, "_mgr", None)
	if mgr is None or not hasattr(mgr, "GetArtProvider"):
		return

	art = mgr.GetArtProvider()
	if art is None:
		return

	try:
		import wx.aui as aui
	except Exception:
		try:
			import wx.lib.agw.aui as aui  # type: ignore
		except Exception:
			return

	colours = (
		("AUI_DOCKART_BACKGROUND_COLOUR", WindowColour()),
		("AUI_DOCKART_SASH_COLOUR", PanelColour()),
		("AUI_DOCKART_BORDER_COLOUR", BorderColour()),
		("AUI_DOCKART_INACTIVE_CAPTION_COLOUR", PanelColour()),
		("AUI_DOCKART_INACTIVE_CAPTION_GRADIENT_COLOUR", PanelColour()),
		("AUI_DOCKART_INACTIVE_CAPTION_TEXT_COLOUR", MutedTextColour()),
		("AUI_DOCKART_ACTIVE_CAPTION_COLOUR", ControlColour()),
		("AUI_DOCKART_ACTIVE_CAPTION_GRADIENT_COLOUR", ControlColour()),
		("AUI_DOCKART_ACTIVE_CAPTION_TEXT_COLOUR", TextColour()),
		("AUI_DOCKART_GRIPPER_COLOUR", PanelColour()),
	)
	for name, colour in colours:
		constant = getattr(aui, name, None)
		if constant is None:
			continue
		try:
			art.SetColour(constant, colour)
		except Exception:  # noqa: S110
			pass

	try:
		mgr.Update()
	except Exception:  # noqa: S110
		pass


###
def _apply_grid(grid):
	"""Theme a wx.grid.Grid."""

	highlight_bg, highlight_fg = _selection_colours()
	grid.SetDefaultCellBackgroundColour(ControlColour())
	grid.SetDefaultCellTextColour(TextColour())
	grid.SetLabelBackgroundColour(PanelColour())
	grid.SetLabelTextColour(TextColour())
	grid.SetGridLineColour(BorderColour())
	grid.SetSelectionBackground(highlight_bg)
	grid.SetSelectionForeground(highlight_fg)
	grid.SetBackgroundColour(WindowColour())
	grid.SetForegroundColour(TextColour())
	grid.ForceRefresh()


###
def _is_property_grid(window):
	"""Return True when the window is a wx.propgrid.PropertyGrid."""

	try:
		import wx.propgrid as propgrid
	except Exception:
		return False

	return isinstance(window, propgrid.PropertyGrid)


###
def _apply_property_grid(grid):
	"""Theme a wx.propgrid.PropertyGrid."""

	highlight_bg, highlight_fg = _selection_colours()
	setters = (
		("SetBackgroundColour", WindowColour()),
		("SetForegroundColour", TextColour()),
		("SetCaptionBackgroundColour", PanelColour()),
		("SetCaptionForegroundColour", TextColour()),
		("SetCellBackgroundColour", ControlColour()),
		("SetCellTextColour", TextColour()),
		("SetPropertyBackgroundColour", ControlColour()),
		("SetPropertyTextColour", TextColour()),
		("SetEmptySpaceColour", WindowColour()),
		("SetMarginColour", WindowColour()),
		("SetLineColour", BorderColour()),
		("SetSelectionBackgroundColour", highlight_bg),
		("SetSelectionTextColour", highlight_fg),
	)
	for name, colour in setters:
		method = getattr(grid, name, None)
		if method is None:
			continue
		try:
			method(colour)
		except Exception:  # noqa: S110
			pass

	grid.Refresh()


###
def _styled_text_foregrounds():
	"""Return the Scintilla style -> palette key mapping available in wx."""

	style_names = (
		("STC_STYLE_DEFAULT", "default_fg"),
		("STC_STYLE_LINENUMBER", "margin_fg"),
		("STC_STYLE_INDENTGUIDE", "margin_fg"),
		("STC_P_DEFAULT", "default_fg"),
		("STC_P_COMMENTLINE", "comment"),
		("STC_P_COMMENTBLOCK", "comment"),
		("STC_P_NUMBER", "number"),
		("STC_P_STRING", "string"),
		("STC_P_CHARACTER", "string"),
		("STC_P_WORD", "keyword"),
		("STC_P_TRIPLE", "triple"),
		("STC_P_TRIPLEDOUBLE", "triple"),
		("STC_P_CLASSNAME", "classname"),
		("STC_P_DEFNAME", "defname"),
		("STC_P_OPERATOR", "operator"),
		("STC_P_IDENTIFIER", "default_fg"),
		("STC_P_STRINGEOL", "string"),
	)
	foregrounds = {}
	for name, key in style_names:
		constant = getattr(wx.stc, name, None)
		if constant is not None:
			foregrounds[constant] = key
	return foregrounds


###
def _apply_styled_text(editor):
	"""Theme a Scintilla editor (code editor, shell)."""

	if not _dark:
		_restore_styled_text(editor)
		return

	if getattr(editor, "_devsimpy_theme_styles", None) is None:
		styles = {}
		for style in range(wx.stc.STC_STYLE_MAX + 1):
			styles[style] = (
				editor.StyleGetForeground(style),
				editor.StyleGetBackground(style),
			)
		editor._devsimpy_theme_styles = styles
		editor._devsimpy_theme_caret = editor.GetCaretForeground()

	palette = DARK_EDITOR_PALETTE
	default_bg = wx.Colour(*palette["default_bg"])

	try:
		for style in range(wx.stc.STC_STYLE_MAX + 1):
			editor.StyleSetBackground(style, default_bg)
	except Exception:  # noqa: S110
		pass

	for style, key in _styled_text_foregrounds().items():
		try:
			editor.StyleSetForeground(style, wx.Colour(*palette[key]))
		except Exception:  # noqa: S110
			pass

	try:
		editor.StyleSetBackground(wx.stc.STC_STYLE_LINENUMBER, wx.Colour(*palette["margin_bg"]))
		editor.StyleSetForeground(
			wx.stc.STC_STYLE_BRACELIGHT, wx.Colour(*palette["default_fg"])
		)
		editor.StyleSetBackground(
			wx.stc.STC_STYLE_BRACELIGHT, wx.Colour(*palette["brace_light_bg"])
		)
		editor.StyleSetBackground(wx.stc.STC_STYLE_BRACEBAD, wx.Colour(*palette["brace_bad_bg"]))
		editor.SetCaretForeground(wx.Colour(*palette["default_fg"]))
		editor.SetFoldMarginColour(True, wx.Colour(*palette["margin_bg"]))
		editor.SetFoldMarginHiColour(True, wx.Colour(*palette["margin_bg"]))
	except Exception:  # noqa: S110
		pass

	editor.Refresh()


###
def _restore_styled_text(editor):
	"""Restore the styles saved before the dark theme was applied."""

	styles = getattr(editor, "_devsimpy_theme_styles", None)
	if styles is None:
		return

	for style, (foreground, background) in styles.items():
		try:
			if foreground.IsOk():
				editor.StyleSetForeground(style, foreground)
			if background.IsOk():
				editor.StyleSetBackground(style, background)
		except Exception:  # noqa: S110
			pass

	caret = getattr(editor, "_devsimpy_theme_caret", None)
	if caret is not None and caret.IsOk():
		try:
			editor.SetCaretForeground(caret)
		except Exception:  # noqa: S110
			pass

	editor.Refresh()


###
def RefreshMenuChecks():
	"""Keep the checkable 'Dark mode' menu item and status button in sync with the theme."""

	try:
		import Menu
	except Exception:
		return

	for window in wx.GetTopLevelWindows():
		try:
			menu_bar = window.GetMenuBar() if isinstance(window, wx.Frame) else None
		except Exception:
			menu_bar = None
		if menu_bar is not None:
			try:
				item = menu_bar.FindItemById(Menu.ID_DARK_MODE)
			except Exception:
				item = None
			if item is not None and hasattr(item, "Check"):
				try:
					item.Check(_dark)
				except Exception:  # noqa: S110
					pass
		try:
			dark_button = getattr(window, "dark_mode_button", None)
		except Exception:
			dark_button = None
		if dark_button is not None and hasattr(dark_button, "SetValue"):
			try:
				dark_button.SetValue(bool(_dark))
			except Exception:  # noqa: S110
				pass


###
def _recolor_bitmap(bitmap, dark=True):
	"""Return a copy of ``bitmap`` readable on the current background."""

	try:
		if not dark or bitmap is None or not bitmap.IsOk():
			return bitmap
		image = bitmap.ConvertToImage()
		if not image.IsOk():
			return bitmap
		if not image.HasAlpha():
			image.InitAlpha()
		width, height = image.GetWidth(), image.GetHeight()
		for y in range(height):
			for x in range(width):
				red = image.GetRed(x, y)
				green = image.GetGreen(x, y)
				blue = image.GetBlue(x, y)
				if max(red, green, blue) - min(red, green, blue) > 40:
					continue
				luminance = (red * 299 + green * 587 + blue * 114) // 1000
				if luminance >= 128:
					continue
				value = max(255 - luminance, 170)
				image.SetRGB(x, y, value, value, value)
		return wx.Bitmap(image)
	except Exception:
		return bitmap


###
def _widget_key(window):
	"""Return a stable key for a wx window across Python wrapper instances."""

	try:
		handle = window.GetHandle()
	except Exception:
		handle = None
	try:
		if handle:
			return (type(window).__name__, window.GetId(), int(handle))
	except Exception:  # noqa: S110
		pass
	try:
		return (type(window).__name__, window.GetId())
	except Exception:
		return None


###
def _apply_toolbar(toolbar):
	"""Theme a wx.ToolBar and recolor its tool bitmaps."""

	toolbar.SetBackgroundColour(PanelColour())
	key = _widget_key(toolbar)
	if key is None:
		return
	state = _toolbar_states.get(key)
	if state is not None and state["dark"] == _dark:
		return
	if state is None:
		state = {"dark": None, "originals": {}}
		_toolbar_states[key] = state

	originals = state["originals"]
	if not _dark and not originals:
		state["dark"] = _dark
		return

	try:
		count = toolbar.GetToolsCount()
	except Exception:
		count = 0
	for pos in range(count):
		try:
			tool = toolbar.GetToolByPos(pos)
		except Exception:  # noqa: S112
			continue
		if tool is None or tool.IsSeparator():
			continue
		try:
			if tool.GetControl() is not None:
				continue
		except Exception:  # noqa: S110
			pass
		try:
			tool_key = (pos, tool.GetId())
		except Exception:  # noqa: S112
			continue
		bitmaps = originals.get(tool_key)
		if bitmaps is None:
			normal = None
			disabled = None
			try:
				normal = tool.GetNormalBitmap()
			except Exception:  # noqa: S110
				pass
			try:
				disabled = tool.GetDisabledBitmap()
			except Exception:  # noqa: S110
				pass
			if (normal is None or not normal.IsOk()) and (
				disabled is None or not disabled.IsOk()
			):
				continue
			bitmaps = (normal, disabled)
			originals[tool_key] = bitmaps
		normal, disabled = bitmaps
		try:
			if normal is not None and normal.IsOk():
				tool.SetNormalBitmap(_recolor_bitmap(normal, _dark))
			if disabled is not None and disabled.IsOk():
				tool.SetDisabledBitmap(_recolor_bitmap(disabled, _dark))
		except Exception:  # noqa: S110
			pass

	state["dark"] = _dark
	try:
		toolbar.Realize()
	except Exception:  # noqa: S110
		pass
	toolbar.Refresh()


###
def _apply_button_bitmap(button):
	"""Recolor the bitmap of a button, when it has one."""

	getter = getattr(button, "GetBitmap", None)
	setter = getattr(button, "SetBitmap", None)
	if getter is None or setter is None:
		return
	key = _widget_key(button)
	if key is None:
		return
	state = _button_states.get(key)
	if state is not None and state["dark"] == _dark:
		return
	state = _button_states.setdefault(key, {"dark": None, "original": None})

	try:
		original = state["original"]
		if original is None:
			original = getter()
			if original is None or not original.IsOk():
				state["dark"] = _dark
				return
			state["original"] = original
		setter(_recolor_bitmap(original, _dark))
		state["dark"] = _dark
	except Exception:  # noqa: S110
		pass


###
def _image_list_slots(owner):
	"""Return ``(name, image_list, setter)`` for a control image list."""

	slots = []
	try:
		if isinstance(owner, wx.ListCtrl):
			for which, name in (
				(wx.IMAGE_LIST_SMALL, "small"),
				(wx.IMAGE_LIST_NORMAL, "normal"),
			):
				try:
					image_list = owner.GetImageList(which)
				except Exception:
					image_list = None
				if image_list is not None:
					slots.append(
						(
							name,
							image_list,
							lambda il, which=which: owner.SetImageList(il, which),
						)
					)
		elif isinstance(owner, wx.TreeCtrl):
			image_list = owner.GetImageList()
			if image_list is not None:
				slots.append(("default", image_list, owner.SetImageList))
		else:
			image_list = owner.GetImageList()
			if image_list is not None:
				setter = getattr(owner, "SetImageList", None) or getattr(
					owner, "AssignImageList", None
				)
				if setter is not None:
					slots.append(("default", image_list, setter))
	except Exception:  # noqa: S110
		pass
	return slots


###
def _apply_image_list(owner):
	"""Recolor the images used by a tree, list or notebook control."""

	key = _widget_key(owner)
	if key is None:
		return
	state = _imagelist_states.get(key)
	if state is not None and state["dark"] == _dark:
		return
	if state is None:
		state = {"dark": None, "originals": None, "setters": {}, "themed": {}}
		_imagelist_states[key] = state

	originals = state["originals"]
	if originals is None:
		if not _dark:
			state["dark"] = _dark
			return
		slots = _image_list_slots(owner)
		originals = {}
		setters = {}
		for name, image_list, setter in slots:
			size = image_list.GetSize()
			bitmaps = []
			for index in range(image_list.GetImageCount()):
				try:
					bitmaps.append(image_list.GetBitmap(index))
				except Exception:
					bitmaps.append(None)
			originals[name] = ((size.GetWidth(), size.GetHeight()), bitmaps)
			setters[name] = setter
		if not originals:
			state["dark"] = _dark
			return
		state["originals"] = originals
		state["setters"] = setters

	setters = state["setters"]
	themed = state["themed"]
	for name, ((width, height), bitmaps) in originals.items():
		setter = setters.get(name)
		if setter is None:
			continue
		image_list = wx.ImageList(max(width, 1), max(height, 1))
		for bitmap in bitmaps:
			if bitmap is not None and bitmap.IsOk():
				image_list.Add(_recolor_bitmap(bitmap, _dark))
			else:
				image_list.Add(wx.Bitmap(max(width, 1), max(height, 1)))
		themed[name] = image_list
		try:
			setter(image_list)
		except Exception:  # noqa: S110
			pass
	state["dark"] = _dark
	try:
		owner.Refresh()
	except Exception:  # noqa: S110
		pass


###
def _apply_menu_bitmaps(frame):
	"""Recolor the bitmaps shown next to menu items of a frame."""

	try:
		menu_bar = frame.GetMenuBar()
	except Exception:
		return
	if menu_bar is None:
		return
	key = _widget_key(frame)
	if key is None:
		return
	state = _menu_states.get(key)
	if state is not None and state["dark"] == _dark:
		return
	if state is None:
		state = {"dark": None, "originals": {}}
		_menu_states[key] = state
	originals = state["originals"]
	if not _dark and not originals:
		state["dark"] = _dark
		return

	def walk(menu):
		try:
			items = menu.GetMenuItems()
		except Exception:
			return
		for item in items:
			try:
				submenu = item.GetSubMenu()
			except Exception:
				submenu = None
			if submenu is not None:
				walk(submenu)
			try:
				item_key = item.GetId()
			except Exception:  # noqa: S112
				continue
			entry = originals.get(item_key)
			if entry is None:
				try:
					bitmap = item.GetBitmap()
				except Exception:
					bitmap = None
				if bitmap is None or not bitmap.IsOk():
					continue
				entry = (item, bitmap)
				originals[item_key] = entry
			item, bitmap = entry
			try:
				item.SetBitmap(_recolor_bitmap(bitmap, _dark))
			except Exception:  # noqa: S110
				pass

	for index in range(menu_bar.GetMenuCount()):
		menu = menu_bar.GetMenu(index)
		if menu is not None:
			walk(menu)
	state["dark"] = _dark
