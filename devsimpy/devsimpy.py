#!/usr/bin/env python

# -*- coding: utf-8 -*-

"""
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# devsimpy.py --- DEVSimPy - The Python DEVS GUI modeling and simulation software
#                     --------------------------------
#                            Copyright (c) 2025
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 5.1.0                                      last modified:  03/11/25
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
#
# strong depends: wxPython, PyPubSub (3.3.0)
# light depends: NumPy for spectrum analysis, mathplotlib for graph display
# remarks: lib tree is build by the TreeLitLib class.
# Moreover, __init__.py file is required for the build (see GetSubDomain method).
# in order to make a lib:
#	1/ make a MyLib rep with Message.py, DomainBehavior.py and DomaineStrucutre.py
#   2/ __all_ = [] in __init__.py file must use return
#   3/ python file that is not in __all__ is not imported
#   4/ the constructor of all class must have a default value of the parameters
#   5/ __str__ method must be implemented for .py in order to have a correct
# name in the GUI (otherwise AM is displayed)
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GLOBAL VARIABLES AND FUNCTIONS
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
"""

import datetime
import copy
import os
import sys
import time
import locale
import re
import builtins
import platform
import threading
import subprocess
import glob
import pstats
from pathlib import Path

from configparser import ConfigParser
from tempfile import gettempdir

if sys.version_info[0] < 3:  # noqa: UP036
	raise Exception("Must be using Python 3")  # noqa: TRY002

################################################################
### Loading wx python library
################################################################

### ini file exist ?
parser = ConfigParser()
parser.read(os.path.join(os.path.expanduser("~"), "devsimpy.ini"))
section, option = ("wxversion", "to_load")
ini_exist = parser.has_option(section, option)

### Under a Wayland session, wxGTK (GTK3 native Wayland backend) does not support
### drawing with wx.ClientDC/overlays and its drag and drop between widgets is unreliable:
### library models cannot be dropped on the canvas and ports/selection feedback are not drawn.
### Run through XWayland (X11 backend) instead, unless DEVSIMPY_WAYLAND=1 is set.
if (
	sys.platform.startswith("linux")
	and os.environ.get("DEVSIMPY_WAYLAND") != "1"
	and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland")
	and os.environ.get("DISPLAY")
):
	os.environ["GDK_BACKEND"] = "x11"

import wx

_ = wx.GetTranslation

import gettext

try:
	import wx.aui as aui
except Exception:  
	import wx.lib.agw.aui as aui

import wx.py as py
import wx.lib.buttons
import wx.lib.dialogs
import wx.html
import wx.lib.mixins.inspection as wit

# to send event
try:
	from pubsub import pub
except Exception:  
	sys.stdout.write("Last version for Python2 is PyPubSub 3.3.0 \n pip install PyPubSub==3.3.0")
	sys.exit()

import wx.adv

wx.FutureCall = wx.CallLater
wx.SAVE = wx.FD_SAVE
wx.OPEN = wx.FD_OPEN
wx.DEFAULT_STYLE = wx.FD_DEFAULT_STYLE
wx.MULTIPLE = wx.FD_MULTIPLE
wx.CHANGE_DIR = wx.FD_CHANGE_DIR
wx.OVERWRITE_PROMPT = wx.FD_OVERWRITE_PROMPT

wx.AboutDialogInfo = wx.adv.AboutDialogInfo
wx.AboutBox = wx.adv.AboutBox

# Ajouter le répertoire devsimpy au sys.path
sys.path.append(os.path.dirname(__file__))
from config import USER_SETTINGS, UpdateBuiltins

### here berfore the __main__ function
### warning, some module (like SimulationGUI) initialise GUI_FLAG macro before (import block below)
# GLOBAL_SETTINGS['GUI_FLAG'] = False

# Init the builtins with ALL_SETTINGS in config.py
UpdateBuiltins()

### Deprecation warnings with Python 3.8
wx._core.WindowIDRef.__index__ = wx._core.WindowIDRef.__int__

### import Container much faster loading than from Container import ... for os windows only
import Container
import Menu
# import ReloadModule

from SimulationSnapshot import delete_snapshot, discover_snapshots, load_snapshot_for

from ImportLibrary import ImportLibrary
from Reporter import ExceptionHook
from PreferencesGUI import PreferencesGUI
from PluginManager import PluginManager
from Utilities import (
	CreateToolBarTool,
	GetUserConfigDir,
	install,
	install_and_import,
	updatePiPPackages,
	load_and_resize_image,
	updateFromGitRepo,
	updateFromGitArchive,
	NotificationMessage,
	getTopLevelWindow,
	get_version,
)
from Decorators import redirectStdout, BuzyCursorNotification, ProgressNotification, cond_decorator
from DetachedFrame import DetachedFrame
from LibraryTree import LibraryTree
from LibPanel import LibPanel
from PropPanel import PropPanel
from ControlNotebook import ControlNotebook
from DiagramNotebook import DiagramNotebook
from Editor import GetEditor
from AIDiagramAgent import AIDiagramAgentPanel
from YAMLExportGUI import YAMLExportGUI
from wxPyMail import SendMailWx
from XMLModule import getDiagramFromXMLSES
from StandaloneGUI import StandaloneGUI

__authors__ = "Laurent Capocchi <capocchi@univ-corse.fr>, <santucci@univ-corse.fr>"
__date__ = str(datetime.datetime.now())  # noqa: DTZ005
__version__ = get_version()
__docformat__ = "epytext"
__min_wx_version__ = "4.0"

### http://comments.gmane.org/gmane.comp.python.wxpython/98744
wx.Log.SetLogLevel(0)


# -------------------------------------------------------------------
def DefineScreenSize(percentscreen=None, size=None):
	"""Returns a tuple to define the size of the window
	percentscreen = float
	"""
	if not size and not percentscreen:
		percentscreen = 0.8
	if size:
		l, h = size
	elif percentscreen:
		_, _, l, h = wx.Display().GetClientArea()
		l, h = percentscreen * l, percentscreen * h
	return round(l), round(h)


NEW_MODEL_GREEN = wx.Colour(40, 167, 69)


def CreateNewModelButton(parent, handler):
	"""Create the green `+ New Model` button for the main toolbar."""

	button = wx.lib.buttons.GenButton(parent, wx.NewIdRef(), _("+ New Model"))
	button.SetBackgroundColour(NEW_MODEL_GREEN)
	button.SetForegroundColour(wx.WHITE)
	button.SetToolTip(_("New model: open the model generator wizard"))
	### keep the green styling when the dark/light theme is applied
	button._devsimpy_theme_ignore = True
	button.Bind(wx.EVT_BUTTON, handler)
	return button


def CreateDarkModeStatusButton(parent, handler):
	"""Create the dark mode icon toggle for the status bar."""

	button = wx.BitmapToggleButton(
		parent,
		wx.NewIdRef(),
		load_and_resize_image("dark.png"),
		size=(20, 20),
		style=wx.BORDER_NONE,
	)
	button.SetToolTip(_("Dark mode"))
	button.SetValue(bool(getattr(builtins, "DARK_MODE", False)))
	button.Bind(wx.EVT_TOGGLEBUTTON, handler)
	return button


def PositionDarkModeStatusButton(statusbar, button):
	"""Place the dark mode toggle at the bottom-right of the status bar."""

	if statusbar is None or button is None:
		return
	rect = statusbar.GetFieldRect(2)
	if rect.width <= 0 or rect.height <= 0:
		return
	button_width, button_height = button.GetSize()
	x = rect.x + max(rect.width - button_width - 3, 0)
	y = rect.y + max((rect.height - button_height) // 2, 0)
	button.SetPosition((x, y))


if sys.platform == "win32":
    import ctypes

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
        "DEVSimPy.DEVSimPy"
    )
	
# -------------------------------------------------------------------
class MainApplication(wx.Frame):
	"""DEVSimPy main application."""

	def __init__(self, parent, id, title):
		"""Constructor."""

		## Create Config file -------------------------------------------------------
		self.cfg = MainApplication.GetConfig()
		self.SetConfig()

		## Set i18n locales --------------------------------------------------------
		self.Seti18n()

		wx.Frame.__init__(
			self,
			parent,
			wx.NewIdRef(),
			title,
			style=wx.DEFAULT_FRAME_STYLE | wx.NO_FULL_REPAINT_ON_RESIZE,
		)

		self.window = None
		self.otherWin = None
		self.replace = False
		self.stdioWin = None

		# icon setting

		try:
			icon = wx.Icon(os.path.join(ICON_PATH, DEVSIMPY_ICON), wx.BITMAP_TYPE_ANY)  # type: ignore  # noqa: F821
		except Exception:  
			icon_bitmap = load_and_resize_image(DEVSIMPY_ICON.replace(".ico", ".png"))  # type: ignore  # noqa: F821
			icon = wx.Icon()
			icon.CopyFromBitmap(icon_bitmap)
		self.SetIcon(icon)

		# tell FrameManager to manage this frame
		self._mgr = aui.AuiManager()
		self._mgr.SetManagedWindow(self)

		# Prevent TreeCtrl from displaying all items after destruction when True
		self.dying = False

		# 		if 0:
		# 			# This is another way to set Accelerators, in addition to
		# 			# using the '\t<key>' syntax in the menu items.
		# 			aTable = wx.AcceleratorTable([(wx.ACCEL_ALT,  ord('X'), exitID), (wx.ACCEL_CTRL, ord('H'), helpID),(wx.ACCEL_CTRL, ord('F'), findID),(wx.ACCEL_NORMAL, WXK_F3, findnextID)])
		# 			self.SetAcceleratorTable(aTable)

		# for spash screen
		pub.sendMessage("object.added", message=_("Loading the libraries tree...\n"))

		### for open home path
		self.home = None

		# NoteBook
		self.nb1 = ControlNotebook(self, wx.NewIdRef(), style=wx.CLIP_CHILDREN)
		self.tree = self.nb1.GetTree()

		pub.sendMessage("object.added", message=_("Loading the search tab on libraries tree...\n"))
		self.searchTree = self.nb1.GetSearchTree()

		self._mgr.AddPane(
			self.nb1,
			aui.AuiPaneInfo()
			.Name("nb1")
			.Hide()
			.Caption("Control")
			.FloatingSize(wx.Size(280, 400))
			.CloseButton(True)
			.MaximizeButton(True),
		)

		# ------------------------------------------------------------------------------------------
		# Create a Notebook 2
		self.nb2 = DiagramNotebook(self, wx.NewIdRef(), style=wx.CLIP_CHILDREN)

		self.nb2.AddEditPage(_("Diagram%d" % Container.ShapeCanvas.ID))  # noqa: INT003, UP031

		self._mgr.AddPane(self.nb2, aui.AuiPaneInfo().Name("nb2").CenterPane().Hide())

		# Simulation panel
		self.panel3 = wx.Panel(self.nb1, wx.NewIdRef(), style=wx.WANTS_CHARS)
		self.panel3.SetBackgroundColour(wx.NullColour)
		self.panel3.Hide()

		# status bar avant simulation :-)
		self.MakeStatusBar()

		# Shell panel
		self.panel4 = wx.Panel(self, wx.NewIdRef(), style=wx.WANTS_CHARS)
		sizer4 = wx.BoxSizer(wx.VERTICAL)
		sizer4.Add(
			py.crust.Crust(
				self.panel4, intro=_("Welcome to DEVSimPy: The GUI for Python DEVS Simulator")
			),
			1,
			wx.EXPAND,
		)
		self.panel4.SetSizer(sizer4)
		self.panel4.SetAutoLayout(True)

		self._mgr.AddPane(
			self.panel4,
			aui.AuiPaneInfo()
			.Name("shell")
			.Hide()
			.Caption("Shell")
			.FloatingSize(wx.Size(280, 400))
			.CloseButton(True)
			.MaximizeButton(True),
		)

		### Editor is panel
		self.editor = GetEditor(self, -1, file_type="block")

		self._mgr.AddPane(
			self.editor,
			aui.AuiPaneInfo()
			.Name("editor")
			.Hide()
			.Caption(_("Editor"))
			.FloatingSize(wx.Size(280, 400))
			.CloseButton(True)
			.MaximizeButton(True),
		)

		### AI diagram agent panel
		self.ai_agent_panel = AIDiagramAgentPanel(self, main_window=self)

		self._mgr.AddPane(
			self.ai_agent_panel,
			aui.AuiPaneInfo()
			.Name("ai_agent")
			.Hide()
			.Caption("AI Diagram Agent")
			.FloatingSize(wx.Size(360, 480))
			.CloseButton(True)
			.MaximizeButton(True),
		)

		self._mgr.GetPane("nb1").Show().Left().Layer(0).Row(0).Position(0).BestSize(
			wx.Size(280, -1)
		).MinSize(wx.Size(250, -1))
		self._mgr.GetPane("nb2").Show().Center().Layer(0).Row(0).Position(0)
		self._mgr.GetPane("shell").Bottom().Layer(0).Row(0).Position(0).BestSize(
			wx.Size(-1, 100)
		).MinSize(wx.Size(-1, 120))
		self._mgr.GetPane("editor").Right().Layer(0).Row(0).Position(0).BestSize(
			wx.Size(280, -1)
		).MinSize(wx.Size(250, -1))
		self._mgr.GetPane("ai_agent").Right().Layer(0).Row(0).Position(1).BestSize(
			wx.Size(320, -1)
		).MinSize(wx.Size(260, -1))

		# "commit" all changes made to FrameManager (warning always before the MakeMenu)
		# Set MAIN_WINDOW for AI session storage
		import builtins
		builtins.MAIN_WINDOW = self
		### restore the docking layout and open views from the previous session
		if not self.RestoreLayoutProfile():
			self._mgr.Update()

		self.MakeMenu()
		self.MakeToolBar()
		self.SyncViewMenuChecks()
		try:
			if self._mgr.GetPane("editor").IsShown():
				self.LinkMGR()
		except Exception:  # noqa: S110
			pass

		try:
			pub.subscribe(self.OnProfileSaved, "profile.saved")
		except TypeError:
			pub.subscribe(self.OnProfileSaved, data="profile.saved")

		self.Bind(aui.EVT_AUI_PANE_CLOSE, self.OnPaneClose)
		self.Bind(wx.EVT_TREE_BEGIN_DRAG, self.OnDragInit, id=self.tree.GetId())
		# self.Bind(wx.EVT_TREE_END_DRAG, self.OnDragEnd, id = self.tree.GetId())
		self.Bind(wx.EVT_TREE_BEGIN_DRAG, self.OnDragInit, id=self.searchTree.GetId())
		self.Bind(wx.EVT_IDLE, self.OnIdle)
		self.Bind(wx.EVT_CLOSE, self.OnCloseWindow)

		if GUI_FLAG:  # type: ignore  # noqa: F821
			sys.stdout.write("DEVSimPy is up!\n")

		### load last size and position if exist
		self.SetSize(DefineScreenSize() if not self.last_size else self.last_size)

		if self.last_position:
			self.SetPosition(self.last_position)
		else:
			self.Centre(wx.BOTH)

		self.Show()

		### apply the persisted palette to the existing windows
		try:
			import Theme

			Theme.SetDarkMode(bool(getattr(builtins, "DARK_MODE", False)), native=False)
			Theme.StartWatcher(self)
		except Exception as e:
			sys.stdout.write(f"Dark mode initialization failed: {e}\n")

	def GetVersion(self):
		return __version__

	def GetMGR(self):
		return self._mgr

	def LinkMGR(self):
		### attach editor to notify event from ShapeCanvas
		panel = self.GetEditorPanel()
		nb2 = self.GetDiagramNotebook()
		canvas = nb2.GetPage(nb2.GetSelection())
		canvas.attach(panel)

	@staticmethod
	def GetConfig():
		"""Reads the config file for the application if it exists and return a configfile object for use later."""
		return wx.FileConfig(localFilename=os.path.join(GetUserConfigDir(), ".devsimpy"))

	def WriteDefaultConfigFile(self, cfg):
		"""
		Writes the default configuration settings to the provided configuration file.
		This method initializes various settings and writes them to the configuration
		file specified by `cfg`. It also sends a message to indicate the start of the
		writing process and outputs progress to the standard output.
		Args:
			cfg: The configuration file object where the settings will be written.
		Attributes:
			exportPathsList (list): List of export paths.
			openFileList (list): List of last opened files.
			language (str): Default language, 'fr' for French if the current locale is French, otherwise 'en'.
			perspectives (dict): Dictionary to store perspectives.
			last_position (None): Placeholder for the last position setting.
			last_size (None): Placeholder for the last size setting.
		Writes:
			version (str): Version of the main application.
			exportPathsList (str): Serialized empty list of export paths.
			ChargedDomainList (str): Serialized empty list of charged domains.
			openFileList (str): Serialized list of last opened files.
			language (str): Serialized default language.
			active_plugins (str): Serialized empty list of active plugins.
			perspectives (str): Serialized empty dictionary of perspectives.
			settings (str): Serialized current user settings.
			last_position (str): Serialized last position setting.
			last_size (str): Serialized last size setting.
		"""

		### for spash screen
		pub.sendMessage("object.added", message=_("Writing .devsimpy settings file...\n"))

		sys.stdout.write(
			f"Writing default .devsimpy settings file on {GetUserConfigDir()} directory..."
		)

		### getdefaultlocale() is deprecated from python 3.11
		current_locale = (
			locale.getlocale() if sys.version_info >= (3, 11) else locale.getdefaultlocale()
		)

		self.exportPathsList = []  # export path list
		self.openFileList = [""] * NB_OPENED_FILE  # type: ignore # number of last opened files  # noqa: F821
		self.language = (
			"fr" if current_locale and "fr" in current_locale else "en"
		)  # default language
		self.perspectives = {}  # perpsective is void
		self.last_position = None
		self.last_size = None

		### verison of the main (fo compatibility of DEVSimPy)
		cfg.Write("version", str(__version__))
		### list des chemins des librairies à importer
		cfg.Write("exportPathsList", str([]))
		### list de l'unique domain par defaut: Basic
		cfg.Write("ChargedDomainList", str([]))
		### list des 5 derniers fichier ouvert
		cfg.Write("openFileList", str(eval("self.openFileList")))
		cfg.Write("language", "'{}'".format(str(eval("self.language"))))
		cfg.Write("active_plugins", "[]")
		cfg.Write("perspectives", str(eval("self.perspectives")))
		cfg.Write("settings", str(eval("USER_SETTINGS")))
		cfg.Write("last_position", str(eval("self.last_position")))
		cfg.Write("last_size", str(eval("self.last_size")))

		sys.stdout.write("OK! \n")

	def GetCurrentUserSetting(self):
		"""
		Retrieves the current user settings.

		This method returns a dictionary containing the current user settings
		by extracting the values from the built-in namespace for the keys
		specified in the USER_SETTINGS list.

		Returns:
			dict: A dictionary where the keys are the user setting names and
				  the values are the corresponding settings from the built-in
				  namespace.
		"""
		return {k: getattr(builtins, k) for k in USER_SETTINGS}

	def SetConfig(self):
		"""Set all config entry like language, external importpath, recent files..."""

		### if .devsimpy config file already exist, load it
		if self.cfg.Exists("version"):
			### rewrite old configuration file
			rewrite = self.cfg.Read("version") != self.GetVersion()

			if not rewrite:
				### for spash screen
				pub.sendMessage("object.added", message=_("Loading .devsimpy settings file...\n"))

				sys.stdout.write(
					f"Loading DEVSimPy {self.GetVersion()} settings file from {GetUserConfigDir() + os.sep}.devsimpy\n"
				)

				### load external import path
				self.exportPathsList = [
					path for path in eval(self.cfg.Read("exportPathsList")) if os.path.isdir(path)
				]
				### append external path to the sys module to futur import
				sys.path.extend(self.exportPathsList)

				### load recent files list
				self.openFileList = eval(self.cfg.Read("openFileList"))
				### update chargedDomainList
				chargedDomainList = [  # noqa: F841
					path
					for path in eval(self.cfg.Read("ChargedDomainList"))
					if path.startswith("http") or os.path.isdir(path)
				]

				self.cfg.DeleteEntry("ChargedDomainList")
				self.cfg.Write("ChargedDomainList", str(eval("chargedDomainList")))
				### load language
				self.language = eval(self.cfg.Read("language"))

				### load perspective profile
				self.perspectives = eval(self.cfg.Read("perspectives"))

				### load last position and size
				try:
					self.last_position = eval(self.cfg.Read("last_position"))
					self.last_size = eval(self.cfg.Read("last_size"))
				except Exception:  
					self.last_position = None
					self.last_size = None
				else:
					### check if the screen size has not changed (dual screen)
					if self.last_position:
						l_saved, h_saved = self.last_position

						### if the position saved is superior of the screen
						l, h = DefineScreenSize()
						if l_saved > l or h_saved > h:
							self.last_position = None
							self.last_size = None

				### restore the builtin dict
				# try:
				# 	builtins.__dict__.update(eval(self.cfg.Read("settings")))
				# except SyntaxError:
				# 	wx.MessageBox('Error trying to read the builtin dictionary from config file. So, we load the default builtin',
				# 				'Configuration',
				# 				wx.OK | wx.ICON_INFORMATION)
				# else:
				# 	### try to start without error when .devsimpy need update (new version installed)
				# 	# if not os.path.isdir(D['DEVSIMPY_PACKAGE_PATH']):
				# 	# 	wx.MessageBox('.devsimpy file appears to be not liked with the DEVSimPy code source. Please, delete this configuration from %s file and restart DEVSimPy. \n'%(GetUserConfigDir()),
				# 	# 				'Configuration',
				# 	# 				wx.OK | wx.ICON_INFORMATION)
				# 	# 	#sys.stdout.write('.devsimpy file appear to be not liked with the DEVSimPy source. Please, delete this configuration from %s file and restart DEVSimPy. \n'%(GetUserConfigDir()))
				# 	# 	D['DEVSIMPY_PACKAGE_PATH'] = ABS_HOME_PATH

				# 	# ### if pypdevs_241 is detected, it is added in the builtin in order to be able to select him from the simulation Preference panel
				# 	# if builtin_dict['DEVS_DIR_PATH_DICT'] != D['DEVS_DIR_PATH_DICT']:
				# 	# 	D['DEVS_DIR_PATH_DICT'].update(builtin_dict['DEVS_DIR_PATH_DICT'])
				# 	pass

				# try:
				# 	### recompile DomainInterface if DEFAULT_DEVS_DIRNAME != PyDEVS
				# 	recompile = settings_dict['DEFAULT_DEVS_DIRNAME'] != DEFAULT_DEVS_DIRNAME
				# except KeyError:
				# 	recompile = False

				# ### test if the DEVSimPy source directory has been moved
				# ### if icon path exists, then we can update builtin from cfg
				# if os.path.exists(settings_dict['ICON_PATH']):
				# 	builtins.__dict__.update(settings_dict)
				# 	### recompile DomainInterface
				# 	if recompile:
				# 		ReloadModule.recompile("DomainInterface.DomainBehavior")
				# 		ReloadModule.recompile("DomainInterface.DomainStructure")
				# 		ReloadModule.recompile("DomainInterface.MasterModel")

				# ## icon path is wrong (generally .devsimpy is wrong because DEVSimPy directory has been moved)
				# ## .devsimpy must be rewrite
				# else:
				# 	sys.stdout.write("It seems that DEVSimPy source directory has been moved.\n")
				# 	self.WriteDefaultConfigFile(self.cfg)

				### load any plugins from the list
				### here because it needs to PLUGINS_PATH macro defined in D
				for plugin in eval(self.cfg.Read("active_plugins")):
					PluginManager.load_plugins(plugin)
					PluginManager.enable_plugin(plugin)
			else:
				wx.MessageBox(
					".devsimpy file appear to be a very old version and should be updated....\nWe rewrite a new blank version.",
					"Configuration",
					wx.OK | wx.ICON_INFORMATION,
				)
				self.WriteDefaultConfigFile(self.cfg)

		### create a new defaut .devsimpy config file
		else:
			self.WriteDefaultConfigFile(self.cfg)

		###sys.stdout.write("Loading DEVSimPy...\n")

	def Seti18n(self):
		"""Set local setting."""

		# for spash screen
		pub.sendMessage("object.added", message=_("Loading locale configuration...\n"))

		localedir = os.path.join(DEVSIMPY_PACKAGE_PATH, "locale")  # type: ignore  # noqa: F821
		langid = (
			wx.LANGUAGE_FRENCH if self.language == "fr" else wx.LANGUAGE_ENGLISH
		)  # use OS default; or use LANGUAGE_FRENCH, etc.
		domain = "DEVSimPy"  # the translation file is messages.mo

		# Set locale for wxWidgets
		self.locale = wx.Locale()
		self.locale.AddCatalogLookupPathPrefix(localedir)
		self.locale.Init(langid)
		self.locale.AddCatalog(domain)

		# language config from .devsimpy file
		if self.language in ("en", "fr"):
			try:
				locale.setlocale(locale.LC_ALL, self.language)
			except Exception:  
				sys.stdout.write(_("new local (since wx 4.1.0) setting not applied\n"))
			translation = gettext.translation(domain, localedir, languages=[self.language])
		else:
			try:
				locale.setlocale(locale.LC_ALL, "C")
			except Exception:  
				sys.stdout.write(_("new local (since wx 4.1.0) setting not applied\n"))
			# installing os language by default
			translation = gettext.translation(
				domain, localedir, [self.locale.GetCanonicalName()], fallback=True
			)

		translation.install()

	def MakeStatusBar(self):
		"""Make status bar."""

		# for spash screen
		pub.sendMessage("object.added", message=_("Making status bar...\n"))

		self.statusbar = self.CreateStatusBar(1, wx.STB_SIZEGRIP)
		self.statusbar.SetFieldsCount(3)
		self.statusbar.SetStatusWidths([-2, -5, -1])
		self.statusbar.Bind(wx.EVT_SIZE, self.OnStatusBarSize)

		### dark mode toggle, bottom right of the status bar
		self.dark_mode_button = CreateDarkModeStatusButton(self.statusbar, self.OnDarkMode)
		self.PlaceDarkModeButton()
		wx.CallAfter(self.PlaceDarkModeButton)

	def OnStatusBarSize(self, event):
		"""Keep status bar controls aligned when the status bar is resized."""
		self.PlaceDarkModeButton()
		event.Skip()

	def PlaceDarkModeButton(self):
		"""Place the dark mode toggle at the bottom-right of the status bar."""
		PositionDarkModeStatusButton(
			getattr(self, "statusbar", None), getattr(self, "dark_mode_button", None)
		)

	def MakeMenu(self):
		"""Make main menu."""

		# for spash screen
		pub.sendMessage("object.added", message=_("Making Menu ...\n"))

		self.menuBar = Menu.MainMenuBar(self)
		self.SetMenuBar(self.menuBar)

		### commented before Phoenix transition
		### bind menu that require update on open and close event (forced to implement the binding here !)
		for menu, title in [
			c for c in self.menuBar.GetMenus() if re.search("(File|Fichier|Options)", c[-1]) != None
		]:
			self.Bind(wx.EVT_MENU_OPEN, self.menuBar.OnOpenMenu)
			# self.Bind(wx.EVT_MENU_CLOSE, self.menuBar.OnCloseMenu)

	def MakeToolBar(self):
		"""Make main tools bar."""

		# for spash screen
		pub.sendMessage("object.added", message=_("Making tools bar ...\n"))

		tb = self.CreateToolBar()

		tb.SetToolBitmapSize((16, 16))

		self.toggle_list = [
			wx.NewIdRef(),
			wx.NewIdRef(),
			wx.NewIdRef(),
			wx.NewIdRef(),
			wx.NewIdRef(),
			wx.NewIdRef(),
			wx.NewIdRef(),
		]

		currentPage = self.nb2.GetCurrentPage()

		self.tools = []

		def add_tool(
			tool_id,
			image_name,
			short_help,
			long_help,
			kind=wx.ITEM_NORMAL,
			client_data=None,
		):
			"""Create a toolbar tool with hover and status bar help."""
			tool = CreateToolBarTool(
				tb,
				tool_id,
				image_name,
				short_help,
				long_help,
				kind=kind,
				client_data=client_data,
			)
			self.tools.append(tool)
			return tool

		### File operations
		add_tool(
			wx.ID_NEW,
			"new.png",
			_("New diagram (Ctrl+N)"),
			_("Create a new empty DEVS diagram"),
		)
		add_tool(
			wx.ID_OPEN,
			"open.png",
			_("Open File (Ctrl+O)"),
			_("Open an existing .dsp or .yaml diagram file"),
		)
		add_tool(
			wx.ID_PREVIEW_PRINT,
			"print-preview.png",
			_("Print Preview (Ctrl+P)"),
			_("Preview the current diagram before printing"),
		)
		add_tool(
			wx.ID_SAVE,
			"save.png",
			_("Save File (Ctrl+S)"),
			_("Save the current diagram"),
			client_data=currentPage,
		)
		add_tool(
			wx.ID_SAVEAS,
			"save_as.png",
			_("Save file as"),
			_("Save the diagram under a new name"),
			client_data=currentPage,
		)

		tb.AddSeparator()

		### Edit operations
		add_tool(
			wx.ID_UNDO,
			"undo.png",
			_("Undo: revert the last action"),
			_("Click to go back, hold to see history"),
			client_data=currentPage,
		)
		add_tool(
			wx.ID_REDO,
			"redo.png",
			_("Redo: reapply the last undone action"),
			_("Click to go forward, hold to see history"),
			client_data=currentPage,
		)

		tb.AddSeparator()

		### View operations
		add_tool(
			Menu.ID_ZOOMIN_DIAGRAM,
			"zoom+.png",
			_("Zoom: enlarge the diagram"),
			_("Zoom in the diagram view"),
			client_data=currentPage,
		)
		add_tool(
			Menu.ID_ZOOMOUT_DIAGRAM,
			"zoom-.png",
			_("UnZoom: reduce the diagram"),
			_("Zoom out of the diagram view"),
			client_data=currentPage,
		)
		add_tool(
			Menu.ID_UNZOOM_DIAGRAM,
			"no_zoom.png",
			_("AnnuleZoom: reset zoom to normal size"),
			_("Restore the diagram to its normal size"),
			client_data=currentPage,
		)

		tb.AddSeparator()

		### DEVS tools
		add_tool(
			Menu.ID_PRIORITY_DIAGRAM,
			"priority.png",
			_("Priority (F3): edit execution order"),
			_("Set the execution priority of coupled models"),
		)
		add_tool(
			Menu.ID_CHECK_DIAGRAM,
			"check_master.png",
			_("Debugger (F4): check the diagram"),
			_("Check the current diagram for modeling errors"),
		)
		add_tool(
			Menu.ID_PLUGINS_SHAPE,
			"plugins.png",
			_("Plugins Manager: enable/configure plugins"),
			_("Enable, disable and configure DEVSimPy plugins"),
		)
		add_tool(
			Menu.ID_SIM_DIAGRAM,
			"simulation.png",
			_("Simulation (F5): run the model"),
			_("Open the simulation dialog for the current diagram"),
		)

		tb.AddSeparator()

		### Connection types
		add_tool(
			self.toggle_list[0],
			"direct_connector.png",
			_("Direct: straight connection between ports"),
			_("Draw straight connections between model ports"),
			kind=wx.ITEM_CHECK,
		)
		add_tool(
			self.toggle_list[1],
			"square_connector.png",
			_("Square: right-angle routed connection"),
			_("Route connections with right-angle segments"),
			kind=wx.ITEM_CHECK,
		)
		add_tool(
			self.toggle_list[2],
			"linear_connector.png",
			_("Linear: diagonal straight connection"),
			_("Draw diagonal straight connections between ports"),
			kind=wx.ITEM_CHECK,
		)
		add_tool(
			self.toggle_list[3],
			"curve_connector.png",
			_("Curve: smooth connection routed around models"),
			_("Draw smooth curves routed around model blocks"),
			kind=wx.ITEM_CHECK,
		)

		tb.AddSeparator()

		### Abstraction hierarchy
		level = currentPage.GetCurrentLevel()

		level_label = wx.StaticText(tb, -1, _("Level "))
		level_label.SetToolTip(_("Abstraction level (0 = base diagram)"))
		self.spin = wx.SpinCtrl(
			tb, self.toggle_list[3], str(level), pos=(55, 90), size=(50, -1), min=0, max=20
		)
		self.spin.SetToolTip(_("Select the abstraction level (0-20)"))

		tb.AddControl(level_label)
		tb.AddControl(self.spin)

		### add button to define downward and upward rules
		ID_UPWARD = self.toggle_list[4]
		ID_DOWNWARD = self.toggle_list[5]

		add_tool(
			ID_DOWNWARD,
			"downward.png",
			_("Downward rules: open DAM"),
			_("Open the Downward Abstraction Manager for the current level"),
		)
		add_tool(
			ID_UPWARD,
			"upward.png",
			_("Upward rules: open UAM"),
			_("Open the Upward Abstraction Manager for the current level"),
		)

		tb.EnableTool(ID_DOWNWARD, False)
		tb.EnableTool(ID_UPWARD, False)

		tb.AddSeparator()

		### toolbar help button
		ID_TOOLBAR_INFO = self.toggle_list[6]
		add_tool(
			ID_TOOLBAR_INFO,
			"info.png",
			_("Toolbar Help: guide to all buttons"),
			_("Show the guide for all toolbar buttons and shortcuts"),
		)

		### stretchable space and green "+ New Model" button on the right side of the toolbar
		tb.AddStretchableSpace()
		self.new_model_button = CreateNewModelButton(tb, self.OnNewModel)
		tb.AddControl(self.new_model_button)

		### undo and redo button disabled
		tb.EnableTool(wx.ID_UNDO, False)
		tb.EnableTool(wx.ID_REDO, False)

		tb.EnableTool(Menu.ID_PRIORITY_DIAGRAM, not "PyPDEVS" in DEFAULT_DEVS_DIRNAME)  # type: ignore  # noqa: F821

		### default direct connector toggled
		tb.ToggleTool(self.toggle_list[0], 1)

		# Bindings
		tool_bindings = {
			wx.ID_NEW: self.OnNew,
			wx.ID_OPEN: self.OnOpenFile,
			wx.ID_PREVIEW_PRINT: self.OnPrintPreview,
			wx.ID_SAVE: self.OnSaveFile,
			wx.ID_SAVEAS: self.OnSaveAsFile,
			wx.ID_UNDO: self.OnUndo,
			wx.ID_REDO: self.OnRedo,
			Menu.ID_ZOOMIN_DIAGRAM: self.OnZoom,
			Menu.ID_ZOOMOUT_DIAGRAM: self.OnUnZoom,
			Menu.ID_UNZOOM_DIAGRAM: self.AnnuleZoom,
			Menu.ID_PRIORITY_DIAGRAM: self.OnPriorityGUI,
			Menu.ID_CHECK_DIAGRAM: self.OnCheck,
			Menu.ID_PLUGINS_SHAPE: self.OnPlugins,
			Menu.ID_SIM_DIAGRAM: self.OnSimulation,
			self.toggle_list[0]: self.OnDirectConnector,
			self.toggle_list[1]: self.OnSquareConnector,
			self.toggle_list[2]: self.OnLinearConnector,
			self.toggle_list[3]: self.OnCurveConnector,
			ID_DOWNWARD: self.OnDownWard,
			ID_UPWARD: self.OnUpWard,
			ID_TOOLBAR_INFO: self.OnShowToolbarHelp,
		}

		for tool_id, handler in tool_bindings.items():
			self.Bind(wx.EVT_TOOL, handler, id=tool_id)

		##################################################################### Abstraction hierarchy
		self.Bind(wx.EVT_SPINCTRL, self.OnSpin, id=self.toggle_list[3])
		self.Bind(wx.EVT_TEXT, self.OnSpin, id=self.toggle_list[3])
		##############################################################################################

		tb.Realize()

		# self.SetToolBar(tb)

		### offer to resume a simulation that was suspended before exiting
		wx.CallAfter(self.CheckSuspendedSimulations)

	def OnShowToolbarHelp(self, event):
		"""Show help dialog about toolbar buttons"""

		help_msg = _(
			"DEVSimPy TOOLBAR GUIDE\n\n"
			"═══════════════════════════════════════\n\n"
			"FILE OPERATIONS:\n\n"
			"• New (📄): Create a new empty DEVS diagram\n"
			"  Shortcut: Ctrl+N\n\n"
			"  + New Model: Open the Model Generator wizard for the current diagram\n\n"
			"• Open (📂): Load an existing .dsp or .yaml diagram file\n"
			"  Shortcut: Ctrl+O\n\n"
			"• Print Preview (🖨️): Preview diagram before printing\n"
			"  Shortcut: Ctrl+P\n\n"
			"• Save (💾): Save current diagram to file\n"
			"  Shortcut: Ctrl+S\n"
			"  If file is new, will prompt for filename\n\n"
			"• Save As (💾+): Save diagram with a new name\n"
			"  Creates a copy with different filename\n\n"
			"═══════════════════════════════════════\n\n"
			"EDITING OPERATIONS:\n\n"
			"• Undo (↶): Undo last action\n"
			"  Click to undo once\n"
			"  Hold to see full history\n\n"
			"• Redo (↷): Redo previously undone action\n"
			"  Click to redo once\n"
			"  Hold to see forward history\n\n"
			"═══════════════════════════════════════\n\n"
			"VIEW OPERATIONS:\n\n"
			"• Zoom In (🔍+): Enlarge diagram view\n"
			"  Makes models appear bigger\n\n"
			"• Zoom Out (🔍-): Reduce diagram view\n"
			"  Makes models appear smaller\n\n"
			"• Reset Zoom (🔍): Return to 100% normal size\n"
			"  Cancels all zoom operations\n\n"
			"═══════════════════════════════════════\n\n"
			"DEVS TOOLS:\n\n"
			"• Priority (F3): Define execution order for coupled models\n"
			"  (PyDEVS only - not available in PyPDEVS)\n\n"
			"• Debugger (F4): Check diagram for errors\n"
			"  Validates model connections and structure\n"
			"  Must run before simulation\n\n"
			"• Plugins: Manage DEVSimPy plugins\n"
			"  Enable/disable extensions\n"
			"  Configure plugin settings\n\n"
			"• Simulation (F5): Launch simulation dialog\n"
			"  Start DEVS simulation process\n"
			"  Configure simulation parameters\n\n"
			"═══════════════════════════════════════\n\n"
			"CONNECTION TYPES:\n\n"
			"Choose how connections between models are drawn:\n\n"
			"• Direct (—): Straight line connections\n"
			"  Shortest path between ports\n\n"
			"• Square (⌐⌙): Right-angle connections\n"
			"  Horizontal then vertical routing\n\n"
			"• Linear (╱): Diagonal straight lines\n"
			"  Direct but with angle constraints\n\n"
			"• Curve (∿): Curved/bezier connections\n"
			"  Smooth rounded paths\n\n"
			"═══════════════════════════════════════\n\n"
			"ABSTRACTION HIERARCHY:\n\n"
			"• Level: Select abstraction level (0-20)\n"
			"  Level 0: Base diagram\n"
			"  Level 1+: Abstract views with DAM/UAM\n\n"
			"• Downward (⬇): Configure downward abstraction rules\n"
			"  Define how to aggregate lower levels\n\n"
			"• Upward (⬆): Configure upward abstraction rules\n"
			"  Define how to detail higher levels\n\n"
			"Note: DAM (Downward Abstraction Manager) and UAM (Upward\n"
			"Abstraction Manager) are only available at level > 0\n\n"
			"═══════════════════════════════════════\n\n"
			"TIPS:\n\n"
			"- Always save before simulation\n"
			"- Run Debugger (F4) before Simulation (F5)\n"
			"- Use connection types for cleaner diagrams\n"
			"- Undo/Redo support most editing operations\n"
			"- Zoom controls help with large diagrams\n"
			"- Abstraction levels enable hierarchical modeling"
		)

		try:
			import wx.lib.dialogs

			dlg = wx.lib.dialogs.ScrolledMessageDialog(
				self, help_msg, _("Toolbar Help"), size=(650, 600)
			)
			dlg.ShowModal()
			dlg.Destroy()
		except Exception:  
			# Fallback
			wx.MessageBox(help_msg, _("Toolbar Help"), wx.OK | wx.ICON_INFORMATION)

	def GetExportPathsList(self):
		"""Return the list of exported path."""
		return self.exportPathsList

	def GetDiagramNotebook(self):
		"""Return diagram notbook (right)"""
		return self.nb2

	def GetControlNotebook(self):
		"""Return control notebook (left)"""
		return self.nb1

	def GetEditorPanel(self):
		"""Return editor panel (rigth)"""
		return self.editor

	def GetAIDiagramAgentPanel(self):
		"""Return the AI diagram agent panel."""
		return self.ai_agent_panel

	def OnDirectConnector(self, event):
		"""For direct connector, the event is binded to all connector button. So, we need to check which button has been pressed and toggle it."""
		toolbar = event.GetEventObject()
		for id in self.toggle_list:
			toolbar.ToggleTool(id, 0)
		toolbar.ToggleTool(event.GetId(), 1)

		canvas = Container.ShapeCanvas
		canvas.CONNECTOR_TYPE = "direct"
		# canvas.OnRefreshModel(canvas, event)

	def OnSquareConnector(self, event):
		"""For square connector, the event is binded to all connector button. So, we need to check which button has been pressed and toggle it."""
		self.OnDirectConnector(event)
		canvas = Container.ShapeCanvas
		canvas.CONNECTOR_TYPE = "square"

	def OnLinearConnector(self, event):
		"""For linear connector, the event is binded to all connector button. So, we need to check which button has been pressed and toggle it."""

		self.OnDirectConnector(event)
		canvas = Container.ShapeCanvas
		canvas.CONNECTOR_TYPE = "linear"

	def OnCurveConnector(self, event):
		"""For curve connector, the event is binded to all connector button. So, we need to check which button has been pressed and toggle it."""

		self.OnDirectConnector(event)
		canvas = Container.ShapeCanvas
		canvas.CONNECTOR_TYPE = "curve"

	def OnPaneClose(self, event):
		"""Close pane has been invoked."""
		caption = event.GetPane().caption

		if caption in ["Control", "Editor", "Shell", "AI Diagram Agent"]:
			msg = _("You realy want to close this pane?")
			dlg = wx.MessageDialog(
				self, msg, _("Question"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION
			)

			if dlg.ShowModal() in [wx.ID_NO, wx.ID_CANCEL]:
				event.Veto()
			else:
				menuItemList = []
				menu_bar = self.GetMenuBar()

				if caption == "Shell":
					menuItemList.append(menu_bar.FindItemById(Menu.ID_SHOW_SHELL))
				elif caption == "Editor":
					menuItemList.append(menu_bar.FindItemById(Menu.ID_SHOW_EDITOR))
				elif caption == "AI Diagram Agent":
					menuItemList.append(menu_bar.FindItemById(Menu.ID_SHOW_AI_AGENT))
				else:
					menuItemList.append(menu_bar.FindItemById(Menu.ID_SHOW_LIB))
					menuItemList.append(menu_bar.FindItemById(Menu.ID_SHOW_PROP))
					menuItemList.append(menu_bar.FindItemById(Menu.ID_SHOW_SIM))

				for menu_item in menuItemList:
					if menu_item is not None:
						menu_item.Check(False)

			dlg.Destroy()

	###
	def OnOpenRecentFile(self, event):
		"""Recent file has been invoked."""

		id = event.GetId()

		# menu=event.GetEventObject()
		##on Linux, event.GetEventObject() returns a reference to the menu item,
		##while on Windows, event.GetEventObject() returns a reference to the main frame.

		### before Phoenix transition
		# menu = self.GetMenuBar().FindItemById(id).GetMenu()
		# menuItem = menu.FindItemById(id)

		### after Phoenix transition
		menu = self.GetMenuBar().FindItemById(Menu.ID_RECENT).GetMenu()
		menuItem = menu.FindItemById(id)
		path = menuItem.GetItemLabel()

		if path.endswith((".dsp", ".yaml")):
			name = os.path.basename(path)

			diagram = Container.Diagram()
			# diagram.last_name_saved = path
			open_file_result = diagram.LoadFile(path)

			if isinstance(open_file_result, Exception):
				wx.MessageBox(
					_("Error opening file.\nInfo : %s") % str(open_file_result),
					_("Error"),
					wx.OK | wx.ICON_ERROR,
				)
			else:
				self.nb2.AddEditPage(os.path.splitext(name)[0], diagram)

			self.EnableAbstractionButton()

			### link Editor panel with the diagram if is show
			mgr = self.GetMGR()
			if mgr.GetPane("editor").IsShown():
				self.LinkMGR()

	def EnableAbstractionButton(self):
		"""Enable DAM and UAM button depending of the abstraction level"""
		### update text filed
		level = self.spin.GetValue()

		### update doward and upward button
		tb = self.GetToolBar()
		flag = level != 0
		tb.EnableTool(self.toggle_list[4], flag)
		tb.EnableTool(self.toggle_list[5], flag)

	def OnDeleteRecentFiles(self, event):
		"""Delete the recent files list"""

		# update openFileList variable
		self.openFileList = [""] * NB_OPENED_FILE  # type: ignore # noqa: F821

		# update config file
		self.cfg.Write("openFileList", str(eval("self.openFileList")))
		self.cfg.Flush()

	def OnCreatePerspective(self, event):
		"""Create a new perspective and add it to the perspective menu."""

		dlg = wx.TextEntryDialog(
			self,
			_("Enter a new perspective:"),
			_("Perspective Manager"),
			_("Perspective %d") % (len(self.perspectives)),
		)
		if dlg.ShowModal() == wx.ID_OK:
			txt = dlg.GetValue()

			if len(self.perspectives) == 0:
				self.perspectivesmenu.AppendSeparator()

			ID = wx.NewIdRef()
			self.perspectivesmenu.Append(ID, txt)
			self.perspectives[txt] = self._mgr.SavePerspective()

			### Disable the delete function
			self.perspectivesmenu.FindItemById(Menu.ID_DELETE_PERSPECTIVE).Enable(True)

			### Bind right away to make activable the perspective without restart DEVSimPy
			self.Bind(wx.EVT_MENU, self.OnRestorePerspective, id=ID)

			NotificationMessage(
				_("Information"), _("%s has been added!") % txt, parent=self, timeout=5
			)

		dlg.Destroy()

	def OnRestorePerspective(self, event):
		"""Restore a perspective from the perspective menu."""

		id = event.GetId()
		item = self.GetMenuBar().FindItemById(id)

		### __mgr
		mgr = self.GetMGR()
		mgr.LoadPerspective(self.perspectives[item.GetItemLabelText()])

		mgr.GetPane("editor").Show(True)

		self.LinkMGR()

		### update the mgr
		mgr.Update()

	def OnDeletePerspective(self, event):
		"""Delete all perspectives from the perspective menu and update the config file."""

		# delete all path items
		L = list(self.perspectivesmenu.GetMenuItems())
		for item in L[4:]:
			self.perspectivesmenu.Remove(item)

		# update config file
		self.perspectives = {_("Default Startup"): self._mgr.SavePerspective()}
		self.cfg.Write("perspectives", str(eval("self.perspectives")))
		self.cfg.Flush()

		### Disable the delete function
		self.perspectivesmenu.FindItemById(Menu.ID_DELETE_PERSPECTIVE).Enable(False)

		NotificationMessage(
			_("Information"), _("All perspectives have been deleted!"), parent=self, timeout=5
		)

	###
	def OnDragInit(self, event):
		"""Initialize the drag operation."""

		# version avec arbre
		item = event.GetItem()
		tree = event.GetEventObject()

		### in posix-based we drag only item (in window is automatic)
		platform_sys = os.name
		flag = True
		if platform_sys == "posix":
			flag = tree.IsSelected(item)

		# Dnd uniquement sur les derniers fils de l'arbre
		if not tree.ItemHasChildren(item) and flag:
			text = tree.GetItemData(event.GetItem())
			try:
				tdo = wx.TextDataObject(text)
				tds = wx.DropSource(tree)
				tds.SetData(tdo)
				tds.DoDragDrop(True)
			except Exception:  
				sys.stderr.write(_("OnDragInit avorting \n"))

	###
	def OnIdle(self, event):
		"""Handle idle events to raise the other window if it exists."""

		if self.otherWin:
			self.otherWin.Raise()
			self.otherWin = None

	###
	def SaveLibraryProfile(self):
		"""Update config file with the librairies opened during the last use of DEVSimPy."""

		### Show is in position 3 on Menu Bar
		show_menu = self.menuBar.GetMenu(3)
		### Control is in position 1
		control_item = show_menu.FindItemByPosition(0)
		### Libraries is in position 2
		libraries_item = control_item.GetSubMenu().FindItemByPosition(2)

		### if Libraries tab is not visible in DEVSimPy (in nb1), don't save the configuration of libraries
		if libraries_item.IsChecked():
			# save in config file the opened last library directory
			L = self.tree.GetItemChildren(self.tree.root)
			self.cfg.Write(
				"ChargedDomainList",
				str([k for k in self.tree.ItemDico if self.tree.ItemDico[k] in L]),
			)
			self.cfg.Flush()

	def SavePerspectiveProfile(self):
		"""Update the config file with the profile that are enabled during the last use of DEVSimPy"""
		# save in config file the last activated perspective
		self.cfg.Write("perspectives", str(self.perspectives))
		self.cfg.Flush()

	@staticmethod
	def SanitizeLayoutPerspective(layout):
		"""Return a layout string with the center pane geometry normalized."""
		if not layout:
			return layout
		segments = layout.split("|")
		for index, segment in enumerate(segments):
			if segment.startswith("name=nb2;"):
				segment = re.sub(r"\blayer=\d+", "layer=0", segment)
				segment = re.sub(r"\brow=\d+", "row=0", segment)
				segment = re.sub(r"\bpos=\d+", "pos=0", segment)
				segments[index] = segment
				break
		return "|".join(segments)

	def RestoreLayoutProfile(self):
		"""Restore the docking layout and open views saved at last exit.

		Returns True when a saved layout was applied.
		"""
		try:
			layout = self.cfg.Read("layout") if self.cfg.Exists("layout") else ""
		except Exception:
			layout = ""
		if not layout:
			return False
		layout = self.SanitizeLayoutPerspective(layout)
		try:
			restored = self._mgr.LoadPerspective(layout)
		except Exception:
			return False
		if not restored:
			return False
		self._mgr.Update()
		return True

	def SaveLayoutProfile(self):
		"""Persist the current docking layout and open views."""
		try:
			layout = self.SanitizeLayoutPerspective(self._mgr.SavePerspective())
			self.cfg.Write("layout", layout)
			self.cfg.Flush()
		except Exception as error:
			sys.stderr.write(f"Unable to save layout: {error}\n")

	def SyncViewMenuChecks(self):
		"""Align Show menu check marks with the restored pane visibility."""
		menu_bar = self.GetMenuBar()
		if menu_bar is None or not hasattr(self, "_mgr"):
			return
		panes = {
			Menu.ID_SHOW_SHELL: "shell",
			Menu.ID_SHOW_EDITOR: "editor",
			Menu.ID_SHOW_AI_AGENT: "ai_agent",
		}
		for item_id, pane_name in panes.items():
			item = menu_bar.FindItemById(item_id)
			if item is None:
				continue
			try:
				shown = bool(self._mgr.GetPane(pane_name).IsShown())
			except Exception:  # noqa: S112
				continue
			item.Check(shown)

	def SaveUserSettings(self):
		"""Save the specific builtin variable into the config file"""
		self.cfg.Write("settings", str(eval("self.GetCurrentUserSetting()")))
		self.cfg.Flush()

	def SavePosition(self):
		self.cfg.Write("last_position", str(self.GetPosition()))
		self.cfg.Flush()

	def SaveSize(self):
		self.cfg.Write("last_size", str(self.GetSize()))
		self.cfg.Flush()

	###
	def OnQuit(self, event):
		"""Start the normal frame-close flow from the Quit menu command."""
		if not self.Close():
			sys.stdout.write(_("DEVSimPy: quit cancelled (see the page closing dialog).\n"))

	def OnCloseWindow(self, event):
		"""Close icon has been pressed. Closing DEVSimPy."""

		exit = False
		### for all pages, we invoke their OnClosePage function
		for i in range(self.nb2.GetPageCount()):
			try:
				### select the first page
				self.nb2.SetSelection(0)
			except Exception:  # noqa: S110
				pass
			if not self.nb2.OnClosePage(event):
				exit = True
				break

		if exit:
			event.Veto()
			return

		if not exit:
			### Save process
			self.SaveLibraryProfile()
			self.SavePerspectiveProfile()
			self.SaveLayoutProfile()
			self.SaveUserSettings()
			self.SavePosition()
			self.SaveSize()
			if hasattr(self, "_mgr"):
				self._mgr.UnInit()
				del self._mgr

		if GUI_FLAG:  # type: ignore  # noqa: F821
			sys.stdout.write(_("DEVSimPy closed!"))

		event.Skip()

	def OnSpin(self, event):
		"""Spin button has been invoked (on the toolbar of the main windows or detached frame)."""

		### spin control object
		spin = event.GetEventObject()

		### get toolbar dynamically from frame
		tb = spin.GetParent()

		### main frame of spin control
		frame = tb.GetTopLevelParent()

		is_detached_frame = isinstance(frame, DetachedFrame)
		parent_frame_is_canvas = isinstance(frame.GetParent(), Container.ShapeCanvas)

		### update text filed
		level = spin.GetValue()

		### update doward and upward button
		tb.EnableTool(self.toggle_list[4], level != 0)
		tb.EnableTool(self.toggle_list[5], level != 0)

		### list of spin control to update
		L = [tb]
		### if spin control coming from DetachedFrame of notebooktab
		if parent_frame_is_canvas:
			L.append(self.GetToolBar())

		### text control object from its unique id
		for obj in L:
			s = obj.FindControl(self.toggle_list[3])
			if s:
				s.SetValue(level)

		### update diagram
		### currentPage is given by the client data embeded in the save item on tool bar (which is the same of spin ;-))
		if is_detached_frame and parent_frame_is_canvas:
			L = [tb.GetToolClientData(wx.ID_SAVE), self.nb2.GetCurrentPage()]
		else:
			if is_detached_frame:
				L = [tb.GetToolClientData(wx.ID_SAVE)]
			else:
				L = [self.nb2.GetCurrentPage()]

		for canvas in L:
			canvas.LoadDiagram(level)

	################################################################################ Abstraction hierarchy
	###
	def OnUpWard(self, event):
		"""Upward button has been pressed. Open the UAM frame for the current level."""

		### toolbar object
		tb = event.GetEventObject()

		### main frame of spin control
		frame = tb.GetTopLevelParent()

		is_detached_frame = isinstance(frame, DetachedFrame)

		### canvas
		if is_detached_frame:
			canvas = tb.GetToolClientData(wx.ID_SAVE)
		else:
			canvas = self.nb2.GetCurrentPage()

		### diagram
		dia = canvas.GetDiagram()

		### current level
		cl = dia.current_level

		### Editor frame
		frame = GetEditor(canvas, -1, "UAM%d" % cl)  # noqa: UP031
		frame.AddEditPage("UAM%d" % cl, canvas.UAM[cl])  # noqa: UP031
		frame.SetPosition((100, 100))
		frame.Show()

	###
	def OnDownWard(self, event):
		"""Downward button has been pressed. Open the DAM frame for the current level."""

		### toolbar object
		tb = event.GetEventObject()

		### main frame of spin control
		frame = tb.GetTopLevelParent()

		is_detached_frame = isinstance(frame, DetachedFrame)

		### canvas
		if is_detached_frame:
			canvas = tb.GetToolClientData(wx.ID_SAVE)
		else:
			canvas = self.nb2.GetCurrentPage()

		### diagram
		dia = canvas.GetDiagram()

		### current level
		cl = dia.current_level

		### Editor frame
		frame = GetEditor(canvas, -1, "DAM%d" % cl)  # noqa: UP031
		frame.AddEditPage("DAM%d" % cl, canvas.DAM[cl])  # noqa: UP031
		frame.SetPosition((100, 100))
		frame.Show()

	########################################################################################

	###
	def OnZoom(self, event):
		"""Zoom in icon has been pressed. Zoom in the current diagram."""
		obj = event.GetEventObject()

		if isinstance(obj, wx.ToolBar):
			currentPage = (
				obj.GetToolClientData(event.GetId())
				if isinstance(obj.GetTopLevelParent(), DetachedFrame)
				else self.nb2.GetCurrentPage()
			)
		else:
			currentPage = self.nb2.GetCurrentPage()

		currentPage.scalex = max(currentPage.scalex + 0.05, 0.3)
		currentPage.scaley = max(currentPage.scaley + 0.05, 0.3)
		currentPage.Refresh()

		self.statusbar.SetStatusText(_("Zoom In"))

	###
	def OnUnZoom(self, event):
		"""Zoom out icon has been pressed. Zoom out the current diagram."""
		obj = event.GetEventObject()

		if isinstance(obj, wx.ToolBar):
			currentPage = (
				obj.GetToolClientData(event.GetId())
				if isinstance(obj.GetTopLevelParent(), DetachedFrame)
				else self.nb2.GetCurrentPage()
			)
		else:
			currentPage = self.nb2.GetCurrentPage()

		currentPage.scalex = currentPage.scalex - 0.05
		currentPage.scaley = currentPage.scaley - 0.05
		currentPage.Refresh()

		self.statusbar.SetStatusText(_("Zoom Out"))

	###
	def AnnuleZoom(self, event):
		"""Reset zoom icon has been pressed. Reset the current diagram to its original size."""
		obj = event.GetEventObject()

		if isinstance(obj, wx.ToolBar):
			currentPage = (
				obj.GetToolClientData(event.GetId())
				if isinstance(obj.GetTopLevelParent(), DetachedFrame)
				else self.nb2.GetCurrentPage()
			)
		else:
			currentPage = self.nb2.GetCurrentPage()

		currentPage.scalex = 1.0
		currentPage.scaley = 1.0
		currentPage.Refresh()

		self.statusbar.SetStatusText(_("No Zoom"))

	###
	def OnNew(self, event):
		"""New diagram has been invocked."""
		self.nb2.AddEditPage("Diagram%d" % Container.ShapeCanvas.ID)  # noqa: UP031
		return self.nb2.GetCurrentPage()

	###
	def OnNewModel(self, event):
		"""Open the model generator wizard for the current diagram."""

		nb2 = self.GetDiagramNotebook()
		selection = nb2.GetSelection()
		if selection == wx.NOT_FOUND:
			return
		canvas = nb2.GetPage(selection)
		if isinstance(canvas, Container.ShapeCanvas):
			canvas.OnNewModel(event)

	###
	def OnOpenFile(self, event):
		"""Open file button has been pressed."""

		wcd = _("DEVSimPy files (*.dsp)|*.dsp|YAML files (*.yaml)|*.yaml|All files (*)|*")
		home = (
			self.home or os.getenv("USERPROFILE") or os.getenv("HOME") or DEVSIMPY_PACKAGE_PATH # type: ignore  # noqa: F821
			if self.openFileList == [""] * NB_OPENED_FILE # type: ignore  # noqa: F821
			else self.home or os.path.dirname(self.openFileList[0])
		) 

		open_dlg = wx.FileDialog(
			self,
			message=_("Choose a file"),
			defaultDir=home,
			defaultFile="",
			wildcard=wcd,
			style=wx.OPEN | wx.MULTIPLE | wx.CHANGE_DIR,
		)

		### path,diagram dictionary
		new_paths = {}

		# get the new path from open file dialogue
		if open_dlg.ShowModal() == wx.ID_OK:
			### for selected paths
			for path in [p for p in open_dlg.GetPaths() if p.endswith((".dsp", ".yaml"))]:
				diagram = Container.Diagram()
				# diagram.last_name_saved = path

				### adding path with assocaited diagram
				new_paths[os.path.normpath(path)] = diagram

				self.home = os.path.dirname(path)

			open_dlg.Destroy()

		# load the new_path file with ConnectionThread function
		if new_paths != {}:
			for path, diagram in list(new_paths.items()):
				fileName = os.path.basename(path)
				open_file_result = diagram.LoadFile(path)

				if isinstance(open_file_result, Exception):
					wx.MessageBox(
						_("Error opening %s: %s") % (fileName, open_file_result),
						"Error",
						wx.OK | wx.ICON_ERROR,
					)
				else:
					self.nb2.AddEditPage(os.path.splitext(fileName)[0], diagram)

					# ajout dans la liste des derniers fichiers ouverts (avec gestion de la suppression du dernier inseré)
					if path not in self.openFileList:
						self.openFileList.insert(0, path)
						del self.openFileList[-1]
						self.cfg.Write("openFileList", str(eval("self.openFileList")))
						self.cfg.Flush()

			self.EnableAbstractionButton()

			### link Editor panel with the diagram if is show
			mgr = self.GetMGR()
			if mgr.GetPane("editor").IsShown():
				self.LinkMGR()

	###
	def OnPrint(self, event):
		"""Print current diagram."""
		self.nb2.print_canvas = self.nb2.GetCurrentPage()
		self.nb2.print_size = self.nb2.GetSize()

		if self.nb2.PrintButton(event):
			NotificationMessage(
				_("Information"), _("Print has been well done"), parent=self, timeout=5
			)
		else:
			NotificationMessage(
				_("Error"),
				_("Print not possible!\n Check the trace in background for more informations."),
				parent=self,
				flag=wx.ICON_ERROR,
				timeout=5,
			)

	###
	def OnPrintPreview(self, event):
		"""Print preview of current diagram."""
		self.nb2.print_canvas = self.nb2.GetCurrentPage()
		self.nb2.print_size = self.nb2.GetSize()

		if self.nb2.PrintPreview(event):
			NotificationMessage(
				_("Information"), _("Print has been well done"), parent=self, timeout=5
			)
		else:
			NotificationMessage(
				_("Error"),
				_("Print not possible!\n Check the trace in background for more informations."),
				parent=self,
				flag=wx.ICON_ERROR,
				timeout=5,
			)

	###

	###
	def OnScreenCapture(self, event):
		"""Print preview of current diagram."""

		### gi is in the pyobject package
		try:
			import gi  # type: ignore

			package_installed = True
		except ImportError:
			package = "pygobject"
			package_installed = install(package)

		if package_installed:
			try:
				import gi  # type: ignore

				gi.require_version("Gdk", "3.0")
				import gi.repository.Gdk as gdk  # type: ignore

				currentPage = self.nb2.GetCurrentPage()
				currentPage.deselect()
				diagram = currentPage.GetDiagram()

				last_name_saved = getattr(
					diagram, "last_name_saved", os.path.join(DEVSIMPY_PACKAGE_PATH, "screenshot.png") # type: ignore  # noqa: F821
				)  

				### options building
				wcd = _("PNG files (*.png)|*.png|All files (*)|*)")
				home = (
					self.home or os.path.dirname(last_name_saved) or DEVSIMPY_PACKAGE_PATH # type: ignore  # noqa: F821
					if self.openFileList == [""] * NB_OPENED_FILE # type: ignore  # noqa: F821
					else self.home or os.path.dirname(self.openFileList[0])
				) 
				save_dlg = wx.FileDialog(
					self,
					message=_("Save file as..."),
					defaultDir=home,
					defaultFile=os.path.basename(last_name_saved),
					wildcard=wcd,
					style=wx.SAVE | wx.OVERWRITE_PROMPT,
				)

				if save_dlg.ShowModal() == wx.ID_OK:
					save_dlg.Destroy()

					### wait to avoid the message box that appear when a png already existe and ask to replace it !
					time.sleep(2)

					### screenshot for the whole window w
					w = gdk.get_default_root_window()
					pb = gdk.pixbuf_get_from_window(w, 0, 0, w.get_width(), w.get_height())
					### saving
					if pb != None:
						path = os.path.normpath(save_dlg.GetPath())
						ext = os.path.splitext(path)[-1][1:]
						pb.savev(path, ext, ["quality"], ["100"])

						NotificationMessage(
							_("Information"),
							_("Screenshot saved in %s.") % path,
							parent=self,
							timeout=5,
						)
					else:
						NotificationMessage(
							_("Error"),
							_(
								"Unable to get the screenshot. \n Check the trace in background for more informations."
							),
							parent=self,
							flag=wx.ICON_ERROR,
							timeout=5,
						)
			except (ValueError, ImportError):
				# Gdk not available on Windows; skip screen capture feature
				pass


	###
	def GetUndoRedoCanvas(self, event=None):
		"""Return the canvas on which the undo/redo operation must be applied.

		@event : optional event coming from the main window or a detached frame toolbar
		@return: the ShapeCanvas instance (None when no canvas can be found)
		"""
		### event coming from a toolbar (main window or detached frame)
		if event is not None:
			try:
				obj = event.GetEventObject()
				if isinstance(obj, wx.ToolBar) and isinstance(obj.GetParent(), DetachedFrame):
					canvas = obj.GetToolClientData(event.GetId())
					if canvas is not None:
						return canvas
			except Exception:  # noqa: S110
				pass

		### active detached frame, if any
		try:
			focused = wx.Window.FindFocus()
			frame = focused.GetTopLevelParent() if focused is not None else None
			if isinstance(frame, DetachedFrame):
				return frame.canvas
		except Exception:  # noqa: S110
			pass

		return self.nb2.GetCurrentPage()

	###
	def OnUndo(self, event):
		"""Undo the last operation of the current diagram."""
		canvas = self.GetUndoRedoCanvas(event)
		if canvas is not None:
			canvas.ApplyUndo()

	def OnRedo(self, event):
		"""Redo the last undone operation of the current diagram."""
		canvas = self.GetUndoRedoCanvas(event)
		if canvas is not None:
			canvas.ApplyRedo()

	###
	def OnSaveFile(self, event):
		"""Save file button has been pressed."""

		# obj = event.GetEventObject()

		currentPage = self.nb2.GetCurrentPage()

		### deselect all model to initialize select attribut for all models
		currentPage.deselect()

		diagram = currentPage.GetDiagram()

		### diagram preparation
		diagram.modify = False

		### save cmd file consists to export it
		if getattr(diagram, "last_name_saved", False):
			if not os.path.isabs(diagram.last_name_saved):
				diagram.last_name_saved = str(Path(diagram.last_name_saved).resolve())

			if Container.Diagram.SaveFile(diagram, diagram.last_name_saved):
				# Refresh canvas
				currentPage.Refresh()

				### enable save button on status bar
				tb = self.GetToolBar()
				tb.EnableTool(Menu.ID_SAVE, diagram.modify)

				### update the txt of the notebook tab (remove *that indicate that the file was modified)
				self.nb2.SetPageText(
					self.nb2.GetSelection(),
					"{}".format(self.nb2.GetPageText(self.nb2.GetSelection()).replace("*", "")),
				)

			else:
				wx.MessageBox(_("Error saving file."), _("Error"), wx.OK | wx.ICON_ERROR)
		else:
			self.OnSaveAsFile(event)

	###
	def OnSaveAsFile(self, event):
		"""Save file menu as has been selected."""
		return self.SaveDiagramAs(event=event)

	def SaveDiagramAs(self, event=None, path=None, notify=True):
		"""Save the active diagram under a new name.

		When *path* is given, the file dialog is skipped and the diagram is
		saved at the resolved path (defaulting to the ``.dsp`` extension).
		Otherwise the standard Save As dialog is displayed. Returns the saved
		path on success or ``None`` when cancelled or when saving fails.
		"""

		currentPage = self.nb2.GetCurrentPage()

		### deselect all model to initialize select attribut for all models
		currentPage.deselect()

		diagram = copy.deepcopy(currentPage.GetDiagram())

		if path is None:
			### options building
			msg = "DEVSimPy files (*.dsp)|*.dsp|"
			if YAML_IMPORT:  # type: ignore  # noqa: F821
				msg += "YAML files (*.yaml)|*.yaml|"
			msg += "JSON files (*.json)|*.json|"
			msg += "XML files (*.xml)|*.xml|All files (*)|*)"

			wcd = _(msg)

			home = self.home or os.path.dirname(diagram.last_name_saved)

			if not home:
				if self.openFileList == [""] * NB_OPENED_FILE:  # type: ignore  # noqa: F821
					home = DEVSIMPY_PACKAGE_PATH  # type: ignore  # noqa: F821
				else:
					home = self.home or os.path.dirname(self.openFileList[0])

			save_dlg = wx.FileDialog(
				self,
				message=_("Save file as..."),
				defaultDir=home,
				defaultFile=os.path.basename(diagram.last_name_saved),
				wildcard=wcd,
				style=wx.SAVE | wx.OVERWRITE_PROMPT,
			)

			if save_dlg.ShowModal() != wx.ID_OK:
				save_dlg.Destroy()
				return None

			path = os.path.normpath(save_dlg.GetPath())
			ext = os.path.splitext(path)[-1]
			file_name = save_dlg.GetFilename()
			wcd_i = save_dlg.GetFilterIndex()
			save_dlg.Destroy()

			### add extention depending on the wcd (default .dsp)
			if ext == "":
				if wcd_i == 0:
					path = f"{path}.dsp"
				elif YAML_IMPORT:  # type: ignore  # noqa: F821
					if wcd_i == 1:
						path = f"{path}.yaml"
					elif wcd_i == 2:
						path = f"{path}.json"
					elif wcd_i == 3:
						path = f"{path}.xml"
				elif wcd_i == 1:
					path = f"{path}.json"
				elif wcd_i == 2:
					path = f"{path}.xml"
		else:
			raw_path = str(path).strip()
			if not raw_path:
				return None

			raw_path = os.path.expanduser(raw_path)
			if not os.path.isabs(raw_path):
				base = ""
				if getattr(diagram, "last_name_saved", ""):
					base = os.path.dirname(
						os.path.abspath(diagram.last_name_saved)
					)
				if not base:
					base = self.home or os.getcwd()
				raw_path = os.path.join(base, raw_path)

			path = os.path.normpath(os.path.abspath(raw_path))
			if not os.path.splitext(path)[1]:
				path = f"{path}.dsp"
			file_name = os.path.basename(path)

		### diagram preparation
		label = os.path.splitext(file_name)[0]
		diagram.LoadConstants(label)
		last_name_saved = diagram.last_name_saved
		diagram.last_name_saved = path
		diagram.modify = False

		### save in a new file
		if Container.Diagram.SaveFile(diagram, path):
			if event is not None:
				### if OnSaveAs invocked from DetahcedFrame, we update the title
				df = self.GetWindowByEvent(event)
				if isinstance(df, DetachedFrame):
					df.SetTitle(label)

			if last_name_saved == "":
				self.nb2.SetPageText(self.nb2.GetSelection(), label)
				currentPage.SetDiagram(diagram)
			else:
				self.nb2.AddEditPage(label, diagram)

			### enable save button on status bar
			tb = self.GetToolBar()
			if tb is not None:
				tb.EnableTool(Menu.ID_SAVE, diagram.modify)
			return path

		if notify:
			wx.MessageBox(_("Error saving file."), _("Error"), wx.OK | wx.ICON_ERROR)
		return None

	def OnImportXMLSES(self, event):

		wcd = _(
			"XML SES files (*.xmlsestree)|*.xmlsestree|XML SES files (*.sestree)|*.sestree|All files (*)|*"
		)
		home = (
			os.getenv("USERPROFILE") or os.getenv("HOME") or DEVSIMPY_PACKAGE_PATH # type: ignore  # noqa: F821
			if self.openFileList == [""] * NB_OPENED_FILE # type: ignore  # noqa: F821
			else os.path.dirname(self.openFileList[0])
		)  
		open_dlg = wx.FileDialog(
			self,
			message=_("Choose a file"),
			defaultDir=home,
			defaultFile="",
			wildcard=wcd,
			style=wx.OPEN | wx.MULTIPLE | wx.CHANGE_DIR,
		)

		### path,diagram dictionary
		# new_paths = {}

		### get the new path from open file dialogue
		if open_dlg.ShowModal() == wx.ID_OK:
			### for selected paths
			for path in open_dlg.GetPaths():
				fileName = os.path.basename(path)
				self.nb2.AddEditPage(os.path.splitext(fileName)[0])
				actuel = self.nb2.GetSelection()
				canvas = self.nb2.GetPage(actuel)

				### if error whenimporting, we inform the user and we delete the tab of the notebook
				if not getDiagramFromXMLSES(fileName, canvas):
					wx.MessageBox(_("Error importing %s") % (fileName))
					self.nb2.DeletePage(actuel)
				else:
					wx.MessageBox(
						_("%s file imported!") % str(fileName),
						_("Info"),
						wx.OK | wx.ICON_INFORMATION,
					)

	###
	def OnExportRest(self, event):
		"""Export YAML file to the 'uplaod' directory of a REST server."""

		self.OnSaveFile(event)

		obj = event.GetEventObject()

		if isinstance(obj, wx.ToolBar) and isinstance(obj.GetParent(), DetachedFrame):
			currentPage = obj.GetToolClientData(event.GetId())
		else:
			currentPage = self.nb2.GetCurrentPage()

		### deselect all model to initialize select attribut for all models
		currentPage.deselect()

		diagram = currentPage.GetDiagram()

		### lauch the diag
		path = diagram.last_name_saved
		frame = YAMLExportGUI(self, -1, _("YAML Export"), path=path)
		frame.Show(True)

	###
	def OnExportStandalone(self, event):
		"""Export a Zip file to that can be used to simulate a yaml file in a no-gui and standalone mode.
		The zip file contains all of the files needed to make a standalone version of devsimpy-nogui.
		It embedded also the yaml version of the current diagram in order to be able to stimulate him.
		"""

		obj = event.GetEventObject()

		if isinstance(obj, wx.ToolBar) and isinstance(obj.GetParent(), DetachedFrame):
			currentPage = obj.GetToolClientData(event.GetId())
		else:
			currentPage = self.nb2.GetCurrentPage()

		### deselect all model to initialize select attribut for all models
		currentPage.deselect()

		diagram = currentPage.GetDiagram()

		if diagram.last_name_saved == "":
			self.OnSaveFile(event)
			### to have a new updated last_name_saved
			diagram = currentPage.GetDiagram()

		### temp path to save the dsp as a yaml
		temp_yaml_path = os.path.join(
			os.path.realpath(gettempdir()),
			os.path.basename(diagram.last_name_saved).replace(".dsp", ".yaml"),
		)

		### try to save the current diagram into a temp yaml file and launch the diag for the standalone exportation
		if Container.Diagram.SaveFile(diagram, temp_yaml_path):
			frame = StandaloneGUI(None, -1, _("Standalone Settings"), yaml=temp_yaml_path)
			frame.Show(True)
		else:
			sys.stdout.write(_("An error occurred during the saving as yaml file."))

	###
	def OnImport(self, event):
		"""Import DEVSimPy library from Domain directory."""

		# dialog pour l'importation de lib DEVSimPy (dans Domain) et le local
		dlg = ImportLibrary(
			self,
			wx.NewIdRef(),
			_("New/Import Library"),
			size=(550, 400),
			style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
		)

		if dlg.ShowModal() == wx.ID_OK:
			num = dlg._cb.GetItemCount()
			for index in range(num):
				label = dlg._cb.GetItemText(index)

				### met a jour le dico des elements selectionnes
				if dlg._cb.IsChecked(index) and label not in dlg._selectedItem:
					dlg._selectedItem.update({str(label): index})
				elif not dlg._cb.IsChecked(index) and label in dlg._selectedItem:
					del dlg._selectedItem[str(label)]

			for s in dlg._selectedItem:
				absdName = str(os.path.join(DOMAIN_PATH, s)) if s not in dlg._d else str(dlg._d[s])  # type: ignore  # noqa: F821
				progress_dlg = wx.ProgressDialog(
					_("Importing library"),
					_("Loading %s ...") % s,
					parent=self,
					style=wx.PD_APP_MODAL | wx.PD_ELAPSED_TIME,
				)
				progress_dlg.Pulse()
				wx.SafeYield()  # Allow the GUI to process pending events

				### add correct path to sys.path (always before InsertNewDomain)
				LibraryTree.AddToSysPath(absdName)
				### add NewDomain

				self.tree.InsertNewDomain(
					absdName,
					self.tree.GetRootItem(),
					next(iter(self.tree.GetSubDomain(absdName, self.tree.GetDomainList(absdName)).values())),
				)  

				progress_dlg.Destroy()
				wx.SafeYield()

			self.tree.SortChildren(self.tree.GetRootItem())

			### update the loaded libraries config file
			if len(dlg._selectedItem) > 0:
				self.SaveLibraryProfile()

		dlg.Destroy()

	###
	def OnSearch(self, evt):
		"""Method ofr the serach function."""
		### search field
		search = evt.GetEventObject()

		# text taper par l'utilisateur
		text = search.GetValue()

		if text != "":
			# finded word list
			L = []

			# pour tout les parents qui n'ont pas de fils (bout de branche)
			for item in [
				elem
				for elem in list(self.tree.ItemDico.values())
				if not self.tree.ItemHasChildren(elem)
			]:
				path = self.tree.GetPyData(item)
				dirName = os.path.basename(path)

				### plus propre que la deuxieme solution (a tester dans le temps)
				if dirName.startswith(text):
					L.append(path)

			# masque l'arbre
			self.tree.Hide()

			# Liste des domaines concernes
			if L:
				### on supprime l'ancien searchTree
				for item in self.searchTree.GetItemChildren(self.searchTree.GetRootItem()):
					self.searchTree.RemoveItem(item)

				### uniquify the list
				L = [os.path.dirname(a) for a in L]

				### construction du nouveau
				self.searchTree.Populate(L)

				### effacement des items qui ne correspondent pas
				for item in [
					elem
					for elem in list(copy.copy(self.searchTree.ItemDico).values())
					if not self.searchTree.ItemHasChildren(elem)
				]:
					path = self.searchTree.GetPyData(item)

					### si les path ne commence pas par le text entre par l'utilsiateur, on les supprime
					if not os.path.basename(path).startswith(text):
						self.searchTree.RemoveItem(item)

				self.searchTree.Show()
				nb1 = self.GetControlNotebook()
				libPanel = nb1.GetLibPanel()
				libPanel.GetSizer().Layout()
				self.searchTree.ExpandAll()

			else:
				self.searchTree.Hide()
		else:
			self.searchTree.Hide()
			self.tree.Show()

	###
	def GetDiagramByWindow(self, window):
		"""Method that give the diagram present into the windows"""

		# la fenetre par laquelle a été invoqué l'action peut être principale (wx.App) ou detachée (DetachedFrame)
		if isinstance(window, DetachedFrame):
			return window.GetCanvas().GetDiagram()
		else:
			activePage = window.nb2.GetSelection()
			return window.nb2.GetPage(activePage).GetDiagram()

	###
	def GetWindowByEvent(self, event):
		"""Method that give the window instance from the event"""

		obj = event.GetEventObject()

		# si invocation de l'action depuis une ToolBar
		if isinstance(obj, (wx.ToolBar, wx.Frame)):
			window = obj.GetTopLevelParent()
		# si invocation depuis une Menu (pour le Show dans l'application principale)
		elif isinstance(obj, wx.Menu):
			window = getTopLevelWindow()
		else:
			sys.stdout.write(_("This option has not been implemented yet."))
			return False

		return window

	###
	def OnConstantsLoading(self, event):
		"""Method calling the AddConstants windows."""
		parent = self.GetWindowByEvent(event)
		diagram = self.GetDiagramByWindow(parent)
		diagram.OnAddConstants(event)

	###
	def OnInfoGUI(self, event):
		"""Method calling the PriorityGui."""
		parent = self.GetWindowByEvent(event)
		diagram = self.GetDiagramByWindow(parent)
		diagram.OnInformation(parent)

	###
	def OnPriorityGUI(self, event):
		"""Method calling the PriorityGui."""
		parent = self.GetWindowByEvent(event)
		diagram = self.GetDiagramByWindow(parent)
		diagram.OnPriority(parent)

	###
	def OnCheck(self, event):
		"""Method calling the Check."""
		parent = self.GetWindowByEvent(event)
		diagram = self.GetDiagramByWindow(parent)
		return diagram.OnCheck(event)

	###
	def OnPlugins(self, event):
		"""Method calling the plugins preference GUI."""
		frame = PreferencesGUI(self, _("Preferences Manager"))
		### select the last page which is the plugins config page (unstable because depends on the page oreder)
		frame.pref.SetSelection(frame.pref.GetPageCount() - 1)
		frame.Show()

	###
	def OnSimulation(self, event):
		"""Method calling the simulationGUI."""
		parent = self.GetWindowByEvent(event)
		diagram = self.GetDiagramByWindow(parent)
		return diagram.OnSimulation(event)

	def GetSnapshotSearchDirs(self):
		"""Return the directories scanned for suspended simulations."""

		directories = {os.getcwd()}
		for path in getattr(self, "openFileList", []):
			if path:
				directories.add(os.path.dirname(os.path.normpath(path)))
		return sorted(directories)

	def FindOpenDiagram(self, project_path):
		"""Return the open diagram whose file is *project_path* (or None)."""

		target = os.path.normcase(os.path.normpath(project_path))
		for index in range(self.nb2.GetPageCount()):
			page = self.nb2.GetPage(index)
			path = getattr(page, "last_name_saved", "")
			if path and os.path.normcase(os.path.normpath(path)) == target:
				return page
		return None

	def OnRestoreSuspendedSimulation(self, event):
		"""Restore a suspended simulation chosen by the user."""

		snapshots = discover_snapshots(self.GetSnapshotSearchDirs())
		if not snapshots:
			wx.MessageBox(
				_("No suspended simulation was found."),
				_("Suspended Simulation"),
				wx.OK | wx.ICON_INFORMATION,
			)
			return

		if len(snapshots) == 1:
			selected = snapshots[0]
		else:
			labels = [os.path.basename(path) for path in snapshots]
			dial = wx.SingleChoiceDialog(
				self,
				_("Select the suspended simulation to restore:"),
				_("Suspended Simulation"),
				labels,
			)
			if dial.ShowModal() != wx.ID_OK:
				dial.Destroy()
				return
			selected = snapshots[dial.GetSelection()]
			dial.Destroy()

		self.RestoreSuspendedSimulation(selected)

	def OnDeleteSuspendedSimulation(self, event):
		"""Delete suspended-simulation snapshots."""

		snapshots = discover_snapshots(self.GetSnapshotSearchDirs())
		if not snapshots:
			wx.MessageBox(
				_("No suspended simulation was found."),
				_("Suspended Simulation"),
				wx.OK | wx.ICON_INFORMATION,
			)
			return

		labels = [os.path.basename(path) for path in snapshots]
		dial = wx.MultiChoiceDialog(
			self,
			_("Select the suspended simulation(s) to delete:"),
			_("Suspended Simulation"),
			labels,
		)
		if dial.ShowModal() != wx.ID_OK:
			dial.Destroy()
			return
		selections = dial.GetSelections()
		dial.Destroy()
		for index in selections:
			delete_snapshot(snapshots[index])

		wx.MessageBox(
			_("Suspended simulation snapshot(s) deleted."),
			_("Suspended Simulation"),
			wx.OK | wx.ICON_INFORMATION,
		)

	def CheckSuspendedSimulations(self):
		"""Prompt for suspended simulations when the application starts."""

		snapshots = discover_snapshots(self.GetSnapshotSearchDirs())
		if not snapshots:
			return

		if len(snapshots) == 1:
			label = os.path.basename(snapshots[0])
			dial = wx.MessageDialog(
				self,
				_(
					"A suspended simulation was found for '%s'.\n\n"
					"Do you want to restore it?"
				)
				% label,
				_("Suspended Simulation"),
				wx.YES_NO | wx.YES_DEFAULT | wx.ICON_QUESTION,
			)
			answer = dial.ShowModal()
			dial.Destroy()
			if answer == wx.ID_YES:
				self.RestoreSuspendedSimulation(snapshots[0])
		else:
			labels = [os.path.basename(path) for path in snapshots]
			dial = wx.SingleChoiceDialog(
				self,
				_("Suspended simulations were found. Select one to restore:"),
				_("Suspended Simulation"),
				labels,
			)
			if dial.ShowModal() == wx.ID_OK:
				self.RestoreSuspendedSimulation(snapshots[dial.GetSelection()])
			dial.Destroy()

	def RestoreSuspendedSimulation(self, project_path):
		"""Open *project_path* and resume its suspended simulation."""

		import SimulationGUI

		try:
			snapshot = load_snapshot_for(project_path)
		except Exception as error:
			wx.MessageBox(
				_("Unable to load the suspended simulation:\n%s") % error,
				_("Suspended Simulation"),
				wx.OK | wx.ICON_ERROR,
			)
			return False

		diagram = self.FindOpenDiagram(project_path)
		if diagram is None:
			diagram = Container.Diagram()
			result = diagram.LoadFile(project_path)
			if isinstance(result, Exception):
				wx.MessageBox(
					_("Unable to open %s:\n%s") % (project_path, result),
					_("Suspended Simulation"),
					wx.OK | wx.ICON_ERROR,
				)
				return False
			self.nb2.AddEditPage(
				os.path.splitext(os.path.basename(project_path))[0], diagram
			)
			self.EnableAbstractionButton()

		### be explicit when the active kernel cannot restore the exact state
		if snapshot.get("mode") != "exact":
			wx.MessageBox(
				_(
					"The %s kernel cannot restore the exact state of the model.\n"
					"The simulation will restart from the beginning with the "
					"saved settings."
				)
				% snapshot.get("kernel", "selected"),
				_("Suspended Simulation"),
				wx.OK | wx.ICON_INFORMATION,
			)

		### rebuild a fresh model so that the snapshot is applied to clean instances
		diagram.label = os.path.splitext(os.path.basename(project_path))[0]
		diagram.Clean()
		master = Container.Diagram.makeDEVSInstance(diagram)
		if not master or isinstance(master, str):
			wx.MessageBox(
				_("Unable to build the model of the suspended simulation."),
				_("Suspended Simulation"),
				wx.OK | wx.ICON_ERROR,
			)
			return False

		frame = SimulationGUI.SimulationDialog(
			self,
			wx.NewIdRef(),
			_(" %s Simulator") % diagram.label,
		)
		frame.SetMaster(master)
		frame.SetSnapshotTarget(project_path)
		frame.SetResumeSnapshot(snapshot)
		frame.Show()

		### start the simulation once the frame is shown
		wx.CallAfter(frame.OnOk, None)
		return True

	def OnLoadDiagram(self):
		### load .dsp or empty on empty diagram
		if len(sys.argv) >= 2:
			for arg in sys.argv[1:]:
				if os.path.exists(arg):
					if arg.endswith((".dsp", ".yaml")):
						diagram = Container.Diagram()
						# diagram.last_name_saved = arg
						name = os.path.basename(arg)
						diagram.label = name
						if not isinstance(diagram.LoadFile(arg), Exception):
							self.nb2.AddEditPage(os.path.splitext(name)[0], diagram)
							self.StartSimulationGUIWin(arg, [diagram])

				### want to open all dsp or yaml in directory
				elif arg.endswith(("*.dsp", "*.yaml")):
					path = os.path.realpath(os.path.dirname(arg))
					allowed_roots = (
						os.path.realpath(os.getcwd()),
						os.path.realpath(os.path.expanduser("~")),
					)
					allowed = False
					for allowed_root in allowed_roots:
						try:
							if os.path.commonpath([path, allowed_root]) == allowed_root:
								allowed = True
								break
						except ValueError:
							continue
					if not allowed:
						continue

					escaped_path = glob.escape(path)
					if arg.endswith("*.dsp"):
						files = glob.glob(
							os.path.join(escaped_path, "**", "*.dsp"), recursive=True
						)
					else:
						files = glob.glob(
							os.path.join(escaped_path, "**", "*.yaml"), recursive=True
						)

					L = []
					for f in files:
						diagram = Container.Diagram()
						# diagram.last_name_saved = arg
						name = os.path.basename(f)
						diagram.label = name
						if not isinstance(diagram.LoadFile(f), Exception):
							self.nb2.AddEditPage(os.path.splitext(name)[0], diagram)
							L.append(diagram)

					self.StartSimulationGUIWin(arg, L)

	def StartSimulationGUIWin(self, arg, diagrams):
		"""try to lunch the sim windows if there is int or (ntl, inf, infinity) arg just after the .dsp or yaml."""

		try:
			arg = sys.argv[sys.argv.index(arg) + 1]
		except IndexError:
			pass
		else:
			if arg.isdigit() or arg in ("ntl", "inf", "infinity"):
				import SimulationGUI

				L = []
				for i, diagram in enumerate(diagrams):
					## make DEVS instance from diagram
					master = Container.Diagram.makeDEVSInstance(diagram)
					if not isinstance(master, tuple):
						simFrame = SimulationGUI.SimulationDialog(
							self, wx.NewIdRef(), _(f" {diagram.label} Simulator") # noqa: INT001
						) 
						simFrame.SetMaster(master)

						### center and shit to avoid superposition
						if simFrame:
							_x, _y, dw, dh = wx.ClientDisplayRect()
							w, h = simFrame.GetSize()
							g = 15 * i
							x = dw - w + g
							y = dh - h + g
							simFrame.SetPosition((int(x / 2), int(y / 2)))

							simFrame.SetWindowStyle(wx.DEFAULT_FRAME_STYLE | wx.STAY_ON_TOP)

							if arg.isdigit():
								simFrame.SetNTL(False)
								simFrame.SetTime(arg)
								simFrame.Show()
							elif arg in ("ntl", "inf", "infinity"):
								simFrame.SetNTL(True)
								simFrame.Show()

							L.append(simFrame)

				### try to start a simulation
				try:
					arg = sys.argv[sys.argv.index(arg) + 1]
				except IndexError:
					pass
				else:
					if arg in ("start", "autostart", "go"):
						for sf in L:
							evt = wx.PyCommandEvent(wx.EVT_BUTTON.typeId, sf._btn1.GetId())
							wx.PostEvent(sf._btn1, evt)

		finally:
			### Force to close DEVSimPy
			try:
				arg = sys.argv[-1]
			except IndexError:
				pass
			else:
				if arg in ("close", "quit", "autoquit", "autoclose"):
					self.Close()

	##----------------------------------------------
	# def AdjustTab(self, evt):
	## clic sur simulation
	# if evt.GetSelection() == 2:
	# self.FindWindowByName("splitter").SetSashPosition(350)
	# elif evt.GetSelection() == 1:
	## clic sur property
	# self.FindWindowByName("splitter").SetSashPosition(350)
	## clic sur library
	# else:
	# self.FindWindowByName("splitter").SetSashPosition(350)
	# evt.Skip()

	####
	# def OnShowControl(self, evt):
	# """ Shell view menu has been pressed.
	# """

	# menu = self.GetMenuBar().FindItemById(evt.GetId())
	# if menu.IsChecked():
	# self._mgr.GetPane("nb1").Show()
	# else:
	# self._mgr.GetPane("nb1").Hide()
	# self._mgr.Update()

	###
	def OnShowShell(self, evt):
		"""Shell view menu has been pressed."""

		menu = self.GetMenuBar().FindItemById(evt.GetId())
		mgr = self.GetMGR()
		mgr.GetPane("shell").Show(menu.IsChecked())
		mgr.Update()

	###
	def OnShowAIAgent(self, evt):
		"""AI diagram agent view menu has been pressed."""

		menu = self.GetMenuBar().FindItemById(evt.GetId())
		mgr = self.GetMGR()
		mgr.GetPane("ai_agent").Show(menu.IsChecked())
		mgr.Update()

	###
	def OnShowSimulation(self, evt):
		"""Simulation view menu has been pressed."""

		menu = self.GetMenuBar().FindItemById(evt.GetId())
		nb1 = self.GetControlNotebook()

		if menu.IsChecked():
			mgr = self.GetMGR()
			### Control panel is not hide
			if mgr.GetPane("nb1").IsShown():
				menu.Check(self.OnSimulation(evt))
			else:
				mgr.GetPane("nb1").Show().Left().Layer(0).Row(0).Position(0).BestSize(
					wx.Size(280, -1)
				).MinSize(wx.Size(250, -1))
				mgr.Update()

				### delete both the properties and libraries panels (inserted by default)
				nb1.DeletePage(0)
				nb1.DeletePage(0)

				menu.Check(self.OnSimulation(evt))

		else:
			### delete the libraries panel (inserted by default)
			pos = nb1.GetPageIndex(nb1.GetSimPanel())
			if pos != None:
				nb1.DeletePage(pos)

	###
	def OnShowProperties(self, evt):
		"""Properties view menu has been pressed."""

		menu = self.GetMenuBar().FindItemById(evt.GetId())
		nb1 = self.GetControlNotebook()

		if menu.IsChecked():
			mgr = self.GetMGR()
			### Control panel is not hide
			if mgr.GetPane("nb1").IsShown():
				propPanel = PropPanel(nb1, nb1.labelList[1])

				### Adding page
				nb1.AddPage(propPanel, propPanel.GetName(), imageId=1)

			else:
				self._mgr.GetPane("nb1").Show().Left().Layer(0).Row(0).Position(0).BestSize(
					wx.Size(280, -1)
				).MinSize(wx.Size(250, -1))
				self._mgr.Update()
				### delete the libraries panel (inserted by default)
				pos = nb1.GetPageIndex(nb1.GetLibPanel())
				nb1.DeletePage(pos)

			menu.Check()
		else:
			### position of the properties panel
			pos = nb1.GetPageIndex(nb1.GetPropPanel())
			if pos != None:
				nb1.DeletePage(pos)

	###
	def OnShowLibraries(self, evt):
		"""Libraries view menu has been pressed."""

		menu = self.GetMenuBar().FindItemById(evt.GetId())
		nb1 = self.GetControlNotebook()

		if menu.IsChecked():
			mgr = self.GetMGR()
			### Control panel is  not hide
			if mgr.GetPane("nb1").IsShown():
				libPanel = LibPanel(nb1, nb1.labelList[0])

				## Adding page
				nb1.AddPage(libPanel, libPanel.GetName(), imageId=0)

				mainW = self.GetTopLevelParent()
				mainW.tree = nb1.GetTree()
				mainW.searchTree = nb1.GetSearchTree()
				mainW.search = nb1.GetSearch()

				mainW.Bind(wx.EVT_TREE_BEGIN_DRAG, mainW.OnDragInit, id=mainW.tree.GetId())
				mainW.Bind(wx.EVT_TREE_BEGIN_DRAG, mainW.OnDragInit, id=mainW.searchTree.GetId())

			### must to create a control panel
			else:
				self._mgr.GetPane("nb1").Show().Left().Layer(0).Row(0).Position(0).BestSize(
					wx.Size(280, -1)
				).MinSize(wx.Size(250, -1))
				self._mgr.Update()
				### delete the properties panel (insered by default)
				pos = nb1.GetPageIndex(nb1.GetPropPanel())
				nb1.DeletePage(pos)

			menu.Check()

		else:
			### position of the libraries panel
			pos = nb1.GetPageIndex(nb1.GetLibPanel())
			if pos != None:
				nb1.DeletePage(pos)

	###
	def OnShowToolBar(self, evt):
		tb = self.GetToolBar()
		tb.Show(not tb.IsShown())

	def OnShowEditor(self, evt):
		"""Editor view has been pressed."""

		menu = self.GetMenuBar().FindItemById(evt.GetId())

		nb2 = self.GetDiagramNotebook()
		canvas = nb2.GetPage(nb2.GetSelection())
		mgr = self.GetMGR()
		mgr.GetPane("editor").Show(menu.IsChecked())
		panel = self.GetEditorPanel()

		if menu.IsChecked():
			### attach editor to notify event from ShapeCanvas
			canvas.attach(panel)
		else:
			### detach editor to notify event from ShapeCanvas
			canvas.detach(panel)

		mgr.Update()

	###
	def OnFrench(self, event):
		"""Change the language to French."""

		self.cfg.Write("language", "'fr'")

		dlg = wx.MessageDialog(
			self,
			_("You need to restart DEVSimPy to take effect.\n\nDo you want to restart now ?"),
			_("Internationalization"),
			wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
		)
		if dlg.ShowModal() == wx.ID_YES:
			wx.CallAfter(self.OnRestartApp())
		dlg.Destroy()

	###
	def OnEnglish(self, event):
		"""Change the language to English."""

		self.cfg.Write("language", "'en'")

		dlg = wx.MessageDialog(
			self,
			_("You need to restart DEVSimPy to take effect.\n\nDo you want to restart now ?"),
			_("Internationalization"),
			wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
		)
		if dlg.ShowModal() == wx.ID_YES:
			wx.CallAfter(self.OnRestartApp())
		dlg.Destroy()

	###
	def OnAdvancedSettings(self, event):
		frame = PreferencesGUI(self, _("Preferences Manager"))
		frame.Show()

	###
	def OnDarkMode(self, event):
		"""Enable or disable the dark theme."""

		event_object = event.GetEventObject() if event is not None else None
		if isinstance(event_object, wx.ToggleButton):
			enabled = bool(event_object.GetValue())
		else:
			enabled = bool(event.IsChecked())
		builtins.DARK_MODE = enabled

		try:
			import Theme

			Theme.SetDarkMode(enabled)
		except Exception as e:
			sys.stdout.write(f"Dark mode not applied: {e}\n")
			return

		try:
			self.SaveUserSettings()
		except Exception:  # noqa: S110
			pass

	###
	@BuzyCursorNotification
	def OnProfiling(self, event):
		"""Simulation profiling for fn file."""

		### find the prof file name
		menu_item = self.GetMenuBar().FindItemById(event.GetId())
		fn = menu_item.GetItemLabelText()
		prof_file_path = os.path.join(os.path.realpath(gettempdir()), fn)

		### list of item in single choice dialogue
		### gprof2dot needs graphviz
		choices = ["snakeviz", "gprof2dot", _("Embedded in DEVSimPy")]

		if os.path.exists(prof_file_path):
			dlg = wx.SingleChoiceDialog(
				self, _("What profiling software are you using?"), _("Single Choice"), choices
			)
			if dlg.ShowModal() == wx.ID_OK:
				response = dlg.GetStringSelection()
				if response == "snakeviz":
					dlg.Destroy()
					if install_and_import(response):
						threading.Thread(
							target=self.longRunning1,
							args=(response, prof_file_path),
						).start()
					else:
						wx.MessageBox(
							_(f"{response} is not installed."), _("Error"), wx.OK | wx.ICON_ERROR # noqa: INT001
						)  
				elif response == "gprof2dot":
					dlg.Destroy()
					if install_and_import(response):
						threading.Thread(
							target=self.longRunning2,
							args=(response, prof_file_path),
						).start()
					else:
						wx.MessageBox(
							_(f"{response} is not installed."), _("Error"), wx.OK | wx.ICON_ERROR # noqa: INT001
						)  
				elif response == _("Embedded in DEVSimPy"):
					dlg.Destroy()
					output = self.LoadProfFile(prof_file_path)
					d = wx.lib.dialogs.ScrolledMessageDialog(
						self,
						output,
						_("Statistic of profiling"),
						style=wx.OK
						| wx.ICON_EXCLAMATION
						| wx.DEFAULT_DIALOG_STYLE
						| wx.RESIZE_BORDER,
					)
					d.CenterOnParent(wx.BOTH)
					d.ShowModal()
				else:
					dlg.Destroy()
		else:
			wx.MessageBox(
				_(f"The profile file {prof_file_path} does not exist."), # noqa: INT001
				_("Error"),
				wx.OK | wx.ICON_ERROR,
			)  

	@staticmethod
	def longRunning1(response, prof_file_path):
		subprocess.call(f"{response} {prof_file_path}", shell=True)

	@staticmethod
	def longRunning2(response, prof_file_path):
		png_file_path = prof_file_path.replace(".prof", ".png")
		subprocess.call(
			f"{response} -f pstats {prof_file_path} | dot -Tpng -o {png_file_path} && eog {png_file_path}",
			shell=True,
		)

	@staticmethod
	@redirectStdout
	def LoadProfFile(prof_file_path):
		### lauch embedded prof editor
		stats = pstats.Stats(prof_file_path)
		# Clean up filenames for the report
		stats.strip_dirs()
		# Sort the statistics by the cumulative time spent in the function
		stats.sort_stats("cumulative")
		stats.print_stats()

	def RefreshProfileMenu(self):
		"""Rebuild Options->Profile from the current .prof files."""
		try:
			self.menuBar.RefreshProfileMenu()
		except Exception as error:
			sys.stderr.write(f"Could not refresh profile menu: {error}\n")

	def RefreshPluginMenus(self):
		"""Refresh plug-in-provided menu entries."""
		try:
			self.menuBar.RefreshPluginMenus()
		except Exception as error:
			sys.stderr.write(f"Could not refresh plugin menus: {error}\n")

	def OnProfileSaved(self, path=None):
		"""Refresh the Profile menu after a simulation writes a profile."""
		self.RefreshProfileMenu()

	###
	def OnDeleteProfiles(self, event):
		dlg = wx.MessageDialog(
			self,
			_("Do you realy want to delete all files ?"),
			_("Profile Manager"),
			wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
		)
		if dlg.ShowModal() == wx.ID_YES:
			tmp_dir = os.path.realpath(gettempdir())
			for fn in [f for f in os.listdir(tmp_dir) if f.endswith((".prof", ".cachegrind"))]:
				os.remove(os.path.join(tmp_dir, fn))
			self.RefreshProfileMenu()
		dlg.Destroy()

	###
	def OnRestartApp(self):
		"""Restart application."""

		# permanently writes all changes (otherwise, they’re only written from object’s destructor)
		self.cfg.Flush()

		self.Close()

		# restart application on the same process (erase)
		python = sys.executable
		os.execl(python, python, *sys.argv)

	def OnHelp(self, event):
		"""Shows the DEVSimPy help file."""

		lang = eval("self.language")

		filename = os.path.join(DEVSIMPY_PACKAGE_PATH, "doc", "html", lang, "Help.zip")  # type: ignore  # noqa: F821

		wx.FileSystem.AddHandler(
			wx.ArchiveFSHandler()
		)  # add the Zip filesystem (only before HtmlHelpControler instance)

		self.help = wx.html.HtmlHelpController()

		if not self.help.AddBook(filename, True):
			wx.MessageBox(_("Unable to open: %s") % filename, _("Error"), wx.OK | wx.ICON_ERROR)
		else:
			self.help.Display(os.path.join("html", "toc.html"))

	def OnUpdatPiPPackage(self, event):
		msg = _("Do you really want to update all pip packages that DEVSimPy depends?")
		# info = ""
		dlg = wx.RichMessageDialog(
			self, msg, _("Update Manager"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION
		)
		# dlg.ShowDetailedText(info)
		if dlg.ShowModal() not in [wx.ID_NO, wx.ID_CANCEL]:
			self.DoUpdatPiPPackage()
		dlg.Destroy()

	@cond_decorator(
		getattr(builtins, "GUI_FLAG", True),
		ProgressNotification(_("Update of dependant pip packages")),
	)
	def DoUpdatPiPPackage(self):
		if updatePiPPackages():
			args = (
				_("Information"),
				_(
					"All pip packages that DEVSimPy depends have been updated! \nYou need to restart DEVSimPy to take effect"
				),
			)
			kwargs = {"parent": self, "timeout": 5}
		else:
			args = (
				_("Error"),
				_(
					"Pip packages update failed! \nCheck the trace in background for more informations."
				),
			)
			kwargs = {"parent": self, "flag": wx.ICON_ERROR, "timeout": 5}

		NotificationMessage(*args, **kwargs)

	###
	def OnUpdatFromGitRepo(self, event):
		msg = _("Do you really want to update DEVSimPy with a Pull Git request?")
		# info = ""
		dlg = wx.RichMessageDialog(
			self, msg, _("Update Manager"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION
		)
		# dlg.ShowDetailedText(info)
		if dlg.ShowModal() not in [wx.ID_NO, wx.ID_CANCEL]:  # noqa: SIM102
			if install_and_import("gitpython", "git"):
				self.DoUpdatFromGitRepo()
		dlg.Destroy()

	@cond_decorator(
		getattr(builtins, "GUI_FLAG", True),
		ProgressNotification(_("DEVSimPy Update from git repo")),
	)
	def DoUpdatFromGitRepo(self):
		if updateFromGitRepo():
			args = (
				_("Information"),
				_(
					"Update of DEVSimPy from git done! \nYou need to restart DEVSimPy to take effect."
				),
			)
			kwargs = {"parent": self, "timeout": 5}
		else:
			args = (
				_("Error"),
				_(
					"DEVSimPy update from git failed! \nCheck the trace in background for more informations."
				),
			)
			kwargs = {"parent": self, "flag": wx.ICON_ERROR, "timeout": 5}

		NotificationMessage(*args, **kwargs)

	###
	def OnUpdatFromGitArchive(self, event):
		msg = _(
			"Do you really want to update DEVSimPy from the last master archive? \nAll files will be replaced and you cannot go backwards."
		)
		# info = ""
		dlg = wx.RichMessageDialog(
			self, msg, _("Update Manager"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION
		)
		# dlg.ShowDetailedText(info)
		if dlg.ShowModal() not in [wx.ID_NO, wx.ID_CANCEL]:
			self.DoUpdatFromGitArchive()
		dlg.Destroy()

	@cond_decorator(
		getattr(builtins, "GUI_FLAG", True), ProgressNotification(_("DEVSimPy Update from git."))
	)
	def DoUpdatFromGitArchive(self):
		if updateFromGitArchive():
			args = (
				_("Information"),
				_(
					"Update of DEVSimPy from git archive done! \nYou need to restart DEVSimPy to take effect."
				),
			)
			kwargs = {"parent": self, "timeout": 5}
		else:
			args = (
				_("Error"),
				_(
					"DEVSimPy update from git archive failed! \nCheck the trace in background for more informations."
				),
			)
			kwargs = {"parent": self, "flag": wx.ICON_ERROR, "timeout": 5}

		NotificationMessage(*args, **kwargs)

	def OnAPI(self, event):
		"""Shows the DEVSimPy API help file."""

		# webbrowser.open_new(opj(self.installDir + "/docs/api/index.html"))
		wx.MessageBox(
			_("This option has not been implemented yet."), _("Info"), wx.OK | wx.ICON_INFORMATION
		)

	@BuzyCursorNotification
	def OnAbout(self, event):
		"""About menu has been pressed."""

		description = _(f"""DEVSimPy is an advanced wxPython framework for the modeling and simulation of systems based on the DEVS formalism.
Features include powerful built-in editor, advanced modeling approach, powerful discrete event simulation algorithm,
import/export DEVS components library and more.

wxPython {wx.version()} - python {platform.python_version()}""")  # noqa: INT001

		licence = _("""DEVSimPy is free software; you can redistribute it and/or modify it
under the terms of the GNU General Public License as published by the Free Software Foundation;
either version 3 of the License, or (at your option) any later version.

DEVSimPy is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details. You should have received a copy of
the GNU General Public License along with File Hunter; if not, write to
the Free Software Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  USA""")

		info = wx.AboutDialogInfo()

		icon_bitmap = load_and_resize_image(SPLASH_PNG, 520, 333)  # type: ignore  # noqa: F821
		icon = wx.Icon()
		icon.CopyFromBitmap(icon_bitmap)

		info.SetIcon(icon)
		info.SetName("""DEVSimPy""")
		info.SetVersion(self.GetVersion())
		info.SetDescription(description)
		info.SetCopyright(_("""(C) 2020 SISU Project - UMR CNRS 6134 SPE Lab."""))
		info.SetWebSite("""https://spe.univ-corse.fr""")
		info.SetLicence(licence)
		info.AddDeveloper(_("""\nL. Capocchi (capocchi@univ-corse.fr)\n"""))
		info.AddDocWriter(_("""\nL. Capocchi (capocchi@univ-corse.fr)\n"""))
		info.AddTranslator(_("""\nL. Capocchi (capocchi@univ-corse.fr)\n"""))

		wx.AboutBox(info)

	@BuzyCursorNotification
	def OnContact(self, event):
		"""Launches the mail program to contact the DEVSimPy author."""

		frame = SendMailWx(None, title=_("New Email Message (From Google account)"))
		frame.Show()


##-------------------------------------------------------------------
class AdvancedSplashScreen(wx.adv.SplashScreen):
	"""Modern frameless startup splash screen.

	The splash uses the standard :class:`wx.adv.SplashScreen` implementation and
	renders the startup status, stage progress and runtime information directly
	into a composed bitmap. The bitmap is refreshed for every startup message so
	the splash stays informative while the main window is being built.
	"""

	WIDTH = 720
	HEIGHT = 440
	MARGIN = 44
	TOTAL_STAGES = 8
	SHOW_MAIN_DELAY = 500
	CLOSE_DELAY = 2000
	PROGRESS_Y = 384
	FOOTER_Y = 410

	def __init__(self, app):
		"""A splash screen constructor

		**Parameters:**

		* `app`: the current wxPython app.
		"""

		self.app = app
		self._status = _("Starting DEVSimPy...")
		self._progress = 0.06
		self._stage = 0
		self._closing = False
		self._fonts = {}
		self._base_bitmap = self._load_base_bitmap()
		splash_bitmap = self._compose_bitmap()

		wx.adv.SplashScreen.__init__(
			self,
			splash_bitmap,
			wx.adv.SPLASH_CENTRE_ON_SCREEN | wx.adv.SPLASH_NO_TIMEOUT,
			0,
			None,
			style=wx.BORDER_NONE | wx.FRAME_NO_TASKBAR | wx.STAY_ON_TOP,
		)

		self.Bind(wx.EVT_CLOSE, self.OnClose)
		self.Bind(wx.EVT_LEFT_DOWN, self.OnClick)
		for child in self.GetChildren():
			child.Bind(wx.EVT_LEFT_DOWN, self.OnClick)

		self.fc = wx.FutureCall(self.SHOW_MAIN_DELAY, self.ShowMain)
		self._close_timer = wx.FutureCall(self.CLOSE_DELAY, self.Close)

		# for splash info
		try:
			pub.subscribe(self.OnObjectAdded, "object.added")
		except TypeError:
			pub.subscribe(self.OnObjectAdded, data="object.added")

		pub.sendMessage("load.diagrams")

	@classmethod
	def _load_base_bitmap(cls):
		"""Load the baked splash artwork and scale it to the logical size."""
		try:
			image = wx.Image(SPLASH_PNG)  # type: ignore  # noqa: F821
			if image.IsOk():
				if (image.GetWidth(), image.GetHeight()) != (cls.WIDTH, cls.HEIGHT):
					image = image.Scale(cls.WIDTH, cls.HEIGHT, wx.IMAGE_QUALITY_HIGH)
				return wx.Bitmap(image)
		except Exception:  # noqa: S110
			pass

		bitmap = wx.Bitmap(cls.WIDTH, cls.HEIGHT, 32)
		dc = wx.MemoryDC()
		dc.SelectObject(bitmap)
		dc.SetBackground(wx.Brush(wx.Colour(7, 11, 23)))
		dc.Clear()
		dc.SelectObject(wx.NullBitmap)
		return bitmap

	def _get_font(self, point_size, bold=False):
		"""Return a cached Segoe UI-like font for the status panel."""
		key = (point_size, bold)
		font = self._fonts.get(key)
		if font is None:
			info = wx.FontInfo(point_size).FaceName("Segoe UI")
			if bold:
				info = info.Bold()
			font = wx.Font(info)
			self._fonts[key] = font
		return font

	@staticmethod
	def _ellipsize(gc, text, max_width):
		"""Shorten text with an ellipsis when it exceeds max_width."""
		if max_width <= 0:
			return ""
		if gc.GetTextExtent(text)[0] <= max_width:
			return text
		ellipsis = "…"
		low, high = 0, len(text)
		while low < high:
			middle = (low + high + 1) // 2
			candidate = text[:middle].rstrip() + ellipsis
			if gc.GetTextExtent(candidate)[0] <= max_width:
				low = middle
			else:
				high = middle - 1
		return text[:low].rstrip() + ellipsis

	def _compose_bitmap(self):
		"""Render the base artwork plus live status information into a bitmap."""
		bitmap = wx.Bitmap(self.WIDTH, self.HEIGHT, 32)
		dc = wx.MemoryDC()
		dc.SelectObject(bitmap)
		gc = wx.GraphicsContext.Create(dc)
		if gc is None:
			dc.DrawBitmap(self._base_bitmap, 0, 0, False)
			dc.SelectObject(wx.NullBitmap)
			return bitmap

		gc.DrawBitmap(self._base_bitmap, 0, 0, self.WIDTH, self.HEIGHT)
		self._draw_status(gc)
		del gc
		dc.SelectObject(wx.NullBitmap)
		return bitmap

	def _draw_status(self, gc):
		"""Draw the live status text and progress bar on the composed bitmap."""
		left = self.MARGIN
		right = self.WIDTH - self.MARGIN
		available = right - left
		primary = wx.Colour(248, 250, 252)
		secondary = wx.Colour(203, 213, 225)
		muted = wx.Colour(148, 163, 184)
		subtle = wx.Colour(100, 116, 139)
		accent = wx.Colour(56, 189, 248)

		### Header row: application name and version badge
		gc.SetFont(self._get_font(10.5, bold=True), primary)
		gc.DrawText(_("Starting DEVSimPy"), left, 338)
		version_text = f"v{__version__}"
		gc.SetFont(self._get_font(8.5, bold=True), accent)
		version_width, _height = gc.GetTextExtent(version_text)
		gc.DrawText(version_text, right - version_width, 341)

		### Status row: current startup step and runtime information
		wx_version = wx.version().split()[0]
		runtime_text = f"Python {platform.python_version()}  ·  wxPython {wx_version}"
		gc.SetFont(self._get_font(8), muted)
		runtime_width, _height = gc.GetTextExtent(runtime_text)
		gc.DrawText(runtime_text, right - runtime_width, 361)

		status_text = self._status.strip() if self._status else ""
		if not status_text:
			status_text = _("Starting DEVSimPy...")
		gc.SetFont(self._get_font(9), secondary)
		status_width = max(80, available - runtime_width - 18)
		gc.DrawText(self._ellipsize(gc, status_text, status_width), left, 360)

		### Progress bar
		bar_height = 8
		bar_x = left
		bar_y = self.PROGRESS_Y
		bar_width = available

		track = gc.CreatePath()
		track.AddRoundedRectangle(bar_x, bar_y, bar_width, bar_height, bar_height / 2)
		gc.SetPen(wx.TRANSPARENT_PEN)
		gc.SetBrush(wx.Brush(wx.Colour(30, 41, 59, 235)))
		gc.FillPath(track)

		progress = max(0.0, min(1.0, float(self._progress)))
		fill_width = bar_width * progress
		if fill_width > 0:
			fill_width = max(bar_height, fill_width)
			fill = gc.CreatePath()
			fill.AddRoundedRectangle(
				bar_x,
				bar_y,
				fill_width,
				bar_height,
				min(fill_width / 2.0, bar_height / 2.0),
			)
			brush = gc.CreateLinearGradientBrush(
				bar_x,
				bar_y,
				bar_x + bar_width,
				bar_y,
				wx.Colour(56, 189, 248),
				wx.Colour(52, 211, 153),
			)
			gc.SetBrush(brush)
			gc.FillPath(fill)

		### Footer row: copyright and completion percentage
		gc.SetFont(self._get_font(7.5), subtle)
		gc.DrawText(_("© 2025 SISU Project · UMR CNRS 6134 SPE Lab"), left, self.FOOTER_Y)
		percent_text = f"{round(progress * 100)}%"
		gc.SetFont(self._get_font(8, bold=True), muted)
		percent_width, _height = gc.GetTextExtent(percent_text)
		gc.DrawText(percent_text, right - percent_width, self.FOOTER_Y - 1)

	def _refresh_bitmap(self):
		"""Recompose and push the bitmap to the native splash screen."""
		bitmap = self._compose_bitmap()
		if hasattr(self, "SetBitmap"):
			self.SetBitmap(bitmap)
		self.Refresh()
		self.Update()

	def SetText(self, message):
		"""Update the status message shown on the splash screen."""
		self.SetStatus(message)

	def SetStatus(self, message, progress=None):
		"""Update the displayed startup status and optionally the progress."""
		if self._closing:
			return
		text = str(message).strip() if message is not None else ""
		if text:
			self._status = text
		if progress is None:
			self._stage += 1
			if self._stage <= self.TOTAL_STAGES:
				progress = 0.06 + 0.86 * self._stage / self.TOTAL_STAGES
			else:
				progress = min(0.92, self._progress + 0.01)
		self._progress = max(0.0, min(1.0, float(progress)))
		try:
			self._refresh_bitmap()
		except RuntimeError:
			pass

	def OnObjectAdded(self, message):
		# data passed with your message is put in message.data.
		# Any object can be passed to subscribers this way.
		data = message.data if hasattr(message, "data") else message
		self.SetStatus(data)
		try:
			with open(LOG_FILE, "a") as f:  # type: ignore  # noqa: F821
				f.write("{} - {}".format(time.strftime("%Y-%m-%d %H:%M:%S"), data))
		except Exception:  # noqa: S110
			pass

	def OnClick(self, event):
		"""Close the splash screen when the user clicks on it."""
		self.Close()

	def OnClose(self, event):
		"""Handles the wx.EVT_CLOSE event for SplashScreen."""
		if self._closing:
			event.Skip()
			return
		self._closing = True

		# Make sure the splash is hidden before the main window is created
		self.Hide()

		# if the timer is still running then go ahead and show the
		# main frame now
		if self.fc.IsRunning():
			# Stop the wx.FutureCall timer
			self.fc.Stop()
			self.ShowMain()

		if self._close_timer.IsRunning():
			self._close_timer.Stop()

		try:
			pub.unsubscribe(self.OnObjectAdded, "object.added")
		except TypeError:
			try:
				pub.unsubscribe(self.OnObjectAdded, data="object.added")
			except Exception:  # noqa: S110
				pass
		except Exception:  # noqa: S110
			pass

		self.app.SetExceptionHook()

		# Call after the loading diagram method which depends on the invocked command line
		try:
			wx.CallAfter(self.app.frame.OnLoadDiagram)
		except Exception:  # noqa: S110
			pass

		if getattr(self.app, "splash", None) is self:
			self.app.splash = None

		# Make sure the default handler runs too so this window gets
		# destroyed
		event.Skip()

	def ShowMain(self):
		"""Shows the main application (DEVSimPy)."""
		self.app.frame = MainApplication(None, wx.NewIdRef(), f"DEVSimPy {__version__}")

		self.app.frame.statusbar.SetStatusText(
			_(f"wxPython {wx.version()} - python {platform.python_version()}"), 1  # noqa: INT001
		)

		# keep in a attribute of stdio which is invisible until now
		self.app.frame.stdioWin = self.app.stdioWin
		wx.App.SetTopWindow(self.app, self.app.frame)

		self.SetStatus(_("Main window ready"), progress=1.0)

		if self.fc.IsRunning():
			# Stop the splash screen timer and close it
			self.Raise()


# ------------------------------------------------------------------------
class LogFrame(wx.Frame):
	"""Log Frame class"""

	def __init__(self, parent, id, title, position, size):
		"""constructor"""

		wx.Frame.__init__(
			self, parent, id, title, position, size, style=wx.DEFAULT_FRAME_STYLE | wx.STAY_ON_TOP
		)
		self.Bind(wx.EVT_CLOSE, self.OnClose)

	def OnClose(self, event):
		"""Handles the wx.EVT_CLOSE event"""
		self.Show(False)
		event.Skip()


# ------------------------------------------------------------------------------
class PyOnDemandOutputWindow(threading.Thread):
	"""
	A class that can be used for redirecting Python's stdout and
	stderr streams.  It will do nothing until something is wrriten to
	the stream at which point it will create a Frame with a text area
	and write the text there.
	"""

	def __init__(self, title="wxPython: stdout/stderr"):
		threading.Thread.__init__(self)
		self.frame = None
		self.title = title
		self.pos = wx.DefaultPosition
		self.size = (450, 300)
		self.parent = None
		self.st = None

	def SetParent(self, parent):
		"""Set the window to be used as the popup Frame's parent."""
		self.parent = parent

	def CreateOutputWindow(self, st):
		self.st = st
		self.start()

	def run(self):
		self.frame = LogFrame(self.parent, wx.NewIdRef(), self.title, self.pos, self.size)
		self.text = wx.TextCtrl(self.frame, wx.NewIdRef(), "", style=wx.TE_MULTILINE | wx.HSCROLL)
		self.text.AppendText(self.st)

	# These methods provide the file-like output behaviour.
	def write(self, text):
		"""
		If not called in the context of the gui thread then uses
		CallAfter to do the work there.
		"""
		if self.frame is None:
			if not wx.Thread_IsMain():
				wx.CallAfter(self.CreateOutputWindow, text)
			else:
				self.CreateOutputWindow(text)
		else:
			if not wx.Thread_IsMain():
				wx.CallAfter(self.text.AppendText, text)
			else:
				self.text.AppendText(text)

	def close(self):
		if self.frame:
			wx.CallAfter(self.frame.Close)

	def flush(self):
		pass


# -------------------------------------------------------------------
class DEVSimPyApp(wx.App, wit.InspectionMixin):
	outputWindowClass = PyOnDemandOutputWindow

	def __init__(self, redirect=False, filename=None):
		wx.App.__init__(self, redirect, filename)

		# make sure we can create a GUI
		if not self.IsDisplayAvailable() and not GUI_FLAG:  # type: ignore  # noqa: F821
			if wx.Platform == "__WXMAC__":
				msg = """This program needs access to the screen.
				Please run with 'pythonw', not 'python', and only when you are logged
				in on the main display of your Mac."""

			elif wx.Platform == "__WXGTK__":
				msg = "Unable to access the X Display, is $DISPLAY set properly?"

			else:
				msg = "Unable to create GUI"
				# TODO: more description is needed for wxMSW...

			raise SystemExit(msg)

		# Save and redirect the stdio to a window?
		self.stdioWin = None
		self.saveStdio = (sys.stdout, sys.stderr)
		if redirect:
			self.RedirectStdio(filename)

	def SetTopWindow(self, frame):
		"""Set the \"main\" top level window"""
		if self.stdioWin:
			self.stdioWin.SetParent(frame)
		wx.App.SetTopWindow(self, frame)

	def RedirectStdio(self, filename=None):
		"""Redirect sys.stdout and sys.stderr to a file or a popup window."""
		if filename:
			sys.stdout = sys.stderr = open(filename, "a")  # noqa: SIM115
		else:
			# ici on cree la fenetre !
			DEVSimPyApp.outputWindowClass.parent = self
			self.stdioWin = DEVSimPyApp.outputWindowClass("DEVSimPy Output")
			sys.stdout = sys.stderr = self.stdioWin

	def RestoreStdio(self):
		try:
			sys.stdout, sys.stderr = self.saveStdio
		except Exception:  # noqa: S110
			pass

	def MainLoop(self):
		"""Execute the main GUI event loop"""
		wx.App.MainLoop(self)
		self.RestoreStdio()

	def Destroy(self):
		self.this.own(False)
		wx.App.Destroy(self)

	def __del__(self, destroy=wx.App.__del__):
		self.RestoreStdio()  # Just in case the MainLoop was overridden
		destroy(self)

	def SetOutputWindowAttributes(self, title=None, pos=None, size=None):
		"""
		Set the title, position and/or size of the output window if
		the stdio has been redirected.  This should be called before
		any output would cause the output window to be created.
		"""
		if self.stdioWin:
			if title is not None:
				self.stdioWin.title = title
			if pos is not None:
				self.stdioWin.pos = pos
			if size is not None:
				self.stdioWin.size = size

	def OnInit(self):
		"""
		Create and show the splash screen.  It will then create and show
		the main frame when it is time to do so.
		"""

		# initialize the inspection tool (enabled with Ctrl+Alt+I)
		self.Init()

		# Check runtime version
		if wx.VERSION_STRING < __min_wx_version__:
			wx.MessageBox(
				caption=_("Warning"),
				message=_(
					"You're using version %s of wxPython, but DEVSimPy was written for min version %s.\n"
					"There may be some version incompatibilities..."
				)
				% (wx.VERSION_STRING, __min_wx_version__),
			)
		# For debugging
		# self.SetAssertMode(wx.PYAPP_ASSERT_DIALOG|wx.PYAPP_ASSERT_EXCEPTION)

		wx.SystemOptions.SetOption("mac.window-plain-transition", 1)
		self.SetAppName("DEVSimPy")

		### request the native appearance before any window exists: some toolkits
		### recreate the existing windows when the appearance changes
		try:
			import Theme

			Theme.SetDarkMode(bool(getattr(builtins, "DARK_MODE", False)), apply=False)
		except Exception as e:
			sys.stdout.write(f"Native appearance not applied: {e}\n")

		# start our application with splash
		splash = AdvancedSplashScreen(self)
		self.splash = splash
		splash.Show()

		return True

	def SetExceptionHook(self):
		# Set up the exception handler...
		sys.excepthook = ExceptionHook


def main():
	sys.stdout.write(
		"Importing wxPython {}{} for python {} on {} ({}) platform...\n".format(
			wx.version(),
			" from devsimpy.ini" if ini_exist else "",
			platform.python_version(),
			platform.system(),
			platform.version(),
		)
	)

	### if --nogui is in argv, we start devsimpy-nogui.py
	start_devsimpy_nogui = "--nogui" in sys.argv

	### python devsimpy.py -c|-clean in order to delete the config file
	if len(sys.argv) >= 2 and not start_devsimpy_nogui:
		if sys.argv[1] in ("-c", "-clean"):
			config_file1 = os.path.join(GetUserConfigDir(), ".devsimpy")
			config_file2 = os.path.join(GetUserConfigDir(), "devsimpy.ini")
			r = input(
				_(
					"Are you sure to delete DEVSimPy config files (.devsimpy and devsimpy.ini)? (Yes,No):"
				)
			)
			if r in ("Y", "y", "yes", "Yes", "YES"):
				try:
					os.remove(config_file1)
				except Exception:  # noqa: S110
					# traceback.print_exc()
					pass
				else:
					sys.stdout.write(_("%s has been deleted!\n") % config_file1)

				try:
					os.remove(config_file2)
				except Exception:  # noqa: S110
					# traceback.print_exc()
					pass
				else:
					sys.stdout.write(_("%s has been deleted!\n") % config_file2)

			elif r in ("N", "n", "no", "No"):
				pass
			else:
				pass
		elif sys.argv[1] in ("-m"):
			##########################################
			import compileall

			compileall.compile_dir(".", maxlevels=20, rx=re.compile(r"/\.svn"))
			###########################################
			sys.stdout.write(_("All .pyc has been updated!\n"))

		### python devsimpy.py -d|-debug in order to define log file
		elif sys.argv[1] in ("-d, -debug"):
			LOG_FILE = "log.txt"
			sys.stdout.write(_("Writing %s file.\n") % LOG_FILE)

		### python devsimpy.py -h|-help in order to invoke command hepler
		elif sys.argv[1] in ("-h, -help"):
			sys.stdout.write(_("Welcome to the DEVSimpy helper.\n"))
			sys.stdout.write(_("\t To execute DEVSimPy GUI: python devsimpy.py\n"))
			sys.stdout.write(_("\t To execute DEVSimPy No GUI: python devsimpy.py --nogui\n"))
			sys.stdout.write(
				_(
					"\t To load an existing dsp file / all .dsp files / all .yaml files in a directory: \n\t\t$ python devsimpy.py <absolute path of .dsp file/*.dsp/*.yaml>\n"
				)
			)
			sys.stdout.write(
				_(
					"\t To load an existing dsp with a simulation frame initialized with a time 10: \n\t\t$ python devsimpy.py <absolute path of the .dsp file> 10\n"
				)
			)
			sys.stdout.write(
				_(
					"\t To load an existing dsp with a simulation frame initialized with no time limit: \n\t\t$ python devsimpy.py <absolute path of the .dsp file> ntl/inf/infinity\n"
				)
			)
			sys.stdout.write(
				_(
					"\t To start simulation: \n\t\t$ python devsimpy.py <absolute path of the .dsp file> ntl/inf/infinity autostart|start|go/go\n"
				)
			)
			sys.stdout.write(_("\t To execute DEVSimPy cleaner: python devsimpy.py -c|-clean\n"))
			sys.stdout.write(
				_("\t To close DEVSimPy: python devsimpy.py close|quit|autoquit|autoclose\n")
			)
			sys.stdout.write(_("Author: L. Capocchi (capocchi@univ-corse.fr)\n"))
			sys.exit()

		else:
			pass

	if start_devsimpy_nogui:
		import json
		import subprocess

		args = [arg for arg in sys.argv[1:] if arg != "--nogui"]
		environment = os.environ.copy()
		environment["DEVSIMPY_NOGUI_ARGS"] = json.dumps(args)

		subprocess.run(
			[
				sys.executable,
				os.path.join(ABS_HOME_PATH, "devsimpy-nogui.py"),  # noqa: F821 # type: ignore
			],
			check=True,
			env=environment,
		)
	else:
		## si redirect=True et filename=None alors redirection dans une fenetre
		## si redirect=True et filename="fichier" alors redirection dans un fichier
		## si redirect=False redirection dans la console
		app = DEVSimPyApp(redirect=False, filename=None)
		return app.MainLoop()


# -------------------------------------------------------------------
if __name__ == "__main__":
	main()
